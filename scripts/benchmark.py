"""Measure what this machine can actually do, before trusting any default.

Run on the target device:
    python scripts/benchmark.py                 # core ops
    python scripts/benchmark.py --with-colmap   # include SfM if COLMAP exists

Every number printed here is measured on this run; nothing is estimated from a
datasheet or copied from another machine. Results are written to
docs/benchmark_<host>.json so the development log can cite them.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import platform
import shutil
import statistics
import sys
import time
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))


def peak_rss_mb() -> float | None:
    """Peak RSS in MB. Linux is the target; other platforms report None, not a guess."""
    try:
        import resource  # POSIX only

        usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        # Linux reports kilobytes, macOS bytes
        return round(usage / 1024 if sys.platform != "darwin" else usage / (1024 * 1024), 1)
    except ImportError:
        try:
            import psutil  # type: ignore

            return round(psutil.Process().memory_info().peak_wset / (1024 * 1024), 1)
        except Exception:
            return None


def timed(fn, repeats: int = 3) -> dict:
    times = []
    result = None
    for _ in range(repeats):
        start = time.perf_counter()
        result = fn()
        times.append(time.perf_counter() - start)
    return {
        "median_s": round(statistics.median(times), 4),
        "min_s": round(min(times), 4),
        "max_s": round(max(times), 4),
        "result": result,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--with-colmap", action="store_true", help="also time a small SfM run")
    parser.add_argument("--points", type=int, default=1_000_000)
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    from PIL import Image

    from atlas.geometry import pointcloud as pc
    from atlas.geometry.plyio import read_ply, write_ply
    from atlas.reconstruction.base import PRESETS, build_reconstructor
    from atlas.vision import quality

    report: dict = {
        "host": platform.node(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "cpu_count": os.cpu_count(),
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "results": {},
    }
    res = report["results"]

    # ---- synthetic workload sizes the pipeline actually uses
    rng = np.random.default_rng(0)
    n = args.points
    pts = rng.uniform(-50, 50, size=(n, 3)).astype(np.float32)
    cols = rng.integers(0, 255, size=(n, 3), dtype=np.uint8)

    res["voxel_downsample_1M"] = timed(lambda: pc.voxel_downsample(pts, cols, 0.05)[0].shape, repeats=1)
    res["outlier_removal_1M"] = timed(lambda: pc.statistical_outlier_removal(pts, cols)[0].shape, repeats=1)
    res["pack_for_browser_1M"] = timed(lambda: len(pc.pack_for_browser(pts, cols, 750000)[0]), repeats=2)

    small = pts[:200_000]
    small_cols = cols[:200_000]
    res["ply_write_200k"] = timed(lambda: str(write_ply(Path(os.environ.get("TMPDIR", "/tmp")) / "atlas_bench.ply",
                                                      small, small_cols)), repeats=2)
    ply_path = Path(os.environ.get("TMPDIR", "/tmp")) / "atlas_bench.ply"
    res["ply_read_200k"] = timed(lambda: read_ply(ply_path).count, repeats=2)
    ply_path.unlink(missing_ok=True)

    # ---- image work on a realistic resolution
    img = (rng.integers(0, 255, size=(1600, 1200, 3))).astype(np.uint8)
    buf = io.BytesIO()
    Image.fromarray(img).save(buf, format="JPEG", quality=92)
    jpeg = buf.getvalue()
    tmp_jpg = Path(os.environ.get("TMPDIR", "/tmp")) / "atlas_bench.jpg"
    tmp_jpg.write_bytes(jpeg)
    res["jpeg_decode_1600px"] = timed(lambda: Image.open(tmp_jpg).size, repeats=3)
    res["quality_analysis_1600px"] = timed(lambda: quality.analyse_image(tmp_jpg)["blur_score"], repeats=3)
    tmp_jpg.unlink(missing_ok=True)

    # ---- reconstruction engine availability (probed, never assumed)
    recon = build_reconstructor()
    ok, reason = recon.available()
    report["reconstruction_engine"] = {"name": recon.name, "available": ok, "reason": reason}
    report["presets"] = {
        name: {"max_image_size": p.max_image_size, "max_num_features": p.max_num_features,
               "run_dense": p.run_dense, "num_threads": p.num_threads}
        for name, p in PRESETS.items()
    }

    report["ffmpeg"] = shutil.which("ffmpeg")
    report["colmap"] = shutil.which("colmap")
    report["peak_rss_mb"] = peak_rss_mb()

    out = Path(args.out) if args.out else REPO_ROOT / "docs" / f"benchmark_{platform.node().split('.')[0].lower()}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print(json.dumps(report, indent=2))
    print(f"\nwritten to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
