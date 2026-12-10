"""Readers for COLMAP sparse models (binary and text) plus camera maths.

COLMAP pose convention (matches the official writer in COLMAP read_write_model):
    images.bin stores qvec/tvec with  X_camera = R(qvec) @ X_world + tvec
    (world-to-camera). Camera space is: +X right, +Y down, +Z forward.
    Camera centre in world coordinates:  C = -R^T @ t
    Camera-to-world rotation:            R_c2w = R^T

ATLAS never assumes a different convention; ATLAS_COORDINATE_SYSTEMS.md records
this and the geometry code uses these helpers only.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

CAMERA_MODELS: dict[int, tuple[str, int]] = {
    0: ("SIMPLE_PINHOLE", 3),
    1: ("PINHOLE", 4),
    2: ("SIMPLE_RADIAL", 4),
    3: ("RADIAL", 5),
    4: ("OPENCV", 8),
    5: ("OPENCV_FISHEYE", 8),
    6: ("FULL_OPENCV", 12),
    7: ("FOV", 5),
    8: ("SIMPLE_RADIAL_FISHEYE", 4),
    9: ("RADIAL_FISHEYE", 5),
    10: ("THIN_PRISM_FISHEYE", 12),
}

_SIMPLE_MODELS = {
    "SIMPLE_PINHOLE",
    "SIMPLE_RADIAL",
    "RADIAL",
    "SIMPLE_RADIAL_FISHEYE",
    "RADIAL_FISHEYE",
}


@dataclass
class Camera:
    camera_id: int
    model: str
    width: int
    height: int
    params: list[float]

    @property
    def fx(self) -> float:
        return self.params[0]

    @property
    def fy(self) -> float:
        return self.params[0] if self.model in _SIMPLE_MODELS else self.params[1]

    @property
    def cx(self) -> float:
        return self.params[1] if self.model in _SIMPLE_MODELS else self.params[2]

    @property
    def cy(self) -> float:
        return self.params[2] if self.model in _SIMPLE_MODELS else self.params[3]

    def matrix(self) -> np.ndarray:
        """3x3 pinhole intrinsics; distortion is dropped, as callers re-render."""
        return np.array(
            [[self.fx, 0.0, self.cx], [0.0, self.fy, self.cy], [0.0, 0.0, 1.0]],
            dtype=np.float64,
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "camera_id": self.camera_id,
            "model": self.model,
            "width": self.width,
            "height": self.height,
            "params": self.params,
            "fx": self.fx,
            "fy": self.fy,
            "cx": self.cx,
            "cy": self.cy,
        }


@dataclass
class Image:
    image_id: int
    qvec: np.ndarray
    tvec: np.ndarray
    camera_id: int
    name: str
    num_points2d: int = 0

    def rotation_w2c(self) -> np.ndarray:
        return qvec2rotmat(self.qvec)

    def rotation_c2w(self) -> np.ndarray:
        return qvec2rotmat(self.qvec).T

    def center(self) -> np.ndarray:
        return -qvec2rotmat(self.qvec).T @ self.tvec

    def as_dict(self) -> dict[str, Any]:
        center = self.center()
        rot = self.rotation_c2w()
        return {
            "image_id": self.image_id,
            "camera_id": self.camera_id,
            "name": self.name,
            "qvec": [float(v) for v in self.qvec],
            "tvec": [float(v) for v in self.tvec],
            "center": [float(v) for v in center],
            "rot_c2w": [[float(v) for v in row] for row in rot],
        }


@dataclass
class SparseModel:
    cameras: dict[int, Camera] = field(default_factory=dict)
    images: dict[int, Image] = field(default_factory=dict)
    points: np.ndarray = field(default_factory=lambda: np.zeros((0, 3), dtype=np.float64))
    colors: np.ndarray = field(default_factory=lambda: np.zeros((0, 3), dtype=np.uint8))
    errors: np.ndarray = field(default_factory=lambda: np.zeros((0,), dtype=np.float64))
    point_ids: np.ndarray = field(default_factory=lambda: np.zeros((0,), dtype=np.int64))

    @property
    def mean_reprojection_error(self) -> float | None:
        if self.errors.size == 0:
            return None
        return float(self.errors.mean())


def qvec2rotmat(qvec: np.ndarray) -> np.ndarray:
    w, x, y, z = [float(v) for v in qvec]
    n = w * w + x * x + y * y + z * z
    if n < 1e-12:
        return np.eye(3)
    s = 2.0 / n
    return np.array(
        [
            [1 - s * (y * y + z * z), s * (x * y - z * w), s * (x * z + y * w)],
            [s * (x * y + z * w), 1 - s * (x * x + z * z), s * (y * z - x * w)],
            [s * (x * z - y * w), s * (y * z + x * w), 1 - s * (x * x + y * y)],
        ],
        dtype=np.float64,
    )


def read_model(sparse_dir: Path) -> SparseModel:
    model = SparseModel()
    bin_cameras = sparse_dir / "cameras.bin"
    if bin_cameras.exists():
        _read_cameras_bin(bin_cameras, model)
        _read_images_bin(sparse_dir / "images.bin", model)
        _read_points_bin(sparse_dir / "points3D.bin", model)
        return model
    txt_cameras = sparse_dir / "cameras.txt"
    if txt_cameras.exists():
        _read_text_model(sparse_dir, model)
        return model
    raise FileNotFoundError(f"no COLMAP model found in {sparse_dir}")


def _read_cameras_bin(path: Path, model: SparseModel) -> None:
    with open(path, "rb") as fh:
        num = struct.unpack("<Q", fh.read(8))[0]
        for _ in range(num):
            cam_id, model_id, width, height = struct.unpack("<iiQQ", fh.read(24))
            name, nparams = CAMERA_MODELS[model_id]
            params = struct.unpack("<" + "d" * nparams, fh.read(8 * nparams))
            model.cameras[cam_id] = Camera(cam_id, name, int(width), int(height), list(params))


def _read_images_bin(path: Path, model: SparseModel) -> None:
    with open(path, "rb") as fh:
        num = struct.unpack("<Q", fh.read(8))[0]
        for _ in range(num):
            image_id = struct.unpack("<i", fh.read(4))[0]
            qvec = np.array(struct.unpack("<4d", fh.read(32)))
            tvec = np.array(struct.unpack("<3d", fh.read(24)))
            camera_id = struct.unpack("<i", fh.read(4))[0]
            chars: list[bytes] = []
            while True:
                c = fh.read(1)
                if not c or c == b"\x00":
                    break
                chars.append(c)
            name = b"".join(chars).decode("utf-8", errors="replace")
            num_points2d = struct.unpack("<Q", fh.read(8))[0]
            fh.seek(24 * num_points2d, 1)
            model.images[image_id] = Image(image_id, qvec, tvec, camera_id, name, int(num_points2d))


def _read_points_bin(path: Path, model: SparseModel) -> None:
    if not path.exists():
        return
    points: list[tuple[float, float, float]] = []
    colors: list[tuple[int, int, int]] = []
    errors: list[float] = []
    ids: list[int] = []
    with open(path, "rb") as fh:
        num = struct.unpack("<Q", fh.read(8))[0]
        for _ in range(num):
            pid = struct.unpack("<Q", fh.read(8))[0]
            xyz = struct.unpack("<3d", fh.read(24))
            rgb = struct.unpack("<3B", fh.read(3))
            err = struct.unpack("<d", fh.read(8))[0]
            track_len = struct.unpack("<Q", fh.read(8))[0]
            fh.seek(8 * track_len, 1)
            points.append(xyz)
            colors.append(rgb)
            errors.append(err)
            ids.append(pid)
    model.points = np.array(points, dtype=np.float64) if points else np.zeros((0, 3))
    model.colors = np.array(colors, dtype=np.uint8) if colors else np.zeros((0, 3), dtype=np.uint8)
    model.errors = np.array(errors, dtype=np.float64)
    model.point_ids = np.array(ids, dtype=np.int64)


def _read_text_model(sparse_dir: Path, model: SparseModel) -> None:
    for line in (sparse_dir / "cameras.txt").read_text().splitlines():
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        cam_id, name, width, height = int(parts[0]), parts[1], int(parts[2]), int(parts[3])
        params = [float(p) for p in parts[4:]]
        model.cameras[cam_id] = Camera(cam_id, name, width, height, params)

    for line in (sparse_dir / "images.txt").read_text().splitlines():
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) < 10:
            continue
        image_id = int(parts[0])
        qvec = np.array([float(p) for p in parts[1:5]])
        tvec = np.array([float(p) for p in parts[5:8]])
        camera_id = int(parts[8])
        name = parts[9]
        model.images[image_id] = Image(image_id, qvec, tvec, camera_id, name)

    points_file = sparse_dir / "points3D.txt"
    if points_file.exists():
        pts, cols, errs, ids = [], [], [], []
        for line in points_file.read_text().splitlines():
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            ids.append(int(parts[0]))
            pts.append((float(parts[1]), float(parts[2]), float(parts[3])))
            cols.append((int(parts[4]), int(parts[5]), int(parts[6])))
            errs.append(float(parts[7]))
        if pts:
            model.points = np.array(pts, dtype=np.float64)
            model.colors = np.array(cols, dtype=np.uint8)
            model.errors = np.array(errs, dtype=np.float64)
            model.point_ids = np.array(ids, dtype=np.int64)
