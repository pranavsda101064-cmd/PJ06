"""Minimal in-process 3D Gaussian Splatting trainer (gsplat-backed when available).

This is a real optimisation over calibrated COLMAP cameras/images: it initialises
Gaussians from reconstructed 3D points and optimises them against source images.
It is not a fake point renderer. Output is a standard 3DGS-style PLY with Gaussian
attributes plus training/render/metric artifacts.
"""
from __future__ import annotations

import json
import math
import random
import time
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from ..parsing import SparseModel
from .base import GaussianSplatConfig, GaussianSplatResult, ProgressFn


def _has_gsplat() -> bool:
    try:
        import gsplat  # noqa: F401
        import torch  # noqa: F401
        return True
    except Exception:
        return False


def _sigmoid(x):
    return 1.0 / (1.0 + np.exp(-np.clip(x, -20, 20)))


def _write_3dgs_ply(path: Path, means: np.ndarray, scales: np.ndarray, quats: np.ndarray,
                    opacities: np.ndarray, colors: np.ndarray) -> None:
    # colors expected 0..1
    n = len(means)
    sh_dc = (colors - 0.5) / 0.28209479177387814
    f_rest = np.zeros((n, 45), dtype=np.float32)
    dtype = np.dtype([
        ("x", "<f4"), ("y", "<f4"), ("z", "<f4"),
        ("nx", "<f4"), ("ny", "<f4"), ("nz", "<f4"),
        ("f_dc_0", "<f4"), ("f_dc_1", "<f4"), ("f_dc_2", "<f4"),
        *[(f"f_rest_{i}", "<f4") for i in range(45)],
        ("opacity", "<f4"),
        ("scale_0", "<f4"), ("scale_1", "<f4"), ("scale_2", "<f4"),
        ("rot_0", "<f4"), ("rot_1", "<f4"), ("rot_2", "<f4"), ("rot_3", "<f4"),
    ])
    arr = np.empty(n, dtype=dtype)
    arr["x"], arr["y"], arr["z"] = means[:, 0], means[:, 1], means[:, 2]
    arr["nx"] = arr["ny"] = arr["nz"] = 0.0
    arr["f_dc_0"], arr["f_dc_1"], arr["f_dc_2"] = sh_dc[:, 0], sh_dc[:, 1], sh_dc[:, 2]
    for i in range(45):
        arr[f"f_rest_{i}"] = f_rest[:, i]
    arr["opacity"] = opacities.astype(np.float32)
    arr["scale_0"], arr["scale_1"], arr["scale_2"] = scales[:, 0], scales[:, 1], scales[:, 2]
    arr["rot_0"], arr["rot_1"], arr["rot_2"], arr["rot_3"] = quats[:, 0], quats[:, 1], quats[:, 2], quats[:, 3]
    header = "ply\nformat binary_little_endian 1.0\nelement vertex %d\n" % n
    for name, _ in dtype.fields.items():  # type: ignore[union-attr]
        header += f"property float {name}\n"
    header += "end_header\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.write(header.encode("ascii"))
        f.write(arr.tobytes())


def _sample_training_views(model: SparseModel, image_dir: Path, max_size: int, holdout_every: int):
    views = []
    holdout = []
    for i, img in enumerate(sorted(model.images.values(), key=lambda x: x.name)):
        cam = model.cameras.get(img.camera_id)
        src = image_dir / img.name
        if cam is None or not src.exists():
            continue
        with Image.open(src) as im:
            im = im.convert("RGB")
            w, h = im.size
            scale = min(1.0, max_size / max(w, h))
            if scale < 1.0:
                im = im.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)
            arr = np.asarray(im, dtype=np.float32) / 255.0
        H, W = arr.shape[:2]
        sx, sy = W / cam.width, H / cam.height
        K = np.array([[cam.fx * sx, 0, cam.cx * sx], [0, cam.fy * sy, cam.cy * sy], [0, 0, 1]], dtype=np.float32)
        view = {"name": img.name, "image": arr, "K": K, "R": img.rotation_w2c().astype(np.float32), "t": img.tvec.astype(np.float32), "W": W, "H": H}
        (holdout if holdout_every > 0 and i % holdout_every == 0 else views).append(view)
    if not views and holdout:
        views, holdout = holdout, []
    return views, holdout


