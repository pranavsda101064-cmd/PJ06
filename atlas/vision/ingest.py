"""Stage 1 - image ingestion.

Rules enforced here:
* The original bytes are stored verbatim; nothing is re-encoded or cropped.
* Duplicate detection is by SHA-256 of the file content.
* EXIF is read defensively: broken or absent EXIF must never reject an image.
"""
from __future__ import annotations

import hashlib
import io
from datetime import datetime
from pathlib import Path
from typing import Any

try:  # Pillow is the only hard image dependency
    from PIL import Image, ImageOps
except Exception as exc:  # pragma: no cover
    Image = None  # type: ignore
    ImageOps = None  # type: ignore
    _PIL_ERROR = exc
else:
    _PIL_ERROR = None

from .. import db, storage

SUPPORTED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}
THUMB_MAX = 480

try:  # optional HEIC support
    import pillow_heif  # type: ignore

    pillow_heif.register_heif_opener()
    HEIC_SUPPORTED = True
except Exception:  # pragma: no cover
    HEIC_SUPPORTED = False


class IngestError(Exception):
    """Raised when an upload cannot be accepted as a source image."""


def _exif_to_dict(exif: Any) -> dict[str, Any]:
    if not exif:
        return {}
    out: dict[str, Any] = {}
    for tag, value in exif.items():
        key = str(tag)
        if isinstance(value, bytes):
            out[key] = "<bytes>"
        else:
            try:
                out[key] = value if isinstance(value, (int, float, str)) else str(value)
            except Exception:
                out[key] = "<unserialisable>"
    return out


def _rational_to_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        if hasattr(value, "numerator") and hasattr(value, "denominator"):
            den = float(value.denominator) or 1.0
            return float(value.numerator) / den
        return float(value)
    except Exception:
        return None


def read_image_header(path: Path) -> dict[str, Any]:
    """Read dimensions, EXIF and orientation without altering the file."""
    if Image is None:  # pragma: no cover
        raise IngestError(f"Pillow unavailable: {_PIL_ERROR}")
    try:
        with Image.open(path) as img:
            width, height = img.size
            fmt = img.format or path.suffix.lstrip(".").upper()
            exif = {}
            try:
                exif = img.getexif()
            except Exception:
                exif = {}
            raw = _exif_to_dict(exif)
            make = exif.get(271) if exif else None
            model = exif.get(272) if exif else None
            orientation = exif.get(274) if exif else None
            focal = None
            focal35 = None
            captured = None
            try:
                ifd = exif.get_ifd(0x8769) if exif else {}
                focal = _rational_to_float(ifd.get(37386))
                focal35 = _rational_to_float(ifd.get(41989))
                dt = ifd.get(36867) or ifd.get(306)
                if isinstance(dt, str) and dt.strip():
                    captured = dt.strip()
            except Exception:
                pass
            if captured:
                try:
                    captured = datetime.strptime(captured, "%Y:%m:%d %H:%M:%S").isoformat()
                except ValueError:
                    pass
    except Exception as exc:
        raise IngestError(f"cannot decode image: {exc}") from exc

    if width < 64 or height < 64:
        raise IngestError(f"image too small to be useful: {width}x{height}")

    return {
        "width": int(width),
        "height": int(height),
        "format": str(fmt),
        "exif": raw,
        "make": str(make) if make else None,
        "model": str(model) if model else None,
        "focal_length": focal,
        "focal_35mm": focal35,
        "captured_at": captured,
        "orientation": int(orientation) if isinstance(orientation, int) else None,
    }


def write_thumbnail(src: Path, dest: Path, max_edge: int = THUMB_MAX) -> bool:
    if Image is None:  # pragma: no cover
        return False
    try:
        with Image.open(src) as img:
            img = ImageOps.exif_transpose(img)
            img = img.convert("RGB")
            img.thumbnail((max_edge, max_edge), Image.LANCZOS)
            dest.parent.mkdir(parents=True, exist_ok=True)
            img.save(dest, format="JPEG", quality=82, optimize=True)
        return True
    except Exception:
        return False


def ingest_bytes(
    conn: Any,
    project_id: str,
    filename: str,
    data: bytes,
    source_kind: str = "image",
    source_ref: str | None = None,
) -> tuple[dict[str, Any], bool]:
    """Persist one uploaded image.

    Returns (row, created). When an identical file already exists the existing
    row is returned with created=False - sources are never overwritten.
    """
    if not data:
        raise IngestError("empty upload")
    suffix = Path(filename).suffix.lower()
    if suffix and suffix not in SUPPORTED_EXTENSIONS:
        raise IngestError(f"unsupported extension '{suffix}'")

    checksum = hashlib.sha256(data).hexdigest()
    existing = db.query_one(
        conn,
        "SELECT * FROM image_assets WHERE project_id = ? AND checksum = ?",
        (project_id, checksum),
    )
    if existing:
        return existing, False

    target = storage.images_dir(project_id) / f"{checksum[:16]}-{storage.safe_name(filename, 'image' + suffix)}"
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "wb") as fh:
        fh.write(data)

    try:
        header = read_image_header(target)
    except IngestError:
        target.unlink(missing_ok=True)
        raise

    image_id = db.new_id()
    now = db.utcnow()
    thumb = storage.thumbs_dir(project_id) / f"{checksum[:16]}.jpg"
    has_thumb = write_thumbnail(target, thumb)

    db.insert(
        conn,
        "image_assets",
        {
            "id": image_id,
            "project_id": project_id,
            "original_name": filename,
            "stored_path": storage.rel_to_data_root(target),
            "thumb_path": storage.rel_to_data_root(thumb) if has_thumb else None,
            "checksum": checksum,
            "mime_type": f"image/{header['format'].lower()}",
            "width": header["width"],
            "height": header["height"],
            "bytes": len(data),
            "source_kind": source_kind,
            "source_ref": source_ref,
            "status": "ingested",
            "created_at": now,
        },
    )
    db.insert(
        conn,
        "image_metadata",
        {
            "image_id": image_id,
            "exif_json": db.dumps(header["exif"]),
            "make": header["make"],
            "model": header["model"],
            "focal_length": header["focal_length"],
            "focal_35mm": header["focal_35mm"],
            "captured_at": header["captured_at"],
            "orientation": header["orientation"],
        },
    )
    db.update(conn, "projects", "id", project_id, {"updated_at": now, "status": "ingesting"})

    row = db.query_one(conn, "SELECT * FROM image_assets WHERE id = ?", (image_id,))
    assert row is not None
    return row, True


def image_abs_path(row: dict[str, Any]) -> Path:
    return storage.abs_from_data_root(row["stored_path"])
