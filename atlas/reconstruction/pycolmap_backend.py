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
        # Sorted names, not a raw directory listing: COLMAP numbers images by the
        # order it reads them, and NTFS does not promise a stable order. Unsorted,
        # the same capture could register 17 cameras on one run and 2 on the next.
        image_names = sorted(p.name for p in image_dir.iterdir() if p.is_file())
        self._call(
            mod.extract_features, "extract_features",
            database_path=database_path, image_path=image_dir, image_names=image_names,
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
        # Mapping is not deterministic run to run: identical features and matches
        # registered 17 of 33 cameras on one run and 3 on the next, because the seed
        # pair and the order cameras are added changes how far growth gets before it
        # stops. Rather than hope for a good draw, map a few times and keep the widest
        # model. Attempts stop early once every camera is in.
        attempts = max(1, int(config.mapping_attempts))
        on_progress("sparse_sfm", 0.55, f"incremental mapping (up to {attempts} attempt(s))")
        self._check_cancel(cancel, "sparse_sfm")
        best_dir: Path | None = None
        best_images = -1
        last_error: Exception | None = None
        for attempt in range(1, attempts + 1):
            self._check_cancel(cancel, "sparse_sfm")
            options = mod.IncrementalPipelineOptions()
            _set(options, ba_use_gpu=bool(config.use_gpu))
            attempt_root = sparse_root / f"attempt{attempt}"
            attempt_root.mkdir(parents=True, exist_ok=True)
            try:
                mod.incremental_mapping(
                    database_path=database_path,
                    image_path=image_dir,
                    output_path=attempt_root,
                    options=options,
                )
            except TypeError:
                mod.incremental_mapping(database_path, image_dir, attempt_root)
            except Exception as exc:
                last_error = exc
                continue
            candidate = self._best_model_dir(attempt_root, 0)
            if candidate is None:
                continue
            registered = len(read_model(candidate).images)
            on_progress("sparse_sfm", 0.55 + 0.1 * attempt / attempts,
                        f"attempt {attempt}/{attempts}: {registered} of {n_images} cameras")
            if registered > best_images:
                best_dir, best_images = candidate, registered
            if best_images >= n_images:
                break
        if best_dir is None and last_error is not None:
            raise ReconstructionError("sparse_sfm", f"incremental mapping failed: {last_error}")

        model_dir = best_dir
        if model_dir is None:
            # A bare "no reconstruction" leaves the operator guessing. Measure what
            # the matcher actually had to work with and say it in the message.
            stats = _match_health(database_path)
            raise ReconstructionError("sparse_sfm", _explain_failure(stats, n_images))

        model = read_model(model_dir)
        if len(model.images) < 2:
            stats = _match_health(database_path)
            raise ReconstructionError(
                "sparse_sfm",
                f"only {len(model.images)} of {n_images} images registered - "
                + _explain_failure(stats, n_images, registered=len(model.images)),
            )

        on_progress("parse_model", 0.70, f"{len(model.images)} cameras, {len(model.points)} points")
        return {
            "engine": self.name,
            "colmap_version": f"pycolmap {self.version()}",
            "sparse_dir": str(model_dir),
            # Densification re-reads the frames at the exact resolution SfM used.
            "images_dir": str(image_dir),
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
    def _best_model_dir(sparse_root: Path, reconstructions: Any = None) -> Path | None:
        candidates = [p for p in sorted(sparse_root.iterdir()) if p.is_dir()] if sparse_root.exists() else []
        best: Path | None = None
        best_rank = (-1, -1.0)
        for candidate in candidates:
            try:
                model = read_model(candidate)
            except Exception:
                continue
            if not len(model.images):
                continue
            # Camera count alone is not enough: a run can register many cameras and
            # still collapse the geometry into a few millimetres, which looks like a
            # success and renders as a single dot. Prefer models whose points are
            # spread out relative to where the cameras stood.
            spread = _geometry_spread(model)
            rank = (1 if spread >= 1e-2 else 0, len(model.images))
            if rank > best_rank:
                best, best_rank = candidate, rank
        return best

    @staticmethod
    def _check_cancel(cancel: Any, stage: str) -> None:
        if cancel is not None and getattr(cancel, "is_set", lambda: False)():
            raise ReconstructionError(stage, "cancelled by user")

# ---------------------------------------------------------------- diagnostics


def _geometry_spread(model: Any) -> float:
    """Point-cloud diagonal divided by the spread of the camera centres.

    A healthy reconstruction spans a comparable order of magnitude; a collapsed one
    has points crammed into a dot while the cameras still moved metres apart.
    """
    import numpy as np

    if len(model.points) < 2 or not len(model.images):
        return 0.0
    points = np.asarray(model.points, dtype=np.float64)
    centres = np.array([im.center() for im in model.images.values()], dtype=np.float64)
    point_diagonal = float(np.linalg.norm(points.max(axis=0) - points.min(axis=0)))
    camera_spread = float(np.linalg.norm(centres.max(axis=0) - centres.min(axis=0)))
    if camera_spread <= 1e-9:
        return 0.0
    return point_diagonal / camera_spread


def _match_health(database_path: Path) -> dict[str, Any]:
    """Read the COLMAP database to see what matching actually produced.

    Returns raw counts only: how many keypoints each image got, how many image
    pairs were matched and how strong the strongest pairs were. Failure advice is
    derived from these numbers, never assumed.
    """
    import sqlite3

    stats: dict[str, Any] = {
        "keypoints": [],
        "pairs": 0,
        "pairs_weak": 0,
        "best_matches": 0,
        "usable": False,
    }
    if not database_path.exists():
        return stats
    try:
        conn = sqlite3.connect(str(database_path))
        try:
            # "rows" is a reserved word in newer SQLite, so it arrives as a tuple.
            for _image_id, rows in conn.execute("SELECT image_id, rows FROM keypoints"):
                stats["keypoints"].append(int(rows[0] if isinstance(rows, tuple) else rows or 0))
            for rows in conn.execute("SELECT rows FROM matches"):
                count = int(rows[0] if isinstance(rows, tuple) else rows or 0)
                stats["pairs"] += 1
                stats["best_matches"] = max(stats["best_matches"], count)
                if count < 15:
                    stats["pairs_weak"] += 1
            stats["usable"] = True
        finally:
            conn.close()
    except sqlite3.Error:
        # A partially written database is not worth failing a second time over.
        pass
    return stats


def _explain_failure(
    stats: dict[str, Any],
    n_images: int,
    registered: int = 0,
) -> str:
    """Turn matcher statistics into the most likely cause and a next step."""
    parts: list[str] = []
    if registered:
        parts.append(f"only {registered} of {n_images} images could be placed")
    else:
        parts.append(f"no camera could be placed for any of the {n_images} images")

    keypoints = [k for k in stats.get("keypoints", []) if k > 0]
    if keypoints:
        keypoints.sort()
        median = keypoints[len(keypoints) // 2]
        parts.append(
            f"SIFT found {sum(keypoints):,} keypoints across {len(keypoints)} images "
            f"(median {median:,}, lowest {keypoints[0]:,})"
        )
    elif stats.get("usable"):
        parts.append("no keypoints survived extraction")

    pairs = stats.get("pairs", 0)
    if pairs:
        parts.append(
            f"{pairs} image pair(s) matched, strongest {stats.get('best_matches', 0)} correspondences, "
            f"{stats.get('pairs_weak', 0)} pair(s) below 15"
        )

    median_best = stats.get("best_matches", 0)
    if keypoints and keypoints[len(keypoints) // 2] < 400:
        why = "the frames carry too little detail to track - they are blurred, over-exposed, or the subject is smooth and untextured"
    elif keypoints and median_best < 40:
        why = (
            "detail is plentiful but it does not repeat between frames - this is what smooth same-coloured "
            "surfaces look like (repeating panels, plain floor, a single object seen from unrelated angles)"
        )
    elif pairs and stats.get("pairs_weak", 0) == pairs:
        why = "no two views share enough of the same surface - the camera moved too far, or the images show different things"
    elif pairs == 0:
        why = "the views never matched at all, so they probably do not overlap"
    elif registered and registered < max(3, n_images // 2):
        why = "the matched geometry is inconsistent - a wide or sideways baseline with too few frames is the usual cause"
    else:
        why = "the views overlap too weakly to triangulate reliably"

    return "; ".join(parts) + ". Likely cause: " + why + "."
