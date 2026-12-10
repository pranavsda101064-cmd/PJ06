from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

from atlas.geometry import densify
from atlas.reconstruction.parsing import read_model
from helpers import build_model


def _scene(tmp_path: Path, n_images: int = 3):
    model_dir, points, colours = build_model(tmp_path / "sparse", n_images=n_images)
    images_dir = tmp_path / "images"
    images_dir.mkdir()
    rng = np.random.default_rng(7)
    for i in range(n_images):
        pixels = rng.integers(0, 256, size=(480, 640, 3), dtype=np.uint8)
        Image.fromarray(pixels, "RGB").save(images_dir / f"img_{i:02d}.jpg")
    return read_model(model_dir), images_dir, points


def test_densify_expands_proven_surface(tmp_path: Path) -> None:
    model, images_dir, sparse = _scene(tmp_path)
    points, colours, notes = densify.densify(model, images_dir, densify.DensifyConfig())
    assert len(points) > len(sparse)
    assert len(points) == len(colours)
    assert notes["interpolated"] > 0
    assert notes["imprinted"] > 0
    assert notes["interpolated_colour"] == "sampled from source images"
    # Image-sampled colours are not one flat neighbour colour.
    assert len(np.unique(colours, axis=0)) > 10
    assert np.isfinite(points).all()


def test_splat_depth_projects_proven_points(tmp_path: Path) -> None:
    model, _, sparse = _scene(tmp_path)
    image = next(iter(model.images.values()))
    splat = densify._splat_depth(model, image, sparse, scale=4, radius_px=2.0)
    assert splat is not None
    anchor, origin, width, height = splat
    assert anchor.shape == (height, width)
    assert (anchor > 0).any()
    assert origin.shape == (3,)


def test_spread_ratio_detects_collapse() -> None:
    centres = [[0, 0, 0], [10, 0, 0], [10, 10, 0]]
    healthy = np.random.default_rng(1).uniform(-5, 5, size=(50, 3))
    collapsed = np.zeros((50, 3)) + 1e-6
    assert densify.spread_ratio(healthy, centres) > 0.01
    assert densify.spread_ratio(collapsed, centres) < 0.01
