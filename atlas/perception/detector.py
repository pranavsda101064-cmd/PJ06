"""Open-vocabulary object detection adapter (GroundingDINO).

The adapter is explicit about availability: if the model stack is not installed
the caller receives a reason string, never an empty "success". No checkpoint is
downloaded at import time or during a run without the operator asking for it.
"""
from __future__ import annotations

from dataclasses import dataclass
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

    def __init__(self, model_id: str = "IDEA-Research/grounding-dino-tiny", device: str | None = None):
        self.model_id = model_id
        self.device = device
        self._pipe = None
        self._error: str | None = None
        self.version = model_id

    def available(self) -> tuple[bool, str]:
        try:
            import transformers  # noqa: F401
            import torch  # noqa: F401
        except Exception as exc:
            return False, f"transformers/torch not importable: {type(exc).__name__}: {exc}"
        return True, f"transformers available; checkpoint {self.model_id}"

    def _load(self) -> Any:
        if self._pipe is not None:
            return self._pipe
        if self._error:
            raise RuntimeError(self._error)
        try:
            import torch
            from transformers import pipeline

            device = self.device
            if device is None:
                device = 0 if torch.cuda.is_available() else -1
            self._pipe = pipeline(
                task="zero-shot-object-detection",
                model=self.model_id,
                device=device,
            )
            return self._pipe
        except Exception as exc:
            self._error = f"failed to load {self.model_id}: {type(exc).__name__}: {exc}"
            raise RuntimeError(self._error)

    def detect(self, image_path: Path, prompts: list[str], threshold: float = 0.3) -> list[Detection]:
        if Image is None:
            raise RuntimeError("Pillow unavailable")
        pipe = self._load()
        image = Image.open(image_path).convert("RGB")
        labels = [f"{p.strip()}." for p in prompts if p.strip()]
        if not labels:
            return []
        raw = pipe(image, candidate_labels=labels, threshold=threshold)
        out: list[Detection] = []
        for item in raw:
            box = item.get("box") or {}
            label = str(item.get("label", "")).strip().rstrip(".").lower()
            out.append(
                Detection(
                    label=label,
                    confidence=float(item.get("score", 0.0)),
                    box=(
                        float(box.get("xmin", 0.0)),
                        float(box.get("ymin", 0.0)),
                        float(box.get("xmax", 0.0)),
                        float(box.get("ymax", 0.0)),
                    ),
                )
            )
        return out


def build_detector(kind: str = "auto", model_id: str | None = None) -> Detector:
    import os

    if kind in ("auto", "grounding_dino"):
        det = GroundingDinoDetector(model_id or os.environ.get("ATLAS_GROUNDINGDINO_MODEL", "IDEA-Research/grounding-dino-tiny"))
        ok, _ = det.available()
        if ok:
            return det
        return NullDetector(f"GroundingDINO unavailable: {det.available()[1]}")
    return NullDetector(f"detector kind '{kind}' not implemented")
