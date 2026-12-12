"""Crosshair overlay that follows the Fortnite reticle (made for Tweak Zone).

Fortnite's Tweak Zone moves the reticle on screen while the camera stays still.
A normal fixed overlay crosshair then sits off the real aim point. This program
captures a small area around the middle of the screen, finds the game reticle,
and draws the crosshair on that point instead.

Usage:
    python reticle_overlay.py              # overlay, follows the reticle
    python reticle_overlay.py --center     # overlay, fixed at screen center
    python reticle_overlay.py --verbose    # print offset and score each second
    python reticle_overlay.py --selftest   # no window, only a quick check
    python reticle_overlay.py --detector v2  # old detector, to compare
    python reticle_overlay.py --zone 90      # smaller reticle search area
    python reticle_overlay.py --padtest      # show the pad axes live, no window
    python reticle_overlay.py --no-learn     # do not save a reticle pattern

Hotkeys (work while the game has focus):
    F7   save a debug picture into snaps/ (press it when the crosshair is wrong)
    F8   crosshair on / off
    F9   recenter (new search around the screen center)
    F10  quit

Notes:
    * Use windowed or borderless fullscreen. Exclusive fullscreen hides overlays.
    * Reticle in Game UI > Reticle must stay ON. With the reticle off there is
      nothing to track and this tool cannot work.
    * Stick sync: an XInput pad is read first. A PS5 pad that Windows sees on
      its own is read through the Windows joystick driver. The tool steers
      with the stick only after many clean hits prove the fit, and it stops
      at once when the reticle no longer follows the stick.
    * Run it as a normal program, not as administrator, and do not use it in
      ranked or tournaments. Screen overlays are third-party software.
"""

import argparse
import collections
import copy
import ctypes
import json
import os
import re
import tempfile
import threading
import time
from ctypes import wintypes

import numpy as np
import mss

try:
    import tkinter as tk
except ImportError:  # only needed for the overlay, not for --selftest
    tk = None

# ---------------------------------------------------------------- settings ---
# Some reticles are pure white (255,255,255). Others, like the thin ( . ) one
# used by the pickaxe, are soft grey-white: real play frames top out around
# (236,230,229), and the pickaxe one over grass is about (211,215,212). 205
# catches both. The tight colour
# spread test below still drops tinted sky, grass and warm floors.
WHITE_MIN = 205        # min brightness of a reticle pixel (0-255)
WHITE_STRICT = 232     # first try pure white only: bright scenery adds no noise
WHITE_SPREAD = 30      # max gap between R, G, B for a reticle pixel

FAINT_RADIUS = 4       # background is the mean of a 9x9 box
FAINT_HEADROOM = 40    # background must leave room to brighten in every channel
FAINT_SCORE = 0.85     # shape score needed for a see-through reticle
WARM_R_MIN = 190       # warm (orange/salmon) reticle: red channel at least this
WARM_RB_GAP = 80       # ... and this much redder than blue
WARM_MAX = 900         # more warm colour than this is a gold medal or menu, not a sight
WARM_DOT_MAX = 150     # a lone warm dot only counts when the frame has this little warm colour
WARM_SCORE = 0.55      # shape score accepted for a warm reticle
SCOPE_R_MIN = 170      # orange scope reticle: red channel at least this
SCOPE_RB_GAP = 110     # ... and this much redder than blue
DEFAULT_ZONE = 90      # reticle search radius in px at 1080p (--zone changes it)
MIN_PIXELS = 10        # fewer white pixels than this in the box = nothing found
MIN_SCORE = 0.40       # shape score needed to accept a reticle center
MIN_SYM = 0.30         # how much of the shape must be mirror-symmetric
MAX_WINDOW_PIXELS = 500  # more white than this in the box = flat white area

# Crosshair smoothing: a speed-adaptive filter (the "1 euro" filter). It
# smooths hard when the reticle sits still, so the +-1 px detection noise does
# not shimmer, and hardly at all when the reticle moves, so it adds no lag.
# Measured on simulated stick flicks: jitter 0.83 -> 0.26 px, moving error
# 0.46 -> 0.52 px. --raw turns it off.
SMOOTH_FC = 2.0        # base cutoff in Hz: lower = steadier at rest
SMOOTH_BETA = 0.3      # speed gain: higher = less lag while moving
SMOOTH_DC = 8.0        # cutoff for the speed estimate in Hz
LOST_DRIFT = 0.25      # pull back to center per frame after a long loss

# --- detector v3: saved pattern, two-frame check, frame difference, HUD ---
TPL_RADIUS = 30        # radius of the saved reticle pattern (px at 1080p)
TPL_POINTS = 160       # most points kept in the saved pattern
LEARN_SCORE = 0.68     # score needed before a new pattern is saved
MIN_LOCKED = 0.50      # score limit while the crosshair is on the reticle
MIN_LOST = 0.40        # score limit just after a loss
MIN_LOST_LONG = 0.32   # score limit after 20 lost frames
CONFIRM_PX = 8         # two hits closer than this agree (px at 1080p)
CONFIRM_JUMP = 30      # a jump bigger than this waits for a second frame
CONFIRM_TRIES = 2      # after this many waits a new spot is used anyway
HOLD_FRAMES = 30       # frames to hold the crosshair before drifting home
DIFF_MIN = 12          # pixel change that counts as movement (0-255)
HUD_RECTS = [          # fixed HUD boxes to ignore, screen px at 1080p
    (0, 0, 310, 310),        # minimap
    (0, 860, 460, 1080),     # health and shield
    (1440, 860, 1920, 1080), # ammo and materials
    (1400, 0, 1920, 250),    # kill feed
]

# --- right stick sync: Tweak Zone moves the reticle with the right stick ---
DOT_MIN_PIXELS = 3     # smallest aim dot that counts (px in a small box)
DOT_MAX_PIXELS = 60    # biggest aim dot
DOT_EXTRA = 8          # white pixels allowed near the dot and still count
DOT_SCORE = 0.55       # score given to a dot hit

STICK_DEAD = 0.22      # right stick dead zone (0-1)
STICK_MIN = 0.30       # smallest push used to learn the offset
STICK_KEEP = 150       # samples kept for the offset fit
STICK_ERR = 10.0       # biggest fit error still trusted (px)
STICK_PROVEN_HITS = 60 # clean hits needed before the prediction is used
STICK_FITS = 6         # fit updates needed before the prediction is used
STICK_MISS_PX = 30     # reticle this far from the prediction = disagreement
STICK_MISS_MAX = 5     # disagreements in a row that drop the fit
PRED_MAX_FRAMES = 4    # frames the stick alone may steer the crosshair

COLOR = "#00FF66"      # green: reticle found and working
COLOR_WAIT = "#FFC400"  # yellow: reticle found, stick sync not proven yet
COLOR_OFF = "#FF3B30"  # red: no reticle found
ARM_LEN = 9            # crosshair arm length (px at 1080p)
GAP = 4                # gap in the middle of the crosshair (px)
THICK = 2              # line thickness (px)
DOT = True             # small center dot
KEY_COLOR = "#010203"  # transparent color key, do not use this color elsewhere

VK_F6, VK_F7, VK_F8, VK_F9, VK_F10 = 0x75, 0x76, 0x77, 0x78, 0x79
KEY_VK = {f"F{i}": 0x6F + i for i in range(1, 13)}
KEY_VK.update({"Insert": 0x2D, "Home": 0x24, "End": 0x23, "PageUp": 0x21,
               "PageDown": 0x22, "Pause": 0x13, "ScrollLock": 0x91})
EXIT_CODE = [0]
GLIDE_MODES = ("off", "smooth", "extra")
JOY_AXES = ("dwXpos", "dwYpos", "dwZpos", "dwRpos", "dwUpos", "dwVpos")
HOTKEY_ACTIONS = ("preset", "snap", "toggle", "recenter", "quit")
HOTKEY_DEFAULT = {"preset": "F6", "snap": "F7", "toggle": "F8",
                  "recenter": "F9", "quit": "F10"}
PAD_COMBOS = {"off": 0, "Back + Start": 0x30, "LB + RB + Back": 0x320,
              "L3 + R3": 0xC0, "LB + RB + Start": 0x310}
GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x20
WS_EX_LAYERED = 0x80000
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOOLWINDOW = 0x80

user32 = ctypes.windll.user32
MSS = getattr(mss, "MSS", mss.mss)  # new name in mss 10+, same object


# ---------------------------------------------------------- app settings ---

VERSION = "1.5.9"
DEFAULT_REPO = "linuxenabled-commits/custom-tweak-zone-crosshair-for-fortnite"
APP_DIR = os.path.dirname(os.path.abspath(__file__))
SETTINGS_PATH = os.path.join(APP_DIR, "settings.json")
STATUS_PATH = os.path.join(APP_DIR, "status.json")
CMD_PATH = os.path.join(APP_DIR, "cmd.txt")
STOP_PATH = os.path.join(APP_DIR, "stop.flag")
GAME_PREFIX = "fortniteclient-win64-shipping"   # the game's program name

SHAPES = ["cross", "t", "x", "dot", "circle", "diamond", "square",
          "chevron", "triangle", "bracket", "image"]
IMAGE_DIR = os.path.join(APP_DIR, "crosshairs")

STYLE_DEFAULT = {
    "shape": "cross", "size": 9, "thickness": 2, "gap": 4, "dot": True,
    "dot_size": 2, "outline": False, "outline_auto": False, "pulse": False, "confidence": False, "image": "",
    "color_mode": "status",
    "color": "#00FF66", "opacity": 100,
}

# built-in looks. "status" colour = the red / yellow / green code of the tool
PRESETS = {
    "Classic": {},
    "Precise": {"size": 6, "gap": 3, "thickness": 1, "dot_size": 1},
    "Dot": {"shape": "dot", "dot": True, "dot_size": 3},
    "Big dot": {"shape": "dot", "dot": True, "dot_size": 5},
    "Ring": {"shape": "circle", "size": 8, "gap": 0, "dot_size": 1},
    "T-shape": {"shape": "t", "size": 10, "gap": 3},
    "X mark": {"shape": "x", "size": 9, "gap": 3, "dot": False},
    "Diamond": {"shape": "diamond", "size": 8, "thickness": 1, "dot_size": 1},
    "Outlined": {"outline": True},
    "Bold": {"size": 12, "gap": 5, "thickness": 3, "dot": False,
             "outline": True},
    "Long": {"size": 20, "gap": 2, "thickness": 1, "dot": False},
    "Chevron": {"shape": "chevron", "size": 9, "dot": False},
    "Brackets": {"shape": "bracket", "size": 10, "thickness": 2, "dot": True},
    "Cyan": {"color_mode": "custom", "color": "#00E5FF", "outline": True},
    "Pink": {"color_mode": "custom", "color": "#FF4FD8", "outline": True},
}

DEFAULTS = {
    "style": STYLE_DEFAULT,
    "preset": "Classic",
    "user_presets": {},
    "tracking": {
        "smoothing": True, "smooth_strength": 50, "zone": DEFAULT_ZONE,
        "lead_ms": 0, "fps_cap": 0, "use_stick": True,
        "fast_recheck": True, "idle_throttle": True, "glide": "smooth",
        "smooth_auto": False, "pipeline": True,
    },
    "display": {"show_fps": False, "toasts": True, "debug_log": True},
    "game": {"only_when_focused": True, "autostart_with_game": False},
    "updates": {"remind": True, "repo": DEFAULT_REPO, "check_hours": 6, "auto_install": False,
                "background": False},
    "app": {"start_with_windows": False, "theme": "dark", "accent": "#3DDC97",
            "last_seen": "", "wizard_done": False, "tray": False, "intro": True,
            "daily_look": False, "daily_date": "", "geometry": "", "compact": False,
            "large_text": False, "high_contrast": False, "mini": False},
    "hotkeys": {"preset": "F6", "snap": "F7", "toggle": "F8",
                "recenter": "F9", "quit": "F10"},
    "pad_toggle": "off",
    "fire": {"joy_button": 7, "joy_axis": "", "axis_rest": 0, "axis_dir": 1},
    "fire_profiles": {},
    "tweak_history": [], "friends": {}, "stats": {},
    "game_pad": {"hip_x": 50, "hip_y": 50, "ads_x": 50, "ads_y": 50, "tweak": 10.0, "tweak_sens": 1.0,
                 "deadzone": 5, "curve": "linear", "use_in_fit": False},
    "kind_looks": {},
    "calibration": {},
    "memory": {"last_kind": ""},
}


def _merge(base, over):
    out = copy.deepcopy(base)
    if not isinstance(over, dict):
        return out
    for k, v in over.items():
        if k == "user_presets" or k == "calibration":
            out[k] = v if isinstance(v, dict) else {}
        elif isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def _num(v, lo, hi, default):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))


KIND_NAMES_KEYS = ("white", "scope", "faint", "warm")


def sanitize_style(st):
    """Clamp a crosshair style so a hand-edited file cannot break the overlay."""
    s = dict(STYLE_DEFAULT)
    s.update(st if isinstance(st, dict) else {})
    s["shape"] = s["shape"] if s["shape"] in SHAPES else "cross"
    s["size"] = int(_num(s["size"], 2, 60, 9))
    s["thickness"] = int(_num(s["thickness"], 1, 8, 2))
    s["gap"] = int(_num(s["gap"], 0, 30, 4))
    s["dot_size"] = int(_num(s["dot_size"], 1, 10, 2))
    s["opacity"] = int(_num(s["opacity"], 20, 100, 100))
    s["outline_auto"] = bool(s.get("outline_auto", False))
    s["pulse"] = bool(s.get("pulse", False))
    s["confidence"] = bool(s.get("confidence", False))
    img = os.path.basename(str(s.get("image") or ""))
    s["image"] = img if img.lower().endswith(".png") and len(img) < 80 else ""
    if s["shape"] == "image" and not s["image"]:
        s["shape"] = "cross"
    s["dot"] = bool(s["dot"])
    s["outline"] = bool(s["outline"])
    s["color_mode"] = "custom" if s["color_mode"] == "custom" else "status"
    if not (isinstance(s["color"], str)
            and re.fullmatch(r"#[0-9a-fA-F]{6}", s["color"])):
        s["color"] = STYLE_DEFAULT["color"]
    if s["color"].lower() == KEY_COLOR.lower():
        s["color"] = "#010204"      # never the transparent key colour
    return s


def sanitize_fire(fr):
    fr = dict(fr)
    fr["joy_button"] = int(_num(fr.get("joy_button", 7), -1, 31, 7))
    fr["joy_axis"] = fr.get("joy_axis") if fr.get("joy_axis") in JOY_AXES else ""
    fr["axis_rest"] = int(_num(fr.get("axis_rest", 0), 0, 65535, 0))
    fr["axis_dir"] = 1 if fr.get("axis_dir", 1) >= 0 else -1
    return fr


def fire_for(cfg, stick):
    """The fire settings for the pad that is plugged in (per-pad profile first)."""
    if cfg is None:
        return None
    key = getattr(stick, "name", "") or getattr(stick, "kind", "")
    return cfg.data["fire_profiles"].get(key) or cfg.data["fire"]


def auto_strength(jitter, base):
    """Smoothing strength (0-100) for the measured standstill jitter in px."""
    if jitter < 0.35:
        return max(0, base - 15)
    if jitter > 1.4:
        return min(100, base + 20)
    return base


def sanitize(d):
    for key in ("tracking", "display", "game", "updates", "app", "hotkeys",
                "fire", "memory"):
        if not isinstance(d.get(key), dict):
            d[key] = copy.deepcopy(DEFAULTS[key])
    d["style"] = sanitize_style(d.get("style"))
    t = d["tracking"]
    t["smoothing"] = bool(t["smoothing"])
    t["smooth_strength"] = int(_num(t["smooth_strength"], 0, 100, 50))
    t["zone"] = int(_num(t["zone"], 40, 200, DEFAULT_ZONE))
    t["lead_ms"] = _num(t["lead_ms"], 0, 100, 0)
    t["fps_cap"] = int(_num(t["fps_cap"], 0, 360, 0))
    t["smooth_auto"] = bool(t.get("smooth_auto", False))
    t["pipeline"] = bool(t.get("pipeline", True))
    t["glide"] = t["glide"] if t["glide"] in GLIDE_MODES else "smooth"
    d["fire"] = sanitize_fire(d["fire"])
    for k in ("use_stick", "fast_recheck", "idle_throttle"):
        t[k] = bool(t[k])
    a = d["app"]
    a["tray"] = bool(a.get("tray", False))
    for k in ("intro", "daily_look", "compact", "large_text", "high_contrast", "mini"):
        a[k] = bool(a.get(k, DEFAULTS["app"][k]))
    a["daily_date"] = str(a.get("daily_date", ""))[:10]
    a["geometry"] = str(a.get("geometry", ""))[:40]
    gp = d.get("game_pad") if isinstance(d.get("game_pad"), dict) else {}
    base = DEFAULTS["game_pad"]
    d["game_pad"] = {
        **{k: int(_num(gp.get(k, base[k]), 1, 100, base[k])) for k in ("hip_x", "hip_y", "ads_x", "ads_y")},
        "tweak": float(_num(gp.get("tweak", base["tweak"]), 0, 100, base["tweak"])),
        "tweak_sens": float(_num(gp.get("tweak_sens", base["tweak_sens"]), 0.1, 10, base["tweak_sens"])),
        "deadzone": int(_num(gp.get("deadzone", base["deadzone"]), 0, 50, base["deadzone"])),
        "curve": gp.get("curve") if gp.get("curve") in ("linear", "exponential") else "linear",
        "use_in_fit": bool(gp.get("use_in_fit", False))}
    th = d.get("tweak_history")
    d["tweak_history"] = [
        {"tz": float(_num(h.get("tz", 0), 0, 100, 0)), "gain": float(_num(h.get("gain", 0), 0, 5000, 0)),
         "date": str(h.get("date", ""))[:16], "sig": str(h.get("sig", ""))[:80]}
        for h in (th if isinstance(th, list) else []) if isinstance(h, dict)][-20:]
    fr_ = d.get("friends")
    d["friends"] = {str(k)[:24]: str(v)[:3000] for k, v in fr_.items()
                    if str(v).startswith("RL1:")} if isinstance(fr_, dict) else {}
    stt = d.get("stats")
    d["stats"] = {str(k)[:10]: float(_num(v, 0, 86400, 0)) for k, v in
                  sorted(stt.items())[-60:]} if isinstance(stt, dict) else {}
    fp = d.get("fire_profiles")
    d["fire_profiles"] = {str(k)[:60]: sanitize_fire(v) for k, v in fp.items()
                          if isinstance(v, dict)} if isinstance(fp, dict) else {}
    a["theme"] = a["theme"] if a["theme"] in ("dark", "light") else "dark"
    col = str(a.get("accent", ""))
    if not (len(col) == 7 and col[0] == "#" and all(c in "0123456789abcdefABCDEF" for c in col[1:])):
        a["accent"] = "#3DDC97"
    hk = d["hotkeys"]
    for act in HOTKEY_ACTIONS:
        if hk.get(act) not in KEY_VK:
            hk[act] = HOTKEY_DEFAULT[act]
    if len(set(hk[x] for x in HOTKEY_ACTIONS)) < len(HOTKEY_ACTIONS):
        d["hotkeys"] = dict(HOTKEY_DEFAULT)         # two actions on one key
    if d.get("pad_toggle") not in PAD_COMBOS:
        d["pad_toggle"] = "off"
    kl = d.get("kind_looks")
    d["kind_looks"] = ({str(k): str(v) for k, v in kl.items()
                        if k in KIND_NAMES_KEYS} if isinstance(kl, dict) else {})
    u = d["updates"]
    u["remind"] = bool(u.get("remind", True))
    u["repo"] = str(u.get("repo") or DEFAULT_REPO).strip()[:100]
    u["check_hours"] = u.get("check_hours") if u.get("check_hours") in (0, 1, 6, 24) else 6
    u["auto_install"] = bool(u.get("auto_install", False))
    u["background"] = bool(u.get("background", False))
    if not isinstance(d.get("user_presets"), dict):
        d["user_presets"] = {}
    d["user_presets"] = {str(k)[:24]: sanitize_style(v)
                         for k, v in d["user_presets"].items()}
    return d


