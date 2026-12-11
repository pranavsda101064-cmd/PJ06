"""Video -> frame extraction, tuned for an 8 GB edge device.

Photographs and video are the only inputs ATLAS accepts (no live cameras). A
video is decoded once by ffmpeg, downscaled during decoding so full-resolution
frames never hit memory, and written as JPEGs that go through the same ingest and
quality path as still photographs.

Frame selection is deliberately conservative: evenly spaced samples across the
whole clip, then a sharpness floor and near-duplicate rejection, so a slow pan
does not hand COLMAP forty identical views.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

SUPPORTED_VIDEO_EXTENSIONS = {".mp4", ".mov", ".avi", ".mkv", ".m4v", ".webm"}


@dataclass
class VideoInfo:
    path: Path
    duration_s: float
    fps: float
    width: int
    height: int
    frame_count: int | None
    codec: str | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "duration_s": self.duration_s,
            "fps": self.fps,
            "width": self.width,
            "height": self.height,
            "frame_count": self.frame_count,
            "codec": self.codec,
        }


class VideoError(RuntimeError):
    pass


def ffmpeg_path() -> str | None:
    return shutil.which("ffmpeg")


def ffprobe_path() -> str | None:
    return shutil.which("ffprobe")


def probe_video(path: Path) -> VideoInfo:
    probe = ffprobe_path()
    if not probe:
        raise VideoError("ffprobe not found on PATH; install ffmpeg or supply extracted stills instead")
    cmd = [
        probe, "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height,r_frame_rate,avg_frame_rate,nb_frames,codec_name,duration",
        "-show_entries", "format=duration",
        "-of", "json", str(path),
    ]
    # A file that was just written can be briefly locked (antivirus, slow storage),
    # so give ffprobe a second attempt before declaring the file unreadable.
    last_detail = "no diagnostic output"
    for attempt in range(2):
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        except FileNotFoundError as exc:
            raise VideoError(f"ffprobe could not be executed ({probe}): {exc}")
        if proc.returncode == 0:
            break
        last_detail = (proc.stderr or proc.stdout or "").strip()[:300] or last_detail
        if attempt == 0:
            time.sleep(1.0)
    else:
        raise VideoError(f"ffprobe failed on {path.name} (exit {proc.returncode}): {last_detail}")
    data = json.loads(proc.stdout or "{}")
    streams = data.get("streams") or []
    if not streams:
        raise VideoError("file has no video stream")
    stream = streams[0]

    def parse_rate(value: str | None) -> float:
        if not value or "/" not in value:
            try:
                return float(value or 0)
            except ValueError:
                return 0.0
        num, den = value.split("/", 1)
        try:
            return float(num) / float(den) if float(den) else 0.0
        except ValueError:
            return 0.0

    fps = parse_rate(stream.get("avg_frame_rate")) or parse_rate(stream.get("r_frame_rate"))
    duration = 0.0
    for candidate in (stream.get("duration"), (data.get("format") or {}).get("duration")):
        try:
            duration = float(candidate)
            break
        except (TypeError, ValueError):
            continue
    nb = stream.get("nb_frames")
    try:
        frame_count = int(nb) if nb else None
    except (TypeError, ValueError):
        frame_count = None

    return VideoInfo(
        path=path,
        duration_s=duration,
        fps=fps,
        width=int(stream.get("width") or 0),
        height=int(stream.get("height") or 0),
        frame_count=frame_count,
        codec=stream.get("codec_name"),
    )


def extract_frames(
    video: Path,
    out_dir: Path,
    max_frames: int = 60,
    max_size: int = 1600,
    jpeg_quality: int = 92,
    on_progress: Callable[[float, str], None] | None = None,
    cancel: Any = None,
) -> list[Path]:
    """Evenly spaced frames across the clip, decoded at bounded resolution."""
    exe = ffmpeg_path()
    if not exe:
        raise VideoError("ffmpeg not found on PATH; install ffmpeg or upload stills")
    info = probe_video(video)
    if info.duration_s <= 0:
        raise VideoError("could not determine video duration")

    out_dir.mkdir(parents=True, exist_ok=True)
    for stale in out_dir.glob("frame_*.jpg"):
        stale.unlink()  # a re-extraction must not mix in old frames

    # Target one frame every N seconds so samples spread across the whole clip.
    step = max(info.duration_s / max(max_frames, 1), 0.05)
    # Bound the decoded size: never decode larger than max_size on the long edge.
    long_edge = max(info.width, info.height) or max_size
    scale = 1.0
    if long_edge > max_size:
        scale = max_size / long_edge
    width = max(int(round(info.width * scale / 2)) * 2, 2) if info.width else None

    vf = f"fps=1/{step:.6f}"
    if scale < 1.0 and width:
        vf += f",scale={width}:-2:flags=lanczos"

    cmd = [
        exe, "-hide_banner", "-loglevel", "error", "-nostdin",
        "-i", str(video),
        "-vf", vf,
        "-frames:v", str(max_frames),
        "-q:v", "2",
        "-start_number", "0",
        str(out_dir / "frame_%04d.jpg"),
    ]
    if on_progress:
        on_progress(0.1, f"decoding {info.duration_s:.1f}s at ~{step:.2f}s intervals")
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
    if proc.returncode != 0:
        raise VideoError(f"ffmpeg frame extraction failed: {proc.stderr.strip()[:400]}")
    if cancel is not None and getattr(cancel, "is_set", lambda: False)():
        raise VideoError("cancelled by user")

    frames = sorted(out_dir.glob("frame_*.jpg"))
    if not frames:
        raise VideoError("ffmpeg produced no frames")
    if on_progress:
        on_progress(0.9, f"extracted {len(frames)} candidate frames")
    return frames


def select_frames(
    frames: list[Path],
    max_frames: int,
    min_blur: float = 40.0,
) -> tuple[list[Path], dict[str, Any]]:
    """Drop unsharp frames and near-duplicates before they reach COLMAP."""
    from .quality import analyse_image

    scored = []
    for idx, frame in enumerate(frames):
        try:
            result = analyse_image(frame)
        except Exception:
            continue
        scored.append((frame, float(result.get("blur_score") or 0.0), result.get("dhash")))

    sharp = [item for item in scored if item[1] >= min_blur] or scored
    kept: list[Path] = []
    kept_hashes: list[str] = []
    rejected_duplicate = 0
    rejected_blur = len(scored) - len(sharp)
    for frame, _blur, dhash in sharp:
        if dhash and any(_hamming(dhash, other) <= 4 for other in kept_hashes):
            rejected_duplicate += 1
            continue
        kept.append(frame)
        if dhash:
            kept_hashes.append(dhash)

    # Short clips need enough overlapping views for SfM; if strict dedup dropped
    # below 12 frames, relax to near-exact duplicates only.
    if len(kept) < min(12, len(sharp)):
        kept = []
        kept_hashes = []
        rejected_duplicate = 0
        for frame, _blur, dhash in sharp:
            if dhash and any(_hamming(dhash, other) <= 1 for other in kept_hashes):
                rejected_duplicate += 1
                continue
            kept.append(frame)
            if dhash:
                kept_hashes.append(dhash)

    if len(kept) > max_frames:
        stride = len(kept) / max_frames
        kept = [kept[int(i * stride)] for i in range(max_frames)]

    report = {
        "candidates": len(frames),
        "scored": len(scored),
        "rejected_blur": rejected_blur,
        "rejected_duplicate": rejected_duplicate,
        "kept": len(kept),
    }
    return kept, report


def _hamming(a: str, b: str) -> int:
    try:
        return bin(int(a, 16) ^ int(b, 16)).count("1")
    except (TypeError, ValueError):
        return 999
