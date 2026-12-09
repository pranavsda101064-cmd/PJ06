import numpy as np

from atlas.geometry import pointcloud as pc
from atlas.geometry.plyio import read_ply, write_ply


def test_ply_roundtrip_with_colors_and_normals(tmp_path):
    rng = np.random.default_rng(11)
    points = rng.normal(size=(500, 3)).astype(np.float32)
    colors = rng.integers(0, 255, size=(500, 3), dtype=np.uint8)
    normals = rng.normal(size=(500, 3)).astype(np.float32)

    path = write_ply(tmp_path / "cloud.ply", points, colors, normals)
    cloud = read_ply(path)

    assert cloud.count == 500
    np.testing.assert_allclose(cloud.points, points, atol=1e-6)
    np.testing.assert_array_equal(cloud.colors, colors)
    np.testing.assert_allclose(cloud.normals, normals, atol=1e-6)


def test_voxel_downsample_reduces_and_averages():
    rng = np.random.default_rng(5)
    points = rng.uniform(-1, 1, size=(5000, 3)).astype(np.float32)
    colors = np.full((5000, 3), 100, dtype=np.uint8)

    coarse, _ = pc.voxel_downsample(points, colors, 0.2)
    assert 0 < len(coarse) < len(points)

    fine, _ = pc.voxel_downsample(points, colors, 0.001)
    assert len(fine) > len(coarse)


def test_browser_packing_layout_is_15_bytes_per_point():
    points = np.array([[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]], dtype=np.float32)
    colors = np.array([[255, 0, 0], [0, 255, 0]], dtype=np.uint8)

    blob, count = pc.pack_for_browser(points, colors, max_points=10)
    assert count == 2
    assert len(blob) == count * 15

    arr = np.frombuffer(blob, dtype=np.uint8).reshape(2, 15)
    xyz = np.frombuffer(arr[:, :12].tobytes(), dtype="<f4").reshape(2, 3)
    np.testing.assert_allclose(xyz, points)
    np.testing.assert_array_equal(arr[:, 12:], colors)


def test_browser_packing_caps_point_count():
    points = np.zeros((1000, 3), dtype=np.float32)
    blob, count = pc.pack_for_browser(points, None, max_points=100)
    assert count <= 100
    assert len(blob) == count * 15


def test_bounds_and_up_axis():
    pts = np.array([[0, 0, 0], [2, 0, 0], [0, 2, 0], [0, 0, 2]], dtype=np.float32)
    stats = pc.bounds(pts)
    assert stats.extent == [2.0, 2.0, 2.0]
    assert stats.diagonal > 3.46

    # Camera space has +Y down, so up = -R[:,1]; identity rotations -> up = (0,-1,0)
    up = pc.estimate_up_axis([np.eye(3)])
    np.testing.assert_allclose(up, [0.0, -1.0, 0.0], atol=1e-9)


def test_remove_non_finite():
    pts = np.array([[0, 0, 0], [np.nan, 1, 2], [1, 1, 1]], dtype=np.float32)
    cols = np.zeros((3, 3), dtype=np.uint8)
    out_pts, out_cols = pc.remove_non_finite(pts, cols)
    assert len(out_pts) == 2
    assert len(out_cols) == 2
