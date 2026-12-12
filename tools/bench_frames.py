"""Hits and timing over every recorded frame. Run: python bench_frames.py"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import glob, os, sys, time
import numpy as np
from PIL import Image
import reticle_overlay as ro
sz = ro.Sizes(1080)
def load(f, down):
    rgb = np.asarray(Image.open(f).convert("RGB"))
    if down: rgb = rgb[::2, ::2]
    fr = np.empty(rgb.shape[:2] + (4,), np.uint8)
    fr[..., 0], fr[..., 1], fr[..., 2], fr[..., 3] = rgb[..., 2], rgb[..., 1], rgb[..., 0], 255
    return fr
files = [(f, False) for f in sorted(glob.glob("snaps_match*/*_small.png") + glob.glob("snaps/*_small.png"))] + \
        [(f, True) for f in sorted(glob.glob("samples/*_f*.png"))]
out, tot = [], 0.0
for f, down in files:
    fr = load(f, down); h, w = fr.shape[:2]
    t = time.perf_counter()
    for _ in range(3): hit = ro.find_reticle(fr, sz, None, min_score=0.4, free=True, dots=True)
    tot += (time.perf_counter() - t) / 3 * 1000
    out.append("none" if hit is None else f"({hit[0]-w/2:+.1f},{hit[1]-h/2:+.1f})")
print("mean cold search ms: %.1f" % (tot / len(files)))
print(" ".join(out))
