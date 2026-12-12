"""Isolated Point Transformer V3 semantic labeller.

Runs inside the ptv3 virtualenv so its torch build never touches the interpreter
that drives COLMAP. Reads a point cloud plus a spec, writes label ids and a
report. Nothing is downloaded here: the checkpoint path must already exist.

Licence note: the ScanNet-20 PTv3 checkpoint is CC-BY-NC-4.0, so ATLAS keeps
this layer behind an explicit opt-in and never merges its output into geometry.
"""
from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path

import numpy as np

_PLY_TYPES = {
    "float": "<f4", "float32": "<f4", "double": "<f8", "float64": "<f8",
    "uchar": "u1", "uint8": "u1", "char": "i1", "int8": "i1",
    "int": "<i4", "int32": "<i4", "uint": "<u4", "uint32": "<u4",
}

SCANNET_CLASSES = [
    "wall", "floor", "cabinet", "bed", "chair", "sofa", "table", "door",
    "window", "bookshelf", "picture", "counter", "desk", "curtain",
    "refrigerator", "shower curtain", "toilet", "sink", "bathtub", "other",
]


def _fail(code: int, message: str, detail: str = "") -> None:
    print(json.dumps({"ok": False, "error": message, "detail": detail[:2000]}))
    sys.exit(code)


def read_ply(path: Path) -> tuple[np.ndarray, np.ndarray]:
    raw = path.read_bytes()
    marker = b"end_header\n"
    cut = raw.find(marker)
    if not raw.startswith(b"ply") or cut < 0:
        raise ValueError(f"{path} is not a binary little-endian PLY")
    header = raw[:cut].decode("ascii", "replace")
    body = raw[cut + len(marker):]
    count = 0
    for line in header.splitlines():
        if line.startswith("element vertex"):
            count = int(line.split()[-1])
    props: list[tuple[str, str]] = []
    in_vertex = False
    for line in header.splitlines():
        if line.startswith("element vertex"):
            in_vertex = True
            continue
        if line.startswith("element "):
            in_vertex = False
        elif in_vertex and line.startswith("property "):
            parts = line.split()
            props.append((parts[-1], _PLY_TYPES.get(parts[1], "<f4")))
    dtype = np.dtype([(name, kind) for name, kind in props])
    table = np.frombuffer(body, dtype=dtype, count=count)
    xyz = np.stack([table[name] for name, _ in props[:3]], axis=1).astype(np.float32)
    return xyz, table


def build_model(weights: Path, num_classes: int, classes: list[str] | None = None):
    """Load a PTv3 checkpoint.

    Supports:
    - ATLAS fine-tuned rail checkpoints (dict with model/head/config/classes)
    - Pointcept ScanNet-20 checkpoints (converted via point_transformer_v3.convert)
    """
    import torch
    import point_transformer_v3 as ptv3
    from point_transformer_v3.convert import convert_state_dict

    raw = torch.load(str(weights), map_location="cpu", weights_only=False)
    # Fine-tuned rail checkpoint produced by scripts/finetune_ptv3_rail.py
    if isinstance(raw, dict) and "model" in raw and "head" in raw:
        config = dict(raw.get("config") or ptv3.get_preset("ptv3").config)
        n_classes = int(raw.get("num_classes") or num_classes)
        model = ptv3.PointTransformerV3(config=config)
        head = torch.nn.Linear(config["dec_channels"][0], n_classes)
        model.load_state_dict(raw["model"], strict=False)
        head.load_state_dict(raw["head"], strict=True)
        out_classes = list(raw.get("classes") or classes or [f"class_{i}" for i in range(n_classes)])
        return model, head, out_classes

    # Pointcept ScanNet checkpoint
    config = dict(ptv3.get_preset("ptv3").config)
    model = ptv3.PointTransformerV3(config=config)
    head = torch.nn.Linear(config["dec_channels"][0], num_classes)
    state = raw.get("state_dict", raw) if isinstance(raw, dict) else raw
    converted, dropped = convert_state_dict(state, model.state_dict())
    model.load_state_dict(converted, strict=True)
    head_state = {
        key[len("seg_head."):]: value
        for key, value in converted.items()
        if key.startswith("seg_head.")
    }
    if not head_state:
        raw_head = {
            key[len("module.seg_head."):].replace("semantic_head.", ""): value
            for key, value in state.items()
            if "seg_head." in key
        }
        if raw_head:
            head.load_state_dict(raw_head, strict=True)
    return model, head, list(classes or SCANNET_CLASSES[:num_classes])


