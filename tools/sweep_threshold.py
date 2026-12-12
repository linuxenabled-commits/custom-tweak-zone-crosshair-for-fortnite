"""Try different white cutoffs on the real game frames in snaps/ and samples/.

Run:  python sweep_threshold.py
For each cutoff, prints how many frames the detector finds and how far the
hit is from the screen middle. Snap frames are real play (reticle near middle
but not exactly); sample frames are the calibration frames.
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import glob, os, sys
import numpy as np
from PIL import Image
import reticle_overlay as ro

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sz = ro.Sizes(1080)

def load(f, down):
    rgb = np.asarray(Image.open(f).convert("RGB"))
    if down: rgb = rgb[::2, ::2]
    fr = np.empty(rgb.shape[:2] + (4,), np.uint8)
    fr[..., 0], fr[..., 1], fr[..., 2], fr[..., 3] = rgb[..., 2], rgb[..., 1], rgb[..., 0], 255
    return fr

snaps = [(f, load(f, False)) for f in sorted(glob.glob(os.path.join(HERE, "snaps*", "*_small.png")))]
samples = [(f, load(f, True)) for f in sorted(glob.glob(os.path.join(HERE, "samples", "*_f*.png")))]
mins = [int(a) for a in sys.argv[1:]] or [232, 220, 210, 200, 190]
for wm in mins:
    ro.WHITE_MIN = wm
    res = []
    for f, fr in snaps:
        h, w = fr.shape[:2]
        hit = ro.find_reticle(fr, sz, None, min_score=0.40, free=True, dots=True)
        res.append(None if hit is None else (round(hit[0]-w/2), round(hit[1]-h/2), round(hit[2], 2)))
    sres = []
    for f, fr in samples:
        h, w = fr.shape[:2]
        hit = ro.find_reticle(fr, sz, None, min_score=0.40, free=True, dots=True)
        sres.append(hit)
    ok = sum(1 for r in res if r is not None)
    good = sum(1 for r in res if r is not None and abs(r[0]) < 25 and abs(r[1]) < 25)
    s_found = sum(1 for r in sres if r is not None)
    print(f"WHITE_MIN {wm}: snaps found {ok}/{len(res)} (near middle {good}); samples found {s_found}/{len(sres)} (was 12/14)")
    print("   ", res)
