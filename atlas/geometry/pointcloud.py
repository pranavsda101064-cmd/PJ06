"""Point-cloud processing in NumPy with an optional Open3D fast path.

Open3D is used when importable (better filtering, faster voxel grids); otherwise
these NumPy implementations keep the pipeline working on a Jetson where an
Open3D aarch64 wheel may not exist. Both paths are pure functions on arrays so
results can be verified against each other.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

try:
    import open3d as o3d  # type: ignore

    HAS_OPEN3D = True
except Exception:  # pragma: no cover
    o3d = None  # type: ignore
    HAS_OPEN3D = False


@dataclass
class CloudStats:
    count: int
    bounds_min: list[float]
    bounds_max: list[float]
    extent: list[float]
    diagonal: float

    def as_dict(self) -> dict:
        return {
            "count": self.count,
            "bounds_min": self.bounds_min,
            "bounds_max": self.bounds_max,
            "extent": self.extent,
            "diagonal": round(self.diagonal, 6),
        }


def bounds(points: np.ndarray) -> CloudStats:
    pts = np.asarray(points, dtype=np.float64)
    if pts.size == 0:
        return CloudStats(0, [0, 0, 0], [0, 0, 0], [0, 0, 0], 0.0)
    lo = pts.min(axis=0)
    hi = pts.max(axis=0)
    extent = hi - lo
    return CloudStats(
        count=int(pts.shape[0]),
        bounds_min=[round(float(v), 6) for v in lo],
        bounds_max=[round(float(v), 6) for v in hi],
        extent=[round(float(v), 6) for v in extent],
        diagonal=float(np.linalg.norm(extent)),
    )


def robust_bounds(points: np.ndarray, low_pct: float = 2.0, high_pct: float = 98.0) -> CloudStats:
    """Bounds computed from central percentiles so stray points cannot skew scale."""
    pts = np.asarray(points, dtype=np.float64)
    if pts.size == 0:
        return CloudStats(0, [0, 0, 0], [0, 0, 0], [0, 0, 0], 0.0)
    if len(pts) < 10:
        return bounds(pts)
    lo = np.percentile(pts, low_pct, axis=0)
    hi = np.percentile(pts, high_pct, axis=0)
    extent = np.maximum(hi - lo, 1e-6)
    return CloudStats(
        count=int(pts.shape[0]),
        bounds_min=[round(float(v), 6) for v in lo],
        bounds_max=[round(float(v), 6) for v in hi],
        extent=[round(float(v), 6) for v in extent],
        diagonal=float(np.linalg.norm(extent)),
    )


def remove_non_finite(points: np.ndarray, colors: np.ndarray | None) -> tuple[np.ndarray, np.ndarray | None]:
    mask = np.isfinite(points).all(axis=1)
    pts = points[mask]
    cols = colors[mask] if colors is not None and len(colors) == len(points) else None
    return pts, cols


def voxel_downsample(points: np.ndarray, colors: np.ndarray | None, voxel_size: float) -> tuple[np.ndarray, np.ndarray | None]:
    """Average points that fall in the same grid cell."""
    if voxel_size <= 0 or len(points) == 0:
        return points, colors
    if HAS_OPEN3D:
        pcd = o3d.geometry.PointCloud()
        pcd.points = o3d.utility.Vector3dVector(np.asarray(points, dtype=np.float64))
        if colors is not None:
            pcd.colors = o3d.utility.Vector3dVector(np.asarray(colors, dtype=np.float64) / 255.0)
        down = pcd.voxel_down_sample(voxel_size)
        pts = np.asarray(down.points, dtype=np.float32)
        cols = None
        if colors is not None and len(down.colors):
            cols = np.clip(np.asarray(down.colors) * 255.0, 0, 255).astype(np.uint8)
        return pts, cols

    keys = np.floor(np.asarray(points, dtype=np.float64) / voxel_size).astype(np.int64)
    _, inverse, counts = np.unique(keys, axis=0, return_inverse=True, return_counts=True)
    out_pts = np.zeros((len(counts), 3), dtype=np.float64)
    np.add.at(out_pts, inverse.ravel(), np.asarray(points, dtype=np.float64))
    out_pts /= counts[:, None]
    out_cols = None
    if colors is not None:
        out_cols = np.zeros((len(counts), 3), dtype=np.float64)
        np.add.at(out_cols, inverse.ravel(), np.asarray(colors, dtype=np.float64))
        out_cols = np.clip(out_cols / counts[:, None], 0, 255).astype(np.uint8)
    return out_pts.astype(np.float32), out_cols


def statistical_outlier_removal(points: np.ndarray, colors: np.ndarray | None,
                                nb_neighbors: int = 16, std_ratio: float = 2.0) -> tuple[np.ndarray, np.ndarray | None, int]:
    """Drop points whose mean k-NN distance exceeds mean + std_ratio * std.

    Uses Open3D when available; otherwise uses scipy cKDTree k-NN distances
    (matching Open3D's algorithm without dropping valid voxelized points).
    """
    if len(points) < nb_neighbors + 1:
        return points, colors, 0
    if HAS_OPEN3D:
        pcd = o3d.geometry.PointCloud()
        pcd.points = o3d.utility.Vector3dVector(np.asarray(points, dtype=np.float64))
        _, keep = pcd.remove_statistical_outlier(nb_neighbors=nb_neighbors, std_ratio=std_ratio)
        keep_idx = np.asarray(keep, dtype=np.int64)
        removed = len(points) - len(keep_idx)
        cols = colors[keep_idx] if colors is not None else None
        return np.asarray(points, dtype=np.float32)[keep_idx], cols, removed

    from scipy.spatial import cKDTree

    pts = np.asarray(points, dtype=np.float64)
    k = min(nb_neighbors + 1, len(pts))
    dists, _ = cKDTree(pts).query(pts, k=k)
    mean_d = dists[:, 1:].mean(axis=1)
    threshold = float(mean_d.mean() + std_ratio * mean_d.std())
    keep_mask = mean_d <= max(threshold, 1e-9)
    removed = int((~keep_mask).sum())
    cols = colors[keep_mask] if colors is not None else None
    return np.asarray(points, dtype=np.float32)[keep_mask], cols, removed


def world_to_topdown(points: np.ndarray) -> np.ndarray:
    """Project world points onto the horizontal (XY) plane.

    COLMAP world frames have no gravity constraint, so ATLAS first estimates a
    vertical axis from camera up vectors and projects along it; this helper is
    the simple XY projection used when no orientation is available.
    """
    if len(points) == 0:
        return np.zeros((0, 3), dtype=np.float32)
    pts = np.asarray(points, dtype=np.float32)
    return np.stack([pts[:, 0], pts[:, 1], np.zeros(len(pts), dtype=np.float32)], axis=1)


def pack_for_browser(points: np.ndarray, colors: np.ndarray | None,
                     max_points: int = 1_500_000) -> tuple[bytes, int]:
    """Pack to an interleaved binary blob: float32 xyz + uint8 rgb per point."""
    pts = np.asarray(points, dtype=np.float32)
    if len(pts) > max_points:
        step = int(np.ceil(len(pts) / max_points))
        pts = pts[::step]
        colors = colors[::step] if colors is not None else None
    if colors is None:
        colors = np.full((len(pts), 3), 200, dtype=np.uint8)
    colors = np.asarray(colors, dtype=np.uint8)
    xyz = pts.astype("<f4", copy=False)
    rgb = colors.astype("u1", copy=False)
    blob = np.empty(len(xyz), dtype=[("p", "<f4", 3), ("c", "u1", 3)])
    blob["p"] = xyz
    blob["c"] = rgb
    return blob.tobytes(), int(len(pts))


def estimate_up_axis(rotations_c2w: list[np.ndarray]) -> np.ndarray:
    """Estimate the world 'up' direction from camera up-vectors.

    Camera space is +Y down, so the camera's up in world is -R_c2w[:,1].
    The dominant direction of those vectors is the world vertical.
    """
    if not rotations_c2w:
        return np.array([0.0, 0.0, 1.0])
    ups = np.array([-np.asarray(r, dtype=np.float64)[:, 1] for r in rotations_c2w])
    noon = ups.sum(axis=0)
    norm = np.linalg.norm(noon)
    if norm < 1e-6:
        # Use principal direction instead
        _, _, vt = np.linalg.svd(ups, full_matrices=False)
        noon = vt[0]
        norm = np.linalg.norm(noon) or 1.0
    return noon / norm
