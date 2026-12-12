"""End-to-end ATLAS pipeline stages.

Stage order (spec section 5):
    ingest -> quality -> prepare -> features -> match -> SfM -> dense -> geometry
           -> perception -> 2D-to-3D fusion -> persistent scene version

Every stage records what it actually produced. A run that fails validation is
stored but flagged invalid, so it can never replace a previous good version.
"""
from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path
from typing import Any

import numpy as np

from . import db, storage
from .config import get_settings
from .geometry import densify
from .geometry import mapanything
from .geometry import mono_depth
from .geometry import pointcloud as pc
from .geometry import ptv3
from .geometry.plyio import read_ply, write_ply
from .geometry.scene import build_manifest
from .jobs.runner import JobContext, job_runner
from .reconstruction import PRESETS, ReconstructionConfig, ReconstructionError, build_reconstructor
from .reconstruction.colmap_cli import ColmapCliReconstructor
from .vision import quality
from .vision.ingest import image_abs_path, ingest_bytes

MIN_REGISTERED_IMAGES = 3
MIN_SPARSE_POINTS = 100
# Point-cloud diagonal over camera-track span. A real solve spans a comparable order
# of magnitude; below this the geometry has collapsed onto a point.
MIN_SPREAD_RATIO = 0.01


def _db() -> Path:
    return get_settings().db_path


def _assess_reconstruction_validity(
    registered: int,
    sparse_points: int,
    spread: float,
    is_measured_dense: bool,
    dense_published: int,
) -> dict[str, Any]:
    """Evaluate ATLAS scene validity so invalid runs fail before heavy GPU layers."""
    collapsed = registered > 1 and spread < MIN_SPREAD_RATIO
    dense_poor = bool(is_measured_dense) and dense_published < 500
    sparse_valid = (
        registered >= MIN_REGISTERED_IMAGES
        and sparse_points >= MIN_SPARSE_POINTS
        and not collapsed
    )
    valid = sparse_valid and not dense_poor
    reasons: list[str] = []
    if registered < MIN_REGISTERED_IMAGES:
        reasons.append(f"registered={registered} (< {MIN_REGISTERED_IMAGES})")
    if sparse_points < MIN_SPARSE_POINTS:
        reasons.append(f"sparse_points={sparse_points} (< {MIN_SPARSE_POINTS})")
    if collapsed:
        reasons.append(f"collapsed spread_ratio={spread:.6f}")
    if dense_poor:
        reasons.append(f"dense_points={dense_published} (< 500)")
    return {
        "valid": valid,
        "sparse_valid": sparse_valid,
        "collapsed": collapsed,
        "dense_poor": dense_poor,
        "reason": "; ".join(reasons) if reasons else "ok",
    }


def _run_log(run_id: str, stage: str, message: str, level: str = "info") -> None:
    with db.session(_db()) as conn:
        db.insert(conn, "reconstruction_logs", {
            "id": db.new_id(), "run_id": run_id, "stage": stage, "level": level,
            "message": message[:4000], "created_at": db.utcnow(),
        })


def _update_run(run_id: str, **values: Any) -> None:
    with db.session(_db()) as conn:
        db.update(conn, "reconstruction_runs", "id", run_id, values)


def _peak_rss_mb() -> float | None:
    try:
        import psutil  # type: ignore

        return round(psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024), 1)
    except Exception:
        return None


# --------------------------------------------------------------------- quality
def run_quality_job(ctx: JobContext, project_id: str) -> None:
    ctx.progress("quality", 0.05, "reading ingested images")
    with db.session(_db()) as conn:
        images = db.query_all(conn, "SELECT * FROM image_assets WHERE project_id = ? ORDER BY created_at", (project_id,))
    if not images:
        raise ValueError("project has no images")

    items = [(img["id"], image_abs_path(img)) for img in images]
    ctx.progress("quality", 0.2, f"analysing {len(items)} images (blur, exposure, texture, duplicates)")
    results = quality.analyse_collection(items)
    summary = quality.coverage_summary(results)

    with db.session(_db()) as conn:
        for image_id, res in results.items():
            db.insert(conn, "image_quality_reports", {
                "id": db.new_id(), "image_id": image_id, "run_id": ctx.run_id,
                "blur_score": res.get("blur_score"),
                "exposure_score": res.get("exposure_score"),
                "texture_score": res.get("texture_score"),
                "duplicate_of": res.get("duplicate_of"),
                "flags_json": db.dumps(res.get("flags", [])),
                "created_at": db.utcnow(),
            })
            db.update(conn, "image_assets", "id", image_id, {"status": "analysed"})
            if res.get("duplicate_of"):
                db.update(conn, "image_assets", "id", image_id, {"status": "duplicate"})
        project = db.query_one(conn, "SELECT metadata_json FROM projects WHERE id = ?", (project_id,))
        meta = json.loads(project["metadata_json"]) if project else {}
        meta["quality_summary"] = summary
        db.update(conn, "projects", "id", project_id,
                  {"metadata_json": db.dumps(meta), "updated_at": db.utcnow()})

    ctx.progress("quality", 1.0, f"verdict={summary['verdict']}; {len(summary['warnings'])} warning(s)")


