import numpy as np

from atlas.perception.fusion import Observation, derive_relationships, fuse_observations
from atlas.reconstruction.parsing import read_model
from helpers import build_model


def _counter():
    n = [0]

    def make():
        n[0] += 1
        return f"id-{n[0]:04d}"

    return make


def test_fusion_uses_only_geometrically_supported_detections(tmp_path):
    rng = np.random.default_rng(2)
    # A tight cluster of points (an "object") plus a wide background cloud.
    cluster_a = rng.normal(scale=0.05, size=(120, 3)) + np.array([-0.5, 0.0, 20.0])
    cluster_b = rng.normal(scale=0.05, size=(120, 3)) + np.array([0.6, 0.2, 20.0])
    background = rng.uniform(-2.5, 2.5, size=(200, 3)) + np.array([0.0, 0.0, 22.0])
    points = np.vstack([cluster_a, cluster_b, background])

    model_dir, _, _ = build_model(tmp_path / "sparse" / "0", n_images=2, points=points)
    model = read_model(model_dir)

    # Full-frame box captures everything on the image -> supported.
    full_box = (0.0, 0.0, 640.0, 480.0)
    observations = [
        Observation("img_00.jpg", "building", 0.9, full_box),
        Observation("img_01.jpg", "building", 0.85, full_box),
        Observation("img_00.jpg", "tree", 0.7, (1e5, 1e5, 1e5 + 1, 1e5 + 1)),  # nothing there
    ]

    objects, orphans = fuse_observations(observations, model, points, scene_diagonal=8.0, new_id=_counter())

    assert len(objects) == 1
    assert objects[0].label == "building"
    assert objects[0].observation_count == 2
    assert objects[0].identity_confidence > 0
    assert len(orphans) == 1 and orphans[0].label == "tree"
    assert orphans[0].object_id is None, "unsupported detections must stay 2D-only"


def test_different_classes_never_merge(tmp_path):
    points = np.vstack([
        np.random.default_rng(1).normal(scale=0.02, size=(80, 3)) + np.array([0.0, 0.0, 20.0]),
    ])
    model_dir, _, _ = build_model(tmp_path / "sparse" / "0", n_images=2, points=points)
    model = read_model(model_dir)

    box = (0.0, 0.0, 640.0, 480.0)
    observations = [
        Observation("img_00.jpg", "door", 0.9, box),
        Observation("img_01.jpg", "window", 0.9, box),
    ]
    objects, _ = fuse_observations(observations, model, points, scene_diagonal=8.0, new_id=_counter())
    assert len(objects) == 2
    assert {o.label for o in objects} == {"door", "window"}


def test_relationships_are_geometric_only(tmp_path):
    points = np.vstack([
        np.random.default_rng(1).normal(scale=0.02, size=(80, 3)) + np.array([0.0, 0.0, 20.0]),
        np.random.default_rng(2).normal(scale=0.02, size=(80, 3)) + np.array([0.1, 0.05, 20.0]),
    ])
    model_dir, _, _ = build_model(tmp_path / "sparse" / "0", n_images=2, points=points)
    model = read_model(model_dir)
    box = (0.0, 0.0, 640.0, 480.0)
    observations = [
        Observation("img_00.jpg", "pole", 0.9, box),
        Observation("img_01.jpg", "pole", 0.9, box),
    ]
    objects, _ = fuse_observations(observations, model, points, scene_diagonal=8.0, new_id=_counter())
    rels = derive_relationships(objects, scene_diagonal=8.0, new_id=_counter())
    # Single fused object -> no pairwise relationships, and nothing invented.
    assert objects and rels == []
