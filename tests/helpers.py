"""Builders for synthetic COLMAP models with known ground truth."""
from __future__ import annotations

import struct
from pathlib import Path

import numpy as np

# COLMAP camera model ids
PINHOLE = 1


def write_cameras_bin(path: Path, cameras: list[tuple[int, int, int, int, list[float]]]) -> None:
    with open(path, "wb") as fh:
        fh.write(struct.pack("<Q", len(cameras)))
        for cam_id, model_id, width, height, params in cameras:
            fh.write(struct.pack("<iiQQ", cam_id, model_id, width, height))
            fh.write(struct.pack("<" + "d" * len(params), *params))


def write_images_bin(path: Path, images: list[tuple[int, list[float], list[float], int, str]]) -> None:
    with open(path, "wb") as fh:
        fh.write(struct.pack("<Q", len(images)))
        for image_id, qvec, tvec, camera_id, name in images:
            fh.write(struct.pack("<i", image_id))
            fh.write(struct.pack("<4d", *qvec))
            fh.write(struct.pack("<3d", *tvec))
            fh.write(struct.pack("<i", camera_id))
            fh.write(name.encode("utf-8") + b"\x00")
            fh.write(struct.pack("<Q", 0))


def write_points_bin(path: Path, points: np.ndarray, colors: np.ndarray, errors: np.ndarray) -> None:
    with open(path, "wb") as fh:
        fh.write(struct.pack("<Q", len(points)))
        for idx in range(len(points)):
            fh.write(struct.pack("<Q", idx + 1))
            fh.write(struct.pack("<3d", *[float(v) for v in points[idx]]))
            fh.write(struct.pack("<3B", *[int(v) for v in colors[idx]]))
            fh.write(struct.pack("<d", float(errors[idx])))
            fh.write(struct.pack("<Q", 0))


def build_model(
    directory: Path,
    n_images: int = 3,
    points: np.ndarray | None = None,
    colors: np.ndarray | None = None,
) -> tuple[Path, np.ndarray, np.ndarray]:
    """Identity-rotation cameras along -Z, all facing +Z, plus a known point set."""
    directory.mkdir(parents=True, exist_ok=True)
    width, height, f = 640, 480, 500.0
    write_cameras_bin(directory / "cameras.bin", [(1, PINHOLE, width, height, [f, f, width / 2, height / 2])])
    images = []
    for i in range(n_images):
        # camera centre at (0, 0, 10 + 2i)  ->  tvec = -R @ C = -C
        images.append((i + 1, [1.0, 0.0, 0.0, 0.0], [0.0 - 0.0, 0.0, -(10.0 + 2 * i)], 1, f"img_{i:02d}.jpg"))
    write_images_bin(directory / "images.bin", images)

    if points is None:
        rng = np.random.default_rng(3)
        points = rng.uniform(-2.0, 2.0, size=(400, 3)) + np.array([0.0, 0.0, 20.0])
    if colors is None:
        colors = np.full((len(points), 3), 120, dtype=np.uint8)
    errors = np.full(len(points), 0.75)
    write_points_bin(directory / "points3D.bin", points, colors, errors)
    return directory, points, colors
