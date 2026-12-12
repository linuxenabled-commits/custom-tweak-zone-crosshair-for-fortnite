"""Replay the recorded calibration frames through the real detector.

Run:  python replay_samples.py
Prints, per step: frames found, the offset of the hit from the frame middle,
and the score. Frames are the 284x284 captures saved by --calibrate.
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import glob, os, sys
import numpy as np
from PIL import Image
from reticle_overlay import Detector, Sizes, find_reticle, _white_mask

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STEPS = ["rifle_hip", "rifle_aim", "shotgun_hip", "shotgun_aim",
         "other_hip", "other_aim", "pickaxe"]
sz = Sizes(1080)
half = sz.capture // 2
for step in STEPS:
    files = sorted(glob.glob(os.path.join(HERE, "samples", step + "_f*.png")))
    last = None; dlast = None; det = None
    for f in files:
        rgb = np.asarray(Image.open(f).convert("RGB"))[::2, ::2]  # samples are 2x enlarged by make_samples.py
        frame = np.empty(rgb.shape[:2] + (4,), np.uint8)
        frame[..., 0], frame[..., 1], frame[..., 2], frame[..., 3] = (
            rgb[..., 2], rgb[..., 1], rgb[..., 0], 255)
        h, w = frame.shape[:2]
        white = int(_white_mask(frame).sum())
        hit = find_reticle(frame, sz, last, min_score=0.40, free=True, dots=True)
        if det is None: det = Detector(sz, learn=False)
        region = {"left": 960 - w // 2, "top": 540 - h // 2, "width": w, "height": h}
        dhit = det.detect(frame, region, dlast, dlast is not None, None)
        dlast = None if dhit is None else (dhit[0], dhit[1])
        name = os.path.basename(f)
        def fmt(x):
            return "none" if x is None else f"({x[0]-w/2:+.1f},{x[1]-h/2:+.1f}) s={x[2]:.2f}"
        print(f"{name:20s} {w}x{h} white={white:4d}  find: {fmt(hit):26s} detect: {fmt(dhit)}")
        if hit: last = (hit[0], hit[1])
