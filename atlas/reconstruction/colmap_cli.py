"""COLMAP command-line adapter.

Everything COLMAP-related lives here: process launching, argument building,
log streaming, progress estimation, cancellation, timeout handling and output
validation. The rest of ATLAS only sees the Reconstructor interface.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any, Iterator

from ..config import get_settings
from . import discovery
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

def estimate_focal_hint(image_dir: Path) -> tuple[float, float, float] | None:
    """A defensible starting focal length from EXIF or the widest image in the set.

    COLMAP initialises an unknown camera with the EXIF focal length when it can
    find one. Screenshots, phone frames stripped of EXIF and synthetic renders
    carry none, so it falls back to a guess and then lets bundle adjustment move
    fx and fy independently. On low-parallax captures that freedom is unconstrained
    and the solve drifts to absurd aspect ratios (fx=12321 / fy=158 has been seen),
    which makes undistortion emit degenerate images and PatchMatch fuse nothing.
    Pinning the aspect ratio to 1 and giving a sane starting focal keeps the
    problem well posed.
    """
    from PIL import Image

    best: tuple[int, int] | None = None
    exif_focal: float | None = None
    try:
        for path in sorted(image_dir.iterdir()):
            if path.suffix.lower() not in {'.jpg', '.jpeg', '.png', '.webp', '.bmp'}:
                continue
            with Image.open(path) as handle:
                width, height = handle.size
                if exif_focal is None:
                    try:
                        exif = handle.getexif()
                        # 41989 = FocalLengthIn35mmFilm
                        f35 = exif.get(41989)
                        if f35 and float(f35) > 0:
                            exif_focal = (float(f35) / 36.0) * max(width, height)
                    except Exception:
                        pass
            if best is None or width * height > best[0] * best[1]:
                best = (width, height)
            if len([p for p in image_dir.iterdir() if p.suffix.lower() in {'.jpg', '.png'}]) > 64:
                break
    except Exception:
        return None
    if best is None:
        return None
    width, height = best
    # Use EXIF 35mm-equiv focal if present; else 1.2 * max(w, h) (~44 deg HFOV).
    focal = exif_focal if (exif_focal and 0.3 * max(width, height) <= exif_focal <= 4.0 * max(width, height)) else (1.2 * max(width, height))
    return focal, width / 2.0, height / 2.0


class ColmapCliReconstructor:
    name = "colmap_cli"

    def __init__(self, binary: str | None = None, allow_gpu: bool | None = None,
                 dense_binary: str | None = None):
        settings = get_settings()
        self.binary = binary or settings.colmap_binary
        self.dense_binary = dense_binary if dense_binary is not None else settings.colmap_dense_binary
        self.allow_gpu = settings.allow_gpu if allow_gpu is None else allow_gpu
        self._probe: discovery.ColmapProbe | None = None
        self._dense_probe: discovery.ColmapProbe | None = None
        self._probed = False

    # ---------------------------------------------------------------- probing
    def _discover(self) -> discovery.ColmapProbe:
        if not self._probed:
            settings = get_settings()
            if self.binary and self.binary != settings.colmap_binary:
                explicit = discovery.probe_colmap(self.binary)
                self._probe = explicit if explicit.error is None else discovery.discover_colmap(settings)
            else:
                self._probe = discovery.discover_colmap(settings, prefer_cuda=True)
            if self._probe is None:
                self._probe = discovery.probe_colmap(self.binary)
            if self.dense_binary:
                explicit_dense = discovery.probe_colmap(self.dense_binary)
                self._dense_probe = explicit_dense if explicit_dense.cuda else None
            else:
                self._dense_probe = discovery.discover_dense_colmap(settings)
            if self._dense_probe is None and self._probe.cuda:
                self._dense_probe = self._probe
            self._probed = True
        return self._probe

    def _executable(self) -> str | None:
        probe = self._discover()
        return None if probe.error else probe.path

    def _dense_executable(self) -> str | None:
        self._discover()
        return self._dense_probe.path if self._dense_probe is not None else None

    def _run_capture(self, args: list[str], timeout: float = 30.0,
                     exe: str | None = None) -> tuple[int, str]:
        executable = exe or self._executable()
        if executable is None:
            raise ColmapProcessError("probe", f"COLMAP executable not found: {self.binary}")
        env = dict(os.environ)
        env.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            proc = subprocess.run([executable, *args], capture_output=True, text=True,
                                  timeout=timeout, env=env)
        except subprocess.TimeoutExpired:
            raise ColmapProcessError("probe", "COLMAP probe timed out")
        return proc.returncode, (proc.stdout or "") + (proc.stderr or "")

    def version(self) -> str | None:
        return self._discover().version

    def has_cuda(self) -> bool:
        """True only when the binary's own banner says it was built with CUDA."""
        return self._discover().cuda

    def _modern_options(self) -> bool:
        """COLMAP 4 moved extraction/matching switches out of the Sift* groups."""
        version = self.version() or ""
        parts = version.split()
        if len(parts) >= 2:
            try:
                return int(parts[1].split(".")[0]) >= 4
            except (IndexError, ValueError):
                pass
        return True

    def available(self) -> tuple[bool, str]:
        probe = self._discover()
        if probe.error or probe.path is None:
            return False, f"COLMAP executable not found ({probe.error or self.binary!r})"
        return True, f"{probe.path} :: {probe.version or 'unknown version'}"

    def dense_supported(self) -> tuple[bool, str]:
        """PatchMatch stereo needs a CUDA build of COLMAP."""
        probe = self._dense_executable()
        if probe is None:
            if self.has_cuda():
                return True, "COLMAP CUDA build detected"
            return False, (
                "COLMAP binary was built without CUDA: patch_match_stereo cannot run. "
                "ATLAS will use the sparse reconstruction as scene geometry. "
                "Set ATLAS_COLMAP_DENSE or drop a CUDA build next to the interpreter."
            )
        return True, f"COLMAP CUDA build detected at {probe}"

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
        exe: str | None = None,
    ) -> None:
        executable = exe or self._executable()
        if executable is None:
            raise ColmapProcessError(stage, f"COLMAP executable not found: {self.binary}")
        cmd = [executable, *args]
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
            elapsed = time.time() - started
            log.write(f"-- {stage} finished in {elapsed:.1f}s\n")

        if getattr(cancel, "is_set", lambda: False)() and rc != 0:
            raise ColmapProcessError(stage, "cancelled by user", "\n".join(tail[-10:]))
        if rc != 0:
            raise ColmapProcessError(stage, f"COLMAP stage failed (exit {rc})", "\n".join(tail[-20:]))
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
        modern = self._modern_options()
        extraction_group = "FeatureExtraction" if modern else "SiftExtraction"
        matching_group = "FeatureMatching" if modern else "SiftMatching"
        gpu_note = ""
        if config.use_gpu and not self.has_cuda():
            gpu_note = "GPU requested but COLMAP build has no CUDA; running on CPU."

        image_files = sorted(
            p for p in image_dir.iterdir()
            if p.is_file() and p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}
        )
        num_images = len(image_files)
        matcher = self._choose_matcher(config, num_images)
        match_base = _STAGE_WEIGHTS["extract_features"]
        match_span = _STAGE_WEIGHTS["match_features"]
        sparse_base = match_base + match_span

        on_progress("extract_features", 0.02, f"COLMAP {self.version() or ''} :: extracting SIFT from {num_images} images {gpu_note}".strip())
        self._stream(
            [
                "feature_extractor",
                "--database_path", str(database_path),
                "--image_path", str(image_dir),
                "--ImageReader.single_camera", "1" if config.single_camera else "0",
                # SIMPLE_RADIAL carries one focal length, so fx and fy cannot drift
                # apart; the only free shape parameter left is a single k1.
                "--ImageReader.camera_model", "SIMPLE_RADIAL",
                *(
                    ["--ImageReader.camera_params",
                     f"{hint[0]:.4f},{hint[1]:.4f},{hint[2]:.4f},0.0"]
                    if (hint := estimate_focal_hint(image_dir)) else []
                ),
                f"--{extraction_group}.use_gpu", use_gpu,
                f"--{extraction_group}.max_image_size", str(config.max_image_size),
                f"--{extraction_group}.num_threads", str(config.num_threads),
                "--SiftExtraction.max_num_features", str(config.max_num_features),
            ],
            "extract_features", on_progress, cancel, 0.0, match_base,
            config.timeout_s, logs,
        )

        stages = ["extract_features"]
        matcher_used = matcher
        if matcher == "lightglue":
            from .lightglue_backend import LightGlueMatcher

            plugin = LightGlueMatcher()
            ok, reason = plugin.available()
            if not ok:
                raise ColmapProcessError(
                    "match_features",
                    f"matcher='lightglue' was requested but is unavailable: {reason}. "
                    "Install torch+kornia (or the lightglue package) or choose matcher='auto'.",
                )
            on_progress("match_features", match_base, f"ALIKED + LightGlue on {num_images} images")
            try:
                stats = plugin.match(
                    database_path, image_dir, [p.name for p in image_files], config,
                    on_progress, cancel, base=match_base, span=match_span * 0.8,
                )
            except ReconstructionError as exc:
                raise ColmapProcessError("match_features", f"LightGlue matching failed: {exc}", exc.tail)
            on_progress("geometric_verification", match_base + match_span * 0.8,
                        f"verifying {stats.get('matches', 0)} learned matches")
            # LightGlue writes matches, not epipolar inliers. COLMAP's own
            # verifier estimates the two-view geometry so the mapper has the
            # same inlier masks a SIFT matcher would have produced.
            self._stream(
                [
                    "geometric_verifier",
                    "--database_path", str(database_path),
                    *(
                        ["--num_threads", str(config.num_threads)]
                        if modern
                        else [
                            "--SiftMatching.use_gpu", use_gpu,
                            "--SiftMatching.num_threads", str(config.num_threads),
                        ]
                    ),
                ],
                "geometric_verification", on_progress, cancel,
                match_base + match_span * 0.8, match_span * 0.2,
                config.timeout_s, logs,
            )
            matcher_used = "lightglue"
            stages += ["lightglue_matcher", "geometric_verification"]
        else:
            on_progress("match_features", match_base, f"matcher={matcher}")
            if matcher == "exhaustive":
                match_args = [
                    "exhaustive_matcher",
                    "--database_path", str(database_path),
                    f"--{matching_group}.use_gpu", use_gpu,
                    f"--{matching_group}.num_threads", str(config.num_threads),
                ]
            else:
                match_args = [
                    "sequential_matcher",
                    "--database_path", str(database_path),
                    f"--{matching_group}.use_gpu", use_gpu,
                    f"--{matching_group}.num_threads", str(config.num_threads),
                    "--SequentialMatching.overlap", "10",
                    "--SequentialMatching.loop_detection", "0",
                ]
            self._stream(
                match_args,
                "match_features", on_progress, cancel,
                match_base, match_span,
                config.timeout_s, logs,
            )
            stages += ["match_features"]

        # Mapping is not deterministic. A capture that registers 17 cameras on
        # one draw can register 2 on the next because the seed pair changes.
        # Run it a few times and keep the widest model instead of hoping.
        on_progress("sparse_sfm", sparse_base, "incremental SfM + bundle adjustment")
        attempts = max(1, int(config.mapping_attempts))
        mapper_span = _STAGE_WEIGHTS["sparse_sfm"]
        best_dir: Path | None = None
        best_rank = (-1, -1, -1, -1.0, -1.0)
        last_tail = ""
        for attempt in range(1, attempts + 1):
            attempt_root = sparse_root / f"attempt{attempt}"
            attempt_root.mkdir(parents=True, exist_ok=True)
            base = sparse_base + mapper_span * (attempt - 1) / attempts
            try:
                self._stream(
                    [
                        "mapper",
                        "--database_path", str(database_path),
                        "--image_path", str(image_dir),
                        "--output_path", str(attempt_root),
                        "--Mapper.num_threads", str(config.num_threads),
                        "--Mapper.ba_global_function_tolerance", "1e-6",
                        # Keep the principal point at the image centre; allow single radial k1
                        # refinement once >= 6 views constrain it.
                        "--Mapper.ba_refine_principal_point", "0",
                        "--Mapper.ba_refine_extra_params", "1" if num_images >= 6 else "0",
                    ],
                    "sparse_sfm", on_progress, cancel,
                    base, mapper_span / attempts,
                    config.timeout_s, logs, expect_progress_lines=120,
                )
            except ColmapProcessError as exc:
                last_tail = exc.tail
                on_progress("sparse_sfm", base, f"mapping attempt {attempt} failed; trying again")
                continue
            for candidate in self._model_candidates(attempt_root):
                try:
                    candidate_model = read_model(candidate)
                except Exception:
                    continue
                if not candidate_model.images:
                    continue
                spread = _geometry_spread(candidate_model)
                sane_focal = _sane_focals(candidate_model)
                healthy_track = _healthy_trajectory(candidate_model)
                rank = (
                    1 if (spread >= 0.01 and sane_focal and healthy_track) else 0,
                    1 if (spread >= 0.01 and sane_focal) else 0,
                    1 if spread >= 0.01 else 0,
                    float(len(candidate_model.images)),
                    float(len(candidate_model.points)),
                )
                if rank > best_rank:
                    best_dir, best_rank = candidate, rank
            if best_rank[0] == 1 and best_rank[3] >= num_images:
                break
            on_progress("sparse_sfm", base + mapper_span / attempts,
                        f"attempt {attempt}/{attempts}: {int(max(best_rank[3], 0))} of {num_images} cameras")

        if best_dir is None:
            raise ColmapProcessError(
                "sparse_sfm",
                "COLMAP produced no sparse model (mapper found no registrations)",
                last_tail,
            )
        model_dir = best_dir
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
            "images_dir": str(image_dir),
            "model": model,
            "matcher": matcher_used,
            "gpu_note": gpu_note,
            "dense_status": "skipped",
            "dense_reason": "dense reconstruction disabled by configuration",
            "dense_ply": None,
            "dense_raw_ply": None,
            "dense_report": None,
            "mesh_ply": None,
            "log_path": str(logs),
            "stages": stages + ["sparse_sfm"],
        }

        run_dense = config.run_dense
        if run_dense == "off":
            return result

        if len(model.images) < 3 or len(model.points) < 100 or (len(model.images) > 1 and _geometry_spread(model) < 0.01):
            result["dense_status"] = "skipped"
            result["dense_reason"] = (
                f"sparse SfM below validity gate ({len(model.images)} cameras, "
                f"{len(model.points)} points); skipping dense MVS"
            )
            on_progress("dense_gate", 0.97, result["dense_reason"])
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
                image_dir, model_dir, dense_root, config, on_progress, cancel, logs, result,
                dense_exe=self._dense_executable(),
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
        dense_exe: str | None = None,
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
            exe=dense_exe,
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
            config.timeout_s, logs, expect_progress_lines=200, exe=dense_exe,
        )

        fused = dense_root / "fused.ply"
        on_progress("dense_fuse", 0.94, "fusing depth maps into a point cloud")
        sparse_imgs = len(read_model(model_dir).images)
        min_num_pixels = "2" if sparse_imgs < 12 else "3"
        self._stream(
            [
                "stereo_fusion",
                "--workspace_path", str(dense_root),
                "--workspace_format", "COLMAP",
                "--input_type", "geometric",
                "--StereoFusion.min_num_pixels", min_num_pixels,
                "--StereoFusion.max_reproj_error", "3.0",
                "--StereoFusion.max_depth_error", "0.02",
                "--output_path", str(fused),
            ],
            "dense_fuse", on_progress, cancel, 0.94, 0.04, config.timeout_s, logs,
            exe=dense_exe,
        )
        if not fused.exists() or fused.stat().st_size == 0:
            raise ColmapProcessError("dense_fuse", "stereo_fusion produced no fused.ply")

        # Dense gate. Fused points are the pixels PatchMatch survived geometric
        # consistency; if too few survive (common on compressed/video frames),
        # retry once with a slightly relaxed fusion tolerance before falling back.
        from ..geometry.plyio import count_ply_vertices

        fused_points = count_ply_vertices(fused)
        min_pts = max(1, int(config.dense_min_points))
        if fused_points < min_pts:
            on_progress("dense_fuse", 0.96, f"strict fusion had {fused_points} pts (< {min_pts}); retrying relaxed stereo fusion")
            self._stream(
                [
                    "stereo_fusion",
                    "--workspace_path", str(dense_root),
                    "--workspace_format", "COLMAP",
                    "--input_type", "geometric",
                    "--StereoFusion.min_num_pixels", "2",
                    "--StereoFusion.max_reproj_error", "4.0",
                    "--StereoFusion.max_depth_error", "0.05",
                    "--output_path", str(fused),
                ],
                "dense_fuse", on_progress, cancel, 0.96, 0.01, config.timeout_s, logs,
                exe=dense_exe,
            )
            if fused.exists() and fused.stat().st_size > 0:
                fused_points = count_ply_vertices(fused)
        accepted = fused_points >= min_pts
        report = {
            "fused_points": fused_points,
            "min_points": int(config.dense_min_points),
            "geometric_consistency": bool(config.geometric_consistency),
            "max_image_size": int(config.dense_max_image_size),
            "status": "ok" if accepted else "rejected",
            "binary": (self._dense_executable() or self._executable() or "unknown"),
        }
        result["dense_report"] = report
        (dense_root / "dense_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        if not accepted:
            result["dense_status"] = "rejected"
            result["dense_reason"] = (
                f"stereo_fusion produced {fused_points:,} points, below the "
                f"{report['min_points']:,}-point dense gate; keeping labelled sparse geometry"
            )
            result["dense_raw_ply"] = str(fused)
            on_progress("dense_gate", 0.97, result["dense_reason"])
            return

        result["dense_ply"] = str(fused)
        result["dense_status"] = "ok"
        result["dense_reason"] = ""
        result["stages"].append("dense")
        on_progress("dense_gate", 0.97, f"dense MVS passed: {fused_points:,} fused stereo points")

        if config.mesh:
            mesh_path = dense_root / "meshed-poisson.ply"
            try:
                on_progress("mesh", 0.98, "Poisson surface reconstruction")
                self._stream(
                    ["poisson_mesher", "--input_path", str(fused), "--output_path", str(mesh_path)],
                    "mesh", on_progress, cancel, 0.98, 0.01, config.timeout_s, logs,
                    exe=dense_exe,
                )
                if mesh_path.exists() and mesh_path.stat().st_size > 0:
                    result["mesh_ply"] = str(mesh_path)
                    result["stages"].append("mesh")
            except ColmapProcessError as exc:
                result["mesh_error"] = str(exc)

    @staticmethod
    def _choose_matcher(config: ReconstructionConfig, num_images: int) -> str:
        if config.matcher in ("exhaustive", "sequential", "lightglue"):
            return config.matcher
        return "exhaustive" if num_images <= config.exhaustive_limit else "sequential"

    @staticmethod
    def _model_candidates(sparse_root: Path) -> list[Path]:
        """Models can sit directly under the output dir or one level below it."""
        if not sparse_root.exists():
            return []
        return sorted({p.parent for p in sparse_root.rglob("images.bin")})

    @staticmethod
    def _largest_model(sparse_root: Path) -> Path | None:
        candidates = ColmapCliReconstructor._model_candidates(sparse_root)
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


def _geometry_spread(model: Any) -> float:
    """Point-cloud diagonal over camera-track span; guards against collapsed solves."""
    import numpy as np

    if len(model.points) < 2 or not len(model.images):
        return 0.0
    points = np.asarray(model.points, dtype=np.float64)
    centres = np.array([im.center() for im in model.images.values()], dtype=np.float64)
    point_diagonal = float(np.linalg.norm(points.max(axis=0) - points.min(axis=0)))
    camera_span = float(np.linalg.norm(centres.max(axis=0) - centres.min(axis=0)))
    if camera_span <= 1e-9:
        return 0.0
    return point_diagonal / camera_span


def _sane_focals(model: Any) -> bool:
    """Reject degenerate models where BA drifted focal length or radial distortion to extremes."""
    for cam in getattr(model, "cameras", {}).values():
        max_dim = float(max(getattr(cam, "width", 0), getattr(cam, "height", 0), 1))
        ratio = float(getattr(cam, "fx", 0.0)) / max_dim
        if ratio < 0.35 or ratio > 2.4:
            return False
        params = getattr(cam, "params", ())
        if len(params) >= 4 and abs(float(params[3])) > 0.35:
            return False
    return True


def _healthy_trajectory(model: Any) -> bool:
    """True when cameras are distributed rather than stacked at a single spot."""
    import numpy as np

    if len(model.images) < 3:
        return True
    centres = np.array([im.center() for im in model.images.values()], dtype=np.float64)
    span = float(np.linalg.norm(centres.max(axis=0) - centres.min(axis=0)))
    if span <= 1e-6:
        return False
    med = np.median(centres, axis=0)
    dists = np.linalg.norm(centres - med, axis=1)
    # If >60% of cameras collapsed within 1% of the total span around one point,
    # the trajectory split/collapsed.
    return float((dists > 0.01 * span).mean()) >= 0.4


def terminate_background(proc: subprocess.Popen | None) -> None:
    if proc is not None and proc.poll() is None:
        proc.terminate()
