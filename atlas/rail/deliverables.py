"""Inspection deliverables: the documents an operator actually takes away.

Four formats, all rendered from the same stored record:
  * JSON  - machine-readable, for a register or a downstream system
  * Markdown - human-readable report, printable
  * CSV   - wagon register
  * CSV   - defect list
"""
from __future__ import annotations

import csv
import io
import json
from typing import Any

from .. import db
from . import domain

SEVERITY_ORDER = {domain.SEVERITY_CRITICAL: 0, domain.SEVERITY_MAJOR: 1, domain.SEVERITY_MINOR: 2}


def load_inspection(db_path, inspection_id: str) -> dict[str, Any]:
    with db.session(db_path) as conn:
        inspection = db.query_one(conn, "SELECT * FROM rail_inspections WHERE id = ?", (inspection_id,))
        if not inspection:
            raise ValueError(f"unknown inspection {inspection_id}")
        project = db.query_one(conn, "SELECT * FROM projects WHERE id = ?", (inspection["project_id"],))
        vehicles = db.query_all(
            conn, "SELECT * FROM rail_vehicles WHERE inspection_id = ? ORDER BY order_index", (inspection_id,)
        )
        components = db.query_all(
            conn, "SELECT * FROM rail_components WHERE inspection_id = ?", (inspection_id,)
        )
        defects = db.query_all(
            conn, "SELECT * FROM rail_defects WHERE inspection_id = ?", (inspection_id,)
        )
        alerts = db.query_all(
            conn, "SELECT * FROM rail_alerts WHERE inspection_id = ?", (inspection_id,)
        )

    summary = {}
    try:
        summary = json.loads(inspection.get("summary_json") or "{}")
    except json.JSONDecodeError:
        summary = {}

    by_vehicle: dict[str, list[dict]] = {}
    for comp in components:
        by_vehicle.setdefault(comp.get("vehicle_id") or "", []).append(comp)
    defects_by_vehicle: dict[str, list[dict]] = {}
    for defect in defects:
        defects_by_vehicle.setdefault(defect.get("vehicle_id") or "", []).append(defect)

    vehicles_out = []
    for vehicle in vehicles:
        vdefects = sorted(
            defects_by_vehicle.get(vehicle["id"], []),
            key=lambda d: SEVERITY_ORDER.get(d["severity"], 9),
        )
        vehicles_out.append({
            "id": vehicle["id"],
            "order_index": vehicle["order_index"],
            "label": vehicle.get("label"),
            "label_source": vehicle.get("label_source"),
            "wagon_type": vehicle.get("wagon_type"),
            "owning_railway": vehicle.get("owning_railway"),
            "year_built": vehicle.get("year_built"),
            "serial": vehicle.get("serial"),
            "check_digit": vehicle.get("check_digit"),
            "checksum_state": vehicle.get("checksum_state"),
            "chainage_start": vehicle.get("chainage_start"),
            "chainage_end": vehicle.get("chainage_end"),
            "image_count": vehicle.get("image_count"),
            "components": [
                {
                    "code": c["code"], "name": c["name"], "zone": c["zone"],
                    "state": c["state"], "witness_count": c["witness_count"],
                    "witnesses": _json_list(c.get("witness_json")),
                    "geometry": _json_obj(c.get("geometry_json")),
                }
                for c in by_vehicle.get(vehicle["id"], [])
            ],
            "defects": [
                {
                    "id": d["id"], "code": d["defect_code"], "name": d["defect_name"],
                    "severity": d["severity"], "status": d["status"],
                    "confidence": d.get("confidence"),
                    "component_code": d.get("component_code"),
                    "evidence_image_id": d.get("evidence_image_id"),
                    "evidence": _json_obj(d.get("evidence_json")),
                    "measurement": _json_obj(d.get("measurement_json")),
                }
                for d in vdefects
            ],
        })

    return {
        "inspection": {
            "id": inspection["id"],
            "project_id": inspection["project_id"],
            "project_name": (project or {}).get("name"),
            "run_id": inspection.get("run_id"),
            "scene_version": inspection.get("scene_version"),
            "status": inspection.get("status"),
            "created_at": inspection.get("created_at"),
        },
        "summary": summary,
        "vehicles": vehicles_out,
        "unassigned_defects": [
            {
                "id": d["id"], "code": d["defect_code"], "name": d["defect_name"],
                "severity": d["severity"], "status": d["status"],
                "evidence": _json_obj(d.get("evidence_json")),
            }
            for d in defects if not d.get("vehicle_id")
        ],
        "alerts": [
            {"id": a["id"], "defect_id": a.get("defect_id"), "channel": a["channel"],
             "message": a["message"], "status": a["status"]}
            for a in alerts
        ],
        "provenance": {
            "taxonomy": "MVIS / RDSO rolling-stock component and defect vocabulary",
            "reference": "IRICEN/IPWE MVIS paper; MVIS product documentation",
            "extensions": [d.code for d in domain.DEFECTS if d.source == domain.ATLAS_EXTENSION],
            "units": "reconstruction_units",
            "scale_status": "relative",
            "georeferenced": False,
        },
    }