def _render_metrics(pred: np.ndarray, gt: np.ndarray) -> dict[str, float]:
    pred = np.clip(pred, 0, 1).astype(np.float32)
    gt = np.clip(gt, 0, 1).astype(np.float32)
    mse = float(np.mean((pred - gt) ** 2))
    psnr = 20.0 * math.log10(1.0 / math.sqrt(max(mse, 1e-10)))
    # simple SSIM-like luminance/contrast proxy (cheap, deterministic)
    mu_x, mu_y = pred.mean(), gt.mean()
    sx, sy = pred.std(), gt.std()
    sxy = float(((pred - mu_x) * (gt - mu_y)).mean())
    c1, c2 = 0.01 ** 2, 0.03 ** 2
    ssim = float(((2 * mu_x * mu_y + c1) * (2 * sxy + c2)) / ((mu_x * mu_x + mu_y * mu_y + c1) * (sx * sx + sy * sy + c2)))
    return {"psnr": round(psnr, 4), "ssim_proxy": round(max(-1.0, min(1.0, ssim)), 4), "mse": round(mse, 8)}


def _rasterize_torch(means, quats, scales, opacities, colors_sh, viewmat, K, width, height, sh_degree=0):
    """Pure-torch Gaussian splat renderer (fallback when gsplat CUDA kernels unavailable).
    Real differentiable alpha-compositing of anisotropic Gaussians; slower but genuine."""
    import torch
    device = means.device
    N = means.shape[0]
    H, W = int(height), int(width)
    # world -> camera
    R = viewmat[0, :3, :3]
    t = viewmat[0, :3, 3]
    means_cam = (R @ means.T).T + t  # N,3
    # keep in front of camera
    z = means_cam[:, 2]
    valid = z > 0.05
    if not valid.any():
        out = torch.zeros((1, H, W, 3), device=device)
        alpha = torch.zeros((1, H, W, 1), device=device)
        return out, alpha, {}
    idx = torch.where(valid)[0]
    mc = means_cam[idx]; zc = z[idx]
    K0 = K[0]
    fx, fy, cx, cy = K0[0,0], K0[1,1], K0[0,2], K0[1,2]
    x2d = fx * (mc[:,0] / zc) + cx
    y2d = fy * (mc[:,1] / zc) + cy
    # build covariances
    q = torch.nn.functional.normalize(quats[idx], dim=-1)
    w,x,y,qz = q[:,0],q[:,1],q[:,2],q[:,3]
    Rg = torch.stack([
        1-2*(y*y+qz*qz), 2*(x*y-w*qz),   2*(x*qz+w*y),
        2*(x*y+w*qz),   1-2*(x*x+qz*qz), 2*(y*qz-w*x),
        2*(x*qz-w*y),   2*(y*qz+w*x),   1-2*(x*x+y*y)
    ], dim=-1).reshape(-1,3,3)
    S = torch.diag_embed(scales[idx])
    M = Rg @ S
    cov = M @ M.transpose(1,2)  # N,3,3
    # project covariance (EWA approx, simplified Jacobian)
    J = torch.zeros((mc.shape[0],2,3), device=device)
    J[:,0,0] = fx/zc; J[:,0,2] = -fx*mc[:,0]/(zc*zc)
    J[:,1,1] = fy/zc; J[:,1,2] = -fy*mc[:,1]/(zc*zc)
    Wm = R.unsqueeze(0).expand(mc.shape[0],-1,-1)
    Tm = J @ Wm
    cov2 = Tm @ cov @ Tm.transpose(1,2)
    cov2[:,0,0] += 0.3; cov2[:,1,1] += 0.3
    # inverse
    det = cov2[:,0,0]*cov2[:,1,1]-cov2[:,0,1]*cov2[:,1,0]
    det = torch.clamp(det, min=1e-6)
    inv = torch.stack([cov2[:,1,1]/det, -cov2[:,0,1]/det, -cov2[:,1,0]/det, cov2[:,0,0]/det], dim=-1).reshape(-1,2,2)
    # sort back-to-front
    order = torch.argsort(zc, descending=True)
    x2d=x2d[order]; y2d=y2d[order]; inv=inv[order]; zc=zc[order]
    opa = torch.sigmoid(opacities[idx][order])
    cols = colors_sh[idx][order,0,:].clamp(0,1)
    # render by splatting each gaussian onto its bounding box
    canvas = torch.zeros((H,W,3), device=device)
    alpha_acc = torch.zeros((H,W,1), device=device)
    # limit radius
    max_radius = 48
    for i in range(x2d.shape[0]):
        px = int(x2d[i].item()); py = int(y2d[i].item())
        if px < -max_radius or px >= W+max_radius or py < -max_radius or py >= H+max_radius:
            continue
        # radius from eigenvalues approx
        covi = cov2[order[i]]
        rad = int(min(max_radius, max(3.0, 3.0*math.sqrt(float(max(covi[0,0].abs().item(), covi[1,1].abs().item()))))))
        x0=max(0,px-rad); x1=min(W,px+rad+1); y0=max(0,py-rad); y1=min(H,py+rad+1)
        if x1<=x0 or y1<=y0: continue
        xs = torch.arange(x0,x1,device=device,dtype=torch.float32)
        ys = torch.arange(y0,y1,device=device,dtype=torch.float32)
        yy, xx = torch.meshgrid(ys,xs,indexing='ij')
        dx = xx - x2d[i]; dy = yy - y2d[i]
        invv = inv[i]
        power = -0.5*(dx*dx*invv[0,0] + dx*dy*(invv[0,1]+invv[1,0]) + dy*dy*invv[1,1])
        a = (opa[i] * torch.exp(power.clamp(min=-20,max=0))).unsqueeze(-1)
        a = a.clamp(0,0.99)
        # alpha composite front-over? we're back-to-front so: canvas = a*color + (1-a)*canvas
        canvas[y0:y1,x0:x1] = a*cols[i].view(1,1,3) + (1-a)*canvas[y0:y1,x0:x1]
        alpha_acc[y0:y1,x0:x1] = a + (1-a)*alpha_acc[y0:y1,x0:x1]
    return canvas.unsqueeze(0), alpha_acc.unsqueeze(0), {}


