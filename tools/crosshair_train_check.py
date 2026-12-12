"""Run the detector over the screenshots in a folder (full-screen captures).
Run: python crosshair_train_check.py "C:/path/to/folder" [zone]
Crops the capture square around the screen middle (like the live tool does),
prints what is found per file, and writes a contact sheet to _sheet.png."""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import glob, os, sys, time
import numpy as np
from PIL import Image, ImageDraw
import reticle_overlay as ro
folder = sys.argv[1]
files = sorted(glob.glob(os.path.join(folder, "*.png")))
tiles = []
for f in files:
    im = Image.open(f).convert("RGB"); W, H = im.size
    sz = ro.Sizes(H, zone=int(sys.argv[2]) if len(sys.argv) > 2 else None)
    half = sz.capture // 2; cx, cy = W // 2, H // 2
    crop = im.crop((cx - half, cy - half, cx + half, cy + half)); rgb = np.asarray(crop)
    fr = np.empty(rgb.shape[:2] + (4,), np.uint8)
    fr[..., 0], fr[..., 1], fr[..., 2], fr[..., 3] = rgb[..., 2], rgb[..., 1], rgb[..., 0], 255
    ro.PREV[0] = ""; ro.SCOPE_LAST[0] = None
    hit = None; t = time.perf_counter()
    for k in range(2):
        ro.CALLS[0] = k
        hit = ro.find_reticle(fr, sz, None, min_score=0.4, free=True, dots=True)
        if hit: break
    ms = (time.perf_counter() - t) * 1000
    h2 = sz.capture // 2
    desc = "none" if hit is None else f"({hit[0]-h2:+.1f},{hit[1]-h2:+.1f}) s={hit[2]:.2f} {ro.KIND[0]}"
    print(f"{os.path.basename(f)[-18:-4]} {W}x{H}  {desc}  {ms:.0f} ms")
    big = crop.resize((crop.width * 2, crop.height * 2), Image.NEAREST); d = ImageDraw.Draw(big)
    if hit:
        x, y = hit[0] * 2, hit[1] * 2
        d.line((x - 18, y, x - 6, y), fill=(0, 255, 255)); d.line((x + 6, y, x + 18, y), fill=(0, 255, 255))
        d.line((x, y - 18, x, y - 6), fill=(0, 255, 255)); d.line((x, y + 6, x, y + 18), fill=(0, 255, 255))
    d.text((4, 4), os.path.basename(f)[-12:-4], fill=(255, 255, 0))
    tiles.append(big)
if tiles:
    tw, th = tiles[0].size; cols = 3; rows = (len(tiles) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * tw, rows * th))
    for i, t_ in enumerate(tiles): sheet.paste(t_, ((i % cols) * tw, (i // cols) * th))
    sheet.save(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "_sheet.png")); print("sheet", sheet.size)
