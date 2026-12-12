"""Monocular depth as a clearly-labelled *hypothesis* layer.

Depth Anything V2 predicts a single-image depth field. It is not a measurement:
it has no metric scale and it has never seen this scene's geometry. ATLAS uses it
only to fill regions that structure from motion could not observe, and it fits the
prediction to the cameras' own proven points so that the two agree where they
overlap.

Hard rules enforced here:
* no network access and no automatic download - ``local_files_only=True`` and a
  filesystem check before anything is imported
* output is returned separately and marked ``role="hypothesis"``,
  ``georeferenced=False``; it is never concatenated into the SfM cloud and never
  feeds back into reconstruction
* ``scale_status`` says "relative, fitted to sfm" because the affine fit is
  per-scene and carries no absolute units

Licence: Depth Anything V2 *Small* is Apache-2.0. Base/Large/Giant are CC-BY-NC
and are deliberately not supported.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from scipy.spatial import cKDTree

from ..reconstruction.parsing import Camera, Image, SparseModel

MODEL_NAME = "depth-anything-v2-small"
LICENCE = "Apache-2.0"


@dataclass
class MonoDepthConfig:
    max_views: int = 6
    points_per_view: int = 20_000
    max_side: int = 518
    min_depth: float = 1e-4
    max_depth: float = 1e4
    min_fit_points: int = 30
    min_fit_inliers: int = 12
    unseen_radius: float = 0.02   # fraction of the scene diagonal
    seed: int = 0


@dataclass
class MonoDepthResult:
    status: str
    reason: str = ""
    points: np.ndarray = field(default_factory=lambda: np.zeros((0, 3), np.float32))
    colours: np.ndarray = field(default_factory=lambda: np.zeros((0, 3), np.uint8))
    report: dict[str, Any] = field(default_factory=dict)

    def manifest(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "reason": self.reason,
            "model": MODEL_NAME,
            "licence": LICENCE,
            "role": "hypothesis",
            "georeferenced": False,
            "scale_status": "relative, fitted to sfm",
            "points": int(len(self.points)),
            **self.report,
        }


def depth_available(model_path: Path | None, settings: Any = None) -> tuple[bool, str]:
    """Probe imports and the local checkpoint, never the network."""
    path = _resolve_model_path(model_path, settings)
    if path is None:
        return False, "no model path configured (set ATLAS_DEPTH_MODEL)"
    if not path.exists():
        return False, (
            f"Depth Anything V2 Small is not installed at {path}; fetch it once into "
            "the models directory. ATLAS never downloads it automatically."
        )
    try:
        import torch  # noqa: F401
    except Exception as exc:  # pragma: no cover - import guard
        return False, f"torch not importable: {type(exc).__name__}: {exc}"
    try:
        import transformers  # noqa: F401
    except Exception as exc:  # pragma: no cover - import guard
        return False, f"transformers not importable: {type(exc).__name__}: {exc}"
    return True, f"Depth Anything V2 Small at {path}"


def _resolve_model_path(model_path: Path | None, settings: Any) -> Path | None:
    if model_path is not None:
        return Path(model_path)
    if settings is not None:
        value = getattr(settings, "depth_model", None)
        if value:
            return Path(value)
    return None


class DepthAnythingV2Estimator:
    """Thin wrapper that loads a local transformers snapshot lazily."""

    def __init__(self, model_path: Path, device: str | None = None):
        self.model_path = Path(model_path)
        self.device_name = device
        self._processor: Any = None
        self._model: Any = None
        self._torch: Any = None
        self._device: Any = None
        self._error: str | None = None

    def available(self) -> tuple[bool, str]:
        return depth_available(self.model_path, None)

    def load(self) -> None:
        if self._model is not None:
            return
        if self._error:
            raise RuntimeError(self._error)
        try:
            import torch
            from transformers import AutoImageProcessor, AutoModelForDepthEstimation

            processor = AutoImageProcessor.from_pretrained(str(self.model_path), local_files_only=True)
            model = AutoModelForDepthEstimation.from_pretrained(str(self.model_path), local_files_only=True)
            device = torch.device(self.device_name or ("cuda" if torch.cuda.is_available() else "cpu"))
            model = model.to(device).eval()
        except Exception as exc:
            self._error = f"failed to load Depth Anything V2 Small: {type(exc).__name__}: {exc}"
            raise RuntimeError(self._error)
        self._torch, self._processor, self._model, self._device = torch, processor, model, device

    def estimate(self, image: Any) -> np.ndarray:
        """Return an HxW prediction at the input image's resolution.

        Values are the model's raw relative field. Orientation is resolved by the
        affine fit against proven geometry, so we deliberately do not bake in an
        assumption about whether higher means nearer or farther.
        """
        self.load()
        import torch

        image = image.convert("RGB")
        inputs = self._processor(images=image, return_tensors="pt").to(self._device)
        with torch.no_grad():
            outputs = self._model(**inputs)
        prediction = outputs.predicted_depth
        if prediction.ndim == 2:
            prediction = prediction.unsqueeze(0).unsqueeze(0)
        elif prediction.ndim == 3:
            prediction = prediction.unsqueeze(1)
        prediction = torch.nn.functional.interpolate(
            prediction, size=(image.size[1], image.size[0]), mode="bicubic", align_corners=False
        )
        return prediction.squeeze().detach().cpu().numpy().astype(np.float32)


class NullMonoDepth:
    status = "unavailable"

    def estimate(self) -> MonoDepthResult:
        return MonoDepthResult("unavailable", "monocular depth disabled")


def fit_depth_to_sfm(
    prediction: np.ndarray,
    camera: Camera,
    image: Image,
    sparse_points: np.ndarray,
    min_points: int = 30,
    min_inliers: int = 12,
) -> dict[str, Any] | None:
    """Robust affine fit of raw prediction to camera-space depth.

    Returns ``{"a", "b", "inliers", "samples", "rmse"}`` or ``None`` when too few
    proven points project into this view.
    """
    height, width = prediction.shape[:2]
    if height < 2 or width < 2 or len(sparse_points) == 0:
        return None
    rot = image.rotation_w2c()
    to_cam = (sparse_points - np.asarray(image.center(), dtype=np.float64)) @ rot.T
    depth = to_cam[:, 2]
    front = depth > 1e-6
    to_cam = to_cam[front]
    depth = depth[front]
    if len(depth) < min_points:
        return None
    u = camera.cx + camera.fx * (to_cam[:, 0] / depth)
    v = camera.cy + camera.fy * (to_cam[:, 1] / depth)
    # Prediction was resized to image resolution; cameras describe that resolution.
    for _ in range(2):
        scale_x = width / max(camera.width, 1e-9)
        scale_y = height / max(camera.height, 1e-9)
        px = np.clip((u * scale_x).astype(np.int64), 0, width - 1)
        py = np.clip((v * scale_y).astype(np.int64), 0, height - 1)
        sample = prediction[py, px].astype(np.float64)
        finite = np.isfinite(sample) & np.isfinite(depth) & (depth > 1e-6)
        if finite.sum() < min_points:
            return None
        sample, target = sample[finite], depth[finite]
        a, b, inliers, rmse = _robust_affine(sample, target)
        mode = "linear"

        # Depth Anything V2 outputs relative inverse depth (disparity); also test
        # fitting 1/depth = a*pred + b and pick whichever fits the SfM depths better.
        inv_a, inv_b, inv_inliers, inv_rmse = _robust_affine(sample, 1.0 / target)
        if inv_a is not None and inv_inliers >= min_inliers:
            denom = inv_a * sample + inv_b
            good_inv = denom > 1e-6
            if good_inv.sum() >= min_inliers:
                pred_inv_d = np.where(good_inv, 1.0 / np.maximum(denom, 1e-6), np.nan)
                err_inv = np.abs(target[good_inv] - pred_inv_d[good_inv])
                inv_depth_rmse = float(np.sqrt(np.mean(err_inv ** 2)))
                if a is None or (inv_depth_rmse < rmse and inv_inliers >= min_inliers):
                    a, b, inliers, rmse, mode = inv_a, inv_b, inv_inliers, inv_depth_rmse, "inverse"

        if a is None:
            return None
        if inliers >= min_inliers:
            break
    if inliers < min_inliers:
        return None
    med_depth = float(np.median(target))
    target_var = float(np.var(target))
    if med_depth > 1e-6 and rmse > 0.4 * med_depth:
        return None
    if med_depth > 1e-6 and float(np.std(target)) > 0.05 * med_depth and target_var > 1e-9:
        if (rmse * rmse) > 0.85 * target_var:
            return None
    d_lo = max(1e-4, float(np.percentile(target, 2)) * 0.4)
    d_hi = float(np.percentile(target, 98)) * 1.6
    return {
        "a": float(a),
        "b": float(b),
        "mode": mode,
        "inliers": int(inliers),
        "samples": int(finite.sum()),
        "rmse": float(rmse),
        "depth_min": d_lo,
        "depth_max": max(d_lo * 2.0, d_hi),
    }


def _robust_affine(pred: np.ndarray, target: np.ndarray) -> tuple[float | None, float, int, float]:
    keep = np.ones(len(pred), dtype=bool)
    a = b = 0.0
    for _ in range(4):
        if keep.sum() < 4:
            return None, 0.0, 0, 0.0
        x, y = pred[keep], target[keep]
        design = np.stack([x, np.ones_like(x)], axis=1)
        try:
            solution, *_ = np.linalg.lstsq(design, y, rcond=None)
        except np.linalg.LinAlgError:
            return None, 0.0, 0, 0.0
        a, b = float(solution[0]), float(solution[1])
        residual = np.abs(target - (a * pred + b))
        median = np.median(residual)
        mad = np.median(np.abs(residual - median)) or 1e-9
        threshold = median + 3.0 * 1.4826 * mad
        new_keep = residual <= max(threshold, 1e-9)
        if new_keep.sum() == keep.sum():
            keep = new_keep
            break
        keep = new_keep
    residual = target[keep] - (a * pred[keep] + b)
    rmse = float(np.sqrt(np.mean(residual ** 2))) if len(residual) else 0.0
    return a, b, int(keep.sum()), rmse


def _camera_rays(camera: Camera, width: int, height: int) -> np.ndarray:
    uu, vv = np.meshgrid(np.arange(width) + 0.5, np.arange(height) + 0.5)
    xs = (uu.ravel() * (camera.width / width) - camera.cx) / camera.fx
    ys = (vv.ravel() * (camera.height / height) - camera.cy) / camera.fy
    rays = np.stack([xs, ys, np.ones_like(xs)], axis=1)
    return rays


def build_mono_depth(
    model: SparseModel,
    images_dir: Path,
    config: MonoDepthConfig | None = None,
    model_path: Path | None = None,
    settings: Any = None,
    on_progress: Any = None,
) -> MonoDepthResult:
    """Estimate a hypothesis-only cloud for regions SfM could not see."""
    config = config or MonoDepthConfig()
    images_dir = Path(images_dir)
    available, reason = depth_available(model_path, settings)
    if not available:
        return MonoDepthResult("unavailable", reason)
    path = _resolve_model_path(model_path, settings)
    estimator = DepthAnythingV2Estimator(path)
    sparse = model.points.astype(np.float64)
    if len(sparse) < config.min_fit_points:
        return MonoDepthResult("skipped", f"only {len(sparse)} proven points to fit against")

    diagonal = float(np.linalg.norm(sparse.max(axis=0) - sparse.min(axis=0))) or 1.0
    unseen_radius = max(config.unseen_radius * diagonal, 1e-6)
    tree = cKDTree(sparse)

    ordered = sorted(model.images.values(), key=lambda i: (i.name, i.image_id))
    selected = _select_views(ordered, sparse, tree, config.max_views)
    all_points: list[np.ndarray] = []
    all_colour: list[np.ndarray] = []
    views: list[dict[str, Any]] = []
    fitted = 0
    rng = np.random.default_rng(config.seed)

    for index, image in enumerate(selected):
        if on_progress:
            on_progress("mono_depth", (index + 1) / max(1, len(selected)),
                        f"mono-depth hypothesis view {index + 1}/{len(selected)}")
        image_path = images_dir / image.name
        if not image_path.exists():
            continue
        camera = model.cameras.get(image.camera_id)
        if camera is None:
            continue
        from PIL import Image as PILImage

        raw = PILImage.open(image_path).convert("RGB")
        if raw.size != (camera.width, camera.height):
            raw = raw.resize((camera.width, camera.height), PILImage.BILINEAR)
        try:
            prediction = estimator.estimate(raw)
        except Exception as exc:  # keep going with other views
            views.append({"image": image.name, "status": "error", "reason": f"{type(exc).__name__}: {exc}"})
            continue
        fit = fit_depth_to_sfm(prediction, camera, image, sparse,
                               config.min_fit_points, config.min_fit_inliers)
        if fit is None:
            views.append({"image": image.name, "status": "no-fit"})
            continue
        fitted += 1
        step = max(1, int(np.sqrt(prediction.size / max(config.points_per_view, 1))))
        prediction_small = prediction[::step, ::step]
        h, w = prediction_small.shape
        rays = _camera_rays(camera, w, h) @ image.rotation_w2c().T
        rays /= np.linalg.norm(rays, axis=1, keepdims=True)
        raw_pred = prediction_small.ravel().astype(np.float64)
        if fit.get("mode") == "inverse":
            denom = fit["a"] * raw_pred + fit["b"]
            depth = np.where(denom > 1e-6, 1.0 / np.maximum(denom, 1e-6), np.nan)
        else:
            depth = fit["a"] * raw_pred + fit["b"]
        d_min = max(config.min_depth, float(fit.get("depth_min", config.min_depth)))
        d_max = min(config.max_depth, float(fit.get("depth_max", config.max_depth)))
        valid = np.isfinite(depth) & (depth > d_min) & (depth < d_max)
        origin = np.asarray(image.center(), dtype=np.float64)
        world = origin + rays[valid] * depth[valid, None]
        # Only keep pixels whose ray did not already hit measured geometry.
        distance, _ = tree.query(world, k=1)
        unseen = distance > unseen_radius
        world = world[unseen]
        if len(world) == 0:
            views.append({"image": image.name, "status": "covered", **{k: fit[k] for k in ("inliers", "samples", "rmse")}})
            continue
        colours = np.asarray(raw.resize((w, h), PILImage.BILINEAR), dtype=np.uint8).reshape(-1, 3)[valid][unseen]
        all_points.append(world.astype(np.float32))
        all_colour.append(colours)
        views.append({
            "image": image.name, "status": "filled", "points": int(len(world)),
            "a": fit["a"], "b": fit["b"], "inliers": fit["inliers"],
            "samples": fit["samples"], "rmse": fit["rmse"],
        })

    if not all_points:
        return MonoDepthResult(
            "ok", "no unseen regions left to fill", report={"fitted_views": fitted, "views": views}
        )
    points = np.concatenate(all_points)
    colours = np.concatenate(all_colour)
    if len(points) > config.points_per_view * max(1, fitted):
        keep = rng.choice(len(points), config.points_per_view * max(1, fitted), replace=False)
        points, colours = points[keep], colours[keep]
    return MonoDepthResult(
        "ok",
        "",
        points=points,
        colours=colours,
        report={
            "fitted_views": fitted,
            "requested_views": len(selected),
            "views": views,
            "fit": "affine on projected SfM points, robust trimmed",
        },
    )


def _select_views(images: list[Image], sparse: np.ndarray, tree: cKDTree, limit: int) -> list[Image]:
    """Prefer views whose camera sees the most proven points; dedupe near camps."""
    if len(images) <= limit:
        return images
    scores: list[tuple[float, Image]] = []
    for image in images:
        distance, _ = tree.query(np.asarray(image.center(), dtype=np.float64), k=1)
        # A view farther from the cloud is more likely to cover new area, but we
        # still want overlapping frames for the fit; rank by seen-point count.
        rot = image.rotation_w2c()
        to_cam = (sparse - np.asarray(image.center(), dtype=np.float64)) @ rot.T
        front = to_cam[:, 2] > 1e-6
        seen = int(front.sum())
        nearest = float(np.asarray(distance).reshape(-1)[0])
        scores.append((seen + 1.0 / (1.0 + nearest), image))
    scores.sort(key=lambda item: item[0], reverse=True)
    return [image for _, image in scores[:limit]]
