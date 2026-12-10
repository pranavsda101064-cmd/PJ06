from __future__ import annotations

import sqlite3
from pathlib import Path

import numpy as np
import pytest

from atlas.reconstruction.base import ReconstructionConfig, ReconstructionError
from atlas.reconstruction.lightglue_backend import (
    LightGlueMatcher,
    _image_ids,
    lightglue_available,
    plan_pairs,
)


def test_availability_is_probed_not_assumed() -> None:
    ok, reason = lightglue_available()
    assert isinstance(ok, bool)
    assert isinstance(reason, str) and reason
    matcher = LightGlueMatcher()
    assert matcher.available()[0] is ok


def test_exhaustive_pair_plan() -> None:
    names = [f"img_{i}.jpg" for i in range(6)]
    config = ReconstructionConfig(exhaustive_limit=10)
    pairs = plan_pairs(names, config)
    assert len(pairs) == 15
    assert (0, 1) in pairs and (4, 5) in pairs


def test_sequential_pair_plan_respects_overlap() -> None:
    names = [f"img_{i}.jpg" for i in range(20)]
    config = ReconstructionConfig(exhaustive_limit=5, lightglue_overlap=1)
    pairs = plan_pairs(names, config)
    assert len(pairs) == 19
    assert all(j == i + 1 for i, j in pairs)


def test_normalise_matches0_and_scores() -> None:
    matcher = LightGlueMatcher()
    pairs, scores = matcher._normalise({
        "matches0": np.array([[0, -1, 2, 1]]),
        "matching_scores0": np.array([[0.9, 0.1, 0.8, 0.7]]),
    })
    assert pairs.tolist() == [[0, 0], [2, 2], [3, 1]]
    assert scores.tolist() == [0.9, 0.8, 0.7]


def test_normalise_accepts_distance_match_tuple() -> None:
    matcher = LightGlueMatcher()
    distances = np.zeros((2, 3), dtype=np.float32)
    matches = np.array([[0, 1], [2, 0]], dtype=np.int64)
    got, scores = matcher._normalise((distances, matches))
    assert got is matches
    assert scores is None


def test_normalise_accepts_match_score_tuple() -> None:
    matcher = LightGlueMatcher()
    matches = np.array([[0, 1], [2, 0]], dtype=np.int64)
    scores = np.array([0.9, 0.4], dtype=np.float32)
    got, got_scores = matcher._normalise((matches, scores))
    assert got is matches
    assert got_scores is scores


def test_image_ids_rejects_missing_rows(tmp_path: Path) -> None:
    database = tmp_path / "database.db"
    conn = sqlite3.connect(database)
    conn.execute("CREATE TABLE images (image_id INTEGER PRIMARY KEY, name TEXT)")
    conn.execute("INSERT INTO images (image_id, name) VALUES (3, 'a.jpg')")
    conn.commit()
    conn.close()

    assert _image_ids(database, ["a.jpg"]) == {"a.jpg": 3}
    with pytest.raises(ReconstructionError):
        _image_ids(database, ["a.jpg", "b.jpg"])
