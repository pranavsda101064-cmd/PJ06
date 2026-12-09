"""SQLite persistence layer.

Design notes
------------
* Standard-library sqlite3 only (no ORM) so the Jetson needs one less compiled
  dependency. The schema mirrors ATLAS_DATA_SCHEMA.md.
* Large binaries (point clouds, meshes, images) never live in the database --
  rows carry a relative URI, a checksum and a format.
* Source images are immutable: a row is written once and never rewritten.
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Sequence

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS projects (
    id            TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    description   TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'created',
    scale_status  TEXT NOT NULL DEFAULT 'relative',
    metadata_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS regions (
    id          TEXT PRIMARY KEY,
    project_id  TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name        TEXT NOT NULL,
    bounds_json TEXT NOT NULL DEFAULT '{}',
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS image_assets (
    id            TEXT PRIMARY KEY,
    project_id    TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    original_name TEXT NOT NULL,
    stored_path   TEXT NOT NULL,
    thumb_path    TEXT,
    checksum      TEXT NOT NULL,
    mime_type     TEXT NOT NULL,
    width         INTEGER,
    height        INTEGER,
    bytes         INTEGER NOT NULL,
    source_kind   TEXT NOT NULL DEFAULT 'image',
    source_ref    TEXT,
    status        TEXT NOT NULL DEFAULT 'ingested',
    created_at    TEXT NOT NULL,
    UNIQUE (project_id, checksum)
);

CREATE TABLE IF NOT EXISTS image_metadata (
    image_id      TEXT PRIMARY KEY REFERENCES image_assets(id) ON DELETE CASCADE,
    exif_json     TEXT NOT NULL DEFAULT '{}',
    make          TEXT,
    model         TEXT,
    focal_length  REAL,
    focal_35mm    REAL,
    captured_at   TEXT,
    orientation   INTEGER
);

CREATE TABLE IF NOT EXISTS image_quality_reports (
    id               TEXT PRIMARY KEY,
    image_id         TEXT NOT NULL REFERENCES image_assets(id) ON DELETE CASCADE,
    run_id           TEXT,
    blur_score       REAL,
    exposure_score   REAL,
    texture_score    REAL,
    duplicate_of     TEXT,
    flags_json       TEXT NOT NULL DEFAULT '[]',
    created_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS camera_models (
    id           TEXT PRIMARY KEY,
    project_id   TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    model        TEXT NOT NULL,
    width        INTEGER NOT NULL,
    height       INTEGER NOT NULL,
    params_json  TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS camera_poses (
    id           TEXT PRIMARY KEY,
    run_id       TEXT NOT NULL REFERENCES reconstruction_runs(id) ON DELETE CASCADE,
    image_id     TEXT REFERENCES image_assets(id) ON DELETE SET NULL,
    image_name   TEXT NOT NULL,
    qw REAL, qx REAL, qy REAL, qz REAL,
    tx REAL, ty REAL, tz REAL,
    registered   INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS reconstruction_runs (
    id             TEXT PRIMARY KEY,
    project_id     TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    job_id         TEXT,
    label          TEXT NOT NULL DEFAULT '',
    preset         TEXT NOT NULL,
    config_json    TEXT NOT NULL DEFAULT '{}',
    status         TEXT NOT NULL DEFAULT 'queued',
    stage          TEXT NOT NULL DEFAULT 'queued',
    error          TEXT,
    created_at     TEXT NOT NULL,
    started_at     TEXT,
    finished_at    TEXT,
    is_valid       INTEGER NOT NULL DEFAULT 0,
    superseded_by  TEXT
);

CREATE TABLE IF NOT EXISTS reconstruction_metrics (
    run_id                   TEXT PRIMARY KEY REFERENCES reconstruction_runs(id) ON DELETE CASCADE,
    images_total             INTEGER,
    images_registered        INTEGER,
    images_failed            INTEGER,
    sparse_points            INTEGER,
    dense_points             INTEGER,
    filtered_points          INTEGER,
    cameras                  INTEGER,
    mean_reprojection_error  REAL,
    features_total           INTEGER,
    matches_verified         INTEGER,
    duration_s               REAL,
    peak_rss_mb              REAL,
    notes_json               TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS scene_versions (
    id          TEXT PRIMARY KEY,
    project_id  TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    run_id      TEXT NOT NULL REFERENCES reconstruction_runs(id) ON DELETE CASCADE,
    version     INTEGER NOT NULL,
    manifest    TEXT NOT NULL,
    checksum    TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    UNIQUE (project_id, version)
);

CREATE TABLE IF NOT EXISTS point_cloud_assets (
    id            TEXT PRIMARY KEY,
    run_id        TEXT NOT NULL REFERENCES reconstruction_runs(id) ON DELETE CASCADE,
    kind          TEXT NOT NULL,
    path          TEXT NOT NULL,
    checksum      TEXT NOT NULL,
    point_count   INTEGER,
    format        TEXT NOT NULL,
    created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mesh_assets (
    id          TEXT PRIMARY KEY,
    run_id      TEXT NOT NULL REFERENCES reconstruction_runs(id) ON DELETE CASCADE,
    kind        TEXT NOT NULL,
    path        TEXT NOT NULL,
    checksum    TEXT NOT NULL,
    triangles   INTEGER,
    format      TEXT NOT NULL,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS object_classes (
    id         TEXT PRIMARY KEY,
    project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,
    name       TEXT NOT NULL,
    color      TEXT NOT NULL DEFAULT '#8899aa',
    prompt     TEXT,
    UNIQUE (project_id, name)
);

CREATE TABLE IF NOT EXISTS spatial_objects (
    id                  TEXT PRIMARY KEY,
    project_id          TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    run_id              TEXT REFERENCES reconstruction_runs(id) ON DELETE SET NULL,
    class_name          TEXT NOT NULL,
    centroid_x REAL, centroid_y REAL, centroid_z REAL,
    bbox_json           TEXT,
    observation_count   INTEGER NOT NULL DEFAULT 0,
    detection_confidence REAL,
    identity_confidence REAL,
    provenance_json     TEXT NOT NULL DEFAULT '{}',
    created_at          TEXT NOT NULL,
    last_observed_at    TEXT
);

CREATE TABLE IF NOT EXISTS object_observations (
    id             TEXT PRIMARY KEY,
    object_id      TEXT REFERENCES spatial_objects(id) ON DELETE SET NULL,
    image_id       TEXT NOT NULL REFERENCES image_assets(id) ON DELETE CASCADE,
    run_id         TEXT REFERENCES reconstruction_runs(id) ON DELETE CASCADE,
    label          TEXT NOT NULL,
    confidence     REAL NOT NULL,
    bbox_json      TEXT NOT NULL,
    mask_path      TEXT,
    model_name     TEXT NOT NULL,
    model_version  TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT '2d_only',
    depth_samples  INTEGER NOT NULL DEFAULT 0,
    created_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS semantic_masks (
    id             TEXT PRIMARY KEY,
    observation_id TEXT NOT NULL REFERENCES object_observations(id) ON DELETE CASCADE,
    path           TEXT NOT NULL,
    checksum       TEXT NOT NULL,
    format         TEXT NOT NULL DEFAULT 'png'
);

CREATE TABLE IF NOT EXISTS spatial_relationships (
    id            TEXT PRIMARY KEY,
    project_id    TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    subject_id    TEXT NOT NULL REFERENCES spatial_objects(id) ON DELETE CASCADE,
    predicate     TEXT NOT NULL,
    object_id     TEXT REFERENCES spatial_objects(id) ON DELETE CASCADE,
    distance      REAL,
    confidence    REAL,
    rule          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reconstruction_logs (
    id         TEXT PRIMARY KEY,
    run_id     TEXT NOT NULL REFERENCES reconstruction_runs(id) ON DELETE CASCADE,
    stage      TEXT NOT NULL,
    level      TEXT NOT NULL DEFAULT 'info',
    message    TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS model_registry (
    id             TEXT PRIMARY KEY,
    name           TEXT NOT NULL,
    role           TEXT NOT NULL,
    repository     TEXT NOT NULL,
    checkpoint     TEXT,
    licence        TEXT NOT NULL,
    status         TEXT NOT NULL,
    version        TEXT,
    notes          TEXT NOT NULL DEFAULT '',
    updated_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS processing_jobs (
    id          TEXT PRIMARY KEY,
    project_id  TEXT REFERENCES projects(id) ON DELETE CASCADE,
    run_id      TEXT,
    kind        TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'queued',
    stage       TEXT NOT NULL DEFAULT 'queued',
    progress    REAL NOT NULL DEFAULT 0,
    message     TEXT NOT NULL DEFAULT '',
    error       TEXT,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS job_events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id     TEXT NOT NULL REFERENCES processing_jobs(id) ON DELETE CASCADE,
    stage      TEXT NOT NULL,
    progress   REAL NOT NULL DEFAULT 0,
    message    TEXT NOT NULL DEFAULT '',
    level      TEXT NOT NULL DEFAULT 'info',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rail_inspections (
    id              TEXT PRIMARY KEY,
    project_id      TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    run_id          TEXT REFERENCES reconstruction_runs(id) ON DELETE SET NULL,
    scene_version   INTEGER,
    status          TEXT NOT NULL DEFAULT 'assembled',
    summary_json    TEXT NOT NULL DEFAULT '{}',
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rail_vehicles (
    id               TEXT PRIMARY KEY,
    inspection_id    TEXT NOT NULL REFERENCES rail_inspections(id) ON DELETE CASCADE,
    order_index      INTEGER NOT NULL DEFAULT 0,
    label            TEXT,
    label_source     TEXT NOT NULL DEFAULT 'unlabelled',
    label_confidence REAL,
    wagon_type       TEXT,
    owning_railway   TEXT,
    year_built       TEXT,
    serial           TEXT,
    check_digit      TEXT,
    checksum_state   TEXT NOT NULL DEFAULT 'not_checked',
    chainage_start   REAL,
    chainage_end     REAL,
    image_count      INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS rail_components (
    id            TEXT PRIMARY KEY,
    inspection_id TEXT NOT NULL REFERENCES rail_inspections(id) ON DELETE CASCADE,
    vehicle_id    TEXT REFERENCES rail_vehicles(id) ON DELETE CASCADE,
    code          TEXT NOT NULL,
    name          TEXT NOT NULL,
    zone          TEXT NOT NULL,
    state         TEXT NOT NULL,
    witness_count INTEGER NOT NULL DEFAULT 0,
    witness_json  TEXT NOT NULL DEFAULT '[]',
    geometry_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS rail_defects (
    id                TEXT PRIMARY KEY,
    inspection_id     TEXT NOT NULL REFERENCES rail_inspections(id) ON DELETE CASCADE,
    vehicle_id        TEXT REFERENCES rail_vehicles(id) ON DELETE SET NULL,
    component_code    TEXT,
    defect_code       TEXT NOT NULL,
    defect_name       TEXT NOT NULL,
    severity          TEXT NOT NULL,
    confidence        REAL,
    evidence_image_id TEXT,
    evidence_json     TEXT NOT NULL DEFAULT '{}',
    measurement_json  TEXT NOT NULL DEFAULT '{}',
    status            TEXT NOT NULL DEFAULT 'open',
    created_at        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rail_alerts (
    id            TEXT PRIMARY KEY,
    inspection_id TEXT NOT NULL REFERENCES rail_inspections(id) ON DELETE CASCADE,
    defect_id     TEXT REFERENCES rail_defects(id) ON DELETE CASCADE,
    channel       TEXT NOT NULL,
    message       TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'queued',
    created_at    TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_rail_vehicle_insp ON rail_vehicles(inspection_id);
CREATE INDEX IF NOT EXISTS idx_rail_defect_insp ON rail_defects(inspection_id);

CREATE INDEX IF NOT EXISTS idx_images_project ON image_assets(project_id);
CREATE INDEX IF NOT EXISTS idx_poses_run ON camera_poses(run_id);
CREATE INDEX IF NOT EXISTS idx_runs_project ON reconstruction_runs(project_id);
CREATE INDEX IF NOT EXISTS idx_obs_image ON object_observations(image_id);
CREATE INDEX IF NOT EXISTS idx_events_job ON job_events(job_id);
"""


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id() -> str:
    return str(uuid.uuid4())


def connect(db_path: Path | str) -> sqlite3.Connection:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), check_same_thread=False, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db(db_path: Path | str) -> None:
    with connect(db_path) as conn:
        conn.executescript(SCHEMA)
        conn.commit()


@contextmanager
def session(db_path: Path | str) -> Iterator[sqlite3.Connection]:
    conn = connect(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def query_all(conn: sqlite3.Connection, sql: str, params: Sequence[Any] = ()) -> list[dict]:
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def query_one(conn: sqlite3.Connection, sql: str, params: Sequence[Any] = ()) -> dict | None:
    row = conn.execute(sql, params).fetchone()
    return dict(row) if row else None


def insert(conn: sqlite3.Connection, table: str, values: dict[str, Any]) -> None:
    cols = ", ".join(values)
    marks = ", ".join("?" for _ in values)
    conn.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", list(values.values()))


def update(conn: sqlite3.Connection, table: str, key: str, key_value: Any, values: dict[str, Any]) -> None:
    sets = ", ".join(f"{c} = ?" for c in values)
    conn.execute(f"UPDATE {table} SET {sets} WHERE {key} = ?", [*values.values(), key_value])


def dumps(obj: Any) -> str:
    return json.dumps(obj, separators=(",", ":"), default=str)
