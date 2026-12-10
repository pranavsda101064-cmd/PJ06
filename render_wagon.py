
"""Render a synthetic wagon-side capture with genuine parallax (v3).

Layers: body/underframe plane at z=0, wheel discs at z=0.45, bogie hardware at
z=0.90. Camera translates along the train so each layer shifts by a different
amount - real parallax for structure-from-motion.

Synthetic subject, stated as such everywhere; the textures are crops of the
supplied photograph so matching sees real detail, not flat colour.
"""
import os
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

SRC = r"C:\Users\ROG\.deepai-code\userdata\attachments\b37cfacc-b85c-4bc2-a00b-571df11ef8c6-06621b07-ad60-48d7-8291-702ffde59610.jpg"
OUT = r"D:\Hackthon\PJ06\shots"
W, H = 960, 540
F = 620.0
CAM_Z = 6.0

os.makedirs(OUT, exist_ok=True)


def noise(im, amount, seed):
    rng = np.random.default_rng(seed)
    a = np.asarray(im.convert("RGB")).astype(np.int16)
    n = rng.normal(0, amount, a.shape[:2])[..., None]
    return Image.fromarray(np.clip(a + n, 0, 255).astype(np.uint8))


def body_texture():
    img = Image.new("RGB", (2048, 820), (232, 196, 60))
    d = ImageDraw.Draw(img)
    rng = np.random.default_rng(7)
    for i in range(0, 2048, 128):
        shade = int(226 + rng.integers(-8, 9))
        d.rectangle([i, 0, i + 126, 470], fill=(shade, int(shade * 0.845), 52))
    for y in (40, 470):
        for x in range(20, 2048, 34):
            d.ellipse([x, y, x + 6, y + 6], fill=(150, 120, 40))
    d.rectangle([0, 470, 2048, 700], fill=(46, 48, 50))
    d.rectangle([0, 470, 2048, 486], fill=(120, 104, 60))
    d.rectangle([0, 700, 2048, 820], fill=(120, 126, 130))
    for _ in range(2600):
        x = int(rng.integers(0, 2048)); y = int(rng.integers(700, 820))
        r = int(rng.integers(2, 7)); g = int(rng.integers(80, 165))
        d.ellipse([x, y, x + r, y + r], fill=(g, g + 4, g + 6))
    for _ in range(320):
        x = int(rng.integers(0, 2048)); y = int(rng.integers(486, 700))
        w = int(rng.integers(3, 26)); h = int(rng.integers(2, 9)); c = int(rng.integers(70, 120))
        d.rectangle([x, y, x + w, y + h], fill=(c, int(c * 0.8), int(c * 0.6)))
    return noise(img, 6, 3)


def circle_tex(photo, box, size, seed):
    base = noise(photo.crop(box).resize((size, size), Image.LANCZOS), 6, seed)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse([2, 2, size - 3, size - 3], fill=255)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(base, (0, 0))
    out.putalpha(mask.filter(ImageFilter.GaussianBlur(1.0)))
    return out


def block_tex(photo, box, size, seed):
    base = noise(photo.crop(box).resize(size, Image.LANCZOS), 6, seed)
    mask = Image.new("L", size, 255)
    mask = mask.filter(ImageFilter.GaussianBlur(2))
    out = Image.new("RGBA", size, (0, 0, 0, 0))
    out.paste(base, (0, 0))
    out.putalpha(mask)
    return out


def render(name, cam, plan):
    canvas = Image.new("RGB", (W, H), (238, 238, 234))
    for z, tex, (x0, x1, y0, y1) in sorted(plan, key=lambda item: item[0]):
        d = CAM_Z - z
        left = F * (x0 - cam[0]) / d + W / 2
        right = F * (x1 - cam[0]) / d + W / 2
        top = H / 2 - F * (y1 - cam[1]) / d
        bottom = H / 2 - F * (y0 - cam[1]) / d
        w = max(2, int(round(right - left)))
        h = max(2, int(round(bottom - top)))
        scaled = tex.resize((w, h), Image.LANCZOS)
        mask = scaled if scaled.mode == "RGBA" else None
        canvas.paste(scaled, (int(round(left)), int(round(top))), mask)
    canvas = canvas.filter(ImageFilter.GaussianBlur(0.3))
    rng = np.random.default_rng(abs(hash(name)) % 10000)
    arr = np.asarray(canvas).astype(np.int16) + rng.normal(0, 2.0, (H, W, 1))
    Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)).save(os.path.join(OUT, name))


photo = Image.open(SRC).convert("RGB")
body = body_texture()
wheel_l = circle_tex(photo, (92, 230, 232, 370), 320, 21)
wheel_r = circle_tex(photo, (475, 230, 615, 370), 320, 22)
spring_l = block_tex(photo, (35, 175, 235, 335), (400, 320), 31)
spring_r = block_tex(photo, (458, 165, 658, 325), (400, 320), 32)

plan = [(0.0, body, (-3.6, 3.6, 0.0, 2.4))]
for bx, wl, wr, sl, sr in ((1.55, wheel_l, wheel_r, spring_l, spring_r),
                           (-1.55, wheel_l, wheel_r, spring_l, spring_r)):
    plan.append((0.45, wl, (bx - 0.60, bx + 0.20, 0.12, 0.92)))
    plan.append((0.45, wr, (bx + 0.20, bx + 1.00, 0.12, 0.92)))
    plan.append((0.90, sl, (bx - 1.10, bx - 0.62, 0.42, 0.86)))
    plan.append((0.90, sr, (bx + 0.62, bx + 1.10, 0.42, 0.86)))

rng = np.random.default_rng(2024)
for i in range(20):
    t = i / 19.0
    render("view_%02d.png" % i, (-1.2 + 2.4 * t + rng.normal(0, 0.015), 1.20 + rng.normal(0, 0.012)), plan)
print("rendered 20 views")

