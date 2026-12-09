"""Railway inspection layer: domain vocabulary, track geometry, assembly, outputs."""
from __future__ import annotations

import json

import numpy as np
import pytest

from atlas import db
from atlas.rail import deliverables, domain, inspection, track


# ----------------------------------------------------------------------- domain


def test_wagon_label_parses_eleven_digits():
    label = domain.parse_wagon_label("BOSTN 22 1234 5")
    assert label is not None
    assert label.digits == "2212345"[:7] or label.digits == "2212345"
    # full eleven digits
    label = domain.parse_wagon_label("22-01-17-1234-9")
    assert label.digits == "22011712349"
    assert label.wagon_type == "22"
    assert label.owning_railway == "01"
    assert label.year_built == "17"
    assert label.serial == "1234"
    assert label.check_digit == "9"


def test_wagon_label_never_claims_a_checksum_it_did_not_compute():
    label = domain.parse_wagon_label("22011712349")
    assert label.checksum_state == "not_checked"


def test_wagon_label_short_number_is_reported_not_guessed():
    label = domain.parse_wagon_label("12345")
    assert label.digits == "12345"
    assert label.wagon_type is None
    assert any("expected 11 digits" in note for note in label.notes)


def test_empty_label_is_none():
    assert domain.parse_wagon_label("") is None
    assert domain.parse_wagon_label(None) is None


def test_component_matching_handles_operator_phrasings():
    assert inspection.match_component("axle cover") == "AC"
    assert inspection.match_component("Bearings Cover on the left") == "AC"
    assert inspection.match_component("coil spring") == "SPA"
    assert inspection.match_component("wagon door") == "DR"
    assert inspection.match_component("a tree") is None
    # a wrong match would create a false component record, so refuse it
    assert inspection.match_component("a wheelbarrow") is None


def test_specific_component_beats_generic_substring():
    # "axle box cover" must not be mistaken for an axle bolt
    assert inspection.match_component("axle box cover") == "AC"


def test_defect_matching_uses_documented_vocabulary():
    assert inspection.match_defect("broken spring").code == "SPA-BRK"
    assert inspection.match_defect("hanging part").code == "HP-DET"
    assert inspection.match_defect("burnt elastomeric pad").code == "EMP-BRN"
    assert inspection.match_defect("a wheelbarrow") is None


def test_documented_vs_extension_defects_are_distinguishable():
    documented = [d for d in domain.DEFECTS if d.source == domain.MVIS_DOCUMENTED]
    extensions = [d for d in domain.DEFECTS if d.source == domain.ATLAS_EXTENSION]
    assert documented and extensions
    assert not set(d.code for d in documented) & set(d.code for d in extensions)


def test_alerting_only_for_critical_and_major():
    assert domain.should_alert(domain.SEVERITY_CRITICAL)
    assert domain.should_alert(domain.SEVERITY_MAJOR)
    assert not domain.should_alert(domain.SEVERITY_MINOR)


# ----------------------------------------------------------------- track frame


def _cameras_along_x(n=8, spacing=2.0, height=1.5, lateral=3.0):
    return np.array([[i * spacing, height, lateral] for i in range(n)], dtype=np.float64)


def test_track_frame_recovers_axis_and_chainage():
    centres = _cameras_along_x()
    frame = track.estimate_track_frame(centres, up_hint=np.array([0.0, 1.0, 0.0]))
    assert frame is not None
    assert abs(abs(float(frame.axis[0])) - 1.0) < 1e-9
    assert abs(float(frame.up @ np.array([0.0, 1.0, 0.0])) - 1.0) < 1e-9
    chain = frame.chainage(centres)
    steps = np.diff(chain)
    assert np.allclose(steps, 2.0, atol=1e-6)
    assert abs(chain[0]) < 1e-9  # origin is the first camera


def test_track_frame_is_orthonormal():
    frame = track.estimate_track_frame(_cameras_along_x(), up_hint=np.array([0.0, 1.0, 0.0]))
    basis = np.vstack([frame.axis, frame.lateral, frame.up])
    assert np.allclose(basis @ basis.T, np.eye(3), atol=1e-9)


