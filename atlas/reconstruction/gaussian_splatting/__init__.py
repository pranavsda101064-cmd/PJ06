"""3D Gaussian Splatting stage: real training when available, else explicit unavailable."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ..parsing import SparseModel
from .base import GaussianSplatConfig, GaussianSplatResult, ProgressFn


def _ensure_gsplat_ext_env() -> None:
    # Prefer prebuilt extension location used on this machine (D: to avoid C: pressure).
    import os
    if "TORCH_EXTENSIONS_DIR" not in os.environ:
        for cand in (r"D:\tools\torch_extensions", str(Path.home() / ".cache" / "torch_extensions")):
            if Path(cand).exists():
                os.environ["TORCH_EXTENSIONS_DIR"] = cand
                break
    # Ensure CUDA toolkit/ninja/cl are discoverable when installed in non-default locations.
    cuda = os.environ.get("CUDA_HOME") or os.environ.get("CUDA_PATH") or r"D:\NVIDIA\CUDA\v12.4"
    if Path(cuda).exists():
        os.environ.setdefault("CUDA_HOME", cuda)
        os.environ.setdefault("CUDA_PATH", cuda)
        binp = str(Path(cuda) / "bin")
        if binp not in os.environ.get("PATH",""):
            os.environ["PATH"] = binp + os.pathsep + os.environ.get("PATH","")
    ninja = r"C:\Users\ROG\AppData\Local\Packages\PythonSoftwareFoundation.Python.3.13_qbz5n2kfra8p0\LocalCache\local-packages\Python313\Scripts"
    if Path(ninja).exists() and ninja not in os.environ.get("PATH",""):
        os.environ["PATH"] = ninja + os.pathsep + os.environ.get("PATH","")
    msvc = r"C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Tools\MSVC\14.44.35207\bin\Hostx64\x64"
    if Path(msvc).exists() and msvc not in os.environ.get("PATH",""):
        os.environ["PATH"] = msvc + os.pathsep + os.environ.get("PATH","")


def gaussian_splatting_available() -> tuple[bool, str]:
    try:
        import torch
    except Exception as exc:
        return False, f"3DGS unavailable: torch not importable: {exc}"
    _ensure_gsplat_ext_env()
    # Prefer gsplat CUDA extension
    try:
        import gsplat  # noqa: F401
        try:
            from gsplat.cuda._backend import _C  # type: ignore
        except Exception:
            from gsplat.cuda._wrapper import _C  # type: ignore
        if _C is not None and torch.cuda.is_available():
            return True, f"gsplat CUDA + torch {torch.__version__}"
        # gsplat installed but no CUDA kernel -> fallback still works
        return True, f"torch {torch.__version__} (gsplat CUDA kernel unavailable; torch_fallback will be used)"
    except Exception:
        pass
    if torch.cuda.is_available():
        return True, f"torch {torch.__version__} CUDA (torch_fallback engine; install/build gsplat CUDA for best quality)"
    return True, f"torch {torch.__version__} CPU (torch_fallback engine; slow)"


def run_gaussian_splatting(
    model: SparseModel,
    image_dir: Path,
    out_dir: Path,
    config: GaussianSplatConfig | None = None,
    on_progress: ProgressFn | None = None,
    init_points: Any = None,
    init_colors: Any = None,
) -> GaussianSplatResult:
    config = config or GaussianSplatConfig()
    if not config.enabled:
        return GaussianSplatResult("disabled", "3DGS not requested for this run")

    ok, reason = gaussian_splatting_available()
    if not ok:
        return GaussianSplatResult("unavailable", reason)

    engine = config.engine
    if engine in ("auto", "gsplat"):
        from .gsplat_trainer import run_gsplat
        return run_gsplat(
            model, image_dir, out_dir, config,
            on_progress=on_progress,
            init_points=init_points,
            init_colors=init_colors,
        )

    return GaussianSplatResult("unavailable", f"unsupported 3DGS engine: {engine}")
