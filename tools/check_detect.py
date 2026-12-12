"""Check both reticle detectors on the three game screenshots.

For each shot the tool pretends the screen center is offset from the reticle,
like a Tweak Zone move, and then reports where each detector puts the crosshair.
A marked picture is written to the temp folder so the result can be looked at.

Run:  python check_detect.py
"""

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import os
import tempfile
import time

import numpy as np
from PIL import Image, ImageDraw

from reticle_overlay import Detector, Sizes, find_reticle

SHOTS = [
    ("img1", ".cloud-attachments/e7b034e63f9b7b23c3947257573050739680feaea782ab8c1ced6dd1bfd9bfd0.webp", (653, 348)),
    ("img2", ".cloud-attachments/8e4d33f1557d92dec1f4fce05d4f9c77aeabe1957e17272ff68beb2d72d3eb6b.webp", (349, 217)),
    ("img3", ".cloud-attachments/dc0af84e484c8d83649d9e03b2c2e48be18c65a8b001697a5795d32fb6219d18.webp", (322, 110)),
]

OFFSET = (48, -40)   # pretend the camera center sits here, away from the reticle
ZOOM = 3
sz = Sizes(1080)
half = sz.capture // 2
out_dir = tempfile.gettempdir()


def to_frame(img, cx, cy):
    crop = img.crop((cx - half, cy - half, cx + half, cy + half))
    rgb = np.asarray(crop.convert("RGB"))
    frame = np.empty((rgb.shape[0], rgb.shape[1], 4), np.uint8)
    frame[:, :, 0] = rgb[:, :, 2]
    frame[:, :, 1] = rgb[:, :, 1]
    frame[:, :, 2] = rgb[:, :, 0]
    frame[:, :, 3] = 255
    return frame, crop


for name, path, want in SHOTS:
    img = Image.open(path)
    cam = (want[0] + OFFSET[0], want[1] + OFFSET[1])
    frame, crop = to_frame(img, cam[0], cam[1])
    region = {"left": cam[0] - half, "top": cam[1] - half,
              "width": sz.capture, "height": sz.capture}

    t0 = time.perf_counter()
    got2 = find_reticle(frame, sz, None)
    t2 = (time.perf_counter() - t0) * 1000.0

    det = Detector(sz)
    t0 = time.perf_counter()
    got3 = det.detect(frame, region)
    t3 = (time.perf_counter() - t0) * 1000.0

    print(f"{name}: reticle at ({want[0]},{want[1]})")
    found = {}
    for label, got, ms in (("v2", got2, t2), ("v3", got3, t3)):
        if got is None:
            print(f"  {label}: not found ({ms:.1f} ms)")
            found[label] = None
            continue
        ix = cam[0] + got[0] - half
        iy = cam[1] + got[1] - half
        err = ((ix - want[0]) ** 2 + (iy - want[1]) ** 2) ** 0.5
        print(f"  {label}: error {err:.1f} px, score {got[2]:.2f} ({ms:.1f} ms)")
        found[label] = (ix, iy)
    if det.model.off is not None:
        print(f"  pattern saved: {det.model.off.shape[0]} points")

    big = crop.resize((crop.width * ZOOM, crop.height * ZOOM), Image.NEAREST)
    d = ImageDraw.Draw(big)
    # yellow = where the tool thinks the camera center is
    cxp = (OFFSET[0] + half) * ZOOM
    cyp = (OFFSET[1] + half) * ZOOM
    d.ellipse([cxp - 6, cyp - 6, cxp + 6, cyp + 6], outline=(255, 220, 0), width=2)
    # red = v2 result, green = v3 result
    for label, color in (("v2", (255, 0, 0)), ("v3", (0, 255, 90))):
        p = found[label]
        if p is None:
            continue
        fx_ = (p[0] - cam[0] + half) * ZOOM
        fy_ = (p[1] - cam[1] + half) * ZOOM
        d.line([(fx_ - 26, fy_), (fx_ + 26, fy_)], fill=color, width=2)
        d.line([(fx_, fy_ - 26), (fx_, fy_ + 26)], fill=color, width=2)
    out = os.path.join(out_dir, f"check_{name}.png")
    big.save(out)
    print("  marked:", out, "(red v2, green v3)")