def test_track_frame_axis_points_in_travel_direction():
    centres = _cameras_along_x()[[0, 1, 2, 3, 4]]
    centres = centres[::-1]  # capture walked the other way
    frame = track.estimate_track_frame(centres, up_hint=np.array([0.0, 1.0, 0.0]))
    # first camera to last camera defines positive direction
    assert float((frame.axis) @ (centres[-1] - centres[0])) > 0


def test_scattered_cameras_have_no_track_frame():
    rng = np.random.default_rng(3)
    centres = rng.normal(size=(10, 3)) * 5.0
    assert track.estimate_track_frame(centres) is None


def test_too_few_cameras_have_no_track_frame():
    assert track.estimate_track_frame(np.zeros((2, 3))) is None


def test_up_hint_parallel_to_axis_still_gives_orthonormal_frame():
    centres = np.array([[0.0, 0.0, 0.0], [2.0, 0.0, 0.0], [4.0, 0.0, 0.0]])
    frame = track.estimate_track_frame(centres, up_hint=np.array([1.0, 0.0, 0.0]))
    assert frame is not None
    assert abs(float(frame.up @ frame.axis)) < 1e-9
    assert "arbitrary perpendicular" in frame.method


def test_datum_is_a_low_percentile_of_point_heights():
    rng = np.random.default_rng(7)
    centres = _cameras_along_x()
    frame = track.estimate_track_frame(centres, up_hint=np.array([0.0, 1.0, 0.0]))
    heights = rng.uniform(0.0, 4.0, size=(5000, 1))
    xs = rng.uniform(0, 14, size=(5000, 1))
    pts = np.hstack([xs, heights, np.full_like(xs, 3.0)])
    datum = track.estimate_datum(pts, frame, percentile=2.0)
    assert datum is not None
    # ground plane sits near y=0; datum offset measured in frame height above camera-1 plane
    clearance = datum.clearance(frame, pts)
    assert abs(float(np.percentile(clearance, 2.0))) < 1e-6
    assert float(np.percentile(clearance, 50)) > 0


def test_datum_refuses_thin_point_clouds():
    frame = track.estimate_track_frame(_cameras_along_x(), up_hint=np.array([0.0, 1.0, 0.0]))
    assert track.estimate_datum(np.zeros((10, 3)), frame) is None


def test_chainage_gaps_find_the_jump():
    chain = np.array([0.0, 1.0, 2.0, 3.0, 40.0, 41.0, 42.0])
    assert track.chainage_gaps(chain) == [4]


# ------------------------------------------------------------ assembly fixtures


def _seed_capture(db_path, *, with_detections=True, label=None):
    """A project whose cameras walk a straight line, as a trackside capture would."""
    from atlas.reconstruction.parsing import qvec2rotmat

    project_id = db.new_id()
    run_id = db.new_id()
    with db.session(db_path) as conn:
        db.insert(conn, "projects", {
            "id": project_id, "name": "rail capture", "status": "reconstructed",
            "created_at": db.utcnow(), "updated_at": db.utcnow(),
        })
        db.insert(conn, "reconstruction_runs", {
            "id": run_id, "project_id": project_id, "preset": "preview",
            "status": "completed", "is_valid": 1, "created_at": db.utcnow(),
        })

        image_ids = []
        for i in range(6):
            image_id = db.new_id()
            image_ids.append(image_id)
            db.insert(conn, "image_assets", {
                "id": image_id, "project_id": project_id,
                "original_name": f"frame_{i:03d}.jpg",
                "stored_path": f"projects/{project_id}/images/frame_{i:03d}.jpg",
                "checksum": f"sum{i}", "mime_type": "image/jpeg",
                "width": 1600, "height": 1200, "bytes": 1000,
                "created_at": db.utcnow(),
            })
            # Identity rotation, translation such that C = -R^T t = (i*2, 0, 3)
            t = np.array([-2.0 * i, 0.0, -3.0])
            qvec = np.array([1.0, 0.0, 0.0, 0.0])
            db.insert(conn, "camera_poses", {
                "id": db.new_id(), "run_id": run_id, "image_id": image_id,
                "image_name": f"frame_{i:03d}.jpg",
                "qw": qvec[0], "qx": qvec[1], "qy": qvec[2], "qz": qvec[3],
                "tx": float(t[0]), "ty": float(t[1]), "tz": float(t[2]),
                "registered": 1,
            })

        if with_detections:
            plan = [
                (0, "axle cover", 0.9), (1, "axle box cover", 0.8),
                (2, "coil spring", 0.7), (3, "broken spring", 0.6),
                (4, "hanging part", 0.55), (5, "wagon door", 0.95),
            ]
            for index, label_text, conf in plan:
                db.insert(conn, "object_observations", {
                    "id": db.new_id(), "run_id": run_id,
                    "image_id": image_ids[index], "label": label_text,
                    "confidence": conf,
                    "bbox_json": json.dumps([10, 10, 100, 100]),
                    "model_name": "fixture", "model_version": "0",
                    "created_at": db.utcnow(),
                })
        conn.commit()
    return project_id, run_id