def _json_list(raw: str | None) -> list:
    try:
        value = json.loads(raw or "[]")
        return value if isinstance(value, list) else []
    except (json.JSONDecodeError, TypeError):
        return []


def _json_obj(raw: str | None) -> dict:
    try:
        value = json.loads(raw or "{}")
        return value if isinstance(value, dict) else {}
    except (json.JSONDecodeError, TypeError):
        return {}


def to_json(payload: dict) -> str:
    return json.dumps(payload, indent=2, default=str)


def to_markdown(payload: dict) -> str:
    info = payload["inspection"]
    summary = payload["summary"]
    lines: list[str] = []
    add = lines.append

    add(f"# Rolling-stock inspection report - {info.get('project_name') or 'unnamed capture'}")
    add("")
    add(f"- Inspection id: {info['id']}")
    add(f"- Assembled: {info.get('created_at')}")
    add(f"- Scene version: {info.get('scene_version')}")
    add(f"- Reconstruction run: {info.get('run_id')}")
    add(f"- Taxonomy: {payload['provenance']['taxonomy']}")
    add("")

    vehicles = payload["vehicles"]
    total_defects = sum(len(v["defects"]) for v in vehicles) + len(payload["unassigned_defects"])
    critical = sum(
        1 for v in vehicles for d in v["defects"] if d["severity"] == domain.SEVERITY_CRITICAL
    ) + sum(1 for d in payload["unassigned_defects"] if d["severity"] == domain.SEVERITY_CRITICAL)

    add("## Summary")
    add("")
    add(f"- Vehicles recorded: {len(vehicles)}")
    add(f"- Defects recorded: {total_defects} ({critical} critical)")
    add(f"- Alerts raised: {len(payload['alerts'])}")
    zone_cov = summary.get("zone_coverage") or {}
    if zone_cov:
        covered = [z for z, ok in zone_cov.items() if ok]
        add(f"- Zones with evidence: {', '.join(covered) if covered else 'none'}")
    add("")

    if payload["alerts"]:
        add("## Alerts")
        add("")
        for alert in payload["alerts"]:
            add(f"- [{alert['status']}] {alert['message']}")
        add("")

    add("## Vehicles")
    add("")
    for vehicle in vehicles:
        label = vehicle["label"] or "(unlabelled)"
        add(f"### {label}")
        add("")
        structure = []
        if vehicle.get("wagon_type"):
            structure.append(f"type {vehicle['wagon_type']}")
        if vehicle.get("owning_railway"):
            structure.append(f"railway {vehicle['owning_railway']}")
        if vehicle.get("year_built"):
            structure.append(f"year {vehicle['year_built']}")
        if vehicle.get("serial"):
            structure.append(f"serial {vehicle['serial']}")
        if structure:
            add(f"- Number structure: {', '.join(structure)}")
        add(f"- Number check: {vehicle['checksum_state']} (check-digit algorithm not implemented)")
        add(f"- Images: {vehicle['image_count']}")
        if vehicle.get("chainage_start") is not None:
            add(f"- Chainage: {vehicle['chainage_start']} to {vehicle['chainage_end']} (reconstruction units)")
        add("")

        observed = [c for c in vehicle["components"] if c["state"] == domain.STATE_OBSERVED]
        missing = [c for c in vehicle["components"] if c["state"] == domain.STATE_NOT_COVERED]
        add(f"- Components observed: {len(observed)} of {len(vehicle['components'])}")
        if observed:
            add("  - " + ", ".join(f"{c['name']} ({c['witness_count']})" for c in observed))
        if missing:
            add(f"- Components with no capture coverage: {', '.join(c['name'] for c in missing)}")
        add("")

        if vehicle["defects"]:
            add("| Severity | Defect | Component | Status | Confidence | Evidence image |")
            add("|---|---|---|---|---|---|")
            for defect in vehicle["defects"]:
                add(
                    "| {sev} | {name} | {comp} | {status} | {conf} | {img} |".format(
                        sev=defect["severity"],
                        name=f"{defect['name']} ({defect['code']})",
                        comp=defect.get("component_code") or "-",
                        status=defect["status"],
                        conf=_fmt_conf(defect.get("confidence")),
                        img=defect.get("evidence_image_id") or "-",
                    )
                )
            add("")

    if payload["unassigned_defects"]:
        add("## Unassigned defects")
        add("")
        for defect in payload["unassigned_defects"]:
            add(f"- {defect['severity']}: {defect['name']} ({defect['code']}) - status {defect['status']}")
        add("")

    gaps = summary.get("gaps") or []
    if gaps:
        add("## What this inspection does not cover")
        add("")
        for gap in gaps:
            add(f"- {gap}")
        add("")

    frame = summary.get("track_frame")
    if frame:
        add("## Geometry")
        add("")
        add(f"- Travel axis: {frame['axis']}, linearity {frame['linearity']}")
        add(f"- Method: {frame['method']}")
        datum = summary.get("datum")
        if datum:
            add(f"- Height datum: {datum['method']} (offset {datum['offset']})")
        add("")

    add("---")
    add("")
    add("All dimensions are in reconstruction units on a relative scale. This report makes no")
    add("claim of metric accuracy or georeferencing, and component states describe capture")
    add("evidence rather than the physical condition of the vehicle.")
    return "\n".join(lines) + "\n"