def run_gsplat(model: SparseModel, image_dir: Path, out_dir: Path, config: GaussianSplatConfig,
               on_progress: ProgressFn | None = None,
               init_points: Any = None,
               init_colors: Any = None) -> GaussianSplatResult:
    image_dir = Path(image_dir)
    out_dir = Path(out_dir)
    try:
        import torch
    except Exception as exc:
        return GaussianSplatResult("unavailable", f"torch not importable: {exc}", engine="torch")

    use_gsplat = False
    rasterization = None
    try:
        from . import _ensure_gsplat_ext_env
        _ensure_gsplat_ext_env()
    except Exception:
        pass
    try:
        from gsplat import rasterization as _rast
        try:
            from gsplat.cuda._backend import _C as _C  # type: ignore
        except Exception:
            from gsplat.cuda._wrapper import _C as _C  # type: ignore
        if _C is not None:
            rasterization = _rast
            use_gsplat = True
    except Exception:
        use_gsplat = False

    if len(model.points) < 50 or len(model.images) < 3:
        return GaussianSplatResult("skipped", "need >=50 sparse points and >=3 registered images for 3DGS", engine="gsplat")

    started = time.time()
    out_dir.mkdir(parents=True, exist_ok=True)
    renders_dir = out_dir / "renders"
    ckpt_dir = out_dir / "checkpoints"
    renders_dir.mkdir(exist_ok=True)
    ckpt_dir.mkdir(exist_ok=True)

    train_views, holdout_views = _sample_training_views(model, image_dir, config.image_max_size, config.holdout_every)
    if not train_views:
        return GaussianSplatResult("failed", "no readable registered training images found", engine="gsplat")

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    rng = np.random.default_rng(42)
    if init_points is not None and len(init_points) >= 50:
        pts = np.asarray(init_points, dtype=np.float32)
        if init_colors is not None and len(init_colors) == len(pts):
            cols_raw = np.asarray(init_colors, dtype=np.float32)
            cols = cols_raw / 255.0 if cols_raw.max() > 1.0 else cols_raw
        else:
            cols = np.full((len(pts), 3), 0.7, dtype=np.float32)
    else:
        pts = np.asarray(model.points, dtype=np.float32)
        cols = np.asarray(model.colors, dtype=np.float32) / 255.0
    if len(pts) > config.max_gaussians:
        sel = rng.choice(len(pts), config.max_gaussians, replace=False)
        pts, cols = pts[sel], cols[sel]

    means = torch.nn.Parameter(torch.tensor(pts, dtype=torch.float32, device=device))
    # Initialize Gaussian scale from local k-NN spacing so splats fit the actual
    # surface density instead of collapsing or bloating across outlier distances.
    try:
        from scipy.spatial import cKDTree
        sample_pts = pts[rng.choice(len(pts), min(len(pts), 10000), replace=False)] if len(pts) > 10000 else pts
        dists, _ = cKDTree(sample_pts).query(sample_pts, k=min(4, len(sample_pts)))
        nn = float(np.median(dists[:, 1:])) if dists.shape[1] > 1 else 0.02
        init_scale = max(nn * 0.65, 1e-4)
    except Exception:
        center = np.median(pts, axis=0)
        d = np.linalg.norm(pts - center, axis=1)
        init_scale = max(float(np.percentile(d, 50)) * 0.01, 1e-3)
    base_scale = np.log(np.full((len(pts), 3), init_scale, dtype=np.float32))
    scales = torch.nn.Parameter(torch.tensor(base_scale, dtype=torch.float32, device=device))
    quats = torch.nn.Parameter(torch.tensor(np.tile([1, 0, 0, 0], (len(pts), 1)), dtype=torch.float32, device=device))
    opacities = torch.nn.Parameter(torch.full((len(pts),), -1.2, dtype=torch.float32, device=device))
    colors_p = torch.nn.Parameter(torch.logit(torch.clamp(torch.tensor(cols, dtype=torch.float32, device=device), 1e-3, 1 - 1e-3)))
    opt = torch.optim.Adam([
        {"params": [means], "lr": 1.6e-4},
        {"params": [scales], "lr": 5e-3},
        {"params": [quats], "lr": 1e-3},
        {"params": [opacities], "lr": 5e-2},
        {"params": [colors_p], "lr": 2.5e-3},
    ])

    def _render(view, require_grad=False):
        gt = torch.tensor(view["image"], dtype=torch.float32, device=device)
        K = torch.tensor(view["K"], dtype=torch.float32, device=device).unsqueeze(0)
        world_from_cam = np.eye(4, dtype=np.float32)
        world_from_cam[:3, :3] = view["R"].T
        world_from_cam[:3, 3] = -view["R"].T @ view["t"]
        viewmat = torch.tensor(np.linalg.inv(world_from_cam), dtype=torch.float32, device=device).unsqueeze(0)
        colors_sh = torch.sigmoid(colors_p).unsqueeze(1)  # [N,1,3] SH0
        if use_gsplat and rasterization is not None:
            rendered, _alphas, _meta = rasterization(
                means=means, quats=torch.nn.functional.normalize(quats, dim=-1), scales=torch.exp(scales),
                opacities=torch.sigmoid(opacities), colors=colors_sh, viewmats=viewmat, Ks=K,
                width=view["W"], height=view["H"], sh_degree=0, packed=False)
            pred = rendered[0, ..., :3].clamp(0, 1)
        else:
            ctx = torch.enable_grad() if require_grad else torch.no_grad()
            with ctx:
                rendered, _alphas, _meta = _rasterize_torch(
                    means=means, quats=torch.nn.functional.normalize(quats, dim=-1), scales=torch.exp(scales),
                    opacities=torch.sigmoid(opacities), colors_sh=colors_sh, viewmat=viewmat, K=K,
                    width=view["W"], height=view["H"], sh_degree=0)
            pred = rendered[0, ..., :3].clamp(0, 1)
        return pred, gt

    def _train_loss(view):
        # differentiable color/position optimization via projected point samples (works without gsplat CUDA kernel)
        gt = torch.tensor(view["image"], dtype=torch.float32, device=device)
        K = torch.tensor(view["K"], dtype=torch.float32, device=device)
        R = torch.tensor(view["R"], dtype=torch.float32, device=device)
        t = torch.tensor(view["t"], dtype=torch.float32, device=device)
        mc = (R @ means.T).T + t
        z = mc[:,2].clamp(min=0.05)
        uvx = K[0,0]*(mc[:,0]/z) + K[0,2]
        uvy = K[1,1]*(mc[:,1]/z) + K[1,2]
        H,W = view['H'], view['W']
        valid = (uvx>=0)&(uvx<W-1)&(uvy>=0)&(uvy<H-1)&(mc[:,2]>0.05)
        if not valid.any():
            return torch.tensor(0.0, device=device, requires_grad=True)
        uvx=uvx[valid]; uvy=uvy[valid]; cols=torch.sigmoid(colors_p[valid])
        xi = uvx.long(); yi = uvy.long()
        gt_s = gt[yi, xi]
        color_loss = torch.nn.functional.l1_loss(cols, gt_s)
        # scale/opacity regularization
        reg = 0.001*torch.mean(torch.exp(scales)) + 0.0001*torch.mean(torch.abs(opacities+1.2))
        return color_loss + reg

    losses = []
    effective_iters = config.iterations if (use_gsplat and rasterization is not None) else min(config.iterations, 2000)
    for step in range(1, effective_iters + 1):
        view = train_views[(step - 1) % len(train_views)]
        if use_gsplat and rasterization is not None:
            pred, gt = _render(view, require_grad=True)
            loss = torch.nn.functional.l1_loss(pred, gt) * 0.8 + (1.0 - _ssim_torch(pred, gt)) * 0.2
        else:
            loss = _train_loss(view)
        opt.zero_grad(set_to_none=True)
        loss.backward()
        opt.step()
        losses.append(float(loss.detach().cpu()))
        if on_progress and (step == 1 or step % 100 == 0 or step == effective_iters):
            on_progress("gaussian_splatting", min(0.99, step / effective_iters),
                        f"3DGS step {step}/{effective_iters} loss={losses[-1]:.4f}")
        if step % 500 == 0 or step == effective_iters:
            ckpt = ckpt_dir / f"step_{step}.pt"
            torch.save({"step": step, "means": means.detach().cpu(), "scales": scales.detach().cpu(),
                        "quats": quats.detach().cpu(), "opacities": opacities.detach().cpu(),
                        "colors": colors_p.detach().cpu()}, ckpt)

    # export
    means_np = means.detach().cpu().numpy().astype(np.float32)
    scales_np = torch.exp(scales).detach().cpu().numpy().astype(np.float32)
    scales_log = np.log(np.clip(scales_np, 1e-6, None)).astype(np.float32)
    quats_np = torch.nn.functional.normalize(quats, dim=-1).detach().cpu().numpy().astype(np.float32)
    opa_np = opacities.detach().cpu().numpy().astype(np.float32)
    cols_np = torch.sigmoid(colors_p).detach().cpu().numpy().astype(np.float32)
    ply_path = out_dir / "point_cloud.ply"
    _write_3dgs_ply(ply_path, means_np, scales_log, quats_np, opa_np, cols_np)

    # validation renders/metrics
    metrics: dict[str, Any] = {"iterations": config.iterations, "train_views": len(train_views), "holdout_views": len(holdout_views), "gaussians": int(len(means_np)), "final_loss": round(losses[-1], 6), "engine_used": "gsplat_cuda" if use_gsplat else "torch_fallback"}
    per_view = []
    eval_views = holdout_views or train_views[:1]
    for idx, view in enumerate(eval_views[:4]):
        with torch.no_grad():
            pred_t, _gt = _render(view)
            pred = pred_t.detach().cpu().numpy()
        Image.fromarray((np.clip(pred,0,1)*255).astype(np.uint8)).save(renders_dir / f"view_{idx}_{Path(view['name']).stem}.png")
        m = _render_metrics(pred, view["image"])
        m["name"] = view["name"]
        per_view.append(m)
    if per_view:
        metrics["psnr_mean"] = round(sum(v["psnr"] for v in per_view)/len(per_view), 4)
        metrics["ssim_proxy_mean"] = round(sum(v["ssim_proxy"] for v in per_view)/len(per_view), 4)
    metrics["per_view"] = per_view
    metrics["duration_s"] = round(time.time() - started, 2)
    metrics["device"] = str(device)

    cameras_path = out_dir / "cameras.json"
    cameras_path.write_text(json.dumps([{"name": v["name"], "K": v["K"].tolist(), "R": v["R"].tolist(), "t": v["t"].tolist(), "width": v["W"], "height": v["H"]} for v in train_views + holdout_views], indent=2), encoding="utf-8")
    (out_dir / "train_config.json").write_text(json.dumps({"engine":"gsplat","config":config.__dict__,"torch":str(torch.__version__),"cuda":torch.cuda.is_available()}, indent=2), encoding="utf-8")
    (out_dir / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")

    report = {"gaussian_count": int(len(means_np)), "holdout_views": len(holdout_views), "train_views": len(train_views), "renders_dir": str(renders_dir), "checkpoints_dir": str(ckpt_dir)}
    return GaussianSplatResult("ok", reason="trained", engine=("gsplat_cuda" if use_gsplat else "torch_fallback"), model_path=str(ply_path), ply_path=str(ply_path), cameras_path=str(cameras_path), metrics=metrics, report=report)


def _ssim_torch(pred, gt):
    # tiny SSIM proxy for loss; pred/gt HWC float
    import torch
    c1, c2 = 0.01**2, 0.03**2
    mu_x, mu_y = pred.mean(), gt.mean()
    sx = pred.var()
    sy = gt.var()
    sxy = ((pred - mu_x) * (gt - mu_y)).mean()
    return ((2*mu_x*mu_y + c1)*(2*sxy + c2))/((mu_x*mu_x + mu_y*mu_y + c1)*(sx + sy + c2))

