import os
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture()
def data_root(tmp_path, monkeypatch):
    root = tmp_path / "atlas_data"
    root.mkdir()
    monkeypatch.setenv("ATLAS_DATA_ROOT", str(root))
    # settings are cached per process
    from atlas import config

    config.get_settings.cache_clear()
    yield root
    config.get_settings.cache_clear()


@pytest.fixture()
def db_path(data_root):
    from atlas import db
    from atlas.config import get_settings

    path = get_settings().db_path
    db.init_db(path)
    return path
