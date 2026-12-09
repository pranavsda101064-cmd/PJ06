"""Assemble a rolling-stock inspection record from a reconstructed capture.

The output is the digital equivalent of what a machine-vision inspection produces:
a vehicle record, an evidence-backed component inventory, defects with crops and
measurements, and alerts. Every field states where it came from - perception,
operator entry, or absence of evidence.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Sequence

import numpy as np

from .. import db, storage
from ..reconstruction.parsing import qvec2rotmat
from . import domain, track

SOURCE_AUTO = "auto"
SOURCE_MANUAL = "manual"


# --------------------------------------------------------------------- matching


def normalise_label(label: str | None) -> str:
    if not label:
        return ""
    return " ".join(str(label).lower().replace("-", " ").replace("_", " ").split())


def _stem(word: str) -> str:
    """Fold simple plurals so 'bearings' matches 'bearing'."""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _tokens(text: str) -> tuple[str, ...]:
    return tuple(_stem(w) for w in normalise_label(text).split())


def _word_match(word: str, others: set[str]) -> bool:
    """Exact or plural-folded equality; no prefix or substring rules.

    Prefix rules look helpful and are not: 'wheel' would match 'wheelbarrow'.
    A detector label that says 'wheelbarrow' is not a wheel disc, and silently
    accepting it would put a false component in an inspection record.
    """
    return word in others


def _tokens_match(alias_tokens: tuple[str, ...], text_tokens: set[str], raw_text: str) -> bool:
    """True when every word of the alias is present in the detected label.

    Word-based, not substring-based: 'axle bolt' is not found inside 'axle box
    cover', and 'hanging' in 'hanging wire' is a real word match rather than an
    accident of spelling.
    """
    if not alias_tokens:
        return False
    return all(_word_match(t, text_tokens) for t in alias_tokens)


def _alias_index() -> list[tuple[str, str]]:
    """(alias, component code), longest alias first so specific beats generic."""
    pairs: list[tuple[str, str]] = []
    for comp in domain.COMPONENTS:
        aliases = {comp.name, comp.mvis_term, *comp.prompts, comp.code.lower()}
        for alias in aliases:
            key = normalise_label(alias)
            if key:
                pairs.append((key, comp.code))
    pairs.sort(key=lambda p: len(p[0]), reverse=True)
    return pairs


_ALIASES = _alias_index()


def match_component(label: str | None) -> str | None:
    text = normalise_label(label)
    if not text:
        return None
    tokens = {_stem(w) for w in text.replace("-", " ").split()}
    for alias, code in _ALIASES:
        if alias == text or _tokens_match(tuple(alias.split()), tokens, text):
            return code
    return None


def _defect_index() -> list[tuple[str, domain.DefectType]]:
    pairs: list[tuple[str, domain.DefectType]] = []
    for defect in domain.DEFECTS:
        for alias in {defect.name, *defect.detection_prompts, defect.code.lower()}:
            key = normalise_label(alias)
            if key:
                pairs.append((key, defect))
    pairs.sort(key=lambda p: len(p[0]), reverse=True)
    return pairs


_DEFECT_ALIASES = _defect_index()


def match_defect(label: str | None) -> domain.DefectType | None:
    text = normalise_label(label)
    if not text:
        return None
    tokens = {_stem(w) for w in text.replace("-", " ").split()}
    for alias, defect in _DEFECT_ALIASES:
        if alias == text or _tokens_match(tuple(alias.split()), tokens, text):
            return defect
    return None


# --------------------------------------------------------------------- records


@dataclass
class Detection:
    label: str
    image_id: str | None
    image_name: str
    confidence: float | None = None
    bbox: Sequence[float] | None = None
    object_id: str | None = None
    centroid: Sequence[float] | None = None
    source: str = SOURCE_AUTO
    zone: str | None = None


def _manifest_for_run(conn, project_id: str, run_id: str) -> dict | None:
    row = db.query_one(
        conn,
        "SELECT manifest FROM scene_versions WHERE project_id = ? AND run_id = ? ORDER BY version DESC LIMIT 1",
        (project_id, run_id),
    )
    if not row:
        return None
    try:
        return json.loads(row["manifest"])
    except json.JSONDecodeError:
        return None


def load_detections(conn, project_id: str, run_id: str | None) -> list[Detection]:
    """Perception results, joined to the image each observation came from."""
    # object_observations reaches the project through its image and its run.
    sql = (
        "SELECT o.id AS observation_id, o.image_id, o.bbox_json, o.confidence, "
        "o.label AS label, o.status, i.original_name, i.stored_path "
        "FROM object_observations o "
        "JOIN image_assets i ON i.id = o.image_id "
        "WHERE i.project_id = ?"
    )
    params: list[Any] = [project_id]
    if run_id:
        sql += " AND o.run_id = ?"
        params.append(run_id)
    rows = db.query_all(conn, sql, tuple(params))
    out: list[Detection] = []
    for row in rows:
        try:
            bbox = json.loads(row["bbox_json"]) if row.get("bbox_json") else None
        except (json.JSONDecodeError, TypeError):
            bbox = None
        # No 3D centroid is stored on an observation (only fusion derives one), so
        # clearance measurements stay absent until a fused object supplies a point.
        centroid = None
        out.append(
            Detection(
                label=row["label"] or "",
                image_id=row["image_id"],
                image_name=row["original_name"] or "",
                confidence=row.get("confidence"),
                bbox=bbox,
                object_id=None,
                centroid=centroid,
                source=SOURCE_AUTO,
            )
        )
    return out


def _camera_points(conn, run_id: str) -> tuple[np.ndarray, list[dict]]:
    rows = db.query_all(
        conn,
        "SELECT p.*, i.original_name, i.id AS image_id FROM camera_poses p "
        "LEFT JOIN image_assets i ON i.id = p.image_id "
        "WHERE p.run_id = ? AND p.registered = 1",
        (run_id,),
    )
    centres: list[list[float]] = []
    kept: list[dict] = []
    for row in rows:
        # C = -R^T t, with R from the stored quaternion (world-to-camera).
        q = np.array([row["qw"], row["qx"], row["qy"], row["qz"]], dtype=np.float64)
        t = np.array([row["tx"], row["ty"], row["tz"]], dtype=np.float64)
        rot = qvec2rotmat(q)
        centre = -rot.T @ t
        centres.append(centre.tolist())
        kept.append(row)
    return np.asarray(centres, dtype=np.float64) if centres else np.zeros((0, 3)), kept


def _up_hint(manifest: dict | None) -> np.ndarray | None:
    if not manifest:
        return None
    frame = manifest.get("coordinate_frame") or {}
    axis = frame.get("up_axis_estimate")
    if not axis:
        return None
    try:
        return np.asarray(axis, dtype=np.float64)
    except (TypeError, ValueError):
        return None


def _points_from_manifest(project_id: str, run_id: str) -> np.ndarray:
    """Load the scene point cloud if it is readable; empty otherwise.

    Returning an empty array is deliberate: a missing cloud disables clearance
    measurements and the summary says so, rather than substituting a guess.
    """
    try:
        from ..geometry.plyio import read_ply

        path = storage.run_dir(project_id, run_id) / "scene" / "points.ply"
        if not path.exists():
            return np.zeros((0, 3))
        cloud = read_ply(path)
        return np.asarray(cloud.points, dtype=np.float64)
    except Exception:
        return np.zeros((0, 3))


def _image_chainage(kept: list[dict], centres: np.ndarray, frame: track.TrackFrame | None) -> dict[str, float]:
    if frame is None or centres.shape[0] == 0:
        return {}
    chain = frame.chainage(centres)
    out: dict[str, float] = {}
    for row, value in zip(kept, chain):
        if row.get("image_id"):
            out[row["image_id"]] = float(value)
    return out


def _declared_vehicles(
    options: dict | None,
    detections: list[Detection],
    registered_ids: Sequence[str] = (),
) -> list[dict]:
    """Operator-declared vehicle groups, or one unlabelled group.

    A declared label with no explicit images covers the whole capture, since the
    operator had exactly one wagon in frame. Declaring an image subset attaches
    only those images to the vehicle.
    """
    declared = (options or {}).get("vehicles")
    all_images = sorted({str(i) for i in registered_ids if i}) or sorted(
        {d.image_id for d in detections if d.image_id}
    )
    if declared:
        out = []
        for index, item in enumerate(declared):
            item = item or {}
            images = [str(i) for i in (item.get("image_ids") or [])] or all_images
            out.append({
                "order_index": index,
                "label": item.get("label"),
                "image_ids": images,
                "source": "declared",
            })
        return out
    if not all_images:
        return []
    return [{"order_index": 0, "label": None, "image_ids": all_images, "source": "unlabelled"}]


def _zone_evidence(detections: Sequence[Detection]) -> dict[str, bool]:
    """Which capture zones produced at least one recognised component.

    A zone is covered when any component was recognised from it, even if that
    component is not the one being classified: recognising an axle cover proves
    the lower cameras saw the running gear.
    """
    covered = {zone: False for zone in domain.ZONES}
    for det in detections:
        code = match_component(det.label)
        if code:
            covered[domain.COMPONENTS_BY_CODE[code].zone] = True
    # Undercarriage needs evidence that names it; see not_covered_zone.
    covered["undercarriage_stated"] = any(
        domain.COMPONENTS_BY_CODE.get(match_component(d.label) or "", domain.Component("", "", "", "")).zone
        == domain.ZONE_UNDERCARRIAGE
        for d in detections
    )
    return covered


def not_covered_zone(comp: domain.Component, zone_covered: dict[str, bool]) -> bool:
    """True when the capture did not cover the region this component lives in.

    Undercarriage components are treated separately from the side-view zones.
    MVIS captures the undercarriage with a dedicated line-scan camera, so evidence
    from the lower area-scan cameras says nothing about the underneath: the
    brake beam and underframe stay 'not_covered' unless a lower-camera detection
    was explicitly labelled as undercarriage (UC). This deliberately errs towards
    reporting a gap rather than assuming a part was seen.
    """
    stated = zone_covered.get("undercarriage_stated", False)
    if comp.zone == domain.ZONE_UNDERCARRIAGE:
        return not stated
    return not zone_covered.get(comp.zone, False)


# ----------------------------------------------------------------------- build


def assemble_inspection(
    db_path,
    project_id: str,
    run_id: str | None = None,
    options: dict | None = None,
) -> str:
    """Create an inspection record and return its id."""
    options = options or {}
    with db.session(db_path) as conn:
        project = db.query_one(conn, "SELECT * FROM projects WHERE id = ?", (project_id,))
        if not project:
            raise ValueError(f"unknown project {project_id}")

        if run_id is None:
            row = db.query_one(
                conn,
                "SELECT id FROM reconstruction_runs WHERE project_id = ? AND is_valid = 1 "
                "ORDER BY COALESCE(finished_at, created_at) DESC LIMIT 1",
                (project_id,),
            )
            if not row:
                raise ValueError("no valid reconstruction for this project; run one first")
            run_id = row["id"]

        manifest = _manifest_for_run(conn, project_id, run_id)
        version_row = db.query_one(
            conn,
            "SELECT version FROM scene_versions WHERE project_id = ? AND run_id = ? "
            "ORDER BY version DESC LIMIT 1",
            (project_id, run_id),
        )

        detections = load_detections(conn, project_id, run_id)
        centres, kept = _camera_points(conn, run_id)
        frame = track.estimate_track_frame(centres, _up_hint(manifest))
        chain = _image_chainage(kept, centres, frame)

        points = _points_from_manifest(project_id, run_id)
        datum = track.estimate_datum(points, frame) if (frame is not None and points.size) else None

        # A capture with no detections still deserves a record: it documents which
        # images exist and what could not be assessed.
        registered_ids = [row["image_id"] for row in kept if row.get("image_id")]
        vehicles = _declared_vehicles(options, detections, registered_ids)
        if vehicles and chain:
            vehicles.sort(
                key=lambda v: min((chain.get(i, 0.0) for i in v["image_ids"]), default=0.0)
            )
            for index, vehicle in enumerate(vehicles):
                vehicle["order_index"] = index

        inspection_id = db.new_id()
        db.insert(conn, "rail_inspections", {
            "id": inspection_id,
            "project_id": project_id,
            "run_id": run_id,
            "scene_version": version_row["version"] if version_row else None,
            "status": "assembled",
            "summary_json": "{}",
            "created_at": db.utcnow(),
        })

        total_defects = 0
        zone_covered_overall = {zone: False for zone in domain.ZONES}
        vehicle_rows: list[dict] = []

        for vehicle in vehicles:
            label_fields = domain.parse_label_for_storage(vehicle["label"])
            image_ids = set(vehicle["image_ids"])
            vehicle_dets = [d for d in detections if d.image_id in image_ids]
            stations = [chain[i] for i in image_ids if i in chain]

            vehicle_id = db.new_id()
            db.insert(conn, "rail_vehicles", {
                "id": vehicle_id,
                "inspection_id": inspection_id,
                "order_index": vehicle["order_index"],
                "image_count": len(image_ids),
                "chainage_start": round(min(stations), 4) if stations else None,
                "chainage_end": round(max(stations), 4) if stations else None,
                **{k: label_fields[k] for k in (
                    "label", "label_source", "label_confidence", "wagon_type",
                    "owning_railway", "year_built", "serial", "check_digit", "checksum_state",
                )},
            })
            if vehicle["source"] == "declared" and label_fields["label"]:
                db.update(conn, "rail_vehicles", "id", vehicle_id, {"label_source": "operator"})

            zone_covered = _zone_evidence(vehicle_dets)
            for zone, value in zone_covered.items():
                zone_covered_overall[zone] = zone_covered_overall.get(zone, False) or value

            # ---- component inventory
            for comp in domain.COMPONENTS:
                witnesses = [
                    d for d in vehicle_dets
                    if match_component(d.label) == comp.code
                ]
                if witnesses:
                    state = domain.STATE_OBSERVED
                elif not not_covered_zone(comp, zone_covered):
                    state = domain.STATE_NOT_DETECTED
                else:
                    state = domain.STATE_NOT_COVERED
                db.insert(conn, "rail_components", {
                    "id": db.new_id(),
                    "inspection_id": inspection_id,
                    "vehicle_id": vehicle_id,
                    "code": comp.code,
                    "name": comp.name,
                    "zone": comp.zone,
                    "state": state,
                    "witness_count": len(witnesses),
                    "witness_json": db.dumps([
                        {"image_id": w.image_id, "confidence": w.confidence, "label": w.label}
                        for w in witnesses
                    ]),
                    "geometry_json": db.dumps({}),
                })

            # ---- defects
            for det in vehicle_dets:
                defect = match_defect(det.label)
                if defect is None:
                    continue
                component_code = match_component(det.label)
                measurement = {}
                if datum is not None and det.centroid:
                    try:
                        point = np.asarray([det.centroid], dtype=np.float64)
                        clearance = float(datum.clearance(frame, point)[0])
                        measurement = {
                            "clearance_above_datum": round(clearance, 4),
                            "datum": datum.describe(),
                            "units": "reconstruction_units",
                        }
                    except Exception:
                        measurement = {}
                defect_id = db.new_id()
                db.insert(conn, "rail_defects", {
                    "id": defect_id,
                    "inspection_id": inspection_id,
                    "vehicle_id": vehicle_id,
                    "component_code": component_code,
                    "defect_code": defect.code,
                    "defect_name": defect.name,
                    "severity": defect.severity,
                    "confidence": det.confidence,
                    "evidence_image_id": det.image_id,
                    "evidence_json": db.dumps({
                        "source": det.source,
                        "label": det.label,
                        "bbox": list(det.bbox) if det.bbox else None,
                        "image_name": det.image_name,
                        "taxonomy": defect.source,
                    }),
                    "measurement_json": db.dumps(measurement),
                    "status": "open",
                    "created_at": db.utcnow(),
                })
                total_defects += 1
                if domain.should_alert(defect.severity):
                    db.insert(conn, "rail_alerts", {
                        "id": db.new_id(),
                        "inspection_id": inspection_id,
                        "defect_id": defect_id,
                        "channel": "console",
                        "message": domain.alert_message(
                            label_fields["label"], defect,
                            domain.COMPONENTS_BY_CODE[component_code].zone if component_code else None,
                        ),
                        "status": "queued",
                        "created_at": db.utcnow(),
                    })

            vehicle_rows.append({
                "vehicle_id": vehicle_id,
                "label": label_fields["label"],
                "images": len(image_ids),
                "detections": len(vehicle_dets),
                "zone_coverage": zone_covered,
            })

        summary = _summarise(vehicles, vehicle_rows, detections, frame, datum,
                             zone_covered_overall, total_defects)
        db.update(conn, "rail_inspections", "id", inspection_id, {
            "summary_json": db.dumps(summary),
        })
        return inspection_id


def _summarise(vehicles, vehicle_rows, detections, frame, datum, zone_covered, total_defects) -> dict:
    gaps: list[str] = []
    if frame is None:
        gaps.append(
            "capture is not a linear pass along one axis; chainage is unavailable and "
            "stations are unordered"
        )
    if not detections:
        gaps.append(
            "no component or defect detections are available for this run, so every "
            "component is reported as not_assessed rather than as present or absent"
        )
    for zone in domain.ZONES:
        if not zone_covered.get(zone):
            gaps.append(f"no evidence captured for the {zone} zone ({domain.ZONE_DESCRIPTIONS[zone]})")
    if datum is None:
        gaps.append("no height datum could be established, so clearance measurements are omitted")
    if any((v.get("label") is None) for v in vehicle_rows):
        gaps.append(
            "one or more vehicles are unlabelled; assign wagon numbers to link records "
            "to the vehicle register"
        )
    return {
        "vehicles": len(vehicle_rows),
        "images": len(detections),
        "defects": total_defects,
        "zone_coverage": zone_covered,
        "track_frame": frame.describe() if frame else None,
        "datum": datum.describe() if datum else None,
        "gaps": gaps,
        "taxonomy": "MVIS/RDSO component and defect vocabulary",
        "units": "reconstruction_units",
        "scale_status": "relative",
    }


# ---------------------------------------------------------------- operator input


def record_finding(
    db_path,
    inspection_id: str,
    *,
    defect_code: str,
    vehicle_id: str | None = None,
    image_id: str | None = None,
    confidence: float | None = None,
    note: str = "",
) -> dict:
    """Record a defect found by a person.

    Manual findings are stored with source='manual' so an automated re-assembly
    cannot silently overwrite them.
    """
    defect = domain.DEFECTS_BY_CODE.get(defect_code)
    if defect is None:
        raise ValueError(f"unknown defect code {defect_code!r}")
    with db.session(db_path) as conn:
        inspection = db.query_one(conn, "SELECT * FROM rail_inspections WHERE id = ?", (inspection_id,))
        if not inspection:
            raise ValueError(f"unknown inspection {inspection_id}")
        if vehicle_id:
            exists = db.query_one(conn, "SELECT id FROM rail_vehicles WHERE id = ?", (vehicle_id,))
            if not exists:
                raise ValueError(f"unknown vehicle {vehicle_id}")
        defect_id = db.new_id()
        db.insert(conn, "rail_defects", {
            "id": defect_id,
            "inspection_id": inspection_id,
            "vehicle_id": vehicle_id,
            "component_code": defect.components[0] if defect.components else None,
            "defect_code": defect.code,
            "defect_name": defect.name,
            "severity": defect.severity,
            "confidence": confidence,
            "evidence_image_id": image_id,
            "evidence_json": db.dumps({"source": SOURCE_MANUAL, "note": note}),
            "measurement_json": db.dumps({}),
            "status": "open",
            "created_at": db.utcnow(),
        })
        if domain.should_alert(defect.severity):
            db.insert(conn, "rail_alerts", {
                "id": db.new_id(),
                "inspection_id": inspection_id,
                "defect_id": defect_id,
                "channel": "console",
                "message": domain.alert_message(None, defect, None),
                "status": "queued",
                "created_at": db.utcnow(),
            })
        return {"defect_id": defect_id, "severity": defect.severity}


def set_defect_status(db_path, defect_id: str, status: str) -> dict:
    allowed = {"open", "acknowledged", "repaired", "rejected"}
    if status not in allowed:
        raise ValueError(f"status must be one of {sorted(allowed)}")
    with db.session(db_path) as conn:
        row = db.query_one(conn, "SELECT * FROM rail_defects WHERE id = ?", (defect_id,))
        if not row:
            raise ValueError(f"unknown defect {defect_id}")
        db.update(conn, "rail_defects", "id", defect_id, {"status": status})
        if status in {"acknowledged", "repaired", "rejected"}:
            conn.execute(
                "UPDATE rail_alerts SET status = ? WHERE defect_id = ?",
                ("handled" if status != "rejected" else "cancelled", defect_id),
            )
        return {"defect_id": defect_id, "status": status}
