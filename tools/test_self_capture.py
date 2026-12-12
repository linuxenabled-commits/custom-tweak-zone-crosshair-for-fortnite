"""Does the overlay's own crosshair show up in an mss screen grab?

Run:  python test_self_capture.py
Draws the real crosshair at the screen middle for ~2 s, grabs the middle with
mss, and counts crosshair-coloured pixels, with and without keep_out_of_capture.
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import ctypes, sys, time
import numpy as np
import reticle_overlay as ro

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

def run(hide):
    tk = ro.tk
    W, H = ro.user32.GetSystemMetrics(0), ro.user32.GetSystemMetrics(1)
    sz = ro.Sizes(H)
    root = tk.Tk(); root.overrideredirect(True)
    root.geometry(f"{W}x{H}+0+0"); root.configure(bg=ro.KEY_COLOR)
    root.attributes("-topmost", True); root.attributes("-transparentcolor", ro.KEY_COLOR)
    cv = tk.Canvas(root, width=W, height=H, bg=ro.KEY_COLOR, bd=0, highlightthickness=0); cv.pack()
    x, y = W // 2, H // 2
    for c in ro.arm_coords(x, y, sz):
        cv.create_line(*c, fill=ro.COLOR, width=sz.thick)
    ro.click_through(root)
    res = ro.keep_out_of_capture(root) if hide else None
    out = {}
    def grab():
        half = sz.capture // 2
        with ro.MSS() as s:
            fr = np.asarray(s.grab({"left": x-half, "top": y-half, "width": sz.capture, "height": sz.capture}))
        g = (abs(fr[...,2].astype(int)-0) < 12) & (abs(fr[...,1].astype(int)-255) < 12) & (abs(fr[...,0].astype(int)-102) < 12)
        out["green"] = int(g.sum()); out["api"] = res; root.destroy()
    root.after(800, grab); root.mainloop()
    return out

hide = sys.argv[1] == "hide"
print(sys.argv[1], run(hide))
