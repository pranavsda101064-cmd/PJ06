"""ALIKED + LightGlue learned matcher.

This is a *plugin*, not a replacement for the SfM engine. COLMAP still performs
mapping and bundle adjustment; only the local features and the tentative
correspondences are produced here.

Why it exists: on low-texture indoor captures SIFT matching can register a
different number of cameras on every run (17 of 33 one time, 2 the next). ALIKED
features plus LightGlue's learned assignment are far more repeatable on those
surfaces, so the mapper gets a stable correspondence graph to work from.

Honesty rules:
* ALIKED/LightGlue weights are fetched once into the local torch cache on first
  use; the package does not bundle them, so a cold run needs network access
* if torch/kornia (or the official `lightglue` package) is absent the adapter
  says so, and an explicit ``matcher="lightglue"`` request fails instead of
  silently falling back to SIFT
* keypoints are written in the *original* image coordinate system, because the
  camera intrinsics in the database describe the original resolution
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from .base import ReconstructionConfig, ReconstructionError

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}


def lightglue_available() -> tuple[bool, str]:
    """Probe the actual imports. Never assume an optional dependency is there."""
    try:
        import torch  # noqa: F401
    except Exception as exc:  # pragma: no cover - import guard
        return False, f"torch not importable: {type(exc).__name__}: {exc}"
    try:
        import kornia  # type: ignore

        if hasattr(kornia.feature, "ALIKED") and (
            hasattr(kornia.feature, "LightGlue") or hasattr(kornia.feature, "LightGlueMatcher")
        ):
            return True, f"kornia {getattr(kornia, '__version__', 'unknown')} (ALIKED + LightGlue)"
    except Exception:
        pass
    try:
        import lightglue  # type: ignore

        if hasattr(lightglue, "LightGlue") and hasattr(lightglue, "ALIKED"):
            return True, f"lightglue {getattr(lightglue, '__version__', 'unknown')} (ALIKED + LightGlue)"
    except Exception:
        pass
    return False, "neither kornia[feature] nor the lightglue package provides ALIKED + LightGlue"


def plan_pairs(names: list[str], config: ReconstructionConfig) -> list[tuple[int, int]]:
    """Exhaustive below the limit, otherwise a sequential window with overlap."""
    n = len(names)
    if n <= config.exhaustive_limit:
        return [(i, j) for i in range(n) for j in range(i + 1, n)]
    overlap = max(1, int(config.lightglue_overlap))
    pairs: list[tuple[int, int]] = []
    for i in range(n):
        for j in range(i + 1, min(n, i + 1 + overlap)):
            pairs.append((i, j))
    return pairs


class LightGlueMatcher:
    name = "lightglue_aliked"

    def __init__(self, device: str | None = None):
        self.device = device
        self._backend: Any = None
        self._backend_name = ""
        self._error: str | None = None

    # ---------------------------------------------------------------- probing
    def available(self) -> tuple[bool, str]:
        return lightglue_available()

    # -------------------------------------------------------------- execution
    def match(
        self,
        database_path: Path,
        image_dir: Path,
        image_names: list[str],
        config: ReconstructionConfig,
        on_progress: Any,
        cancel: Any = None,
        base: float = 0.0,
        span: float = 1.0,
    ) -> dict[str, Any]:
        ok, reason = self.available()
        if not ok:
            raise ReconstructionError("match_features", reason)
        names = [n for n in image_names if Path(n).suffix.lower() in IMAGE_SUFFIXES]
        names.sort()
        if len(names) < 2:
            raise ReconstructionError("match_features", "LightGlue needs at least 2 images")

        torch, extractor, matcher, backend = self._load(config)
        device = self._resolve_device(torch)

        keypoints: list[np.ndarray] = []
        keypoint_tensors: list[Any] = []
        descriptors: list[Any] = []
        sizes: list[tuple[int, int]] = []
        for idx, name in enumerate(names):
            self._check_cancel(cancel)
            path = image_dir / name
            if not path.exists():
                raise ReconstructionError("match_features", f"image missing: {path}")
            tensor, orig_wh, resized_wh = self._load_tensor(path, config.max_image_size, device)
            with torch.no_grad():
                feats = self._extract(extractor, tensor, backend)
            kp_batch = feats["keypoints"]
            desc = feats["descriptors"]
            kp = self._to_numpy(kp_batch[0])
            # ALIKED ran on a resized image. COLMAP intrinsics describe the
            # original, so translate keypoints back before writing them.
            if orig_wh != resized_wh:
                sx = orig_wh[0] / resized_wh[0]
                sy = orig_wh[1] / resized_wh[1]
                kp = kp * np.array([sx, sy], dtype=np.float32)
                kp_batch = kp_batch.clone()
                kp_batch[0, :, 0] *= sx
                kp_batch[0, :, 1] *= sy
            keypoints.append(kp.astype(np.float32))
            keypoint_tensors.append(kp_batch)
            descriptors.append(desc)
            sizes.append((int(orig_wh[0]), int(orig_wh[1])))
            if on_progress:
                on_progress("match_features", base + span * 0.5 * (idx + 1) / len(names),
                            f"ALIKED features {idx + 1}/{len(names)}")

        pairs = plan_pairs(names, config)
        matches_by_pair: dict[tuple[int, int], np.ndarray] = {}
        total_matches = 0
        for step, (i, j) in enumerate(pairs):
            self._check_cancel(cancel)
            with torch.no_grad():
                matches, scores = self._match_pair(
                    matcher,
                    keypoint_tensors[i], descriptors[i], sizes[i],
                    keypoint_tensors[j], descriptors[j], sizes[j],
                    backend,
                )
            matches = self._to_numpy(matches).reshape(-1, 2).astype(np.int64)
            if len(matches) == 0:
                continue
            if scores is not None:
                scores = self._to_numpy(scores).reshape(-1)
                if len(scores) == len(matches):
                    keep = scores >= float(config.lightglue_min_confidence)
                    matches = matches[keep]
            if len(matches) < 2:
                continue
            # Never let an index escape the keypoint array.
            valid = (
                (matches[:, 0] >= 0) & (matches[:, 0] < len(keypoints[i]))
                & (matches[:, 1] >= 0) & (matches[:, 1] < len(keypoints[j]))
            )
            matches = matches[valid]
            if len(matches) < 2:
                continue
            matches_by_pair[(i, j)] = matches
            total_matches += len(matches)
            if on_progress and step % 5 == 0:
                on_progress("match_features", base + span * (0.5 + 0.5 * (step + 1) / max(1, len(pairs))),
                            f"LightGlue pair {step + 1}/{len(pairs)}: {len(matches)} matches")

        if not matches_by_pair:
            raise ReconstructionError(
                "match_features",
                "LightGlue produced no usable correspondences between any image pair",
            )

        written = self._write_database(database_path, names, keypoints, matches_by_pair)
        if on_progress:
            on_progress("match_features", base + span,
                        f"LightGlue: {written['pairs']} pairs, {written['matches']:,} matches ({backend})")
        return {
            "backend": backend,
            "images": len(names),
            "pairs": written["pairs"],
            "matches": written["matches"],
            "keypoints": int(sum(len(k) for k in keypoints)),
        }

    # --------------------------------------------------------------- loading
    def _load(self, config: ReconstructionConfig) -> tuple[Any, Any, Any, str]:
        if self._backend is not None:
            return (*self._backend, self._backend_name)
        if self._error:
            raise ReconstructionError("match_features", self._error)
        try:
            import torch
            from lightglue import ALIKED, LightGlue  # type: ignore

            ext = ALIKED(max_num_keypoints=int(config.lightglue_max_keypoints)).eval()
            mat = LightGlue(features="aliked").eval()
            backend = "lightglue"
        except Exception:
            try:
                import torch
                from kornia.feature import ALIKED  # type: ignore

                try:
                    from kornia.feature import LightGlue as KorniaLightGlue  # type: ignore
                except Exception:
                    from kornia.feature import LightGlueMatcher as KorniaLightGlue  # type: ignore

                ext = ALIKED.from_pretrained(
                    "aliked-n16", max_num_keypoints=int(config.lightglue_max_keypoints)
                ).eval()
                mat = KorniaLightGlue(features="aliked").eval()
                backend = "kornia"
            except Exception as exc:  # pragma: no cover - import guard
                self._error = f"failed to load ALIKED/LightGlue: {type(exc).__name__}: {exc}"
                raise ReconstructionError("match_features", self._error)
        try:
            device = self._resolve_device(torch)
            ext = ext.to(device)
            mat = mat.to(device)
        except Exception:
            pass
        self._backend = (torch, ext, mat)
        self._backend_name = backend
        return torch, ext, mat, backend

    def _resolve_device(self, torch: Any) -> Any:
        if self.device:
            return torch.device(self.device)
        return torch.device("cuda" if torch.cuda.is_available() else "cpu")

    def _load_tensor(self, path: Path, max_side: int, device: Any) -> tuple[Any, tuple[int, int], tuple[int, int]]:
        from PIL import Image

        image = Image.open(path).convert("RGB")
        orig_wh = image.size
        w, h = image.size
        scale = min(1.0, float(max_side) / max(w, h))
        new_w = max(2, int(round(w * scale)))
        new_h = max(2, int(round(h * scale)))
        if (new_w, new_h) != (w, h):
            image = image.resize((new_w, new_h), Image.BILINEAR)
        import torch

        arr = np.asarray(image, dtype=np.float32) / 255.0
        tensor = torch.from_numpy(arr).permute(2, 0, 1).unsqueeze(0).to(device)
        return tensor, orig_wh, image.size

    def _extract(self, extractor: Any, tensor: Any, backend: str) -> dict[str, Any]:
        out = extractor.extract(tensor) if hasattr(extractor, "extract") else extractor(tensor)
        if isinstance(out, dict):
            if "keypoints" not in out or "descriptors" not in out:
                raise ReconstructionError("match_features", "ALIKED output lacks keypoints/descriptors")
            return out
        # kornia returns a list with one ALIKEDFeatures object (or a (kp, desc)
        # tuple on older versions); normalise both to a batch-first dict.
        if isinstance(out, (list, tuple)) and len(out) >= 1:
            first = out[0]
            keypoints = getattr(first, "keypoints", None)
            descriptors = getattr(first, "descriptors", None)
            if keypoints is None and len(out) >= 2 and hasattr(out[1], "shape"):
                keypoints, descriptors = out[0], out[1]
            if keypoints is not None and descriptors is not None:
                return {
                    "keypoints": keypoints.unsqueeze(0) if keypoints.ndim == 2 else keypoints,
                    "descriptors": descriptors.unsqueeze(0) if descriptors.ndim == 2 else descriptors,
                    "scores": getattr(first, "keypoint_scores", None),
                }
        raise ReconstructionError("match_features", f"unexpected ALIKED output type {type(out)!r}")

    def _match_pair(
        self, matcher: Any, kp0: Any, desc0: Any, size0: tuple[int, int],
        kp1: Any, desc1: Any, size1: tuple[int, int], backend: str,
    ) -> tuple[Any, Any]:
        # Different providers expose different shapes: official LightGlue returns
        # ``matches0`` (index per keypoint, -1 when unmatchable), kornia's matcher
        # returns a distance/match tuple. Normalise all of them to Nx2 indices.
        try:
            img_size0 = kp0.new_tensor([list(size0)])
            img_size1 = kp1.new_tensor([list(size1)])
        except Exception:  # numpy fallback for tests / non-torch providers
            img_size0 = np.asarray([list(size0)], dtype=np.float32)
            img_size1 = np.asarray([list(size1)], dtype=np.float32)
        attempts = (
            lambda: matcher({
                "image0": {"keypoints": kp0, "descriptors": desc0, "image_size": img_size0},
                "image1": {"keypoints": kp1, "descriptors": desc1, "image_size": img_size1},
            }),
            lambda: matcher({"image0": desc0, "image1": desc1}),
            lambda: matcher({"image0": {"descriptors": desc0}, "image1": {"descriptors": desc1}}),
            lambda: matcher(
                {"keypoints": kp0, "descriptors": desc0},
                {"keypoints": kp1, "descriptors": desc1},
            ),
            lambda: matcher(desc0, desc1),
        )
        last_error: Exception | None = None
        for attempt in attempts:
            try:
                out = attempt()
            except Exception as exc:
                last_error = exc
                continue
            normalised = self._normalise(out)
            if normalised is not None:
                return normalised
        detail = f": {type(last_error).__name__}: {last_error}" if last_error else ""
        raise ReconstructionError("match_features", f"LightGlue returned no usable match tensor{detail}")

    def _normalise(self, out: Any) -> tuple[Any, Any] | None:
        if isinstance(out, tuple) and len(out) >= 2:
            first, second = out[0], out[1]
            if self._looks_like_matches(first) and not self._looks_like_matches(second):
                return first, second
            if self._looks_like_matches(second):
                # e.g. kornia's (distances, matches); distances are not confidences.
                return second, None
            return second, None
        if not isinstance(out, dict):
            return None
        matches = out.get("matches")
        if matches is not None:
            scores = out.get("scores")
            if scores is None:
                scores = out.get("matching_scores0")
            return self._first_batch(matches), self._first_batch(scores)
        matches0 = out.get("matches0")
        if matches0 is not None:
            m0 = self._to_numpy(matches0).reshape(-1)
            valid = np.flatnonzero(m0 >= 0)
            if len(valid) == 0:
                return np.zeros((0, 2), dtype=np.int64), None
            pairs = np.stack([valid, m0[valid].astype(np.int64)], axis=1)
            scores = out.get("matching_scores0")
            if scores is not None:
                scores = self._to_numpy(scores).reshape(-1)[valid]
            return pairs, scores
        return None

    @staticmethod
    def _first_batch(value: Any) -> Any:
        """kornia returns per-image lists for matches/scores; take the batch of one."""
        if isinstance(value, (list, tuple)):
            return value[0] if value else None
        return value

    @staticmethod
    def _looks_like_matches(value: Any) -> bool:
        shape = getattr(value, "shape", None)
        return bool(shape is not None and len(shape) >= 2 and int(shape[-1]) == 2)

    # ------------------------------------------------------------ database io
    def _write_database(
        self,
        database_path: Path,
        names: list[str],
        keypoints: list[np.ndarray],
        matches_by_pair: dict[tuple[int, int], np.ndarray],
    ) -> dict[str, int]:
        try:
            import pycolmap  # type: ignore
        except Exception as exc:  # pragma: no cover - import guard
            raise ReconstructionError("match_features", f"pycolmap is required to write the COLMAP database: {exc}")

        image_ids = _image_ids(database_path, names)
        db = pycolmap.Database.open(str(database_path))
        try:
            try:
                db.clear_matches()
                db.clear_two_view_geometries()
                db.clear_descriptors()
                db.clear_keypoints()
            except Exception:
                pass
            for idx, name in enumerate(names):
                db.write_keypoints(int(image_ids[name]), keypoints[idx].astype(np.float32))
            written = 0
            for (i, j), matches in matches_by_pair.items():
                a, b = image_ids[names[i]], image_ids[names[j]]
                m = matches.astype(np.uint32)
                if a <= b:
                    db.write_matches(int(a), int(b), m)
                else:
                    db.write_matches(int(b), int(a), m[:, ::-1].copy())
                written += len(m)
        finally:
            try:
                db.close()
            except Exception:
                pass
        return {"pairs": len(matches_by_pair), "matches": written}

    @staticmethod
    def _to_numpy(value: Any) -> np.ndarray:
        if value is None:
            return np.zeros((0,), dtype=np.float32)
        if isinstance(value, np.ndarray):
            return value
        try:
            return value.detach().cpu().numpy()
        except AttributeError:
            return np.asarray(value)

    @staticmethod
    def _check_cancel(cancel: Any) -> None:
        if cancel is not None and getattr(cancel, "is_set", lambda: False)():
            raise ReconstructionError("match_features", "cancelled by user")


def _image_ids(database_path: Path, names: list[str]) -> dict[str, int]:
    import sqlite3

    conn = sqlite3.connect(f"file:{database_path}?mode=ro", uri=True)
    try:
        rows = conn.execute("SELECT image_id, name FROM images").fetchall()
    finally:
        conn.close()
    mapping = {str(name): int(image_id) for image_id, name in rows}
    missing = [n for n in names if n not in mapping]
    if missing:
        raise ReconstructionError(
            "match_features",
            f"database has no image rows for {len(missing)} image(s); run feature_extractor first",
        )
    return mapping
