import io

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFilter

from atlas.vision import quality


def _textured(size=(400, 300), seed=1):
    rng = np.random.default_rng(seed)
    arr = rng.integers(0, 255, size=(size[1], size[0], 3), dtype=np.uint8)
    return Image.fromarray(arr)


def test_blur_score_separates_sharp_from_blurred(tmp_path):
    sharp_img = _textured()
    blurry_img = sharp_img.filter(ImageFilter.GaussianBlur(6))

    sharp_path = tmp_path / "sharp.png"
    blurry_path = tmp_path / "blurry.png"
    sharp_img.save(sharp_path)
    blurry_img.save(blurry_path)

    sharp = quality.analyse_image(sharp_path)
    blurry = quality.analyse_image(blurry_path)

    assert sharp["blur_score"] > blurry["blur_score"] * 5
    assert "blurry" in blurry["flags"]
    assert "blurry" not in sharp["flags"]


def test_exposure_flags_clipped_images(tmp_path):
    dark = Image.new("RGB", (200, 200), (0, 0, 0))
    path = tmp_path / "dark.png"
    dark.save(path)
    res = quality.analyse_image(path)
    assert res["exposure_score"] > 0.9
    assert "poor_exposure" in res["flags"]


def test_near_duplicates_are_grouped(tmp_path):
    base = _textured(seed=42)
    a = tmp_path / "a.png"
    b = tmp_path / "b.png"
    c = tmp_path / "c.png"
    base.save(a)
    base.save(b)
    _textured(seed=99).save(c)

    results = quality.analyse_collection([("a", a), ("b", b), ("c", c)])
    flagged = [k for k, v in results.items() if v.get("duplicate_of")]
    assert len(flagged) == 1
    assert "near_duplicate" in results[flagged[0]]["flags"]


def test_coverage_summary_warns_on_small_sets():
    results = {f"i{i}": {"flags": []} for i in range(3)}
    summary = quality.coverage_summary(results)
    assert summary["verdict"] == "at_risk"
    assert any("COLMAP" in w for w in summary["warnings"])


def test_ingest_rejects_unsupported_and_dedupes(db_path, data_root):
    from atlas import db
    from atlas.config import get_settings
    from atlas.vision.ingest import IngestError, ingest_bytes, read_image_header

    buf = io.BytesIO()
    _textured((320, 240)).save(buf, format="PNG")
    png = buf.getvalue()

    with db.session(get_settings().db_path) as conn:
        project_id = db.new_id()
        db.insert(conn, "projects", {
            "id": project_id, "name": "t", "description": "", "created_at": db.utcnow(),
            "updated_at": db.utcnow(), "status": "created", "scale_status": "relative", "metadata_json": "{}",
        })
        row, created = ingest_bytes(conn, project_id, "a.png", png)
        assert created is True
        assert row["width"] == 320 and row["height"] == 240

        same, created_again = ingest_bytes(conn, project_id, "a-copy.png", png)
        assert created_again is False
        assert same["id"] == row["id"]

        with pytest.raises(IngestError):
            ingest_bytes(conn, project_id, "notes.txt", b"hello")

        stored = data_root / row["stored_path"]
        assert stored.exists()
        header = read_image_header(stored)
        assert header["width"] == 320
