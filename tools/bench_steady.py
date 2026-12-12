"""Per-frame detect cost while locked (steady tracking), per recorded frame.
Run: python bench_steady.py"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import glob, os, time
import numpy as np
from PIL import Image
import reticle_overlay as ro
sz = ro.Sizes(1080)
region = {"left": 960 - sz.capture // 2, "top": 540 - sz.capture // 2, "width": sz.capture, "height": sz.capture}
def load(f, down):
    rgb = np.asarray(Image.open(f).convert("RGB"))
    if down: rgb = rgb[::2, ::2]
    h, w = rgb.shape[:2]; c = sz.capture
    y0, x0 = max(0, h // 2 - c // 2), max(0, w // 2 - c // 2)
    rgb = rgb[y0:y0 + c, x0:x0 + c]
    fr = np.empty(rgb.shape[:2] + (4,), np.uint8)
    fr[..., 0], fr[..., 1], fr[..., 2], fr[..., 3] = rgb[..., 2], rgb[..., 1], rgb[..., 0], 255
    return fr
files = [(f, False) for f in sorted(glob.glob("snaps_match*/*_small.png") + glob.glob("snaps/*_small.png"))] + [(f, True) for f in sorted(glob.glob("samples/*_f0.png"))]
rows = []
for f, d in files:
    fr = load(f, d); det = ro.Detector(sz, learn=False)
    hit = None
    for _ in range(4): hit = det.detect(fr, region, None if hit is None else (hit[0], hit[1]), hit is not None, None)
    if hit is None: continue
    last = (hit[0], hit[1]); t = time.perf_counter(); n = 30
    for _ in range(n): hit = det.detect(fr, region, last, True, None)
    rows.append(((time.perf_counter() - t) / n * 1000, os.path.basename(f)[:26], round(hit[2], 2) if hit else None))
rows.sort(reverse=True)
print("locked frames:", len(rows), " mean %.1f ms  max %.1f ms" % (np.mean([r[0] for r in rows]), rows[0][0]))
for r in rows[:6]: print("  %.1f ms  %s  score %s" % r)
