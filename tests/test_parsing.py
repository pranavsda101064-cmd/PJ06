"""Camera geometry must match COLMAP's documented convention exactly."""
import numpy as np
import pytest

from atlas.reconstruction.parsing import Camera, qvec2rotmat, read_model
from helpers import build_model


def test_read_model_roundtrip(tmp_path):
    model_dir, points, colors = build_model(tmp_path / "sparse" / "0", n_images=3)
    model = read_model(model_dir)

    assert len(model.images) == 3
    assert len(model.cameras) == 1
    assert model.points.shape == points.shape
    np.testing.assert_allclose(model.points, points, atol=1e-9)
    np.testing.assert_array_equal(model.colors, colors)
    assert model.mean_reprojection_error == pytest.approx(0.75)


def test_camera_centres_follow_world_to_camera_convention(tmp_path):
    model_dir, _, _ = build_model(tmp_path / "sparse" / "0", n_images=3)
    model = read_model(model_dir)

    centres = sorted(image.center().tolist() for image in model.images.values())
    expected = sorted([0.0, 0.0, 10.0], )
    expected = [[0.0, 0.0, 10.0], [0.0, 0.0, 12.0], [0.0, 0.0, 14.0]]
    for got, want in zip(centres, expected):
        np.testing.assert_allclose(got, want, atol=1e-9)


def test_quaternion_identity_and_inverse():
    identity = qvec2rotmat(np.array([1.0, 0.0, 0.0, 0.0]))
    np.testing.assert_allclose(identity, np.eye(3), atol=1e-12)

    # 90 degrees about Z: R^T R = I and R should rotate +X into +Y
    half = np.sqrt(0.5)
    q = np.array([half, 0.0, 0.0, half])
    R = qvec2rotmat(q)
    np.testing.assert_allclose(R @ R.T, np.eye(3), atol=1e-12)
    np.testing.assert_allclose(R @ np.array([1.0, 0, 0]), [0.0, 1.0, 0.0], atol=1e-12)


def test_projection_matches_pinhole_equation():
    from atlas.perception.fusion import project_world_points

    cam = Camera(1, "PINHOLE", 640, 480, [500.0, 500.0, 320.0, 240.0])
    pose = {"rot_w2c": np.eye(3).tolist(), "tvec": [0.0, 0.0, -10.0]}  # camera at z=+10 looking +Z
    world = np.array([[0.0, 0.0, 15.0], [1.0, 0.0, 15.0], [0.0, 1.0, 15.0]])
    uv, depth = project_world_points(world, pose, cam)

    np.testing.assert_allclose(depth, [5.0, 5.0, 5.0])
    # X_cam = (u - cx) * Z / fx  ->  u = fx * X_cam / Z + cx
    np.testing.assert_allclose(uv[0], [320.0, 240.0])
    np.testing.assert_allclose(uv[1], [320.0 + 500.0 / 5.0, 240.0])
    np.testing.assert_allclose(uv[2], [320.0, 240.0 + 500.0 / 5.0])


def test_simple_pinhole_intrinsics_offsets():
    cam = Camera(1, "SIMPLE_PINHOLE", 640, 480, [400.0, 320.0, 240.0])
    assert (cam.fx, cam.fy, cam.cx, cam.cy) == (400.0, 400.0, 320.0, 240.0)
