"""Geometry for a trackside capture.

A capture of rolling stock is a sequence of views along one axis. This module
recovers that axis from the reconstructed camera centres, converts positions into
a chainage, and establishes a relative height datum for clearance measurements.

Everything here is expressed in reconstruction units. No function in this module
returns or implies metres, and nothing assumes the reconstruction is level.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

# Below this variance ratio the capture is not a linear pass and chainage is not
# meaningful. The caller gets None and must degrade to unordered stations.
MIN_LINEARITY = 0.70


@dataclass(frozen=True)
class TrackFrame:
    """An orthonormal frame along the capture axis."""

    origin: np.ndarray     # (3,) reference point on the axis
    axis: np.ndarray       # (3,) unit vector in the direction of travel
    lateral: np.ndarray    # (3,) unit vector, right-hand side of travel
    up: np.ndarray         # (3,) unit vector, derived from the up hint
    linearity: float       # 0..1, how well the cameras lie on one line
    camera_count: int
    method: str

    def chainage(self, points: np.ndarray) -> np.ndarray:
        p = np.atleast_2d(np.asarray(points, dtype=np.float64))
        return (p - self.origin) @ self.axis

    def height(self, points: np.ndarray) -> np.ndarray:
        p = np.atleast_2d(np.asarray(points, dtype=np.float64))
        return (p - self.origin) @ self.up

    def lateral_offset(self, points: np.ndarray) -> np.ndarray:
        p = np.atleast_2d(np.asarray(points, dtype=np.float64))
        return (p - self.origin) @ self.lateral

    def describe(self) -> dict:
        return {
            "method": self.method,
            "linearity": round(float(self.linearity), 4),
            "camera_count": int(self.camera_count),
            "axis": [round(float(v), 6) for v in self.axis],
            "up": [round(float(v), 6) for v in self.up],
            "units": "reconstruction_units",
        }


def _unit(v: np.ndarray) -> np.ndarray:
    n = float(np.linalg.norm(v))
    return v / n if n > 1e-12 else v


def estimate_track_frame(
    camera_centres: np.ndarray,
    up_hint: np.ndarray | None = None,
    origin: np.ndarray | None = None,
) -> TrackFrame | None:
    """Fit a travel axis to the camera centres.

    Returns None when the cameras do not lie close enough to a single line, which
    is the honest answer for a hand-held capture that wanders around a yard.
    """
    pts = np.asarray(camera_centres, dtype=np.float64)
    if pts.ndim != 2 or pts.shape[0] < 3:
        return None

    centroid = pts.mean(axis=0)
    centred = pts - centroid
    # Camera centres are the observations; their principal direction is the path
    # the operator walked, which for trackside capture is the track direction.
    _, singular, vt = np.linalg.svd(centred, full_matrices=False)
    variance = singular ** 2
    total = float(variance.sum())
    if total <= 1e-12:
        return None
    linearity = float(variance[0] / total)
    if linearity < MIN_LINEARITY:
        return None

    axis = _unit(vt[0])
    # Deterministic sign: point from the earliest camera towards the latest.
    if float((pts[-1] - pts[0]) @ axis) < 0:
        axis = -axis

    hint = np.array([0.0, 1.0, 0.0]) if up_hint is None else np.asarray(up_hint, dtype=np.float64)
    up = np.asarray(hint, dtype=np.float64)
    if float(np.linalg.norm(up)) < 1e-9:
        up = np.array([0.0, 1.0, 0.0])
    up = _unit(up - axis * float(up @ axis))
    if float(np.linalg.norm(up)) < 1e-9:
        # Up hint parallel to the axis: pick any perpendicular so the frame stays
        # orthonormal, and say so.
        fallback = np.array([1.0, 0.0, 0.0]) if abs(axis[0]) < 0.9 else np.array([0.0, 0.0, 1.0])
        up = _unit(fallback - axis * float(fallback @ axis))
        method = "pca-on-camera-centres; up hint parallel to axis, arbitrary perpendicular used"
    else:
        method = "pca-on-camera-centres; up taken from supplied hint projected orthogonal to axis"
    lateral = _unit(np.cross(up, axis))

    start = np.asarray(origin, dtype=np.float64) if origin is not None else pts[0]
    frame = TrackFrame(
        origin=start, axis=axis, lateral=lateral, up=up,
        linearity=linearity, camera_count=int(pts.shape[0]), method=method,
    )
    return frame


@dataclass(frozen=True)
class Datum:
    """A relative height reference, chosen from observed points."""

    offset: float          # height of the reference in frame coordinates
    percentile: float
    sample_count: int
    method: str
    units: str = "reconstruction_units"

    def clearance(self, frame: TrackFrame, points: np.ndarray) -> np.ndarray:
        return frame.height(points) - self.offset

    def describe(self) -> dict:
        return {
            "offset": round(float(self.offset), 4),
            "percentile": self.percentile,
            "sample_count": int(self.sample_count),
            "method": self.method,
            "units": self.units,
            "note": "relative to reconstructed points, not to the top of rail",
        }


def estimate_datum(
    points: np.ndarray,
    frame: TrackFrame,
    percentile: float = 2.0,
    min_points: int = 200,
) -> Datum | None:
    """Take a low percentile of the point cloud as the working ground datum.

    A trackside cloud includes ballast, rails and the vehicle. The lowest few
    percent of heights is the stable part of that distribution and serves as a
    repeatable reference between inspections.
    """
    pts = np.asarray(points, dtype=np.float64)
    if pts.ndim != 2 or pts.shape[0] < min_points:
        return None
    heights = frame.height(pts)
    heights = heights[np.isfinite(heights)]
    if heights.size < min_points:
        return None
    offset = float(np.percentile(heights, percentile))
    return Datum(
        offset=offset,
        percentile=float(percentile),
        sample_count=int(heights.size),
        method=f"p{percentile:g} percentile of reconstructed point heights",
    )


def chainage_gaps(chainage: np.ndarray, gap_ratio: float = 2.5) -> list[int]:
    """Indices where the capture jumps, used to split a continuous pass.

    Returns positions in the ordered station list where a new group plausibly
    starts. A jump is a step larger than gap_ratio times the median step.
    """
    c = np.sort(np.asarray(chainage, dtype=np.float64))
    if c.size < 3:
        return []
    steps = np.diff(c)
    positive = steps[steps > 1e-9]
    if positive.size < 2:
        return []
    median = float(np.median(positive))
    if median <= 0:
        return []
    cuts = [i + 1 for i, s in enumerate(steps) if s > gap_ratio * median]
    return cuts


def order_by_chainage(chainage: np.ndarray) -> list[int]:
    return list(np.argsort(np.asarray(chainage, dtype=np.float64), kind="stable"))