class Config:
    """settings.json: the app writes it, the overlay reads it while running."""

    def __init__(self, path=SETTINGS_PATH):
        self.path = path
        self.data = sanitize(_merge(DEFAULTS, {}))
        self.mtime = 0.0
        self.serial = 0          # grows with every load: "style changed" test
        self.kind_style = None   # temporary look for the current reticle kind
        self.load()

    def load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                raw = json.load(f)
        except Exception:
            raw = {}
        self.data = sanitize(_merge(DEFAULTS, raw))
        try:
            self.mtime = os.path.getmtime(self.path)
        except OSError:
            self.mtime = 0.0
        self.serial += 1

    def reload_if_changed(self):
        try:
            m = os.path.getmtime(self.path)
        except OSError:
            return False
        if m != self.mtime:
            self.load()
            return True
        return False

    def save(self):
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=2)
            os.replace(tmp, self.path)
            self.mtime = os.path.getmtime(self.path)
            return True
        except Exception as exc:
            print(f"settings not saved: {exc}")
            return False

    def style(self):
        return self.kind_style or self.data["style"]

    def set_kind_look(self, kind):
        """Switch to the look chosen for this reticle kind (not saved)."""
        name = self.data["kind_looks"].get(kind)
        st = self.all_presets().get(name) if name else None
        if st != self.kind_style:
            self.kind_style = dict(st) if st else None
            self.serial += 1

    def all_presets(self):
        out = {}
        for name, over in PRESETS.items():
            st = dict(STYLE_DEFAULT)
            st.update(over)
            out[name] = sanitize_style(st)
        out.update(self.data["user_presets"])
        return out

    def apply_preset(self, name):
        p = self.all_presets().get(name)
        if p is None:
            return False
        self.data["style"] = dict(p)
        self.data["preset"] = name
        self.kind_style = None
        return self.save()

    def cycle_preset(self):
        names = list(self.all_presets())
        i = names.index(self.data["preset"]) if self.data["preset"] in names else -1
        name = names[(i + 1) % len(names)]
        self.apply_preset(name)
        return name


# ------------------------------------------------------- game / windows ---

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
    ctypes.POINTER(wintypes.DWORD)]
kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
kernel32.CreateMutexW.restype = wintypes.HANDLE
kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL,
                                  wintypes.LPCWSTR]
_user32 = ctypes.windll.user32
_user32.GetForegroundWindow.restype = wintypes.HWND
_user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND,
                                             ctypes.POINTER(wintypes.DWORD)]


class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t),
                ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD),
                ("szExeFile", ctypes.c_wchar * 260)]


def is_game_exe(name, prefix=GAME_PREFIX):
    n = (name or "").lower()
    return (n.startswith(prefix) and "_be" not in n and "_eac" not in n)


def foreground_exe():
    """Program name (lower case) of the window that has focus, or None."""
    try:
        hwnd = _user32.GetForegroundWindow()
        if not hwnd:
            return None
        pid = wintypes.DWORD(0)
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        h = kernel32.OpenProcess(0x1000, False, pid.value)
        if not h:
            return None
        try:
            buf = ctypes.create_unicode_buffer(520)
            n = wintypes.DWORD(520)
            if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
                return os.path.basename(buf.value).lower()
            return None
        finally:
            kernel32.CloseHandle(h)
    except Exception:
        return None


def game_running(prefix=GAME_PREFIX):
    """Is the game's program running right now?"""
    try:
        snap = kernel32.CreateToolhelp32Snapshot(2, 0)
        if snap in (None, 0, -1, 0xFFFFFFFFFFFFFFFF):
            return False
        try:
            e = _PROCESSENTRY32W()
            e.dwSize = ctypes.sizeof(e)
            ok = ctypes.windll.kernel32.Process32FirstW(
                ctypes.c_void_p(snap), ctypes.byref(e))
            while ok:
                if is_game_exe(e.szExeFile, prefix):
                    return True
                ok = ctypes.windll.kernel32.Process32NextW(
                    ctypes.c_void_p(snap), ctypes.byref(e))
            return False
        finally:
            kernel32.CloseHandle(snap)
    except Exception:
        return False


def single_instance(name="Local\\ReticleOverlayEngine"):
    """False when another overlay engine already runs for this user."""
    h = kernel32.CreateMutexW(None, False, name)
    return ctypes.get_last_error() != 183      # 183 = already exists


# -------------------------------------------------------------- smoothing ---


class Smoother:
    """Speed-adaptive low-pass filter for one coordinate."""

    def __init__(self, fc=SMOOTH_FC, beta=SMOOTH_BETA, dc=SMOOTH_DC):
        self.fc, self.beta, self.dc = fc, beta, dc
        self.x = None
        self.dx = 0.0
        self.t = None

    def reset(self, x=None, t=None):
        self.x, self.dx, self.t = x, 0.0, t

    @staticmethod
    def _alpha(cutoff, dt):
        tau = 1.0 / (2.0 * np.pi * cutoff)
        return 1.0 / (1.0 + tau / dt)

    def step(self, x, t, boost=0.0):
        if self.x is None or self.t is None:
            self.x, self.dx, self.t = x, 0.0, t
            return x
        dt = min(0.1, max(1e-3, t - self.t))
        self.t = t
        self.dx += self._alpha(self.dc, dt) * ((x - self.x) / dt - self.dx)
        cutoff = self.fc + self.beta * abs(self.dx) + boost
        self.x += self._alpha(cutoff, dt) * (x - self.x)
        return self.x


class Glide:
    """Moves the drawn crosshair at display speed between detections.

    The detector gives a new position about every 15-30 ms. Drawing only that
    looks steppy while the stick moves. Glide follows the latest position with
    a short critically damped filter and adds a little constant-velocity
    lookahead (at most `ahead` seconds), so motion is continuous and the lag
    stays small. At rest it holds still.
    """
    MODES = {"off": (0.0, 0.0), "smooth": (0.012, 0.016), "extra": (0.022, 0.032)}

    def __init__(self, mode="smooth"):
        self.set_mode(mode)
        self.reset()

    def set_mode(self, mode):
        self.tau, self.ahead = self.MODES.get(mode, self.MODES["smooth"])

    def reset(self):
        self.x = self.y = None
        self.tx = self.ty = None
        self.vx = self.vy = 0.0
        self.t_tgt = self.t_last = 0.0

    def update(self, x, y, t, t_meas=None):
        """Feed the newest detected position (call every tick). t_meas is the
        time of that detection, so a repeated value still counts as fresh."""
        if self.tau <= 0.0:
            self.x, self.y = x, y
            return x, y
        if self.tx is None or abs(x - self.x) > 60 or abs(y - self.y) > 60:
            self.x, self.y, self.tx, self.ty = x, y, x, y
            self.vx = self.vy = 0.0
            self.t_tgt = self.t_last = t
            return x, y
        fresh = (t_meas is not None and t_meas != getattr(self, "t_meas", None)) or (
            t_meas is None and (abs(x - self.tx) > 0.05 or abs(y - self.ty) > 0.05))
        if fresh:
            tm = t if t_meas is None else t_meas
            dt = tm - self.t_tgt
            if 0.004 < dt < 0.25:
                nvx, nvy = (x - self.tx) / dt, (y - self.ty) / dt
                kx = 0.95 if abs(nvx) < abs(self.vx) else 0.6   # slow down fast
                ky = 0.95 if abs(nvy) < abs(self.vy) else 0.6
                self.vx += kx * (nvx - self.vx)
                self.vy += ky * (nvy - self.vy)
            self.tx, self.ty, self.t_tgt = x, y, tm
            self.t_meas = t_meas
        age = max(0.0, t - self.t_tgt)
        if age > 0.08:                       # no fresh data: stop extrapolating
            self.vx *= 0.8
            self.vy *= 0.8
        if abs(self.vx) < 12 and abs(self.vy) < 12:
            self.vx = self.vy = 0.0          # shimmer is not motion
        look = min(age, self.ahead)
        gx, gy = self.tx + self.vx * look, self.ty + self.vy * look
        dt = max(1e-4, min(0.05, t - self.t_last))
        self.t_last = t
        a = 1.0 - float(np.exp(-dt / self.tau))
        self.x += (gx - self.x) * a
        self.y += (gy - self.y) * a
        return self.x, self.y


def learn_fire(rest, held):
    """Work out which pad input is the fire trigger.

    rest / held: {"axes": {name: value}, "buttons": int}, the pad at rest and
    while the user holds the trigger. Returns a dict for settings["fire"] or None.
    """
    best, bd = None, 0
    for name in JOY_AXES:
        a0, a1 = rest["axes"].get(name), held["axes"].get(name)
        if a0 is None or a1 is None:
            continue
        d = abs(int(a1) - int(a0))
        if d > bd:
            best, bd = name, d
    newbits = held["buttons"] & ~rest["buttons"]
    if newbits and (bd < 20000):
        bit = (newbits & -newbits).bit_length() - 1
        return {"joy_button": bit, "joy_axis": "", "axis_rest": 0, "axis_dir": 1}
    if best and bd >= 20000:
        return {"joy_button": -1, "joy_axis": best,
                "axis_rest": int(rest["axes"][best]),
                "axis_dir": 1 if held["axes"][best] > rest["axes"][best] else -1}
    return None


# ---------------------------------------------------------------- stick ---


class XINPUT_GAMEPAD(ctypes.Structure):
    _fields_ = [
        ("wButtons", wintypes.WORD),
        ("bLeftTrigger", wintypes.BYTE),
        ("bRightTrigger", wintypes.BYTE),
        ("sThumbLX", ctypes.c_short),
        ("sThumbLY", ctypes.c_short),
        ("sThumbRX", ctypes.c_short),
        ("sThumbRY", ctypes.c_short),
    ]


class XINPUT_STATE(ctypes.Structure):
    _fields_ = [("dwPacketNumber", wintypes.DWORD),
                ("Gamepad", XINPUT_GAMEPAD)]


class JOYINFOEX(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("dwXpos", wintypes.DWORD),
        ("dwYpos", wintypes.DWORD),
        ("dwZpos", wintypes.DWORD),
        ("dwRpos", wintypes.DWORD),
        ("dwUpos", wintypes.DWORD),
        ("dwVpos", wintypes.DWORD),
        ("dwButtons", wintypes.DWORD),
        ("dwButtonNumber", wintypes.DWORD),
        ("dwPOV", wintypes.DWORD),
        ("dwReserved1", wintypes.DWORD),
        ("dwReserved2", wintypes.DWORD),
    ]


JOY_RETURNALL = 0x000000FF


class JOYCAPSW(ctypes.Structure):
    _fields_ = [
        ("wMid", wintypes.WORD),
        ("wPid", wintypes.WORD),
        ("szPname", wintypes.WCHAR * 32),
        ("wXmin", wintypes.UINT), ("wXmax", wintypes.UINT),
        ("wYmin", wintypes.UINT), ("wYmax", wintypes.UINT),
        ("wZmin", wintypes.UINT), ("wZmax", wintypes.UINT),
        ("wNumButtons", wintypes.UINT), ("wPeriodMin", wintypes.UINT),
        ("wPeriodMax", wintypes.UINT),
        ("wRmin", wintypes.UINT), ("wRmax", wintypes.UINT),
        ("wUmin", wintypes.UINT), ("wUmax", wintypes.UINT),
        ("wVmin", wintypes.UINT), ("wVmax", wintypes.UINT),
        ("wCaps", wintypes.UINT), ("wMaxAxes", wintypes.UINT),
        ("wNumAxes", wintypes.UINT), ("wMaxButtons", wintypes.UINT),
        ("szRegKey", wintypes.WCHAR * 32),
        ("szOEMVxD", wintypes.WCHAR * 260),
    ]


def _joy_info(winmm, index):
    """Read every axis and button of one joystick, or None."""
    info = JOYINFOEX()
    info.dwSize = ctypes.sizeof(JOYINFOEX)
    info.dwFlags = JOY_RETURNALL
    if winmm.joyGetPosEx(index, ctypes.byref(info)) != 0:
        return None
    return info


def _joy_name(winmm, index):
    caps = JOYCAPSW()
    if winmm.joyGetDevCapsW(index, ctypes.byref(caps),
                            ctypes.sizeof(caps)) != 0:
        return ""
    return caps.szPname.strip()


class Stick:
    """Right stick of a controller, read with no extra package.

    An XInput pad is read first (an Xbox pad, or a PS5 pad through Steam Input
    or DS4Windows). If no XInput pad answers, the Windows joystick driver is
    used. That is how a PS5 DualSense or DualSense Edge shows up on its own,
    and there the right stick is on the Z and R axes.
    """

    def __init__(self):
        self.dll = None
        self.slot = None
        self.winmm = None
        self.joy = None
        self.name = ""
        self.axes = ("dwZpos", "dwRpos")   # right stick on most pads
        self.kind = "none"
        for name in ("XInput1_4", "xinput1_3", "XInput9_1_0"):
            try:
                self.dll = ctypes.WinDLL(name)
                break
            except OSError:
                self.dll = None
        if self.dll is not None:
            try:
                for i in range(4):
                    st = XINPUT_STATE()
                    if self.dll.XInputGetState(i, ctypes.byref(st)) == 0:
                        self.slot = i
                        self.kind = "xinput"
                        break
            except Exception:
                self.dll = None
        if self.slot is None:
            self._find_joy()

    def _find_joy(self):
        """Find a pad on the Windows joystick driver (a PS5 pad, for one)."""
        try:
            self.winmm = ctypes.WinDLL("winmm")
        except OSError:
            return
        for i in range(16):
            if _joy_info(self.winmm, i) is not None:
                self.joy = i
                self.kind = "joystick"
                self.name = _joy_name(self.winmm, i)
                self._pick_axes()
                return

    def _pick_axes(self):
        """Pick the axis pair that rests at the middle, like a right stick."""
        info = _joy_info(self.winmm, self.joy)
        if info is None:
            return
        def still(v):
            return abs(int(v) - 32767) < 8000
        if still(info.dwZpos) and still(info.dwRpos):
            return                          # the usual mapping works
        if still(info.dwUpos) and still(info.dwVpos):
            self.axes = ("dwUpos", "dwVpos")
        elif still(info.dwRpos) and still(info.dwUpos):
            self.axes = ("dwRpos", "dwUpos")
        # otherwise keep Z and R: the fit test throws a wrong pair away

    shape = None     # (in-game dead zone 0..1, exponential?) when the user asked for it

    def connected(self):
        if self.dll is not None and self.slot is not None:
            st = XINPUT_STATE()
            return self.dll.XInputGetState(self.slot, ctypes.byref(st)) == 0
        if self.joy is not None:
            return _joy_info(self.winmm, self.joy) is not None
        return False

    def rumble(self, ms=500, strength=40000):
        """Shake an Xbox-type pad (XInput only). Returns True if it was sent."""
        if self.dll is None or self.slot is None:
            return False

        class VIB(ctypes.Structure):
            _fields_ = [("l", wintypes.WORD), ("r", wintypes.WORD)]
        try:
            self.dll.XInputSetState(self.slot, ctypes.byref(VIB(strength, strength)))
            threading.Timer(ms / 1000.0, lambda: self.dll.XInputSetState(
                self.slot, ctypes.byref(VIB(0, 0)))).start()
            return True
        except Exception:
            return False

    def raw(self):
        """Everything the pad reports, for the button checker."""
        out = {"kind": self.kind, "name": self.name or ("XInput pad %d" % (self.slot + 1)
               if self.slot is not None else ""), "axes": {}, "buttons": 0,
               "lt": 0, "rt": 0, "lx": 0.0, "ly": 0.0, "rx": 0.0, "ry": 0.0}
        if self.dll is not None and self.slot is not None:
            st = XINPUT_STATE()
            if self.dll.XInputGetState(self.slot, ctypes.byref(st)) == 0:
                g = st.Gamepad
                out.update(buttons=int(g.wButtons), lt=int(g.bLeftTrigger),
                           rt=int(g.bRightTrigger), lx=g.sThumbLX / 32767.0,
                           ly=g.sThumbLY / 32767.0, rx=g.sThumbRX / 32767.0,
                           ry=g.sThumbRY / 32767.0)
        elif self.joy is not None:
            info = _joy_info(self.winmm, self.joy)
            if info is not None:
                out["axes"] = {n: int(getattr(info, n)) for n in JOY_AXES}
                out["buttons"] = int(info.dwButtons)
        return out

    def trigger(self, fire=None):
        """Is the fire trigger down? RT on an XInput (Xbox) pad; R2 on a
        PlayStation pad (a joystick-driver pad), or whatever the user taught."""
        fire = fire or {"joy_button": 7, "joy_axis": "", "axis_rest": 0, "axis_dir": 1}
        if self.dll is not None and self.slot is not None:
            st = XINPUT_STATE()
            if self.dll.XInputGetState(self.slot, ctypes.byref(st)) == 0:
                return st.Gamepad.bRightTrigger > 120
            return False
        if self.joy is not None:
            info = _joy_info(self.winmm, self.joy)
            if info is None:
                return False
            if fire.get("joy_axis"):
                v = int(getattr(info, fire["joy_axis"]))
                return (v - fire["axis_rest"]) * fire["axis_dir"] > 20000
            if fire.get("joy_button", 7) >= 0:
                return bool(info.dwButtons & (1 << fire["joy_button"]))
        return False

    def buttons(self):
        """XInput button bits (0 if there is no XInput pad)."""
        if self.dll is not None and self.slot is not None:
            st = XINPUT_STATE()
            if self.dll.XInputGetState(self.slot, ctypes.byref(st)) == 0:
                return int(st.Gamepad.wButtons)
        return 0

    def read(self):
        """Return the right stick as (x, y), each -1 to 1, or None."""
        if self.dll is not None and self.slot is not None:
            st = XINPUT_STATE()
            if self.dll.XInputGetState(self.slot, ctypes.byref(st)) != 0:
                return None
            x = st.Gamepad.sThumbRX / 32767.0
            y = st.Gamepad.sThumbRY / 32767.0
        elif self.joy is not None:
            info = _joy_info(self.winmm, self.joy)
            if info is None:
                return None
            x = (getattr(info, self.axes[0]) - 32767.5) / 32767.5
            y = -(getattr(info, self.axes[1]) - 32767.5) / 32767.5
        else:
            return None
        m = (x * x + y * y) ** 0.5
        if m < STICK_DEAD:
            return 0.0, 0.0
        if self.shape is not None:
            dz, expo = self.shape
            if m <= dz:
                return 0.0, 0.0
            m2 = min(1.0, (m - dz) / (1.0 - dz))
            if expo:
                m2 = m2 ** 2
            k = m2 / m
            x, y = x * k, y * k
        return max(-1.0, min(1.0, x)), max(-1.0, min(1.0, y))


