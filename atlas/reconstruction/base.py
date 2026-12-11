"""Reconstruction adapter contract.

Software architecture rule (spec section 9): the rest of ATLAS must never call
COLMAP directly. Everything goes through Reconstructor, so the engine can later
be swapped (CLI COLMAP, pycolmap, an external GPU worker, ...).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Protocol


class ReconstructionError(Exception):
    """Raised when a reconstruction stage fails, with the stage name attached."""

    def __init__(self, stage: str, message: str, tail: str = ""):
        self.stage = stage
        self.tail = tail
        super().__init__(f"[{stage}] {message}")


@dataclass
class ReconstructionConfig:
    preset: str = "standard"
    max_image_size: int = 1600
    max_num_features: int = 8192
    single_camera: bool = True
    matcher: str = "auto"              # auto | exhaustive | sequential | lightglue
    exhaustive_limit: int = 80
    # ALIKED + LightGlue: learned local features. Capped for 8 GB edge devices.
    lightglue_max_keypoints: int = 2048
    lightglue_min_confidence: float = 0.55
    lightglue_overlap: int = 10        # sequential window when images > exhaustive_limit
    run_dense: str = "auto"            # auto | on | off
    dense_max_image_size: int = 1200
    geometric_consistency: bool = True
    # Fused stereo points below this are not published as dense_mvs; the run
    # falls back to labelled densified_sparse geometry instead.
    dense_min_points: int = 2000
    num_threads: int = 4
    use_gpu: bool = False
    mesh: bool = False
    # Monocular depth is a hypothesis layer only. "off" is the default so the
    # app never spends edge CPU on a model the operator has not installed.
    mono_depth: str = "off"            # off | auto | on
    mono_depth_max_views: int = 6
    mono_depth_points_per_view: int = 20000
    # MapAnything is a separate prediction layer, off unless asked for.
    mapanything: str = "off"           # off | auto | on
    mapanything_max_views: int = 8
    mapanything_max_points: int = 400000
    # PTv3 semantic labels: advisory only, research-only licence, off by default.
    ptv3: str = "off"                  # off | auto | on
    ptv3_max_points: int = 200000
    # 3D Gaussian Splatting: genuine appearance reconstruction from calibrated cameras.
    gaussian_splatting: str = "off"   # off | auto | on
    gs_iterations: int = 3000
    gs_max_gaussians: int = 500000
    gs_image_max_size: int = 1600
    gs_holdout_every: int = 8
    # How many times to run incremental mapping before keeping the widest model.
    # Mapping is not deterministic, so extra attempts rescue captures that would
    # otherwise register only a handful of cameras. Preview trades that for speed.
    mapping_attempts: int = 3
    timeout_s: int = 7200
    extra: dict[str, Any] = field(default_factory=dict)


PRESETS: dict[str, ReconstructionConfig] = {
    # Fast preview: small images, few features, sparse only.
    "preview": ReconstructionConfig(
        preset="preview",
        max_image_size=1000,
        max_num_features=4096,
        run_dense="off",
        num_threads=4,
        mapping_attempts=1,
        gaussian_splatting="off",
    ),
    # Balanced: dense when supported.
    "standard": ReconstructionConfig(
        preset="standard",
        max_image_size=1600,
        max_num_features=8192,
        run_dense="auto",
        dense_max_image_size=1400,
        num_threads=4,
        gaussian_splatting="auto",
        gs_iterations=7000,
        gs_image_max_size=1600,
    ),
    # High quality: larger images and dense + mesh where supported.
    "high": ReconstructionConfig(
        preset="high",
        max_image_size=2400,
        max_num_features=16384,
        run_dense="on",
        dense_max_image_size=1800,
        num_threads=6,
        mesh=True,
        mapping_attempts=4,
        gaussian_splatting="auto",
        gs_iterations=15000,
        gs_image_max_size=1920,
    ),
    # Max quality for Jetson/GPU: full dense + 3DGS appearance reconstruction.
    "max": ReconstructionConfig(
        preset="max",
        max_image_size=3200,
        max_num_features=32768,
        run_dense="on",
        dense_max_image_size=2400,
        num_threads=8,
        mesh=False,
        mapping_attempts=5,
        gaussian_splatting="on",
        gs_iterations=30000,
        gs_max_gaussians=1000000,
        gs_image_max_size=1920,
    ),
}


ProgressFn = Callable[[str, float, str], None]


class Reconstructor(Protocol):
    name: str

    def available(self) -> tuple[bool, str]:
        """(usable, human readable reason when not usable)."""
        ...

    def run(
        self,
        image_dir: Path,
        work_dir: Path,
        config: ReconstructionConfig,
        on_progress: ProgressFn,
        cancel: Any,
    ) -> dict[str, Any]:
        """Execute the full pipeline and return a result dict of artefact paths."""
        ...


def build_reconstructor(prefer: str = "auto") -> Reconstructor:
    """Pick the best available engine: CLI COLMAP first, then pycolmap.

    The CLI adapter discovers a wheel-adjacent or PATH COLMAP (including a
    CUDA build dropped next to the Python environment), so a CUDA dense build is
    preferred automatically whenever one exists.
    """
    from .colmap_cli import ColmapCliReconstructor
    from .pycolmap_backend import PycolmapReconstructor

    if prefer in ("auto", "cli"):
        cli = ColmapCliReconstructor()
        if cli.available()[0]:
            return cli
        if prefer == "cli":
            return cli
    return PycolmapReconstructor()
