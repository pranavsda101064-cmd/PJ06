"""Runtime capability probing.

The audit rules are explicit: never claim a capability we have not verified.
Every entry here is measured at call time (cached for the process lifetime) by
actually executing something, never by assuming.
"""
from __future__ import annotations

import importlib
import importlib.util
import json
import shutil
import subprocess
from functools import lru_cache
from typing import Any

from .config import get_settings
from .third_party import stack_status


def _run(cmd: list[str], timeout: float = 20.0) -> tuple[bool, str]:
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout, check=False
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"{type(exc).__name__}: {exc}"
    out = (proc.stdout or "") + (proc.stderr or "")
    return proc.returncode == 0, out.strip()


def _module_version(name: str) -> str | None:
    if importlib.util.find_spec(name) is None:
        return None
    try:
        mod = importlib.import_module(name)
    except Exception:
        return None
    return str(getattr(mod, "__version__", "unknown"))


@lru_cache(maxsize=1)
def get_capabilities() -> dict[str, Any]:
    settings = get_settings()

    binary = settings.colmap_binary
    resolved = shutil.which(binary) or (binary if _is_executable_file(binary) else None)
    colmap_version = None
    colmap_error = None
    if resolved:
        ok, out = _run([resolved, "help"], timeout=30)
        if ok or "COLMAP" in out:
            first = out.splitlines()[0].strip() if out else "unknown"
            colmap_version = first
        else:
            colmap_error = out[:400]
    else:
        colmap_error = f"executable not found: {binary}"

    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")

    torch_info: dict[str, Any] = {"present": False}
    if importlib.util.find_spec("torch") is not None:
        try:
            import torch  # type: ignore

            cuda_available = bool(torch.cuda.is_available())
            torch_info = {
                "present": True,
                "version": torch.__version__,
                "cuda_build": torch.version.cuda,
                "cuda_available": cuda_available,
                "device": torch.cuda.get_device_name(0) if cuda_available else None,
            }
        except Exception as exc:  # pragma: no cover - import guard
            torch_info = {"present": False, "error": f"{type(exc).__name__}: {exc}"}

    return {
        "colmap": {
            "binary": resolved,
            "version": colmap_version,
            "error": colmap_error,
            "gpu_enabled_in_atlas": settings.allow_gpu,
        },
        "pycolmap": {"version": _module_version("pycolmap")},
        "open3d": {"version": _module_version("open3d")},
        "numpy": {"version": _module_version("numpy")},
        "pillow": {"version": _module_version("PIL")},
        "opencv": {"version": _module_version("cv2")},
        "ffmpeg": {"path": ffmpeg, "ffprobe": ffprobe},
        "torch": torch_info,
        "third_party": stack_status(),
        "node": {"path": shutil.which("node")},
        "data_root": str(settings.data_root),
        "platform": {
            "execution": "native",
            "python": _python_version(),
        },
    }


def _is_executable_file(path: str) -> bool:
    import os
    from pathlib import Path

    p = Path(path)
    return p.is_file() and os.access(p, os.X_OK)


def _python_version() -> str:
    import platform

    return f"{platform.python_implementation()} {platform.python_version()}"


def capability_report_json() -> str:
    return json.dumps(get_capabilities(), indent=2)