class Sizes:
    """All pixel sizes, scaled from 1080p so 1440p and 4K screens work."""

    def __init__(self, screen_h, zone=None):
        s = max(1.0, screen_h / 1080.0)
        self.s = s
        # reach from center. Measured on real play: the normal reticle strays
        # about 25-30 px at full stick and the scope reticle up to about 60,
        # so 90 leaves a margin and still keeps the search fast.
        self.search = (DEFAULT_ZONE if zone is None else zone) * s
        # the capture is wider than the search area: the outer dashes of a
        # reticle that sits at the edge of the zone must still be inside it
        c = 2 * int(round(self.search + 40 * s))
        self.capture = c + (c % 2)                         # even number
        self.max_step = 70 * s   # max reticle move between two frames
        self.window = 48 * s     # radius used to judge the reticle shape
        self.band = 8 * s        # allowed radial spread of the shape
        self.hole = 5 * s        # radius of the dark middle of the reticle
        self.coarse = max(4.0, 6 * s)
        self.local_r = 20 * s
        self.arm = max(4, int(round(ARM_LEN * s)))
        self.gap = max(1, int(round(GAP * s)))
        self.thick = max(1, int(round(THICK * s)))
        self.min_pixels = max(MIN_PIXELS, int(round(MIN_PIXELS * s * s)))
        self.max_pixels = int(round(MAX_WINDOW_PIXELS * s * s))
        self.inner_max = int(round(20 * s * s))
        # detector v3 sizes
        self.tpl_r = TPL_RADIUS * s      # radius of the saved pattern
        self.ring_r = 22 * s             # ring radius of the game reticle
        self.dot_r = 34 * s               # how far a dot may sit from the last hit
        self.confirm_px = max(3.0, CONFIRM_PX * s)
        self.confirm_jump = CONFIRM_JUMP * s
        self.hold_frames = HOLD_FRAMES


# -------------------------------------------------------------- detection ---


def _white_mask(frame, wmin=None):
    b = frame[:, :, 0].astype(np.int16)
    g = frame[:, :, 1].astype(np.int16)
    r = frame[:, :, 2].astype(np.int16)
    hi = np.maximum(np.maximum(r, g), b)
    lo = np.minimum(np.minimum(r, g), b)
    return (lo >= (WHITE_MIN if wmin is None else wmin)) & (
        (hi - lo) <= WHITE_SPREAD)


def _integral(mask):
    c = mask.astype(np.int32).cumsum(0).cumsum(1)
    out = np.zeros((mask.shape[0] + 1, mask.shape[1] + 1), np.int32)
    out[1:, 1:] = c
    return out


def _box(ii, w, h, cx, cy, r):
    """White pixel count in a square of radius r around each (cx, cy)."""
    x0 = np.clip(cx - r, 0, w).astype(np.int32)
    x1 = np.clip(cx + r + 1, 0, w).astype(np.int32)
    y0 = np.clip(cy - r, 0, h).astype(np.int32)
    y1 = np.clip(cy + r + 1, 0, h).astype(np.int32)
    return ii[y1, x1] - ii[y0, x1] - ii[y1, x0] + ii[y0, x0]


def _grid(cx, cy, radius, step, w, h):
    xs = np.arange(cx - radius, cx + radius + 1e-6, step, dtype=np.float32)
    ys = np.arange(cy - radius, cy + radius + 1e-6, step, dtype=np.float32)
    gx, gy = np.meshgrid(xs, ys)
    cand = np.stack([gx.ravel(), gy.ravel()], axis=1)
    inside = ((cand[:, 0] - cx) ** 2 + (cand[:, 1] - cy) ** 2) <= radius * radius
    cand = cand[inside]
    cand[:, 0] = np.clip(cand[:, 0], 0, w - 1)
    cand[:, 1] = np.clip(cand[:, 1], 0, h - 1)
    return cand


def _score(cand, px, py, ii, w, h, sz, free=False):
    """Rate how well the white pixels form a reticle around each candidate.

    The ring test (free=False) wants an even ring with a dark middle.
    The free test (free=True) only wants a small shape that mirrors itself
    left to right and top to bottom, so a cross, a square, a ring and a dot
    with arcs all pass. A one-sided pickaxe trail still fails.
    """
    dx = cand[:, 0:1] - px[None, :]
    dy = cand[:, 1:2] - py[None, :]
    d2 = dx * dx + dy * dy
    win = d2 <= sz.window * sz.window
    cnt = np.maximum(win.sum(axis=1), 1).astype(np.float32)

    count = _box(ii, w, h, cand[:, 0], cand[:, 1], int(sz.window))
    enough = (count >= sz.min_pixels) & (count <= sz.max_pixels)

    # the white pixels must surround the center: no empty stretch of more
    # than one 45 degree sector. A ring or a cross passes, a one-sided
    # pickaxe trail does not.
    stride = 1 if px.size <= 120 else int(np.ceil(px.size / 120.0))
    ang = np.arctan2(dy[:, ::stride], dx[:, ::stride])
    sec = np.clip(((ang + np.pi) / (np.pi / 4)).astype(np.int32), 0, 7)
    idx = np.arange(cand.shape[0])[:, None] * 8 + sec
    counts = np.bincount(idx[win[:, ::stride]],
                         minlength=cand.shape[0] * 8).reshape(-1, 8)
    occ = np.concatenate([counts > 0, counts > 0], axis=1)
    run = np.zeros(occ.shape, np.int8)
    run[:, 0] = 1 - occ[:, 0]
    for j in range(1, occ.shape[1]):
        run[:, j] = np.where(occ[:, j], 0, run[:, j - 1] + 1)
    wrap = (run.max(axis=1) <= 1).astype(np.float32)
    surround = 0.12 + 0.88 * wrap

    # mirror symmetry: each white pixel needs a partner on the other side.
    # Partial credit for a near miss keeps the peak wide enough to search.
    mxi = np.clip(2 * cand[:, 0:1] - px[None, :], 0, w - 1)
    myi = np.clip(2 * cand[:, 1:2] - py[None, :], 0, h - 1)
    partner = np.minimum(_box(ii, w, h, mxi, myi, 2), 2).astype(np.float32)
    sym = (partner * win).sum(axis=1) / (2.0 * cnt)

    # radial band: the shape must sit at a fairly even distance from the center
    rad = np.sqrt(d2)
    rmean = np.where(win, rad, 0.0).sum(axis=1) / cnt
    band = (((np.abs(rad - rmean[:, None]) <= sz.band) & win).sum(axis=1)) / cnt

    # the middle of a reticle is dark: only the small center dot sits there.
    # This also rejects a center that lies on a white line, like a trail.
    inner = _box(ii, w, h, cand[:, 0], cand[:, 1], int(sz.hole))
    hole = np.where(inner <= sz.inner_max, 1.0,
                    np.where(inner <= 2 * sz.inner_max, 0.55, 0.15)).astype(np.float32)

    score = sym * (0.45 + 0.55 * band) * surround * hole
    if free:
        # up/down mirror as well, so a square or a cross counts
        mnyi = np.clip(2 * cand[:, 1:2] - py[None, :], 0, h - 1)
        pary = np.minimum(_box(ii, w, h, px[None, :], mnyi, 2), 2).astype(np.float32)
        sym_y = (pary * win).sum(axis=1) / (2.0 * cnt)
        near = 34.0 * sz.s
        spread = ((d2 <= near * near) & win).sum(axis=1) / cnt
        dot = _box(ii, w, h, cand[:, 0], cand[:, 1], int(6 * sz.s))
        dot_ok = np.where(dot <= sz.inner_max, 1.0,
                          np.where(dot <= 3 * sz.inner_max, 0.7,
                                   0.25)).astype(np.float32)
        score = (sym * (0.45 + 0.55 * sym_y)
                 * (0.45 + 0.55 * spread) * dot_ok)
    return np.where(enough & (sym >= MIN_SYM), score, 0.0)


LONG_LOST_FRAMES = 90  # lost this long (about 1 s): search at a relaxed pace
LONG_LOST_SLEEP = 0.03  # pause per search while that long lost (seconds)
RECHECK_EVERY = 8      # while tracking a weak hit, double-check every Nth frame
FORCE = [False]       # set by the tracker: re-check the next frame in full
LASTKIND = [""]        # kind of the last hit, kept through a loss (reticle memory)
MEMORY_ON = [False]    # the live tracker switches the memory on; tests leave it off
CALLS = [0]            # frame counter for the cadence above
SCOPE_LAST = [None]    # where the scope tip was last found (to search near it)
PREV = [""]            # kind of the last successful hit
WARM_BIG = [0]          # last frame where the warm pass saw a medal / banner
KIND = ["white"]       # what the last find_reticle call found: white / scope
TRACE = [None]         # open csv file for --log: one line per frame (stick test)

STRONG_HIT = 0.75      # a tracked hit weaker than this is double-checked


def _try_scope(frame, sz, last):
    """Scope reticle (orange caret): near the last tip if we were on it."""
    near = None
    if last is not None and SCOPE_LAST[0] is not None and (
            abs(last[0] - SCOPE_LAST[0][0]) <= 3
            and abs(last[1] - SCOPE_LAST[0][1]) <= 3):
        near = last                     # we were on the scope: look near it
    scope = _find_scope(frame, sz, near)
    if scope is None and near is not None:
        scope = _find_scope(frame, sz)  # it moved away: look everywhere
    if scope is not None:
        SCOPE_LAST[0] = (scope[0], scope[1])
    return scope


def _try_faint(frame, sz, last, min_score, rank, free, recheck, wide=True):
    """See-through white reticle (the bow's faint cross)."""
    hit = _find_tracked(frame, sz, last, min_score, _faint_mask(frame, last),
                        rank, free, False, recheck)
    if hit is None and last is not None and wide:
        hit = _find_tracked(frame, sz, None, min_score, _faint_mask(frame),
                            rank, free, False, True)
    return hit if hit is not None and hit[2] >= FAINT_SCORE else None


def _try_warm(frame, sz, last, min_score, rank, free, recheck, wide=True):
    """Warm-coloured reticle (holo ring, red dot, orange brackets)."""
    raw = _warm_mask(frame)
    n = int(raw.sum())
    WARM_BIG[0] = 1 if n > WARM_MAX else 0
    if n < 6 or n > WARM_MAX:
        return None                     # nothing, or a medal / banner / menu
    thin = _thin(raw)
    hit = None
    if thin.sum() >= 6:
        hit = _find_tracked(frame, sz, last, min_score, thin, rank, free, True,
                            recheck)
    if hit is None and n <= WARM_DOT_MAX:
        # almost no warm colour in the frame: a lone dot (a red-dot sight) is
        # a solid little blob, which the thin-line filter would have removed
        hit = _find_tracked(frame, sz, last, min_score, raw, rank, free, True,
                            recheck)
    return hit if hit is not None and hit[2] >= WARM_SCORE else None


def find_reticle(frame, sz, last=None, min_score=None, mask=None, rank=None,
                 free=False, dots=False, strict=None):
    """Find the reticle. Several kinds exist, tried in this order:

    1. pure white (strict mask), 2. grey-white (loose mask), 3. the orange
    scope caret, 4. a see-through white cross. A pure white reticle over bright
    scenery is spoiled by the loose test, and a thin grey one over grass is
    invisible to the strict test, so both run; the strict one first, the loose
    one only if the strict result is missing or weak.

    When the last hit was a scope or a faint reticle, that kind is tried first:
    the white tests would fail every frame and waste the time.
    """
    CALLS[0] += 1
    # a weak hit is double-checked with a fresh search only now and then:
    # every frame would triple the cost for no gain once the lock is right
    recheck = last is None or FORCE[0] or CALLS[0] % RECHECK_EVERY == 0
    FORCE[0] = False
    prev = PREV[0] or (LASTKIND[0] if MEMORY_ON[0] else "")
    if dots and prev == "scope":
        hit = _try_scope(frame, sz, last)
        if hit is not None:
            KIND[0] = PREV[0] = "scope"
            return hit
    if dots and prev == "warm":
        hit = _try_warm(frame, sz, last, min_score, rank, free, recheck)
        if hit is not None:
            KIND[0] = PREV[0] = "warm"
            return hit
    if dots and prev == "faint":
        hit = _try_faint(frame, sz, last, min_score, rank, free, recheck)
        if hit is not None:
            KIND[0] = PREV[0] = "faint"
            return hit
    KIND[0] = "white"
    if mask is None:
        mask = _white_mask(frame)
        if strict is None:
            strict = _white_mask(frame, WHITE_STRICT)
    best = None
    if strict is not None:
        best = _find_tracked(frame, sz, last, min_score, strict, rank, free,
                             dots, recheck)
        if best is not None and best[2] >= STRONG_HIT:
            PREV[0] = "white"
            return best
    loose = _find_tracked(frame, sz, last, min_score, mask, rank, free, dots,
                          recheck)
    if loose is not None and (best is None or loose[2] > best[2] + 0.02):
        best = loose
    # no (good) white reticle. With nothing at all, look for the other kinds
    # every frame; with a weak hit (a lone dot is a real reticle too, it is
    # what a rifle shows when aiming) only now and then.
    if dots and (best is None or (best[2] < STRONG_HIT and recheck)):
        scope = _try_scope(frame, sz, last)
        if scope is not None and (best is None or scope[2] > best[2]):
            KIND[0] = PREV[0] = "scope"
            return scope
    if dots and (best is None or (best[2] <= DOT_SCORE + 0.01 and recheck)) \
            and (last is not None or CALLS[0] % 2 == 0):
        faint = _try_faint(frame, sz, last, min_score, rank, free, recheck,
                           wide=best is None or recheck)
        if faint is not None and (best is None or faint[2] > best[2]):
            KIND[0] = PREV[0] = "faint"
            return faint
    if dots and best is None and (last is not None or CALLS[0] % 2 == 0):
        warm = _try_warm(frame, sz, last, min_score, rank, free, recheck)
        if warm is not None:
            KIND[0] = PREV[0] = "warm"
            return warm
    PREV[0] = "white" if best is not None else ""
    return best


def _find_tracked(frame, sz, last=None, min_score=None, mask=None, rank=None,
                  free=False, dots=False, recheck=True):
    """Find the reticle near the last spot, and double-check a weak hit.

    The search near the last spot is biased towards it. That is good for speed
    but a piece of the reticle (one arc of the brackets) that sits closer to
    the last spot can beat the real centre. So when the tracked hit is weak, a
    fresh search around the screen middle runs as well and the better hit wins.
    """
    if mask is None:
        mask = _white_mask(frame)
    hit = _find_reticle_once(frame, sz, last, min_score, mask, rank, free, dots)
    if (last is not None and recheck and hit is not None
            and hit[2] < STRONG_HIT):
        alt = _find_reticle_once(frame, sz, None, min_score, mask, rank,
                                 free, dots)
        if alt is not None and alt[2] > hit[2] + 0.02:
            return alt
    return hit


def _find_reticle_once(frame, sz, last=None, min_score=None, mask=None,
                       rank=None, free=False, dots=False):
    """Return ((x, y, score) in frame pixels) for the best reticle center.

    min_score  score needed to accept a spot (default MIN_SCORE)
    mask       white mask to use, if the caller already made one
    rank       optional function that scales the score of each candidate
    free       accept any small symmetric shape, not only a ring
    dots       also look for one small aim dot near the last hit
    """
    h, w = frame.shape[:2]
    if mask is None:
        mask = _white_mask(frame)
    ms = MIN_SCORE if min_score is None else min_score
    ii = _integral(mask)
    yy, xx = np.nonzero(mask)
    px = xx.astype(np.float32)
    py = yy.astype(np.float32)
    cx0, cy0 = w / 2.0, h / 2.0
    # keep the white pixels a little beyond the search radius: a reticle
    # near the edge of the zone has outer dashes that lie outside it
    disk = ((px - cx0) ** 2 + (py - cy0) ** 2) <= (sz.search + 34 * sz.s) ** 2
    px, py = px[disk], py[disk]
    if px.size < MIN_PIXELS:
        # too few white pixels for a reticle, but a lone aim dot is enough
        if dots and px.size >= DOT_MIN_PIXELS:
            return _find_dot(ii, w, h, sz, last, ms)
        return None
    if px.size > 160:
        st = int(np.ceil(px.size / 160.0))
        px, py = px[::st], py[::st]

    prior = 18.0 * sz.s

    def prior_factor(c):
        if last is None:
            # fresh search: lean towards the screen middle, so a bright
            # object far to the side does not beat the real reticle
            d = np.sqrt((c[:, 0] - cx0) ** 2 + (c[:, 1] - cy0) ** 2)
            return (1.0 / (1.0 + d / (1.5 * sz.search))).astype(np.float32)
        d = np.sqrt((c[:, 0] - last[0]) ** 2 + (c[:, 1] - last[1]) ** 2)
        return (1.0 / (1.0 + d / prior)).astype(np.float32)

    def refine(centers, radius):
        """Judge a few good spots again, pixel by pixel."""
        best_xy, best_score = None, 0.0
        for bx, by in centers:
            fine = _grid(bx, by, radius, 1.0, w, h)
            fs = _score(fine, px, py, ii, w, h, sz, free) * prior_factor(fine)
            if rank is not None and fs.max() > 0.0:
                keep = fs > 0.0
                fs[keep] = fs[keep] * rank(fine[keep])
            i = int(np.argmax(fs))
            if fs[i] > best_score:
                best_score = float(fs[i])
                best_xy = (float(fine[i, 0]), float(fine[i, 1]))
        return best_xy, best_score

    # a dot with dashes on all four sides is a very specific aim reticle
    if dots:
        ring = _find_dot_ring(mask, ii, w, h, sz, last)
        if ring is not None:
            return ring
        tri = _find_dot_tri(mask, ii, w, h, sz, last)
        if tri is not None:
            return tri

    # fast path: look near the last good spot only
    if last is not None:
        cand = _grid(last[0], last[1], sz.local_r, 3.0, w, h)
        scores = _score(cand, px, py, ii, w, h, sz, free) * prior_factor(cand)
        if rank is not None and scores.max() > 0.0:
            keep = scores > 0.0
            scores[keep] = scores[keep] * rank(cand[keep])
        top = int(np.argmax(scores))
        if scores[top] >= ms:
            xy, sc = refine([tuple(cand[top])], 3.6)
            if xy is not None:
                return xy[0], xy[1], sc

    # slow path: full search around the screen center
    cand = _grid(cx0, cy0, sz.search, max(5.0, 5.0 * sz.s), w, h)
    scores = _score(cand, px, py, ii, w, h, sz, free) * prior_factor(cand)
    if rank is not None and scores.max() > 0.0:
        keep = scores > 0.0
        scores[keep] = scores[keep] * rank(cand[keep])
    n = min(6, scores.size)
    order = np.argpartition(scores, -n)[-n:]
    order = order[np.argsort(scores[order])[::-1]]
    order = [i for i in order if scores[i] > 0.0]
    if not order:
        if dots:
            return _find_dot(ii, w, h, sz, last, ms)
        return None
    xy, sc = refine([tuple(cand[i]) for i in order], max(4.0, 4.0 * sz.s))
    if xy is None or sc < ms:
        if dots:
            return _find_dot(ii, w, h, sz, last, ms)
        return None
    return xy[0], xy[1], sc


