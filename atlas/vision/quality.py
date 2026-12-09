"""Stage 2 - capture quality and coverage assessment.

All scores are computed from the actual pixels; none are defaults or guesses.
Scores are heuristics used for *warnings*, never for silently discarding input.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

try:
    from PIL import Image, ImageOps
except Exception:  # pragma: no cover
    Image = None  # type: ignore
    ImageOps = None  # type: ignore

try:
    import cv2  # type: ignore

    _HAS_CV2 = True
except Exception:  # pragma: no cover
    cv2 = None  # type: ignore
    _HAS_CV2 = False

ANALYSIS_MAX_EDGE = 1024
BLUR_WARN = 60.0            # variance of Laplacian threshold
EXPOSURE_WARN = 0.28        # fraction of clipped pixels
TEXTURE_WARN = 3.0          # mean absolute gradient
DUPLICATE_HAMMING = 6       # perceptual hash distance for near-duplicates


def _load_gray(path: Path, max_edge: int = ANALYSIS_MAX_EDGE) -> np.ndarray:
    if Image is None:  # pragma: no cover
        raise RuntimeError("Pillow is required for quality analysis")
    with Image.open(path) as img:
        img = ImageOps.exif_transpose(img)
        img = img.convert("L")
        img.thumbnail((max_edge, max_edge), Image.BILINEAR)
        return np.asarray(img, dtype=np.float32)


def blur_score(gray: np.ndarray) -> float:
    """Variance of the Laplacian: high = sharp, low = blurry."""
    if _HAS_CV2:
        return float(cv2.Laplacian(gray, cv2.CV_32F).var())
    padded = np.pad(gray, 1, mode="edge")
    lap = (
        -4.0 * padded[1:-1, 1:-1]
        + padded[:-2, 1:-1]
        + padded[2:, 1:-1]
        + padded[1:-1, :-2]
        + padded[1:-1, 2:]
    )
    return float(lap.var())


def exposure_score(gray: np.ndarray) -> float:
    """Fraction of pixels clipped at either end of the intensity range."""
    total = gray.size or 1
    clipped = int(((gray < 5) | (gray > 250)).sum())
    return float(clipped / total)


def texture_score(gray: np.ndarray) -> float:
    """Mean absolute gradient magnitude - a crude 'is there anything to match'."""
    gy, gx = np.gradient(gray)
    return float(np.mean(np.abs(gx)) + np.mean(np.abs(gy)))


def dhash(gray: np.ndarray) -> int:
    """64-bit difference hash for near-duplicate detection."""
    if Image is None:  # pragma: no cover
        return 0
    img = Image.fromarray(gray.astype(np.uint8)).resize((9, 8), Image.BILINEAR)
    arr = np.asarray(img, dtype=np.int16)
    bits = (arr[:, 1:] > arr[:, :-1]).flatten()
    value = 0
    for bit in bits:
        value = (value << 1) | int(bit)
    return value


def hamming(a: int, b: int) -> int:
    return int(bin(a ^ b).count("1"))


def analyse_image(path: Path) -> dict[str, Any]:
    gray = _load_gray(path)
    b = blur_score(gray)
    e = exposure_score(gray)
    t = texture_score(gray)
    flags: list[str] = []
    if b < BLUR_WARN:
        flags.append("blurry")
    if e > EXPOSURE_WARN:
        flags.append("poor_exposure")
    if t < TEXTURE_WARN:
        flags.append("low_texture")
    return {
        "blur_score": round(b, 3),
        "exposure_score": round(e, 4),
        "texture_score": round(t, 3),
        "dhash": dhash(gray),
        "flags": flags,
    }


def analyse_collection(items: list[tuple[str, Path]]) -> dict[str, dict[str, Any]]:
    """Run per-image analysis plus pairwise near-duplicate grouping.

    items: list of (image_id, absolute_path)
    """
    results: dict[str, dict[str, Any]] = {}
    for image_id, path in items:
        try:
            results[image_id] = analyse_image(path)
        except Exception as exc:
            results[image_id] = {
                "blur_score": None,
                "exposure_score": None,
                "texture_score": None,
                "dhash": None,
                "flags": ["analysis_failed"],
                "error": f"{type(exc).__name__}: {exc}",
            }

    hashed = [(i, r["dhash"]) for i, r in results.items() if r.get("dhash") is not None]
    for idx, (image_id, value) in enumerate(hashed):
        for other_id, other_value in hashed[idx + 1 :]:
            if hamming(value, other_value) <= DUPLICATE_HAMMING:
                primary, duplicate = sorted([image_id, other_id])[0], sorted([image_id, other_id])[1]
                results[duplicate]["duplicate_of"] = primary
                if "near_duplicate" not in results[duplicate]["flags"]:
                    results[duplicate]["flags"].append("near_duplicate")
    return results


def coverage_summary(results: dict[str, dict[str, Any]]) -> dict[str, Any]:
    total = len(results)
    if total == 0:
        return {"images": 0, "usable": 0, "warnings": [], "verdict": "empty"}
    usable = sum(1 for r in results.values() if not r["flags"])
    warnings: list[str] = []
    duplicates = sum(1 for r in results.values() if r.get("duplicate_of"))
    blurry = sum(1 for r in results.values() if "blurry" in r["flags"])
    low_texture = sum(1 for r in results.values() if "low_texture" in r["flags"])
    if total < 8:
        warnings.append(
            f"only {total} images: COLMAP SfM typically needs 15-40 overlapping views for a reliable reconstruction"
        )
    if blurry > total * 0.3:
        warnings.append(f"{blurry}/{total} images look blurry (Laplacian variance < {BLUR_WARN})")
    if duplicates > total * 0.5:
        warnings.append(f"{duplicates}/{total} images are near-duplicates; viewpoint diversity is low")
    if low_texture > total * 0.5:
        warnings.append(f"{low_texture}/{total} images have little texture to match")
    verdict = "likely_ok" if usable >= 0.5 * total and total >= 8 else "at_risk"
    return {
        "images": total,
        "usable": usable,
        "duplicates": duplicates,
        "blurry": blurry,
        "low_texture": low_texture,
        "warnings": warnings,
        "verdict": verdict,
    }
