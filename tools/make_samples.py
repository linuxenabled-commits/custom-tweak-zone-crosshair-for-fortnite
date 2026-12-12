"""Write sample PNGs from the calibration frames into samples/."""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import glob
import os

import numpy as np
from PIL import Image

out = "samples"
os.makedirs(out, exist_ok=True)
names = ["rifle_hip", "rifle_aim", "shotgun_hip", "shotgun_aim",
         "other_hip", "other_aim", "pickaxe"]
for n, name in enumerate(names, start=1):
    a = np.load(f"C:/Users/rescue/AppData/Local/Temp/calib/step{n}.npy")
    for idx in (0, 10):
        img = a[idx].astype(np.uint8)
        big = Image.fromarray(img).resize(
            (img.shape[1] * 2, img.shape[0] * 2), Image.NEAREST)
        big.save(f"{out}/{name}_f{idx}.png")
    print(name, a.shape)
print("wrote", len(glob.glob(f"{out}/*.png")), "samples")
