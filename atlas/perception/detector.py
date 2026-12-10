"""Open-vocabulary object detection adapter (GroundingDINO).

The adapter is explicit about availability: if the model stack is not installed
the caller receives a reason string, never an empty "success". No checkpoint is
downloaded at import time or during a run without the operator asking for it.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol


def _torch_no_grad() -> Any:
    import torch

    return torch.no_grad()


def _resolve_local_model(explicit: str | None, leaf: str) -> str | None:
    """Return a usable local snapshot path, or None. Never a hub id.

    A bare hub id like "IDEA-Research/grounding-dino-tiny" would make
    transformers reach the network, so only directories are accepted.
    """
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    try:
        from ..config import get_settings

        candidates.append(get_settings().models_dir / leaf)
    except Exception:  # pragma: no cover - configuration guard
        pass
    for candidate in candidates:
        try:
            if candidate.is_dir() and any(candidate.glob("*.safetensors")):
                return str(candidate)
        except OSError:
            continue
    return None

try:
    import numpy as np
except Exception:  # pragma: no cover
    np = None  # type: ignore

try:
    from PIL import Image
except Exception:  # pragma: no cover
    Image = None  # type: ignore


@dataclass
class Detection:
    label: str
    confidence: float
    box: tuple[float, float, float, float]  # x0, y0, x1, y1 in pixels


class Detector(Protocol):
    name: str
    version: str

    def available(self) -> tuple[bool, str]: ...
    def detect(self, image_path: Path, prompts: list[str], threshold: float = 0.3) -> list[Detection]: ...


class NullDetector:
    """Used when no detector is installed. Reports honestly, produces nothing."""

    name = "none"
    version = "0"

    def __init__(self, reason: str = "no detector configured"):
        self.reason = reason

    def available(self) -> tuple[bool, str]:
        return False, self.reason

    def detect(self, image_path: Path, prompts: list[str], threshold: float = 0.3) -> list[Detection]:
        raise RuntimeError(f"detector unavailable: {self.reason}")


class GroundingDinoDetector:
    """GroundingDINO via HuggingFace transformers zero-shot object detection.

    Requires: torch, transformers. Checkpoint is a local path or hub id chosen by
    the operator (ATLAS_GROUNDINGDINO_MODEL), so no download happens implicitly.
    """

    name = "grounding_dino"

    def __init__(self, model_id: str | None = None, device: str | None = None):
        self.model_id = _resolve_local_model(
            model_id or os.environ.get("ATLAS_GROUNDINGDINO_MODEL"),
            "grounding-dino-tiny",
        )
        self.device = device
        self._bundle = None
        self._error: str | None = None
        self.version = self.model_id

    def available(self) -> tuple[bool, str]:
        try:
            import transformers  # noqa: F401
            import torch  # noqa: F401
        except Exception as exc:
            return False, f"transformers/torch not importable: {type(exc).__name__}: {exc}"
        if self.model_id is None:
            return False, (
                "Grounding DINO tiny is not installed; place a snapshot in the models "
                "directory. ATLAS never downloads it automatically."
            )
        return True, f"Grounding DINO at {self.model_id}"

    def _load(self) -> Any:
        if self._bundle is not None:
            return self._bundle
        if self._error:
            raise RuntimeError(self._error)
        try:
            import torch
            from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor

            if self.model_id is None:
                raise RuntimeError("no local Grounding DINO snapshot configured")
            device = self.device or ("cuda" if torch.cuda.is_available() else "cpu")
            processor = AutoProcessor.from_pretrained(self.model_id, local_files_only=True)
            model = AutoModelForZeroShotObjectDetection.from_pretrained(
                self.model_id, local_files_only=True
            ).to(device).eval()
            self._bundle = (processor, model, device)
            return self._bundle
        except Exception as exc:
            self._error = f"failed to load {self.model_id}: {type(exc).__name__}: {exc}"
            raise RuntimeError(self._error)

    def detect(self, image_path: Path, prompts: list[str], threshold: float = 0.3) -> list[Detection]:
        if Image is None:
            raise RuntimeError("Pillow unavailable")
        processor, model, device = self._load()
        image = Image.open(image_path).convert("RGB")
        labels = [p.strip().lower() for p in prompts if p.strip()]
        if not labels:
            return []
        text = ". ".join(labels) + "."
        inputs = processor(images=image, text=text, return_tensors="pt").to(device)
        with _torch_no_grad():
            outputs = model(**inputs)
        results = processor.post_process_grounded_object_detection(
            outputs,
            inputs.input_ids,
            threshold=threshold,
            text_threshold=threshold,
            target_sizes=[image.size[::-1]],
        )[0]
        names = results.get("text_labels", results.get("labels"))
        out: list[Detection] = []
        for box, score, label in zip(results["boxes"], results["scores"], names):
            x0, y0, x1, y1 = (float(v) for v in box.tolist())
            out.append(Detection(
                label=str(label).strip().rstrip(".").lower(),
                confidence=float(score),
                box=(x0, y0, x1, y1),
            ))
        return out


def build_detector(kind: str = "auto", model_id: str | None = None) -> Detector:
    if kind in ("auto", "grounding_dino"):
        det = GroundingDinoDetector(model_id or os.environ.get("ATLAS_GROUNDINGDINO_MODEL"))
        ok, reason = det.available()
        if ok:
            return det
        return NullDetector(f"GroundingDINO unavailable: {reason}")
    return NullDetector(f"detector kind '{kind}' not implemented")
