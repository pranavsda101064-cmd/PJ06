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
    """SAM 2 box-prompted segmentation from a local HuggingFace snapshot.

    Two backends are tried in order: the facebookresearch/sam2 package when it is
    installed with an explicit checkpoint, otherwise transformers Sam2Model, which
    loads the same weights straight from a snapshot directory. Both are offline:
    nothing is fetched at load time.
    """

    name = "sam2"

    def __init__(self, checkpoint: str | None = None, model_cfg: str = "configs/sam2.1/sam2.1_hiera_t.yaml",
                 snapshot: str | None = None):
        self.checkpoint = checkpoint
        self.model_cfg = model_cfg
        self.snapshot = _resolve_snapshot(snapshot)
        self.version = f"{model_cfg}|{checkpoint or self.snapshot or 'no-checkpoint'}"
        self._predictor = None
        self._backend = None
        self._error: str | None = None

    def available(self) -> tuple[bool, str]:
        try:
            import torch  # noqa: F401
        except Exception as exc:
            return False, f"torch not importable: {type(exc).__name__}: {exc}"
        if self.checkpoint and Path(self.checkpoint).exists():
            try:
                import sam2  # noqa: F401

                return True, f"sam2 package with {self.checkpoint}"
            except Exception:
                pass
        if self.snapshot:
            try:
                import transformers  # noqa: F401
            except Exception as exc:
                return False, f"transformers not importable: {type(exc).__name__}: {exc}"
            return True, f"SAM 2 at {self.snapshot}"
        return False, (
            "SAM 2 is not installed; place a snapshot in the models directory. "
            "ATLAS never downloads it automatically."
        )

    def _load(self) -> Any:
        if self._predictor is not None:
            return self._predictor
        if self._error:
            raise RuntimeError(self._error)
        try:
            import torch

            device = "cuda" if torch.cuda.is_available() else "cpu"
            if self.checkpoint and Path(self.checkpoint).exists():
                from sam2.build_sam import build_sam2
                from sam2.sam2_image_predictor import SAM2ImagePredictor

                model = build_sam2(self.model_cfg, self.checkpoint, device=device)
                self._predictor = SAM2ImagePredictor(model)
                self._backend = "sam2-package"
                return self._predictor
            if not self.snapshot:
                raise RuntimeError("no SAM 2 snapshot configured")
            from transformers import Sam2Model, Sam2Processor

            processor = Sam2Processor.from_pretrained(self.snapshot, local_files_only=True)
            model = Sam2Model.from_pretrained(self.snapshot, local_files_only=True).to(device).eval()
            self._predictor = (processor, model, device)
            self._backend = "transformers"
            return self._predictor
        except Exception as exc:
            self._error = f"failed to load SAM 2: {type(exc).__name__}: {exc}"
            raise RuntimeError(self._error)

    def segment(self, image_path: Path, boxes: list[tuple[float, float, float, float]]) -> list[np.ndarray]:
        if Image is None or np is None:
            raise RuntimeError("Pillow/numpy unavailable")
        predictor = self._load()
        image = np.asarray(Image.open(image_path).convert("RGB"))
        if not boxes:
            return []
        if self._backend == "sam2-package":
            predictor.set_image(image)
            masks = []
            for box in boxes:
                arr = np.array(box, dtype=np.float32)[None, :]
                out, _, _ = predictor.predict(box=arr, multimask_output=False)
                mask = out[0] if out.ndim == 4 else out
                masks.append(np.asarray(mask).squeeze().astype(bool))
            return masks

        import torch

        processor, model, device = predictor
        inputs = processor(
            images=image, input_boxes=[[list(b) for b in boxes]], return_tensors="pt"
        ).to(device)
        with torch.no_grad():
            outputs = model(**inputs, multimask_output=False)
        height, width = image.shape[:2]
        masks = processor.post_process_masks(
            outputs.pred_masks.cpu(),
            original_sizes=[[height, width]],
            reshaped_input_sizes=[[inputs["pixel_values"].shape[-2], inputs["pixel_values"].shape[-1]]],
        )[0]
        arr = np.asarray(masks)
        if arr.ndim == 4:
            arr = arr[:, 0]
        elif arr.ndim == 2:
            arr = arr[None, ...]
        masks = arr[: len(boxes)] > 0.0
        return [np.asarray(m, dtype=bool) for m in masks]


def _resolve_snapshot(explicit: str | None) -> str | None:
    """Only accept a real local directory; a hub id would hit the network."""
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    try:
        from ..config import get_settings

        candidates.append(get_settings().models_dir / "sam2.1-hiera-tiny")
    except Exception:  # pragma: no cover
        pass
    for candidate in candidates:
        try:
            if candidate.is_dir() and any(candidate.glob("*.safetensors")):
                return str(candidate)
        except OSError:
            continue
    return None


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
        seg = Sam2Segmenter(
            checkpoint or os.environ.get("ATLAS_SAM2_CHECKPOINT"),
            snapshot=os.environ.get("ATLAS_SAM2_MODEL"),
        )
        ok, reason = seg.available()
        if ok:
            return seg
        return NullSegmenter(f"SAM2 unavailable: {reason}")
    return NullSegmenter(f"segmenter kind '{kind}' not implemented")
