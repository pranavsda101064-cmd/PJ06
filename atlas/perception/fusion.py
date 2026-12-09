"""Stage 7 - 2D-to-3D semantic fusion.

The maths implemented here is the projection model from the spec:

    X_camera = (u - cx) * Z / fx
    Y_camera = (v - cy) * Z / fy
    Z_camera = Z
    P_world  = R_c2w @ P_camera + C

For *detections* we run it in reverse: take the sparse points that COLMAP already
placed in 3D, project them into each image, and keep those that fall inside the
detected box. That uses only measured geometry - a mask is never converted into a
metric object by assumption. If too few reconstructed points support a detection
the observation stays 2D-only, exactly as section 5 (Stage 7) requires.
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from ..reconstruction.parsing import Camera, SparseModel, qvec2rotmat

MIN_SUPPORT_POINTS = 6
ASSOCIATION_FRACTION = 0.06   # of scene diagonal
NEAR_FRACTION = 0.10          # of scene diagonal


@dataclass
class Observation:
    image_name: str
    label: str
    confidence: float
    box: tuple[float, float, float, float]
    observation_id: str | None = None
    object_id: str | None = None
    support_points: int = 0
    centroid: np.ndarray | None = None


@dataclass
class FusedObject:
    id: str
    label: str
    centroid: np.ndarray
    bbox_min: np.ndarray
    bbox_max: np.ndarray
    observation_count: int
    detection_confidence: float
    identity_confidence: float
    observations: list[Observation] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "centroid": [round(float(v), 6) for v in self.centroid],
            "bbox_min": [round(float(v), 6) for v in self.bbox_min],
            "bbox_max": [round(float(v), 6) for v in self.bbox_max],
            "observation_count": self.observation_count,
            "detection_confidence": round(float(self.detection_confidence), 4),
            "identity_confidence": round(float(self.identity_confidence), 4),
            "source_images": [o.image_name for o in self.observations],
        }


def project_world_points(
    points: np.ndarray, image_pose: dict[str, Any], camera: Camera
) -> tuple[np.ndarray, np.ndarray]:
    """Project world points into an image. Returns (uv, depth)."""
    R_w2c = np.asarray(image_pose["rot_w2c"], dtype=np.float64)
    t = np.asarray(image_pose["tvec"], dtype=np.float64)
    cam = points @ R_w2c.T + t
    z = cam[:, 2]
    safe_z = np.where(np.abs(z) < 1e-9, 1e-9, z)
    u = camera.fx * cam[:, 0] / safe_z + camera.cx
    v = camera.fy * cam[:, 1] / safe_z + camera.cy
    return np.stack([u, v], axis=1), z


def pose_lookup(model: SparseModel) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for image in model.images.values():
        out[image.name] = {
            "rot_w2c": qvec2rotmat(image.qvec).tolist(),
            "tvec": [float(v) for v in image.tvec],
            "center": [float(v) for v in image.center()],
            "camera_id": image.camera_id,
        }
    return out


def score_observation(
    points: np.ndarray,
    image_name: str,
    box: tuple[float, float, float, float],
    poses: dict[str, dict[str, Any]],
    model: SparseModel,
) -> np.ndarray:
    """Return the 3D points of this reconstruction that project inside the box."""
    if image_name not in poses or points.size == 0:
        return np.zeros((0, 3))
    pose = poses[image_name]
    camera = model.cameras.get(pose["camera_id"])
    if camera is None:
        return np.zeros((0, 3))
    uv, depth = project_world_points(points, pose, camera)
    x0, y0, x1, y1 = box
    inside = (
        (depth > 0)
        & (uv[:, 0] >= x0) & (uv[:, 0] <= x1)
        & (uv[:, 1] >= y0) & (uv[:, 1] <= y1)
        & (uv[:, 0] >= 0) & (uv[:, 0] < camera.width)
        & (uv[:, 1] >= 0) & (uv[:, 1] < camera.height)
    )
    return points[inside]


def fuse_observations(
    observations: list[Observation],
    model: SparseModel,
    points: np.ndarray,
    scene_diagonal: float,
    new_id: Any,
) -> tuple[list[FusedObject], list[Observation]]:
    """Attach 3D evidence to observations, then cluster them across views.

    Returns (objects, orphan_observations).
    """
    poses = pose_lookup(model)
    orphans: list[Observation] = []

    for obs in observations:
        supported = score_observation(points, obs.image_name, obs.box, poses, model)
        obs.support_points = int(len(supported))
        if obs.support_points < MIN_SUPPORT_POINTS:
            orphans.append(obs)
            continue
        lo = np.percentile(supported, 5, axis=0)
        hi = np.percentile(supported, 95, axis=0)
        obs.centroid = supported.mean(axis=0)

    candidates = [o for o in observations if o.centroid is not None]
    threshold = max(1e-6, scene_diagonal * ASSOCIATION_FRACTION)

    # Union-find over same-label observations that are close in 3D.
    parent = list(range(len(candidates)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i: int, j: int) -> None:
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[rj] = ri

    for i, j in itertools.combinations(range(len(candidates)), 2):
        a, b = candidates[i], candidates[j]
        if a.label != b.label or a.image_name == b.image_name:
            continue
        if np.linalg.norm(a.centroid - b.centroid) <= threshold:
            union(i, j)

    groups: dict[int, list[Observation]] = {}
    for idx, obs in enumerate(candidates):
        groups.setdefault(find(idx), []).append(obs)

    objects: list[FusedObject] = []
    for members in groups.values():
        pts_all = np.array([m.centroid for m in members])
        centroid = pts_all.mean(axis=0)
        perspectives = len({m.image_name for m in members})
        # Identity confidence: grows with independent viewpoints, bounded [0,1).
        identity = 1.0 - 1.0 / (1.0 + 0.6 * max(1, perspectives - 1))
        det_conf = float(np.mean([m.confidence for m in members]))
        spread = float(np.mean(np.linalg.norm(pts_all - centroid, axis=1)))
        obj_id = new_id()
        for m in members:
            m.object_id = obj_id
        objects.append(
            FusedObject(
                id=obj_id,
                label=members[0].label,
                centroid=centroid,
                bbox_min=centroid - max(spread, threshold * 0.25),
                bbox_max=centroid + max(spread, threshold * 0.25),
                observation_count=len(members),
                detection_confidence=det_conf,
                identity_confidence=identity,
                observations=members,
            )
        )

    objects.sort(key=lambda o: o.observation_count, reverse=True)
    return objects, orphans


def derive_relationships(
    objects: list[FusedObject], scene_diagonal: float, new_id: Any
) -> list[dict[str, Any]]:
    """Geometric spatial relationships only - no language-model guessing."""
    near_threshold = max(1e-6, scene_diagonal * NEAR_FRACTION)
    rels: list[dict[str, Any]] = []
    up = np.array([0.0, 0.0, 1.0])
    for a, b in itertools.combinations(objects, 2):
        dist = float(np.linalg.norm(a.centroid - b.centroid))
        if dist <= near_threshold:
            rels.append({
                "id": new_id(), "subject_id": a.id, "predicate": "near",
                "object_id": b.id, "distance": round(dist, 6),
                "confidence": round(1.0 - dist / near_threshold, 4),
                "rule": f"euclidean_distance <= {round(near_threshold, 6)} (10% of scene diagonal)",
            })
        if np.all(a.bbox_min >= b.bbox_min) and np.all(a.bbox_max <= b.bbox_max):
            rels.append({
                "id": new_id(), "subject_id": a.id, "predicate": "inside",
                "object_id": b.id, "distance": round(dist, 6), "confidence": 0.5,
                "rule": "axis-aligned bbox containment (approximate: bboxes are uncertainty spheres)",
            })
        dz = float(a.centroid[2] - b.centroid[2])
        if abs(dz) > scene_diagonal * 0.02:
            rels.append({
                "id": new_id(), "subject_id": a.id,
                "predicate": "above" if dz > 0 else "below",
                "object_id": b.id, "distance": round(abs(dz), 6), "confidence": 0.4,
                "rule": "difference along the estimated up axis; COLMAP frame is not gravity aligned",
            })
    return rels
