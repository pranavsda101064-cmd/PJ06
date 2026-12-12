"""FastAPI surface for ATLAS.

Edge-first design:
* single process, SQLite, files on disk - no external services, no cloud calls
* the built frontend (static files) is served by this same process, so the
  Jetson needs no Node.js at runtime
* long operations are queued to an in-process worker and polled by the UI
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .. import db, storage
from ..capabilities import get_capabilities
from ..config import REPO_ROOT, ensure_data_root, get_settings
from ..jobs.runner import job_runner
from ..pipeline import (
    start_perception_job,
    start_quality_job,
    start_reconstruction_job,
    start_video_job,
)
from ..reconstruction import PRESETS
from ..vision.ingest import IngestError, ingest_bytes

app = FastAPI(title="PROJECT ATLAS", version="0.1.0")


@app.on_event("startup")
def _startup() -> None:
    root = ensure_data_root()
    db.init_db(get_settings().db_path)
    _seed_registry()
    # Mark any jobs/runs left mid-flight from an interrupted server as failed.
    with db.session(_db()) as conn:
        now = db.utcnow()
        conn.execute(
            "UPDATE processing_jobs SET status = 'failed', error = COALESCE(error, 'interrupted by server restart'), updated_at = ? WHERE status IN ('running', 'queued')",
            (now,),
        )
        conn.execute(
            "UPDATE reconstruction_runs SET status = 'failed', error = COALESCE(error, 'interrupted by server restart'), finished_at = COALESCE(finished_at, ?) WHERE status IN ('running', 'queued')",
            (now,),
        )
    print(f"[atlas] data root: {root}")
    print(f"[atlas] database : {get_settings().db_path}")


def _db() -> Path:
    return get_settings().db_path


# ------------------------------------------------------------------- schemas
class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = ""


class ReconstructionRequest(BaseModel):
    preset: str = "standard"
    overrides: dict[str, Any] = Field(default_factory=dict)


class PerceptionRequest(BaseModel):
    run_id: str | None = None
    prompts: list[str] = Field(default_factory=lambda: ["building", "door", "window", "tree", "pole", "road", "vehicle", "chair", "table"])
    max_images: int = 12


# -------------------------------------------------------------------- health
@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "data_root": str(get_settings().data_root)}


@app.get("/api/capabilities")
def capabilities() -> dict[str, Any]:
    return get_capabilities()


@app.get("/api/presets")
def presets() -> dict[str, Any]:
    return {
        name: {
            "max_image_size": p.max_image_size,
            "max_num_features": p.max_num_features,
            "run_dense": p.run_dense,
            "mesh": p.mesh,
            "num_threads": p.num_threads,
            "matcher": p.matcher,
            "mono_depth": p.mono_depth,
            "mapping_attempts": p.mapping_attempts,
        }
        for name, p in PRESETS.items()
    }


# ------------------------------------------------------------------ projects
@app.post("/api/projects")
def create_project(payload: ProjectCreate) -> dict[str, Any]:
    project_id = db.new_id()
    now = db.utcnow()
    with db.session(_db()) as conn:
        db.insert(conn, "projects", {
            "id": project_id, "name": payload.name, "description": payload.description,
            "created_at": now, "updated_at": now, "status": "created",
            "scale_status": "relative", "metadata_json": "{}",
        })
    storage.project_dir(project_id)
    return get_project(project_id)


@app.get("/api/projects")
def list_projects() -> list[dict[str, Any]]:
    with db.session(_db()) as conn:
        rows = db.query_all(conn, "SELECT * FROM projects ORDER BY created_at DESC")
        for row in rows:
            row["image_count"] = (db.query_one(
                conn, "SELECT COUNT(*) AS c FROM image_assets WHERE project_id = ?", (row["id"],)
            ) or {"c": 0})["c"]
            row["metadata"] = json.loads(row.pop("metadata_json") or "{}")
    return rows


@app.get("/api/projects/{project_id}")
def get_project(project_id: str) -> dict[str, Any]:
    with db.session(_db()) as conn:
        row = db.query_one(conn, "SELECT * FROM projects WHERE id = ?", (project_id,))
        if not row:
            raise HTTPException(404, "project not found")
        row["image_count"] = (db.query_one(
            conn, "SELECT COUNT(*) AS c FROM image_assets WHERE project_id = ?", (project_id,)
        ) or {"c": 0})["c"]
        row["metadata"] = json.loads(row.pop("metadata_json") or "{}")
        row["runs"] = db.query_all(
            conn,
            """SELECT r.*, m.images_registered, m.images_total, m.sparse_points, m.filtered_points,
                      m.mean_reprojection_error, m.duration_s
               FROM reconstruction_runs r LEFT JOIN reconstruction_metrics m ON m.run_id = r.id
               WHERE r.project_id = ? ORDER BY r.created_at DESC""",
            (project_id,),
        )
    return row


# -------------------------------------------------------------------- images
@app.post("/api/projects/{project_id}/images")
async def upload_images(project_id: str, files: list[UploadFile] = File(...)) -> dict[str, Any]:
    limit = get_settings().max_upload_mb * 1024 * 1024
    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    with db.session(_db()) as conn:
        project = db.query_one(conn, "SELECT id FROM projects WHERE id = ?", (project_id,))
        if not project:
            raise HTTPException(404, "project not found")
        for upload in files:
            data = await upload.read()
            if len(data) > limit:
                rejected.append({"name": upload.filename, "reason": f"larger than {get_settings().max_upload_mb} MB"})
                continue
            try:
                row, created = ingest_bytes(
                    conn, project_id, upload.filename or "upload", data,
                    source_kind="image",
                )
            except IngestError as exc:
                rejected.append({"name": upload.filename, "reason": str(exc)})
                continue
            accepted.append({"id": row["id"], "name": row["original_name"], "created": created,
                             "width": row["width"], "height": row["height"]})
    return {"accepted": accepted, "rejected": rejected, "duplicates": sum(1 for a in accepted if not a["created"])}


@app.post("/api/projects/{project_id}/videos")
async def upload_video(
    project_id: str,
    file: UploadFile = File(...),
    max_frames: int = 60,
    max_size: int = 1600,
) -> dict[str, Any]:
    """Accept one video, extract bounded frames, then analyse them.

    The upload is streamed to disk in chunks so a large clip never sits fully in
    memory - important on an 8 GB device.
    """
    from ..vision.video import SUPPORTED_VIDEO_EXTENSIONS

    name = file.filename or "video.mp4"
    suffix = Path(name).suffix.lower()
    if suffix not in SUPPORTED_VIDEO_EXTENSIONS:
        raise HTTPException(400, f"unsupported video type '{suffix}' (accepted: {sorted(SUPPORTED_VIDEO_EXTENSIONS)})")
    with db.session(_db()) as conn:
        if not db.query_one(conn, "SELECT id FROM projects WHERE id = ?", (project_id,)):
            raise HTTPException(404, "project not found")

    storage.project_dir(project_id)
    video_dir = storage.project_dir(project_id) / "videos"
    video_dir.mkdir(parents=True, exist_ok=True)
    target = video_dir / storage.safe_name(name)
    limit = get_settings().max_upload_mb * 1024 * 1024
    written = 0
    with open(target, "wb") as fh:
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            written += len(chunk)
            if written > limit:
                fh.close()
                target.unlink(missing_ok=True)
                raise HTTPException(413, f"video larger than {get_settings().max_upload_mb} MB")
            fh.write(chunk)
    try:
        job_id = start_video_job(project_id, target, max_frames=max(4, min(max_frames, 300)), max_size=max_size)
    except Exception as exc:
        raise HTTPException(400, str(exc))
    return {"job_id": job_id, "video": name, "bytes": written}


@app.get("/api/projects/{project_id}/images")
def list_images(project_id: str) -> list[dict[str, Any]]:
    with db.session(_db()) as conn:
        rows = db.query_all(
            conn,
            """SELECT i.*, m.make, m.model, m.captured_at, m.focal_length,
                      q.blur_score, q.exposure_score, q.texture_score, q.flags_json, q.duplicate_of
               FROM image_assets i
               LEFT JOIN image_metadata m ON m.image_id = i.id
               LEFT JOIN image_quality_reports q ON q.image_id = i.id
               WHERE i.project_id = ? ORDER BY i.created_at""",
            (project_id,),
        )
    for row in rows:
        row["flags"] = json.loads(row.pop("flags_json") or "[]")
        row.pop("stored_path", None)
    return rows


@app.get("/api/images/{image_id}/file")
def image_file(image_id: str) -> FileResponse:
    with db.session(_db()) as conn:
        row = db.query_one(conn, "SELECT * FROM image_assets WHERE id = ?", (image_id,))
    if not row:
        raise HTTPException(404, "image not found")
    path = storage.abs_from_data_root(row["stored_path"])
    if not path.exists():
        raise HTTPException(404, "image file missing on disk")
    return FileResponse(path)


@app.get("/api/images/{image_id}/thumb")
def image_thumb(image_id: str) -> FileResponse:
    with db.session(_db()) as conn:
        row = db.query_one(conn, "SELECT * FROM image_assets WHERE id = ?", (image_id,))
    if not row:
        raise HTTPException(404, "image not found")
    if row.get("thumb_path"):
        path = storage.abs_from_data_root(row["thumb_path"])
        if path.exists():
            return FileResponse(path)
    return image_file(image_id)


# ------------------------------------------------------------------ analysis
@app.post("/api/projects/{project_id}/quality")
def run_quality(project_id: str) -> dict[str, Any]:
    with db.session(_db()) as conn:
        count = (db.query_one(conn, "SELECT COUNT(*) AS c FROM image_assets WHERE project_id = ?", (project_id,)) or {"c": 0})["c"]
    if count == 0:
        raise HTTPException(400, "project has no images")
    return {"job_id": start_quality_job(project_id)}


@app.post("/api/projects/{project_id}/reconstructions")
def run_reconstruction(project_id: str, payload: ReconstructionRequest = Body(...)) -> dict[str, Any]:
    with db.session(_db()) as conn:
        count = (db.query_one(conn, "SELECT COUNT(*) AS c FROM image_assets WHERE project_id = ?", (project_id,)) or {"c": 0})["c"]
    if count < 2:
        raise HTTPException(400, "at least 2 images are required")
    try:
        job_id, run_id = start_reconstruction_job(project_id, payload.preset, payload.overrides)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"job_id": job_id, "run_id": run_id}


@app.post("/api/projects/{project_id}/perception")
def run_perception(project_id: str, payload: PerceptionRequest) -> dict[str, Any]:
    with db.session(_db()) as conn:
        if payload.run_id:
            run = db.query_one(conn, "SELECT * FROM reconstruction_runs WHERE id = ? AND project_id = ?", (payload.run_id, project_id))
        else:
            run = db.query_one(
                conn,
                "SELECT * FROM reconstruction_runs WHERE project_id = ? AND is_valid = 1 ORDER BY finished_at DESC LIMIT 1",
                (project_id,),
            )
    if not run:
        raise HTTPException(400, "no valid reconstruction available for perception")
    return {"job_id": start_perception_job(project_id, run["id"], payload.prompts, payload.max_images)}


@app.get("/api/runs/{run_id}")
def get_run(run_id: str) -> dict[str, Any]:
    with db.session(_db()) as conn:
        run = db.query_one(conn, "SELECT * FROM reconstruction_runs WHERE id = ?", (run_id,))
        if not run:
            raise HTTPException(404, "run not found")
        run["metrics"] = db.query_one(conn, "SELECT * FROM reconstruction_metrics WHERE run_id = ?", (run_id,))
        run["config"] = json.loads(run.pop("config_json") or "{}")
        run["logs"] = db.query_all(conn, "SELECT stage, level, message, created_at FROM reconstruction_logs WHERE run_id = ? ORDER BY id", (run_id,))[-200:]
        run["point_clouds"] = db.query_all(conn, "SELECT kind, point_count, format FROM point_cloud_assets WHERE run_id = ?", (run_id,))
        run["meshes"] = db.query_all(conn, "SELECT kind, format FROM mesh_assets WHERE run_id = ?", (run_id,))
        run["poses"] = db.query_all(conn, "SELECT image_name, registered FROM camera_poses WHERE run_id = ?", (run_id,))
    return run


# --------------------------------------------------------------------- jobs
@app.get("/api/jobs/{job_id}")
def get_job(job_id: str) -> dict[str, Any]:
    with db.session(_db()) as conn:
        job = db.query_one(conn, "SELECT * FROM processing_jobs WHERE id = ?", (job_id,))
        if not job:
            raise HTTPException(404, "job not found")
        job["events"] = db.query_all(
            conn, "SELECT stage, progress, message, level, created_at FROM job_events WHERE job_id = ? ORDER BY id", (job_id,)
        )[-300:]
    return job


@app.post("/api/jobs/{job_id}/cancel")
def cancel_job(job_id: str) -> dict[str, Any]:
    return {"cancelled": job_runner.cancel(job_id)}


@app.get("/api/projects/{project_id}/jobs")
def project_jobs(project_id: str) -> list[dict[str, Any]]:
    with db.session(_db()) as conn:
        return db.query_all(conn, "SELECT * FROM processing_jobs WHERE project_id = ? ORDER BY created_at DESC LIMIT 50", (project_id,))


# -------------------------------------------------------------------- scene
def _latest_scene(project_id: str, version: int | None = None, run_id: str | None = None) -> tuple[dict[str, Any], str]:
    with db.session(_db()) as conn:
        row = None
        if run_id:
            row = db.query_one(conn, "SELECT * FROM scene_versions WHERE project_id = ? AND run_id = ? ORDER BY version DESC LIMIT 1", (project_id, run_id))
        elif version is not None:
            row = db.query_one(conn, "SELECT * FROM scene_versions WHERE project_id = ? AND version = ?", (project_id, version))
        if row is None and run_id is None and version is None:
            row = db.query_one(
                conn,
                """SELECT sv.* FROM scene_versions sv
                   JOIN reconstruction_runs rr ON rr.id = sv.run_id
                   WHERE sv.project_id = ? AND rr.is_valid = 1
                   ORDER BY sv.version DESC LIMIT 1""",
                (project_id,),
            )
        if row is None and run_id is None and version is None:
            # Fallback: show latest scene even if invalid, but caller/UI can see run validity via manifest.
            row = db.query_one(
                conn, "SELECT * FROM scene_versions WHERE project_id = ? ORDER BY version DESC LIMIT 1", (project_id,)
            )
        if not row:
            raise HTTPException(404, "project has no valid reconstruction yet")
        manifest = json.loads(row["manifest"])
        objects = db.query_all(
            conn, "SELECT * FROM spatial_objects WHERE project_id = ? AND run_id = ?", (project_id, row["run_id"])
        )
        rels = db.query_all(conn, "SELECT * FROM spatial_relationships WHERE project_id = ?", (project_id,))
        observations = db.query_all(
            conn,
            "SELECT o.*, i.original_name FROM object_observations o JOIN image_assets i ON i.id = o.image_id WHERE o.run_id = ?",
            (row["run_id"],),
        )
    manifest["version"] = row["version"]
    manifest["run_id"] = row["run_id"]
    manifest["objects"] = [
        {
            **obj,
            "bbox": json.loads(obj.pop("bbox_json") or "null"),
            "provenance": json.loads(obj.pop("provenance_json") or "{}"),
            "centroid": [obj.pop("centroid_x"), obj.pop("centroid_y"), obj.pop("centroid_z")],
            "observations": [
                {
                    "id": o["id"], "image_id": o["image_id"], "image_name": o["original_name"],
                    "label": o["label"], "confidence": o["confidence"],
                    "bbox": json.loads(o["bbox_json"]), "status": o["status"],
                    "support_points": o["depth_samples"],
                }
                for o in observations if o.get("object_id") == obj["id"]
            ],
        }
        for obj in objects
    ]
    manifest["relationships"] = rels
    return manifest, row["run_id"]


@app.get("/api/projects/{project_id}/scene")
def get_scene(project_id: str, version: int | None = None, run_id: str | None = None) -> dict[str, Any]:
    manifest, _ = _latest_scene(project_id, version=version, run_id=run_id)
    return manifest


@app.get("/api/projects/{project_id}/scene/versions")
def scene_versions(project_id: str) -> list[dict[str, Any]]:
    from .. import db
    with db.session(_db()) as conn:
        rows = db.query_all(
            conn,
            """
            SELECT sv.id, sv.version, sv.run_id, sv.created_at, sv.checksum,
                   rr.status AS run_status, rr.stage AS run_stage, rr.is_valid,
                   rr.preset, rr.started_at, rr.finished_at, rr.error
            FROM scene_versions sv
            JOIN reconstruction_runs rr ON rr.id = sv.run_id
            WHERE sv.project_id = ?
            ORDER BY sv.version DESC
            """,
            (project_id,),
        )
    out = []
    for r in rows:
        item = dict(r)
        # attach small manifest summary for compare UI
        try:
            mpath = storage.run_dir(project_id, r["run_id"]) / "scene" / "manifest.json"
            if mpath.exists():
                m = json.loads(mpath.read_text(encoding="utf-8"))
                item["summary"] = {
                    "point_count": (m.get("points") or {}).get("count"),
                    "filtered_point_count": (m.get("pointcloud") or {}).get("count"),
                    "valid": m.get("valid"),
                    "dense_source": m.get("geometry_source"),
                    "gaussian_splatting": (m.get("gaussian_splatting") or {}).get("status"),
                    "mesh": bool(m.get("mesh_ply")),
                }
        except Exception:
            pass
        out.append(item)
    return out


@app.get("/api/projects/{project_id}/scene/versions/{version}")
def scene_version(project_id: str, version: int) -> dict[str, Any]:
    from .. import db
    with db.session(_db()) as conn:
        row = db.query_one(
            conn,
            "SELECT run_id FROM scene_versions WHERE project_id=? AND version=?",
            (project_id, version),
        )
        if row is None:
            raise HTTPException(404, "scene version not found")
        run_id = row["run_id"]
    manifest_path = storage.run_dir(project_id, run_id) / "scene" / "manifest.json"
    if not manifest_path.exists():
        raise HTTPException(404, "scene manifest missing")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    with db.session(_db()) as conn:
        objects = db.query_all(conn, "SELECT * FROM spatial_objects WHERE run_id = ?", (run_id,))
        rels = db.query_all(conn, "SELECT * FROM spatial_relationships WHERE project_id = ?", (project_id,))
    manifest["version"] = version
    manifest["run_id"] = run_id
    manifest["objects"] = [{"id": o["id"], "class_name": o["class_name"], "centroid": [o["centroid_x"], o["centroid_y"], o["centroid_z"]], "observation_count": o["observation_count"], "detection_confidence": o["detection_confidence"]} for o in objects]
    manifest["relationships"] = rels
    return manifest


@app.get("/api/projects/{project_id}/scene/points.bin")
def scene_points(project_id: str, version: int | None = None, run_id: str | None = None) -> Response:
    manifest, run_id = _latest_scene(project_id, version=version, run_id=run_id)
    path = storage.run_dir(project_id, run_id) / "scene" / "points.bin"
    if not path.exists():
        raise HTTPException(404, "point cloud binary not generated")
    return FileResponse(path, media_type="application/octet-stream")


@app.get("/api/projects/{project_id}/scene/mesh.ply")
def scene_mesh(project_id: str, version: int | None = None, run_id: str | None = None) -> FileResponse:
    manifest, run_id = _latest_scene(project_id, version=version, run_id=run_id)
    if not manifest.get("mesh_ply"):
        raise HTTPException(404, "no mesh for this reconstruction")
    path = storage.run_dir(project_id, run_id) / "scene" / "mesh.ply"
    if not path.exists():
        raise HTTPException(404, "mesh file missing")
    return FileResponse(path, media_type="application/octet-stream")


@app.get("/api/projects/{project_id}/scene/points.ply")
def scene_points_ply(project_id: str, version: int | None = None, run_id: str | None = None) -> FileResponse:
    manifest, run_id = _latest_scene(project_id, version=version, run_id=run_id)
    path = storage.run_dir(project_id, run_id) / "scene" / "points.ply"
    if not path.exists():
        raise HTTPException(404, "point cloud not generated")
    return FileResponse(path, media_type="application/octet-stream")


@app.get("/api/projects/{project_id}/scene/mapanything.bin")
def scene_mapanything(project_id: str, version: int | None = None, run_id: str | None = None) -> FileResponse:
    manifest, run_id = _latest_scene(project_id, version=version, run_id=run_id)
    layer = manifest.get("mapanything") or {}
    path = storage.run_dir(project_id, run_id) / "scene" / "mapanything.bin"
    if layer.get("status") != "ok" or not path.exists():
        raise HTTPException(404, "no MapAnything metric layer for this reconstruction")
    return FileResponse(path, media_type="application/octet-stream")


@app.get("/api/projects/{project_id}/scene/mapanything.ply")
def scene_mapanything_ply(project_id: str, version: int | None = None, run_id: str | None = None) -> FileResponse:
    manifest, run_id = _latest_scene(project_id, version=version, run_id=run_id)
    layer = manifest.get("mapanything") or {}
    path = storage.run_dir(project_id, run_id) / "scene" / "mapanything.ply"
    if layer.get("status") != "ok" or not path.exists():
        raise HTTPException(404, "no MapAnything metric layer for this reconstruction")
    return FileResponse(path, media_type="application/octet-stream")


@app.get("/api/projects/{project_id}/scene/ptv3_labels.bin")
def scene_ptv3_labels(project_id: str, version: int | None = None, run_id: str | None = None) -> FileResponse:
    manifest, run_id = _latest_scene(project_id, version=version, run_id=run_id)
    layer = manifest.get("ptv3") or {}
    path = storage.run_dir(project_id, run_id) / "scene" / "ptv3_labels.bin"
    if layer.get("status") != "ok" or not path.exists():
        raise HTTPException(404, "no PTv3 semantic layer for this reconstruction")
    return FileResponse(path, media_type="application/octet-stream")


@app.get("/api/projects/{project_id}/scene/ptv3_semantics.ply")
def scene_ptv3_ply(project_id: str, version: int | None = None, run_id: str | None = None) -> FileResponse:
    manifest, run_id = _latest_scene(project_id, version=version, run_id=run_id)
    layer = manifest.get("ptv3") or {}
    path = storage.run_dir(project_id, run_id) / "scene" / "ptv3_semantics.ply"
    if layer.get("status") != "ok" or not path.exists():
        raise HTTPException(404, "no PTv3 semantic layer for this reconstruction")
    return FileResponse(path, media_type="application/octet-stream")


@app.get("/api/projects/{project_id}/scene/mono_depth.bin")
def scene_mono_depth(project_id: str, version: int | None = None, run_id: str | None = None) -> FileResponse:
    manifest, run_id = _latest_scene(project_id, version=version, run_id=run_id)
    layer = manifest.get("mono_depth") or {}
    path = storage.run_dir(project_id, run_id) / "scene" / "mono_depth.bin"
    if layer.get("status") != "ok" or not path.exists():
        raise HTTPException(404, "no monocular-depth hypothesis layer for this reconstruction")
    return FileResponse(path, media_type="application/octet-stream")



@app.get("/api/projects/{project_id}/scene/gaussians.ply")
def scene_gaussians(project_id: str, version: int | None = None, run_id: str | None = None) -> FileResponse:
    manifest, run_id = _latest_scene(project_id, version=version, run_id=run_id)
    layer = manifest.get("gaussian_splatting") or {}
    if layer.get("status") != "ok":
        raise HTTPException(404, f"no 3D Gaussian Splatting model for this reconstruction ({layer.get('status','missing')})")
    rel = layer.get("ply_path") or layer.get("model_path")
    candidates = []
    if rel:
        candidates.append(storage.abs_from_data_root(rel))
    candidates += [
        storage.run_dir(project_id, run_id) / "scene" / "gaussians.ply",
        storage.run_dir(project_id, run_id) / "scene" / "gaussian_splatting" / "point_cloud.ply",
        storage.run_dir(project_id, run_id) / "scene" / "gaussians" / "point_cloud.ply",
    ]
    path = next((c for c in candidates if c.exists()), None)
    if path is None:
        raise HTTPException(404, "3DGS PLY file missing")
    return FileResponse(path, media_type="application/octet-stream")

@app.get("/api/projects/{project_id}/scene/gaussians/meta.json")
def scene_gaussians_meta(project_id: str, version: int | None = None, run_id: str | None = None) -> dict[str, Any]:
    manifest, _ = _latest_scene(project_id, version=version, run_id=run_id)
    return manifest.get("gaussian_splatting") or {"status": "missing"}


@app.get("/api/projects/{project_id}/export")
def export_project(project_id: str) -> Response:
    import io, zipfile
    with db.session(_db()) as conn:
        project = db.query_one(conn, "SELECT * FROM projects WHERE id=?", (project_id,))
    if project is None:
        raise HTTPException(404, "project not found")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as z:
        # metadata
        with db.session(_db()) as conn:
            runs = db.query_all(conn, "SELECT * FROM reconstruction_runs WHERE project_id=? ORDER BY created_at DESC", (project_id,))
            scenes = db.query_all(conn, "SELECT * FROM scene_versions WHERE project_id=? ORDER BY version DESC", (project_id,))
            imgs = db.query_all(conn, "SELECT id,original_name,stored_path,checksum,width,height,source_kind,status,created_at FROM image_assets WHERE project_id=?", (project_id,))
        z.writestr("project.json", json.dumps(project, indent=2))
        z.writestr("runs.json", json.dumps(runs, indent=2))
        z.writestr("scene_versions.json", json.dumps(scenes, indent=2))
        z.writestr("images.json", json.dumps(imgs, indent=2))
        # latest scene artifacts
        try:
            manifest, run_id = _latest_scene(project_id)
            scene = storage.run_dir(project_id, run_id) / "scene"
            for name in ["manifest.json", "cameras.json", "points.ply", "points.bin", "mesh.ply", "gaussians.ply", "mapanything.ply", "ptv3_semantics.ply", "report.json"]:
                p = scene / name
                if p.exists():
                    z.write(p, f"scene/{name}")
            # include gaussian splatting outputs if present
            gs = scene / "gaussian_splatting"
            for name in ["point_cloud.ply", "cameras.json", "metrics.json", "train_config.json"]:
                p = gs / name
                if p.exists():
                    z.write(p, f"scene/gaussian_splatting/{name}")
            renders = gs / "renders"
            if renders.exists():
                for p in sorted(renders.glob("*.png"))[:8]:
                    z.write(p, f"scene/gaussian_splatting/renders/{p.name}")
        except HTTPException:
            pass
    buf.seek(0)
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="project_{project_id[:8]}_export.zip"'})

# ------------------------------------------------------------ model registry
DEFAULT_REGISTRY = [
    ("colmap", "reconstruction", "https://github.com/colmap/colmap", "n/a (algorithmic)",
     "BSD-3-Clause", "approved", "system binary", "Primary SfM + MVS engine. CUDA build detected from its own banner; dense PatchMatch needs CUDA."),
    ("open3d", "geometry", "https://github.com/isl-org/Open3D", "n/a (library)",
     "MIT", "approved", "optional", "Optional fast path for point-cloud filtering; NumPy fallback implemented."),
    ("aliked_lightglue", "matching", "https://github.com/cvg/LightGlue", "ALIKED vits + LightGlue (from kornia or lightglue package)",
     "Apache-2.0", "approved", "optional (not installed)",
     "Learned local features and matching selected by matcher='lightglue'. Local install only; explicit request fails honestly when absent."),
    ("grounding_dino_tiny", "detection", "https://github.com/IDEA-Research/GroundingDINO",
     "IDEA-Research/grounding-dino-tiny", "Apache-2.0 (verify checkpoint card before use)",
     "experimental", "not installed", "Open-vocabulary boxes. Never auto-downloaded."),
    ("sam2", "segmentation", "https://github.com/facebookresearch/sam2", "facebook/sam2.1-hiera-tiny",
     "Apache-2.0", "approved", "optional",
     "Box-prompted masks. Loaded from a local snapshot only; never auto-downloaded."),
    ("mapanything", "geometry", "https://github.com/facebookresearch/map-anything",
     "facebook/map-anything-apache", "Apache-2.0", "approved", "optional",
     "Feed-forward metric geometry shown as its own layer. Runs in an isolated venv and is never merged into the COLMAP cloud."),
    ("ptv3", "semantics", "https://github.com/Pointcept/Pointcept",
     "scannet-semseg-pt-v3m1-0-base", "CC-BY-NC-4.0", "experimental", "optional (research-only)",
     "Point Transformer V3 semantic labels (ScanNet-20). Research-only licence: disabled by default and never merged."),
    ("depth_anything_v2_small", "depth cue", "https://github.com/DepthAnything/Depth-Anything-V2",
     "depth-anything-v2-small", "Apache-2.0 (Small only; Base/Large/Giant are CC-BY-NC-4.0)",
     "approved", "optional (not installed)",
     "Hypothesis-only layer. Scale is fitted per view to SfM points; never merged and never georeferenced. Never auto-downloaded."),
    ("hloc", "matching", "https://github.com/cvg/Hierarchical-Localization", "n/a",
     "Apache-2.0 (repo), per-checkpoint licences differ", "deferred", "not installed",
     "Full hLoc pipeline is not used; ATLAS implements ALIKED+LightGlue directly to keep the edge footprint small."),
    ("mast3r", "matching", "https://github.com/naver/mast3r", "n/a",
     "CC-BY-NC-SA-4.0", "excluded", "not installed", "Non-commercial: excluded from ATLAS."),
    ("vggt", "reconstruction", "https://github.com/facebookresearch/vggt", "n/a",
     "FAIR non-commercial + acceptable-use restriction (transportation)", "excluded", "not installed",
     "Excluded for railway/transportation use."),
    ("vggt_omega", "reconstruction", "https://github.com/facebookresearch/vggt-omega", "n/a",
     "FAIR non-commercial + acceptable-use restriction", "excluded", "not installed", "Excluded."),
]


def _seed_registry() -> None:
    """Keep the registry current across upgrades, not just on first boot."""
    with db.session(_db()) as conn:
        for name, role, repo, ckpt, licence, status, version, notes in DEFAULT_REGISTRY:
            values = {
                "name": name, "role": role, "repository": repo, "checkpoint": ckpt,
                "licence": licence, "status": status, "version": version,
                "notes": notes, "updated_at": db.utcnow(),
            }
            existing = db.query_one(conn, "SELECT id FROM model_registry WHERE name = ?", (name,))
            if existing:
                db.update(conn, "model_registry", "id", existing["id"], values)
            else:
                db.insert(conn, "model_registry", {"id": db.new_id(), **values})


# --------------------------------------------------------------------- the rail
# Rolling-stock inspection layer. An inspection is assembled from the detections
# already recorded for a reconstruction run; it never invents observations.


class VehicleSpec(BaseModel):
    label: str | None = None
    image_ids: list[str] | None = None


class RailAssembleBody(BaseModel):
    run_id: str | None = None
    vehicles: list[VehicleSpec] | None = None


class FindingBody(BaseModel):
    defect_code: str
    vehicle_id: str | None = None
    image_id: str | None = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    note: str = ""


class StatusBody(BaseModel):
    status: str


@app.post("/api/projects/{project_id}/inspections")
def create_inspection(project_id: str, body: RailAssembleBody = Body(default=RailAssembleBody())) -> dict[str, Any]:
    from ..rail import inspection as rail_inspection

    options = {
        "run_id": body.run_id,
        "vehicles": [
            {"label": v.label, "image_ids": v.image_ids or []}
            for v in (body.vehicles or [])
        ] or None,
    }
    try:
        inspection_id = rail_inspection.assemble_inspection(_db(), project_id, options["run_id"], options)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"inspection_id": inspection_id}


@app.get("/api/inspections/{inspection_id}")
def get_inspection(inspection_id: str) -> dict[str, Any]:
    from ..rail import deliverables

    try:
        return deliverables.load_inspection(_db(), inspection_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/projects/{project_id}/inspections")
def list_inspections(project_id: str) -> list[dict[str, Any]]:
    with db.session(_db()) as conn:
        return db.query_all(
            conn,
            "SELECT id, project_id, run_id, scene_version, status, created_at, summary_json "
            "FROM rail_inspections WHERE project_id = ? ORDER BY created_at DESC",
            (project_id,),
        )


@app.post("/api/inspections/{inspection_id}/findings")
def add_finding(inspection_id: str, body: FindingBody) -> dict[str, Any]:
    from ..rail import inspection as rail_inspection

    try:
        return rail_inspection.record_finding(
            _db(), inspection_id,
            defect_code=body.defect_code,
            vehicle_id=body.vehicle_id,
            image_id=body.image_id,
            confidence=body.confidence,
            note=body.note,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/inspections/defects/{defect_id}/status")
def update_defect_status(defect_id: str, body: StatusBody) -> dict[str, Any]:
    from ..rail import inspection as rail_inspection

    try:
        return rail_inspection.set_defect_status(_db(), defect_id, body.status)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _inspection_export(inspection_id: str, fmt: str):
    from ..rail import deliverables

    try:
        payload = deliverables.load_inspection(_db(), inspection_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    stem = f"inspection_{inspection_id[:8]}"
    if fmt == "json":
        return Response(deliverables.to_json(payload), media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="{stem}.json"'})
    if fmt == "md":
        return Response(deliverables.to_markdown(payload), media_type="text/markdown; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{stem}.md"'})
    if fmt == "wagon-csv":
        return Response(deliverables.wagon_register_csv(payload), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{stem}_wagons.csv"'})
    if fmt == "defect-csv":
        return Response(deliverables.defects_csv(payload), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{stem}_defects.csv"'})
    raise HTTPException(status_code=400, detail=f"unknown export format {fmt!r}")


@app.get("/api/inspections/{inspection_id}/report.{fmt}")
def export_inspection(inspection_id: str, fmt: str):
    return _inspection_export(inspection_id, fmt)


@app.get("/api/rail/domain")
def rail_domain() -> dict[str, Any]:
    """The component and defect vocabulary this deployment works in."""
    from ..rail import domain

    return {
        "zones": [
            {"code": z, "description": domain.ZONE_DESCRIPTIONS[z]} for z in domain.ZONES
        ],
        "components": [
            {"code": c.code, "name": c.name, "zone": c.zone, "mvis_term": c.mvis_term}
            for c in domain.COMPONENTS
        ],
        "defects": [
            {"code": d.code, "name": d.name, "severity": d.severity,
             "components": list(d.components), "source": d.source}
            for d in domain.DEFECTS
        ],
        "component_states": list(domain.COMPONENT_STATES),
        "taxonomy_reference": "IRICEN/IPWE MVIS paper and MVIS product documentation",
    }

@app.get("/api/models")
def list_models() -> list[dict[str, Any]]:
    with db.session(_db()) as conn:
        return db.query_all(conn, "SELECT * FROM model_registry ORDER BY role, name")


# ------------------------------------------------------------------- static
def _mount_frontend() -> None:
    dist = REPO_ROOT / "frontend" / "dist"
    if dist.exists():
        app.mount("/", StaticFiles(directory=str(dist), html=True), name="frontend")


_mount_frontend()


@app.exception_handler(Exception)
async def _unhandled(request: Request, exc: Exception) -> JSONResponse:  # pragma: no cover
    return JSONResponse(status_code=500, content={"detail": f"{type(exc).__name__}: {exc}"})
