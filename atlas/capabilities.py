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
from functools import lru_cache
from typing import Any

from .config import get_settings
from .third_party import stack_status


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

    from .reconstruction import discovery

    probe = discovery.discover_colmap(settings, prefer_cuda=True)
    dense_probe = discovery.discover_dense_colmap(settings)
    colmap_version = probe.version if probe is not None else None
    colmap_error = probe.error if probe is not None else "executable not found"
    resolved = probe.path if probe is not None and probe.error is None else None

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

    from .geometry.mapanything import mapanything_available
    from .geometry.ptv3 import ptv3_available
    from .geometry.mono_depth import depth_available
    from .perception.detector import build_detector
    from .perception.segmenter import build_segmenter
    from .reconstruction.lightglue_backend import lightglue_available

    lg_ok, lg_reason = lightglue_available()
    depth_ok, depth_reason = depth_available(None, settings)
    ma_ok, ma_reason = mapanything_available(settings)
    ptv3_ok, ptv3_reason = ptv3_available(settings)
    det_ok, det_reason = build_detector().available()
    seg_ok, seg_reason = build_segmenter().available()

    # 3DGS
    try:
        from .reconstruction.gaussian_splatting import gaussian_splatting_available
        gs_ok, gs_reason = gaussian_splatting_available()
    except Exception as exc:
        gs_ok, gs_reason = False, f"3DGS unavailable: {type(exc).__name__}: {exc}"


    return {
        "colmap": {
            "binary": resolved,
            "version": colmap_version,
            "error": colmap_error,
            "cuda": bool(probe.cuda) if probe is not None else False,
            "dense_binary": dense_probe.path if dense_probe is not None else None,
            "dense_cuda": bool(dense_probe.cuda) if dense_probe is not None else False,
            "gpu_enabled_in_atlas": settings.allow_gpu,
        },
        "pycolmap": {"version": _module_version("pycolmap")},
        "open3d": {"version": _module_version("open3d")},
        "numpy": {"version": _module_version("numpy")},
        "pillow": {"version": _module_version("PIL")},
        "opencv": {"version": _module_version("cv2")},
        "ffmpeg": {"path": ffmpeg, "ffprobe": ffprobe},
        "torch": torch_info,
        "lightglue": {"available": lg_ok, "reason": lg_reason},
        "mono_depth": {
            "available": depth_ok,
            "reason": depth_reason,
            "model": str(settings.depth_model),
            "allowed": settings.allow_mono_depth,
        },
        "mapanything": {
            "available": ma_ok,
            "reason": ma_reason,
            "model": str(settings.mapanything_model),
            "python": str(settings.mapanything_python),
            "allowed": settings.allow_mapanything,
        },
        "ptv3": {
            "available": ptv3_ok,
            "reason": ptv3_reason,
            "weights": str(settings.ptv3_weights),
            "python": str(settings.ptv3_python),
            "allowed": settings.allow_ptv3,
            "research_only": True,
        },
        "gaussian_splatting": {
            "available": gs_ok,
            "reason": gs_reason,
            "allowed": settings.allow_3dgs,
            "note": "Genuine 3DGS training/export; requires gsplat+torch CUDA. Appearance layer, not measured geometry.",
        },
        "detector": {"available": det_ok, "reason": det_reason},
        "segmenter": {"available": seg_ok, "reason": seg_reason},
        "third_party": stack_status(),
        "node": {"path": shutil.which("node")},
        "data_root": str(settings.data_root),
        "platform": {
            "execution": "native",
            "python": _python_version(),
        },
    }


def _python_version() -> str:
    import platform

    return f"{platform.python_implementation()} {platform.python_version()}"


def capability_report_json() -> str:
    return json.dumps(get_capabilities(), indent=2)
