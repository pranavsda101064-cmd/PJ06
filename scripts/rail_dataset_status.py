from __future__ import annotations
import argparse, hashlib, json
from pathlib import Path

ZENODO_MD5 = "ec5baf7458c9b4357592c2b38f81c686"
ZIP = Path(r"D:\datasets\rail\SemanticRail3D\SemanticRail3D_v2.zip")
RECORD = Path(r"D:\datasets\rail\SemanticRail3D\zenodo_record.json")

def md5(path: Path) -> str:
    h = hashlib.md5()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024*1024), b''):
            h.update(chunk)
    return h.hexdigest()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--verify', action='store_true')
    args = ap.parse_args()
    status = {"zip_exists": ZIP.exists()}
    if ZIP.exists():
        status["size_bytes"] = ZIP.stat().st_size
        status["size_gb"] = round(ZIP.stat().st_size / 1024**3, 3)
        status["expected_md5"] = ZENODO_MD5
        if args.verify:
            status["actual_md5"] = md5(ZIP)
            status["md5_ok"] = status["actual_md5"] == ZENODO_MD5
    print(json.dumps(status, indent=2))

if __name__ == '__main__':
    main()
