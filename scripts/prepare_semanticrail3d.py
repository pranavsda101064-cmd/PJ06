from __future__ import annotations
import argparse, json, os, zipfile
from pathlib import Path

def inspect(root: Path):
    files = [p for p in root.rglob('*') if p.is_file()]
    exts = {}
    for p in files:
        exts[p.suffix.lower()] = exts.get(p.suffix.lower(), 0) + 1
    sample = [str(p.relative_to(root)) for p in files[:30]]
    # look for label-like files
    label_keys = [s for s in sample if any(k in s.lower() for k in ('label','class','seg','gt'))]
    print(json.dumps({"root": str(root), "file_count": len(files), "ext_counts": exts, "sample": sample, "label_like": label_keys}, indent=2))

def extract(zip_path: Path, out: Path):
    out.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(out)
    print(json.dumps({"ok": True, "out": str(out)}))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--zip', type=Path)
    ap.add_argument('--out', type=Path)
    ap.add_argument('--inspect', type=Path)
    args = ap.parse_args()
    if args.zip and args.out:
        extract(args.zip, args.out)
    if args.inspect:
        inspect(args.inspect)
    if not (args.zip or args.inspect):
        ap.error('need --zip+--out or --inspect')

if __name__ == '__main__':
    main()