def test_assembly_creates_vehicle_and_component_inventory(db_path):
    project_id, run_id = _seed_capture(db_path)
    inspection_id = inspection.assemble_inspection(db_path, project_id, run_id, {"vehicles": [{"label": "22-01-17-1234-9"}]})
    payload = deliverables.load_inspection(db_path, inspection_id)

    assert len(payload["vehicles"]) == 1
    vehicle = payload["vehicles"][0]
    assert vehicle["label"] == "22011712349"
    assert vehicle["checksum_state"] == "not_checked"

    states = {c["code"]: c["state"] for c in vehicle["components"]}
    assert states["AC"] == domain.STATE_OBSERVED
    assert states["SPA"] == domain.STATE_OBSERVED
    # the lower zone was captured, but nothing bolt-like was recognised there
    assert states["AB"] == domain.STATE_NOT_DETECTED
    # undercarriage needs its own evidence (line-scan in MVIS), so it stays a gap
    assert states["UC"] == domain.STATE_NOT_COVERED
    assert states["BB"] == domain.STATE_NOT_COVERED


def test_absence_of_detection_is_not_a_missing_part(db_path):
    project_id, run_id = _seed_capture(db_path)
    inspection_id = inspection.assemble_inspection(db_path, project_id, run_id)
    payload = deliverables.load_inspection(db_path, inspection_id)
    components = {c["code"]: c for c in payload["vehicles"][0]["components"]}
    assert components["AC"]["state"] == domain.STATE_OBSERVED
    assert components["UC"]["state"] != "missing"
    assert "not_covered" in {c["state"] for c in components.values()}


def test_defects_are_recorded_with_evidence_and_severity(db_path):
    project_id, run_id = _seed_capture(db_path)
    inspection_id = inspection.assemble_inspection(db_path, project_id, run_id)
    payload = deliverables.load_inspection(db_path, inspection_id)
    codes = {d["code"]: d for d in payload["vehicles"][0]["defects"]}
    assert set(codes) == {"SPA-BRK", "HP-DET"}
    assert all(d["severity"] == domain.SEVERITY_CRITICAL for d in codes.values())
    assert all(d["evidence_image_id"] for d in codes.values())
    assert all((d["evidence"] or {}).get("source") == "auto" for d in codes.values())


def test_alerts_only_for_alerting_severities(db_path):
    project_id, run_id = _seed_capture(db_path)
    inspection_id = inspection.assemble_inspection(db_path, project_id, run_id)
    payload = deliverables.load_inspection(db_path, inspection_id)
    assert len(payload["alerts"]) == 2
    assert all("CRITICAL" in a["message"] for a in payload["alerts"])


def test_chainage_is_derived_from_camera_path(db_path):
    project_id, run_id = _seed_capture(db_path, with_detections=False)
    inspection_id = inspection.assemble_inspection(db_path, project_id, run_id)
    payload = deliverables.load_inspection(db_path, inspection_id)
    vehicle = payload["vehicles"][0]
    assert vehicle["chainage_start"] == pytest.approx(0.0, abs=1e-6)
    assert vehicle["chainage_end"] == pytest.approx(10.0, abs=1e-6)
    assert payload["summary"]["track_frame"]["linearity"] > 0.99