# ------------------------------------------------------------- video ingest
def run_video_job(
    ctx: JobContext,
    project_id: str,
    video_path: Path,
    max_frames: int = 60,
    max_size: int = 1600,
    auto_quality: bool = True,
) -> None:
    """Decode a video once, keep the usable frames, then analyse them.

    Video is the second (and last) accepted input type. Frames are bounded at
    decode time so a 4K clip never materialises at full resolution in RAM.
    """
    from .vision import video as vid

    ctx.progress("video", 0.02, f"probing {video_path.name}")
    info = vid.probe_video(video_path)  # raises VideoError when ffmpeg is missing
    ctx.log("video", f"{video_path.name}: {info.duration_s:.1f}s {info.width}x{info.height} @ {info.fps:.2f} fps")

    frames_dir = storage.project_dir(project_id) / "video_frames" / video_path.stem
    frames = vid.extract_frames(
        video_path,
        frames_dir,
        max_frames=max_frames,
        max_size=max_size,
        on_progress=lambda p, m: ctx.progress("video", 0.05 + 0.55 * p, m),
        cancel=ctx.cancel_event,
    )
    ctx.raise_if_cancelled("video")

    ctx.progress("video", 0.62, f"scoring {len(frames)} frames for sharpness and duplicates")
    kept, report = vid.select_frames(frames, max_frames=max_frames)
    ctx.log("video", f"frame selection: {report}")

    ingested = 0
    with db.session(_db()) as conn:
        for idx, frame in enumerate(kept):
            try:
                row, created = ingest_bytes(conn, project_id, f"{video_path.stem}_{idx:03d}.jpg", frame.read_bytes(),
                                            source_kind="video_frame")
            except Exception as exc:
                ctx.log("video", f"frame {frame.name} rejected: {exc}", level="warning")
                continue
            if created:
                ingested += 1
    ctx.progress("video", 0.85, f"ingested {ingested} new frames ({report['rejected_duplicate']} duplicates, {report['rejected_blur']} unsharp dropped)")

    with db.session(_db()) as conn:
        project = db.query_one(conn, "SELECT metadata_json FROM projects WHERE id = ?", (project_id,))
        meta = json.loads(project["metadata_json"]) if project else {}
        meta["last_video"] = {"name": video_path.name, **info.as_dict(), "selection": report, "ingested": ingested}
        db.update(conn, "projects", "id", project_id,
                  {"metadata_json": db.dumps(meta), "updated_at": db.utcnow(), "status": "ingested"})

    if auto_quality and ingested:
        ctx.progress("video", 0.9, "analysing extracted frames")
        run_quality_job(ctx, project_id)
    else:
        ctx.progress("video", 1.0, f"no new frames ingested from {video_path.name}")


# -------------------------------------------------------------- reconstruction
def create_run(project_id: str, preset: str, overrides: dict[str, Any] | None = None) -> tuple[str, ReconstructionConfig]:
    settings = get_settings()
    requested = preset or 'standard'
    if requested == 'standard' and getattr(settings, 'reconstruction_preset', 'standard') != 'standard':
        requested = settings.reconstruction_preset
    if requested not in PRESETS:
        raise ValueError(f"unknown preset '{requested}' (choose from {sorted(PRESETS)})")
    base = PRESETS[requested]
    config = ReconstructionConfig(**base.__dict__)
    config.use_gpu = settings.allow_gpu
    # enable optional layers when system allows and preset didn't force off
    if config.mono_depth == "off" and settings.allow_mono_depth:
        config.mono_depth = "auto"
    if config.mapanything == "off" and settings.allow_mapanything:
        config.mapanything = "auto"
    if config.ptv3 == "off" and settings.allow_ptv3:
        config.ptv3 = "auto"
    if config.gaussian_splatting == "off" and settings.allow_3dgs:
        config.gaussian_splatting = "auto"
    for key, value in (overrides or {}).items():
        if not hasattr(config, key):
            raise ValueError(f"unknown config field '{key}'")
        setattr(config, key, value)
    preset = requested
    run_id = db.new_id()
    with db.session(_db()) as conn:
        db.insert(conn, "reconstruction_runs", {
            "id": run_id, "project_id": project_id, "label": preset, "preset": preset,
            "config_json": db.dumps({k: v for k, v in config.__dict__.items() if k != "extra"}),
            "status": "queued", "stage": "queued", "created_at": db.utcnow(),
        })
    return run_id, config


