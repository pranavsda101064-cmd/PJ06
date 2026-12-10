from __future__ import annotations

from pathlib import Path

import numpy as np

from atlas.geometry import mono_depth
from atlas.reconstruction.parsing import read_model
from helpers import build_model


def test_robust_affine_recovers_known_relation() -> None:
    rng = np.random.default_rng(5)
    pred = rng.uniform(0.5, 4.0, size=(200,))
    target = 0.5 * pred + 1.0
    target[:10] += 20.0  # gross outliers must not win
    a, b, inliers, rmse = mono_depth._robust_affine(pred, target)
    assert a is not None
    assert abs(a - 0.5) < 0.02
    assert abs(b - 1.0) < 0.1
    assert inliers >= 180
    assert rmse < 0.5


def test_fit_depth_to_sfm_uses_projected_sfm_points(tmp_path: Path) -> None:
    model_dir, points, _ = build_model(tmp_path / "sparse", n_images=2)
    model = read_model(model_dir)
    image = next(iter(model.images.values()))
    camera = model.cameras[image.camera_id]

    rot = image.rotation_w2c()
    to_cam = (points - np.asarray(image.center())) @ rot.T
    depth = to_cam[:, 2]
    u = camera.cx + camera.fx * (to_cam[:, 0] / depth)
    v = camera.cy + camera.fy * (to_cam[:, 1] / depth)
    prediction = np.zeros((camera.height, camera.width), dtype=np.float32)
    px = np.clip(u.astype(int), 0, camera.width - 1)
    py = np.clip(v.astype(int), 0, camera.height - 1)
    prediction[py, px] = 2.0 * (depth - 1.0)  # true depth = 0.5 * pred + 1.0

    fit = mono_depth.fit_depth_to_sfm(prediction, camera, image, points)
    assert fit is not None
    assert abs(fit["a"] - 0.5) < 0.05
    assert abs(fit["b"] - 1.0) < 0.5
    assert fit["inliers"] >= 12


def test_select_views_handles_single_neighbour_distance(tmp_path: Path) -> None:
    from scipy.spatial import cKDTree

    model_dir, points, _ = build_model(tmp_path / "sparse", n_images=5)
    model = read_model(model_dir)
    images = list(model.images.values())
    selected = mono_depth._select_views(images, points, cKDTree(points), limit=2)
    assert len(selected) == 2
    assert all(image in images for image in selected)


def test_missing_checkpoint_is_unavailable_not_downloaded(tmp_path: Path) -> None:
    ok, reason = mono_depth.depth_available(tmp_path / "not-installed", None)
    assert ok is False
    assert "not installed" in reason
    assert "download" in reason


def test_build_returns_unavailable_without_model(tmp_path: Path) -> None:
    model_dir, _, _ = build_model(tmp_path / "sparse")
    model = read_model(model_dir)
    result = mono_depth.build_mono_depth(
        model, tmp_path, model_path=tmp_path / "absent-model", settings=None
    )
    assert result.status == "unavailable"
    assert len(result.points) == 0
    manifest = result.manifest()
    assert manifest["role"] == "hypothesis"
    assert manifest["georeferenced"] is False
    assert manifest["scale_status"] == "relative, fitted to sfm"
    assert manifest["licence"] == "Apache-2.0"


def test_build_fills_only_unseen_regions(monkeypatch, tmp_path: Path) -> None:
    from PIL import Image

    points = np.random.default_rng(9).uniform(-2.0, 2.0, size=(400, 3))
    points[:, 2] = 20.0
    model_dir, _, _ = build_model(tmp_path / "sparse", n_images=2, points=points)
    model = read_model(model_dir)
    images_dir = tmp_path / "images"
    images_dir.mkdir()
    for im in model.images.values():
        Image.fromarray(np.full((480, 640, 3), 128, dtype=np.uint8), "RGB").save(images_dir / im.name)

    monkeypatch.setattr(mono_depth, "depth_available", lambda *a, **k: (True, "fake model"))
    monkeypatch.setattr(mono_depth.DepthAnythingV2Estimator, "estimate",
                        lambda self, image: np.ones((image.size[1], image.size[0]), dtype=np.float32))
    monkeypatch.setattr(mono_depth, "fit_depth_to_sfm", lambda *a, **k: {
        "a": 10.0, "b": 0.0, "inliers": 100, "samples": 100, "rmse": 0.1,
    })

    result = mono_depth.build_mono_depth(
        model, images_dir,
        mono_depth.MonoDepthConfig(max_views=2, points_per_view=500),
        model_path=tmp_path / "fake", settings=None,
    )
    assert result.status == "ok"
    assert len(result.points) > 0
    assert len(result.colours) == len(result.points)
    assert result.report["fitted_views"] == 2
    # Everything emitted lies outside the proven cloud, which is how the
    # hypothesis layer is prevented from duplicating or replacing SfM geometry.
    from scipy.spatial import cKDTree

    diagonal = float(np.linalg.norm(points.max(axis=0) - points.min(axis=0)))
    distance, _ = cKDTree(points).query(result.points, k=1)
    assert (distance > 0.02 * diagonal).all()

