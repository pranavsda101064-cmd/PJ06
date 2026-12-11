"""3D Gaussian Splatting adapter contract (genuine training/export only)."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

ProgressFn = Callable[[str, float, str], None]


@dataclass
class GaussianSplatConfig:
    enabled: bool = False
    engine: str = "auto"  # auto | gsplat | nerfstudio
    iterations: int = 3000
    image_max_size: int = 1600
    holdout_every: int = 8
    max_gaussians: int = 500000
    timeout_s: int = 3600
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class GaussianSplatResult:
    status: str  # ok | unavailable | failed | skipped
    reason: str = ""
    engine: str = ""
    model_path: str | None = None
    ply_path: str | None = None
    cameras_path: str | None = None
    metrics: dict[str, Any] = field(default_factory=dict)
    report: dict[str, Any] = field(default_factory=dict)

    def manifest(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "reason": self.reason,
            "engine": self.engine,
            "model_path": self.model_path,
            "ply_path": self.ply_path,
            "cameras_path": self.cameras_path,
            "metrics": self.metrics,
            "representation": "appearance_view_synthesis",
            "is_measured_geometry": False,
            "georeferenced": False,
            "scale_status": "same_as_reconstruction_frame",
            **self.report,
        }
