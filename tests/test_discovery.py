from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from atlas.reconstruction import discovery
from atlas.reconstruction.discovery import ColmapProbe


def test_missing_binary_is_reported_not_raised() -> None:
    probe = discovery.probe_colmap("definitely-not-a-real-colmap-binary")
    assert not probe.ok
    assert probe.error
    assert probe.cuda is False


def test_cuda_is_read_from_the_banner(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(cmd, capture_output=True, text=True, timeout=20.0, env=None):
        class Proc:
            returncode = 0
            stdout = "COLMAP 3.9.1 -- Structure-from-Motion and Multi-View Stereo (with CUDA)\n"
            stderr = ""

        return Proc()

    monkeypatch.setattr(discovery.subprocess, "run", fake_run)
    monkeypatch.setattr(discovery, "_resolve", lambda path: "/fake/colmap")
    probe = discovery.probe_colmap("colmap")
    assert probe.cuda is True
    assert "COLMAP 3.9.1" in (probe.version or "")


def test_without_cuda_banner_is_not_cuda(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(cmd, capture_output=True, text=True, timeout=20.0, env=None):
        class Proc:
            returncode = 0
            stdout = "COLMAP 3.9.1 -- Structure-from-Motion and Multi-View Stereo (without CUDA)\n"
            stderr = ""

        return Proc()

    monkeypatch.setattr(discovery.subprocess, "run", fake_run)
    monkeypatch.setattr(discovery, "_resolve", lambda path: "/fake/colmap")
    probe = discovery.probe_colmap("colmap")
    assert probe.cuda is False


def test_discovery_prefers_cuda(monkeypatch: pytest.MonkeyPatch) -> None:
    from atlas.config import get_settings

    monkeypatch.setattr(discovery, "candidate_paths", lambda settings: ["/cpu/colmap", "/gpu/colmap"])
    probes = {
        "/cpu/colmap": ColmapProbe("/cpu/colmap", "COLMAP (without CUDA)", False),
        "/gpu/colmap": ColmapProbe("/gpu/colmap", "COLMAP (with CUDA)", True),
    }
    monkeypatch.setattr(discovery, "probe_colmap", lambda path: probes[path])
    chosen = discovery.discover_colmap(get_settings(), prefer_cuda=True)
    assert chosen is not None and chosen.path == "/gpu/colmap"
    assert discovery.discover_dense_colmap(get_settings()).path == "/gpu/colmap"