def _find_dot(ii, w, h, sz, anchor, ms):
    """Find a small bright dot near the anchor.

    Fortnite hides the outer reticle when you aim and leaves one small dot.
    That dot is the aim point. It is too small for the shape test, so it gets
    its own search, close to the last good spot only.
    """
    if DOT_SCORE < ms:
        return None
    if anchor is None:
        # cold start: the reticle is always near the middle of the window
        anchor = (w / 2.0, h / 2.0)
    r = int(round(sz.dot_r))
    xs = np.arange(max(0, int(anchor[0]) - r), min(w - 1, int(anchor[0]) + r) + 1)
    ys = np.arange(max(0, int(anchor[1]) - r), min(h - 1, int(anchor[1]) + r) + 1)
    gx, gy = np.meshgrid(xs, ys)
    fx, fy = gx.ravel(), gy.ravel()
    small = _box(ii, w, h, fx, fy, int(round(3 * sz.s)))
    around = _box(ii, w, h, fx, fy, int(round(10 * sz.s)))
    ok = ((small >= DOT_MIN_PIXELS) & (small <= DOT_MAX_PIXELS)
          & (around <= small + DOT_EXTRA))
    if not ok.any():
        return None
    # the aim dot is the smallest white blob, not the biggest one: a reticle
    # dash is longer, so it must not win
    near = np.hypot(fx - anchor[0], fy - anchor[1])
    key = np.where(ok, small + 0.05 * near, 1e6)
    i = int(np.argmin(key))
    bx, by = float(fx[i]), float(fy[i])

    # a box sum is flat over the dot, so it cannot give the true middle.
    # Take the middle of the white pixels of the dot itself instead.
    r0 = int(round(3 * sz.s))
    xs = np.arange(max(0, int(bx) - r0), min(w - 1, int(bx) + r0) + 1)
    ys = np.arange(max(0, int(by) - r0), min(h - 1, int(by) + r0) + 1)
    gx, gy = np.meshgrid(xs, ys)
    m = _box(ii, w, h, gx.ravel(), gy.ravel(), 0).astype(np.float32)
    if m.sum() > 0:
        bx = float((gx.ravel() * m).sum() / m.sum())
        by = float((gy.ravel() * m).sum() / m.sum())
    return bx, by, DOT_SCORE


