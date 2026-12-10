"""Command line entry point: python -m atlas <command>.

Useful on an edge device where you may not want to keep a browser session open:
the same pipeline can be driven headless.
"""
from __future__ import annotations

import argparse
import json
import sys

from . import db
from .capabilities import get_capabilities
from .config import ensure_data_root, get_settings
from .third_party import stack_root


def cmd_doctor(args: argparse.Namespace) -> int:
    caps = get_capabilities()
    if args.json:
        print(json.dumps(caps, indent=2))
        return 0
    print("ATLAS capability report")
    print("-" * 52)
    print(f"data root        : {caps['data_root']}")
    print(f"python           : {caps['platform']['python']}")
    colmap = caps["colmap"]
    print(f"COLMAP binary    : {colmap['binary'] or 'NOT FOUND'}")
    print(f"COLMAP version   : {colmap['version'] or colmap['error']}")
    print(f"COLMAP CUDA      : {'yes' if colmap.get('cuda') else 'no'}")
    print(f"COLMAP dense     : {colmap.get('dense_binary') or 'no CUDA dense build (sparse only)'}")
    print(f"COLMAP GPU mode  : {'enabled' if colmap['gpu_enabled_in_atlas'] else 'disabled (CPU only)'}")
    print(f"pycolmap         : {caps['pycolmap']['version'] or 'not installed'}")
    print(f"Open3D           : {caps['open3d']['version'] or 'not installed (numpy fallback active)'}")
    print(f"OpenCV           : {caps['opencv']['version'] or 'not installed (numpy fallback active)'}")
    print(f"numpy / Pillow   : {caps['numpy']['version']} / {caps['pillow']['version']}")
    lg = caps.get("lightglue", {})
    print(f"ALIKED+LightGlue : {'ready' if lg.get('available') else 'unavailable'} - {lg.get('reason', '')}")
    mono = caps.get("mono_depth", {})
    print(f"Depth Anything V2: {'ready' if mono.get('available') else 'unavailable'} - {mono.get('reason', '')}")
    print(f"mono-depth layer : {'allowed by ATLAS_MONO_DEPTH' if mono.get('allowed') else 'disabled (ATLAS_MONO_DEPTH=0)'}")
    torch = caps["torch"]
    if torch.get("present"):
        print(f"torch            : {torch.get('version')} (cuda build {torch.get('cuda_build')}, available={torch.get('cuda_available')})")
        if torch.get("cuda_available"):
            print(f"GPU              : {torch.get('device')}")
    else:
        print("torch            : not installed (perception stages unavailable)")
    ffmpeg = caps["ffmpeg"]
    print(f"ffmpeg           : {ffmpeg['path'] or 'NOT FOUND'}")
    print(f"third-party root : {stack_root()}")
    for row in caps["third_party"]:
        if row["ready"]:
            state = "ready"
        elif row["cloned"]:
            state = "cloned, incomplete"
        else:
            state = "not cloned"
        detail = "" if row["ready"] else f" ({'; '.join(row['missing'][:2])})"
        print(f"  {row['order']}. {row['name']:<28s} {state}{detail}")
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    settings = get_settings()
    ensure_data_root()
    db.init_db(settings.db_path)
    uvicorn.run(
        "atlas.api.app:app",
        host=args.host or settings.host,
        port=args.port or settings.port,
        log_level="info",
    )
    return 0


def cmd_projects(args: argparse.Namespace) -> int:
    ensure_data_root()
    db.init_db(get_settings().db_path)
    with db.session(get_settings().db_path) as conn:
        rows = db.query_all(
            conn,
            """SELECT p.id, p.name, p.status,
                      (SELECT COUNT(*) FROM image_assets i WHERE i.project_id = p.id) AS images,
                      (SELECT COUNT(*) FROM reconstruction_runs r WHERE r.project_id = p.id AND r.is_valid = 1) AS valid_runs
               FROM projects p ORDER BY p.created_at DESC""",
        )
    if not rows:
        print("no projects yet")
        return 0
    for row in rows:
        print(f"{row['id']}  {row['name'][:34]:34s} {row['status']:14s} images={row['images']:<3d} valid_runs={row['valid_runs']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="atlas", description="PROJECT ATLAS (edge)")
    sub = parser.add_subparsers(dest="command", required=True)

    p_doctor = sub.add_parser("doctor", help="report actual runtime capabilities")
    p_doctor.add_argument("--json", action="store_true")
    p_doctor.set_defaults(func=cmd_doctor)

    p_serve = sub.add_parser("serve", help="run the API + explorer")
    p_serve.add_argument("--host", default=None)
    p_serve.add_argument("--port", type=int, default=None)
    p_serve.set_defaults(func=cmd_serve)

    p_projects = sub.add_parser("projects", help="list environments")
    p_projects.set_defaults(func=cmd_projects)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
