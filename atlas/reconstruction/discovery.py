"""Find the COLMAP executable and report what it can actually do.

The audit rule applies here too: a binary is only "CUDA capable" if its own
banner says so. Discovery never assumes that a file called colmap is usable.

Search order is deliberately boring: explicit environment setting first, then
PATH, then the interpreter's own directories (where a wheel-adjacent binary is
often dropped on Windows/Jetson images), then a few repo-local tool folders.
"""
from __future__ import annotations

import os
import shutil
import site
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from ..config import REPO_ROOT, Settings

_WIN_NAMES = ("colmap.exe", "COLMAP.exe")
_POSIX_NAMES = ("colmap", "colmap.bin")


@dataclass(frozen=True)
class ColmapProbe:
    path: str
    version: str | None
    cuda: bool
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and self.version is not None


def _names() -> tuple[str, ...]:
    return _WIN_NAMES + _POSIX_NAMES if os.name == "nt" else _POSIX_NAMES + _WIN_NAMES


def _resolve(value: str | None) -> str | None:
    if not value:
        return None
    found = shutil.which(value)
    if found:
        return str(Path(found).resolve())
    candidate = Path(value).expanduser()
    if candidate.is_file():
        return str(candidate.resolve())
    return None


def _search_dirs() -> list[Path]:
    dirs: list[Path] = [
        Path(sys.executable).resolve().parent,
        Path(sys.prefix).resolve(),
        Path(sys.prefix).resolve() / "Scripts",
        Path(sys.base_prefix).resolve(),
        Path(sys.base_prefix).resolve() / "Scripts",
        REPO_ROOT / "tools",
        REPO_ROOT / "tools" / "bin",
        REPO_ROOT / "tools" / "colmap",
        REPO_ROOT / "tools" / "colmap" / "bin",
        REPO_ROOT / "bin",
        REPO_ROOT / "colmap",
        REPO_ROOT / "colmap" / "bin",
        Path.cwd(),
    ]
    for package_dir in site.getsitepackages() if hasattr(site, "getsitepackages") else []:
        p = Path(package_dir)
        dirs.extend([p, p / "Scripts", p / "bin", p.parent / "Scripts", p.parent / "bin"])
        # pycolmap ships as a package; a colmap build may sit next to site-packages
        dirs.extend([p.parent.parent, p.parent.parent / "bin", p.parent.parent / "Scripts"])
    user_site = getattr(site, "getusersitepackages", lambda: None)()
    if user_site:
        p = Path(user_site)
        dirs.extend([p, p / "Scripts", p / "bin"])
    seen: set[str] = set()
    unique: list[Path] = []
    for d in dirs:
        try:
            key = str(d.resolve())
        except OSError:
            key = str(d)
        if key not in seen:
            seen.add(key)
            unique.append(d)
    return unique


def candidate_paths(settings: Settings) -> list[str]:
    """Every plausible COLMAP path, explicit settings first."""
    paths: list[str] = []
    for explicit in (settings.colmap_binary, settings.colmap_dense_binary):
        resolved = _resolve(explicit)
        if resolved:
            paths.append(resolved)
    for name in _names():
        resolved = shutil.which(name)
        if resolved:
            paths.append(str(Path(resolved).resolve()))
    for directory in _search_dirs():
        for name in _names():
            candidate = directory / name
            if candidate.is_file():
                paths.append(str(candidate.resolve()))
    seen: set[str] = set()
    unique: list[str] = []
    for p in paths:
        if p not in seen:
            seen.add(p)
            unique.append(p)
    return unique


def probe_colmap(path: str, timeout: float = 20.0) -> ColmapProbe:
    """Run '<colmap> help' and trust only its output."""
    resolved = _resolve(path) or (path if Path(path).is_file() else None)
    if resolved is None:
        return ColmapProbe(path=path, version=None, cuda=False, error=f"executable not found: {path}")
    env = dict(os.environ)
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    try:
        proc = subprocess.run(
            [resolved, "help"], capture_output=True, text=True, timeout=timeout, env=env
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return ColmapProbe(path=resolved, version=None, cuda=False,
                           error=f"{type(exc).__name__}: {exc}")
    out = (proc.stdout or "") + (proc.stderr or "")
    first = next((line.strip() for line in out.splitlines() if line.strip()), "")
    if proc.returncode != 0 and "COLMAP" not in out:
        return ColmapProbe(path=resolved, version=first or None, cuda=False,
                           error=first or f"exit {proc.returncode}")
    # COLMAP prints e.g. "COLMAP 3.9.1 -- Structure-from-Motion ... (with CUDA)"
    cuda = "with CUDA" in out and "without CUDA" not in out
    version = first or None
    if "COLMAP" not in (version or "") and out:
        version = next((line.strip() for line in out.splitlines() if "COLMAP" in line), version)
    return ColmapProbe(path=resolved, version=version, cuda=cuda)


def discover_colmap(settings: Settings, prefer_cuda: bool = False) -> ColmapProbe | None:
    """Return the best probe. With prefer_cuda, a CUDA build wins over PATH order."""
    probes = [probe_colmap(p) for p in candidate_paths(settings)]
    usable = [p for p in probes if p.error is None]
    if not usable:
        return probes[0] if probes else None
    if prefer_cuda:
        for probe in usable:
            if probe.cuda:
                return probe
    return usable[0]


def discover_dense_colmap(settings: Settings) -> ColmapProbe | None:
    """The binary to use for PatchMatch stereo; must advertise CUDA."""
    explicit = _resolve(settings.colmap_dense_binary)
    if explicit:
        probe = probe_colmap(explicit)
        if probe.cuda:
            return probe
    cuda = discover_colmap(settings, prefer_cuda=True)
    return cuda if cuda is not None and cuda.cuda else None