def main() -> None:
    if len(sys.argv) < 2:
        _fail(2, "usage: ptv3_worker.py <spec.json>")
    spec = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    try:
        import torch
        import point_transformer_v3 as ptv3
    except Exception as exc:
        _fail(3, "Point Transformer V3 is not importable in this interpreter", str(exc))

    weights = Path(spec["weights"])
    if not weights.exists():
        _fail(4, f"checkpoint missing: {weights}")

    try:
        xyz, table = read_ply(Path(spec["points_ply"]))
        names = list(table.dtype.names or ())
        colours = np.stack([table[n] for n in names[3:6]], axis=1)
        file_points = len(xyz)
        max_points = int(spec.get("max_points", 200000))
        if len(xyz) > max_points:
            pick = np.linspace(0, len(xyz) - 1, max_points).astype(np.int64)
            xyz, colours = xyz[pick], colours[pick]
        else:
            # Record which input points were labelled so the caller can attach the
            # labels to exactly those rows instead of guessing an ordering.
            pick = np.arange(len(xyz), dtype=np.int64)
        # PTv3 wants a scene-scale frame; centre on median and normalise by p98 radius
        # so a stray outlier never crushes the whole cloud into a single voxel.
        centre = np.median(xyz, axis=0)
        dists = np.linalg.norm(xyz - centre, axis=1)
        scale = float(np.percentile(dists, 98)) if len(dists) > 10 else float(dists.max() if len(dists) else 1.0)
        if scale < 1e-6:
            scale = float(dists.max()) or 1.0
        coords = np.clip((xyz - centre) / scale, -2.0, 2.0).astype(np.float32)
        rgb = ((colours.astype(np.float32) / 255.0) - 0.5).astype(np.float32)
        # PTv3 with in_channels=6 takes position and colour concatenated.
        feats = np.concatenate([coords, rgb], axis=1).astype(np.float32)
        device = "cuda" if torch.cuda.is_available() else "cpu"
        req_classes = spec.get("classes")
        model, head, classes = build_model(weights, int(spec.get("num_classes", 20)), req_classes)
        model = model.to(device).eval()
        head = head.to(device).eval()
        with torch.no_grad():
            point = ptv3.Point(coord=torch.from_numpy(coords).to(device),
                               feat=torch.from_numpy(feats).to(device),
                               grid_size=float(spec.get("grid_size", 0.02)),
                               offset=torch.tensor([len(coords)], device=device))
            point = model(point)
            logits = head(point.feat.to(next(head.parameters()).dtype))
            labels = logits.argmax(dim=-1).detach().cpu().numpy().astype(np.int16)
    except Exception:
        _fail(5, "PTv3 inference failed", traceback.format_exc())

    out = Path(spec["out_labels"])
    out.write_bytes(labels.tobytes())
    if spec.get("out_indices"):
        Path(spec["out_indices"]).write_bytes(pick.astype(np.int64).tobytes())
    hist = {}
    for i in np.unique(labels):
        ii = int(i)
        name = classes[ii] if ii < len(classes) else str(ii)
        hist[name] = int((labels == i).sum())
    Path(spec["out_report"]).write_text(json.dumps({
        "ok": True,
        "points": int(len(labels)),
        "device": device,
        # Number of rows read from the input file before any subsampling.
        "input_points": int(file_points),
        "classes": classes,
        "histogram": hist,
    }), encoding="utf-8")
    print(json.dumps({"ok": True, "points": int(len(labels))}))


if __name__ == "__main__":
    main()
