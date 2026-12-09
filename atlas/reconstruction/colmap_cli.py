"""COLMAP command-line adapter.

Everything COLMAP-related lives here: process launching, argument building,
log streaming, progress estimation, cancellation, timeout handling and output
validation. The rest of ATLAS only sees the Reconstructor interface.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Iterator

from ..config import get_settings
from .base import ReconstructionConfig, ReconstructionError
from .parsing import read_model

# Sub-progress weights per stage (must sum to 1.0 across the sparse pipeline).
_STAGE_WEIGHTS = {
    "extract_features": 0.16,
    "match_features": 0.24,
    "sparse_sfm": 0.44,
}
_DENSE_WEIGHTS = {
    "undistort": 0.04,
    "dense_stereo": 0.10,
}


class ColmapProcessError(ReconstructionError):
    pass


class ColmapCliReconstructor:
    name = "colmap_cli"

    def __init__(self, binary: str | None = None, allow_gpu: bool | None = None):
        settings = get_settings()
        self.binary = binary or settings.colmap_binary
        self.allow_gpu = settings.allow_gpu if allow_gpu is None else allow_gpu
        self._version_cache: str | None = None
        self._cuda_cache: bool | None = None

    # ---------------------------------------------------------------- probing
    def _executable(self) -> str | None:
        found = shutil.which(self.binary)
        if found:
            return found
        p = Path(self.binary)
        if p.is_file() and os.access(p, os.X_OK):
            return str(p)
        return None

    def _run_capture(self, args: list[str], timeout: float = 30.0) -> tuple[int, str]:
        exe = self._executable()
        if exe is None:
            raise ColmapProcessError("probe", f"COLMAP executable not found: {self.binary}")
        try:
            proc = subprocess.run([exe, *args], capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise ColmapProcessError("probe", "COLMAP probe timed out")
        return proc.returncode, (proc.stdout or "") + (proc.stderr or "")

    def version(self) -> str | None:
        if self._version_cache is None:
            try:
                _, out = self._run_capture(["help"], timeout=30)
                first = out.splitlines()[0].strip() if out else ""
                self._version_cache = first or None
            except ColmapProcessError:
                self._version_cache = None
        return self._version_cache

    def has_cuda(self) -> bool:
        """COLMAP prints 'with CUDA' / 'without CUDA' in its banner."""
        if self._cuda_cache is None:
            banner = self.version() or ""
            if "with CUDA" in banner and "without CUDA" not in banner:
                self._cuda_cache = True
            elif "without CUDA" in banner:
                self._cuda_cache = False
            else:
                self._cuda_cache = False
        return self._cuda_cache

    def available(self) -> tuple[bool, str]:
        exe = self._executable()
        if exe is None:
            return False, f"COLMAP executable not found (ATLAS_COLMAP={self.binary!r})"
        code, out = self._run_capture(["help"], timeout=30)
        if code != 0 and "COLMAP" not in out:
            return False, f"COLMAP at {exe} did not respond to 'help'"
        return True, f"{exe} :: {self.version() or 'unknown version'}"

    def dense_supported(self) -> tuple[bool, str]:
        """PatchMatch stereo needs a CUDA build of COLMAP."""
        if not self.has_cuda():
            return False, (
                "COLMAP binary was built without CUDA: patch_match_stereo cannot run. "
                "ATLAS will use the sparse reconstruction as scene geometry."
            )
        return True, "COLMAP CUDA build detected"

    # -------------------------------------------------------------- execution
    def _stream(
        self,
        args: list[str],
        stage: str,
        on_progress: Any,
        cancel: Any,
        base: float,
        span: float,
        timeout_s: int,
        log_path: Path,
        expect_progress_lines: int = 60,
    ) -> None:
        exe = self._executable()
        if exe is None:
            raise ColmapProcessError(stage, f"COLMAP executable not found: {self.binary}")
        cmd = [exe, *args]
        env = dict(os.environ)
        env.setdefault("QT_QPA_PLATFORM", "offscreen")
        started = time.time()
        lines = 0
        tail: list[str] = []

        log_path.parent.mkdir(parents=True, exist_ok=True)
        with open(log_path, "a", encoding="utf-8") as log:
            log.write("$ " + " ".join(cmd) + "\n")
            log.flush()
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                    env=env,
                )
            except OSError as exc:
                raise ColmapProcessError(stage, f"failed to launch COLMAP: {exc}")

            assert proc.stdout is not None
            try:
                for line in self._iter_lines(proc, cancel, timeout_s, stage):
                    log.write(line + "\n")
                    tail.append(line)
                    if len(tail) > 40:
                        tail.pop(0)
                    lines += 1
                    if lines % 5 == 0:
                        frac = min(1.0, lines / max(1, expect_progress_lines))
                        on_progress(stage, base + span * 0.9 * frac, line.strip()[:200])
            finally:
                if proc.poll() is None:
                    proc.kill()
                rc = proc.wait()
            log.flush()

        if getattr(cancel, "is_set", lambda: False)() and rc != 0:
            raise ColmapProcessError(stage, "cancelled by user", "\n".join(tail[-10:]))
        if rc != 0:
            raise ColmapProcessError(stage, f"COLMAP stage failed (exit {rc})", "\n".join(tail[-20:]))
        elapsed = time.time() - started
        log.write(f"-- {stage} finished in {elapsed:.1f}s\n")
        on_progress(stage, base + span, f"{stage} complete in {elapsed:.1f}s")

    def _iter_lines(self, proc: subprocess.Popen, cancel: Any, timeout_s: int, stage: str) -> Iterator[str]:
        deadline = time.time() + timeout_s
        while True:
            if cancel is not None and getattr(cancel, "is_set", lambda: False)():
                proc.terminate()
                raise ColmapProcessError(stage, "cancelled by user")
            if time.time() > deadline:
                proc.kill()
                raise ColmapProcessError(stage, f"timeout after {timeout_s}s")
            line = proc.stdout.readline()  # type: ignore[union-attr]
            if line:
                yield line.rstrip("\n")
                continue
            if proc.poll() is not None:
                break
            time.sleep(0.05)

    # ------------------------------------------------------------- the pipeline
    def run(
        self,
        image_dir: Path,
        work_dir: Path,
        config: ReconstructionConfig,
        on_progress: Any,
        cancel: Any = None,
    ) -> dict[str, Any]:
        work_dir.mkdir(parents=True, exist_ok=True)
        database_path = work_dir / "database.db"
        sparse_root = work_dir / "sparse"
        sparse_root.mkdir(parents=True, exist_ok=True)
        dense_root = work_dir / "dense"
        logs = work_dir / "colmap.log"

        use_gpu = "1" if (config.use_gpu and self.has_cuda()) else "0"
        gpu_note = ""
        if config.use_gpu and not self.has_cuda():
            gpu_note = "GPU requested but COLMAP build has no CUDA; running on CPU."

        num_images = len([p for p in image_dir.iterdir() if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}])
        matcher = self._choose_matcher(config, num_images)

        on_progress("extract_features", 0.02, f"COLMAP {self.version() or ''} :: extracting SIFT from {num_images} images {gpu_note}".strip())
        self._stream(
            [
                "feature_extractor",
                "--database_path", str(database_path),
                "--image_path", str(image_dir),
                "--ImageReader.single_camera", "1" if config.single_camera else "0",
                "--ImageReader.camera_model", "OPENCV",
                "--SiftExtraction.use_gpu", use_gpu,
                "--SiftExtraction.max_image_size", str(config.max_image_size),
                "--SiftExtraction.max_num_features", str(config.max_num_features),
                "--SiftExtraction.num_threads", str(config.num_threads),
            ],
            "extract_features", on_progress, cancel, 0.0, _STAGE_WEIGHTS["extract_features"],
            config.timeout_s, logs,
        )

        on_progress("match_features", _STAGE_WEIGHTS["extract_features"], f"matcher={matcher}")
        if matcher == "exhaustive":
            match_args = [
                "exhaustive_matcher",
                "--database_path", str(database_path),
                "--SiftMatching.use_gpu", use_gpu,
                "--SiftMatching.num_threads", str(config.num_threads),
            ]
        else:
            match_args = [
                "sequential_matcher",
                "--database_path", str(database_path),
                "--SiftMatching.use_gpu", use_gpu,
                "--SiftMatching.num_threads", str(config.num_threads),
                "--SequentialMatching.overlap", "10",
                "--SequentialMatching.loop_detection", "0",
            ]
        self._stream(
            match_args,
            "match_features", on_progress, cancel,
            _STAGE_WEIGHTS["extract_features"], _STAGE_WEIGHTS["match_features"],
            config.timeout_s, logs,
        )

        on_progress("sparse_sfm", _STAGE_WEIGHTS["extract_features"] + _STAGE_WEIGHTS["match_features"], "incremental SfM + bundle adjustment")
        self._stream(
            [
                "mapper",
                "--database_path", str(database_path),
                "--image_path", str(image_dir),
                "--output_path", str(sparse_root),
                "--Mapper.num_threads", str(config.num_threads),
                "--Mapper.ba_global_function_tolerance", "1e-6",
            ],
            "sparse_sfm", on_progress, cancel,
            _STAGE_WEIGHTS["extract_features"] + _STAGE_WEIGHTS["match_features"],
            _STAGE_WEIGHTS["sparse_sfm"],
            config.timeout_s, logs, expect_progress_lines=120,
        )

        model_dir = self._largest_model(sparse_root)
        if model_dir is None:
            raise ColmapProcessError("sparse_sfm", "COLMAP produced no sparse model (mapper found no registrations)")
        model = read_model(model_dir)
        if len(model.images) < 2:
            raise ColmapProcessError(
                "sparse_sfm",
                f"only {len(model.images)} image(s) registered - not a usable reconstruction",
            )

        result: dict[str, Any] = {
            "engine": self.name,
            "colmap_version": self.version(),
            "sparse_dir": str(model_dir),
            "model": model,
            "matcher": matcher,
            "gpu_note": gpu_note,
            "dense_status": "skipped",
            "dense_reason": "dense reconstruction disabled by configuration",
            "dense_ply": None,
            "mesh_ply": None,
            "log_path": str(logs),
            "stages": ["extract_features", "match_features", "sparse_sfm"],
        }

        run_dense = config.run_dense
        if run_dense == "off":
            return result

        ok, reason = self.dense_supported()
        if not ok:
            result["dense_reason"] = reason
            if run_dense == "on":
                # Explicit request: surface the failure instead of silently downgrading.
                raise ColmapProcessError("dense_stereo", reason)
            return result

        try:
            self._dense(
                image_dir, model_dir, dense_root, config, on_progress, cancel, logs, result
            )
        except ColmapProcessError as exc:
            if config.run_dense == "on":
                raise
            result["dense_status"] = "failed"
            result["dense_reason"] = f"{exc}::{exc.tail[-600:]}"
        return result

    def _dense(
        self,
        image_dir: Path,
        model_dir: Path,
        dense_root: Path,
        config: ReconstructionConfig,
        on_progress: Any,
        cancel: Any,
        logs: Path,
        result: dict[str, Any],
    ) -> None:
        base = 0.84
        dense_root.mkdir(parents=True, exist_ok=True)
        on_progress("undistort", base, "preparing dense workspace")
        self._stream(
            [
                "image_undistorter",
                "--image_path", str(image_dir),
                "--input_path", str(model_dir),
                "--output_path", str(dense_root),
                "--output_type", "COLMAP",
                "--max_image_size", str(config.dense_max_image_size),
            ],
            "undistort", on_progress, cancel, base, _DENSE_WEIGHTS["undistort"], config.timeout_s, logs,
        )

        on_progress("dense_stereo", base + _DENSE_WEIGHTS["undistort"], "PatchMatch stereo (CUDA)")
        self._stream(
            [
                "patch_match_stereo",
                "--workspace_path", str(dense_root),
                "--workspace_format", "COLMAP",
                "--PatchMatchStereo.geom_consistency", "true" if config.geometric_consistency else "false",
                "--PatchMatchStereo.max_image_size", str(config.dense_max_image_size),
            ],
            "dense_stereo", on_progress, cancel,
            base + _DENSE_WEIGHTS["undistort"], _DENSE_WEIGHTS["dense_stereo"],
            config.timeout_s, logs, expect_progress_lines=200,
        )

        fused = dense_root / "fused.ply"
        on_progress("dense_fuse", 0.94, "fusing depth maps into a point cloud")
        self._stream(
            [
                "stereo_fusion",
                "--workspace_path", str(dense_root),
                "--workspace_format", "COLMAP",
                "--input_type", "geometric",
                "--output_path", str(fused),
            ],
            "dense_fuse", on_progress, cancel, 0.94, 0.04, config.timeout_s, logs,
        )
        if not fused.exists() or fused.stat().st_size == 0:
            raise ColmapProcessError("dense_fuse", "stereo_fusion produced no fused.ply")
        result["dense_ply"] = str(fused)
        result["dense_status"] = "ok"
        result["dense_reason"] = ""
        result["stages"].append("dense")

        if config.mesh:
            mesh_path = dense_root / "meshed-poisson.ply"
            try:
                on_progress("mesh", 0.98, "Poisson surface reconstruction")
                self._stream(
                    ["poisson_mesher", "--input_path", str(fused), "--output_path", str(mesh_path)],
                    "mesh", on_progress, cancel, 0.98, 0.01, config.timeout_s, logs,
                )
                if mesh_path.exists() and mesh_path.stat().st_size > 0:
                    result["mesh_ply"] = str(mesh_path)
                    result["stages"].append("mesh")
            except ColmapProcessError as exc:
                result["mesh_error"] = str(exc)

    @staticmethod
    def _choose_matcher(config: ReconstructionConfig, num_images: int) -> str:
        if config.matcher in ("exhaustive", "sequential"):
            return config.matcher
        return "exhaustive" if num_images <= config.exhaustive_limit else "sequential"

    @staticmethod
    def _largest_model(sparse_root: Path) -> Path | None:
        candidates = [p for p in sparse_root.iterdir() if p.is_dir() and (p / "images.bin").exists()]
        if not candidates:
            return None
        return max(candidates, key=lambda p: (p / "images.bin").stat().st_size)

    # ------------------------------------------------------------- diagnostics
    def read_database_stats(self, database_path: Path) -> dict[str, Any]:
        """Feature/match counts straight from the COLMAP SQLite database."""
        import sqlite3

        stats: dict[str, Any] = {}
        if not database_path.exists():
            return stats
        try:
            conn = sqlite3.connect(f"file:{database_path}?mode=ro", uri=True)
            try:
                stats["images"] = conn.execute("SELECT COUNT(*) FROM images").fetchone()[0]
                stats["keypoints"] = conn.execute("SELECT COUNT(*) FROM keypoints").fetchone()[0]
                stats["matches_total"] = conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0]
                stats["verified_pairs"] = conn.execute(
                    "SELECT COUNT(*) FROM two_view_geometries WHERE rows > 0"
                ).fetchone()[0]
                stats["verified_inliers"] = conn.execute(
                    "SELECT COALESCE(SUM(rows), 0) FROM two_view_geometries"
                ).fetchone()[0]
            finally:
                conn.close()
        except Exception as exc:  # pragma: no cover
            stats["error"] = f"{type(exc).__name__}: {exc}"
        return stats


def terminate_background(proc: subprocess.Popen | None) -> None:
    if proc is not None and proc.poll() is None:
        proc.terminate()