def run_reconstruction_job(ctx: JobContext, project_id: str, run_id: str, config: ReconstructionConfig) -> None:
    started = time.time()
    _update_run(run_id, status="running", stage="prepare", started_at=db.utcnow())

    with db.session(_db()) as conn:
        images = db.query_all(conn, "SELECT * FROM image_assets WHERE project_id = ? ORDER BY created_at", (project_id,))
    if len(images) < 2:
        raise ValueError(f"need at least 2 images, project has {len(images)}")

    ctx.progress("prepare", 0.02, f"preparing {len(images)} images for COLMAP")
    work_root = storage.colmap_dir(project_id, run_id)
    image_dir = work_root / "images"
    image_dir.mkdir(parents=True, exist_ok=True)
    name_by_stored: dict[str, dict[str, Any]] = {}
    for img in images:
        src = image_abs_path(img)
        dst = image_dir / src.name
        if not dst.exists():
            try:
                os.link(src, dst)
            except OSError:
                shutil.copy2(src, dst)
        name_by_stored[src.name] = img
    _run_log(run_id, "prepare", f"{len(images)} images staged in {image_dir}")

    ctx.raise_if_cancelled("prepare")
    ctx.progress("reconstruct", 0.05, "selecting reconstruction engine")
    reconstructor = build_reconstructor()
    ok, reason = reconstructor.available()
    if not ok:
        raise ReconstructionError("setup", reason)

    def on_progress(stage: str, frac: float, message: str) -> None:
        overall = 0.05 + 0.80 * min(1.0, max(0.0, frac))
        ctx.progress(stage, overall, message)
        _update_run(run_id, stage=stage)

    result = reconstructor.run(image_dir, work_root, config, on_progress, ctx.cancel_event)
    model = result["model"]
    ctx.raise_if_cancelled("sparse_sfm")
    ctx.progress("geometry", 0.86, "parsing COLMAP model and extracting camera poses")
    _run_log(run_id, "sparse_sfm", f"model at {result['sparse_dir']}: {len(model.images)} cameras, {model.points.shape[0]} points")

    engine_used = result.get("engine", reconstructor.name)

    # ---- camera poses
    with db.session(_db()) as conn:
        db.insert(conn, "camera_models", {
            "id": db.new_id(), "project_id": project_id,
            "model": ",".join(sorted({c.model for c in model.cameras.values()})) or "unknown",
            "width": next(iter(model.cameras.values())).width if model.cameras else 0,
            "height": next(iter(model.cameras.values())).height if model.cameras else 0,
            "params_json": db.dumps([c.as_dict() for c in model.cameras.values()]),
        })
        for image in model.images.values():
            asset_id = name_by_stored.get(image.name, {}).get("id")
            db.insert(conn, "camera_poses", {
                "id": db.new_id(), "run_id": run_id, "image_id": asset_id, "image_name": image.name,
                "qw": float(image.qvec[0]), "qx": float(image.qvec[1]),
                "qy": float(image.qvec[2]), "qz": float(image.qvec[3]),
                "tx": float(image.tvec[0]), "ty": float(image.tvec[1]), "tz": float(image.tvec[2]),
                "registered": 1,
            })
        registered_model_names = {im.name for im in model.images.values()}
        for stored_name, img in name_by_stored.items():
            if stored_name not in registered_model_names:
                db.insert(conn, "camera_poses", {
                    "id": db.new_id(), "run_id": run_id, "image_id": img["id"],
                    "image_name": img["original_name"], "registered": 0,
                })

    # ---- geometry
    own_points = False
    dense_ply = result.get("dense_ply")
    if dense_ply and Path(dense_ply).exists():
        ctx.progress("geometry", 0.88, "loading COLMAP dense point cloud")
        cloud = read_ply(Path(dense_ply))
        points, colors, source = cloud.points, cloud.colors, "dense_mvs"
        with db.session(_db()) as conn:
            db.insert(conn, "point_cloud_assets", {
                "id": db.new_id(), "run_id": run_id, "kind": "dense_raw",
                "path": storage.rel_to_data_root(Path(dense_ply)),
                "checksum": storage.sha256_file(Path(dense_ply)),
                "point_count": int(len(points)), "format": "ply", "created_at": db.utcnow(),
            })
    else:
        points, colors, source = model.points.astype(np.float32), model.colors, "sparse_sfm"
        _run_log(run_id, "geometry", f"dense MVS unavailable: {result.get('dense_reason', 'not run')}", "warning")
        # Sparse only. Fill out the surface SfM did prove, so the viewer is legible,
        # unless sparse SfM itself already failed the minimum validity gate.
        sparse_spread_pre = densify.spread_ratio(model.points, [im.center() for im in model.images.values()])
        if (
            len(model.images) >= MIN_REGISTERED_IMAGES
            and len(model.points) >= MIN_SPARSE_POINTS
            and not (len(model.images) > 1 and sparse_spread_pre < MIN_SPREAD_RATIO)
        ):
            ctx.progress("geometry", 0.89, f"densifying {len(model.points)} proven points")
            # The densifier needs the images where they were at solve time.
            dense_points, dense_colors, dense_notes = densify.densify(
                model, result.get("images_dir") or image_dir, densify.DensifyConfig()
            )
            if len(dense_points) > len(points):
                points, colors = dense_points, dense_colors
                source = "densified_sparse"
                result["densify"] = dense_notes
                _run_log(run_id, "geometry",
                         f"densified {dense_notes.get('sparse_points', 0)} proven points to "
                         f"{len(dense_points)} (interpolated {dense_notes.get('interpolated', 0)}, "
                         f"imprinted {dense_notes.get('imprinted', 0)})")
            else:
                _run_log(run_id, "geometry",
                         f"densification produced fewer points than the sparse model; kept the sparse model", "warning")
        dense_raw_ply = result.get("dense_raw_ply")
        if dense_raw_ply and Path(dense_raw_ply).exists():
            try:
                raw_cloud = read_ply(Path(dense_raw_ply))
                if len(raw_cloud.points):
                    raw_pts, raw_cols = pc.remove_non_finite(
                        np.asarray(raw_cloud.points, dtype=np.float32), raw_cloud.colors
                    )
                    if len(raw_pts):
                        points = np.concatenate([points, raw_pts], axis=0)
                        if colors is not None and raw_cols is not None:
                            colors = np.concatenate([colors, raw_cols], axis=0)
                        _run_log(run_id, "geometry", f"included {len(raw_pts)} verified stereo points below dense gate")
            except Exception:
                pass

    ctx.progress("geometry", 0.90, f"processing {len(points)} points ({source})")
    points, colors = pc.remove_non_finite(np.asarray(points, dtype=np.float32), colors)
    # Trim extreme stray triangulations using robust bounds so one outlier never
    # blows up voxel sizing or camera framing.
    if source == "dense_mvs":
        points, colors, trimmed = densify.trim_outliers(points, colors, points, percentile=95.0)
    else:
        points, colors, trimmed = densify.trim_outliers(points, colors, model.points, percentile=95.0)
    if trimmed:
        _run_log(run_id, "geometry", f"dropped {trimmed} point(s) far from the proven cloud")
    stats_robust = pc.robust_bounds(points)
    voxel = max(1e-6, stats_robust.diagonal / 1600.0)
    if len(points) > 150_000:
        filt_pts, filt_cols = pc.voxel_downsample(points, colors, voxel)
    else:
        filt_pts, filt_cols = points, colors
    filt_pts, filt_cols, removed = pc.statistical_outlier_removal(filt_pts, filt_cols, nb_neighbors=16, std_ratio=2.5)
    ctx.raise_if_cancelled("geometry")

    scene = storage.scene_dir(project_id, run_id)
    filtered_ply = scene / "points.ply"
    write_ply(filtered_ply, filt_pts, filt_cols)
    blob, packed = pc.pack_for_browser(filt_pts, filt_cols, get_settings().max_frontend_points)
    (scene / "points.bin").write_bytes(blob)

    # Validate before expensive GPU downstream layers (MonoDepth, MapAnything, PTv3,
    # 30k-step 3DGS) so a failed/sparse SfM run rejects immediately instead of burning
    # several minutes training splats on an invalid cloud.
    registered = len(model.images)
    sparse_points = int(model.points.shape[0])
    spread = densify.spread_ratio(model.points, [im.center() for im in model.images.values()])
    is_measured_dense = source == "dense_mvs"
    dense_published = int(((result.get("dense_report") or {}).get("published_points")) or (len(points) if is_measured_dense else 0))
    validity = _assess_reconstruction_validity(
        registered=registered,
        sparse_points=sparse_points,
        spread=spread,
        is_measured_dense=is_measured_dense,
        dense_published=dense_published,
    )
    valid = bool(validity["valid"])
    collapsed = bool(validity["collapsed"])
    dense_poor = bool(validity["dense_poor"])
    if not valid:
        _run_log(
            run_id,
            "validation",
            f"skipping MonoDepth/MapAnything/PTv3/3DGS because reconstruction failed validation ({validity['reason']})",
            "warning",
        )

    # ---- monocular depth hypothesis layer (never merged into the main cloud)
    mono = mono_depth.MonoDepthResult("disabled", "mono_depth='off'")
    mono_rel = None
    if not valid and getattr(config, "mono_depth", "off") != "off":
        mono = mono_depth.MonoDepthResult("skipped", f"skipped: {validity['reason']}")
    elif getattr(config, "mono_depth", "off") != "off":
        settings = get_settings()
        if not settings.allow_mono_depth:
            mono = mono_depth.MonoDepthResult("disabled", "ATLAS_MONO_DEPTH is not enabled")
        else:
            ctx.progress("mono_depth", 0.92, "estimating monocular depth hypothesis")
            mono = mono_depth.build_mono_depth(
                model,
                result.get("images_dir") or image_dir,
                mono_depth.MonoDepthConfig(
                    max_views=int(config.mono_depth_max_views),
                    points_per_view=int(config.mono_depth_points_per_view),
                ),
                settings=settings,
                on_progress=lambda stage, frac, message: ctx.progress(
                    stage, 0.92 + 0.03 * frac, message
                ),
            )
            if mono.status == "ok" and len(mono.points):
                mono_ply = scene / "mono_depth.ply"
                write_ply(mono_ply, mono.points, mono.colours)
                mono_rel = storage.rel_to_data_root(mono_ply)
                mono_blob, mono_count = pc.pack_for_browser(
                    mono.points, mono.colours, get_settings().max_frontend_points
                )
                (scene / "mono_depth.bin").write_bytes(mono_blob)
                mono.report["frontend_points"] = mono_count
                with db.session(_db()) as conn:
                    db.insert(conn, "point_cloud_assets", {
                        "id": db.new_id(), "run_id": run_id, "kind": "mono_depth_hypothesis",
                        "path": mono_rel, "checksum": storage.sha256_file(mono_ply),
                        "point_count": int(len(mono.points)), "format": "ply",
                        "created_at": db.utcnow(),
                    })
            _run_log(run_id, "mono_depth",
                     f"hypothesis layer {mono.status}: {len(mono.points)} points "
                     f"({mono.manifest().get('fitted_views', 0)} fitted views); "
                     f"scale relative, fitted to sfm; not georeferenced")

    # Layers are opt-in per run and still gated by their own environment switch,
    # so a run that asks for them on a machine without the model reports that
    # honestly instead of silently producing nothing.
    if getattr(config, "mapanything", "off") == "auto":
        config.mapanything = "on" if get_settings().allow_mapanything else "off"
    if getattr(config, "ptv3", "off") == "auto":
        config.ptv3 = "on" if get_settings().allow_ptv3 else "off"

    # ---- MapAnything metric layer (independent prediction, never merged)
    mapanything_rel = None
    mapanything_layer = mapanything.MapAnythingResult("disabled", "mapanything='off'")
    if not valid and getattr(config, "mapanything", "off") != "off":
        mapanything_layer = mapanything.MapAnythingResult("skipped", f"skipped: {validity['reason']}")
    elif getattr(config, "mapanything", "off") != "off":
        settings_ma = get_settings()
        if not settings_ma.allow_mapanything:
            mapanything_layer = mapanything.MapAnythingResult(
                "disabled", "ATLAS_MAPANYTHING is not enabled"
            )
        else:
            ctx.progress("mapanything", 0.93, "running MapAnything metric layer")
            mapanything_layer = mapanything.run_mapanything(
                model,
                result.get("images_dir") or image_dir,
                mapanything.MapAnythingConfig(
                    max_views=int(config.mapanything_max_views),
                    max_points=int(config.mapanything_max_points),
                ),
                settings=settings_ma,
                on_progress=lambda stage, frac, message: ctx.progress(
                    stage, 0.93 + 0.02 * frac, message
                ),
            )
            if mapanything_layer.status == "ok" and len(mapanything_layer.points):
                ma_pts, ma_cols = pc.remove_non_finite(mapanything_layer.points, mapanything_layer.colours)
                ma_pts, ma_cols, _ = pc.statistical_outlier_removal(ma_pts, ma_cols, nb_neighbors=16, std_ratio=2.5)
                if len(ma_pts):
                    mapanything_layer.points = ma_pts
                    mapanything_layer.colours = ma_cols if ma_cols is not None else mapanything_layer.colours[:len(ma_pts)]
                ma_ply = scene / "mapanything.ply"
                write_ply(ma_ply, mapanything_layer.points, mapanything_layer.colours)
                mapanything_rel = storage.rel_to_data_root(ma_ply)
                ma_blob, ma_count = pc.pack_for_browser(
                    mapanything_layer.points, mapanything_layer.colours,
                    get_settings().max_frontend_points,
                )
                (scene / "mapanything.bin").write_bytes(ma_blob)
                mapanything_layer.report["frontend_points"] = ma_count
                with db.session(_db()) as conn:
                    db.insert(conn, "point_cloud_assets", {
                        "id": db.new_id(), "run_id": run_id, "kind": "mapanything_metric",
                        "path": mapanything_rel, "checksum": storage.sha256_file(ma_ply),
                        "point_count": int(len(mapanything_layer.points)), "format": "ply",
                        "created_at": db.utcnow(),
                    })
            _run_log(run_id, "mapanything",
                     f"metric layer {mapanything_layer.status}: "
                     f"{len(mapanything_layer.points)} points"
                     + (f" ({mapanything_layer.reason})" if mapanything_layer.reason else ""))

    # ---- PTv3 semantic labels (advisory, research-only, never ground truth)
    ptv3_rel = None
    ptv3_labels_rel = None
    ptv3_layer = ptv3.Ptv3Result("disabled", "ptv3='off'")
    if not valid and getattr(config, "ptv3", "off") != "off":
        ptv3_layer = ptv3.Ptv3Result("skipped", f"skipped: {validity['reason']}")
    elif getattr(config, "ptv3", "off") != "off":
        settings_ptv3 = get_settings()
        if not settings_ptv3.allow_ptv3:
            ptv3_layer = ptv3.Ptv3Result("disabled", "ATLAS_PTV3 is not enabled")
        else:
            ctx.progress("semantics", 0.96, "labelling the cloud with Point Transformer V3")
            ptv3_layer = ptv3.run_ptv3(
                filtered_ply,
                ptv3.Ptv3Config(max_points=int(config.ptv3_max_points)),
                settings=settings_ptv3,
                on_progress=lambda stage, frac, message: ctx.progress(
                    stage, 0.96 + 0.02 * frac, message
                ),
            )
            if ptv3_layer.status == "ok" and len(ptv3_layer.labels):
                # Index-addressed labels: interleaved (int64 index + int16 class id),
                # matching label_layout and Viewer3D. Remap if points.bin was strided.
                max_fe = max(1, int(get_settings().max_frontend_points))
                stride_fe = int(np.ceil(len(filt_pts) / max_fe)) if len(filt_pts) > max_fe else 1
                lbl_idx = ptv3_layer.indices.astype(np.int64)
                lbl_cls = ptv3_layer.labels.astype(np.int16)
                if stride_fe > 1:
                    on_fe = (lbl_idx % stride_fe) == 0
                    lbl_idx = lbl_idx[on_fe] // stride_fe
                    lbl_cls = lbl_cls[on_fe]
                labels_file = scene / "ptv3_labels.bin"
                label_blob = np.empty(len(lbl_idx), dtype=[("idx", "<i8"), ("cls", "<i2")])
                label_blob["idx"] = lbl_idx
                label_blob["cls"] = lbl_cls
                labels_file.write_bytes(label_blob.tobytes())
                ptv3_labels_rel = storage.rel_to_data_root(labels_file)
                labelled_ply = scene / "ptv3_semantics.ply"
                mapped = np.zeros((len(filt_pts),), dtype=np.int16)
                keep = ptv3_layer.indices < len(filt_pts)
                mapped[ptv3_layer.indices[keep]] = ptv3_layer.labels[keep]
                write_ply(
                    labelled_ply, filt_pts, filt_cols, labels=mapped,
                    label_names=ptv3.SCANNET_CLASSES,
                )
                ptv3_rel = storage.rel_to_data_root(labelled_ply)
                with db.session(_db()) as conn:
                    db.insert(conn, "point_cloud_assets", {
                        "id": db.new_id(), "run_id": run_id, "kind": "ptv3_semantics",
                        "path": ptv3_rel, "checksum": storage.sha256_file(labelled_ply),
                        "point_count": int(len(ptv3_layer.labels)), "format": "ply",
                        "created_at": db.utcnow(),
                    })
            _run_log(run_id, "ptv3",
                     f"semantic layer {ptv3_layer.status}: "
                     f"{len(ptv3_layer.labels)} points labelled"
                     + (f" ({ptv3_layer.reason})" if ptv3_layer.reason else "")
                     + " | ScanNet weights, research-only, domain shift")

    mesh_rel = None
    mesh_ply = result.get("mesh_ply")
    if mesh_ply and Path(mesh_ply).exists():
        mesh_dest = scene / "mesh.ply"
        shutil.copy2(mesh_ply, mesh_dest)
        mesh_rel = storage.rel_to_data_root(mesh_dest)
        with db.session(_db()) as conn:
            db.insert(conn, "mesh_assets", {
                "id": db.new_id(), "run_id": run_id, "kind": "poisson", "path": mesh_rel,
                "checksum": storage.sha256_file(mesh_dest), "triangles": None,
                "format": "ply", "created_at": db.utcnow(),
            })

    # ---- 3D Gaussian Splatting (real appearance reconstruction, optional)
    gs_rel = None
    gaussian = {"status": "disabled", "reason": "gaussian_splatting='off'"}
    if getattr(config, "gaussian_splatting", "off") == "auto":
        config.gaussian_splatting = "on" if get_settings().allow_3dgs else "off"
    if not valid and getattr(config, "gaussian_splatting", "off") != "off":
        gaussian = {"status": "skipped", "reason": f"skipped: {validity['reason']}"}
    elif getattr(config, "gaussian_splatting", "off") != "off":
        settings_gs = get_settings()
        if not settings_gs.allow_3dgs:
            gaussian = {"status": "disabled", "reason": "ATLAS_3DGS is not enabled"}
        else:
            try:
                from .reconstruction.gaussian_splatting import GaussianSplatConfig, run_gaussian_splatting
                ctx.progress("gaussian_splatting", 0.97, "training 3D Gaussian Splatting (appearance layer)")
                gs_out = run_gaussian_splatting(
                    model,
                    Path(result.get("images_dir") or image_dir),
                    scene / "gaussians",
                    GaussianSplatConfig(
                        enabled=True,
                        iterations=int(getattr(config, "gs_iterations", 3000)),
                        image_max_size=int(getattr(config, "gs_image_max_size", 1600)),
                        holdout_every=int(getattr(config, "gs_holdout_every", 8)),
                        max_gaussians=int(getattr(config, "gs_max_gaussians", 500000)),
                    ),
                    on_progress=lambda stage, frac, message: ctx.progress(stage, 0.97 + 0.02 * frac, message),
                    init_points=filt_pts if is_measured_dense else None,
                    init_colors=filt_cols if is_measured_dense else None,
                )
                gaussian = gs_out.manifest()
                if gs_out.ply_path and Path(gs_out.ply_path).exists():
                    gs_rel = storage.rel_to_data_root(Path(gs_out.ply_path))
                    try:
                        import shutil as _shutil
                        _canon = scene / "gaussians.ply"
                        _shutil.copy2(gs_out.ply_path, _canon)
                        gaussian["canonical_ply"] = str(_canon)
                    except Exception:
                        pass
            except Exception as exc:
                gaussian = {"status": "failed", "reason": f"{type(exc).__name__}: {exc}"}
        _run_log(run_id, "gaussian_splatting", f"3DGS {gaussian.get('status')}: {gaussian.get('reason','') or gaussian.get('gaussian_count','')}")

    with db.session(_db()) as conn:
        db.insert(conn, "point_cloud_assets", {
            "id": db.new_id(), "run_id": run_id, "kind": "filtered",
            "path": storage.rel_to_data_root(filtered_ply),
            "checksum": storage.sha256_file(filtered_ply),
            "point_count": int(len(filt_pts)), "format": "ply", "created_at": db.utcnow(),
        })

    # ---- metrics + validity gate (computed before manifest)
    db_stats: dict[str, Any] = {}
    if engine_used == "colmap_cli":
        db_stats = ColmapCliReconstructor().read_database_stats(work_root / "database.db")
    has_gs = isinstance(gaussian, dict) and gaussian.get('status') == 'ok' and int(gaussian.get('gaussian_count') or 0) > 0
    if not valid and collapsed:
        _run_log(run_id, "geometry", f"invalid: geometry collapsed (spread_ratio={spread:.6f}); keep captures with overlap/parallax", "warning")
    if has_gs and not is_measured_dense:
        _run_log(run_id, "gaussian_splatting", "3DGS available as appearance layer; geometry is still sparse/densified (not measured dense)", "warning")
    duration = time.time() - started

    # ---- manifest
    stats = pc.bounds(filt_pts)
    manifest = build_manifest(
        model, filt_pts,
        scale_status="relative",
        units="reconstruction_units",
        extra={
            "run_id": run_id,
            "valid": bool(valid),
            "geometry_source": source,
            "geometry_label": source,
            "point_source": str(source),
            "is_measured_dense": is_measured_dense,
            "is_interpolated_fallback": str(source) == "densified_sparse",
            "dense_status": result.get("dense_status"),
            "dense_reason": result.get("dense_reason"),
            "dense_report": result.get("dense_report"),
            "matcher": result.get("matcher"),
            "warnings": result.get("warnings", []) + (["geometry collapsed: spread_ratio too small"] if collapsed else []) + (["dense_mvs produced too few points"] if dense_poor else []) + (["appearance-only 3DGS available; geometry is not dense-measured"] if (has_gs and not is_measured_dense) else []),
            "pointcloud": {
                "binary": "scene/points.bin",
                "layout": "float32 xyz + uint8 rgb, stride 15 bytes",
                "count": packed,
                "ply": "scene/points.ply",
                "method": source,
                "density_notes": result.get("densify"),
                "is_measured_dense": source == "dense_mvs",
                "is_interpolated_fallback": source == "densified_sparse",
            },
            "mono_depth": {
                **mono.manifest(),
                "points_ply": mono_rel,
                "points_binary": "scene/mono_depth.bin" if mono_rel else None,
                "layer": "hypothesis_only",
                "note": (
                    "Depth Anything V2 Small. Relative scale fitted per view to SfM "
                    "points; fills only regions the proven cloud did not observe. "
                    "Never merged into the reconstruction and never georeferenced."
                ),
            },
            "mapanything": {
                **mapanything_layer.manifest(),
                "points_ply": mapanything_rel,
                "points_binary": "scene/mapanything.bin" if mapanything_rel else None,
                "layer": "independent_prediction",
                "note": (
                    "MapAnything (Apache-2.0) predicts dense metric geometry from the "
                    "solved camera poses. It is shown as its own layer, is never merged "
                    "into the COLMAP cloud and is never treated as measured."
                ),
            },
            "ptv3": {
                **ptv3_layer.manifest(),
                "points_ply": ptv3_rel,
                "labels_binary": ptv3_labels_rel,
                "label_layout": "int64 point index + int16 class id, 10 bytes per point",
                "layer": "advisory_semantics",
            },
            "mesh_ply": mesh_rel,
            "gaussian_splatting": gaussian,
            # COLMAP sees staged file names; compare in that namespace, then map
            # back to the names the operator uploaded.
            "unregistered_images": sorted(
                img["original_name"] for img in images
                if Path(img["stored_path"]).name not in registered_model_names
            ),
        },
    )
    (scene / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")


    with db.session(_db()) as conn:
        db.insert(conn, "reconstruction_metrics", {
            "run_id": run_id,
            "images_total": len(images),
            "images_registered": registered,
            "images_failed": len(images) - registered,
            "sparse_points": sparse_points,
            "dense_points": int(len(points)),
            "filtered_points": int(len(filt_pts)),
            "cameras": len(model.cameras),
            "mean_reprojection_error": model.mean_reprojection_error,
            "features_total": db_stats.get("keypoints"),
            "matches_verified": db_stats.get("verified_inliers"),
            "duration_s": round(duration, 2),
            "peak_rss_mb": _peak_rss_mb(),
            "notes_json": db.dumps({
                "engine": engine_used,
                "matcher": result.get("matcher"),
                "geometry_label": source,
                "colmap_version": result.get("colmap_version"),
                "dense_status": result.get("dense_status"),
                "dense_reason": result.get("dense_reason"),
                "dense_report": result.get("dense_report"),
                "mono_depth": mono.manifest(),
                "gpu_note": result.get("gpu_note"),
                "outlier_points_removed": removed,
                "voxel_size": voxel,
                "colmap_db": db_stats,
            }),
        })
        prev = db.query_one(
            conn,
            "SELECT id FROM reconstruction_runs WHERE project_id = ? AND is_valid = 1 AND id != ? ORDER BY finished_at DESC LIMIT 1",
            (project_id, run_id),
        )
        version = (db.query_one(conn, "SELECT COALESCE(MAX(version), 0) AS v FROM scene_versions WHERE project_id = ?", (project_id,)) or {"v": 0})["v"] + 1
        if valid:
            manifest_path = scene / "manifest.json"
            db.insert(conn, "scene_versions", {
                "id": db.new_id(), "project_id": project_id, "run_id": run_id, "version": version,
                "manifest": json.dumps(manifest), "checksum": storage.sha256_file(manifest_path),
                "created_at": db.utcnow(),
            })
        db.update(conn, "reconstruction_runs", "id", run_id, {
            "status": "completed" if valid else "invalid",
            "stage": "done", "finished_at": db.utcnow(), "is_valid": 1 if valid else 0,
        })
        if prev and valid:
            db.update(conn, "reconstruction_runs", "id", prev["id"], {"superseded_by": run_id})
        db.update(conn, "projects", "id", project_id, {"status": "reconstructed", "updated_at": db.utcnow()})

    msg = (
        f"{registered}/{len(images)} images registered, {sparse_points} sparse points, "
        f"{len(filt_pts)} points in scene, {duration:.1f}s"
    )
    ctx.progress("done", 1.0, msg)
    if collapsed:
        _run_log(run_id, "validation",
                 f"geometry collapsed: points span {spread:.4f} of the camera track", "error")
    if not valid:
        low_reg_hint = ""
        if len(images) >= 8 and registered <= max(4, len(images) // 4):
            low_reg_hint = (
                f" - only {registered}/{len(images)} frames aligned (common with pass-by "
                "clips or moving targets against static backgrounds; use a slower walkaround "
                "around a stationary subject with closer frame overlap)"
            )
        raise ReconstructionError(
            "validation",
            f"reconstruction rejected: {registered} registered images (need >= {MIN_REGISTERED_IMAGES}), "
            f"{sparse_points} sparse points (need >= {MIN_SPARSE_POINTS})"
            + (
                " - the geometry collapsed to a point: the cameras pivoted without "
                "moving, so there is no parallax to fix depth. Walk past the subject "
                "instead of turning on the spot."
                if collapsed
                else low_reg_hint
            ),
        )


# ------------------------------------------------------------------- semantics
def run_perception_job(ctx: JobContext, project_id: str, run_id: str, prompts: list[str], max_images: int = 12) -> None:
    from .perception.detector import build_detector
    from .perception.fusion import Observation, derive_relationships, fuse_observations
    from .perception.segmenter import build_segmenter, save_mask

    with db.session(_db()) as conn:
        run = db.query_one(conn, "SELECT * FROM reconstruction_runs WHERE id = ?", (run_id,))
        scene_rows = db.query_all(conn, "SELECT * FROM scene_versions WHERE run_id = ?", (run_id,))
        poses = db.query_all(conn, "SELECT * FROM camera_poses WHERE run_id = ? AND registered = 1", (run_id,))
        asset_rows = db.query_all(conn, "SELECT * FROM image_assets WHERE project_id = ?", (project_id,))
        # Clear any prior perception outputs for this run so re-running doesn't duplicate rows.
        obs_ids = [r["id"] for r in db.query_all(conn, "SELECT id FROM object_observations WHERE run_id = ?", (run_id,))]
        for oid in obs_ids:
            conn.execute("DELETE FROM semantic_masks WHERE observation_id = ?", (oid,))
        conn.execute("DELETE FROM object_observations WHERE run_id = ?", (run_id,))
        conn.execute("DELETE FROM spatial_objects WHERE project_id = ? AND run_id = ?", (project_id, run_id))
        conn.execute("DELETE FROM spatial_relationships WHERE project_id = ?", (project_id,))
    images_by_id = {i["id"]: i for i in asset_rows}
    images_by_stored = {Path(i["stored_path"]).name: i for i in asset_rows if i.get("stored_path")}
    images_by_orig = {i["original_name"]: i for i in asset_rows}
    if not run or not scene_rows:
        raise ValueError("perception needs a valid reconstruction for this run")
    if not poses:
        raise ValueError("no registered camera poses for this run")

    detector = build_detector()
    ok, reason = detector.available()
    if not ok:
        raise RuntimeError(reason)
    segmenter = build_segmenter()
    seg_ok, seg_reason = segmenter.available()

    scene = storage.scene_dir(project_id, run_id)
    manifest = json.loads((scene / "manifest.json").read_text(encoding="utf-8"))
    from .reconstruction.parsing import read_model

    model = read_model(_find_model_dir(project_id, run_id))
    points = read_ply(scene / "points.ply").points

    observations: list[Observation] = []
    matched_rows: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for pose in poses:
        asset = (
            images_by_id.get(pose.get("image_id"))
            or images_by_stored.get(pose["image_name"])
            or images_by_orig.get(pose["image_name"])
        )
        if asset is not None:
            matched_rows.append((pose, asset))
        if len(matched_rows) >= max_images:
            break
    for idx, (pose, asset) in enumerate(matched_rows):
        ctx.raise_if_cancelled("perception")
        path = image_abs_path(asset)
        ctx.progress("perception", 0.05 + 0.55 * idx / max(1, len(matched_rows)), f"detecting in {asset['original_name']}")
        try:
            detections = detector.detect(path, prompts, threshold=0.25)
        except Exception as exc:
            ctx.log("perception", f"detection failed on {pose['image_name']}: {exc}", "warning")
            continue

        masks = []
        if seg_ok and detections:
            try:
                masks = segmenter.segment(path, [d.box for d in detections])
            except Exception as exc:
                ctx.log("perception", f"segmentation failed on {pose['image_name']}: {exc}", "warning")
                masks = []

        for det_idx, det in enumerate(detections):
            obs_id = db.new_id()
            mask_path = None
            if det_idx < len(masks):
                mask_path = storage.scene_dir(project_id, run_id) / "masks" / f"{obs_id}.png"
                try:
                    save_mask(masks[det_idx], mask_path)
                    mask_rel = storage.rel_to_data_root(mask_path)
                except Exception:
                    mask_rel = None
            else:
                mask_rel = None
            with db.session(_db()) as conn:
                db.insert(conn, "object_observations", {
                    "id": obs_id, "object_id": None, "image_id": asset["id"], "run_id": run_id,
                    "label": det.label, "confidence": det.confidence,
                    "bbox_json": db.dumps(list(det.box)),
                    "mask_path": mask_rel,
                    "model_name": detector.name, "model_version": detector.version,
                    "status": "2d_only", "depth_samples": 0, "created_at": db.utcnow(),
                })
                if mask_rel:
                    db.insert(conn, "semantic_masks", {
                        "id": db.new_id(), "observation_id": obs_id, "path": mask_rel,
                        "checksum": storage.sha256_file(mask_path), "format": "png",
                    })
            observations.append(Observation(
                image_name=pose["image_name"], label=det.label, confidence=det.confidence,
                box=det.box, observation_id=obs_id,
            ))

    ctx.progress("fusion", 0.65, f"fusing {len(observations)} observations into 3D")
    diag = float(manifest.get("points", {}).get("diagonal") or 0.0) or 1.0
    objects, orphans = fuse_observations(observations, model, points, diag, db.new_id)

    with db.session(_db()) as conn:
        for obj in objects:
            db.insert(conn, "spatial_objects", {
                "id": obj.id, "project_id": project_id, "run_id": run_id, "class_name": obj.label,
                "centroid_x": float(obj.centroid[0]), "centroid_y": float(obj.centroid[1]),
                "centroid_z": float(obj.centroid[2]),
                "bbox_json": db.dumps({
                    "min": [float(v) for v in obj.bbox_min],
                    "max": [float(v) for v in obj.bbox_max],
                }),
                "observation_count": obj.observation_count,
                "detection_confidence": obj.detection_confidence,
                "identity_confidence": obj.identity_confidence,
                "provenance_json": db.dumps({"engine": "atlas_fusion_v1", "detector": detector.name,
                                             "segmenter": segmenter.name if seg_ok else None}),
                "created_at": db.utcnow(), "last_observed_at": db.utcnow(),
            })
        for rel in derive_relationships(objects, diag, db.new_id):
            db.insert(conn, "spatial_relationships", {"project_id": project_id, **rel})

    # Link observations to their fused object where 3D evidence existed.
    with db.session(_db()) as conn:
        for obj in objects:
            for obs in obj.observations:
                if obs.observation_id:
                    db.update(conn, "object_observations", "id", obs.observation_id, {
                        "object_id": obj.id, "status": "3d_fused", "depth_samples": obs.support_points,
                    })
        for obs in orphans:
            if obs.observation_id:
                db.update(conn, "object_observations", "id", obs.observation_id, {
                    "status": "2d_only", "depth_samples": obs.support_points,
                })
    ctx.progress("fusion", 0.9, "linking observations")

    manifest["objects"] = [o.as_dict() for o in objects]
    manifest["orphan_observations"] = len(orphans)
    manifest["perception"] = {
        "detector": detector.name, "detector_version": detector.version,
        "segmenter": segmenter.name if seg_ok else None,
        "segmenter_reason": None if seg_ok else seg_reason,
        "objects_with_geometry": len(objects),
        "observations_total": len(observations),
    }
    (scene / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    with db.session(_db()) as conn:
        db.update(conn, "scene_versions", "run_id", run_id, {"manifest": json.dumps(manifest)})

    ctx.progress("done", 1.0, f"{len(objects)} object(s) with 3D geometry, {len(orphans)} observation(s) kept 2D-only")


def _find_model_dir(project_id: str, run_id: str) -> Path:
    base = storage.colmap_dir(project_id, run_id) / "sparse"
    candidates = sorted({p.parent for p in base.rglob("images.bin")}) if base.exists() else []
    if not candidates:
        raise FileNotFoundError(f"no sparse model for run {run_id}")
    return max(candidates, key=lambda p: (p / "images.bin").stat().st_size)


# ------------------------------------------------------------------ job launchers
def start_quality_job(project_id: str) -> str:
    ctx = job_runner.create_job(project_id, "quality")
    job_runner.submit(ctx, lambda c: run_quality_job(c, project_id))
    return ctx.job_id


def start_video_job(project_id: str, video_path: Path, max_frames: int = 60, max_size: int = 1600) -> str:
    ctx = job_runner.create_job(project_id, "video")
    job_runner.submit(ctx, lambda c: run_video_job(c, project_id, video_path, max_frames, max_size))
    return ctx.job_id


def start_reconstruction_job(project_id: str, preset: str, overrides: dict[str, Any] | None = None) -> tuple[str, str]:
    run_id, config = create_run(project_id, preset, overrides)
    ctx = job_runner.create_job(project_id, "reconstruction", run_id=run_id)
    with db.session(_db()) as conn:
        db.update(conn, "reconstruction_runs", "id", run_id, {"job_id": ctx.job_id})
    job_runner.submit(ctx, lambda c: run_reconstruction_job(c, project_id, run_id, config))
    return ctx.job_id, run_id


def start_perception_job(project_id: str, run_id: str, prompts: list[str], max_images: int = 12) -> str:
    ctx = job_runner.create_job(project_id, "perception", run_id=run_id)
    job_runner.submit(ctx, lambda c: run_perception_job(c, project_id, run_id, prompts, max_images))
    return ctx.job_id


