"""MapAnything worker: metric feed-forward geometry, run inside its own venv.

This script is deliberately standalone. Atlas launches it as a subprocess with the
isolated Python 3.12 interpreter in .venvs/mapanything, so MapAnything's own torch
build can never disturb the main ATLAS interpreter.

Honesty rules kept here:
  * the model is loaded from a local snapshot only; nothing is downloaded
  * output is written as a separate layer and never overwrites points.ply
  * the layer is aligned to the COLMAP camera track and the residual is reported
  * scale is the model's metric prediction, but that is not a survey datum, so
    the layer is always reported with georeferenced=False
"""
from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path

import numpy as np


def _fail(code: int, message: str, detail: str = "") -> None:
    print(json.dumps({"ok": False, "error": message, "detail": detail[:4000]}))
    sys.exit(code)


def write_ply(path: Path, points: np.ndarray, colors: np.ndarray) -> None:
    n = len(points)
    header = (
        "ply\nformat binary_little_endian 1.0\n"
        f"element vertex {n}\n"
        "property float x\nproperty float y\nproperty float z\n"
        "property uchar red\nproperty uchar green\nproperty uchar blue\n"
        "end_header\n"
    )
    data = np.empty(n, dtype=[("x", "<f4"), ("y", "<f4"), ("z", "<f4"),
                              ("r", "u1"), ("g", "u1"), ("b", "u1")])
    data["x"], data["y"], data["z"] = points[:, 0], points[:, 1], points[:, 2]
    data["r"], data["g"], data["b"] = colors[:, 0], colors[:, 1], colors[:, 2]
    with open(path, "wb") as handle:
        handle.write(header.encode("ascii"))
        handle.write(data.tobytes())


_SAFETENSOR_DTYPES = {
    "F32": "float32",
    "F16": "float16",
    "BF16": "bfloat16",
    "I64": "int64",
    "I32": "int32",
    "I16": "int16",
    "I8": "int8",
    "U8": "uint8",
    "BOOL": "bool",
}


def load_state_dict_streaming(path: Path, dtype: "torch.dtype"):
    """Read a safetensors file without mmap and cast as we go.

    Windows refuses the memory-mapped section for a 4.9 GB checkpoint on hosts
    with the pagefile disabled (WinError 1455 / access violation). Reading the
    file in chunks halves peak commit and never asks the OS for one giant
    mapping.
    """
    import struct

    import torch

    with open(path, "rb") as handle:
        header_len = struct.unpack("<Q", handle.read(8))[0]
        header = json.loads(handle.read(header_len).decode("utf-8"))
        base = 8 + header_len
        state = {}
        for name, meta in header.items():
            if name == "__metadata__":
                continue
            start, end = meta["data_offsets"]
            handle.seek(base + start)
            raw = handle.read(end - start)
            tensor = torch.frombuffer(
                bytearray(raw), dtype=getattr(torch, _SAFETENSOR_DTYPES[meta["dtype"]])
            ).reshape(meta["shape"])
            if tensor.is_floating_point():
                tensor = tensor.to(dtype)
            state[name] = tensor
        return state


def build_model(model_path: Path, dtype: "torch.dtype"):
    """Construct the architecture on the meta device, then assign real weights."""
    import torch
    from mapanything.models import MapAnything

    config = json.loads((model_path / "config.json").read_text(encoding="utf-8"))
    with torch.device("meta"):
        model = MapAnything(**config)
    state = load_state_dict_streaming(model_path / "model.safetensors", dtype)
    missing, unexpected = model.load_state_dict(state, strict=False, assign=True)
    if missing:
        print(json.dumps({"note": "missing tensors", "count": len(missing)}), file=sys.stderr)
    del state
    return model


