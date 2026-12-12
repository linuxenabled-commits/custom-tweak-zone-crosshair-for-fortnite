"""Writes looks/gallery.json: the looks shown in Community > Gallery.
Add your own entry to LOOKS, run this, and open a pull request."""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import reticle_overlay as eng  # noqa: E402

LOOKS = [
    ("Ice", dict(shape="cross", size=9, thickness=2, gap=3, color="#7FDBFF", color_mode="custom", outline=True)),
    ("Neon pink", dict(shape="cross", size=8, thickness=2, gap=4, color="#FF4FD8", color_mode="custom", outline=True)),
    ("Sniper dot", dict(shape="dot", dot_size=3, color="#FF3B3B", color_mode="custom", outline=True)),
    ("Tiny plus", dict(shape="cross", size=5, thickness=1, gap=2, color="#FFFFFF", color_mode="custom", outline=True)),
    ("Gold ring", dict(shape="circle", size=10, thickness=2, color="#FFD23F", color_mode="custom", dot=True, dot_size=2)),
    ("Hex green", dict(shape="diamond", size=9, thickness=2, color="#3DDC97", color_mode="custom", dot=True, dot_size=2)),
    ("Chevron", dict(shape="chevron", size=10, thickness=3, color="#FFFFFF", color_mode="custom", outline=True)),
    ("Bracket", dict(shape="bracket", size=11, thickness=2, color="#B48CFF", color_mode="custom", outline=True)),
    ("Wide T", dict(shape="t", size=12, thickness=2, gap=3, color="#FFB020", color_mode="custom", outline=True)),
    ("Triangle", dict(shape="triangle", size=9, thickness=2, color="#4C9AFF", color_mode="custom", outline=True)),
    ("X hunter", dict(shape="x", size=9, thickness=2, gap=3, color="#FF5C5C", color_mode="custom", outline=True)),
    ("Square lock", dict(shape="square", size=8, thickness=2, color="#00E5FF", color_mode="custom", dot=True, dot_size=2)),
]
out = []
for name, over in LOOKS:
    st = dict(eng.STYLE_DEFAULT)
    st.update(over)
    out.append({"name": name, "by": "linuxenabled", "style": eng.sanitize_style(st)})
os.makedirs(os.path.join(ROOT, "looks"), exist_ok=True)
with open(os.path.join(ROOT, "looks", "gallery.json"), "w", encoding="utf-8") as f:
    json.dump(out, f, indent=1)
print("wrote", len(out), "looks")
