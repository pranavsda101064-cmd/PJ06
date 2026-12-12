"""Point Transformer V3 semantic labels as an advisory layer.

PTv3 is a strong point-cloud transformer, but the checkpoint ATLAS can run here
is trained on ScanNet (indoor rooms) and licensed CC-BY-NC-4.0. On railway
captures that is a domain shift and a non-commercial licence, so this module
only ever *proposes* labels:

* output goes to its own layer with its own binary blob; geometry is untouched
* the checkpoint runs in an isolated virtualenv, so its torch build is separate
* labels are marked domain_shift=True and must never be presented as ground truth
* the licence is surfaced in the manifest and the feature is off by default
"""
from __future__ import annotations

import json
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

MODEL_ID = "Pointcept/PointTransformerV3:scannet-semseg-pt-v3m1-0-base"
LICENCE = "CC-BY-NC-4.0"
WORKER = Path(__file__).resolve().parent.parent.parent / "scripts" / "ptv3_worker.py"
SCANNET_CLASSES = [
    "wall", "floor", "cabinet", "bed", "chair", "sofa", "table", "door",
    "window", "bookshelf", "picture", "counter", "desk", "curtain",
    "refrigerator", "shower curtain", "toilet", "sink", "bathtub", "other",
]


@dataclass
class Ptv3Config:
    max_points: int = 200_000
    num_classes: int = 20
    grid_size: float = 0.02
    timeout_s: float = 900.0


@dataclass
class Ptv3Result:
    status: str
    reason: str = ""
    labels: np.ndarray = field(default_factory=lambda: np.zeros((0,), np.int16))
    indices: np.ndarray = field(default_factory=lambda: np.zeros((0,), np.int64))
    report: dict[str, Any] = field(default_factory=dict)

    def class_names(self) -> list[str]:
        return [SCANNET_CLASSES[int(i)] if 0 <= int(i) < len(SCANNET_CLASSES) else "other"
                for i in self.labels]

    def manifest(self) -> dict[str, Any]:
        worker = self.report.get("worker") if isinstance(self.report, dict) else None
        worker_classes = worker.get("classes") if isinstance(worker, dict) else None
        is_rail = isinstance(worker_classes, list) and len(worker_classes) > 0 and worker_classes != SCANNET_CLASSES
        classes = worker_classes if isinstance(worker_classes, list) and worker_classes else SCANNET_CLASSES
        return {
            "status": self.status,
            "reason": self.reason,
            "model": "PTv3-rail (SemanticRail3D fine-tuned)" if is_rail else MODEL_ID,
            "licence": "CC-BY-4.0 (fine-tuned head) / CC-BY-NC-4.0 (base)" if is_rail else LICENCE,
            "research_only": True,
            "domain_shift": not is_rail,
            "domain": f"SemanticRail3D ({len(classes)}-class)" if is_rail else "ScanNet indoor 20-class",
            "points_labelled": int(len(self.labels)),
            "classes": classes,
            "note": (
                "PTv3 fine-tuned on SemanticRail3D railway point clouds."
                if is_rail
                else "PTv3 proposes indoor semantic labels. Railway captures are out of "
                     "the training domain, so treat these as weak evidence, not truth."
            ),
            **self.report,
        }


def _python(settings: Any) -> Path | None:
    value = getattr(settings, "ptv3_python", None)
    path = Path(value) if value else None
    return path if path is not None and path.exists() else None


def _weights(settings: Any) -> Path | None:
    value = getattr(settings, "ptv3_weights", None)
    path = Path(value) if value else None
    return path if path is not None and path.exists() else None


def ptv3_available(settings: Any) -> tuple[bool, str]:
    python = _python(settings)
    if python is None:
        return False, "PTv3 isolated interpreter is missing (.venvs/ptv3)"
    weights = _weights(settings)
    if weights is None:
        return False, ("PTv3 checkpoint is not installed; place the ScanNet weights in the "
                       "models directory. ATLAS never downloads it automatically.")
    if not WORKER.exists():
        return False, "scripts/ptv3_worker.py is missing from this checkout"
    return True, f"PTv3 at {weights}"


def run_ptv3(
    points_ply: Path,
    config: Ptv3Config | None = None,
    settings: Any = None,
    on_progress: Any = None,
) -> Ptv3Result:
    config = config or Ptv3Config()
    ok, reason = ptv3_available(settings)
    if not ok:
        return Ptv3Result("unavailable", reason)
    if on_progress:
        on_progress("semantics", 0.1, "labelling the cloud with Point Transformer V3")

    with tempfile.TemporaryDirectory(prefix="atlas-ptv3-") as tmp:
        tmp_dir = Path(tmp)
        labels_path = tmp_dir / "labels.bin"
        indices_path = tmp_dir / "indices.bin"
        report_path = tmp_dir / "report.json"
        spec = {
            "points_ply": str(points_ply),
            "weights": str(_weights(settings)),
            "out_labels": str(labels_path),
            "out_indices": str(indices_path),
            "out_report": str(report_path),
            "max_points": int(config.max_points),
            "num_classes": int(config.num_classes),
            "grid_size": float(config.grid_size),
        }
        spec_path = tmp_dir / "spec.json"
        spec_path.write_text(json.dumps(spec), encoding="utf-8")
        try:
            proc = subprocess.run(
                [str(_python(settings)), str(WORKER), str(spec_path)],
                capture_output=True, text=True, timeout=config.timeout_s,
            )
        except subprocess.TimeoutExpired:
            return Ptv3Result("failed", f"PTv3 worker timed out after {config.timeout_s:.0f}s")
        if proc.returncode != 0 or not labels_path.exists():
            detail = (proc.stdout or proc.stderr or "").strip()[-800:]
            return Ptv3Result("failed", f"PTv3 worker exited {proc.returncode}: {detail}")
        labels = np.frombuffer(labels_path.read_bytes(), dtype=np.int16)
        indices = (
            np.frombuffer(indices_path.read_bytes(), dtype=np.int64)
            if indices_path.exists()
            else np.arange(len(labels), dtype=np.int64)
        )
        report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.exists() else {}

    if on_progress:
        on_progress("semantics", 1.0, f"PTv3 labelled {len(labels)} points")
    return Ptv3Result("ok", "", labels, indices, {"worker": report})