def _fmt_conf(value) -> str:
    if value is None:
        return "-"
    try:
        return f"{float(value):.2f}"
    except (TypeError, ValueError):
        return "-"


def wagon_register_csv(payload: dict) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow([
        "order", "label", "label_source", "wagon_type", "owning_railway", "year_built",
        "serial", "check_digit", "checksum_state", "chainage_start", "chainage_end",
        "image_count", "components_observed", "defects", "critical_defects",
        "open_defects", "max_severity",
    ])
    for vehicle in payload["vehicles"]:
        observed = sum(1 for c in vehicle["components"] if c["state"] == domain.STATE_OBSERVED)
        severities = [d["severity"] for d in vehicle["defects"]]
        worst = min(severities, key=lambda s: SEVERITY_ORDER.get(s, 9)) if severities else ""
        writer.writerow([
            vehicle["order_index"], vehicle["label"] or "", vehicle["label_source"] or "",
            vehicle.get("wagon_type") or "", vehicle.get("owning_railway") or "",
            vehicle.get("year_built") or "", vehicle.get("serial") or "",
            vehicle.get("check_digit") or "", vehicle["checksum_state"],
            vehicle.get("chainage_start") if vehicle.get("chainage_start") is not None else "",
            vehicle.get("chainage_end") if vehicle.get("chainage_end") is not None else "",
            vehicle["image_count"], observed, len(vehicle["defects"]),
            sum(1 for s in severities if s == domain.SEVERITY_CRITICAL),
            sum(1 for d in vehicle["defects"] if d["status"] == "open"),
            worst,
        ])
    return buffer.getvalue()


def defects_csv(payload: dict) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow([
        "vehicle_label", "defect_code", "defect_name", "severity", "component",
        "status", "confidence", "evidence_image", "clearance_above_datum",
        "units", "source",
    ])
    for vehicle in payload["vehicles"]:
        for defect in vehicle["defects"]:
            measurement = defect.get("measurement") or {}
            writer.writerow([
                vehicle["label"] or "",
                defect["code"], defect["name"], defect["severity"],
                defect.get("component_code") or "", defect["status"],
                _fmt_conf(defect.get("confidence")),
                defect.get("evidence_image_id") or "",
                measurement.get("clearance_above_datum", ""),
                measurement.get("units", ""),
                (defect.get("evidence") or {}).get("source", ""),
            ])
    for defect in payload["unassigned_defects"]:
        writer.writerow([
            "", defect["code"], defect["name"], defect["severity"], "",
            defect["status"], "", "", "", "",
            (defect.get("evidence") or {}).get("source", ""),
        ])
    return buffer.getvalue()
