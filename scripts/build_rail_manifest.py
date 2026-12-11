from __future__ import annotations
import argparse, json, random
from pathlib import Path

# Build a train/val manifest for SemanticRail3D once extracted.
# Heuristic: find point files and matching label files by stem.

POINT_EXTS = {'.ply', '.pcd', '.las', '.laz', '.pts', '.txt', '.npy'}
LABEL_HINTS = ('label','labels','gt','semantic','class')

def find_pairs(root: Path):
    files = [p for p in root.rglob('*') if p.is_file()]
    points=[]; labels=[]
    for p in files:
        low=p.as_posix().lower()
        if any(h in low for h in LABEL_HINTS) and p.suffix.lower() in {'.npy','.txt','.csv','.bin','.ply','.label'}:
            labels.append(p)
        elif p.suffix.lower() in POINT_EXTS and not any(h in low for h in LABEL_HINTS):
            points.append(p)
    label_map={p.stem.lower(): p for p in labels}
    pairs=[]
    for pt in points:
        key=pt.stem.lower()
        lb = label_map.get(key) or label_map.get(key.replace('points','labels')) or label_map.get(key.replace('pc','label'))
        if lb:
            pairs.append({'points': str(pt), 'labels': str(lb), 'name': pt.stem})
    # fallback: if labels are ply same count, try dir pairing
    if not pairs:
        # common layouts: points/ xxx.ply + labels/ xxx.labels
        by_dir={}
        for p in files:
            by_dir.setdefault(p.parent.name.lower(),[]).append(p)
    return pairs

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--root', type=Path, required=True)
    ap.add_argument('--out', type=Path, required=True)
    ap.add_argument('--val-ratio', type=float, default=0.15)
    ap.add_argument('--classes', type=str, default='')
    args=ap.parse_args()
    pairs=find_pairs(args.root)
    random.seed(42); random.shuffle(pairs)
    n=max(1,int(len(pairs)*args.val_ratio)) if len(pairs)>4 else 0
    manifest={
        'dataset':'SemanticRail3D_v2',
        'source':'https://zenodo.org/records/15641832',
        'license':'CC-BY-4.0',
        'root':str(args.root),
        'classes':[c for c in args.classes.split(',') if c],
        'train':pairs[n:],
        'val':pairs[:n],
        'counts':{'total':len(pairs),'train':len(pairs)-n,'val':n}
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    print(json.dumps(manifest['counts']))

if __name__=='__main__':
    main()