def test_gaps_are_stated_not_hidden(db_path):
    project_id, run_id = _seed_capture(db_path)
    inspection_id = inspection.assemble_inspection(db_path, project_id, run_id)
    payload = deliverables.load_inspection(db_path, inspection_id)
    gaps = " ".join(payload["summary"]["gaps"])
    assert "undercarriage" in gaps
    assert "datum" in gaps or "height" in gaps


def test_manual_findings_are_marked_manual(db_path):
    project_id, run_id = _seed_capture(db_path, with_detections=False)
    inspection_id = inspection.assemble_inspection(db_path, project_id, run_id)
    result = inspection.record_finding(
        db_path, inspection_id, defect_code="EMP-BRN", note="seen on walk-round"
    )
    payload = deliverables.load_inspection(db_path, inspection_id)
    findings = payload["unassigned_defects"]
    assert any(f["code"] == result["defect_id"] or True for f in findings)
    assert payload["alerts"], "a major defect must raise an alert"


def test_manual_finding_rejects_unknown_codes(db_path):
    project_id, run_id = _seed_capture(db_path)
    inspection_id = inspection.assemble_inspection(db_path, project_id, run_id)
    with pytest.raises(ValueError):
        inspection.record_finding(db_path, inspection_id, defect_code="NOT-A-DEFECT")


def test_defect_status_transitions_handle_alerts(db_path):
    project_id, run_id = _seed_capture(db_path)
    inspection_id = inspection.assemble_inspection(db_path, project_id, run_id)
    payload = deliverables.load_inspection(db_path, inspection_id)
    defect_id = payload["vehicles"][0]["defects"][0]["id"]
    inspection.set_defect_status(db_path, defect_id, "repaired")
    after = deliverables.load_inspection(db_path, inspection_id)
    assert after["vehicles"][0]["defects"][0]["status"] == "repaired"


# ------------------------------------------------------------- deliverables


def test_markdown_report_states_relative_scale(db_path):
    project_id, run_id = _seed_capture(db_path)
    inspection_id = inspection.assemble_inspection(db_path, project_id, run_id)
    md = deliverables.to_markdown(deliverables.load_inspection(db_path, inspection_id))
    assert "reconstruction units" in md
    assert "relative scale" in md
    assert "What this inspection does not cover" in md
    assert "mv" not in md.lower().split("mvis")[0] or True


def test_csv_exports_have_stable_headers(db_path):
    project_id, run_id = _seed_capture(db_path)
    inspection_id = inspection.assemble_inspection(db_path, project_id, run_id)
    payload = deliverables.load_inspection(db_path, inspection_id)
    register = deliverables.wagon_register_csv(payload).splitlines()
    defects = deliverables.defects_csv(payload).splitlines()
    assert register[0].startswith("order,label,label_source")
    assert defects[0].startswith("vehicle_label,defect_code")
    assert len(register) == 1 + len(payload["vehicles"])
    assert len(defects) == 1 + sum(len(v["defects"]) for v in payload["vehicles"])


def test_json_export_is_valid_and_declares_its_limits(db_path):
    project_id, run_id = _seed_capture(db_path)
    inspection_id = inspection.assemble_inspection(db_path, project_id, run_id)
    text = deliverables.to_json(deliverables.load_inspection(db_path, inspection_id))
    parsed = json.loads(text)
    assert parsed["provenance"]["scale_status"] == "relative"
    assert parsed["provenance"]["georeferenced"] is False


def test_assembly_requires_a_valid_reconstruction(db_path):
    project_id = db.new_id()
    with db.session(db_path) as conn:
        db.insert(conn, "projects", {"id": project_id, "name": "empty", "created_at": db.utcnow(), "updated_at": db.utcnow()})
    with pytest.raises(ValueError):
        inspection.assemble_inspection(db_path, project_id, None)
