"""Instance segmentation adapter (SAM 2).

SAM 2 contributes masks, not labels. The adapter therefore only ever refines a
box produced by a detector; it never invents object identities.
"""
from __future__ import annotations

import struct
from pathlib import Path
from typing import Any, Protocol

try:
    import numpy as np
except Exception:  # pragma: no cover
    np = None  # type: ignore

try:
    from PIL import Image
except Exception:  # pragma: no cover
    Image = None  # type: ignore


class Segmenter(Protocol):
    name: str
    version: str

    def available(self) -> tuple[bool, str]: ...
    def segment(self, image_path: Path, boxes: list[tuple[float, float, float, float]]) -> list[Any]: ...


class NullSegmenter:
    name = "none"
    version = "0"

    def __init__(self, reason: str = "no segmenter configured"):
        self.reason = reason

    def available(self) -> tuple[bool, str]:
        return False, self.reason

    def segment(self, image_path: Path, boxes: list[tuple[float, float, float, float]]) -> list[Any]:
        raise RuntimeError(f"segmenter unavailable: {self.reason}")


class Sam2Segmenter:
    """SAM 2 box-prompted segmentation using the facebookresearch/sam2 package."""

    name = "sam2"

    def __init__(self, checkpoint: str | None = None, model_cfg: str = "configs/sam2.1/sam2.1_hiera_t.yaml"):
        self.checkpoint = checkpoint
        self.model_cfg = model_cfg
        self.version = f"{model_cfg}|{checkpoint or 'no-checkpoint'}"
        self._predictor = None
        self._error: str | None = None

    def available(self) -> tuple[bool, str]:
        try:
            import sam2  # noqa: F401
            import torch  # noqa: F401
        except Exception as exc:
            return False, f"sam2 package not importable: {type(exc).__name__}: {exc}"
        if not self.checkpoint:
            return False, "ATLAS_SAM2_CHECKPOINT not set (checkpoints are never auto-downloaded)"
        if not Path(self.checkpoint).exists():
            return False, f"checkpoint not found: {self.checkpoint}"
        return True, f"sam2 with {self.checkpoint}"

    def _load(self) -> Any:
        if self._predictor is not None:
            return self._predictor
        if self._error:
            raise RuntimeError(self._error)
        try:
            import torch
            from sam2.build_sam import build_sam2
            from sam2.sam2_image_predictor import SAM2ImagePredictor

            device = "cuda" if torch.cuda.is_available() else "cpu"
            model = build_sam2(self.model_cfg, self.checkpoint, device=device)
            self._predictor = SAM2ImagePredictor(model)
            return self._predictor
        except Exception as exc:
            self._error = f"failed to load SAM2: {type(exc).__name__}: {exc}"
            raise RuntimeError(self._error)

    def segment(self, image_path: Path, boxes: list[tuple[float, float, float, float]]) -> list[np.ndarray]:
        if Image is None or np is None:
            raise RuntimeError("Pillow/numpy unavailable")
        predictor = self._load()
        image = np.asarray(Image.open(image_path).convert("RGB"))
        predictor.set_image(image)
        masks = []
        for box in boxes:
            arr = np.array(box, dtype=np.float32)[None, :]
            out, _, _ = predictor.predict(box=arr, multimask_output=False)
            mask = out[0] if out.ndim == 4 else out
            masks.append(np.asarray(mask).squeeze().astype(bool))
        return masks


def save_mask(mask: Any, path: Path) -> Path:
    """Persist a boolean mask as a 1-bit PNG."""
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.fromarray((np.asarray(mask).astype(np.uint8) * 255), mode="L")
    img.save(path, format="PNG", optimize=True)
    return path


def load_mask(path: Path) -> Any:
    return np.asarray(Image.open(path).convert("L")) > 127


def build_segmenter(kind: str = "auto", checkpoint: str | None = None) -> Segmenter:
    import os

    if kind in ("auto", "sam2"):
        seg = Sam2Segmenter(checkpoint or os.environ.get("ATLAS_SAM2_CHECKPOINT"))
        ok, reason = seg.available()
        if ok:
            return seg
        return NullSegmenter(f"SAM2 unavailable: {reason}")
    return NullSegmenter(f"segmenter kind '{kind}' not implemented")
