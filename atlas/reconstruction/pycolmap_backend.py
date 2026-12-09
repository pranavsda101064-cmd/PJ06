"""pycolmap adapter - the in-process alternative to the COLMAP CLI.

API drift between pycolmap releases is handled explicitly: options are set through
attribute probes, and each stage checks that the function it needs actually
exists. Verified against pycolmap 4.2.1; older 0.6-era signatures are detected
rather than assumed.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .base import ReconstructionConfig, ReconstructionError
from .parsing import read_model


def _set(obj: Any, **values: Any) -> None:
    """Set the attributes an options object actually has; ignore the rest."""
    for key, value in values.items():
        try:
            setattr(obj, key, value)
        except (AttributeError, TypeError):
            # Option removed or renamed in this pycolmap release.
            continue


def _device(mod: Any, want_gpu: bool) -> Any:
    device = getattr(mod, "Device", None)
    if device is None:
        return None
    if want_gpu:
        return getattr(device, "auto", None)
    return getattr(device, "cpu", None) or getattr(device, "CPU", None)


class PycolmapReconstructor:
    name = "pycolmap"

    def __init__(self) -> None:
        self._module: Any = None
        self._import_error: str | None = None

    def _pycolmap(self) -> Any:
        if self._module is None and self._import_error is None:
            try:
                import pycolmap  # type: ignore

                self._module = pycolmap
            except Exception as exc:  # pragma: no cover
                self._import_error = f"{type(exc).__name__}: {exc}"
        return self._module

    def version(self) -> str | None:
        mod = self._pycolmap()
        return getattr(mod, "__version__", None) if mod is not None else None

    def available(self) -> tuple[bool, str]:
        mod = self._pycolmap()
        if mod is None:
            return False, f"pycolmap not importable ({self._import_error})"
        needed = ["extract_features", "incremental_mapping"]
        missing = [n for n in needed if not hasattr(mod, n)]
        if missing:
            return False, f"pycolmap {self.version()} lacks {', '.join(missing)}"
        return True, f"pycolmap {self.version()}"

    # ------------------------------------------------------------------ run
    def run(
        self,
        image_dir: Path,
        work_dir: Path,
        config: ReconstructionConfig,
        on_progress: Any,
        cancel: Any = None,
    ) -> dict[str, Any]:
        mod = self._pycolmap()
        if mod is None:
            raise ReconstructionError("setup", f"pycolmap unavailable: {self._import_error}")

        work_dir.mkdir(parents=True, exist_ok=True)
        database_path = work_dir / "database.db"
        if database_path.exists():
            database_path.unlink()  # stale features must never be reused silently
        sparse_root = work_dir / "sparse"
        sparse_root.mkdir(parents=True, exist_ok=True)

        device = _device(mod, bool(config.use_gpu))

        # ---- features
        on_progress("extract_features", 0.05, "pycolmap SIFT extraction")
        reader = mod.ImageReaderOptions()
        _set(reader, camera_model="SIMPLE_RADIAL")
        extract = mod.FeatureExtractionOptions()
        _set(extract, max_image_size=config.max_image_size, num_threads=config.num_threads,
             use_gpu=bool(config.use_gpu))
        sift = getattr(extract, "sift", None)
        if sift is not None:
            _set(sift, max_num_features=config.max_num_features)
        else:  # very old releases keep SIFT options flat
            _set(extract, max_num_features=config.max_num_features)
        self._call(
            mod.extract_features, "extract_features",
            database_path=database_path, image_path=image_dir,
            reader_options=reader, extraction_options=extract, device=device,
        )
        self._check_cancel(cancel, "extract_features")

        # ---- matching
        n_images = len([p for p in image_dir.iterdir() if p.is_file()])
        matcher = "exhaustive" if n_images <= config.exhaustive_limit else "sequential"
        on_progress("match_features", 0.30, f"pycolmap {matcher} matching ({n_images} images)")
        matching = mod.FeatureMatchingOptions()
        _set(matching, use_gpu=bool(config.use_gpu), num_threads=config.num_threads,
             skip_geometric_verification=False)
        if matcher == "exhaustive":
            fn = getattr(mod, "match_exhaustive", None)
        else:
            fn = getattr(mod, "match_sequential", None)
        if fn is None:
            raise ReconstructionError("match_features", f"pycolmap has no {matcher} matcher")
        self._call(fn, "match_features", database_path=database_path,
                   matching_options=matching, device=device)
        self._check_cancel(cancel, "match_features")

        # ---- incremental mapping
        on_progress("sparse_sfm", 0.55, "pycolmap incremental mapping")
        mapper_options = mod.IncrementalPipelineOptions()
        _set(mapper_options, ba_use_gpu=bool(config.use_gpu))
        self._check_cancel(cancel, "sparse_sfm")
        try:
            reconstructions = mod.incremental_mapping(
                database_path=database_path,
                image_path=image_dir,
                output_path=sparse_root,
                options=mapper_options,
            )
        except TypeError:
            reconstructions = mod.incremental_mapping(database_path, image_dir, sparse_root)
        except Exception as exc:
            raise ReconstructionError("sparse_sfm", f"incremental mapping failed: {exc}")

        model_dir = self._best_model_dir(sparse_root, reconstructions)
        if model_dir is None:
            raise ReconstructionError(
                "sparse_sfm",
                "COLMAP produced no usable reconstruction - the views likely lack overlap or texture",
            )

        model = read_model(model_dir)
        if len(model.images) < 2:
            raise ReconstructionError("sparse_sfm", f"only {len(model.images)} images registered")

        on_progress("parse_model", 0.70, f"{len(model.images)} cameras, {len(model.points)} points")
        return {
            "engine": self.name,
            "colmap_version": f"pycolmap {self.version()}",
            "sparse_dir": str(model_dir),
            "model": model,
            "matcher": matcher,
            "gpu_note": "" if config.use_gpu else "CPU execution",
            "dense_status": "skipped",
            "dense_reason": "the pycolmap adapter does not run PatchMatch stereo; COLMAP CLI with a CUDA build is required for dense MVS",
            "dense_ply": None,
            "mesh_ply": None,
            "stages": ["extract_features", f"{matcher}_matcher", "sparse_sfm"],
        }

    # -------------------------------------------------------------- helpers
    def _call(self, fn: Any, stage: str, **kwargs: Any) -> Any:
        """Call fn, dropping keyword arguments this pycolmap release does not take."""
        import inspect

        try:
            allowed = set(inspect.signature(fn).parameters)
        except (TypeError, ValueError):
            allowed = None
        if allowed is not None:
            kwargs = {k: v for k, v in kwargs.items() if k in allowed or v is None}
        try:
            return fn(**kwargs)
        except TypeError as exc:
            raise ReconstructionError(stage, f"pycolmap call signature mismatch: {exc}")
        except Exception as exc:
            raise ReconstructionError(stage, f"{type(exc).__name__}: {exc}")

    @staticmethod
    def _best_model_dir(sparse_root: Path, reconstructions: Any) -> Path | None:
        candidates = [p for p in sorted(sparse_root.iterdir()) if p.is_dir()] if sparse_root.exists() else []
        best: Path | None = None
        best_count = -1
        for candidate in candidates:
            try:
                model = read_model(candidate)
            except Exception:
                continue
            count = len(model.images)
            if count > best_count:
                best, best_count = candidate, count
        return best

    @staticmethod
    def _check_cancel(cancel: Any, stage: str) -> None:
        if cancel is not None and getattr(cancel, "is_set", lambda: False)():
            raise ReconstructionError(stage, "cancelled by user")
