"""Shift the crop window of full-screen shots to fake a Tweak Zone offset and
check the tracker finds the reticle where it really is.

All shots in the folder have the reticle at the screen middle, so cropping
around (middle + shift) puts the reticle at (-shift) in the crop.
Run: python offset_test.py "C:/path/to/folder" [zone]
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import glob, os, sys
import numpy as np
from PIL import Image
import reticle_overlay as ro
folder = sys.argv[1]
zone = int(sys.argv[2]) if len(sys.argv) > 2 else None
SHIFTS = [(0, 0), (18, -12), (-24, 16), (30, 14), (-10, -28), (40, -30)]
files = sorted(glob.glob(os.path.join(folder, "*.png")))
tot = ok = 0; res = {}
for f in files:
    im = Image.open(f).convert("RGB"); W, H = im.size
    sz = ro.Sizes(H, zone=zone); half = sz.capture // 2
    row = []
    for sx, sy in SHIFTS:
        cx, cy = W // 2 + sx, H // 2 + sy
        rgb = np.asarray(im.crop((cx - half, cy - half, cx + half, cy + half)))
        fr = np.empty(rgb.shape[:2] + (4,), np.uint8)
        fr[..., 0], fr[..., 1], fr[..., 2], fr[..., 3] = rgb[..., 2], rgb[..., 1], rgb[..., 0], 255
        hit = None
        for k in range(2):
            ro.PREV[0] = ""; ro.SCOPE_LAST[0] = None; ro.CALLS[0] = k
            hit = ro.find_reticle(fr, sz, None, min_score=0.4, free=True, dots=True)
            if hit: break
        want = (half - sx, half - sy)
        good = hit is not None and abs(hit[0] - want[0]) <= 4 and abs(hit[1] - want[1]) <= 4
        tot += 1; ok += good; row.append("ok " if good else ("--" if hit is None else "BAD"))
    res[os.path.basename(f)[-12:-4]] = row
print("shifts:", SHIFTS)
for k, r in res.items(): print(k, " ".join(r))
print(f"correct {ok} of {tot}")