def _umeyama(source: np.ndarray, target: np.ndarray) -> tuple[float, np.ndarray, np.ndarray, float]:
    """Least-squares similarity transform taking source onto target."""
    mu_s = source.mean(axis=0)
    mu_t = target.mean(axis=0)
    src = source - mu_s
    dst = target - mu_t
    cov = dst.T @ src / len(source)
    u, d, vt = np.linalg.svd(cov)
    sign = np.ones(3)
    if np.linalg.det(u) * np.linalg.det(vt) < 0:
        sign[-1] = -1.0
    rot = u @ np.diag(sign) @ vt
    var_s = (src ** 2).sum() / len(source)
    scale = float((d * sign).sum() / var_s) if var_s > 0 else 1.0
    trans = mu_t - scale * (rot @ mu_s)
    residual = float(np.sqrt(((scale * (rot @ src.T)).T + mu_s * 0 - dst) .__pow__(2).sum(axis=1).mean()))
    aligned = (source - mu_s) @ (scale * rot).T + mu_t
    residual = float(np.sqrt(((aligned - target) ** 2).sum(axis=1).mean()))
    return scale, rot, trans, residual


def _ray_directions(intrinsics: np.ndarray, height: int, width: int) -> np.ndarray:
    """Per-pixel viewing rays in the camera frame, normalised to unit length."""
    ys, xs = np.meshgrid(
        np.arange(height, dtype=np.float64) + 0.5,
        np.arange(width, dtype=np.float64) + 0.5,
        indexing="ij",
    )
    pixels = np.stack([xs, ys, np.ones_like(xs)], axis=-1)
    cam = pixels @ np.linalg.inv(intrinsics).T
    return cam / np.linalg.norm(cam, axis=-1, keepdims=True)


