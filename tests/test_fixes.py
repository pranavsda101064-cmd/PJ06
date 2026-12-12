from __future__ import annotations

from pathlib import Path

import numpy as np

from atlas.geometry import densify, mapanything, mono_depth, ptv3
from atlas.reconstruction.colmap_cli import _healthy_trajectory, _sane_focals
from atlas.reconstruction.parsing import Camera, Image, SparseModel


def test_trim_outliers_drops_detached_stray_cluster() -> None:
    rng = np.random.default_rng(42)
    core = rng.normal(loc=[5.0, 1.0, 88.0], scale=[2.0, 1.0, 1.5], size=(970, 3)).astype(np.float32)
    strays = rng.normal(loc=[0.0, 0.0, 39.8], scale=[0.5, 0.5, 0.2], size=(30, 3)).astype(np.float32)
    pts = np.concatenate([core, strays], axis=0)
    cols = np.full((len(pts), 3), 128, dtype=np.uint8)

    kept_pts, kept_cols, dropped = densify.trim_outliers(pts, cols, pts, percentile=95.0)
    assert dropped >= 25
    assert len(kept_pts) == len(kept_cols)
    assert float(kept_pts[:, 2].min()) > 75.0


def test_fit_depth_to_sfm_handles_inverse_depth_and_rejects_noise() -> None:
    cam = Camera(camera_id=1, model="SIMPLE_RADIAL", width=640, height=480, params=[600.0, 320.0, 240.0, 0.0])
    img = Image(image_id=1, qvec=np.array([1.0, 0.0, 0.0, 0.0]), tvec=np.zeros(3), camera_id=1, name="v0.png")

    rng = np.random.default_rng(1)
    xs = rng.uniform(-2.0, 2.0, size=120)
    ys = rng.uniform(-1.5, 1.5, size=120)
    zs = rng.uniform(4.0, 14.0, size=120)
    points = np.stack([xs, ys, zs], axis=1)

    pred = np.zeros((480, 640), dtype=np.float32)
    px = np.clip((cam.cx + cam.fx * (xs / zs)).astype(int), 0, 639)
    py = np.clip((cam.cy + cam.fy * (ys / zs)).astype(int), 0, 479)
    # Inverse depth (disparity) cue like Depth Anything V2: pred = 10.0 / depth + 0.5
    pred[py, px] = (10.0 / zs + 0.5).astype(np.float32)

    fit = mono_depth.fit_depth_to_sfm(pred, cam, img, points)
    assert fit is not None
    assert fit["mode"] == "inverse"
    assert fit["rmse"] < 0.5

    # Pure uncorrelated noise must be rejected instead of emitting exploded depths.
    noisy_pred = rng.uniform(0.0, 100.0, size=(480, 640)).astype(np.float32)
    assert mono_depth.fit_depth_to_sfm(noisy_pred, cam, img, points) is None


def test_mapanything_select_views_spreads_across_clusters() -> None:
    cam = Camera(camera_id=1, model="PINHOLE", width=640, height=480, params=[600.0, 600.0, 320.0, 240.0])
    images = {}
    for i in range(10):
        tx = 8.0 if i == 0 else -1.0 - 0.001 * i
        images[i + 1] = Image(
            image_id=i + 1,
            qvec=np.array([1.0, 0.0, 0.0, 0.0]),
            tvec=np.array([tx, 0.0, 0.0]),
            camera_id=1,
            name=f"view_{i:02d}.png",
        )
    model = SparseModel(cameras={1: cam}, images=images, points=np.zeros((0, 3)), colors=np.zeros((0, 3), np.uint8))
    selected = mapanything._select_views(model, 4)
    xs = [float(im.center()[0]) for im, _ in selected]
    assert min(xs) < -5.0 and max(xs) > 0.5


def test_healthy_trajectory_and_sane_focals_detect_collapse() -> None:
    bad_cam = Camera(camera_id=1, model="SIMPLE_RADIAL", width=960, height=540, params=[4500.0, 480.0, 270.0, 0.0])
    good_cam = Camera(camera_id=1, model="SIMPLE_RADIAL", width=960, height=540, params=[700.0, 480.0, 270.0, 0.0])

    collapsed_imgs = {}
    healthy_imgs = {}
    for i in range(10):
        tx = 10.0 if i == 0 else 0.0
        collapsed_imgs[i + 1] = Image(i + 1, np.array([1.0, 0.0, 0.0, 0.0]), np.array([tx, 0.0, 0.0]), 1, f"c_{i}.png")
        healthy_imgs[i + 1] = Image(i + 1, np.array([1.0, 0.0, 0.0, 0.0]), np.array([float(i), 0.0, 0.0]), 1, f"h_{i}.png")

    bad_model = SparseModel({1: bad_cam}, collapsed_imgs, np.zeros((0, 3)), np.zeros((0, 3), np.uint8))
    good_model = SparseModel({1: good_cam}, healthy_imgs, np.zeros((0, 3)), np.zeros((0, 3), np.uint8))
    assert not _sane_focals(bad_model)
    assert not _healthy_trajectory(bad_model)
    assert _sane_focals(good_model)
    assert _healthy_trajectory(good_model)


