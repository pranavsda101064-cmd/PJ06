"""Render more points from depth that structure from motion actually recovered.

Why not an MVS sweep: in an under-constrained solve the inferred depth runs far
past the camera track, so the rays barely diverge and colour cannot pick a depth.
Measured on a real 20-view capture, moving a point 10% in depth moved its pixel
by 0.5 px - the images simply do not see depth there. A sweep can only return
noise, so it is not run.

What is honest instead: take the surface SfM proved, and explain the pixels each
view can actually see about it. Points come from interpolating between proven
neighbours and from projected image planes sitting exactly on observed geometry.
Everything rendered lies on a surface a camera measured.

The previous implementation built an (P x W*H) alignment matrix and painted
interpolated points with their nearest neighbour's colour. This version projects
NA sparse points into a view once, splats a sparse depth buffer, and samples the
real image for every point it emits - so a filled region looks like the photo it
came from, not like a stretched block of colour.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

import numpy as np
from PIL import Image
from scipy.ndimage import distance_transform_edt
from scipy.spatial import cKDTree

from ..reconstruction.parsing import Image as ColmapImage
from ..reconstruction.parsing import SparseModel


@dataclass
class DensifyConfig:
    """Density knobs. Every unit is a fraction of the scene diagonal."""

    target_ratio: float = 60.0     # desired points per sparse point
    max_points: int = 250_000
    spacing: float = 0.002         # spacing between interpolated points
    on_surface: float = 0.008      # how close a rendered point must sit to proven surface
    working_scale: int = 2
    max_colour_views: int = 20


def _view_rays(model: SparseModel, image: ColmapImage, scale: int) -> tuple[np.ndarray, np.ndarray, int, int]:
    """Unit world-space ray per pixel of one view, at the working resolution."""
    cam = model.cameras[image.camera_id]
    width = max(2, cam.width // scale)
    height = max(2, cam.height // scale)
    uu, vv = np.meshgrid(np.arange(width) + 0.5, np.arange(height) + 0.5)
    xs = (uu.ravel() * scale - cam.cx) / cam.fx
    ys = (vv.ravel() * scale - cam.cy) / cam.fy
    # Undo the radial term so the ray is the one COLMAP would project back.
    if cam.model == "SIMPLE_RADIAL" and len(cam.params) >= 4:
        k1 = float(cam.params[3])
    elif cam.model == "RADIAL" and len(cam.params) >= 4:
        k1 = float(cam.params[3])
    elif cam.model == "OPENCV" and len(cam.params) >= 5:
        k1 = float(cam.params[4])
    else:
        k1 = 0.0
    if k1:
        xt, yt = xs.copy(), ys.copy()
        for _ in range(8):
            factor = 1.0 / (1.0 + k1 * (xt * xt + yt * yt))
            xt, yt = xs * factor, ys * factor
        xs, ys = xt, yt
    rays_cam = np.stack([xs, ys, np.ones_like(xs)], axis=1)
    rays_world = rays_cam @ image.rotation_w2c().T
    rays_world /= np.linalg.norm(rays_world, axis=1, keepdims=True)
    return rays_world, np.asarray(image.center(), dtype=np.float64), width, height


def _sample_colours(
    points: np.ndarray,
    images_dir: Path,
    model: SparseModel,
    tree: cKDTree,
    sparse_colour: np.ndarray,
    max_views: int,
) -> np.ndarray:
    """Colour each point from a real image pixel; fall back to nearest proven point."""
    n = len(points)
    colours = np.zeros((n, 3), np.float32)
    assigned = np.zeros(n, dtype=bool)
    if n == 0:
        return colours

    centre = np.median(points, axis=0)
    views = sorted(
        model.images.values(),
        key=lambda im: float(np.linalg.norm(np.asarray(im.center()) - centre)),
    )[: max(1, max_views)]
    for image in views:
        cam = model.cameras.get(image.camera_id)
        path = images_dir / image.name
        if cam is None or not path.exists():
            continue
        rot = image.rotation_w2c()
        to_cam = (points - np.asarray(image.center(), dtype=np.float64)) @ rot.T
        depth = to_cam[:, 2]
        front = depth > 1e-6
        if not front.any():
            continue
        u = cam.cx + cam.fx * (to_cam[:, 0] / np.maximum(depth, 1e-9))
        v = cam.cy + cam.fy * (to_cam[:, 1] / np.maximum(depth, 1e-9))
        inside = front & (u >= 0) & (u < cam.width) & (v >= 0) & (v < cam.height)
        take = inside & ~assigned
        if not take.any():
            continue
        raw = Image.open(path).convert("RGB")
        if raw.size != (cam.width, cam.height):
            raw = raw.resize((cam.width, cam.height), Image.BILINEAR)
        pixels = np.asarray(raw, dtype=np.uint8)
        px = np.clip(u[take].astype(np.int64), 0, cam.width - 1)
        py = np.clip(v[take].astype(np.int64), 0, cam.height - 1)
        colours[take] = pixels[py, px].astype(np.float32) / 255.0
        assigned |= take
        if assigned.all():
            break

    if not assigned.all():
        _, nearest = tree.query(points[~assigned], k=1)
        colours[~assigned] = sparse_colour[nearest]
    return colours


def _splat_depth(
    model: SparseModel,
    image: ColmapImage,
    sparse: np.ndarray,
    scale: int,
    radius_px: float,
) -> tuple[np.ndarray, np.ndarray, int, int] | None:
    """Project proven points into a view and fill a sparse depth buffer."""
    cam = model.cameras.get(image.camera_id)
    if cam is None:
        return None
    rot = image.rotation_w2c()
    to_cam = (sparse - np.asarray(image.center(), dtype=np.float64)) @ rot.T
    depth = to_cam[:, 2]
    front = depth > 1e-6
    if front.sum() < 4:
        return None
    u = cam.cx + cam.fx * (to_cam[:, 0] / np.maximum(depth, 1e-9))
    v = cam.cy + cam.fy * (to_cam[:, 1] / np.maximum(depth, 1e-9))
    inside = front & (u >= 0) & (u < cam.width) & (v >= 0) & (v < cam.height)
    if inside.sum() < 4:
        return None

    width = max(2, cam.width // scale)
    height = max(2, cam.height // scale)
    buffer = np.full((height, width), np.inf, dtype=np.float32)
    pu = np.clip((u[inside] / scale).astype(np.int64), 0, width - 1)
    pv = np.clip((v[inside] / scale).astype(np.int64), 0, height - 1)
    np.minimum.at(buffer, (pv, pu), depth[inside].astype(np.float32))

    known = np.isfinite(buffer)
    if known.sum() < 4:
        return None
    distance, indices = distance_transform_edt(~known, return_indices=True)
    filled = buffer[tuple(indices)]
    mask = distance <= max(0.5, radius_px)
    anchor = np.where(mask, filled, 0.0).astype(np.float32)
    return anchor, np.asarray(image.center(), dtype=np.float64), width, height


def _image_pixels(path: Path, cam: Any, width: int, height: int) -> np.ndarray:
    raw = Image.open(path).convert("RGB")
    if raw.size != (cam.width, cam.height):
        raw = raw.resize((cam.width, cam.height), Image.BILINEAR)
    if (width, height) != (cam.width, cam.height):
        raw = raw.resize((width, height), Image.BILINEAR)
    return np.asarray(raw, dtype=np.float32).reshape(-1, 3) / 255.0


def densify(
    model: SparseModel,
    images_dir: Path,
    config: DensifyConfig | None = None,
) -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
    """Interpolate and imprint proven surface. Returns (points, colours, notes)."""
    config = config or DensifyConfig()
    images_dir = Path(images_dir)
    sparse = model.points.astype(np.float64)
    if len(sparse) < 20:
        return (np.zeros((0, 3), np.float32), np.zeros((0, 3), np.uint8),
                {"reason": f"only {len(sparse)} proven points; nothing to densify from"})

    sparse_colour = model.colors.astype(np.float32) / 255.0
    diagonal = float(np.linalg.norm(sparse.max(axis=0) - sparse.min(axis=0))) or 1.0
    budget = int(min(config.max_points, max(len(sparse), len(sparse) * config.target_ratio)))
    notes: dict[str, Any] = {"sparse_points": int(len(sparse)), "budget": budget,
                             "diagonal": round(diagonal, 3)}

    # 1. interpolation: the proven surface, filled in between its own samples
    tree = cKDTree(sparse)
    spacing = max(config.spacing * diagonal, 1e-6)
    steps = np.arange(-1.0, 1.01, 0.5)
    offsets = np.array([[a, b, c] for a in steps for b in steps for c in steps]) * spacing
    offsets = offsets[np.linalg.norm(offsets, axis=1) <= spacing * 1.01]
    candidates = (sparse[:, None, :] + offsets[None, :, :]).reshape(-1, 3)
    distance, _ = tree.query(candidates, k=1)
    inside = distance < spacing * 0.55
    interp_points = candidates[inside]
    notes["interpolated"] = int(inside.sum())

    # 1b. a lone stray proved point (a triangulation slip) would otherwise stretch
    # the bounds and swallow the real surface in the voxel grid downstream.
    if len(interp_points):
        centre = np.median(sparse, axis=0)
        reach = np.linalg.norm(interp_points - centre, axis=1)
        limit = float(np.percentile(reach, 99.5))
        keep = reach <= limit
        interp_points = interp_points[keep]
        notes["trimmed_strays"] = int((~keep).sum())
    interp_colour = _sample_colours(
        interp_points, images_dir, model, tree, sparse_colour, config.max_colour_views
    )
    notes["interpolated_colour"] = "sampled from source images"

    # 2. imprint: project each view's image plane onto the proven surface
    rendered_points: list[np.ndarray] = []
    rendered_colour: list[np.ndarray] = []
    tolerance = config.on_surface * diagonal
    ordered = sorted(model.images.values(), key=lambda i: i.name)
    for image in ordered:
        path = images_dir / image.name
        if not path.exists():
            continue
        cam = model.cameras.get(image.camera_id)
        if cam is None:
            continue
        splat = _splat_depth(model, image, sparse, config.working_scale, radius_px=1.5)
        if splat is None:
            continue
        anchor_depth, origin, width, height = splat
        rays, _, _, _ = _view_rays(model, image, config.working_scale)
        hit = anchor_depth.reshape(-1) > 0
        if not hit.any():
            continue
        world = origin + rays[hit] * anchor_depth.reshape(-1)[hit, None]
        # Keep only imprints that really sit on measured surface.
        d2, _ = tree.query(world, k=1)
        ok = d2 < tolerance
        if not ok.any():
            continue
        pixels = _image_pixels(path, cam, width, height)
        rendered_points.append(world[ok])
        rendered_colour.append(pixels[hit][ok])
    if rendered_points:
        imprint_points = np.concatenate(rendered_points)
        imprint_colour = np.concatenate(rendered_colour)
    else:
        imprint_points = np.zeros((0, 3))
        imprint_colour = np.zeros((0, 3), np.float32)
    notes["imprinted"] = int(len(imprint_points))

    points = np.concatenate([interp_points, imprint_points]) if len(imprint_points) else interp_points
    colours = np.concatenate([interp_colour, imprint_colour]) if len(imprint_points) else interp_colour
    if len(points) == 0:
        return (np.zeros((0, 3), np.float32), np.zeros((0, 3), np.uint8), notes)

    voxel = max(diagonal / 1500.0, 1e-6)
    keys = np.floor(points / voxel).astype(np.int64)
    _, first = np.unique(keys, axis=0, return_index=True)
    points, colours = points[first], colours[first]
    if len(points) > budget:
        pick = np.random.default_rng(0).choice(len(points), budget, replace=False)
        points, colours = points[pick], colours[pick]
    notes["final"] = int(len(points))
    return (points.astype(np.float32), (np.clip(colours, 0.0, 1.0) * 255).astype(np.uint8), notes)


def spread_ratio(points: np.ndarray, centres: Sequence[Sequence[float]]) -> float:
    """Point-cloud diagonal divided by how far the cameras actually moved.

    Healthy reconstructions land in the same order of magnitude; a collapsed solve
    crams every point into a dot while the cameras still walked metres apart.
    """
    points = np.asarray(points, dtype=np.float64)
    centres = np.asarray(centres, dtype=np.float64)
    if len(points) < 2 or len(centres) < 2:
        return 0.0
    point_diagonal = float(np.linalg.norm(points.max(axis=0) - points.min(axis=0)))
    camera_span = float(np.linalg.norm(centres.max(axis=0) - centres.min(axis=0)))
    if camera_span <= 1e-9:
        return 0.0
    return point_diagonal / camera_span


def trim_outliers(
    points: np.ndarray,
    colours: np.ndarray,
    sparse: np.ndarray,
    percentile: float = 95.0,
) -> tuple[np.ndarray, np.ndarray, int]:
    """Drop points far from the core of the proven cloud.

    Triangulation occasionally slips a point (or small stray cluster) metres off
    the object while keeping a low reprojection error, and even 2-3% such points
    stretch the bounds enough that regular filters and camera framing fail.
    """
    if len(points) == 0 or len(sparse) == 0:
        return points, colours, 0
    centre = np.median(sparse, axis=0)
    reach = np.linalg.norm(sparse - centre, axis=1)
    pct_limit = float(np.percentile(reach, percentile)) * 1.35
    if len(reach) >= 20:
        med = float(np.median(reach))
        mad = float(np.median(np.abs(reach - med))) * 1.4826
        if mad > 1e-9 and med > 1e-9:
            mad_limit = med + max(mad * 5.0, med * 1.5)
            limit = min(pct_limit, mad_limit)
        else:
            limit = pct_limit
    else:
        limit = pct_limit
    distance = np.linalg.norm(points - centre, axis=1)
    keep = distance <= max(limit, 1e-9)
    return points[keep], colours[keep], int((~keep).sum())