def main() -> None:
    if len(sys.argv) != 2:
        _fail(2, "expected a single JSON spec argument")
    spec = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))

    import torch

    device = "cuda" if torch.cuda.is_available() else "cpu"
    if device == "cpu" and not spec.get("allow_cpu"):
        _fail(3, "CUDA is not available in the mapanything environment")

    from mapanything.models import MapAnything

    model_path = spec["model_path"]
    if not Path(model_path).exists():
        _fail(4, f"model snapshot missing at {model_path}")

    entries = spec["views"]
    images_dir = Path(spec["images_dir"])
    max_edge = int(spec.get("max_image_size") or 518)

    from PIL import Image

    rgb_list, intr_list, pose_list, names, valid_sizes = [], [], [], [], []
    for entry in entries:
        path = images_dir / entry["name"]
        with Image.open(path) as handle:
            image = handle.convert("RGB")
            width, height = image.size
            scale = min(1.0, max_edge / max(width, height))
            if scale < 1.0:
                image = image.resize(
                    (max(1, round(width * scale)), max(1, round(height * scale))),
                    Image.LANCZOS,
                )
            unpadded_wh = (image.width, image.height)
            # The DINOv2 encoder asserts that both edges divide by its 14-pixel
            # patch size, so pad on the right and bottom. Padding leaves the
            # principal point untouched, so the intrinsics stay valid.
            pad_w = (-image.width) % 14
            pad_h = (-image.height) % 14
            if pad_w or pad_h:
                padded = Image.new("RGB", (image.width + pad_w, image.height + pad_h))
                padded.paste(image, (0, 0))
                image = padded
            rgb = np.asarray(image, dtype=np.float32)
        resize = unpadded_wh[0] / float(width)
        k = np.array(entry["intrinsics"], dtype=np.float64).copy()
        k[0, :] *= resize
        k[1, :] *= resize
        rgb_list.append(rgb)
        intr_list.append(k)
        pose_list.append(np.array(entry["pose_c2w"], dtype=np.float64))
        names.append(entry["name"])
        valid_sizes.append(unpadded_wh)

    # bf16 on purpose. The full checkpoint is 1.23B parameters: fp32 needs 4.9 GB
    # of weights alone, which does not fit the 4 GB laptop GPU it was validated
    # on. bf16 halves that and is what the model is documented to run in. Every
    # tensor handed to the model must be bf16 too, because the fusion encoders
    # mix their own buffers with the supplied ones.
    dtype = torch.bfloat16 if device == "cuda" else torch.float32
    try:
        model = build_model(Path(model_path), dtype)
    except Exception as exc:  # fall back to the library loader, honestly reported
        print(json.dumps({"note": "meta loader failed, using from_pretrained", "error": str(exc)[:400]}),
              file=sys.stderr)
        model = MapAnything.from_pretrained(model_path)
    model = model.to(device=device, dtype=dtype).eval()

    # The reference implementation runs float32 weights under bf16 autocast, so
    # it freely mixes float32 positional buffers and random masks into bf16
    # activations. With real bf16 weights that mixture trips the mat1/mat2 and
    # input-type/bias-type checks at several different layers. The model cannot
    # be widened to float32 here, so every module that owns parameters casts its
    # own tensor inputs to the dtype it holds: the arithmetic is unchanged, only
    # the promotions are removed.
    def _dtype_hook(module, args, module_dtype):
        return tuple(
            value.to(module_dtype) if torch.is_tensor(value) else value for value in args
        )

    for module in model.modules():
        direct = [param for param in module.parameters(recurse=False)]
        if not direct:
            continue
        module.register_forward_pre_hook(
            lambda m, args, module_dtype=direct[0].dtype: _dtype_hook(m, args, module_dtype)
        )

    # A few helpers are plain functions rather than modules, so the hooks above
    # cannot reach them. They combine predicted poses built from float32
    # constants with bf16 ray tensors, which einsum rejects.
    from mapanything.utils import geometry as _geometry
    import mapanything.models.mapanything.model as _model_module

    _convert_original = _geometry.convert_ray_dirs_depth_along_ray_pose_trans_quats_to_pointmap

    def _convert_pointmap(ray_dirs, depth, cam_trans, cam_quats):
        wanted = ray_dirs.dtype
        # The helper builds its homogeneous pose matrix with torch.eye, which
        # follows the process default dtype rather than the inputs.
        previous = torch.get_default_dtype()
        torch.set_default_dtype(wanted)
        try:
            return _convert_original(
                ray_dirs,
                depth.to(wanted),
                cam_trans.to(wanted),
                cam_quats.to(wanted),
            )
        finally:
            torch.set_default_dtype(previous)

    _geometry.convert_ray_dirs_depth_along_ray_pose_trans_quats_to_pointmap = _convert_pointmap
    _model_module.convert_ray_dirs_depth_along_ray_pose_trans_quats_to_pointmap = _convert_pointmap

    # Postprocessing denormalises the predicted RGB with numpy, which has no
    # bfloat16 support, so hand it float32 imagery.
    from mapanything.utils import image as _image_utils
    import mapanything.utils.inference as _inference_utils

    _rgb_original = _image_utils.rgb

    def _rgb_float(ftensor, data_norm_type):
        return _rgb_original(ftensor.to(torch.float32), data_norm_type)

    _image_utils.rgb = _rgb_float
    _inference_utils.rgb = _rgb_float

    # Postprocessing also converts predictions straight to numpy, which has no
    # bfloat16 type. Widen on the way out instead of touching each call site.
    _numpy_original = torch.Tensor.numpy

    def _numpy(self, *args, **kwargs):
        source = self.float() if self.dtype is torch.bfloat16 else self
        return _numpy_original(source, *args, **kwargs)

    torch.Tensor.numpy = _numpy

    # The model expects images already normalised the way its DINOv2 encoder was
    # trained; raw 0-255 tensors would be silently out of distribution.
    from uniception.models.encoders.image_normalizations import IMAGE_NORMALIZATION_DICT

    norm = IMAGE_NORMALIZATION_DICT["dinov2"]
    mean = norm.mean.view(1, 3, 1, 1)
    std = norm.std.view(1, 3, 1, 1)

    views = []
    for rgb, k, pose in zip(rgb_list, intr_list, pose_list):
        image_t = torch.from_numpy(rgb).permute(2, 0, 1).unsqueeze(0).to(dtype) / 255.0
        image_t = ((image_t - mean.to(dtype)) / std.to(dtype)).to(dtype)
        # Calibration is passed as solved camera poses only. Supplying intrinsics
        # as well pushes the view through the fused-geometry encoders, whose own
        # float32 buffers clash with the bf16 model; poses carry the same
        # geometry through a path that stays consistent.
        views.append({
            "img": image_t,
            "data_norm_type": ["dinov2"],
            "camera_poses": torch.from_numpy(pose).unsqueeze(0).to(dtype),
            "is_metric_scale": torch.tensor([False]),
        })

    with torch.no_grad():
        predictions = model.infer(
            views,
            memory_efficient_inference=True,
            minibatch_size=1,
            use_amp=True,
            amp_dtype="bf16",
            apply_mask=True,
            mask_edges=True,
            apply_confidence_mask=False,
            ignore_depth_inputs=True,
            ignore_depth_scale_inputs=True,
            ignore_pose_scale_inputs=True,
        )

    all_points, all_colours = [], []
    per_view = []
    predicted_centres = []
    predicted_poses = []
    for pred, rgb, name, (uw, uh) in zip(predictions, rgb_list, names, valid_sizes):
        pts = pred["pts3d"]
        if pts.dim() == 4:
            pts = pts[0]
        pts = pts.detach().float().cpu().numpy().reshape(-1, 3)
        height, width = rgb.shape[0], rgb.shape[1]
        # Exclude right/bottom patch-size padding pixels.
        ys_grid, xs_grid = np.mgrid[0:height, 0:width]
        valid_mask = ((xs_grid < uw) & (ys_grid < uh)).reshape(-1)
        if "mask" in pred:
            mask_arr = np.squeeze(pred["mask"].detach().cpu().numpy())
            if mask_arr.shape == (height, width):
                valid_mask &= mask_arr.reshape(-1).astype(bool)
            elif mask_arr.size == height * width:
                valid_mask &= mask_arr.reshape(-1).astype(bool)
        # MapAnything zeroes out masked pixels in pts3d; drop any origin zeros too.
        valid_mask &= np.isfinite(pts).all(axis=1) & (np.linalg.norm(pts, axis=1) > 1e-6)
        if "conf" in pred and valid_mask.any():
            conf_arr = pred["conf"].detach().float().cpu().numpy().reshape(-1)
            if conf_arr.shape[0] == height * width:
                thresh = float(np.percentile(conf_arr[valid_mask], 15))
                valid_mask &= conf_arr >= thresh
        pts = pts[valid_mask]
        flat_rgb = rgb.reshape(-1, 3)[valid_mask]
        if len(pts) == 0:
            continue
        all_points.append(pts)
        all_colours.append(flat_rgb.astype(np.uint8))
        per_view.append({"name": name, "points": int(len(pts))})
        centre = pred.get("cam_trans")
        if centre is not None:
            centre = centre.detach().float().cpu().numpy().reshape(-1, 3)
            predicted_centres.append(centre[0])
        cam_pose = pred.get("camera_poses")
        if cam_pose is not None:
            predicted_poses.append(cam_pose[0].detach().float().cpu().numpy())

    if not all_points:
        _fail(5, "MapAnything produced no masked geometry")

    points = np.concatenate(all_points, axis=0)
    colours = np.concatenate(all_colours, axis=0)
    finite = np.isfinite(points).all(axis=1)
    points, colours = points[finite], colours[finite]

    stride = max(1, int(np.ceil(len(points) / float(spec.get("max_points", 400000)))))
    points, colours = points[::stride], colours[::stride]

    # Put the prediction into the solved COLMAP frame. When camera centres are
    # nearly collinear (e.g. walking straight along a wall/wagon), Umeyama on
    # centres alone leaves roll around the track ambiguous; adding orientation
    # anchors (forward + up) locks all 3 rotation axes cleanly.
    alignment = {"status": "skipped", "reason": "no target camera centres supplied"}
    targets = np.asarray(
        [np.asarray(v["pose_c2w"], dtype=np.float64)[:3, 3] for v in entries], dtype=np.float64
    )
    if len(predicted_centres) == len(targets) and len(targets) >= 2:
        source = np.asarray(predicted_centres, dtype=np.float64)
        targets_extent = float(np.linalg.norm(targets.max(axis=0) - targets.min(axis=0)))
        if len(predicted_poses) == len(entries):
            source_extent = max(float(np.linalg.norm(source.max(axis=0) - source.min(axis=0))), 1e-6)
            target_scale_est = max(targets_extent, 1e-6)
            src_anchors, dst_anchors = [], []
            for sp, ent in zip(predicted_poses, entries):
                tp = np.asarray(ent["pose_c2w"], dtype=np.float64)
                sc, sr = sp[:3, 3].astype(np.float64), sp[:3, :3].astype(np.float64)
                tc, tr = tp[:3, 3], tp[:3, :3]
                src_anchors.extend([sc, sc + 0.2 * source_extent * sr[:, 2], sc - 0.2 * source_extent * sr[:, 1]])
                dst_anchors.extend([tc, tc + 0.2 * target_scale_est * tr[:, 2], tc - 0.2 * target_scale_est * tr[:, 1]])
            _, rot, _, _ = _umeyama(np.asarray(src_anchors), np.asarray(dst_anchors))
            # Fit scale and translation strictly on camera centres with fixed rot.
            rot_src = source @ rot.T
            mu_rs = rot_src.mean(axis=0)
            mu_t = targets.mean(axis=0)
            var_rs = float(((rot_src - mu_rs) ** 2).sum())
            # If COLMAP collapsed the selected camera centres onto one point,
            # Umeyama scale shrinks MapAnything down to millimeters. Keep
            # MapAnything's own metric scale (scale=1.0) in that case.
            target_med_spread = float(np.median(np.linalg.norm(targets - np.median(targets, axis=0), axis=1)))
            degenerate_track = (var_rs <= 1e-9) or (target_med_spread < 0.02 * source_extent)
            if degenerate_track:
                scale = 1.0
                align_note = "COLMAP camera track degenerate; rotation-aligned at MapAnything metric scale"
            else:
                scale = float(((targets - mu_t) * (rot_src - mu_rs)).sum() / var_rs)
                if scale < 0.02 or scale > 50.0:
                    scale = 1.0
                    align_note = "fitted scale out of bounds; kept MapAnything metric scale"
                else:
                    align_note = "rigid alignment to the solved camera track; scale is fitted, not measured"
            trans = mu_t - scale * mu_rs
            residual = float(np.sqrt((((rot_src * scale + trans) - targets) ** 2).sum(axis=1).mean()))
        else:
            scale, rot, trans, residual = _umeyama(source, targets)
            align_note = "rigid alignment to the solved camera track; scale is fitted, not measured"
        points = (points.astype(np.float64) * scale) @ rot.T + trans
        alignment = {
            "status": "ok",
            "method": "umeyama_pose_anchored" if len(predicted_poses) == len(entries) else "umeyama_on_camera_centres",
            "scale": float(scale),
            "rms_residual": float(residual),
            # A residual in reconstruction units means nothing on its own: the
            # sparse cloud fixes the unit. Relative to the camera-track extent it
            # says how well the fit really sits, and that is what gets shown.
            "rms_relative": float(residual / max(targets_extent, 1e-9)),
            "note": align_note,
        }

    out_ply = Path(spec["out_ply"])
    out_ply.parent.mkdir(parents=True, exist_ok=True)
    write_ply(out_ply, points.astype(np.float32), colours)

    diag = float(np.linalg.norm(points.max(axis=0) - points.min(axis=0))) if len(points) else 0.0
    report = {
        "ok": True,
        "device": device,
        "views": len(predictions),
        "points": int(len(points)),
        "diagonal": diag,
        "per_view": per_view,
        "method": "mapanything_apache",
        "georeferenced": False,
        "alignment": alignment,
    }
    Path(spec["out_report"]).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report))


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        traceback.print_exc()
        _fail(1, "worker crashed", traceback.format_exc())
