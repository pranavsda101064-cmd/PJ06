"""The official third-party stack must be declared, ordered and honest.

These tests assert the manifest itself: six entries, fixed order, licences
present, and a read-only status probe that never claims anything it has not
checked. Nothing here clones or downloads.
"""
from __future__ import annotations

from atlas import third_party
from atlas.api.app import DEFAULT_REGISTRY
from atlas.third_party import OFFICIAL_STACK, stack_status

EXPECTED_KEYS = [
    "colmap",
    "open3d",
    "map_anything",
    "grounding_dino",
    "sam2",
    "pointcept",
]


def test_stack_has_six_entries_in_download_order():
    assert [e.key for e in OFFICIAL_STACK] == EXPECTED_KEYS
    assert [e.order for e in OFFICIAL_STACK] == [1, 2, 3, 4, 5, 6]
    assert len({e.directory for e in OFFICIAL_STACK}) == 6


def test_every_entry_declares_licence_and_url():
    for entry in OFFICIAL_STACK:
        assert entry.url.startswith("https://github.com/")
        assert entry.licence.strip()
        assert entry.status in {"approved", "optional", "experimental", "research-only", "deferred"}
        assert entry.notes.strip()


def test_status_is_absent_when_nothing_is_cloned(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLAS_THIRD_PARTY_DIR", str(tmp_path))
    rows = stack_status()
    assert len(rows) == 6
    for row in rows:
        assert row["cloned"] is False
        assert row["ready"] is False
        assert any(m.startswith("clone https://github.com/") for m in row["missing"])


def test_status_reports_a_clone_without_claiming_readiness(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLAS_THIRD_PARTY_DIR", str(tmp_path))
    (tmp_path / "colmap").mkdir()
    rows = {r["key"]: r for r in stack_status()}
    assert rows["colmap"]["cloned"] is True
    # cloned source is not the same as a usable installation
    assert rows["colmap"]["ready"] is (rows["colmap"]["binary"] is not None)
    assert rows["sam2"]["cloned"] is False


def test_required_checkpoint_gates_sam2(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLAS_THIRD_PARTY_DIR", str(tmp_path))
    monkeypatch.delenv("ATLAS_SAM2_CHECKPOINT", raising=False)
    (tmp_path / "sam2").mkdir()
    rows = {r["key"]: r for r in stack_status()}
    assert f"set {third_party.STACK_BY_KEY['sam2'].checkpoint_env}" in rows["sam2"]["missing"]

    fake = tmp_path / "sam2.1_hiera_tiny.pt"
    fake.write_bytes(b"not really a checkpoint")
    monkeypatch.setenv("ATLAS_SAM2_CHECKPOINT", str(fake))
    rows = {r["key"]: r for r in stack_status()}
    assert rows["sam2"]["checkpoint"]["exists"] is True
    assert not any(m.startswith("set ") for m in rows["sam2"]["missing"])


def test_missing_checkpoint_file_is_reported(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLAS_THIRD_PARTY_DIR", str(tmp_path))
    monkeypatch.setenv("ATLAS_SAM2_CHECKPOINT", str(tmp_path / "gone.pt"))
    (tmp_path / "sam2").mkdir()
    rows = {r["key"]: r for r in stack_status()}
    assert rows["sam2"]["checkpoint"]["exists"] is False
    assert any("missing file" in m for m in rows["sam2"]["missing"])


def test_registry_covers_every_stack_repository():
    urls = {row[2] for row in DEFAULT_REGISTRY}
    for entry in OFFICIAL_STACK:
        assert entry.url in urls, f"{entry.key} missing from the model registry"


def test_doctor_reports_the_stack(capsys):
    from atlas.cli import main

    assert main(["doctor"]) == 0
    out = capsys.readouterr().out
    assert "third-party root" in out
    for name in ("COLMAP", "Open3D", "MapAnything", "Grounding DINO", "SAM 2", "Pointcept"):
        assert name in out