def _find_dot_ring(mask, ii, w, h, sz, anchor):
    """Find a small isolated dot that has white dashes on all four sides.

    Some aim reticles are four short dashes far out (about 33 px diagonal)
    plus a 2x2 dot in the middle. The shape test undervalues them (the dot
    and the far dashes pull its score down to about 0.49), so a lone white
    line elsewhere on screen can win. A dot with matching dashes in all four
    quarters, mirrored through the dot, is far too specific to be an accident:
    sparkles and field lines do not have it.
    """
    ys, xs = np.nonzero(mask)
    if xs.size < 8 or xs.size > 4000:
        return None
    fx = xs.astype(np.float32)
    fy = ys.astype(np.float32)
    r3 = int(round(3 * sz.s))
    small = _box(ii, w, h, fx, fy, r3)
    around = _box(ii, w, h, fx, fy, int(round(10 * sz.s)))
    ok = ((small >= DOT_MIN_PIXELS) & (small <= 12)
          & (around <= small + 2))
    if not ok.any():
        return None
    # one centre per dot: middle of the white pixels near each candidate
    cells = {}
    for x, y in zip(fx[ok], fy[ok]):
        cells.setdefault((int(x) // 4, int(y) // 4), (x, y))
    ax, ay = ((w / 2.0, h / 2.0) if anchor is None else anchor)
    picks = sorted(cells.values(),
                   key=lambda c: (c[0] - ax) ** 2 + (c[1] - ay) ** 2)[:24]
    cents = set()
    for x, y in picks:
        near = (np.abs(fx - x) <= r3) & (np.abs(fy - y) <= r3)
        cents.add((round(float(fx[near].mean()) * 2) / 2.0,
                   round(float(fy[near].mean()) * 2) / 2.0))
    lo_r, hi_r = 8.0 * sz.s, 62.0 * sz.s
    best = None
    for cx, cy in cents:
        dx, dy = fx - cx, fy - cy
        r = np.hypot(dx, dy)
        ring = (r >= lo_r) & (r <= hi_r)
        n = int(ring.sum())
        if n < 12 or n > 200:
            continue
        rx, ry = dx[ring], dy[ring]
        quarters = [((rx > 0) & (ry > 0)).sum(), ((rx < 0) & (ry > 0)).sum(),
                    ((rx > 0) & (ry < 0)).sum(), ((rx < 0) & (ry < 0)).sum()]
        if min(quarters) < 3:
            continue
        pxr, pyr = fx[ring], fy[ring]
        p_pt = _box(ii, w, h, np.clip(2 * cx - pxr, 0, w - 1),
                    np.clip(2 * cy - pyr, 0, h - 1), 2) > 0
        p_x = _box(ii, w, h, np.clip(2 * cx - pxr, 0, w - 1), pyr, 2) > 0
        sym = min(float(p_pt.mean()), float(p_x.mean()))
        if sym < 0.6:
            continue
        sc = 0.7 + 0.3 * min(1.0, sym)
        if anchor is not None:
            sc -= 0.0005 * float(np.hypot(cx - anchor[0], cy - anchor[1]))
        if best is None or sc > best[2]:
            best = (cx, cy, sc)
    return best


def _find_dot_tri(mask, ii, w, h, sz, anchor):
    """Find a small dot with two dashes above (left and right) and a tick below.

    One of the weapon reticles is exactly that: a 2x2 dot in the middle, two
    short slanted dashes about 8 px out and 5 px up, and a vertical tick about
    9 px down. The general shape test settles on the dashes or on the tick
    (about 5 to 10 px off), because the aim point is only the little dot.
    """
    ys, xs = np.nonzero(mask)
    if xs.size < 8 or xs.size > 4000:
        return None
    fx = xs.astype(np.float32)
    fy = ys.astype(np.float32)
    s = sz.s
    r2 = max(1, int(round(2 * s)))
    small = _box(ii, w, h, fx, fy, r2)
    near5 = _box(ii, w, h, fx, fy, int(round(5 * s)))
    ok = (small >= DOT_MIN_PIXELS) & (small <= 12) & (near5 <= small + 1)
    if not ok.any():
        return None
    cells = {}
    for x, y in zip(fx[ok], fy[ok]):
        cells.setdefault((int(x) // 4, int(y) // 4), (x, y))
    ax, ay = ((w / 2.0, h / 2.0) if anchor is None else anchor)
    picks = sorted(cells.values(),
                   key=lambda c: (c[0] - ax) ** 2 + (c[1] - ay) ** 2)[:24]
    best = None
    for x, y in picks:
        near = (np.abs(fx - x) <= r2) & (np.abs(fy - y) <= r2)
        cx, cy = float(fx[near].mean()), float(fy[near].mean())
        dx, dy = fx - cx, fy - cy

        def count(x0, x1, y0, y1):
            return int(((dx >= x0 * s) & (dx <= x1 * s)
                        & (dy >= y0 * s) & (dy <= y1 * s)).sum())

        if (count(-12, -5, -9, -2) < 2 or count(5, 12, -9, -2) < 2
                or count(-2, 2, 6, 13) < 3):
            continue
        # nothing else close by: the whole thing is about 24 x 16 px
        if count(-16, 16, -14, 16) > 70 or count(-3, 3, -14, -3) > 0:
            continue
        sc = 0.78
        if anchor is not None:
            sc -= 0.0005 * float(np.hypot(cx - anchor[0], cy - anchor[1]))
        if best is None or sc > best[2]:
            best = (round(cx * 2) / 2.0, round(cy * 2) / 2.0, sc)
    return best


def _faint_mask(frame, near=None):
    """Pixels that look like a see-through white line over the scene.

    Some reticles (the bow's four-dash cross) are white drawn at 30-60% opacity,
    so they are never bright enough for the white test. Blending white at
    opacity a over a background colour c gives c + a * (255 - c): every colour
    channel rises by the SAME fraction of its headroom. Shading and texture
    scale channels by their own value instead, so they fail this test.
    """
    if near is not None:
        # only look around the last spot: a quarter of the work
        fh, fw = frame.shape[:2]
        x0, y0 = max(0, int(near[0]) - 56), max(0, int(near[1]) - 56)
        x1, y1 = min(fw, int(near[0]) + 57), min(fh, int(near[1]) + 57)
        out = np.zeros((fh, fw), bool)
        out[y0:y1, x0:x1] = _faint_mask(frame[y0:y1, x0:x1])
        return out
    f = frame[:, :, :3].astype(np.float32)
    h, w = f.shape[:2]
    r = FAINT_RADIUS
    pad = np.pad(f, ((r + 1, r), (r + 1, r), (0, 0)), mode="edge")
    c = pad.cumsum(0).cumsum(1)
    n = (2 * r + 1) ** 2
    bg = (c[2 * r + 1:, 2 * r + 1:] - c[:h, 2 * r + 1:]
          - c[2 * r + 1:, :w] + c[:h, :w]) / n
    head = 255.0 - bg
    delta = f - bg
    alpha = delta / np.maximum(head, 1.0)
    a_min, a_max = alpha.min(axis=2), alpha.max(axis=2)
    return ((head.min(axis=2) >= FAINT_HEADROOM) & (delta.min(axis=2) >= 14.0)
            & (a_min >= 0.18) & (a_max <= 0.95) & (a_max - a_min <= 0.22))


def _shift(m, dx, dy):
    """out[y, x] = m[y + dy, x + dx]; false where that falls outside."""
    h, w = m.shape
    out = np.zeros_like(m)
    ys0, ys1 = max(0, -dy), min(h, h - dy)
    xs0, xs1 = max(0, -dx), min(w, w - dx)
    if ys1 > ys0 and xs1 > xs0:
        out[ys0:ys1, xs0:xs1] = m[ys0 + dy:ys1 + dy, xs0 + dx:xs1 + dx]
    return out


def _orange_mask(frame, dim=False):
    """Thin orange-yellow lines, like the red-dot scope reticle.

    dim=True also accepts the darker orange the stem shows over dark ground.
    """
    b = frame[:, :, 0].astype(np.int16)
    g = frame[:, :, 1].astype(np.int16)
    r = frame[:, :, 2].astype(np.int16)
    rmin, gap = (SCOPE_R_MIN - 70, SCOPE_RB_GAP - 30) if dim else (
        SCOPE_R_MIN, SCOPE_RB_GAP)
    return ((r >= rmin) & (r - b >= gap) & (b <= 110)
            & (g >= r * 0.30) & (g <= r))


def _warm_mask(frame):
    """Orange / salmon / yellow pixels: holo sights, red dots, bracket reticles.

    The orange of these sights is washed out ((233,158,117) for a holo ring), so
    the blue channel is allowed to be well above zero. Sky, grass and stone are
    not redder than green by this much.
    """
    b = frame[:, :, 0].astype(np.int16)
    g = frame[:, :, 1].astype(np.int16)
    r = frame[:, :, 2].astype(np.int16)
    return (r >= WARM_R_MIN) & (r - b >= WARM_RB_GAP) & (r - g >= 25)


def _thin(m):
    """Drop pixels inside solid areas (ring, medallion, lettering, ground):
    a reticle line has few neighbours, a filled area has many."""
    ii = _integral(m)
    cnt = np.zeros(m.shape, np.int32)
    cnt[2:-2, 2:-2] = (ii[5:, 5:] - ii[:-5, 5:] - ii[5:, :-5] + ii[:-5, :-5])
    return m & (cnt <= 11)


def _tolerant(m):
    """Grow a mask by one pixel in all eight directions."""
    d = m.copy()
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            d |= _shift(m, dx, dy)
    return d


def _find_scope(frame, sz, near=None, _crop=False):
    """Find the tip of the scope reticle: a thin orange caret (^) with a long
    vertical stem under it. Returns (x, y, score) for the tip, or None.

    Inside a red-dot scope the game draws no white reticle, only this orange
    one, and it moves with the stick like the normal one. The tip of the big
    caret is the aim point. A caret alone could be a roof or a ring edge; a
    caret with a straight stem 50-90 px under its tip is not an accident.
    """
    if near is not None:
        # search a window around the last tip: the stem hangs below the tip
        x0 = max(0, int(near[0]) - 40)
        y0 = max(0, int(near[1]) - 30)
        x1 = min(frame.shape[1], int(near[0]) + 41)
        y1 = min(frame.shape[0], int(near[1]) + int(100 * sz.s))
        hit = _find_scope(frame[y0:y1, x0:x1], sz, None, True)
        if hit is None:
            return None
        gx, gy = hit[0] + x0, hit[1] + y0
        fw, fh = frame.shape[1], frame.shape[0]
        if (gx - fw / 2.0) ** 2 + (gy - fh / 2.0) ** 2 > (sz.search + 20) ** 2:
            return None
        return gx, gy, hit[2]
    h, w = frame.shape[:2]
    m = _orange_mask(frame)
    if m.sum() < 25:
        return None
    m = _thin(m)
    if m.sum() < 25:
        return None
    d = _tolerant(m)                           # one pixel of tolerance
    dd = _tolerant(_thin(_orange_mask(frame, dim=True)))   # for the stem
    k = max(6, int(round(8 * sz.s)))
    arms = np.zeros(m.shape, np.float32)
    for i in range(1, k + 1):                  # both diagonal arms of the caret
        arms += _shift(d, -i, i) & _shift(d, i, i)
    arms /= k                                  # both arms present at each step
    stem = np.zeros(m.shape, np.float32)
    valid = np.zeros(m.shape, np.float32)
    inside = np.ones(m.shape, bool)
    for off in range(int(50 * sz.s), int(90 * sz.s) + 1, 2):
        stem += _shift(dd, 0, off)
        valid += _shift(inside, 0, off)
    stem = np.where(valid >= 6, stem / np.maximum(valid, 1), 0.0)
    tip = d & ~(_shift(d, 0, -2) & _shift(d, 0, -3))   # nothing solid above
    score = (0.55 * arms + 0.45 * stem) * tip
    yy, xx = np.mgrid[0:h, 0:w]
    far = (xx - w / 2.0) ** 2 + (yy - h / 2.0) ** 2 > (sz.search + 20) ** 2
    if not _crop:
        score[far] = 0.0
    score[(arms < 0.6) | (stem < 0.5)] = 0.0
    i = int(np.argmax(score))
    if score.flat[i] <= 0.0:
        return None
    ty, tx = divmod(i, w)
    return float(tx), float(ty), float(min(1.0, 0.55 + 0.45 * score.flat[i]))


def _spread(m):
    """Grow a true/false map by one pixel in the four main directions."""
    out = m.copy()
    out[1:, :] |= m[:-1, :]
    out[:-1, :] |= m[1:, :]
    out[:, 1:] |= m[:, :-1]
    out[:, :-1] |= m[:, 1:]
    return out


class ReticleModel:
    """The shape of the reticle, saved from one clean hit."""

    def __init__(self):
        self.off = None     # offsets from the center, in frame pixels
        self.wt = None      # weight of each offset

    def clear(self):
        self.off = None
        self.wt = None

    def learn(self, mask, cx, cy, sz):
        """Save the white points in a small disk around a good hit."""
        r = int(round(sz.tpl_r))
        h, w = mask.shape[:2]
        x0, x1 = max(0, int(cx) - r), min(w, int(cx) + r + 1)
        y0, y1 = max(0, int(cy) - r), min(h, int(cy) + r + 1)
        if x1 - x0 < 8 or y1 - y0 < 8:
            return False
        yy, xx = np.nonzero(mask[y0:y1, x0:x1])
        x = xx + x0 - int(cx)
        y = yy + y0 - int(cy)
        keep = (x * x + y * y) <= sz.tpl_r * sz.tpl_r
        x, y = x[keep], y[keep]
        if x.size < MIN_PIXELS:
            return False
        if x.size > TPL_POINTS:
            st = int(np.ceil(x.size / float(TPL_POINTS)))
            x, y = x[::st], y[::st]
        self.off = np.stack([x, y], axis=1).astype(np.int32)
        self.wt = np.ones(x.size, np.float32)
        return True

    def coverage(self, cand, mask, w, h):
        """Share of the saved pattern that is white around each candidate."""
        if self.off is None:
            return None
        xs = np.clip(cand[:, 0:1].astype(np.int32) + self.off[None, :, 0], 0, w - 1)
        ys = np.clip(cand[:, 1:2].astype(np.int32) + self.off[None, :, 1], 0, h - 1)
        hit = mask[ys, xs].astype(np.float32)
        return (hit * self.wt[None, :]).sum(axis=1) / float(self.wt.sum())


class Detector:
    """Detector v3: saved pattern, frame difference, HUD boxes, soft limits."""

    def __init__(self, sz, learn=True, calib=None):
        self.sz = sz
        self.learn_on = learn
        self.model = ReticleModel()
        self.prev_gray = None
        self.lost = 0
        self.samples = []      # (stick x, stick y, offset x, offset y)
        self.gain = 0.0        # frame px per full stick push
        self.gain_y = None     # separate gain for the up/down axis (calibration)
        self.flip_y = False    # pad reports the stick up as negative
        self.fit_err = 0.0     # mean fit error in px
        self.fits = 0          # how many times the fit was updated
        self.stick_hits = 0    # clean hits used by the fit
        self.proven = False    # is the stick allowed to steer the crosshair
        self.misses = 0        # hits in a row that did not follow the stick
        self.max_off = 0.0     # biggest reticle offset seen (px)
        self.ghost = 0         # frames the stick alone may steer
        self.hint = None       # predicted center for this frame
        self.good_hits = 0     # clean frames in a row
        self.announced = False
        self.rects = [(x0 * sz.s, y0 * sz.s, x1 * sz.s, y1 * sz.s)
                      for x0, y0, x1, y1 in HUD_RECTS]
        a = np.linspace(0.0, 2.0 * np.pi, 48, endpoint=False)
        self.ring = (np.stack([np.cos(a), np.sin(a)], axis=1)
                     * sz.ring_r).astype(np.float32)
        # a saved stick calibration gives a working fit from the first frame.
        # It is only a start: the follow check still drops it at once if the
        # reticle stops following the stick (a different Tweak Zone setting).
        if (calib and calib.get("n", 0) >= 120
                and 0 < calib.get("err", 99) <= 6.0 and calib.get("gain_x")):
            self.gain = float(calib["gain_x"])
            self.gain_y = float(calib.get("gain_y", self.gain))
            self.flip_y = bool(calib.get("flip_y", False))
            self.fit_err = float(calib["err"])
            self.max_off = float(calib.get("max_off", 0.0)) * sz.s
            self.stick_hits = STICK_PROVEN_HITS
            self.fits = STICK_FITS
            self.proven = True
            self.announced = True

    def reset(self):
        self.model.clear()
        self.prev_gray = None
        self.lost = 0
        self.ghost = 0
        self.hint = None
        self.good_hits = 0

    def _learn_gain(self, ox, oy, sx, sy):
        """Fit offset = gain * stick from clean, locked hits.

        The gain may come out negative, and the up axis may be flipped, because
        pad drivers do not agree on the sign of an axis. The fit with the
        smaller error wins, so a flipped axis does not spoil the fit.
        """
        if (sx * sx + sy * sy) ** 0.5 < STICK_MIN:
            return
        self.samples.append((sx, sy, ox, oy))
        if len(self.samples) > STICK_KEEP:
            self.samples.pop(0)
        self.stick_hits += 1
        if len(self.samples) < 12 or len(self.samples) % 6:
            return
        best = None
        for flip in (False, True):
            num = den = 0.0
            for a, b, c, d in self.samples:
                nb = -b if flip else b
                num += a * c + nb * d
                den += a * a + nb * nb
            if den <= 0.0:
                continue
            g = num / den
            err = 0.0
            for a, b, c, d in self.samples:
                nb = -b if flip else b
                err += ((c - g * a) ** 2 + (d - g * nb) ** 2) ** 0.5
            err /= len(self.samples)
            if best is None or err < best[2]:
                best = (g, flip, err)
        if best is None:
            return
        self.gain, self.flip_y, self.fit_err = best
        self.gain_y = None
        self.fits += 1
        self.proven = (self.stick_hits >= STICK_PROVEN_HITS
                       and self.fits >= STICK_FITS
                       and self.fit_err <= STICK_ERR)
        if self.proven and not self.announced:
            self.announced = True
            print(f"stick fit proven: {abs(self.gain):.0f} px per full stick, "
                  f"error {self.fit_err:.1f} px, {self.stick_hits} hits")

    def _drop_fit(self):
        """Stop steering with the stick at once and learn the fit again."""
        self.proven = False
        self.ghost = 0
        self.hint = None
        self.gain = 0.0
        self.gain_y = None
        self.flip_y = False
        self.fit_err = 0.0
        self.fits = 0
        self.stick_hits = 0
        self.misses = 0
        self.samples.clear()
        self.announced = False
        print("stick fit dropped: the reticle did not follow the stick")

    def _follow_check(self, hit, stick):
        """Drop the trust in the stick if the reticle stops following it."""
        if not self.proven or stick is None or self.hint is None:
            return
        if len(hit) > 2 and hit[2] <= DOT_SCORE + 0.01:
            return     # a lone dot is weak proof: a stray speck must not
                       # make the tool distrust a stick fit that is good
        if (stick[0] * stick[0] + stick[1] * stick[1]) ** 0.5 < STICK_MIN:
            return
        d = ((hit[0] - self.hint[0]) ** 2 +
             (hit[1] - self.hint[1]) ** 2) ** 0.5
        if d <= STICK_MISS_PX:
            self.misses = 0
            return
        self.misses += 1
        if self.misses >= STICK_MISS_MAX:
            self._drop_fit()

    def predict(self, sx, sy, w, h):
        """Where the reticle should be, from the stick alone.

        Nothing comes back until the fit is proven over many clean hits.
        """
        if not self.proven or self.gain == 0.0:
            return None
        oy_ = -sy if self.flip_y else sy
        gy = self.gain if self.gain_y is None else self.gain_y
        ox, oy = self.gain * sx, gy * oy_
        lim = self.max_off * 1.15 if self.max_off > 0.0 else 0.0
        m = (ox * ox + oy * oy) ** 0.5
        if lim > 0.0 and m > lim:
            ox, oy = ox * lim / m, oy * lim / m
        return w / 2.0 + ox, h / 2.0 + oy

    def _hud_mask(self, w, h, region):
        """True where a fixed HUD box covers the capture area."""
        out = np.zeros((h, w), bool)
        for x0, y0, x1, y1 in self.rects:
            ax0 = int(max(0, round(x0 - region["left"])))
            ax1 = int(min(w, round(x1 - region["left"])))
            ay0 = int(max(0, round(y0 - region["top"])))
            ay1 = int(min(h, round(y1 - region["top"])))
            if ax1 > ax0 and ay1 > ay0:
                out[ay0:ay1, ax0:ax1] = True
        return out

    def detect(self, frame, region, last=None, locked=False, stick=None):
        h, w = frame.shape[:2]
        mask = _white_mask(frame)
        drop = self._hud_mask(w, h, region)
        if drop.any():
            mask &= ~drop

        gray = frame[:, :, 1]
        changed = None
        if self.prev_gray is not None and self.prev_gray.shape == gray.shape:
            changed = np.abs(gray.astype(np.int16) -
                             self.prev_gray.astype(np.int16)) > DIFF_MIN
        self.prev_gray = gray.copy()

        # while re-locking, keep only the pixels that moved. Fixed HUD parts
        # and still scenery then drop out. After a long loss the filter is
        # switched off, so a still reticle can still be found again.
        if changed is not None and not locked and self.lost < 45:
            changed = _spread(changed)
            if changed.any():
                mask &= changed

        strict = mask & _white_mask(frame, WHITE_STRICT)
        model = self.model

        def rank(cand):
            cov = model.coverage(cand, mask, w, h)
            if cov is None:
                return np.ones(cand.shape[0], np.float32)
            return (0.45 + 0.55 * cov).astype(np.float32)

        if locked:
            ms = MIN_LOCKED
        elif self.lost > 20:
            ms = MIN_LOST_LONG
        else:
            ms = MIN_LOST

        # the stick gives the reticle offset almost exactly, so look there
        self.hint = None
        anchor = last
        if stick is not None:
            pred = self.predict(stick[0], stick[1], w, h)
            if pred is not None:
                self.hint = pred
                anchor = pred

        hit = find_reticle(frame, self.sz, anchor, min_score=ms, mask=mask,
                           rank=rank, free=True, dots=True, strict=strict)
        # a lone dot far from where the stick says the reticle is, while the
        # stick is pushed, is a stray white speck (scope, menu, sparkle)
        if (hit is not None and self.hint is not None and stick is not None
                and hit[2] <= DOT_SCORE + 0.01
                and (stick[0] ** 2 + stick[1] ** 2) ** 0.5 >= STICK_MIN
                and ((hit[0] - self.hint[0]) ** 2 +
                     (hit[1] - self.hint[1]) ** 2) ** 0.5
                > STICK_MISS_PX * self.sz.s):
            hit = None
        scope = hit is not None and KIND[0] == "scope"
        if hit is not None:
            self.lost = 0
            self.good_hits += 1
            ox, oy = hit[0] - w / 2.0, hit[1] - h / 2.0
            self.max_off = max(self.max_off, (ox * ox + oy * oy) ** 0.5)
            if (locked and stick is not None and hit[2] > DOT_SCORE + 0.01
                    and not scope):
                self._learn_gain(ox, oy, stick[0], stick[1])
            if stick is not None and not scope:
                self._follow_check(hit, stick)
            # save the pattern only after 10 clean frames in a row, so a
            # stray bright shape on the desktop does not become the pattern
            if (self.learn_on and locked and self.model.off is None
                    and self.good_hits >= 10 and hit[2] >= LEARN_SCORE):
                full = _white_mask(frame)
                if drop.any():
                    full &= ~drop
                if self.model.learn(full, hit[0], hit[1], self.sz):
                    print(f"pattern saved: {self.model.off.shape[0]} points")
        else:
            self.lost += 1
            self.good_hits = 0
        return hit


# ------------------------------------------------------------- tracker ---


def _agree(hit, last, pending, pending_n, sz, hint=None, extra=0.0):
    """Two-frame check. Return (hit or None, pending, pending_n, hold).

    A small aim dot is always checked twice, because one white speck is easy
    to confuse with a dot.
    """
    weak = len(hit) > 2 and hit[2] <= DOT_SCORE + 1e-3
    if hint is not None and not weak:
        d = ((hit[0] - hint[0]) ** 2 + (hit[1] - hint[1]) ** 2) ** 0.5
        if d <= sz.confirm_px:
            return hit, None, 0, False     # the stick already agrees
    if last is not None and not weak:
        jump = ((hit[0] - last[0]) ** 2 + (hit[1] - last[1]) ** 2) ** 0.5
        if jump <= sz.confirm_jump + extra:
            return hit, None, 0, False         # small step: trust it
    near = 9e9
    if pending is not None:
        near = ((hit[0] - pending[0]) ** 2 + (hit[1] - pending[1]) ** 2) ** 0.5
    if near > sz.confirm_px and pending_n < CONFIRM_TRIES:
        return None, (hit[0], hit[1]), pending_n + 1, True
    return hit, None, 0, False


def key_down(vk):
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def save_snap(sct, shot, cx, cy, tag, hit=None):
    """Save the capture square and a wide picture around it into snaps/.

    These pictures show what the game really looked like when the tracker
    failed or was wrong, so the detector can be tuned against real frames.
    """
    try:
        import mss.tools
        folder = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              "snaps")
        os.makedirs(folder, exist_ok=True)
        note = "none" if hit is None else f"{hit[0]:.0f}_{hit[1]:.0f}"
        base = os.path.join(folder,
                            f"{time.strftime('%H%M%S')}_{tag}_hit{note}")
        mss.tools.to_png(shot.rgb, shot.size, output=base + "_small.png")
        sw, sh = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
        ww, wh = min(900, sw), min(600, sh)
        wide = sct.grab({"left": max(0, cx - ww // 2),
                         "top": max(0, cy - wh // 2),
                         "width": ww, "height": wh})
        mss.tools.to_png(wide.rgb, wide.size, output=base + "_wide.png")
        print(f"snap saved: {base}")
    except Exception as exc:
        print(f"snap failed: {exc}")


HOTKEYS = (VK_F6, VK_F7, VK_F8, VK_F9, VK_F10)
KIND_NAMES = {"white": "Reticle", "scope": "Scope", "faint": "Faint reticle",
              "warm": "Sight reticle"}


def fit_stick_calibration(samples):
    """Fit offset = gain * stick for each axis from (sx, sy, ox, oy) samples.

    Returns a dict (gain_x, gain_y, flip_y, err, n, max_off, dead) or None
    when the data is too thin to trust (few samples, or never a firm push).
    """
    pts = [s for s in samples if (s[0] ** 2 + s[1] ** 2) ** 0.5 >= 0.25]
    if len(pts) < 120:
        return None
    mags = [(s[0] ** 2 + s[1] ** 2) ** 0.5 for s in pts]
    if max(mags) < 0.7:
        return None
    best = None
    for flip in (False, True):
        nx = dx = ny = dy = 0.0
        for a, b, c, d in pts:
            b = -b if flip else b
            nx += a * c
            dx += a * a
            ny += b * d
            dy += b * b
        if dx <= 0 or dy <= 0:
            continue
        gx, gy = nx / dx, ny / dy
        err = sum(((c - gx * a) ** 2 + (d - gy * (-b if flip else b)) ** 2) ** 0.5
                  for a, b, c, d in pts) / len(pts)
        if best is None or err < best[3]:
            best = (gx, gy, flip, err)
    if best is None:
        return None
    gx, gy, flip, err = best
    offs = sorted((s[2] ** 2 + s[3] ** 2) ** 0.5 for s in samples)
    max_off = offs[int(len(offs) * 0.97)] if offs else 0.0
    # dead zone: smallest stick push at which the reticle really moves
    dead = 0.0
    for k in range(0, 14):
        lo, hi = k * 0.05, (k + 1) * 0.05
        seg = [(s[2] ** 2 + s[3] ** 2) ** 0.5 for s in samples
               if lo <= (s[0] ** 2 + s[1] ** 2) ** 0.5 < hi]
        if len(seg) >= 5 and sum(seg) / len(seg) > 3.0:
            dead = lo
            break
    return {"gain_x": round(gx, 2), "gain_y": round(gy, 2),
            "flip_y": bool(flip), "err": round(err, 2), "n": len(pts),
            "max_off": round(float(max_off), 1), "dead": round(dead, 2)}


class Grabber(threading.Thread):
    """Takes the next screen picture while the detector works on the last one.

    Grabbing costs about 8 ms and detecting 10-20 ms. One after the other they
    cap the tracker near 35 fps; side by side the slower of the two sets the
    pace. The tracker asks for a picture with request() and collects it with get().
    """

    def __init__(self, region):
        super().__init__(daemon=True)
        self.region = region
        self.cond = threading.Condition()
        self.want = threading.Event()
        self.shot = None
        self.seq = 0
        self.taken = 0
        self.stop_flag = False
        self.err = None

    def run(self):
        try:
            with MSS() as s:
                while not self.stop_flag:
                    if not self.want.wait(0.25):
                        continue
                    self.want.clear()
                    sh = s.grab(self.region)
                    with self.cond:
                        self.shot = sh
                        self.seq += 1
                        self.cond.notify_all()
        except Exception as exc:          # the tracker falls back to grabbing itself
            self.err = exc

    def request(self):
        self.want.set()

    def get(self, timeout=0.4):
        with self.cond:
            if self.cond.wait_for(lambda: self.seq != self.taken or self.err is not None, timeout):
                if self.seq != self.taken:
                    self.taken = self.seq
                    return self.shot
        return None


class Tracker(threading.Thread):
    def __init__(self, cx, cy, follow, sz, detector=None, verbose=False,
                 use_stick=True, smooth=True, cfg=None, calib_seconds=0.0,
                 status_path=None):
        super().__init__(daemon=True)
        self.cfg = cfg
        self.smooth_arg = smooth
        self.smooth_on = smooth
        self.smooth = (Smoother(), Smoother())
        self.cx, self.cy, self.follow = cx, cy, follow
        self.screen0 = (user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))
        self.sz = sz
        self.detector = detector
        self.verbose = verbose
        self.stick = Stick() if use_stick else None
        self.stick_on = self.stick is not None and self.stick.kind != "none"
        self.lock = threading.Lock()
        self.state = {"x": cx, "y": cy, "show": True, "fps": 0.0, "ok": False,
                      "color": COLOR_OFF, "paused": False, "status": "starting",
                      "kind": "", "det_ms": 0.0, "pct": 0.0, "proven": False,
                      "bright": False, "fire": False}
        self.toasts = []
        self.calib_seconds = calib_seconds
        self.status_path = status_path
        self.quit = False
        self.recenter = False
        self.snap_now = False

    def snapshot(self):
        with self.lock:
            return dict(self.state)

    def _lost_reason(self, frame):
        """A short guess why the reticle was lost, for the on-screen message."""
        try:
            lum = float(frame[::6, ::6, :3].mean())
        except Exception:
            return "not found"
        if WARM_BIG[0]:
            return "gold pop-up on screen"
        if lum > 165:
            return "very bright scene"
        if lum < 20:
            return "very dark scene"
        return "not in the search area"

    def toast(self, text):
        with self.lock:
            self.toasts.append(text)

    def pop_toasts(self):
        with self.lock:
            t, self.toasts = self.toasts, []
        return t

    def _ghost(self, stick, sx, sy):
        """Steer the crosshair with the stick alone for a few frames."""
        d = self.detector
        if d is None or stick is None or d.ghost <= 0 or not d.proven:
            return None
        pred = d.predict(stick[0], stick[1], self.sz.capture, self.sz.capture)
        if pred is None:
            return None
        half = self.sz.capture // 2
        tx = self.cx + pred[0] - half
        ty = self.cy + pred[1] - half
        d.ghost -= 1
        return sx + (tx - sx) * 0.5, sy + (ty - sy) * 0.5

    def _write_status(self, extra):
        if not self.status_path:
            return
        data = {"pid": os.getpid(), "time": time.time(), "version": VERSION,
                "cx": self.cx, "cy": self.cy, "scale": self.sz.s}
        data.update(self.snapshot())
        data.update(extra)
        tmp = self.status_path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f)
            os.replace(tmp, self.status_path)
        except Exception:
            pass

    def _poll_commands(self):
        if os.path.exists(STOP_PATH):
            self.quit = True
            return
        try:
            with open(CMD_PATH, "r", encoding="utf-8") as f:
                words = f.read().split()
            os.remove(CMD_PATH)
        except OSError:
            return
        for w in words:
            if w == "snap":
                self.snap_now = True
            elif w == "recenter":
                self.recenter = True
            elif w == "toggle":
                with self.lock:
                    self.state["show"] = not self.state["show"]
            elif w == "quit":
                self.quit = True

    def run(self):
        half = self.sz.capture // 2
        region = {
            "left": self.cx - half,
            "top": self.cy - half,
            "width": self.sz.capture,
            "height": self.sz.capture,
        }
        cfg = self.cfg
        det = self.detector
        last = None
        lost = 0
        hold = False
        pending = None
        pending_n = 0
        sx, sy = float(self.cx), float(self.cy)
        frames = 0
        frame = None
        det_sum = 0.0
        t_start = time.perf_counter()
        prev = {}
        pad_prev = False
        lost_since, last_snap, snaps, shot = None, -99.0, 0, None
        live = {"lead": 0.0, "cap": 0.0, "fast": True, "idle": True,
                "focus": True, "keys": {VK_F6: "preset", VK_F7: "snap",
                                        VK_F8: "toggle", VK_F9: "recenter",
                                        VK_F10: "quit"},
                "pad": 0, "auto_out": False, "pulse": False}
        t_cfg = t_cmd = t_game = t_run = t_status = t_pad = t_chk = t_rescan = 0.0
        pad_up = had_pad = bool(self.stick is not None and self.stick.kind != "none"
                                and self.stick.connected())
        raw_hist = collections.deque(maxlen=30)
        raw_prev = raw_cur = None
        running, focused, paused = False, True, False
        pct = 0.0
        t_prev = time.perf_counter()
        was_proven = False
        kind_now, kind_n, kind_told = "", 0, ""
        lost_told = False
        stick_prev, stick_v, t_stick = None, [0.0, 0.0], 0.0
        calib = None
        if self.calib_seconds > 0:
            calib = {"t_end": time.perf_counter() + 4.0 + self.calib_seconds,
                     "t_go": time.perf_counter() + 4.0, "samples": [],
                     "told": 0, "done": None}
            self.toast("Stick calibration: get ready")
        MEMORY_ON[0] = True
        if cfg is not None:
            LASTKIND[0] = cfg.data["memory"].get("last_kind", "") or ""

        def refresh():
            if cfg is None:
                return
            cfg.reload_if_changed()
            t = cfg.data["tracking"]
            live["lead"] = float(t["lead_ms"]) / 1000.0
            live["cap"] = float(t["fps_cap"])
            live["fast"] = bool(t["fast_recheck"])
            live["idle"] = bool(t["idle_throttle"])
            live["focus"] = bool(cfg.data["game"]["only_when_focused"])
            hk = cfg.data["hotkeys"]
            live["keys"] = {KEY_VK[hk[a]]: a for a in HOTKEY_ACTIONS}
            live["pad"] = PAD_COMBOS.get(cfg.data["pad_toggle"], 0)
            live["auto_out"] = bool(cfg.style().get("outline_auto"))
            live["pulse"] = bool(cfg.style().get("pulse"))
            gp = cfg.data["game_pad"]
            shape = ((gp["deadzone"] / 100.0, gp["curve"] == "exponential")
                     if gp["use_in_fit"] else None)
            if self.stick is not None:
                self.stick.shape = shape
            self.smooth_on = self.smooth_arg and bool(t["smoothing"])
            strength = (live.get("auto_str", t["smooth_strength"]) if t["smooth_auto"]
                        else t["smooth_strength"])
            fc = 8.0 * (0.0625 ** (strength / 100.0))
            for sm in self.smooth:
                sm.fc = fc

        refresh()

        if self.stick is not None:
            if self.stick.kind == "xinput":
                print(f"controller: XInput pad {self.stick.slot + 1}, "
                      "stick sync on")
            elif self.stick.kind == "joystick":
                print(f"controller: joystick pad {self.stick.joy + 1} "
                      f'"{self.stick.name}" (right stick on axes '
                      f"{self.stick.axes[0][2]} and {self.stick.axes[1][2]}), "
                      "stick sync on")
            else:
                print("controller: none found (XInput or joystick), "
                      "stick sync is off")

        grab = None
        if cfg is not None and cfg.data["tracking"].get("pipeline", True):
            grab = Grabber(region)
            grab.start()
            grab.request()
        with MSS() as sct:
            while not self.quit:
                t_loop = time.perf_counter()
                if t_loop - t_cfg > 0.4:
                    t_cfg = t_loop
                    refresh()
                if t_loop - t_chk > 1.0:
                    t_chk = t_loop
                    if (user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)) != self.screen0:
                        self.toast("Screen size changed: restarting")
                        EXIT_CODE[0] = 4
                        self.quit = True
                    if self.stick is not None:
                        up = self.stick.connected() if self.stick.kind != "none" else False
                        if up != pad_up:
                            pad_up = up
                            if pad_up:
                                self.toast("Controller connected")
                            elif had_pad:
                                self.toast("Controller disconnected")
                            had_pad = had_pad or pad_up
                        if not up and t_loop - t_rescan > 2.0:
                            t_rescan = t_loop
                            fresh = Stick()
                            if fresh.kind != "none":
                                self.stick = fresh
                                self.stick_on = True
                                pad_up = False      # next check announces it
                    if (cfg is not None and cfg.data["tracking"]["smooth_auto"]
                            and len(raw_hist) >= 30):
                        xs = [p[0] for p in raw_hist]
                        ys = [p[1] for p in raw_hist]
                        if max(xs) - min(xs) < 4 and max(ys) - min(ys) < 4:
                            jit = float(np.sqrt(np.var(xs) + np.var(ys)))
                            live["auto_str"] = auto_strength(
                                jit, cfg.data["tracking"]["smooth_strength"])
                            fc = 8.0 * (0.0625 ** (live["auto_str"] / 100.0))
                            for sm in self.smooth:
                                sm.fc = fc
                if t_loop - t_cmd > 0.25:
                    t_cmd = t_loop
                    self._poll_commands()
                    if self.quit:
                        break

                for vk, action in list(live["keys"].items()):
                    now_down = key_down(vk)
                    if now_down and not prev.get(vk, True):
                        if action == "toggle":
                            with self.lock:
                                self.state["show"] = not self.state["show"]
                                shown_now = self.state["show"]
                            print("crosshair", "on" if shown_now else "off")
                            self.toast("Crosshair on" if shown_now
                                       else "Crosshair off")
                        elif action == "snap":
                            self.snap_now = True
                            self.toast("Debug picture saved")
                        elif action == "recenter":
                            self.recenter = True
                            self.toast("Re-locking: searching again")
                        elif action == "preset" and cfg is not None:
                            self.toast("Look: " + cfg.cycle_preset())
                        elif action == "quit":
                            self.quit = True
                    prev[vk] = now_down

                if live["pulse"]:
                    fire = key_down(0x01) or (
                        self.stick is not None
                        and self.stick.trigger(fire_for(cfg, self.stick)))
                    if fire != self.state.get("fire"):
                        with self.lock:
                            self.state["fire"] = fire
                elif self.state.get("fire"):
                    with self.lock:
                        self.state["fire"] = False

                if live["pad"] and self.stick is not None and t_loop - t_pad > 0.05:
                    t_pad = t_loop
                    held = (self.stick.buttons() & live["pad"]) == live["pad"]
                    if held and not pad_prev:
                        with self.lock:
                            self.state["show"] = not self.state["show"]
                            shown_now = self.state["show"]
                        self.toast("Crosshair on" if shown_now else "Crosshair off")
                    pad_prev = held

                # only work while the game window has focus
                if live["focus"] and t_loop - t_game > 0.25:
                    t_game = t_loop
                    if t_loop - t_run > 2.0:
                        t_run = t_loop
                        running = game_running()
                    fg = foreground_exe()
                    focused = fg is None or is_game_exe(fg)
                paused = live["focus"] and running and not focused
                if paused:
                    with self.lock:
                        self.state["paused"] = True
                        self.state["status"] = "paused"
                    if t_loop - t_status > 0.5:
                        t_status = t_loop
                        self._write_status({"game": running,
                                            "focused": focused})
                    last = None
                    time.sleep(0.12)
                    continue
                if self.state["paused"]:
                    with self.lock:
                        self.state["paused"] = False
                    if det is not None:
                        det.reset()
                    last = None
                    pending, pending_n = None, 0

                if self.recenter:
                    last = None
                    pending, pending_n = None, 0
                    if det is not None:
                        det.reset()
                    sx, sy = float(self.cx), float(self.cy)
                    FORCE[0] = True
                    PREV[0] = ""
                    SCOPE_LAST[0] = None
                    self.recenter = False

                hit = None
                hold = False
                det_ms = 0.0
                stick = None
                if self.follow:
                    if self.stick is not None:
                        stick = self.stick.read()
                    shot = grab.get() if grab is not None else None
                    if shot is None:
                        shot = sct.grab(region)
                        if grab is not None and grab.err is not None:
                            grab = None
                    if grab is not None:
                        grab.request()          # the next picture, while we detect
                    frame = np.asarray(shot)
                    if live["auto_out"] and frames % 12 == 0:
                        lum = float(frame[::6, ::6, :3].mean())
                        with self.lock:
                            was = self.state.get("bright", False)
                            self.state["bright"] = (lum > 135.0 if not was
                                                    else lum > 105.0)
                    t0 = time.perf_counter()
                    if det is not None:
                        hit = det.detect(frame, region, last,
                                         last is not None, stick)
                    elif last is not None or lost % 3 == 0:
                        # the full search costs more, so retry it every 3rd frame
                        hit = find_reticle(frame, self.sz, last)
                    det_ms = (time.perf_counter() - t0) * 1000.0

                    tf = TRACE[0]
                    if tf is not None:
                        hint_ = None if det is None else det.hint
                        sk = ("", "") if stick is None else (
                            f"{stick[0]:.3f}", f"{stick[1]:.3f}")
                        ht = (f"{hit[0] - half:.1f},{hit[1] - half:.1f},"
                              f"{hit[2]:.2f}" if hit is not None else ",,")
                        hn = (",", ) if hint_ is None else (
                            f"{hint_[0] - half:.1f},{hint_[1] - half:.1f}",)
                        tf.write(f"{time.perf_counter():.3f},{sk[0]},{sk[1]},"
                                 f"{0 if hit is None else 1},{ht},"
                                 f"{int(bool(det is not None and det.proven))},"
                                 f"{hn[0]},"
                                 f"{KIND[0] if hit is not None else ''},"
                                 f"{det_ms:.1f}\n")
                        if frames % 120 == 0:
                            tf.flush()

                    # snapshots for debugging: F7 by hand, or by itself when
                    # the reticle has been missing for 2 seconds
                    now_t = time.perf_counter()
                    if hit is not None:
                        lost_since = None
                    elif lost_since is None:
                        lost_since = now_t
                    if self.snap_now:
                        self.snap_now = False
                        save_snap(sct, shot, self.cx, self.cy, "manual", hit)
                    elif (lost_since is not None and now_t - lost_since > 2.0
                          and now_t - last_snap > 6.0 and snaps < 40):
                        last_snap, snaps = now_t, snaps + 1
                        save_snap(sct, shot, self.cx, self.cy, "lost", hit)

                    # a weak hit while aiming is checked again at once, not
                    # only every 8th frame: it may be a wrong lock
                    if (live["fast"] and hit is not None and len(hit) > 2
                            and hit[2] < STRONG_HIT and frames % 2 == 0):
                        moving = (stick is not None and
                                  (stick[0] ** 2 + stick[1] ** 2) ** 0.5
                                  >= STICK_MIN)
                        jumped = (last is not None and
                                  (hit[0] - last[0]) ** 2 + (hit[1] - last[1]) ** 2
                                  > (5.0 * self.sz.s) ** 2)
                        if moving or jumped:
                            FORCE[0] = True

                if hit is not None:
                    # two-frame check: a new spot, or a big jump, must show up
                    # twice before the crosshair moves there
                    hint = None if det is None else det.hint
                    sp_ = (stick_v[0] ** 2 + stick_v[1] ** 2) ** 0.5
                    hit, pending, pending_n, hold = _agree(
                        hit, last, pending, pending_n, self.sz, hint,
                        extra=min(45.0, 9.0 * sp_) * self.sz.s)

                if hit is not None:
                    fx, fy, score = hit
                    tx = self.cx + fx - half
                    ty = self.cy + fy - half
                    raw_hist.append((tx, ty))
                    now_s = time.perf_counter()
                    raw_prev, raw_cur = raw_cur, (tx, ty)
                    if last is None:
                        sx, sy = tx, ty
                        self.smooth[0].reset(sx, now_s)
                        self.smooth[1].reset(sy, now_s)
                    else:
                        # a very big jump between two frames is halved; it is
                        # measured against the last RAW position, not the smoothed
                        # one, which lags behind and made fast moves look like jumps
                        if raw_prev is not None and (
                                (tx - raw_prev[0]) ** 2 + (ty - raw_prev[1]) ** 2
                                > self.sz.max_step ** 2):
                            tx = raw_prev[0] + (tx - raw_prev[0]) * 0.5
                            ty = raw_prev[1] + (ty - raw_prev[1]) * 0.5
                        if self.smooth_on:
                            boost = min(60.0, 15.0 * (stick_v[0] ** 2 + stick_v[1] ** 2) ** 0.5)
                            sx = self.smooth[0].step(tx, now_s, boost)
                            sy = self.smooth[1].step(ty, now_s, boost)
                        else:
                            sx, sy = tx, ty
                    last = (fx, fy)
                    lost = 0
                    LASTKIND[0] = KIND[0]
                    if det is not None:
                        det.ghost = (PRED_MAX_FRAMES if det.proven else 0)
                elif hold:
                    pass                 # wait one frame, keep the crosshair
                else:
                    g = self._ghost(stick, sx, sy)
                    if g is not None:
                        sx, sy = g       # no reticle: trust the stick a bit
                    else:
                        last = None
                        pending, pending_n = None, 0
                        lost += 1
                        if lost > self.sz.hold_frames:
                            sx += (self.cx - sx) * LOST_DRIFT
                            sy += (self.cy - sy) * LOST_DRIFT

                if hit is None:
                    # the position was moved by hold / ghost / drift: the
                    # filter must start again from where the crosshair is
                    self.smooth[0].reset(sx)
                    self.smooth[1].reset(sy)

                if hit is None and not hold:
                    color = COLOR_OFF          # red: nothing found
                elif (self.stick_on and det is not None and not det.proven):
                    color = COLOR_WAIT         # yellow: sync not proven yet
                else:
                    color = COLOR              # green: locked and working

                # stick speed, for the latency lead
                if stick is not None:
                    if stick_prev is not None and 0 < t_loop - t_stick < 0.1:
                        dt_ = t_loop - t_stick
                        for i in (0, 1):
                            v = (stick[i] - stick_prev[i]) / dt_
                            stick_v[i] += 0.35 * (v - stick_v[i])
                    stick_prev, t_stick = stick, t_loop
                lx = ly = 0.0
                if (live["lead"] > 0 and hit is not None and stick is not None
                        and det is not None and det.proven):
                    p0 = det.predict(stick[0], stick[1], 0.0, 0.0)
                    p1 = det.predict(stick[0] + stick_v[0] * live["lead"],
                                     stick[1] + stick_v[1] * live["lead"],
                                     0.0, 0.0)
                    if p0 is not None and p1 is not None:
                        cap_ = 40.0 * self.sz.s
                        lx = max(-cap_, min(cap_, p1[0] - p0[0]))
                        ly = max(-cap_, min(cap_, p1[1] - p0[1]))

                # tracking quality over about 10 seconds
                dt_f = min(0.2, t_loop - t_prev)
                t_prev = t_loop
                found = 1.0 if (hit is not None or hold) else 0.0
                pct += (found - pct) * (1.0 - float(np.exp(-dt_f / 10.0)))

                # on-screen messages
                if hit is not None:
                    if kind_told == "" or lost_told:
                        self.toast("Locked: " + KIND_NAMES.get(KIND[0], "Reticle"))
                        kind_told = KIND[0]
                    lost_told = False
                    if KIND[0] == kind_now:
                        kind_n += 1
                    else:
                        kind_now, kind_n = KIND[0], 0
                    if kind_n == 5 and cfg is not None:
                        cfg.set_kind_look(kind_now)
                    if kind_n == 30 and kind_now != kind_told:
                        kind_told = kind_now
                        self.toast(KIND_NAMES.get(kind_now, "Reticle"))
                elif (lost_since is not None and not lost_told
                      and time.perf_counter() - lost_since > 2.0):
                    lost_told = True
                    self.toast("Reticle lost: " + self._lost_reason(frame))
                if det is not None:
                    if det.proven and not was_proven:
                        self.toast("Stick sync ready")
                    elif was_proven and not det.proven:
                        self.toast("Stick sync lost, relearning")
                    was_proven = det.proven

                # stick calibration run
                if calib is not None:
                    now_c = time.perf_counter()
                    if calib["done"] is None:
                        if (now_c >= calib["t_go"] and hit is not None
                                and stick is not None and len(hit) > 2
                                and hit[2] > DOT_SCORE + 0.01
                                and KIND[0] != "scope"):
                            calib["samples"].append(
                                (stick[0], stick[1], hit[0] - half, hit[1] - half))
                        if now_c >= calib["t_go"] and calib["told"] == 0:
                            calib["told"] = 1
                            self.toast("Push the right stick slowly: all "
                                       "directions, some full pushes")
                        if now_c >= calib["t_end"]:
                            res = fit_stick_calibration(calib["samples"])
                            calib["done"] = now_c
                            if res is None:
                                self.toast("Not enough data: push the stick "
                                           "harder and keep the reticle visible")
                                print("stick calibration failed: not enough data "
                                      f"({len(calib['samples'])} samples)")
                            else:
                                if cfg is not None:
                                    cfg.data["calibration"] = dict(
                                        res, date=time.strftime("%Y-%m-%d %H:%M"),
                                        screen_h=int(round(self.sz.s * 1080)))
                                    cfg.save()
                                self.toast(f"Calibrated: {res['gain_x']:.0f} / "
                                           f"{res['gain_y']:.0f} px per push")
                                print("stick calibration saved:", res)
                    elif now_c - calib["done"] > 3.0:
                        self.quit = True

                status = ("calibrating" if calib is not None and calib["done"] is None
                          else "tracking" if hit is not None or hold
                          else "resting" if lost > LONG_LOST_FRAMES else "lost")
                with self.lock:
                    self.state["x"], self.state["y"] = sx + lx, sy + ly
                    self.state["tdet"] = time.perf_counter()
                    self.state["ok"] = hit is not None
                    self.state["color"] = color
                    self.state["status"] = status
                    self.state["kind"] = KIND[0] if hit is not None else ""
                    self.state["det_ms"] = det_ms
                    self.state["pct"] = pct
                    self.state["proven"] = bool(det is not None and det.proven)
                if t_loop - t_status > 0.5:
                    t_status = t_loop
                    self._write_status({"game": running, "focused": focused,
                                        "gain": 0.0 if det is None else abs(det.gain)})

                if lost > LONG_LOST_FRAMES and self.follow and live["idle"]:
                    # nothing found for a while (menu, bus, loading): searching
                    # at full speed only steals CPU from the game
                    time.sleep(0.1 if lost > 600 else LONG_LOST_SLEEP)
                elif live["cap"] > 0:
                    spare = 1.0 / live["cap"] - (time.perf_counter() - t_loop)
                    if spare > 0:
                        time.sleep(spare)

                frames += 1
                det_sum += det_ms
                if frames % 60 == 0:
                    dt = time.perf_counter() - t_start
                    avg_ms = det_sum / 60.0
                    det_sum = 0.0
                    with self.lock:
                        self.state["fps"] = 60.0 / dt if dt > 0 else 0.0
                    t_start = time.perf_counter()
                    if self.verbose:
                        extra = ""
                        if det is not None:
                            d = det
                            if d.proven:
                                stick_s = f"proven {abs(d.gain):.0f} px"
                            elif d.samples:
                                stick_s = (f"learning {d.stick_hits}"
                                           f"/{STICK_PROVEN_HITS}")
                            else:
                                stick_s = "off"
                            extra = (f"  max {d.max_off:.0f} px"
                                     f"  stick {stick_s}")
                        if hit is not None:
                            print(f"{self.state['fps']:5.1f} fps  "
                                  f"offset {sx - self.cx:+6.1f},{sy - self.cy:+6.1f}"
                                  f"  score {hit[2]:.2f}  {avg_ms:4.1f} ms{extra}")
                        else:
                            print(f"{self.state['fps']:5.1f} fps  reticle not found"
                                  f"  {avg_ms:4.1f} ms  (lost {lost}){extra}")
        if cfg is not None and LASTKIND[0]:
            try:
                cfg.data["memory"]["last_kind"] = LASTKIND[0]
                cfg.save()
            except Exception:
                pass


# -------------------------------------------------------------- overlay ---


def arm_coords(x, y, sz):
    a, g = sz.arm, sz.gap
    return [
        (x - a, y, x - g, y),
        (x + g, y, x + a, y),
        (x, y - a, x, y - g),
        (x, y + g, x, y + a),
    ]


def style_prims(st, s):
    """Shapes of a crosshair style, relative to its center, in screen px."""
    a = max(2, int(round(st["size"] * s)))
    g = min(a - 1, max(0, int(round(st["gap"] * s))))
    shape = st["shape"]
    P = []
    if shape == "cross":
        P += [("line", -a, 0, -g, 0), ("line", g, 0, a, 0),
              ("line", 0, -a, 0, -g), ("line", 0, g, 0, a)]
    elif shape == "t":
        P += [("line", -a, 0, -g, 0), ("line", g, 0, a, 0),
              ("line", 0, g, 0, a)]
    elif shape == "x":
        d = 0.7071
        P += [("line", -a * d, -a * d, -g * d, -g * d),
              ("line", g * d, g * d, a * d, a * d),
              ("line", a * d, -a * d, g * d, -g * d),
              ("line", -g * d, g * d, -a * d, a * d)]
    elif shape == "circle":
        P.append(("ring", a))
    elif shape == "diamond":
        P += [("line", 0, -a, a, 0), ("line", a, 0, 0, a),
              ("line", 0, a, -a, 0), ("line", -a, 0, 0, -a)]
    elif shape == "square":
        P += [("line", -a, -a, a, -a), ("line", a, -a, a, a),
              ("line", a, a, -a, a), ("line", -a, a, -a, -a)]
    elif shape == "chevron":
        P += [("line", -a, a * 0.6, 0, -a * 0.4), ("line", 0, -a * 0.4, a, a * 0.6)]
    elif shape == "triangle":
        P += [("line", 0, -a, a, a * 0.8), ("line", a, a * 0.8, -a, a * 0.8),
              ("line", -a, a * 0.8, 0, -a)]
    elif shape == "bracket":
        e = max(2.0, a * 0.5)
        for sx_ in (-1, 1):
            for sy_ in (-1, 1):
                P += [("line", sx_ * a, sy_ * a, sx_ * (a - e), sy_ * a),
                      ("line", sx_ * a, sy_ * a, sx_ * a, sy_ * (a - e))]
    elif shape == "image":
        P.append(("image", a))
    if st["dot"] or shape == "dot":
        P.append(("dot", max(1, int(round(st["dot_size"] * s)))))
    return P


def _conf_colour(conf):
    """Red (lost) to green (locked) for the confidence ring."""
    c = max(0.0, min(1.0, float(conf)))
    return "#%02x%02x%02x" % (int(255 * (1 - c)), int(200 * c + 40 * (1 - c)), 60)


class Drawer:
    """Draws one crosshair style on a tk canvas and moves it cheaply."""

    def __init__(self, canvas, scale):
        self.c = canvas
        self.s = scale
        self.items = []
        self.ow = 0
        self.style = None
        self.color = None
        self.visible = False
        self.imgs = []
        self.conf_item = None
        self.conf = None

    def _image(self, name, size_px):
        """Load crosshairs/<name> and scale it to about size_px wide."""
        try:
            img = tk.PhotoImage(file=os.path.join(IMAGE_DIR, name))
            w = max(1, img.width())
            if size_px >= w:
                img = img.zoom(max(1, int(round(size_px / w))))
            else:
                img = img.subsample(max(1, int(round(w / size_px))))
            return img
        except Exception:
            return None

    def rebuild(self, style):
        c = self.c
        for it, _p, _o in self.items:
            c.delete(it)
        self.items = []
        if self.conf_item is not None:
            c.delete(self.conf_item)
            self.conf_item = None
        self.imgs = []
        self.style = dict(style)
        self.color = None
        s = self.s
        th = max(1, int(round(style["thickness"] * s)))
        self.ow = max(1, int(round(s))) if style["outline"] else 0
        prims = style_prims(style, s)
        layers = ([("#000000", th + 2 * self.ow, True)] if self.ow else [])
        layers.append(("#ffffff", th, False))
        for colour, width, is_out in layers:
            for p in prims:
                if p[0] == "image":
                    if is_out:
                        continue
                    img = self._image(style.get("image", ""), p[1] * 2)
                    if img is None:
                        continue
                    self.imgs.append(img)
                    it = c.create_image(0, 0, image=img, state="hidden")
                elif p[0] == "line":
                    it = c.create_line(0, 0, 0, 0, fill=colour, width=width,
                                       capstyle="projecting", state="hidden")
                elif p[0] == "dot":
                    it = c.create_oval(0, 0, 0, 0, fill=colour, outline="",
                                       state="hidden")
                else:
                    it = c.create_oval(0, 0, 0, 0, fill="", outline=colour,
                                       width=width, state="hidden")
                self.items.append((it, p, is_out))
        if style.get("confidence"):
            self.conf_item = c.create_oval(0, 0, 0, 0, outline="#00ff66",
                                           width=max(1, int(round(s))), state="hidden")
        self.visible = False

    def draw(self, x, y, color, conf=None):
        c = self.c
        ow = self.ow
        if self.conf_item is not None and conf is not None:
            r = max(4, int(round(self.style["size"] * self.s))) + int(5 * self.s)
            c.coords(self.conf_item, x - r, y - r, x + r, y + r)
            c.itemconfigure(self.conf_item, state="normal", outline=_conf_colour(conf))
        for it, p, is_out in self.items:
            k = p[0]
            if k == "line":
                c.coords(it, x + p[1], y + p[2], x + p[3], y + p[4])
            elif k == "image":
                c.coords(it, x, y)
            else:
                r = p[1] + (ow if (is_out and k == "dot") else 0)
                c.coords(it, x - r, y - r, x + r, y + r)
        if color != self.color:
            self.color = color
            for it, p, is_out in self.items:
                if not is_out:
                    if p[0] == "image":
                        continue
                    if p[0] == "ring":
                        c.itemconfigure(it, outline=color)
                    else:
                        c.itemconfigure(it, fill=color)
        if not self.visible:
            self.visible = True
            for it, _p, _o in self.items:
                c.itemconfigure(it, state="normal")

    def hide(self):
        if self.conf_item is not None:
            self.c.itemconfigure(self.conf_item, state="hidden")
        if self.visible:
            self.visible = False
            for it, _p, _o in self.items:
                self.c.itemconfigure(it, state="hidden")


def keep_out_of_capture(root):
    """Hide our own window from screen capture.

    Without this the crosshair is part of every captured frame and it covers
    part of the game reticle, which pulls the measured center away.
    """
    if os.environ.get("RETICLE_SHOW_IN_CAPTURE"):
        return False                  # test switch only: lets a screenshot see us
    try:
        hwnd = user32.GetParent(root.winfo_id()) or root.winfo_id()
    except Exception:
        return
    for flag in (0x11, 0x01):      # exclude from capture, else black it out
        try:
            if user32.SetWindowDisplayAffinity(wintypes.HWND(hwnd), flag):
                return True
        except Exception:
            return False
    return False


def click_through(root):
    root.update_idletasks()
    hwnd = user32.GetParent(root.winfo_id()) or root.winfo_id()
    style = user32.GetWindowLongW(wintypes.HWND(hwnd), GWL_EXSTYLE)
    style |= WS_EX_TRANSPARENT | WS_EX_LAYERED | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
    user32.SetWindowLongW(wintypes.HWND(hwnd), GWL_EXSTYLE, style)


def run_overlay(cx, cy, follow, sz, detector=None, verbose=False,
                use_stick=True, smooth=True, cfg=None, calib_seconds=0.0,
                status_path=None):
    if tk is None:
        raise SystemExit("tkinter is missing, cannot draw the overlay")
    if cfg is None:
        cfg = Config()

    width = user32.GetSystemMetrics(0)
    height = user32.GetSystemMetrics(1)

    root = tk.Tk()
    root.overrideredirect(True)
    root.geometry(f"{width}x{height}+0+0")
    root.configure(bg=KEY_COLOR)
    root.attributes("-topmost", True)
    try:
        root.attributes("-transparentcolor", KEY_COLOR)
    except tk.TclError:
        pass

    canvas = tk.Canvas(root, width=width, height=height, bg=KEY_COLOR,
                       bd=0, highlightthickness=0)
    canvas.pack()
    drawer = Drawer(canvas, sz.s)
    font_small = ("Consolas", max(9, int(10 * sz.s)))
    font_toast = ("Segoe UI Semibold", max(11, int(14 * sz.s)))
    fps_bg = canvas.create_text(13 * sz.s, 11 * sz.s, anchor="nw", text="",
                                fill="#000000", font=font_small, state="hidden")
    fps_fg = canvas.create_text(12 * sz.s, 10 * sz.s, anchor="nw", text="",
                                fill="#E6EDF3", font=font_small, state="hidden")
    toast_bg = canvas.create_text(width / 2 + 1, 81 * sz.s, anchor="n", text="",
                                  fill="#000000", font=font_toast, state="hidden")
    toast_fg = canvas.create_text(width / 2, 80 * sz.s, anchor="n", text="",
                                  fill="#FFFFFF", font=font_toast, state="hidden")

    try:                       # 1 ms timers: Windows otherwise waits ~15 ms
        ctypes.windll.winmm.timeBeginPeriod(1)
    except Exception:
        pass
    tracker = Tracker(cx, cy, follow, sz, detector, verbose, use_stick, smooth,
                      cfg=cfg, calib_seconds=calib_seconds,
                      status_path=status_path)
    tracker.start()
    click_through(root)
    hidden = keep_out_of_capture(root)

    glide = Glide(cfg.data["tracking"]["glide"])
    seen = {"serial": -1, "last_xy": None, "alpha": None, "fps_t": 0.0,
            "toast_until": 0.0, "queue": []}

    def tick():
        if tracker.quit:
            root.destroy()
            return
        now = time.perf_counter()
        s = tracker.snapshot()
        base = cfg.style()
        auto_on = bool(base.get("outline_auto") and not base["outline"]
                       and s.get("bright"))
        pulse_on = bool(base.get("pulse") and s.get("fire"))
        if (seen["serial"] != cfg.serial or seen.get("auto") != auto_on
                or seen.get("pulse") != pulse_on):
            seen["serial"] = cfg.serial
            seen["auto"] = auto_on
            seen["pulse"] = pulse_on
            eff = dict(base)
            if auto_on:
                eff["outline"] = True
            if pulse_on:
                eff["size"] = int(eff["size"] * 1.35) + 1
                eff["gap"] = eff["gap"] + 2
            drawer.rebuild(eff)
            seen["last_xy"] = None
            alpha = base["opacity"] / 100.0
            if alpha != seen["alpha"]:
                seen["alpha"] = alpha
                try:
                    root.attributes("-alpha", alpha)
                except tk.TclError:
                    pass
        st = base
        if not s["show"] or s["paused"]:
            drawer.hide()
            glide.reset()
        else:
            glide.set_mode(cfg.data["tracking"]["glide"])
            x, y = glide.update(s["x"], s["y"], now, s.get("tdet"))
            lxy = seen["last_xy"]
            col = (st["color"] if st["color_mode"] == "custom"
                   else s.get("color", COLOR))
            # only redraw when the crosshair moved by a visible amount
            if (lxy is None or abs(x - lxy[0]) >= 0.25 or abs(s.get("pct", 0) - seen.get("pct", 0)) > 0.04
                    or abs(y - lxy[1]) >= 0.25 or col != drawer.color
                    or not drawer.visible):
                seen["last_xy"] = (x, y)
                seen["pct"] = s.get("pct", 0.0)
                drawer.draw(x, y, col, s.get("pct", 0.0))

        disp = cfg.data["display"]
        # fps / time readout
        if disp["show_fps"] and not s["paused"]:
            if now - seen["fps_t"] > 0.5:
                seen["fps_t"] = now
                txt = (f"{s['fps']:.0f} fps   {s['det_ms']:.1f} ms   "
                       f"{s['status']}" + (f"   {s['kind']}" if s["kind"] else ""))
                for it in (fps_bg, fps_fg):
                    canvas.itemconfigure(it, text=txt, state="normal")
        else:
            canvas.itemconfigure(fps_bg, state="hidden")
            canvas.itemconfigure(fps_fg, state="hidden")

        # messages
        seen["queue"] += tracker.pop_toasts()
        if now > seen["toast_until"]:
            if seen["queue"] and disp["toasts"] and not s["paused"]:
                msg = seen["queue"].pop(0)
                seen["queue"] = seen["queue"][-2:]
                for it in (toast_bg, toast_fg):
                    canvas.itemconfigure(it, text=msg, state="normal")
                seen["toast_until"] = now + 1.8
            else:
                seen["queue"] = []
                canvas.itemconfigure(toast_bg, state="hidden")
                canvas.itemconfigure(toast_fg, state="hidden")
        root.after(3, tick)

    print(f"overlay on {width}x{height}, center {cx},{cy}, follow={follow}")
    if detector is None:
        kind = "v2 (shape only)"
    elif detector.learn_on:
        kind = "v3 (confirm, HUD, pattern)"
    else:
        kind = "v3 (confirm, HUD, no pattern)"
    print(f"detector {kind}, zone +/-{sz.search:.0f} px, "
          f"capture {sz.capture}x{sz.capture}")
    print("crosshair color: green = reticle locked, "
          "yellow = locked but stick sync not proven, red = no reticle")
    print("crosshair hidden from capture:", "yes" if hidden else "no")
    print("F6 next look   F7 save debug picture   F8 on/off   "
          "F9 recenter   F10 quit")
    root.after(50, tick)
    root.mainloop()
    tracker.quit = True
    try:
        ctypes.windll.winmm.timeEndPeriod(1)
    except Exception:
        pass
    for leftover in (tracker.status_path, STOP_PATH):
        if leftover:
            try:
                os.remove(leftover)
            except OSError:
                pass


# ------------------------------------------------------------- selftest ---


def _draw_ring(frame, cx, cy, radius, thickness, gaps=4):
    yy, xx = np.mgrid[0:frame.shape[0], 0:frame.shape[1]]
    d = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
    ang = np.degrees(np.arctan2(yy - cy, xx - cx)) % 360
    step = 360.0 / gaps
    ring = (np.abs(d - radius) <= thickness) & (((ang % step) > 20) & ((ang % step) < step - 20))
    frame[ring, 0:3] = 255


def _draw_arc(frame, cx, cy, radius, a0, a1):
    yy, xx = np.mgrid[0:frame.shape[0], 0:frame.shape[1]]
    d = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
    ang = np.degrees(np.arctan2(yy - cy, xx - cx)) % 360
    arc = (np.abs(d - radius) <= 1.6) & (ang > a0) & (ang < a1) & ((ang % 6) < 4)
    frame[arc, 0:3] = 255


def selftest(cx, cy):
    sz = Sizes(1080)
    ok = True

    # 1. a ring reticle, with a bright pickaxe-like trail next to it
    size = sz.capture
    frame = np.zeros((size, size, 4), np.uint8)
    ring = (size / 2 + 12, size / 2 - 9)
    _draw_ring(frame, ring[0], ring[1], 22, 1.8)
    _draw_arc(frame, ring[0] + 52, ring[1] + 30, 26, 60, 150)
    got = find_reticle(frame, sz, None)
    good = got is not None and abs(got[0] - ring[0]) <= 2 and abs(got[1] - ring[1]) <= 2
    print("ring next to a trail:", "PASS" if good else f"FAIL {got}",
          "" if got is None else f"score {got[2]:.2f}")
    ok &= good

    # 2. the same trail alone must not be picked up
    frame2 = np.zeros((size, size, 4), np.uint8)
    _draw_arc(frame2, size / 2, size / 2, 26, 60, 150)
    got2 = find_reticle(frame2, sz, None)
    good2 = got2 is None
    print("trail alone:", "PASS" if good2 else f"FAIL {got2}")
    ok &= good2

    # 3. v3 detector: the fixed HUD boxes are dropped
    det = Detector(sz)
    corner = int(310 * sz.s) - 60        # capture starts under the minimap
    drop = det._hud_mask(sz.capture, sz.capture,
                         {"left": corner, "top": corner,
                          "width": sz.capture, "height": sz.capture})
    mid = sz.capture // 2
    good3 = bool(drop[10, 10]) and not bool(drop[mid, mid])
    print("hud box dropped:", "PASS" if good3 else "FAIL")
    ok &= good3

    # 4. v3 detector: save the pattern, then find the reticle after a move
    size5 = sz.capture
    region5 = {"left": cx - size5 // 2, "top": cy - size5 // 2,
               "width": size5, "height": size5}
    f5 = np.zeros((size5, size5, 4), np.uint8)
    _draw_ring(f5, size5 / 2, size5 / 2, 22, 1.8)
    h5 = None
    for _ in range(12):
        h5 = det.detect(f5, region5, None if h5 is None else (h5[0], h5[1]),
                        h5 is not None)
    f6 = np.zeros((size5, size5, 4), np.uint8)
    _draw_ring(f6, size5 / 2 + 6, size5 / 2 - 4, 22, 1.8)
    h6 = det.detect(f6, region5, None if h5 is None else (h5[0], h5[1]),
                    h5 is not None)
    good4 = (h5 is not None and h6 is not None and det.model.off is not None
             and abs(h6[0] - (size5 / 2 + 6)) <= 2
             and abs(h6[1] - (size5 / 2 - 4)) <= 2)
    npts = 0 if det.model.off is None else det.model.off.shape[0]
    print("v3 pattern learn and move:", "PASS" if good4 else f"FAIL {h5} {h6}",
          f"({npts} points)")
    ok &= good4

    # 5. two-frame check: a new spot or a big jump waits for a second frame
    a1, p1, n1, h1 = _agree((100.0, 100.0), None, None, 0, sz)
    a2, p2, n2, h2 = _agree((101.0, 102.0), None, p1, n1, sz)
    a3, p3, n3, h3 = _agree((180.0, 40.0), (100.0, 100.0), None, 0, sz)
    a4, p4, n4, h4 = _agree((180.0, 40.0), (100.0, 100.0), None, 0, sz,
                            (181.0, 41.0))
    good5 = (a1 is None and h1 and a2 is not None and not h2
             and a3 is None and h3 and a4 is not None and not h4)
    print("two-frame check:", "PASS" if good5 else f"FAIL {a1} {a2} {a3}")
    ok &= good5

    # 6. stick fit: stays off until many clean hits prove it
    def feed(det, n):
        for i in range(n):
            a = 0.7 if i % 2 else -0.4
            b = 0.6 if i % 3 else -0.5
            det._learn_gain(35.0 * a, 35.0 * b, a, b)

    det3 = Detector(sz)
    early = det3.predict(0.5, 0.0, sz.capture, sz.capture)
    feed(det3, 12)
    young = det3.predict(0.5, 0.0, sz.capture, sz.capture)
    feed(det3, STICK_PROVEN_HITS + 12)
    got6 = det3.predict(0.5, -0.3, sz.capture, sz.capture)
    good6 = (early is None and young is None and det3.proven
             and got6 is not None
             and abs(got6[0] - (sz.capture / 2 + 17.5)) <= 1.0
             and abs(got6[1] - (sz.capture / 2 - 10.5)) <= 1.0)
    print("stick fit proven late:", "PASS" if good6 else f"FAIL {got6}",
          f"(gain {det3.gain:.0f}, error {det3.fit_err:.1f} px, "
          f"{det3.stick_hits} hits)")
    ok &= good6

    # 7. a reticle that does not follow the stick drops the fit at once
    det4 = Detector(sz)
    feed(det4, STICK_PROVEN_HITS + 12)
    for _ in range(STICK_MISS_MAX):
        det4.hint = (100.0, 100.0)
        det4._follow_check((300.0, 300.0), (0.7, 0.0))
    good7 = (not det4.proven and det4.ghost == 0
             and det4.predict(0.7, 0.0, sz.capture, sz.capture) is None)
    print("stick fit dropped on miss:", "PASS" if good7 else "FAIL")
    ok &= good7

    # 8. aim dot: when you aim, only one small dot is left near the last hit
    f8 = np.zeros((size5, size5, 4), np.uint8)
    f8[size5 // 2 - 12:size5 // 2 - 10, size5 // 2 - 12:size5 // 2 - 10,
       0:3] = 255
    got8 = find_reticle(f8, sz, (size5 / 2, size5 / 2), min_score=0.40,
                        free=True, dots=True)
    good8 = (got8 is not None
             and abs(got8[0] - (size5 / 2 - 11)) <= 3
             and abs(got8[1] - (size5 / 2 - 11)) <= 3)
    print("aim dot found:", "PASS" if good8 else f"FAIL {got8}")
    ok &= good8

    # 9. scope reticle: orange caret with a stem, tip is the aim point
    fr9 = np.zeros((sz.capture, sz.capture, 4), np.uint8)
    fr9[:, :, 3] = 255
    tx9, ty9 = sz.capture // 2 - 12, sz.capture // 2 - 8
    for i in range(10):
        for x in (tx9 - i, tx9 + i):
            fr9[ty9 + i, x, :3] = (0, 140, 230)          # B, G, R
    fr9[ty9 + 55:ty9 + 95, tx9, :3] = (0, 120, 215)
    got9 = find_reticle(fr9, sz, None, min_score=0.4, free=True, dots=True)
    scope9 = KIND[0] == "scope"
    block9 = np.zeros_like(fr9)
    block9[:, :, 3] = 255
    block9[40:130, 40:130, :3] = (0, 140, 230)           # a solid orange patch
    none9 = _find_scope(block9, sz) is None
    good9 = (got9 is not None and scope9 and abs(got9[0] - tx9) <= 1.5
             and abs(got9[1] - ty9) <= 1.5 and none9)
    print("scope caret tip found:", "PASS" if good9 else f"FAIL {got9}")
    ok &= good9

    pad = Stick()
    if pad.kind == "xinput":
        where = f"XInput pad {pad.slot + 1}"
    elif pad.kind == "joystick":
        where = (f'joystick pad {pad.joy + 1} "{pad.name}" axes '
                 f"{pad.axes[0][2]}/{pad.axes[1][2]}")
    else:
        where = "not found (XInput or joystick)"
    print("controller:", where)

    # 6. real capture: is a reticle visible right now?
    half = sz.capture // 2
    region = {"left": cx - half, "top": cy - half,
              "width": sz.capture, "height": sz.capture}
    hits, last = 0, None
    with MSS() as sct:
        for _ in range(30):
            frame = np.asarray(sct.grab(region))
            got = find_reticle(frame, sz, last)
            if got is not None:
                hits += 1
                last = (got[0], got[1])
            time.sleep(1 / 60)
    if hits:
        print(f"live capture: {hits}/30 frames, last offset "
              f"({last[0] - half:+.1f}, {last[1] - half:+.1f}) px")
    else:
        print("live capture: nothing found. Open the game with Reticle ON.")
    return 0 if ok else 1


# --------------------------------------------------------------- padtest ---


def padtest(seconds):
    """Show the pad axes live, so the right stick pair can be checked."""
    pad = Stick()
    winmm = pad.winmm
    if winmm is None:
        try:
            winmm = ctypes.WinDLL("winmm")
        except OSError:
            winmm = None

    if winmm is not None:
        print("pads on the Windows joystick driver:")
        any_pad = False
        for i in range(16):
            if _joy_info(winmm, i) is not None:
                any_pad = True
                print(f"  pad {i + 1}: {_joy_name(winmm, i) or 'no name'}")
        if not any_pad:
            print("  none")

    if pad.kind == "none":
        print("controller: none found (XInput or joystick)")
        print("Turn the pad on, then run this again.")
        return 1

    if pad.kind == "xinput":
        print(f"controller in use: XInput pad {pad.slot + 1}")
        names = [("RX", "sThumbRX"), ("RY", "sThumbRY")]
        used = ("RX", "RY")
    else:
        print(f'controller in use: joystick pad {pad.joy + 1} "{pad.name}"')
        names = [(l, "dw" + l + "pos")
                 for l in ("X", "Y", "Z", "R", "U", "V")]
        used = (pad.axes[0][2], pad.axes[1][2])
    print("right stick axes in use:", "/".join(used),
          "(marked with * below)")
    print("Push the right stick in a circle and watch the lines.")
    print(f"Runs {seconds:.0f} s. Press Ctrl+C to stop early.")

    for _ in range(3):        # the first reads can carry old values
        pad.read()
        time.sleep(0.02)

    lo, hi = {}, {}
    t0 = time.perf_counter()
    try:
        while time.perf_counter() - t0 < seconds:
            if pad.kind == "xinput":
                st = XINPUT_STATE()
                if pad.dll.XInputGetState(pad.slot, ctypes.byref(st)) != 0:
                    print("\npad went away")
                    return 1
                vals = [(l, int(getattr(st.Gamepad, n))) for l, n in names]
            else:
                info = _joy_info(winmm, pad.joy)
                if info is None:
                    print("\npad went away")
                    return 1
                vals = [(l, int(getattr(info, n))) for l, n in names]
            parts = []
            for label, v in vals:
                lo[label] = min(lo.get(label, v), v)
                hi[label] = max(hi.get(label, v), v)
                star = "*" if label in used else " "
                parts.append(f"{label}{star} {v:6d} "
                             f"[{lo[label]:6d} to {hi[label]:6d}]")
            print("  ".join(parts), end="\r", flush=True)
            time.sleep(0.05)
    except KeyboardInterrupt:
        pass

    print()
    moved = [l for l in lo if hi[l] - lo[l] > 3000]
    print("axes that moved:", ", ".join(moved) if moved else "none")
    if moved and sorted(moved) == sorted(used):
        print("good: the right stick moves the axes in use")
    elif moved:
        print("the right stick moved other axes, so the pair in use is wrong")
        print("tell me which ones, and I will change the pair")
    else:
        print("no axis moved. Push the right stick while it runs.")
    print("ranges: " + "  ".join(f"{l} {lo[l]}-{hi[l]}" for l in lo))
    return 0


# ----------------------------------------------------------- calibration ---

CALIB_STEPS = [
    ("Rifle", "hip fire, do not aim"),
    ("Rifle", "aim down sights, hold aim"),
    ("Shotgun", "hip fire, do not aim"),
    ("Shotgun", "aim down sights, hold aim"),
    ("Any other gun", "hip fire, do not aim"),
    ("Any other gun", "aim down sights, hold aim"),
    ("Pickaxe", "in your hand"),
]


def calibrate(zone, step_seconds, wait_seconds=4.0):
    """Show each step on screen and save frames of every reticle."""
    if tk is None:
        raise SystemExit("tkinter is missing, cannot show the steps")
    sz = Sizes(user32.GetSystemMetrics(1), zone=zone)
    out_dir = os.path.join(tempfile.gettempdir(), "calib")
    os.makedirs(out_dir, exist_ok=True)
    half = sz.capture // 2
    region = {"left": user32.GetSystemMetrics(0) // 2 - half,
              "top": user32.GetSystemMetrics(1) // 2 - half,
              "width": sz.capture, "height": sz.capture}

    root = tk.Tk()
    root.title("Calibration")
    root.attributes("-topmost", True)
    root.geometry("470x160+20+40")
    title = tk.Label(root, text="", font=("Segoe UI", 15, "bold"))
    title.pack(pady=(12, 2))
    hint = tk.Label(root, text="", font=("Segoe UI", 10))
    hint.pack()
    step_lbl = tk.Label(root, text="", font=("Segoe UI", 10))
    step_lbl.pack(pady=(6, 0))
    clock = tk.Label(root, text="", font=("Segoe UI", 22, "bold"))
    clock.pack()

    state = {"i": 0, "phase": 0, "t0": time.perf_counter(), "last": 0.0,
             "frames": []}
    sct = MSS()
    saved = []

    def save_step(index, frames):
        if not frames:
            return
        path = os.path.join(out_dir, f"step{index + 1}.npy")
        np.save(path, np.stack(frames))
        saved.append((index, len(frames)))
        print(f"step {index + 1} saved: {len(frames)} frames -> {path}")

    def finish():
        sct.close()
        root.destroy()

    def tick():
        now = time.perf_counter()
        i = state["i"]
        if i >= len(CALIB_STEPS):
            title.configure(text="Done calibrating", fg="#0b7a2b")
            hint.configure(text=f"{len(saved)} steps saved. Thank you.")
            step_lbl.configure(text=out_dir)
            clock.configure(text="")
            print(f"calibration done: {len(saved)} steps in {out_dir}")
            root.after(4000, finish)
            return
        name, mode = CALIB_STEPS[i]
        waiting = state["phase"] == 0
        limit = wait_seconds if waiting else step_seconds
        el = now - state["t0"]
        if waiting:
            title.configure(text=f"Get ready: {name} - {mode}", fg="#444444")
            hint.configure(text="Switch to that weapon now. Recording starts soon.")
        else:
            title.configure(text=f"RECORDING: {name} - {mode}", fg="#c00000")
            hint.configure(text="Stand still. Reticle on sky or plain ground.")
        step_lbl.configure(text=f"Step {i + 1} of {len(CALIB_STEPS)}")
        clock.configure(text=f"{max(0.0, limit - el):.0f}")
        if not waiting and now - state["last"] >= 0.5:
            state["last"] = now
            state["frames"].append(np.asarray(sct.grab(region))[:, :, :3].copy())
        if el >= limit:
            if waiting:
                state["phase"] = 1
            else:
                save_step(i, state["frames"])
                state["frames"] = []
                state["i"] = i + 1
                state["phase"] = 0
            state["t0"] = now
        root.after(40, tick)

    print("calibration started. Follow the window on screen.")
    root.after(200, tick)
    root.mainloop()
    return 0


def _rotate_logs(folder, keep=6):
    """Move the last run's log and trace into logs/, keep the newest few."""
    old = os.path.join(folder, "logs")
    try:
        os.makedirs(old, exist_ok=True)
        for name in ("reticle_log.txt", "reticle_trace.csv"):
            src = os.path.join(folder, name)
            if os.path.exists(src) and os.path.getsize(src) > 0:
                stamp = time.strftime("%Y%m%d_%H%M%S",
                                      time.localtime(os.path.getmtime(src)))
                os.replace(src, os.path.join(old, f"{stamp}_{name}"))
        for ext in ("_reticle_log.txt", "_reticle_trace.csv"):
            files = sorted(f for f in os.listdir(old) if f.endswith(ext))
            for f in files[:-keep]:
                os.remove(os.path.join(old, f))
    except OSError:
        pass


def _start_log(path):
    """Copy every printed line to a file, with the clock time in front."""
    import sys
    _rotate_logs(os.path.dirname(path))
    f = open(path, "w", encoding="utf-8", buffering=1)
    real = sys.stdout

    class Tee:
        def __init__(self):
            self.new = True

        def write(self, text):
            real.write(text)
            for part in text.splitlines(True):
                if self.new and part.strip():
                    f.write(time.strftime("%H:%M:%S  "))
                f.write(part)
                self.new = part.endswith("\n")
            return len(text)

        def flush(self):
            real.flush()
            f.flush()

    sys.stdout = Tee()
    print(f"log file: {path}")
    TRACE[0] = open(os.path.join(os.path.dirname(path), "reticle_trace.csv"),
                    "w", encoding="utf-8", buffering=65536)
    TRACE[0].write("t,stick_x,stick_y,found,off_x,off_y,score,proven,"
                   "hint_x,hint_y,kind,ms\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--center", action="store_true",
                        help="draw a fixed crosshair at the screen center")
    parser.add_argument("--selftest", action="store_true",
                        help="run checks without opening a window")
    parser.add_argument("--verbose", action="store_true",
                        help="print offset and score each second")
    parser.add_argument("--offset-x", type=int, default=0,
                        help="shift the tracking point right/left (px)")
    parser.add_argument("--offset-y", type=int, default=0,
                        help="shift the tracking point down/up (px)")
    parser.add_argument("--zone", type=int, default=None,
                        help="reticle search radius in px at 1080p (default 90)")
    parser.add_argument("--no-stick", action="store_true",
                        help="do not read the controller right stick")
    parser.add_argument("--padtest", nargs="?", type=float, const=20.0,
                        default=None, metavar="SECONDS",
                        help="show the pad axes live for a few seconds and stop")
    parser.add_argument("--detector", choices=["v3", "v2"], default="v3",
                        help="v3 = new filters (default), v2 = the old detector")
    parser.add_argument("--no-learn", action="store_true",
                        help="do not save a reticle pattern (this is now the "
                             "default; kept so old commands still work)")
    parser.add_argument("--learn", action="store_true",
                        help="save one reticle pattern and favour it (off by "
                             "default: it hurt tracking after a weapon swap)")
    parser.add_argument("--raw", action="store_true",
                        help="no crosshair smoothing (shows every detection "
                             "jitter, may feel more direct)")
    parser.add_argument("--settings", default=None, metavar="FILE",
                        help="settings file (default: settings.json next to "
                             "this program)")
    parser.add_argument("--status", action="store_true",
                        help="write status.json twice a second (the app reads it)")
    parser.add_argument("--calibrate-stick", nargs="?", type=float, const=15.0,
                        default=None, metavar="SECONDS",
                        help="learn the exact stick offset of your Tweak Zone "
                             "setting: push the right stick around while the "
                             "game reticle is visible")
    parser.add_argument("--version", action="store_true",
                        help="print the version and stop")
    parser.add_argument("--allow-multiple", action="store_true",
                        help="do not stop when another overlay is running")
    parser.add_argument("--log", action="store_true",
                        help="also write everything printed to reticle_log.txt "
                             "(next to this file) with a time on each line")
    parser.add_argument("--calibrate", action="store_true",
                        help="show each reticle step on screen and save frames")
    parser.add_argument("--step-seconds", type=float, default=10.0,
                        help="time for each calibration step (default 10)")
    parser.add_argument("--wait-seconds", type=float, default=4.0,
                        help="get-ready time before each step is recorded")
    args = parser.parse_args()
    if args.version:
        print(VERSION)
        raise SystemExit(0)
    cfg = Config(args.settings or SETTINGS_PATH)

    if args.log:
        _start_log(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "reticle_log.txt"))

    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass

    screen_w = user32.GetSystemMetrics(0)
    screen_h = user32.GetSystemMetrics(1)
    zone = args.zone if args.zone is not None else cfg.data["tracking"]["zone"]
    sz = Sizes(screen_h, zone=zone)
    cx = screen_w // 2 + args.offset_x
    cy = screen_h // 2 + args.offset_y

    if args.selftest:
        raise SystemExit(selftest(cx, cy))
    if args.calibrate:
        raise SystemExit(calibrate(args.zone, args.step_seconds,
                                  args.wait_seconds))
    if args.padtest is not None:
        raise SystemExit(padtest(args.padtest))
    use_stick = not args.no_stick and cfg.data["tracking"]["use_stick"]
    if not args.allow_multiple and not single_instance():
        print("the overlay is already running (close it first, or use "
              "--allow-multiple)")
        raise SystemExit(3)
    for stale in (STOP_PATH, CMD_PATH):
        try:
            os.remove(stale)
        except OSError:
            pass
    calib = cfg.data["calibration"] if use_stick else None
    if calib and calib.get("screen_h") and calib["screen_h"] != int(round(sz.s * 1080)):
        print("saved stick calibration is for another screen size: ignored")
        calib = None
    detector = (Detector(sz, learn=args.learn and not args.no_learn,
                         calib=calib if args.calibrate_stick is None else None)
                if args.detector == "v3" else None)
    run_overlay(cx, cy, follow=not args.center, sz=sz, detector=detector,
                verbose=args.verbose, use_stick=use_stick,
                smooth=not args.raw, cfg=cfg,
                calib_seconds=args.calibrate_stick or 0.0,
                status_path=STATUS_PATH if args.status else None)
    if EXIT_CODE[0]:
        raise SystemExit(EXIT_CODE[0])


if __name__ == "__main__":
    main()