def test_ptv3_manifest_preserves_custom_rail_classes() -> None:
    rail_classes = ["rail", "sleeper", "ballast", "catenary", "pole", "sign", "other"]
    res = ptv3.Ptv3Result(
        status="ok",
        labels=np.array([0, 1], dtype=np.int16),
        indices=np.array([0, 1], dtype=np.int64),
        report={"worker": {"classes": rail_classes}},
    )
    manifest = res.manifest()
    assert manifest["classes"] == rail_classes
    assert manifest["domain_shift"] is False
    assert "SemanticRail3D" in manifest["domain"]


def test_assess_reconstruction_validity_rejects_sparse_before_layers() -> None:
    from atlas import pipeline

    bad = pipeline._assess_reconstruction_validity(
        registered=3, sparse_points=72, spread=9.3, is_measured_dense=False, dense_published=0
    )
    assert bad["valid"] is False
    assert bad["sparse_valid"] is False
    assert "sparse_points=72" in bad["reason"]

    poor_dense = pipeline._assess_reconstruction_validity(
        registered=12, sparse_points=450, spread=2.0, is_measured_dense=True, dense_published=120
    )
    assert poor_dense["valid"] is False
    assert poor_dense["dense_poor"] is True

    good = pipeline._assess_reconstruction_validity(
        registered=20, sparse_points=1400, spread=2.5, is_measured_dense=True, dense_published=35000
    )
    assert good["valid"] is True


def test_run_reconstruction_job_skips_heavy_layers_when_sparse_invalid(db_path, data_root, monkeypatch) -> None:
    import io
    from types import SimpleNamespace
    from PIL import Image as PilImage
    from atlas import db, pipeline
    from atlas.config import get_settings
    from atlas.reconstruction.base import ReconstructionError
    from atlas.vision.ingest import image_abs_path, ingest_bytes

    monkeypatch.setenv("ATLAS_MONO_DEPTH", "1")
    monkeypatch.setenv("ATLAS_MAPANYTHING", "1")
    monkeypatch.setenv("ATLAS_PTV3", "1")
    monkeypatch.setenv("ATLAS_3DGS", "1")
    get_settings.cache_clear()

    project_id = db.new_id()
    img_names = []
    with db.session(db_path) as conn:
        db.insert(conn, "projects", {
            "id": project_id, "name": "test_rail", "description": "",
            "created_at": db.utcnow(), "updated_at": db.utcnow(),
            "status": "created", "scale_status": "relative", "metadata_json": "{}",
        })
        for idx in range(3):
            buf = io.BytesIO()
            PilImage.new("RGB", (320, 240), (120 + idx * 10, 120, 120)).save(buf, format="PNG")
            row, _ = ingest_bytes(conn, project_id, f"frame_{idx:03d}.png", buf.getvalue(), source_kind="video_frame")
            img_names.append(image_abs_path(row).name)

    run_id, cfg = pipeline.create_run(project_id, "preview", overrides={
        "mono_depth": "on", "mapanything": "on", "ptv3": "on", "gaussian_splatting": "on",
    })

    cam = Camera(1, "SIMPLE_RADIAL", 320, 240, [250.0, 160.0, 120.0, 0.0])
    imgs = {
        i + 1: Image(i + 1, np.array([1.0, 0.0, 0.0, 0.0]), np.array([float(i), 0.0, 0.0]), 1, img_names[i])
        for i in range(3)
    }
    weak_model = SparseModel({1: cam}, imgs, np.random.default_rng(0).normal(size=(72, 3)), np.zeros((72, 3), np.uint8))

    class StubReconstructor:
        name = "stub"
        def available(self): return True, "ok"
        def run(self, image_dir, work_root, config, on_progress, cancel):
            return {
                "engine": "stub", "colmap_version": "0", "sparse_dir": str(work_root),
                "images_dir": str(image_dir), "model": weak_model, "matcher": "exhaustive",
                "dense_status": "skipped", "dense_reason": "below gate",
                "dense_ply": None, "dense_raw_ply": None, "dense_report": None, "mesh_ply": None,
            }

    called = []
    monkeypatch.setattr(pipeline, "build_reconstructor", lambda: StubReconstructor())
    monkeypatch.setattr(pipeline.mono_depth, "build_mono_depth", lambda *a, **kw: called.append("mono_depth"))
    monkeypatch.setattr(pipeline.mapanything, "run_mapanything", lambda *a, **kw: called.append("mapanything"))
    monkeypatch.setattr(pipeline.ptv3, "run_ptv3", lambda *a, **kw: called.append("ptv3"))
    import atlas.reconstruction.gaussian_splatting as gs_mod
    monkeypatch.setattr(gs_mod, "run_gaussian_splatting", lambda *a, **kw: called.append("3dgs"))

    ctx = SimpleNamespace(
        run_id=run_id,
        cancel_event=None,
        progress=lambda *a, **kw: None,
        log=lambda *a, **kw: None,
        raise_if_cancelled=lambda *a, **kw: None,
    )
    try:
        try:
            pipeline.run_reconstruction_job(ctx, project_id, run_id, cfg)
            raise AssertionError("Expected ReconstructionError for 72 sparse points")
        except ReconstructionError as exc:
            assert exc.stage == "validation"
            assert "72 sparse points" in str(exc)
        assert called == []
    finally:
        get_settings.cache_clear()
