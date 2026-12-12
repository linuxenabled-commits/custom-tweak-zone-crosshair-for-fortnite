"""Reticle Overlay: the app window.

A modern control panel for the crosshair overlay (reticle_overlay.py). It
starts and stops the overlay, shows live numbers, and edits settings.json. The
overlay reads that file while it runs, so changes show up in the game at once.

Run:  python reticle_app.py      (or double-click ReticleApp.pyw)

Only the standard library, numpy, mss and tkinter are used. Nothing is sent
off this PC, except the optional "check for updates" button (one request to
api.github.com, no personal data, off by default).
"""

import base64
import collections
import glob
import ctypes
import io
import json
import math
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
import zipfile
import numpy as np
import tkinter as tk
from tkinter import font as tkfont
from tkinter import messagebox

import contribute
import tray as traymod
import reticle_overlay as eng

APP_DIR = eng.APP_DIR
ENGINE = os.path.join(APP_DIR, "reticle_overlay.py")
ICON_PNG = os.path.join(APP_DIR, "assets", "reticle.png")
ICON_ICO = os.path.join(APP_DIR, "assets", "reticle.ico")
VERSION = eng.VERSION
NO_WINDOW = 0x08000000
LOGS_DIR = os.path.join(eng.APP_DIR, "logs")

# ------------------------------------------------------------------ theme ---
T = dict(bg="#0D1117", side="#0A0D12", card="#151B23", card2="#1B232D",
         line="#2A3340", text="#E6EDF3", muted="#8794A3", accent="#3DDC97",
         accent_d="#1F7A55", blue="#4C9AFF", warn="#FFC400", bad="#FF5C5C",
         on_accent="#05140D")
DARK = dict(T, track="#2B3542", knob_off="#C9D1D9", hov="#212B37", tile="#242E3A",
            dbg="#3A1D22", dbh="#52262D")
LIGHT = dict(DARK, bg="#F2F4F8", side="#E6EAF0", card="#FFFFFF", card2="#EDF0F5",
             line="#D3D9E2", text="#18212B", muted="#5E6B7B", blue="#2F6FDB",
             warn="#A87700", bad="#D23B3B", track="#C7CEDA", knob_off="#FFFFFF",
             hov="#E3E8EF", tile="#E0E5EC", dbg="#FBE3E3", dbh="#F6CFCF")
ACCENTS = ["#3DDC97", "#4C9AFF", "#FF7AC6", "#FFB020", "#B48CFF", "#FF5C5C"]
SCALE = [1.0]


TEXT_SCALE = [1.0]
STATS_PATH = os.path.join(eng.APP_DIR, "stats.json")


def apply_theme(theme="dark", accent="#3DDC97", contrast=False):
    T.clear()
    T.update(LIGHT if theme == "light" else DARK)
    if contrast:
        fg = "#FFFFFF" if theme != "light" else "#000000"
        T["muted"] = mix(T["text"], T["bg"], 0.12) if "mix" in globals() else T["text"]
        T["line"] = fg
    r, g, b = (int(accent[i:i + 2], 16) for i in (1, 3, 5))
    T["accent"] = accent
    T["accent_d"] = mix(accent, T["bg"], 0.55)
    T["hov_accent"] = mix(accent, "#FFFFFF", 0.25)
    T["on_accent"] = "#06130C" if (0.299 * r + 0.587 * g + 0.114 * b) > 120 else "#FFFFFF"


def err_text(exc):
    """Readable text for a failed GitHub call, and a note in logs/signin.txt."""
    try:
        os.makedirs(LOGS_DIR, exist_ok=True)
        with open(os.path.join(LOGS_DIR, "signin.txt"), "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {exc!r}\n")
    except Exception:
        pass
    return contribute.explain_error(exc) + "  [" + repr(exc)[:110] + "]"


def sc(n):
    return int(round(n * SCALE[0]))


def F(size, bold=False):
    return ("Segoe UI Semibold" if bold else "Segoe UI", -sc(size * TEXT_SCALE[0]))


def _rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def mix(a, b, t):
    ra, rb = _rgb(a), _rgb(b)
    return "#%02x%02x%02x" % tuple(int(round(x + (y - x) * t))
                                   for x, y in zip(ra, rb))


def ease_out(t):
    return 1 - (1 - t) ** 3


def ease_io(t):
    return 3 * t * t - 2 * t * t * t


class Anim:
    """One running animation per owner: a new one replaces the old one."""

    def __init__(self, widget):
        self.w = widget
        self.job = None

    def run(self, ms, step, done=None, ease=ease_out):
        if self.job is not None:
            try:
                self.w.after_cancel(self.job)
            except Exception:
                pass
        t0 = time.perf_counter()

        def tick():
            try:
                t = min(1.0, (time.perf_counter() - t0) * 1000.0 / ms)
                step(ease(t))
                if t < 1.0:
                    self.job = self.w.after(10, tick)
                else:
                    self.job = None
                    if done:
                        done()
            except tk.TclError:
                self.job = None

        tick()


def rrect(c, x0, y0, x1, y1, r, **kw):
    r = min(r, (x1 - x0) / 2, (y1 - y0) / 2)
    pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1,
           x1 - r, y1, x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
    return c.create_polygon(pts, smooth=True, **kw)


# ------------------------------------------------------------- components ---


class Button(tk.Canvas):
    KINDS = {
        "primary": ("accent", "hov_accent", "on_accent", None),
        "ghost": ("card2", "tile", "text", "line"),
        "danger": ("dbg", "dbh", "bad", None),
    }

    def __init__(self, parent, text, command=None, kind="primary", w=None,
                 h=36, size=13):
        self.f = tkfont.Font(family="Segoe UI Semibold", size=-sc(size))
        W = sc(w) if w else self.f.measure(text) + sc(34)
        super().__init__(parent, width=W, height=sc(h), bg=parent.cget("bg"),
                         highlightthickness=0, cursor="hand2")
        self.text, self.cmd, self.kind = text, command, kind
        self.hv, self.pr, self.off = 0.0, False, False
        self.an = Anim(self)
        self.bind("<Enter>", lambda e: self._hover(1.0))
        self.bind("<Leave>", lambda e: (self._hover(0.0), self._press(False)))
        self.bind("<ButtonPress-1>", lambda e: self._press(True))
        self.bind("<ButtonRelease-1>", self._release)
        self.draw()

    def _hover(self, to):
        if self.off:
            return
        h0 = self.hv
        self.an.run(140, lambda t: self._set(h0 + (to - h0) * t))

    def _set(self, v):
        self.hv = v
        self.draw()

    def _press(self, v):
        self.pr = v
        self.draw()

    def _release(self, e):
        was = self.pr
        self._press(False)
        if was and not self.off and 0 <= e.x <= self.winfo_width() \
                and 0 <= e.y <= self.winfo_height() and self.cmd:
            self.cmd()

    def set_text(self, text):
        self.text = text
        self.draw()

    def set_enabled(self, on):
        self.off = not on
        self.config(cursor="hand2" if on else "arrow")
        self.draw()

    def draw(self):
        self.delete("all")
        base, hov, fg, border = self.KINDS[self.kind]
        base, hov, fg = T.get(base, base), T.get(hov, hov), T.get(fg, fg)
        col = mix(base, hov, self.hv)
        if self.pr:
            col = mix(col, "#000000", 0.18)
        if self.off:
            col, fg = T["card2"], T["muted"]
        W, H = int(self["width"]), int(self["height"])
        rrect(self, 1, 1, W - 1, H - 1, sc(9), fill=col,
              outline=T[border] if border else col)
        self.create_text(W / 2, H / 2 + (1 if self.pr else 0), text=self.text,
                         fill=fg, font=self.f)


class Cycle(Button):
    """A button that steps through a list of values each click."""

    def __init__(self, parent, options, value, command, w=130, skip=None):
        self.opts = [(v, l) for v, l in options]
        self.i = next((n for n, (v, _l) in enumerate(self.opts) if v == value), 0)
        self.on_pick, self.skip = command, skip
        super().__init__(parent, self.opts[self.i][1], self._next, kind="ghost",
                         w=w, h=32, size=12)

    def _next(self):
        for _ in range(len(self.opts)):
            self.i = (self.i + 1) % len(self.opts)
            if not self.skip or not self.skip(self.opts[self.i][0]):
                break
        self.text = self.opts[self.i][1]
        self.draw()
        self.on_pick(self.opts[self.i][0])


class Toggle(tk.Canvas):
    def __init__(self, parent, value=False, command=None):
        super().__init__(parent, width=sc(46), height=sc(26),
                         bg=parent.cget("bg"), highlightthickness=0,
                         cursor="hand2")
        self.value, self.cmd = bool(value), command
        self.pos = 1.0 if value else 0.0
        self.an = Anim(self)
        self.bind("<Button-1>", lambda e: self.set(not self.value, True, True))
        self.draw()

    def set(self, v, animate=True, fire=False):
        v = bool(v)
        changed = v != self.value
        self.value = v
        p0, p1 = self.pos, 1.0 if v else 0.0
        if animate:
            self.an.run(180, lambda t: self._set(p0 + (p1 - p0) * t),
                        ease=ease_io)
        else:
            self._set(p1)
        if fire and changed and self.cmd:
            self.cmd(v)

    def _set(self, p):
        self.pos = p
        self.draw()

    def draw(self):
        self.delete("all")
        W, H = sc(46), sc(26)
        rrect(self, 1, 1, W - 1, H - 1, H / 2,
              fill=mix(T["track"], T["accent"], self.pos), outline="")
        pad = sc(3)
        d = H - 2 * pad
        x = pad + self.pos * (W - 2 * pad - d)
        self.create_oval(x, pad, x + d, pad + d,
                         fill=mix(T["knob_off"], "#FFFFFF", self.pos), outline="")


class Slider(tk.Canvas):
    def __init__(self, parent, lo, hi, value, step=1, command=None,
                 release=None, width=250, fmt="{:.0f}"):
        self.W, self.H = sc(width) + sc(64), sc(30)
        super().__init__(parent, width=self.W, height=self.H,
                         bg=parent.cget("bg"), highlightthickness=0,
                         cursor="hand2")
        self.lo, self.hi, self.step = lo, hi, step
        self.val, self.cmd, self.rel, self.fmt = value, command, release, fmt
        self.tw = sc(width)
        self.k = 8.0
        self.an = Anim(self)
        self.bind("<Button-1>", self._down)
        self.bind("<B1-Motion>", self._drag)
        self.bind("<ButtonRelease-1>", self._up)
        self.bind("<Enter>", lambda e: self._grow(10.0))
        self.bind("<Leave>", lambda e: self._grow(8.0))
        self.draw()

    def _grow(self, to):
        k0 = self.k
        self.an.run(120, lambda t: self._setk(k0 + (to - k0) * t))

    def _setk(self, k):
        self.k = k
        self.draw()

    def set(self, v):
        self.val = max(self.lo, min(self.hi, v))
        self.draw()

    def _from_x(self, x):
        f = (x - sc(10)) / max(1, self.tw - sc(20))
        v = self.lo + max(0.0, min(1.0, f)) * (self.hi - self.lo)
        v = round(v / self.step) * self.step
        return max(self.lo, min(self.hi, v))

    def _down(self, e):
        self._drag(e)

    def _drag(self, e):
        v = self._from_x(e.x)
        if v != self.val:
            self.val = v
            self.draw()
            if self.cmd:
                self.cmd(v)

    def _up(self, e):
        if self.rel:
            self.rel(self.val)

    def draw(self):
        self.delete("all")
        y = self.H / 2
        x0, x1 = sc(10), self.tw - sc(10)
        f = (self.val - self.lo) / max(1e-9, self.hi - self.lo)
        xv = x0 + f * (x1 - x0)
        rrect(self, x0, y - sc(3), x1, y + sc(3), sc(3), fill=T["track"],
              outline="")
        if xv > x0 + 1:
            rrect(self, x0, y - sc(3), xv, y + sc(3), sc(3), fill=T["accent"],
                  outline="")
        k = sc(self.k)
        self.create_oval(xv - k, y - k, xv + k, y + k, fill="#FFFFFF",
                         outline=T["accent"], width=sc(2))
        self.create_text(self.W - sc(2), y, anchor="e",
                         text=self.fmt.format(self.val), fill=T["text"],
                         font=F(13, True))


class Segmented(tk.Canvas):
    def __init__(self, parent, options, value, command=None, h=34):
        self.f = tkfont.Font(family="Segoe UI Semibold", size=-sc(12))
        self.opts = options
        self.ws = [self.f.measure(lbl) + sc(26) for _v, lbl in options]
        self.W, self.H = sum(self.ws) + sc(8), sc(h)
        super().__init__(parent, width=self.W, height=self.H,
                         bg=parent.cget("bg"), highlightthickness=0,
                         cursor="hand2")
        self.value, self.cmd = value, command
        self.hx = self._x_of(value)
        self.hw = self._w_of(value)
        self.an = Anim(self)
        self.bind("<Button-1>", self._click)
        self.draw()

    def _idx(self, v):
        for i, (val, _l) in enumerate(self.opts):
            if val == v:
                return i
        return None

    def _x_of(self, v):
        i = self._idx(v)
        return sc(4) + sum(self.ws[:(i or 0)])

    def _w_of(self, v):
        i = self._idx(v)
        return 0 if i is None else self.ws[i]

    def set(self, v, animate=True):
        self.value = v
        x0, w0, x1, w1 = self.hx, self.hw, self._x_of(v), self._w_of(v)
        if animate:
            self.an.run(220, lambda t: self._mv(x0 + (x1 - x0) * t,
                                                w0 + (w1 - w0) * t),
                        ease=ease_io)
        else:
            self._mv(x1, w1)

    def _mv(self, x, w):
        self.hx, self.hw = x, w
        self.draw()

    def _click(self, e):
        x = sc(4)
        for (val, _l), w in zip(self.opts, self.ws):
            if x <= e.x < x + w:
                if val != self.value:
                    self.set(val)
                    if self.cmd:
                        self.cmd(val)
                return
            x += w

    def draw(self):
        self.delete("all")
        rrect(self, 0, 0, self.W, self.H, sc(10), fill=T["card2"],
              outline=T["line"])
        if self.hw > 2:
            rrect(self, self.hx, sc(4), self.hx + self.hw, self.H - sc(4), sc(8),
                  fill=T["accent_d"], outline="")
        x = sc(4)
        for (val, lbl), w in zip(self.opts, self.ws):
            on = val == self.value
            self.create_text(x + w / 2, self.H / 2, text=lbl, font=self.f,
                             fill=T["text"] if on else T["muted"])
            x += w


class ScrollFrame(tk.Frame):
    def __init__(self, parent):
        super().__init__(parent, bg=T["bg"])
        self.cv = tk.Canvas(self, bg=T["bg"], highlightthickness=0)
        self.cv.pack(fill="both", expand=True)
        self.inner = tk.Frame(self.cv, bg=T["bg"])
        self.win = self.cv.create_window(0, 0, window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda e: self.cv.configure(
            scrollregion=(0, 0, e.width, e.height)))
        self.cv.bind("<Configure>", lambda e: self.cv.itemconfigure(
            self.win, width=e.width))
        self.cv.bind("<Enter>", lambda e: self.cv.bind_all(
            "<MouseWheel>", self._wheel))
        self.cv.bind("<Leave>", lambda e: self.cv.unbind_all("<MouseWheel>"))
        self.target = None
        self.cur = 0.0
        self.last_t = 0.0
        self.running = False

    def _limits(self):
        h_in = self.inner.winfo_reqheight()
        h_cv = max(1, self.cv.winfo_height())
        return h_in, h_cv, max(0, h_in - h_cv)

    def _wheel(self, e):
        h_in, h_cv, top_max = self._limits()
        if top_max <= 0:
            return
        if not self.running or self.target is None:
            self.cur = float(self.cv.canvasy(0))
            self.target = self.cur
        self.target = max(0.0, min(float(top_max), self.target - e.delta * 1.15))
        if not self.running:
            self.running = True
            self.last_t = time.perf_counter()
            self._step()

    def _step(self):
        try:
            h_in, h_cv, top_max = self._limits()
            now = time.perf_counter()
            dt = min(0.05, now - self.last_t)
            self.last_t = now
            k = 1.0 - math.exp(-dt / 0.075)            # about 75 ms to cover most of the way
            self.cur += (self.target - self.cur) * k
            if abs(self.target - self.cur) < 0.4:
                self.cur = self.target
                self.running = False
            self.cv.yview_moveto(self.cur / max(1, h_in))
            if self.running:
                self.cv.after(8, self._step)
        except tk.TclError:
            self.running = False


def card(parent, title=None, sub=None):
    f = tk.Frame(parent, bg=T["card"], highlightbackground=T["line"],
                 highlightthickness=1)
    f.rows = 0
    if title:
        tk.Label(f, text=title, bg=T["card"], fg=T["text"],
                 font=F(15, True)).pack(anchor="w", padx=sc(18),
                                        pady=(sc(14), sc(2)))
    if sub:
        tk.Label(f, text=sub, bg=T["card"], fg=T["muted"], font=F(12),
                 wraplength=sc(520), justify="left").pack(
            anchor="w", padx=sc(18), pady=(0, sc(4)))
    return f


def row(parent, title, desc, factory):
    if parent.rows or True:
        tk.Frame(parent, bg=T["line"], height=1).pack(
            fill="x", padx=sc(18), pady=(sc(8), 0))
    parent.rows += 1
    r = tk.Frame(parent, bg=T["card"])
    r.pack(fill="x", padx=sc(18), pady=sc(8))
    left = tk.Frame(r, bg=T["card"])
    left.pack(side="left", fill="x", expand=True)
    tk.Label(left, text=title, bg=T["card"], fg=T["text"],
             font=F(13, True)).pack(anchor="w")
    if desc:
        tk.Label(left, text=desc, bg=T["card"], fg=T["muted"], font=F(11),
                 wraplength=sc(360), justify="left").pack(anchor="w")
    w = factory(r)
    w.pack(side="right", padx=(sc(12), 0))
    return w


def heading(parent, text, sub=None):
    f = tk.Frame(parent, bg=T["bg"])
    tk.Label(f, text=text, bg=T["bg"], fg=T["text"],
             font=F(26, True)).pack(anchor="w")
    if sub:
        tk.Label(f, text=sub, bg=T["bg"], fg=T["muted"], font=F(13)).pack(
            anchor="w", pady=(sc(2), 0))
    return f


# --------------------------------------------------------- preview scene ---


class Editor(tk.Canvas):
    """Big crosshair with round handles you drag: size, gap, thickness, dot."""
    Z = 6.0

    def __init__(self, parent, w, h, get_style, on_change):
        super().__init__(parent, width=sc(w), height=sc(h), bg=T["card2"],
                         highlightthickness=0, cursor="arrow")
        self.W, self.H = sc(w), sc(h)
        self.get_style, self.on_change = get_style, on_change
        self.drag = None
        self.handles = {}
        self.bind("<ButtonPress-1>", self._down)
        self.bind("<B1-Motion>", self._move)
        self.bind("<ButtonRelease-1>", lambda e: setattr(self, "drag", None))
        self.redraw()

    def _pos(self, st):
        """Handle positions (x, y) relative to the centre, in screen px."""
        z, sh = self.Z * SCALE[0], st["shape"]
        a = max(2, st["size"])
        h = {}
        if sh != "dot":
            h["size"] = (a * z, 0)
            h["thickness"] = (st["thickness"] * z / 2, -a * z * 0.55)
        if sh in ("cross", "t", "x"):
            h["gap"] = (min(st["gap"], a - 1) * z, 0)
        if st["dot"] or sh == "dot":
            h["dot_size"] = (0, -st["dot_size"] * z)
        return h

    def redraw(self):
        self.delete("all")
        st = self.get_style()
        cx, cy = self.W / 2, self.H / 2
        z = self.Z * SCALE[0]
        for gx in range(0, 41):
            col = T["line"] if gx % 5 == 0 else mix(T["card2"], T["line"], 0.4)
            self.create_line(cx + gx * z, 0, cx + gx * z, self.H, fill=col)
            self.create_line(cx - gx * z, 0, cx - gx * z, self.H, fill=col)
        for gy in range(0, 21):
            col = T["line"] if gy % 5 == 0 else mix(T["card2"], T["line"], 0.4)
            self.create_line(0, cy + gy * z, self.W, cy + gy * z, fill=col)
            self.create_line(0, cy - gy * z, self.W, cy - gy * z, fill=col)
        colr = st["color"] if st["color_mode"] == "custom" else T["accent"]
        th = max(1, int(round(st["thickness"] * z)))
        for p in eng.style_prims(st, z):
            if p[0] == "line":
                self.create_line(cx + p[1], cy + p[2], cx + p[3], cy + p[4],
                                 fill=colr, width=th, capstyle="projecting")
            elif p[0] == "dot":
                r = p[1]
                self.create_oval(cx - r, cy - r, cx + r, cy + r, fill=colr, outline="")
            else:
                r = p[1]
                self.create_oval(cx - r, cy - r, cx + r, cy + r, outline=colr, width=th)
        self.handles = self._pos(st)
        names = {"size": "size", "gap": "gap", "thickness": "thickness", "dot_size": "dot"}
        for k, (hx, hy) in self.handles.items():
            self.create_oval(cx + hx - sc(7), cy + hy - sc(7), cx + hx + sc(7), cy + hy + sc(7),
                             fill=T["bg"], outline=T["text"], width=sc(2))
            self.create_text(cx + hx + sc(12), cy + hy - sc(12), text=names[k],
                             fill=T["muted"], font=F(11), anchor="w")

    def _down(self, e):
        cx, cy = self.W / 2, self.H / 2
        best, bd = None, sc(16) ** 2
        for k, (hx, hy) in self.handles.items():
            d = (e.x - cx - hx) ** 2 + (e.y - cy - hy) ** 2
            if d < bd:
                best, bd = k, d
        self.drag = best
        self.config(cursor="hand2" if best else "arrow")

    def _move(self, e):
        if not self.drag:
            return
        z = self.Z * SCALE[0]
        dx, dy = abs(e.x - self.W / 2) / z, abs(e.y - self.H / 2) / z
        st = self.get_style()
        if self.drag == "size":
            v = max(2, min(40, int(round(dx))))
        elif self.drag == "gap":
            v = max(0, min(min(20, st["size"] - 1), int(round(dx))))
        elif self.drag == "thickness":
            v = max(1, min(8, int(round(2 * dy))))
        else:
            v = max(1, min(8, int(round(dy))))
        if v != st[self.drag]:
            self.on_change(**{self.drag: v})


class Scene(tk.Canvas):
    """A small fake game view: a reticle that strays, and our crosshair on it."""

    def __init__(self, parent, w, h, cfg, zoom=2.0, status_colour=True,
                 bgcol=None):
        super().__init__(parent, width=sc(w), height=sc(h),
                         bg=bgcol or T["card"], highlightthickness=0)
        self.w, self.h, self.cfg, self.zoom = sc(w), sc(h), cfg, zoom
        self.status = status_colour
        self.px = self.py = None
        for i in range(24):
            f = i / 23.0
            col = mix("#4F86D0", "#B7D3F2", f) if i < 15 else mix(
                "#6F7A93", "#585F78", (i - 15) / 8.0)
            self.create_rectangle(0, self.h * i / 24.0, self.w,
                                  self.h * (i + 1) / 24.0 + 1, fill=col,
                                  outline="")
        z = zoom
        self.game = [self.create_oval(0, 0, 0, 0, fill="#FFFFFF", outline="")]
        for a in (0, 90, 180, 270):
            self.game.append(self.create_arc(0, 0, 0, 0, start=a + 25,
                                             extent=40, style="arc",
                                             outline="#FFFFFF", width=max(1, int(z))))
        self.dr = eng.Drawer(self, zoom)
        self.dr.rebuild(cfg.data["style"])
        self.t0 = time.perf_counter()

    def set_style(self, style):
        self.dr.rebuild(style)

    def tick(self):
        t = time.perf_counter() - self.t0
        z = self.zoom
        gx = self.w / 2 + math_cos(1.1 * t) * 26 * z
        gy = self.h / 2 + math_sin(1.7 * t) * 15 * z
        r = 2.0 * z
        self.coords(self.game[0], gx - r, gy - r, gx + r, gy + r)
        R = 9.0 * z
        for it in self.game[1:]:
            self.coords(it, gx - R, gy - R, gx + R, gy + R)
        if self.px is None:
            self.px, self.py = gx, gy
        self.px += (gx - self.px) * 0.35
        self.py += (gy - self.py) * 0.35
        st = self.cfg.data["style"]
        col = st["color"] if st["color_mode"] == "custom" else T["accent"]
        self.dr.draw(self.px, self.py, col)


def math_cos(x):
    import math
    return math.cos(x)


def math_sin(x):
    import math
    return math.sin(x)


class PresetCard(tk.Canvas):
    def __init__(self, parent, name, style, selected, command, w=112, h=92):
        super().__init__(parent, width=sc(w), height=sc(h),
                         bg=parent.cget("bg"), highlightthickness=0,
                         cursor="hand2")
        self.name, self.style, self.sel, self.cmd = name, style, selected, command
        self.W, self.H = sc(w), sc(h)
        self.hv = 1.0 if selected else 0.0
        self.an = Anim(self)
        self.bind("<Enter>", lambda e: self._to(1.0))
        self.bind("<Leave>", lambda e: self._to(1.0 if self.sel else 0.0))
        self.bind("<Button-1>", lambda e: self.cmd(self.name))
        self.draw()

    def _to(self, v):
        h0 = self.hv
        self.an.run(150, lambda t: self._set(h0 + (v - h0) * t))

    def _set(self, v):
        self.hv = v
        self.draw()

    def select(self, on):
        self.sel = on
        self._to(1.0 if on else 0.0)

    def draw(self):
        self.delete("all")
        rrect(self, 1, 1, self.W - 1, self.H - 1, sc(12),
              fill=mix(T["card2"], T["hov"], self.hv),
              outline=mix(T["line"], T["accent"], self.hv),
              width=sc(2) if self.sel else 1)
        cx, cy = self.W / 2, sc(36)
        col = (self.style["color"] if self.style["color_mode"] == "custom"
               else T["accent"])
        z = 1.5 * SCALE[0]
        for p in eng.style_prims(self.style, z):
            if p[0] == "line":
                if self.style["outline"]:
                    self.create_line(cx + p[1], cy + p[2], cx + p[3], cy + p[4],
                                     fill="#000000", width=sc(self.style["thickness"]) + 2,
                                     capstyle="projecting")
                self.create_line(cx + p[1], cy + p[2], cx + p[3], cy + p[4],
                                 fill=col, width=max(1, int(self.style["thickness"] * SCALE[0])),
                                 capstyle="projecting")
            elif p[0] == "dot":
                r = p[1]
                self.create_oval(cx - r, cy - r, cx + r, cy + r, fill=col,
                                 outline="")
            else:
                r = p[1]
                self.create_oval(cx - r, cy - r, cx + r, cy + r, outline=col,
                                 width=max(1, int(self.style["thickness"] * SCALE[0])))
        self.create_text(self.W / 2, self.H - sc(16), text=self.name,
                         fill=T["text"] if self.sel else T["muted"],
                         font=F(12, self.sel))


class Nav(tk.Canvas):
    ITEMS = [("home", "Home"), ("crosshair", "Crosshair"),
             ("controller", "Controller"), ("tracking", "Tracking"),
             ("tools", "Tools"), ("community", "Community"),
             ("settings", "Settings")]

    def __init__(self, parent, command):
        self.IH = sc(46)
        super().__init__(parent, width=sc(196), height=self.IH * len(self.ITEMS),
                         bg=T["side"], highlightthickness=0, cursor="hand2")
        self.cmd = command
        self.cur = "home"
        self.hy = 0.0
        self.hov = None
        self.an = Anim(self)
        self.bind("<Button-1>", self._click)
        self.bind("<Motion>", self._motion)
        self.bind("<Leave>", lambda e: self._motion(None))
        self.draw()

    def _idx(self, key):
        return [k for k, _l in self.ITEMS].index(key)

    def select(self, key, animate=True):
        y0, y1 = self.hy, self._idx(key) * self.IH
        self.cur = key
        if animate:
            self.an.run(260, lambda t: self._sety(y0 + (y1 - y0) * t),
                        ease=ease_io)
        else:
            self._sety(y1)

    def _sety(self, y):
        self.hy = y
        self.draw()

    def _motion(self, e):
        i = None if e is None else int(e.y // self.IH)
        if i != self.hov:
            self.hov = i
            self.draw()

    def _click(self, e):
        i = int(e.y // self.IH)
        if 0 <= i < len(self.ITEMS):
            self.cmd(self.ITEMS[i][0])

    def _icon(self, kind, x, y, col):
        s = sc(9)
        w = max(1, sc(2))
        if kind == "home":
            self.create_polygon(x - s, y, x, y - s, x + s, y, x + s * 0.7, y,
                                x + s * 0.7, y + s, x - s * 0.7, y + s,
                                x - s * 0.7, y, fill="", outline=col, width=w,
                                joinstyle="round")
        elif kind == "crosshair":
            self.create_oval(x - s * .7, y - s * .7, x + s * .7, y + s * .7,
                             outline=col, width=w)
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                self.create_line(x + dx * s * .3, y + dy * s * .3,
                                 x + dx * s * 1.1, y + dy * s * 1.1, fill=col,
                                 width=w)
        elif kind == "tracking":
            self.create_line(x - s, y, x - s * .5, y, x - s * .25, y - s,
                             x + s * .25, y + s, x + s * .5, y, x + s, y,
                             fill=col, width=w, joinstyle="round")
        elif kind == "controller":
            self.create_polygon(x - s * 1.2, y - s * .3, x - s * .7, y - s * .8,
                                x + s * .7, y - s * .8, x + s * 1.2, y - s * .3,
                                x + s * 1.2, y + s * .6, x + s * .8, y + s * .9,
                                x + s * .35, y + s * .35, x - s * .35, y + s * .35,
                                x - s * .8, y + s * .9, x - s * 1.2, y + s * .6,
                                fill="", outline=col, width=w, joinstyle="round")
            self.create_line(x - s * .7, y - s * .25, x - s * .3, y - s * .25,
                             fill=col, width=w)
            self.create_oval(x + s * .35, y - s * .35, x + s * .55, y - s * .15,
                             outline=col, width=w)
        elif kind == "community":
            self.create_oval(x - s * .35, y - s * .95, x + s * .35, y - s * .25,
                             outline=col, width=w)
            self.create_arc(x - s * .95, y - s * .1, x + s * .95, y + s * 1.5,
                            start=0, extent=180, style="arc", outline=col, width=w)
        elif kind == "tools":
            self.create_line(x - s, y + s, x + s * .3, y - s * .3, fill=col,
                             width=w + 1, capstyle="round")
            self.create_oval(x, y - s, x + s * 1.1, y + s * .1, outline=col,
                             width=w)
        else:
            self.create_oval(x - s * .55, y - s * .55, x + s * .55, y + s * .55,
                             outline=col, width=w)
            import math
            for k in range(8):
                a = k * math.pi / 4
                self.create_line(x + math.cos(a) * s * .8, y + math.sin(a) * s * .8,
                                 x + math.cos(a) * s * 1.15, y + math.sin(a) * s * 1.15,
                                 fill=col, width=w + 1, capstyle="round")

    def draw(self):
        self.delete("all")
        rrect(self, sc(8), self.hy + sc(5), sc(188), self.hy + self.IH - sc(5),
              sc(10), fill=T["card2"], outline="")
        rrect(self, sc(8), self.hy + sc(14), sc(11), self.hy + self.IH - sc(14),
              sc(2), fill=T["accent"], outline="")
        for i, (key, label) in enumerate(self.ITEMS):
            y = i * self.IH + self.IH / 2
            on = key == self.cur
            col = T["accent"] if on else (T["text"] if self.hov == i else T["muted"])
            self._icon(key, sc(32), y, col)
            self.create_text(sc(54), y, anchor="w", text=label, fill=col,
                             font=F(14, on))


# --------------------------------------------------------------- helpers ---


def python_exe(windowless=False):
    exe = sys.executable
    low = exe.lower()
    if windowless:
        if low.endswith("python.exe"):
            cand = exe[:-10] + "pythonw.exe"
            return cand if os.path.exists(cand) else exe
        return exe
    if low.endswith("pythonw.exe"):
        cand = exe[:-11] + "python.exe"
        return cand if os.path.exists(cand) else exe
    return exe


def make_shortcut(lnk, target, args, workdir, icon):
    """Create a Windows shortcut with PowerShell (no extra package needed)."""
    def q(s):
        return str(s).replace("'", "''")
    ps = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%s');"
          "$s.TargetPath='%s';$s.Arguments='%s';$s.WorkingDirectory='%s';"
          "$s.IconLocation='%s';$s.Save()"
          % (q(lnk), q(target), q(args), q(workdir), q(icon)))
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive",
                        "-Command", ps], creationflags=NO_WINDOW,
                       capture_output=True, timeout=30)
    return r.returncode == 0 and os.path.exists(lnk)


def startup_folder():
    return os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows",
                        "Start Menu", "Programs", "Startup")


def desktop_folder():
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive",
                            "-Command",
                            "[Environment]::GetFolderPath('Desktop')"],
                           capture_output=True, text=True, timeout=20,
                           creationflags=NO_WINDOW)
        p = r.stdout.strip()
        return p if p else os.path.join(os.path.expanduser("~"), "Desktop")
    except Exception:
        return os.path.join(os.path.expanduser("~"), "Desktop")


APP_LNK = "Reticle Overlay.lnk"


def app_shortcut(folder):
    launcher = os.path.join(APP_DIR, "ReticleApp.pyw")
    return make_shortcut(os.path.join(folder, APP_LNK),
                         python_exe(windowless=True), f'"{launcher}"', APP_DIR,
                         ICON_ICO)


def set_window_identity(hwnd, aumid, command, icon, name):
    """Tell Windows how to relaunch this window, so a taskbar pin opens the app
    (with our icon) instead of a bare pythonw.exe. Returns True when it worked."""
    from ctypes import wintypes as wt

    class GUID(ctypes.Structure):
        _fields_ = [("a", ctypes.c_ulong), ("b", ctypes.c_ushort), ("c", ctypes.c_ushort),
                    ("d", ctypes.c_ubyte * 8)]

    def guid(txt):
        import uuid
        u = uuid.UUID(txt)
        g = GUID()
        g.a, g.b, g.c = u.time_low, u.time_mid, u.time_hi_version
        for i, byte in enumerate(u.bytes[8:]):
            g.d[i] = byte
        return g

    class KEY(ctypes.Structure):
        _fields_ = [("g", GUID), ("pid", wt.DWORD)]

    class PV(ctypes.Structure):
        _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort),
                    ("r3", ctypes.c_ushort), ("p", ctypes.c_void_p), ("q", ctypes.c_void_p)]
    try:
        shell32 = ctypes.windll.shell32
        ps = ctypes.c_void_p()
        iid = guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99")           # IPropertyStore
        hr = shell32.SHGetPropertyStoreForWindow(wt.HWND(hwnd), ctypes.byref(iid), ctypes.byref(ps))
        if hr != 0 or not ps.value:
            return False
        vtbl = ctypes.cast(ctypes.cast(ps, ctypes.POINTER(ctypes.c_void_p))[0],
                           ctypes.POINTER(ctypes.c_void_p))
        SetValue = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(KEY),
                                      ctypes.POINTER(PV))(vtbl[6])
        Commit = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)(vtbl[7])
        Release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtbl[2])
        g = "9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"
        keep = []
        ok = True
        for pid, text in ((2, command), (3, icon), (4, name), (5, aumid)):
            buf = ctypes.create_unicode_buffer(text)
            keep.append(buf)
            pv = PV()
            pv.vt = 31                                              # VT_LPWSTR
            pv.p = ctypes.cast(buf, ctypes.c_void_p).value
            k = KEY(guid(g), pid)
            ok = ok and SetValue(ps, ctypes.byref(k), ctypes.byref(pv)) == 0
        ok = ok and Commit(ps) == 0
        Release(ps)
        return ok
    except Exception:
        return False


def newer(latest, current):
    def parts(v):
        out = []
        for p in v.strip().lstrip("vV").split("."):
            digits = "".join(ch for ch in p if ch.isdigit())
            out.append(int(digits) if digits else 0)
        return out
    return parts(latest) > parts(current)


def check_updates(repo, timeout=6):
    """Ask GitHub for the latest release. Returns (version, url) or an error."""
    if "/" not in repo:
        return None, "Enter the repository as owner/name first."
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/releases/latest",
        headers={"User-Agent": "ReticleOverlay-update-check",
                 "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.load(r)
        return (data.get("tag_name", ""), data.get("html_url", ""),
                data.get("zipball_url", "")), None
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None, "No release found (is the repository public, with a release?)."
        return None, f"GitHub answered {exc.code}."
    except Exception as exc:
        return None, f"Could not reach GitHub ({type(exc).__name__})."


def _safe_target(root, name):
    """Map a zip entry to a path inside root, or None if it is unsafe."""
    parts = name.replace("\\", "/").split("/")[1:]          # drop the top folder
    if not parts or any(p in ("", ".", "..") or ":" in p for p in parts):
        return None
    if parts[0] == ".git":
        return None
    dest = os.path.abspath(os.path.join(root, *parts))
    return dest if dest.startswith(os.path.abspath(root) + os.sep) else None


def list_backups(root=None):
    base = os.path.join(root or APP_DIR, "backups")
    try:
        return sorted(d for d in os.listdir(base)
                      if os.path.isdir(os.path.join(base, d)))
    except OSError:
        return []


def make_backup(todo, root):
    """Copy the files an update will replace into backups/<version>-<time>."""
    name = f"v{VERSION}-{time.strftime('%Y%m%d-%H%M%S')}"
    base = os.path.join(root, "backups")
    for _info, dest in todo:
        if os.path.isfile(dest):
            rel = os.path.relpath(dest, root)
            tgt = os.path.join(base, name, rel)
            os.makedirs(os.path.dirname(tgt), exist_ok=True)
            shutil.copy2(dest, tgt)
    for old in list_backups(root)[:-3]:                  # keep the newest 3
        shutil.rmtree(os.path.join(base, old), ignore_errors=True)
    return name


def restore_backup(root=None):
    """Put the newest backup back. Returns (ok, message)."""
    root = root or APP_DIR
    names = list_backups(root)
    if not names:
        return False, "There is no backup yet."
    src = os.path.join(root, "backups", names[-1])
    n = 0
    try:
        for dirpath, _dirs, files in os.walk(src):
            for fn in files:
                full = os.path.join(dirpath, fn)
                dest = os.path.join(root, os.path.relpath(full, src))
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                shutil.copy2(full, dest)
                n += 1
    except OSError as exc:
        return False, f"Could not restore ({type(exc).__name__})."
    shutil.rmtree(src, ignore_errors=True)
    return True, f"Restored {names[-1]} ({n} files)."


def install_update(zip_url, root=None):
    """Update the app in place. Returns (ok, message).

    A git checkout is updated with `git pull`; otherwise the release zip is
    downloaded from GitHub and its files are copied over the app folder.
    Settings, logs and reports are not in the zip, so they are never touched.
    """
    root = root or APP_DIR
    if os.path.isdir(os.path.join(root, ".git")) and shutil.which("git"):
        try:
            r = subprocess.run(["git", "-C", root, "pull", "--ff-only"],
                               capture_output=True, text=True, timeout=90,
                               creationflags=NO_WINDOW)
            if r.returncode == 0:
                return True, "Updated with git."
            return False, "git pull failed: " + (r.stderr or r.stdout).strip()[:160]
        except Exception as exc:
            return False, f"git pull failed ({type(exc).__name__})."
    if not zip_url.startswith("https://api.github.com/"):
        return False, "The release has no download address."
    try:
        req = urllib.request.Request(zip_url, headers={
            "User-Agent": "ReticleOverlay-update-check"})
        with urllib.request.urlopen(req, timeout=30) as r:
            blob = r.read(120 * 1024 * 1024 + 1)
        if len(blob) > 120 * 1024 * 1024:
            return False, "The download is too big."
        zf = zipfile.ZipFile(io.BytesIO(blob))
        todo = []
        for info in zf.infolist():
            if info.is_dir():
                continue
            dest = _safe_target(root, info.filename)
            if dest:
                todo.append((info, dest))
        if not any(os.path.basename(d) == "reticle_overlay.py" for _, d in todo):
            return False, "The download does not look like this app."
        try:
            make_backup(todo, root)
        except OSError as exc:
            return False, f"Could not make a backup first ({type(exc).__name__})."
        for info, dest in todo:
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            tmp = dest + ".new"
            with zf.open(info) as src, open(tmp, "wb") as out:
                shutil.copyfileobj(src, out)
            os.replace(tmp, dest)
        return True, f"Installed {len(todo)} files."
    except Exception as exc:
        return False, f"Update failed ({type(exc).__name__})."


def make_report(cfg):
    """Zip the newest log, trace, pictures and settings. Stays on this PC."""
    folder = os.path.join(APP_DIR, "reports")
    os.makedirs(folder, exist_ok=True)
    out = os.path.join(folder, time.strftime("reticle_report_%Y%m%d_%H%M%S.zip"))
    snaps = os.path.join(APP_DIR, "snaps")
    logs = os.path.join(APP_DIR, "logs")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name in ("settings.json", "reticle_log.txt", "reticle_trace.csv"):
            p = os.path.join(APP_DIR, name)
            if os.path.exists(p):
                z.write(p, name)
        if not os.path.exists(os.path.join(APP_DIR, "reticle_log.txt")) \
                and os.path.isdir(logs):
            for ext in ("_reticle_log.txt", "_reticle_trace.csv"):
                files = sorted(f for f in os.listdir(logs) if f.endswith(ext))
                if files:
                    z.write(os.path.join(logs, files[-1]), files[-1])
        if os.path.isdir(snaps):
            pics = sorted((f for f in os.listdir(snaps) if f.endswith(".png")),
                          key=lambda f: os.path.getmtime(os.path.join(snaps, f)))
            for f in pics[-24:]:
                z.write(os.path.join(snaps, f), "snaps/" + f)
        try:
            sw, sh = eng.user32.GetSystemMetrics(0), eng.user32.GetSystemMetrics(1)
        except Exception:
            sw = sh = 0
        z.writestr("system.txt",
                   f"version {VERSION}\npython {sys.version}\n"
                   f"screen {sw}x{sh}\nplatform {sys.platform}\n"
                   f"time {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
    return out


# ------------------------------------------------------------------- app ---


class App(tk.Tk):
    def __init__(self, shots=None):
        super().__init__()
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "ReticleOverlay.App")
        except Exception:
            pass
        SCALE[0] = max(1.0, self.winfo_fpixels("1i") / 96.0)
        self.cfg = eng.Config()
        ap = self.cfg.data["app"]
        TEXT_SCALE[0] = 1.18 if ap.get("large_text") else 1.0
        apply_theme(ap["theme"], ap["accent"], ap.get("high_contrast", False))
        self.title("Reticle Overlay")
        self.configure(bg=T["bg"])
        import re as _re
        geo = ap.get("geometry", "")
        if ap.get("compact"):
            self.geometry(f"{sc(900)}x{sc(600)}")
            self.minsize(sc(820), sc(540))
        else:
            m = _re.fullmatch(r"(\d+)x(\d+)\+(-?\d+)\+(-?\d+)", geo)
            if m and 700 <= int(m[1]) <= 4000 and 500 <= int(m[2]) <= 3000 \
                    and 0 <= int(m[3]) < self.winfo_screenwidth() - 200 \
                    and 0 <= int(m[4]) < self.winfo_screenheight() - 120:
                self.geometry(geo)
            else:
                self.geometry(f"{sc(1060)}x{sc(720)}")
            self.minsize(sc(960), sc(640))
        self.undo, self.redo, self.undo_t, self.cmp_saved = [], [], 0.0, None
        self.trail = collections.deque(maxlen=36)
        self.mini = None
        self.stat_t = time.time()
        self.stat_flush = time.time()
        self.stats = self.load_stats()
        try:
            self.iconphoto(True, tk.PhotoImage(file=ICON_PNG))
            self.iconbitmap(ICON_ICO)
        except Exception:
            pass
        self.dark_titlebar()

        self.proc = None
        self.expect_exit = True
        self.status = None
        self.page_name = None
        self.pages = {}
        self.save_job = None
        self.restart_job = None
        self.auto_started = False
        self.manual_stop = False
        self.game_now = False
        self.resume_after_calib = False
        self.snack_job = None
        self.anim_targets = {}
        self.anim_vals = {}
        self.scenes = []
        self.stopping_since = None
        self.update_info = None

        side = tk.Frame(self, bg=T["side"], width=sc(212))
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        logo = tk.Frame(side, bg=T["side"])
        logo.pack(anchor="w", padx=sc(18), pady=(sc(20), sc(18)))
        try:
            self.logo_img = tk.PhotoImage(file=ICON_PNG).subsample(6, 6)
            tk.Label(logo, image=self.logo_img, bg=T["side"]).pack(side="left")
        except Exception:
            pass
        tl = tk.Frame(logo, bg=T["side"])
        tl.pack(side="left", padx=sc(10))
        tk.Label(tl, text="Reticle", bg=T["side"], fg=T["text"],
                 font=F(17, True)).pack(anchor="w")
        tk.Label(tl, text="Overlay", bg=T["side"], fg=T["accent"],
                 font=F(13, True)).pack(anchor="w")
        self.nav = Nav(side, self.show_page)
        self.nav.pack(padx=sc(8))
        self.account = contribute.load_token()[1]
        self.chip = tk.Canvas(side, width=sc(196), height=sc(46), bg=T["side"],
                              highlightthickness=0, cursor="hand2")
        self.chip.pack(side="bottom", padx=sc(8), pady=(0, sc(6)))
        self.chip.bind("<Button-1>", lambda e: self.show_page("community"))
        self.chip.bind("<Enter>", lambda e: self.draw_chip(1))
        self.chip.bind("<Leave>", lambda e: self.draw_chip(0))
        self.draw_chip(0)
        self.side_status = tk.Label(side, text="", bg=T["side"], fg=T["muted"],
                                    font=F(11), justify="left")
        self.side_status.pack(side="bottom", anchor="w", padx=sc(18),
                              pady=sc(16))
        self.update_btn = None
        tk.Label(side, text=f"v{VERSION}", bg=T["side"], fg=T["muted"],
                 font=F(11)).pack(side="bottom", anchor="w", padx=sc(18))

        self.content = tk.Frame(self, bg=T["bg"])
        self.content.pack(side="left", fill="both", expand=True)
        self.builders = {"home": self.build_home, "crosshair": self.build_crosshair,
                         "tracking": self.build_tracking, "tools": self.build_tools,
                         "controller": self.build_controller,
                         "community": self.build_community,
                         "settings": self.build_settings}
        self.snack_lbl = tk.Label(self, text="", bg=T["card2"], fg=T["text"],
                                  font=F(13, True), padx=sc(18), pady=sc(10),
                                  highlightbackground=T["accent"],
                                  highlightthickness=1)

        self.show_page("home", animate=False)
        self.protocol("WM_DELETE_WINDOW", self.close_request)
        self.tray = None
        self.apply_tray()
        self.after(200, self.poll)
        self.after(30, self.ticker)
        if shots:
            self.after(900, lambda: self.take_shots(shots))
        else:
            self.after(30, self.begin)

    def greeting(self):
        """(big line, small line) for the intro and the home page."""
        ap = self.cfg.data["app"]
        name = f", {self.account}" if self.account else ""
        if not ap["wizard_done"]:
            return f"Welcome{name}!", "Let's get you set up."
        if ap["last_seen"] != VERSION:
            return f"Welcome back{name}!", f"Updated to v{VERSION}."
        return f"Welcome back{name}!", "Good to see you."

    def bind_keys(self):
        names = ["home", "crosshair", "controller", "tracking", "tools", "community", "settings"]
        for i, n in enumerate(names, 1):
            self.bind_all(f"<Control-Key-{i}>", lambda e, n=n: self.show_page(n))
        self.bind_all("<Control-k>", lambda e: self.open_palette())
        self.bind_all("<Control-z>", lambda e: self.undo_style() if not self.in_entry() else None)
        self.bind_all("<Control-y>", lambda e: self.redo_style() if not self.in_entry() else None)
        self.bind("<FocusIn>", self.on_focus_in)

    def in_entry(self):
        return isinstance(self.focus_get(), (tk.Entry, tk.Text))

    def on_focus_in(self, e):
        if e.widget is not self or time.time() - getattr(self, "clip_t", 0) < 20:
            return
        self.clip_t = time.time()
        try:
            txt = self.clipboard_get().strip()
        except tk.TclError:
            return
        if txt.startswith("RL1:") and txt != getattr(self, "clip_seen", "") and len(txt) < 4000:
            self.clip_seen = txt
            self.snack("A look code is on your clipboard. Community > Paste a friend's code.", 4200)

    # ---- undo / compare
    def push_undo(self):
        now = time.time()
        if now - self.undo_t > 0.8:
            self.undo.append(dict(self.cfg.data["style"]))
            del self.undo[:-60]
            self.redo.clear()
        self.undo_t = now

    def _apply_style(self, st):
        self.cfg.data["style"] = eng.sanitize_style(dict(st))
        self.cfg.data["preset"] = self.matching_preset() or "Custom"
        self.save_soon()
        self.refresh_crosshair()

    def undo_style(self):
        if not self.undo:
            self.snack("Nothing to undo")
            return
        self.redo.append(dict(self.cfg.data["style"]))
        self.undo_t = time.time()
        self._apply_style(self.undo.pop())
        self.snack("Undone")

    def redo_style(self):
        if not self.redo:
            self.snack("Nothing to redo")
            return
        self.undo.append(dict(self.cfg.data["style"]))
        self.undo_t = time.time()
        self._apply_style(self.redo.pop())
        self.snack("Redone")

    def compare_style(self):
        """Flip between the look you have now and how it was before you started editing."""
        if self.cmp_saved is not None:
            self._apply_style(self.cmp_saved)
            self.cmp_saved = None
            self.snack("Back to your edited look")
        elif self.undo:
            self.cmp_saved = dict(self.cfg.data["style"])
            self._apply_style(self.undo[0])
            self.snack("Showing the look from before your edits. Press Compare again to return.", 3500)
        else:
            self.snack("Change something first, then compare")

    # ---- stats
    def load_stats(self):
        try:
            with open(STATS_PATH, "r", encoding="utf-8") as f:
                d = json.load(f)
            return {str(k)[:10]: float(v) for k, v in d.items() if isinstance(v, (int, float))}
        except Exception:
            return {}

    def tick_stats(self):
        now = time.time()
        dt, self.stat_t = now - self.stat_t, now
        if self.status is not None and 0 < dt < 2:
            day = time.strftime("%Y-%m-%d")
            self.stats[day] = self.stats.get(day, 0.0) + dt
        if now - self.stat_flush > 60:
            self.stat_flush = now
            self.save_stats()

    def save_stats(self):
        try:
            keep = dict(sorted(self.stats.items())[-60:])
            with open(STATS_PATH, "w", encoding="utf-8") as f:
                json.dump(keep, f)
        except OSError:
            pass

    def week_hours(self):
        days = [time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400 * i)) for i in range(7)]
        return sum(self.stats.get(d, 0.0) for d in days) / 3600.0

    def streak(self):
        n = 0
        for i in range(0, 60):
            d = time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400 * i))
            if self.stats.get(d, 0) > 60:
                n += 1
            elif i > 0:
                break
        return n

    # ---- command palette
    def palette_items(self):
        pages = [("home", "Home"), ("crosshair", "Crosshair"), ("controller", "Controller"),
                 ("tracking", "Tracking"), ("tools", "Tools"), ("community", "Community"),
                 ("settings", "Settings")]
        it = [(f"Go to {lab}", lambda n=n: self.show_page(n)) for n, lab in pages]
        it += [("Start / stop the overlay", self.toggle_engine),
               ("Next look", lambda: (self.cfg.cycle_preset(), self.refresh_crosshair())),
               ("Undo crosshair change", self.undo_style),
               ("Redo crosshair change", self.redo_style),
               ("Compare with the look before my edits", self.compare_style),
               ("Mini status panel on / off", self.toggle_mini),
               ("Check for updates", lambda: self.do_update_check(auto=False)),
               ("Report a bug", self.report_bug),
               ("What's new", self.show_whatsnew),
               ("Welcome guide", self.show_wizard),
               ("Sign in with GitHub", self.sign_in_dialog)]
        it += [(f"Look: {n}", lambda n=n: self.use_preset(n)) for n in self.cfg.all_presets()]
        return it

    def open_palette(self):
        if getattr(self, "pal", None) is not None and self.pal.winfo_exists():
            self.pal.destroy()
            return
        d = tk.Toplevel(self)
        self.pal = d
        d.overrideredirect(True)
        d.configure(bg=T["accent_d"])
        W, H = sc(520), sc(340)
        d.geometry(f"{W}x{H}+{self.winfo_rootx() + (self.winfo_width() - W) // 2}+{self.winfo_rooty() + sc(90)}")
        box = tk.Frame(d, bg=T["card"])
        box.pack(fill="both", expand=True, padx=sc(2), pady=sc(2))
        var = tk.StringVar()
        e = tk.Entry(box, textvariable=var, bg=T["card2"], fg=T["text"], relief="flat",
                     insertbackground=T["text"], font=F(15))
        e.pack(fill="x", padx=sc(14), pady=(sc(14), sc(8)), ipady=sc(8))
        lb = tk.Listbox(box, bg=T["card"], fg=T["text"], relief="flat", font=F(13),
                        selectbackground=T["accent_d"], selectforeground=T["text"],
                        activestyle="none", highlightthickness=0)
        lb.pack(fill="both", expand=True, padx=sc(14), pady=(0, sc(14)))
        items = self.palette_items()
        shown = []

        def refill(*_):
            q = var.get().lower().strip()
            shown[:] = [x for x in items if all(w in x[0].lower() for w in q.split())][:40]
            lb.delete(0, "end")
            for name, _f in shown:
                lb.insert("end", "  " + name)
            if shown:
                lb.selection_set(0)

        def run(_e=None):
            sel = lb.curselection()
            if not sel:
                return
            fn = shown[sel[0]][1]
            d.destroy()
            self.after(30, fn)

        def move(delta):
            sel = lb.curselection()
            i = max(0, min(len(shown) - 1, (sel[0] if sel else 0) + delta))
            lb.selection_clear(0, "end")
            lb.selection_set(i)
            lb.see(i)
            return "break"
        var.trace_add("write", refill)
        e.bind("<Return>", run)
        e.bind("<Escape>", lambda _e: d.destroy())
        e.bind("<Down>", lambda _e: move(1))
        e.bind("<Up>", lambda _e: move(-1))
        lb.bind("<Double-Button-1>", run)
        d.bind("<FocusOut>", lambda _e: d.destroy() if d.focus_get() is None else None)
        refill()
        d.focus_force()
        e.focus_set()

    # ---- mini status panel
    def toggle_mini(self, on=None):
        want = (self.mini is None) if on is None else on
        self.cfg.data["app"]["mini"] = bool(want)
        self._save()
        if want and self.mini is None:
            m = tk.Toplevel(self)
            m.overrideredirect(True)
            m.attributes("-topmost", True)
            m.configure(bg=T["accent_d"])
            m.geometry(f"{sc(190)}x{sc(64)}+{sc(20)}+{sc(20)}")
            inner = tk.Frame(m, bg=T["card"])
            inner.pack(fill="both", expand=True, padx=sc(1), pady=sc(1))
            m.lbl = tk.Label(inner, text="", bg=T["card"], fg=T["text"], font=F(12, True),
                             justify="left", anchor="w")
            m.lbl.pack(fill="both", expand=True, padx=sc(10))
            drag = {}
            m.bind("<Button-1>", lambda e: drag.update(x=e.x, y=e.y))
            m.bind("<B1-Motion>", lambda e: m.geometry(
                f"+{m.winfo_x() + e.x - drag.get('x', 0)}+{m.winfo_y() + e.y - drag.get('y', 0)}"))
            m.bind("<Double-Button-1>", lambda e: self.toggle_mini(False))
            self.mini = m
            self.mini_loop()
        elif not want and self.mini is not None:
            self.mini.destroy()
            self.mini = None

    def mini_loop(self):
        m = self.mini
        if m is None:
            return
        try:
            st = self.status or {}
            if self.status is None:
                txt = "Overlay stopped"
            else:
                txt = f"{st.get('status', '')}   {st.get('fps', 0):.0f} fps\nlook: {self.cfg.data['preset']}"
            m.lbl.config(text=txt)
        except tk.TclError:
            return
        self.after(500, self.mini_loop)

    def begin(self):
        if self.cfg.data["app"].get("intro", True):
            self.attributes("-alpha", 0.0)
            self.show_splash(self.post_intro)
        else:
            self.post_intro()

    def set_identity(self):
        try:
            self.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(self.winfo_id()) or self.winfo_id()
            cmd = f'"{python_exe(windowless=True)}" "{os.path.join(APP_DIR, "ReticleApp.pyw")}"'
            self.identity_ok = set_window_identity(hwnd, "ReticleOverlay.App", cmd,
                                                   ICON_ICO + ",0", "Reticle Overlay")
        except Exception:
            self.identity_ok = False

    def post_intro(self):
        self.set_identity()
        self.fade_in()
        self.bind_keys()
        ap = self.cfg.data["app"]
        today = time.strftime("%Y-%m-%d")
        if ap["daily_look"] and ap["daily_date"] != today:
            names = list(self.cfg.all_presets())
            self.cfg.apply_preset(names[int(time.strftime("%j")) * 7 % len(names)])
            ap["daily_date"] = today
            self._save()
            self.after(900, lambda: self.snack("Today's look: " + self.cfg.data["preset"], 3000))
        if ap["mini"]:
            self.after(600, lambda: self.toggle_mini(True))
        if not self.cfg.data["app"]["wizard_done"]:
            self.after(500, self.show_wizard)
        elif self.cfg.data["app"]["last_seen"] != VERSION:
            self.after(500, self.show_whatsnew)
        if self.cfg.data["updates"]["remind"]:
            self.after(2500, lambda: self.do_update_check(auto=True))
        self.after(1400, self.prebuild_pages)
        self.last_auto = time.time()
        self.after(60000, self.update_timer)

    def fade_in(self):
        a = Anim(self)
        try:
            a.run(260, lambda t: self.attributes("-alpha", t))
        except tk.TclError:
            pass

    def show_splash(self, done):
        W, H = sc(560), sc(330)
        sp = tk.Toplevel(self)
        sp.overrideredirect(True)
        sp.attributes("-topmost", True)
        sx = (self.winfo_screenwidth() - W) // 2
        sy = (self.winfo_screenheight() - H) // 2
        sp.geometry(f"{W}x{H}+{sx}+{sy}")
        cv = tk.Canvas(sp, width=W, height=H, bg=T["bg"], highlightthickness=sc(2),
                       highlightbackground=T["accent_d"])
        cv.pack()
        big, small = self.greeting()
        t0 = time.perf_counter()
        state = {"over": False}

        def finish(e=None):
            if state["over"]:
                return
            state["over"] = True
            f0 = time.perf_counter()

            def fade():
                try:
                    k = min(1.0, (time.perf_counter() - f0) / 0.22)
                    sp.attributes("-alpha", 1.0 - k)
                    if k < 1.0:
                        sp.after(10, fade)
                    else:
                        sp.destroy()
                        done()
                except tk.TclError:
                    done()
            fade()
        sp.bind("<Button-1>", finish)
        sp.bind("<Key>", finish)
        sp.focus_force()

        def clamp(x):
            return max(0.0, min(1.0, x))

        def back_out(t):
            c1 = 1.70158
            return 1 + (c1 + 1) * (t - 1) ** 3 + c1 * (t - 1) ** 2

        def fade_col(t, a, b):
            return mix(T["bg"], b, ease_out(clamp((t - a) / 0.7)))

        def frame():
            if state["over"]:
                return
            t = time.perf_counter() - t0
            cv.delete("all")
            cx, cy, R = W / 2, sc(112), sc(46)
            p = ease_out(clamp(t / 0.9))
            for a0 in (25, 115, 205, 295):
                cv.create_arc(cx - R, cy - R, cx + R, cy + R, start=a0 + (1 - p) * 40,
                              extent=40 * p, style="arc", outline=T["accent"], width=sc(4))
            q = ease_out(clamp((t - 0.7) / 0.6))
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                cv.create_line(cx + dx * R * 0.35, cy + dy * R * 0.35,
                               cx + dx * (R * 0.35 + q * R * 0.5),
                               cy + dy * (R * 0.35 + q * R * 0.5),
                               fill=T["text"], width=sc(3), capstyle="round")
            dr = sc(7) * back_out(clamp((t - 0.55) / 0.5))
            cv.create_oval(cx - dr, cy - dr, cx + dr, cy + dr, fill=T["text"], outline="")
            cv.create_text(cx, sc(200), text="Reticle Overlay", font=F(26, True),
                           fill=fade_col(t, 0.5, T["text"]))
            cv.create_text(cx, sc(236), text="made by linuxenabled", font=F(14),
                           fill=fade_col(t, 1.2, T["accent"]))
            cv.create_text(cx, sc(272), text=big, font=F(17, True),
                           fill=fade_col(t, 1.9, T["text"]))
            cv.create_text(cx, sc(298), text=small, font=F(12),
                           fill=fade_col(t, 2.1, T["muted"]))
            if t > 3.4:
                finish()
                return
            sp.after(12, frame)
        frame()

    # ---- window chrome
    def dark_titlebar(self):
        try:
            self.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(self.winfo_id())
            bgc = T["bg"]
            bgr = int(bgc[5:7] + bgc[3:5] + bgc[1:3], 16)
            fg = T["text"]
            fgr = int(fg[5:7] + fg[3:5] + fg[1:3], 16)
            dark = 1 if T["bg"] == DARK["bg"] else 0
            for attr, val in ((20, dark), (19, dark), (35, bgr),
                              (34, bgr), (36, fgr)):
                v = ctypes.c_int(val)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, attr, ctypes.byref(v), 4)
        except Exception:
            pass

    def snack(self, text, ms=2200):
        self.snack_lbl.config(text=text)
        self.snack_lbl.update_idletasks()
        w, h = self.snack_lbl.winfo_reqwidth(), self.snack_lbl.winfo_reqheight()
        W, H = self.winfo_width(), self.winfo_height()
        x = W - w - sc(24)
        y0, y1 = H + 4, H - h - sc(24)
        self.snack_lbl.place(x=x, y=y0)
        self.snack_lbl.lift()
        an = getattr(self, "_snack_an", None)
        if an is None:
            an = self._snack_an = Anim(self)
        an.run(240, lambda t: self.snack_lbl.place(x=x, y=int(y0 + (y1 - y0) * t)))
        if self.snack_job:
            self.after_cancel(self.snack_job)

        def hide():
            an.run(200, lambda t: self.snack_lbl.place(
                x=x, y=int(y1 + (y0 - y1) * t)),
                done=self.snack_lbl.place_forget, ease=ease_io)
        self.snack_job = self.after(ms, hide)

    # ---- pages
    def show_page(self, name, animate=True):
        if name == self.page_name:
            return
        old = self.pages.get(self.page_name)
        if name not in self.pages:
            sf = ScrollFrame(self.content)
            self.builders[name](sf.inner)
            self.pages[name] = sf
        new = self.pages[name]
        self.page_name = name
        self.nav.select(name, animate)
        self.scenes = [s for s in self.scenes if s.winfo_exists()]
        new.lift()
        if animate:
            d = sc(46)
            new.place(x=d, y=0, relwidth=1, relheight=1)
            if old is not None:
                old.place(x=0, y=0, relwidth=1, relheight=1)
                old.lift()
                new.lift()

            def stepf(t):
                new.place(x=int(d * (1 - t)), y=0, relwidth=1, relheight=1)
                if old is not None:
                    old.place(x=-int(d * 0.5 * t), y=0, relwidth=1, relheight=1)

            def fin():
                if old is not None and old is not self.pages.get(self.page_name):
                    old.place_forget()
            self.page_anim = getattr(self, "page_anim", None) or Anim(self)
            self.page_anim.run(300, stepf, fin, ease=ease_io)
        else:
            new.place(x=0, y=0, relwidth=1, relheight=1)
            if old is not None:
                old.place_forget()

    def draw_chip(self, hov=0):
        c = self.chip
        c.delete("all")
        rrect(c, 0, 0, sc(196), sc(46), sc(12),
              fill=mix(T["side"], T["card2"], 0.5 + 0.5 * hov), outline="")
        c.create_oval(sc(10), sc(9), sc(38), sc(37), fill=T["accent_d"] if self.account
                      else T["card2"], outline=T["accent"] if self.account else T["line"])
        c.create_text(sc(24), sc(23), text=(self.account or "?")[0].upper(),
                      fill=T["text"], font=F(13, True))
        c.create_text(sc(48), sc(17), anchor="w", fill=T["text"], font=F(12, True),
                      text=(self.account or "Not signed in")[:16])
        c.create_text(sc(48), sc(32), anchor="w", fill=T["muted"], font=F(10),
                      text="GitHub account" if self.account else "Sign in (optional)")

    def set_account(self, login):
        self.account = login
        self.draw_chip(0)
        for name in ("community", "home"):
            if name in self.pages:                 # rebuild so the name shows
                self.pages[name].destroy()
                del self.pages[name]
        cur, self.page_name = self.page_name, None
        self.show_page(cur, animate=False)

    def prebuild_pages(self):
        """Build the pages nobody has opened yet, one by one while idle."""
        for name in self.builders:
            if name not in self.pages:
                sf = ScrollFrame(self.content)
                self.builders[name](sf.inner)
                self.pages[name] = sf
                self.after(220, self.prebuild_pages)
                return

    def pad(self, parent):
        wrap = tk.Frame(parent, bg=T["bg"])
        wrap.pack(fill="both", expand=True, padx=sc(30), pady=sc(24))
        return wrap

    # ---- settings helpers
    def cget_(self, *path):
        d = self.cfg.data
        for k in path:
            d = d[k]
        return d

    def cset(self, path, value, restart=False):
        d = self.cfg.data
        for k in path[:-1]:
            d = d[k]
        d[path[-1]] = value
        self.save_soon()
        if restart:
            self.restart_soon()

    def save_soon(self):
        if self.save_job:
            self.after_cancel(self.save_job)
        self.save_job = self.after(150, self._save)

    def _save(self):
        self.save_job = None
        self.cfg.save()

    def restart_soon(self):
        if not self.running():
            return
        if self.restart_job:
            self.after_cancel(self.restart_job)
        self.restart_job = self.after(900, self._restart)

    def _restart(self):
        self.restart_job = None
        if self.running():
            self.snack("Applying: restarting the overlay")
            self.stop_engine(then_start=True)

    def style_set(self, **kw):
        self.push_undo()
        st = self.cfg.data["style"]
        st.update(kw)
        self.cfg.data["style"] = eng.sanitize_style(st)
        self.cfg.data["preset"] = self.matching_preset() or "Custom"
        self.save_soon()
        self.refresh_crosshair()

    def matching_preset(self):
        cur = self.cfg.data["style"]
        for name, st in self.cfg.all_presets().items():
            if st == cur:
                return name
        return None

    # ---- engine control
    def status_fresh(self):
        try:
            with open(eng.STATUS_PATH, "r", encoding="utf-8") as f:
                d = json.load(f)
        except Exception:
            return None
        return d if time.time() - d.get("time", 0) < 2.5 else None

    def running(self):
        return self.status is not None or (
            self.proc is not None and self.proc.poll() is None)

    def start_engine(self, extra=()):
        if self.running():
            return
        self.expect_exit = False
        args = [python_exe(), ENGINE, "--status"]
        if self.cfg.data["display"]["debug_log"]:
            args.append("--log")
        args += list(extra)
        try:
            self.proc = subprocess.Popen(
                args, cwd=APP_DIR, creationflags=NO_WINDOW,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL)
        except Exception as exc:
            messagebox.showerror("Reticle Overlay", f"Could not start: {exc}")

    def engine_crashed(self, code):
        """The overlay died by itself: note it, then start it again (3 tries)."""
        now = time.time()
        self.crashes = [t for t in getattr(self, "crashes", []) if now - t < 180] + [now]
        try:
            os.makedirs(LOGS_DIR, exist_ok=True)
            with open(os.path.join(LOGS_DIR, "crashes.txt"), "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} exit code {code}\n")
        except Exception:
            pass
        if len(self.crashes) <= 3:
            self.snack(f"The overlay stopped by itself. Restarting ({len(self.crashes)}/3).", 3500)
            self.after(800, self.start_engine)
        else:
            self.snack("The overlay keeps stopping.", 4000)
            if messagebox.askyesno("Reticle Overlay", "The overlay keeps stopping.\n\nOpen a "
                                   "prefilled bug report in your browser? Nothing is sent until "
                                   "you press Submit there, and you can edit it first."):
                self.report_bug(crash=True)

    def stop_engine(self, then_start=False):
        self.expect_exit = True
        try:
            with open(eng.STOP_PATH, "w") as f:
                f.write("stop")
        except OSError:
            pass
        self.stopping_since = time.time()
        self.then_start = then_start

    def toggle_engine(self):
        if self.running():
            self.manual_stop = True
            self.auto_started = False
            self.stop_engine()
        else:
            self.manual_stop = False
            self.start_engine()

    def send_cmd(self, word):
        try:
            with open(eng.CMD_PATH, "w") as f:
                f.write(word)
        except OSError:
            pass

    # ---- poll loop
    def poll(self):
        try:
            self.status = self.status_fresh()
            if self.cfg.reload_if_changed():
                self.on_settings_changed()
            alive = self.proc is not None and self.proc.poll() is None
            if self.proc is not None and not alive:
                code = self.proc.returncode
                self.proc = None
                if code == 3:
                    self.snack("The overlay is already running")
                elif code == 4 and not self.expect_exit:
                    self.snack("Screen size changed. Restarting the overlay.", 3000)
                    self.after(800, self.start_engine)
                elif code not in (0, 3) and not self.expect_exit:
                    self.engine_crashed(code)
            if self.stopping_since is not None:
                if not self.running():
                    self.stopping_since = None
                    if getattr(self, "then_start", False):
                        self.then_start = False
                        self.start_engine()
                    elif self.resume_after_calib:
                        self.resume_after_calib = False
                        self.start_engine()
                elif time.time() - self.stopping_since > 4.0 and self.proc:
                    self.proc.terminate()
                    self.stopping_since = None
            if self.resume_after_calib and self.stopping_since is None \
                    and not self.running() and self.proc is None:
                self.resume_after_calib = False
                self.start_engine()
            self.tray_events()
            self.tick_stats()
            self.game_watch()
            self.update_home()
            self.collect_session()
            self.draw_session()
        except tk.TclError:
            return
        self.after(350, self.poll)

    def game_watch(self):
        now = time.time()
        if now - getattr(self, "_gw", 0) < 3.0:
            return
        self._gw = now
        g = eng.game_running()
        if g and not self.game_now:
            self.manual_stop = False
            if self.cfg.data["game"]["autostart_with_game"] and not self.running():
                self.auto_started = True
                self.start_engine()
                self.snack("Fortnite detected: overlay started")
        if not g and self.game_now:
            if self.auto_started and self.running():
                self.auto_started = False
                self.stop_engine()
                self.snack("Fortnite closed: overlay stopped")
        self.game_now = g

    def on_settings_changed(self):
        for name, sf in list(self.pages.items()):
            if name == "crosshair":
                self.refresh_crosshair()
        self.pages_stale = True

    # ---- animation ticker (numbers, dots, previews)
    def ticker(self):
        try:
            for key, tgt in self.anim_targets.items():
                cur = self.anim_vals.get(key, tgt)
                self.anim_vals[key] = cur + (tgt - cur) * 0.22
            self.paint_home()
            for s in self.scenes:
                if s.winfo_ismapped():
                    s.tick()
        except tk.TclError:
            return
        self.after(16, self.ticker)

    # ---- HOME
    def build_home(self, parent):
        wrap = self.pad(parent)
        heading(wrap, "Home", self.greeting()[0].rstrip("!") + ". Start the overlay "
                "and watch it work." if self.account else
                "Start the overlay and watch it work.").pack(
            anchor="w", pady=(0, sc(16)))

        hero = card(wrap)
        hero.pack(fill="x")
        hr = tk.Frame(hero, bg=T["card"])
        hr.pack(fill="x", padx=sc(22), pady=sc(20))
        self.dot = tk.Canvas(hr, width=sc(30), height=sc(30), bg=T["card"],
                             highlightthickness=0)
        self.dot.pack(side="left")
        mid = tk.Frame(hr, bg=T["card"])
        mid.pack(side="left", padx=sc(14), fill="x", expand=True)
        self.h_title = tk.Label(mid, text="Stopped", bg=T["card"], fg=T["text"],
                                font=F(24, True))
        self.h_title.pack(anchor="w")
        self.h_sub = tk.Label(mid, text="", bg=T["card"], fg=T["muted"],
                              font=F(13), justify="left")
        self.h_sub.pack(anchor="w")
        self.h_btn = Button(hr, "Start overlay", self.toggle_engine, w=160, h=46,
                            size=15)
        self.h_btn.pack(side="right")

        tiles = tk.Frame(wrap, bg=T["bg"])
        tiles.pack(fill="x", pady=sc(14))
        self.tiles = {}
        for i, (key, label) in enumerate((("fps", "Frames per second"),
                                          ("ms", "Detect time"),
                                          ("pct", "Tracking quality"),
                                          ("sync", "Stick sync"))):
            tiles.columnconfigure(i, weight=1, uniform="t")
            c = card(tiles)
            c.grid(row=0, column=i, sticky="nsew",
                   padx=(0 if i == 0 else sc(7), 0 if i == 3 else sc(7)))
            tk.Label(c, text=label, bg=T["card"], fg=T["muted"],
                     font=F(12)).pack(anchor="w", padx=sc(16), pady=(sc(14), 0))
            v = tk.Label(c, text="-", bg=T["card"], fg=T["text"], font=F(28, True))
            v.pack(anchor="w", padx=sc(16), pady=(0, sc(4)))
            bar = tk.Canvas(c, height=sc(5), bg=T["card"], highlightthickness=0)
            bar.pack(fill="x", padx=sc(16), pady=(0, sc(14)))
            self.tiles[key] = (v, bar)

        cols = tk.Frame(wrap, bg=T["bg"])
        cols.pack(fill="x")
        cols.columnconfigure(0, weight=3, uniform="c")
        cols.columnconfigure(1, weight=2, uniform="c")
        left = card(cols, "Your crosshair")
        left.grid(row=0, column=0, sticky="nsew", padx=(0, sc(7)))
        sc_ = Scene(left, 360, 170, self.cfg, zoom=1.6)
        sc_.pack(padx=sc(18), pady=(sc(8), sc(8)))
        self.scenes.append(sc_)
        bt = tk.Frame(left, bg=T["card"])
        bt.pack(fill="x", padx=sc(18), pady=(0, sc(16)))
        self.h_look = tk.Label(bt, text="", bg=T["card"], fg=T["muted"],
                               font=F(12))
        self.h_look.pack(side="left")
        Button(bt, "Customize", lambda: self.show_page("crosshair"),
               kind="ghost", h=32, size=12).pack(side="right")

        right = card(cols, "Hotkeys", "Work while the game has focus.")
        right.grid(row=0, column=1, sticky="nsew", padx=(sc(7), 0))
        hkd = self.cfg.data["hotkeys"]
        for k, d in ((hkd["preset"], "next look"), (hkd["snap"], "save debug picture"),
                     (hkd["toggle"], "crosshair on / off"), (hkd["recenter"], "recenter"),
                     (hkd["quit"], "quit the overlay")):
            r = tk.Frame(right, bg=T["card"])
            r.pack(fill="x", padx=sc(18), pady=sc(4))
            tk.Label(r, text=k, bg=T["card2"], fg=T["accent"], font=F(12, True),
                     width=6, pady=sc(2)).pack(side="left")
            tk.Label(r, text=d, bg=T["card"], fg=T["text"], font=F(13)).pack(
                side="left", padx=sc(10))
        tk.Frame(right, bg=T["card"], height=sc(10)).pack()

        tm = card(wrap, "Your time", "Stored on this PC only, never sent anywhere.")
        tm.pack(fill="x", pady=(0, sc(14)))
        self.time_lbl = tk.Label(tm, text="", bg=T["card"], fg=T["text"], font=F(14, True),
                                 justify="left")
        self.time_lbl.pack(anchor="w", padx=sc(18), pady=(sc(6), sc(14)))
        today = self.stats.get(time.strftime("%Y-%m-%d"), 0) / 3600.0
        self.time_lbl.config(text=f"Today {today:.1f} h    This week {self.week_hours():.1f} h"
                                  f"    Day streak {self.streak()}")
        ses = card(wrap, "This session", "Fills while the overlay runs. "
                   "Left: tracking quality over the last 2 minutes. "
                   "Right: where the game reticle sat around your screen middle.")
        ses.pack(fill="x", pady=(sc(14), 0))
        sr = tk.Frame(ses, bg=T["card"])
        sr.pack(fill="x", padx=sc(18), pady=(sc(8), sc(16)))
        self.spark = tk.Canvas(sr, width=sc(430), height=sc(150), bg=T["card2"],
                               highlightthickness=0)
        self.spark.pack(side="left")
        self.heat = tk.Canvas(sr, width=sc(150), height=sc(150), bg=T["card2"],
                              highlightthickness=0)
        self.heat.pack(side="left", padx=sc(14))
        Button(sr, "Clear", self.clear_session, kind="ghost", h=32, size=12).pack(
            side="left", anchor="n")
        self.hist = getattr(self, "hist", [])
        self.heatgrid = getattr(self, "heatgrid", np.zeros((40, 40)))

        info = card(wrap, "Game")
        info.pack(fill="x", pady=(sc(14), 0))
        self.h_game = tk.Label(info, text="", bg=T["card"], fg=T["muted"],
                               font=F(13), justify="left")
        self.h_game.pack(anchor="w", padx=sc(18), pady=(0, sc(4)))
        self.h_tip = tk.Label(
            info, bg=T["card"], fg=T["muted"], font=F(12), justify="left",
            wraplength=sc(700),
            text="Tip: keep the game reticle ON and use windowed or borderless "
                 "mode. Not for ranked or tournaments.")
        self.h_tip.pack(anchor="w", padx=sc(18), pady=(0, sc(14)))

    def update_home(self):
        if "home" not in self.pages:
            return
        st = self.status
        starting = st is None and self.proc is not None and self.proc.poll() is None
        stopping = self.stopping_since is not None
        names = {"tracking": ("Tracking", T["accent"]),
                 "lost": ("Looking for the reticle", T["warn"]),
                 "resting": ("Resting (no reticle on screen)", T["muted"]),
                 "paused": ("Paused", T["blue"]),
                 "calibrating": ("Calibrating the stick", T["blue"]),
                 "starting": ("Starting", T["warn"])}
        if st is None:
            title, col = ("Starting" if starting else "Stopped",
                          T["warn"] if starting else T["muted"])
            sub = ("Loading the detector..." if starting else
                   "Press Start. Open Fortnite in windowed or borderless mode.")
        else:
            title, col = names.get(st.get("status"), ("Running", T["accent"]))
            bits = []
            if st.get("status") == "paused":
                bits.append("Fortnite is not the active window.")
            if st.get("kind"):
                bits.append(eng.KIND_NAMES.get(st["kind"], "Reticle") + " found")
            bits.append("stick sync ready" if st.get("proven") else
                        "learning your stick" if self.cget_("tracking", "use_stick")
                        else "stick sync off")
            sub = " · ".join(bits)
        if stopping:
            title, col = "Stopping", T["warn"]
        self.h_title.config(text=title, fg=col if col != T["muted"] else T["text"])
        self.h_sub.config(text=sub)
        self.dot_col = col
        self.h_btn.set_text("Stop overlay" if self.running() and not stopping
                            else "Start overlay")
        self.h_btn.kind = "danger" if self.running() and not stopping else "primary"
        self.h_btn.draw()
        self.h_btn.set_enabled(not stopping and not starting)
        self.anim_targets["fps"] = (st or {}).get("fps", 0.0)
        self.anim_targets["ms"] = (st or {}).get("det_ms", 0.0)
        self.anim_targets["pct"] = (st or {}).get("pct", 0.0) * 100.0
        if st is None:
            self.tile_sync = ("-", T["muted"])
        elif not self.cget_("tracking", "use_stick"):
            self.tile_sync = ("Off", T["muted"])
        elif st.get("proven"):
            self.tile_sync = ("Ready", T["accent"])
        else:
            self.tile_sync = ("Learning", T["warn"])
        g = self.game_now
        self.h_game.config(
            text=("Fortnite is running." if g else "Fortnite is not running.")
            + ("  Overlay starts by itself." if self.cfg.data["game"]["autostart_with_game"] else ""),
            fg=T["accent"] if g else T["muted"])
        self.h_look.config(text="Look: " + self.cfg.data["preset"])
        n = "Overlay running" if self.running() else "Overlay stopped"
        self.side_status.config(text="● " + n,
                                fg=T["accent"] if self.running() else T["muted"])

    def clear_session(self):
        self.hist = []
        self.heatgrid = np.zeros((40, 40))
        self.draw_session(True)

    def collect_session(self):
        st = self.status
        if st is None:
            return
        self.hist.append(float(st.get("pct", 0.0)))
        del self.hist[:-340]
        if st.get("status") == "tracking" and st.get("ok") and "cx" in st:
            k = max(1.0, st.get("scale", 1.0))
            dx, dy = (st["x"] - st["cx"]) / k, (st["y"] - st["cy"]) / k
            gx, gy = int((dx + 100) / 5), int((dy + 100) / 5)
            if 0 <= gx < 40 and 0 <= gy < 40:
                self.heatgrid[gy, gx] += 1

    def draw_session(self, force=False):
        if "home" not in self.pages or not hasattr(self, "spark") \
                or not self.spark.winfo_exists():
            return
        if not force and time.time() - getattr(self, "_ds", 0) < 1.5:
            return
        self._ds = time.time()
        c = self.spark
        c.delete("all")
        W, H = sc(430), sc(150)
        for f in (0.25, 0.5, 0.75):
            c.create_line(0, H * f, W, H * f, fill=T["line"])
        h = self.hist
        if len(h) > 1:
            pts = []
            for i, v in enumerate(h):
                pts += [i * W / 340.0, H - 6 - v * (H - 12)]
            c.create_line(*pts, fill=T["accent"], width=sc(2), smooth=True)
        else:
            c.create_text(W / 2, H / 2, text="Start the overlay to see this fill",
                          fill=T["muted"], font=F(12))
        g = self.heatgrid
        c = self.heat
        c.delete("all")
        mx = g.max()
        cell = sc(150) / 40.0
        if mx > 0:
            for gy, gx in zip(*np.nonzero(g)):
                v = (g[gy, gx] / mx) ** 0.5
                c.create_rectangle(gx * cell, gy * cell, (gx + 1) * cell, (gy + 1) * cell,
                                   fill=mix(T["card2"], T["accent"], v), outline="")
        m = sc(150) / 2
        c.create_line(m, 0, m, sc(150), fill=T["line"])
        c.create_line(0, m, sc(150), m, fill=T["line"])

    def paint_home(self):
        if "home" not in self.pages or not hasattr(self, "dot"):
            return
        col = getattr(self, "dot_col", T["muted"])
        c = self.dot
        c.delete("all")
        t = time.perf_counter()
        import math
        live = self.running()
        pulse = (math.sin(t * 3.0) * 0.5 + 0.5) if live else 0.0
        r0 = sc(7)
        c.create_oval(sc(15) - r0 - pulse * sc(7), sc(15) - r0 - pulse * sc(7),
                      sc(15) + r0 + pulse * sc(7), sc(15) + r0 + pulse * sc(7),
                      fill=mix(T["card"], col, 0.25 - 0.18 * pulse), outline="")
        c.create_oval(sc(15) - r0, sc(15) - r0, sc(15) + r0, sc(15) + r0,
                      fill=col, outline="")
        vals = self.anim_vals
        for key, (lbl, bar) in self.tiles.items():
            if key == "fps":
                lbl.config(text="%d" % round(vals.get("fps", 0)) if self.running() else "-")
                frac = min(1.0, vals.get("fps", 0) / 144.0)
                colb = T["accent"]
            elif key == "ms":
                lbl.config(text=("%.1f ms" % vals.get("ms", 0)) if self.running() else "-")
                frac = min(1.0, vals.get("ms", 0) / 30.0)
                colb = T["accent"] if vals.get("ms", 0) < 16 else T["warn"]
            elif key == "pct":
                lbl.config(text=("%d%%" % round(vals.get("pct", 0))) if self.running() else "-")
                frac = vals.get("pct", 0) / 100.0
                colb = T["accent"] if frac > 0.6 else T["warn"]
            else:
                text, colb = getattr(self, "tile_sync", ("-", T["muted"]))
                lbl.config(text=text)
                frac = 1.0 if text == "Ready" else 0.35 if text == "Learning" else 0.0
            bar.delete("all")
            w = bar.winfo_width()
            rrect(bar, 0, 0, w, sc(5), sc(3), fill=T["track"], outline="")
            if frac > 0.01:
                rrect(bar, 0, 0, max(sc(6), w * frac), sc(5), sc(3), fill=colb,
                      outline="")

    # ---- CROSSHAIR
    def build_crosshair(self, parent):
        wrap = self.pad(parent)
        heading(wrap, "Crosshair",
                "Pick a look or build your own. It updates in the game at once."
                ).pack(anchor="w", pady=(0, sc(16)))
        pv = card(wrap)
        pv.pack(fill="x")
        self.scene = Scene(pv, 700, 230, self.cfg, zoom=2.4, bgcol=T["card"])
        self.scene.pack(padx=sc(18), pady=sc(18))
        self.scenes.append(self.scene)
        tk.Label(pv, text="Preview: the white ring is the game reticle drifting "
                          "like Tweak Zone; your crosshair follows it.",
                 bg=T["card"], fg=T["muted"], font=F(12)).pack(
            anchor="w", padx=sc(18), pady=(0, sc(14)))

        self.cx_tab = "design"
        tabs = tk.Frame(wrap, bg=T["bg"])
        tabs.pack(fill="x", pady=(sc(14), 0))
        self.tab_design = tk.Frame(wrap, bg=T["bg"])
        self.tab_looks = tk.Frame(wrap, bg=T["bg"])
        self.tab_kind = tk.Frame(wrap, bg=T["bg"])
        self.tab_design.pack(fill="x")

        def show_tab(v):
            frames = {"design": self.tab_design, "looks": self.tab_looks,
                      "kind": self.tab_kind}
            for k, f in frames.items():
                f.pack_forget()
            frames[v].pack(fill="x")
            self.cx_tab = v
            for sf in (self.pages.get("crosshair"),):
                if sf is not None:
                    sf.cv.yview_moveto(0)
        self.cx_seg = Segmented(tabs, [("design", "Design"), ("looks", "Looks"),
                                       ("kind", "Per reticle")], "design", show_tab, h=36)
        self.cx_seg.pack(anchor="w")

        self.build_cx_extras(self.tab_design)
        ed = card(self.tab_design, "Drag to edit", "Grab a round handle and drag it. Each square "
                  "is one pixel of a 1080p screen.")
        ed.pack(fill="x", pady=(sc(14), 0))
        self.editor = Editor(ed, 700, 220, lambda: self.cfg.data["style"], self.style_set)
        self.editor.pack(padx=sc(18), pady=(sc(8), sc(18)))

        cols = tk.Frame(self.tab_design, bg=T["bg"])
        cols.pack(fill="x", pady=sc(14))
        cols.columnconfigure(0, weight=1, uniform="x")
        cols.columnconfigure(1, weight=1, uniform="x")
        st = self.cfg.data["style"]
        a = card(cols, "Shape")
        a.grid(row=0, column=0, sticky="nsew", padx=(0, sc(7)))
        self.ctl = {}
        shapes = [("cross", "Cross"), ("t", "T"), ("x", "X"), ("dot", "Dot"),
                  ("circle", "Ring"), ("diamond", "Diamond"), ("square", "Box"),
                  ("chevron", "Chevron"), ("triangle", "Triangle"),
                  ("bracket", "Brackets")]
        groups = [shapes[:4], shapes[4:7], shapes[7:]]
        for gi, grp in enumerate(groups):
            sg = tk.Frame(a, bg=T["card"])
            sg.pack(anchor="w", padx=sc(18), pady=(sc(8) if gi == 0 else 0, sc(6)))
            key = "shape" if gi == 0 else f"shape{gi + 1}"
            self.ctl[key] = Segmented(
                sg, grp, st["shape"] if st["shape"] in [v for v, _ in grp] else "-",
                lambda v: self.style_set(shape=v), h=32)
            self.ctl[key].pack(anchor="w")
        for key, lbl, lo, hi in (("size", "Size", 2, 40), ("thickness", "Thickness", 1, 8),
                                 ("gap", "Center gap", 0, 20),
                                 ("dot_size", "Dot size", 1, 8)):
            self.ctl[key] = row(a, lbl, None, lambda p, k=key, l=lo, h=hi: Slider(
                p, l, h, st[k], 1, lambda v, k=k: self.style_set(**{k: int(v)}),
                width=150))
        self.ctl["dot"] = row(a, "Center dot", None, lambda p: Toggle(
            p, st["dot"], lambda v: self.style_set(dot=v)))
        tk.Frame(a, bg=T["card"], height=sc(8)).pack()

        b = card(cols, "Color and style")
        b.grid(row=0, column=1, sticky="nsew", padx=(sc(7), 0))
        mg = tk.Frame(b, bg=T["card"])
        mg.pack(anchor="w", padx=sc(18), pady=(sc(8), sc(2)))
        self.ctl["mode"] = Segmented(mg, [("status", "Status colors"), ("custom", "Custom color")],
                                     st["color_mode"],
                                     lambda v: self.style_set(color_mode=v), h=32)
        self.ctl["mode"].pack(anchor="w")
        tk.Label(b, text="Status colors: green = locked, yellow = learning, red = lost.",
                 bg=T["card"], fg=T["muted"], font=F(11)).pack(
            anchor="w", padx=sc(18), pady=(0, sc(4)))
        PALETTE = ("#00FF66", "#00E5FF", "#FF4FD8", "#FFE600", "#FF3B30", "#FFFFFF", "#8A5CFF", "#FF9F0A",
                   "#39FF14", "#7FDBFF", "#0074D9", "#B10DC9", "#F012BE", "#FF851B", "#FFD23F", "#2ECC40",
                   "#01FF70", "#FF6B6B", "#C0C0C0", "#000000", "#FF1493", "#00CED1", "#ADFF2F", "#FF4500")
        for i in range(0, len(PALETTE), 8):
            sw = tk.Frame(b, bg=T["card"])
            sw.pack(anchor="w", padx=sc(15), pady=(sc(2), 0))
            for col in PALETTE[i:i + 8]:
                c = tk.Canvas(sw, width=sc(28), height=sc(28), bg=T["card"],
                              highlightthickness=0, cursor="hand2")
                c.create_oval(2, 2, sc(26), sc(26), fill=col, outline=T["line"])
                c.bind("<Button-1>", lambda e, col=col: self.pick_color(col))
                c.pack(side="left", padx=sc(3))
        Button(b, "Color wheel...", self.color_wheel, kind="ghost", h=32).pack(
            anchor="w", padx=sc(18), pady=(sc(8), sc(2)))
        hx = tk.Frame(b, bg=T["card"])
        hx.pack(anchor="w", padx=sc(18), pady=(sc(2), sc(6)))
        tk.Label(hx, text="Hex", bg=T["card"], fg=T["muted"], font=F(12)).pack(
            side="left")
        self.hex = tk.Entry(hx, width=9, bg=T["card2"], fg=T["text"],
                            insertbackground=T["text"], relief="flat",
                            font=F(13), highlightthickness=1,
                            highlightbackground=T["line"],
                            highlightcolor=T["accent"])
        self.hex.insert(0, st["color"])
        self.hex.pack(side="left", padx=sc(8), ipady=sc(3))
        self.hex.bind("<Return>", lambda e: self.pick_color(self.hex.get()))
        self.ctl["outline"] = row(b, "Black outline", "Easier to see on bright scenes.",
                                  lambda p: Toggle(p, st["outline"],
                                                   lambda v: self.style_set(outline=v)))
        self.ctl["outline_auto"] = row(
            b, "Outline on bright scenes", "Adds the outline by itself when the "
            "background around the reticle is bright.",
            lambda p: Toggle(p, st["outline_auto"],
                             lambda v: self.style_set(outline_auto=v)))
        self.ctl["pulse"] = row(
            b, "Grow when you fire", "The crosshair opens a little while the "
            "mouse button or right trigger is held. Only reads the button; sends nothing.",
            lambda p: Toggle(p, st["pulse"], self.set_pulse))
        self.ctl["opacity"] = row(b, "Opacity", None, lambda p: Slider(
            p, 20, 100, st["opacity"], 5,
            lambda v: self.style_set(opacity=int(v)), width=150, fmt="{:.0f}%"))
        tk.Frame(b, bg=T["card"], height=sc(8)).pack()

        self.pbox = card(self.tab_looks, "Looks", "Click one to use it. Press " + self.cfg.data["hotkeys"]["preset"] + " in the game to cycle.")
        self.pbox.pack(fill="x", pady=(sc(14), 0))
        self.pgrid = tk.Frame(self.pbox, bg=T["card"])
        self.pgrid.pack(anchor="w", padx=sc(14), pady=(sc(8), sc(6)))
        self.build_presets()
        sv = tk.Frame(self.pbox, bg=T["card"])
        sv.pack(fill="x", padx=sc(18), pady=(sc(4), sc(16)))
        self.pname = tk.Entry(sv, width=18, bg=T["card2"], fg=T["text"],
                              insertbackground=T["text"], relief="flat",
                              font=F(13), highlightthickness=1,
                              highlightbackground=T["line"],
                              highlightcolor=T["accent"])
        self.pname.pack(side="left", ipady=sc(5))
        Button(sv, "Save current as a look", self.save_preset, kind="ghost",
               h=34, size=12).pack(side="left", padx=sc(10))
        self.pdel = Button(sv, "Delete this look", self.delete_preset,
                           kind="danger", h=34, size=12)
        self.pdel.pack(side="left")
        sh = tk.Frame(self.pbox, bg=T["card"])
        sh.pack(fill="x", padx=sc(18), pady=(0, sc(16)))
        tk.Label(sh, text="Share a look", bg=T["card"], fg=T["muted"],
                 font=F(12)).pack(side="left")
        Button(sh, "Copy look code", self.export_look, kind="ghost", h=34,
               size=12).pack(side="left", padx=sc(10))
        Button(sh, "Paste a look code", self.import_look, kind="ghost", h=34,
               size=12).pack(side="left")

        kc = card(self.tab_kind, "Look per reticle type",
                  "Switch looks by itself when the game reticle changes, for "
                  "example a different look while you use a scope.")
        kc.pack(fill="x", pady=(sc(14), 0))
        names = [("", "Same as above")] + [(n, n) for n in self.cfg.all_presets()]
        kl = self.cfg.data["kind_looks"]
        for kind, label in (("white", "Normal reticle"), ("scope", "Scope"),
                            ("faint", "Faint reticle (bow)"), ("warm", "Sights (holo, red dot)")):
            row(kc, label, None, lambda p, k=kind: Cycle(
                p, names, kl.get(k, ""), lambda v, k=k: self.set_kind_look(k, v), w=170))
        tk.Frame(kc, bg=T["card"], height=sc(8)).pack()
        self.refresh_crosshair()

    def build_presets(self):
        for w in self.pgrid.winfo_children():
            w.destroy()
        self.pcards = {}
        cur = self.matching_preset()
        for i, (name, st) in enumerate(self.cfg.all_presets().items()):
            pc = PresetCard(self.pgrid, name, st, name == cur, self.use_preset)
            pc.grid(row=i // 6, column=i % 6, padx=sc(5), pady=sc(5))
            self.pcards[name] = pc

    def use_preset(self, name):
        self.undo_t = 0
        self.push_undo()
        self.cfg.apply_preset(name)
        self.refresh_crosshair()
        self.snack("Look: " + name)

    def color_wheel(self):
        """A hue / saturation disc plus a brightness slider. Applies live."""
        import colorsys
        import math
        d = self._dialog("Color wheel", 380)
        body = tk.Frame(d, bg=T["card"])
        body.pack(padx=sc(24), pady=sc(18))
        R = sc(110)
        img = tk.PhotoImage(width=2 * R, height=2 * R)
        st = {"h": 0.0, "s": 0.0, "v": 1.0}
        try:
            r0, g0, b0 = (int(self.cfg.data["style"]["color"][i:i + 2], 16) / 255 for i in (1, 3, 5))
            st["h"], st["s"], st["v"] = colorsys.rgb_to_hsv(r0, g0, b0)
        except Exception:
            pass

        def build_img():
            rows = []
            for y in range(2 * R):
                row_ = []
                for x in range(2 * R):
                    dx, dy = x - R, y - R
                    rr = math.hypot(dx, dy)
                    if rr > R:
                        row_.append(T["card"])
                    else:
                        h = (math.atan2(-dy, dx) / (2 * math.pi)) % 1.0
                        r, g, b = colorsys.hsv_to_rgb(h, rr / R, st["v"])
                        row_.append("#%02x%02x%02x" % (int(r * 255), int(g * 255), int(b * 255)))
                rows.append("{" + " ".join(row_) + "}")
            img.put(" ".join(rows))
        build_img()
        cv = tk.Canvas(body, width=2 * R, height=2 * R, bg=T["card"], highlightthickness=0,
                       cursor="crosshair")
        cv.pack()
        cv.create_image(0, 0, image=img, anchor="nw")
        mark = cv.create_oval(0, 0, 0, 0, outline="#FFFFFF", width=2)
        prev = tk.Canvas(body, width=2 * R, height=sc(34), bg=T["card"], highlightthickness=0)
        prev.pack(pady=(sc(10), sc(4)))
        hexl = tk.Label(body, text="", bg=T["card"], fg=T["text"], font=("Consolas", -sc(14)))
        hexl.pack()

        def current():
            r, g, b = colorsys.hsv_to_rgb(st["h"], st["s"], st["v"])
            return "#%02X%02X%02X" % (int(r * 255), int(g * 255), int(b * 255))

        def show(apply=True):
            ang = st["h"] * 2 * math.pi
            mx, my = R + math.cos(ang) * st["s"] * R, R - math.sin(ang) * st["s"] * R
            cv.coords(mark, mx - 6, my - 6, mx + 6, my + 6)
            col = current()
            prev.delete("all")
            prev.create_rectangle(0, 0, 2 * R, sc(34), fill=col, outline=T["line"])
            hexl.config(text=col)
            if apply:
                self.style_set(color=col, color_mode="custom")

        def click(e):
            dx, dy = e.x - R, e.y - R
            rr = min(1.0, math.hypot(dx, dy) / R)
            st["h"] = (math.atan2(-dy, dx) / (2 * math.pi)) % 1.0
            st["s"] = rr
            show()
        cv.bind("<Button-1>", click)
        cv.bind("<B1-Motion>", click)

        def bright(v):
            st["v"] = float(v) / 100.0
            build_img()
            show()
        Slider(body, 10, 100, int(st["v"] * 100), 1, bright, width=170,
               fmt="{:.0f} %").pack(pady=(sc(8), 0))
        Button(body, "Done", d.destroy, h=36).pack(pady=(sc(12), 0))
        show(apply=False)
        self._show_dialog(d)

    def pick_color(self, col):
        col = col.strip()
        if not col.startswith("#"):
            col = "#" + col
        if len(col) != 7:
            self.snack("Use a color like #00E5FF")
            return
        try:
            int(col[1:], 16)
        except ValueError:
            self.snack("Use a color like #00E5FF")
            return
        self.style_set(color=col, color_mode="custom")

    def save_preset(self):
        name = self.pname.get().strip()[:24]
        if not name:
            self.snack("Type a name first")
            return
        if name in eng.PRESETS:
            self.snack("That name is a built-in look")
            return
        self.cfg.data["user_presets"][name] = dict(self.cfg.data["style"])
        self.cfg.data["preset"] = name
        self._save()
        self.build_presets()
        self.snack("Saved look: " + name)

    def set_kind_look(self, kind, name):
        kl = self.cfg.data["kind_looks"]
        if name:
            kl[kind] = name
        else:
            kl.pop(kind, None)
        self._save()
        self.snack("Saved")

    def export_look(self):
        raw = json.dumps(self.cfg.data["style"], separators=(",", ":"))
        code = "RL1:" + base64.urlsafe_b64encode(raw.encode()).decode()
        self.clipboard_clear()
        self.clipboard_append(code)
        self.snack("Look code copied. Send it to a friend.")

    def import_look(self):
        try:
            txt = self.clipboard_get().strip()
            if not txt.startswith("RL1:") or len(txt) > 4000:
                raise ValueError
            st = eng.sanitize_style(json.loads(base64.urlsafe_b64decode(txt[4:]).decode()))
        except Exception:
            self.snack("Copy a look code first (it starts with RL1:)")
            return
        n, name = 1, "Imported 1"
        while name in self.cfg.data["user_presets"] or name in eng.PRESETS:
            n += 1
            name = f"Imported {n}"
        self.cfg.data["user_presets"][name] = st
        self.cfg.apply_preset(name)
        self.build_presets()
        self.refresh_crosshair()
        self.snack("Imported as: " + name)

    def delete_preset(self):
        name = self.cfg.data["preset"]
        if name in self.cfg.data["user_presets"]:
            del self.cfg.data["user_presets"][name]
            self.cfg.data["preset"] = "Custom"
            self._save()
            self.build_presets()
            self.snack("Deleted: " + name)
        else:
            self.snack("Built-in looks stay. Pick one of your own looks first.")

    def build_cx_extras(self, parent):
        c = card(parent, "Quick tools")
        c.pack(fill="x", pady=(sc(14), 0))
        r = tk.Frame(c, bg=T["card"])
        r.pack(fill="x", padx=sc(18), pady=(sc(10), sc(6)))
        Button(r, "Undo", self.undo_style, kind="ghost", h=34).pack(side="left")
        Button(r, "Redo", self.redo_style, kind="ghost", h=34).pack(side="left", padx=sc(6))
        Button(r, "Compare before / after", self.compare_style, kind="ghost", h=34).pack(
            side="left", padx=sc(6))
        tk.Label(r, text="Ctrl+Z / Ctrl+Y", bg=T["card"], fg=T["muted"], font=F(11)).pack(
            side="left", padx=sc(10))
        st = self.cfg.data["style"]
        row(c, "Confidence ring", "A thin ring that turns green when the tool is sure about "
            "the reticle and red when it is guessing.",
            lambda p: Toggle(p, st.get("confidence", False),
                             lambda v: self.style_set(confidence=bool(v))))
        ir = row(c, "Your own picture", "Use a small PNG (up to 256 x 256, transparent "
                 "background) as your crosshair. It is copied into the crosshairs folder.",
                 lambda p: Button(p, "Choose PNG", self.import_image, kind="ghost", h=34))
        if st.get("image"):
            row(c, "Picture in use: " + st["image"], None,
                lambda p: Button(p, "Back to normal", lambda: self.style_set(
                    shape="cross", image=""), kind="ghost", h=34))
        tk.Frame(c, bg=T["card"], height=sc(8)).pack()

    def import_image(self):
        from tkinter import filedialog
        path = filedialog.askopenfilename(title="Pick a PNG crosshair",
                                          filetypes=[("PNG picture", "*.png")])
        if not path:
            return
        try:
            if os.path.getsize(path) > 256 * 1024:
                raise ValueError("That file is bigger than 256 KB.")
            img = tk.PhotoImage(file=path)
            if img.width() > 256 or img.height() > 256:
                raise ValueError("The picture must be at most 256 x 256 pixels.")
            os.makedirs(eng.IMAGE_DIR, exist_ok=True)
            name = "".join(ch for ch in os.path.basename(path) if ch.isalnum() or ch in "._-")[:60]
            if not name.lower().endswith(".png"):
                name += ".png"
            shutil.copyfile(path, os.path.join(eng.IMAGE_DIR, name))
        except Exception as exc:
            self.snack(str(exc) if isinstance(exc, ValueError) else "Could not read that PNG", 4000)
            return
        self.style_set(shape="image", image=name)
        self.snack("Using " + name)
        for n in ("crosshair",):
            if n in self.pages:
                self.pages[n].destroy()
                del self.pages[n]
        cur, self.page_name = self.page_name, None
        self.show_page(cur, animate=False)

    def refresh_crosshair(self):
        if "crosshair" not in self.pages or not hasattr(self, "scene"):
            return
        st = self.cfg.data["style"]
        if getattr(self, "editor", None) is not None and self.editor.winfo_exists():
            self.editor.redraw()
        self.scene.set_style(st)
        for s in self.scenes:
            if s is not self.scene and s.winfo_exists():
                s.set_style(st)
        for k in ("size", "thickness", "gap", "dot_size", "opacity"):
            self.ctl[k].set(st[k])
        self.ctl["dot"].set(st["dot"], animate=False)
        self.ctl["outline"].set(st["outline"], animate=False)
        self.ctl["mode"].set(st["color_mode"], animate=False)
        for key, grp in (("shape", ("cross", "t", "x", "dot")),
                         ("shape2", ("circle", "diamond", "square")),
                         ("shape3", ("chevron", "triangle", "bracket"))):
            self.ctl[key].set(st["shape"] if st["shape"] in grp else "-", animate=False)
        self.ctl["outline_auto"].set(st["outline_auto"], animate=False)
        self.ctl["pulse"].set(st["pulse"], animate=False)
        if self.hex.get().lower() != st["color"].lower():
            self.hex.delete(0, "end")
            self.hex.insert(0, st["color"])
        cur = self.matching_preset()
        for name, pc in getattr(self, "pcards", {}).items():
            if pc.winfo_exists() and pc.sel != (name == cur):
                pc.select(name == cur)
        self.pdel.set_enabled(self.cfg.data["preset"] in self.cfg.data["user_presets"])

    # ---- TRACKING
    def build_tracking(self, parent):
        wrap = self.pad(parent)
        heading(wrap, "Tracking",
                "How the overlay follows the game reticle."
                ).pack(anchor="w", pady=(0, sc(16)))
        t = self.cfg.data["tracking"]
        a = card(wrap, "Feel")
        a.pack(fill="x")
        row(a, "Smoothing", "Calms the +-1 px shimmer. Keeps lag low while you move.",
            lambda p: Toggle(p, t["smoothing"],
                             lambda v: self.cset(("tracking", "smoothing"), v)))
        row(a, "Smoothing strength", "Higher = steadier at rest. Default 50.",
            lambda p: Slider(p, 0, 100, t["smooth_strength"], 5,
                             lambda v: self.cset(("tracking", "smooth_strength"), int(v)),
                             width=200))
        row(a, "Motion smoothness", "Moves the crosshair smoothly between detections "
                                    "while the stick moves. Extra = smoother, a touch more lead.",
            lambda p: Segmented(p, [("off", "Off"), ("smooth", "Smooth"), ("extra", "Extra")],
                                t["glide"], lambda v: self.cset(("tracking", "glide"), v)))
        row(a, "Fast capture", "Grabs the next picture while the last one is analysed. "
                               "Raises the tracking rate a lot. Restart the overlay to apply.",
            lambda p: Toggle(p, t["pipeline"],
                             lambda v: self.cset(("tracking", "pipeline"), bool(v), True)))
        row(a, "Auto smoothing", "Watches how jumpy the crosshair is while you stand still and "
                                 "adjusts the smoothing for you.",
            lambda p: Toggle(p, t["smooth_auto"],
                             lambda v: self.cset(("tracking", "smooth_auto"), bool(v))))
        row(a, "Latency lead", "Aims a few ms ahead using the stick speed. 0 = off.",
            lambda p: Slider(p, 0, 100, t["lead_ms"], 1,
                             lambda v: self.cset(("tracking", "lead_ms"), float(v)),
                             width=200, fmt="{:.0f} ms"))
        tk.Frame(a, bg=T["card"], height=sc(8)).pack()

        b = card(wrap, "Detection")
        b.pack(fill="x", pady=sc(14))
        row(b, "Use controller stick", "Learns how your stick moves the reticle. Needs a restart.",
            lambda p: Toggle(p, t["use_stick"],
                             lambda v: self.cset(("tracking", "use_stick"), v, True)))
        row(b, "Search zone", "How far from the screen middle the reticle is searched. "
                              "Smaller = faster. Default 90.",
            lambda p: Slider(p, 50, 160, t["zone"], 5, None,
                             lambda v: self.cset(("tracking", "zone"), int(v), True),
                             width=200))
        row(b, "Check wrong locks fast", "Re-checks weak locks at once while you aim.",
            lambda p: Toggle(p, t["fast_recheck"],
                             lambda v: self.cset(("tracking", "fast_recheck"), v)))
        tk.Frame(b, bg=T["card"], height=sc(8)).pack()

        c = card(wrap, "Performance")
        c.pack(fill="x")
        row(c, "Frame limit", "Caps the detection rate to save CPU. Off = as fast as possible.",
            lambda p: Segmented(p, [(0, "Off"), (60, "60"), (120, "120"),
                                    (144, "144"), (240, "240")], t["fps_cap"],
                                lambda v: self.cset(("tracking", "fps_cap"), int(v))))
        row(c, "Rest when no reticle", "Searches slower in menus, lobby and on the bus.",
            lambda p: Toggle(p, t["idle_throttle"],
                             lambda v: self.cset(("tracking", "idle_throttle"), v)))
        tk.Frame(c, bg=T["card"], height=sc(8)).pack()

    # ---- TOOLS
    def build_tools(self, parent):
        wrap = self.pad(parent)
        heading(wrap, "Tools", "Self-check, review pictures, make a report."
                ).pack(anchor="w", pady=(0, sc(16)))

        b = card(wrap, "Self-check", "Runs every test on the recorded frames. Takes about a minute.")
        b.pack(fill="x")
        br = tk.Frame(b, bg=T["card"])
        br.pack(fill="x", padx=sc(18), pady=(sc(6), sc(8)))
        self.chk_btn = Button(br, "Run self-check", self.run_selfcheck, kind="ghost", h=36)
        self.chk_btn.pack(side="left")
        self.chk_txt = tk.Text(b, height=9, bg=T["card2"], fg=T["text"],
                               font=("Consolas", -sc(12)), relief="flat",
                               highlightthickness=1, highlightbackground=T["line"],
                               wrap="word", padx=sc(10), pady=sc(8))
        self.chk_txt.pack(fill="x", padx=sc(18), pady=(0, sc(16)))
        self.chk_txt.insert("end", "Not run yet.")
        self.chk_txt.config(state="disabled")

        c = card(wrap, "Problems and new reticles")
        c.pack(fill="x")
        row(c, "Report a problem", "Zips the log, trace, debug pictures and settings "
                                   "into reports/. Nothing is sent anywhere.",
            lambda p: Button(p, "Make report", self.do_report, kind="ghost", h=34))
        self.rec_btn = row(
            c, "Record 10 seconds, then make a report",
            "Something looks wrong? Start the overlay, do the thing, press this. "
            "It saves 10 debug pictures and zips them up.",
            lambda p: Button(p, "Record", self.record_problem, kind="ghost", h=34))
        row(c, "Review misses",
            "Look at the debug pictures, click where the reticle really is, and "
            "add them to the test set. Next self-check proves the app still gets them.",
            lambda p: Button(p, "Review", self.review_misses, kind="ghost", h=34))
        row(c, "Contribute reticle shots",
            "Send pictures of your reticle with your Tweak Zone settings, signed "
            "in with GitHub, so more reticles work for everyone.",
            lambda p: Button(p, "Open", self.contribute_dialog, kind="ghost", h=34))
        row(c, "Debug pictures", "Pictures saved with F7 and when the reticle is lost.",
            lambda p: Button(p, "Open folder", lambda: self.open_dir("snaps"),
                             kind="ghost", h=34))
        row(c, "Test shots for new reticles",
            "Drop full-screen screenshots of a weapon here (reticle at the "
            "screen middle). The self-check tests them.",
            lambda p: Button(p, "Open folder", lambda: self.open_dir("crosshair_train_shots"),
                             kind="ghost", h=34))
        row(c, "Logs", "The last runs are kept here.",
            lambda p: Button(p, "Open folder", lambda: self.open_dir("logs"),
                             kind="ghost", h=34))
        tk.Frame(c, bg=T["card"], height=sc(8)).pack()

    def review_misses(self):
        files = sorted(glob.glob(os.path.join(APP_DIR, "snaps", "*_small.png")),
                       reverse=True)
        lab_dir = os.path.join(APP_DIR, "labeled_frames")
        lab_file = os.path.join(lab_dir, "labels.json")
        try:
            with open(lab_file, encoding="utf-8") as f:
                labels = json.load(f)
        except Exception:
            labels = {}
        files = [f for f in files if os.path.basename(f) not in labels]
        if not files:
            self.snack("No new debug pictures. Press F7 in the game when it is wrong.", 3500)
            return
        d = self._dialog("Review misses", 640)
        st = {"i": 0, "pt": None, "img": None}
        top = tk.Label(d, text="", bg=T["card"], fg=T["text"], font=F(14, True))
        top.pack(anchor="w", padx=sc(22), pady=(sc(18), sc(2)))
        tk.Label(d, text="Click the middle of the game reticle. If there is no "
                         "reticle in the picture, press 'No reticle'.",
                 bg=T["card"], fg=T["muted"], font=F(12), wraplength=sc(620),
                 justify="left").pack(anchor="w", padx=sc(22))
        cv = tk.Canvas(d, bg="#000000", highlightthickness=0, cursor="crosshair")
        cv.pack(padx=sc(22), pady=sc(10))
        bar = tk.Frame(d, bg=T["card"])
        bar.pack(fill="x", padx=sc(22), pady=(0, sc(18)))
        ZOOM = 2

        def show():
            if st["i"] >= len(files):
                d.destroy()
                self.snack(f"Saved {len(labels)} labels. Run the self-check to use them.", 4000)
                return
            f = files[st["i"]]
            top.config(text=f"Picture {st['i'] + 1} of {len(files)}: {os.path.basename(f)}")
            st["img"] = tk.PhotoImage(file=f).zoom(ZOOM)
            cv.config(width=st["img"].width(), height=st["img"].height())
            cv.delete("all")
            cv.create_image(0, 0, anchor="nw", image=st["img"])
            st["pt"] = None

        def click(e):
            st["pt"] = (e.x / ZOOM, e.y / ZOOM)
            cv.delete("mark")
            cv.create_line(e.x - 12, e.y, e.x + 12, e.y, fill="#FF3B30", width=2, tags="mark")
            cv.create_line(e.x, e.y - 12, e.x, e.y + 12, fill="#FF3B30", width=2, tags="mark")

        def save(point):
            f = files[st["i"]]
            os.makedirs(lab_dir, exist_ok=True)
            shutil.copy2(f, os.path.join(lab_dir, os.path.basename(f)))
            labels[os.path.basename(f)] = point
            with open(lab_file, "w", encoding="utf-8") as fh:
                json.dump(labels, fh, indent=0)
            st["i"] += 1
            show()

        def here():
            if st["pt"] is None:
                self.snack("Click the reticle in the picture first")
                return
            save([round(st["pt"][0], 1), round(st["pt"][1], 1)])

        cv.bind("<Button-1>", click)
        Button(bar, "Reticle is here", here, h=36).pack(side="left")
        Button(bar, "No reticle", lambda: save(None), kind="ghost", h=36).pack(
            side="left", padx=sc(8))
        Button(bar, "Skip", lambda: (st.update(i=st["i"] + 1), show()),
               kind="ghost", h=36).pack(side="left")
        Button(bar, "Close", d.destroy, kind="ghost", h=36).pack(side="right")
        show()
        self._show_dialog(d)

    def contribute_dialog(self):
        d = self._dialog("Contribute reticle shots", 620)
        body = tk.Frame(d, bg=T["card"])
        body.pack(fill="both", expand=True, padx=sc(26), pady=sc(20))
        cid = contribute.client_id(self.cfg.data.get("contribute", {}).get("client_id", "")
                                   if isinstance(self.cfg.data.get("contribute"), dict) else "")
        repo = self.cfg.data["updates"]["repo"].strip() or eng.DEFAULT_REPO
        state = {"token": None, "login": None}
        state["token"], state["login"] = contribute.load_token()

        def clear():
            for w in body.winfo_children():
                w.destroy()

        def para(txt, title=None, col=None):
            if title:
                tk.Label(body, text=title, bg=T["card"], fg=T["text"],
                         font=F(19, True)).pack(anchor="w", pady=(0, sc(8)))
            tk.Label(body, text=txt, bg=T["card"], fg=col or T["muted"], font=F(13),
                     justify="left", wraplength=sc(560)).pack(anchor="w", pady=(0, sc(8)))

        def stage_intro():
            clear()
            para("You can send a few pictures of your game reticle, with your "
                 "Tweak Zone and sensitivity, to help the detector learn more "
                 "reticles.\n\nWhat is sent, and posted publicly on GitHub under "
                 "your account:\n  - your GitHub name (from the sign-in)\n  - Tweak Zone % and "
                 "sensitivity you type\n  - the reticle / weapon name\n  - the "
                 "pictures you pick (small crops of the reticle area)\n\nNothing else "
                 "is sent. The owner reviews every send and may ignore spam. "
                 "Max 5 sends a day.", "Contribute reticle shots")
            if not cid:
                para("Not switched on yet: the project owner has not added the "
                     "GitHub sign-in app. (Owner: see docs/OWNER_SETUP.md.)", None, T["warn"])
                Button(body, "Close", d.destroy, kind="ghost", h=38).pack(anchor="e")
                return
            bar = tk.Frame(body, bg=T["card"])
            bar.pack(fill="x", pady=(sc(10), 0))
            if state["token"]:
                para(f"Signed in as {state['login']}.", None, T["accent"])
                Button(bar, "Continue", stage_form, h=38).pack(side="left")
                Button(bar, "Sign out", lambda: (contribute.forget_token(),
                       state.update(token=None, login=None), stage_intro()),
                       kind="ghost", h=38).pack(side="left", padx=sc(8))
            else:
                Button(bar, "I agree. Sign in with GitHub", sign_in, h=38).pack(side="left")
            Button(bar, "Cancel", d.destroy, kind="ghost", h=38).pack(side="right")

        def sign_in():
            clear()
            para("Contacting GitHub...", "Sign in")
            st = {"stop": False}
            d.protocol("WM_DELETE_WINDOW", lambda: (st.update(stop=True), d.destroy()))

            def work():
                try:
                    flow = contribute.start_device_flow(cid)
                except Exception as exc:
                    msg = err_text(exc)
                    self.after(0, lambda msg=msg: fail(msg))
                    return
                self.after(0, lambda: show_code(flow))
                t_end = time.time() + int(flow.get("expires_in", 600))
                wait = int(flow.get("interval", 5))
                while not st["stop"] and time.time() < t_end:
                    time.sleep(wait)
                    try:
                        tok, err = contribute.poll_device_flow(cid, flow["device_code"])
                    except Exception as exc:
                        msg = err_text(exc)
                        self.after(0, lambda msg=msg: fail(msg))
                        return
                    if tok:
                        try:
                            login = contribute.whoami(tok)
                            contribute.save_token(tok, login)
                        except Exception as exc:
                            msg = err_text(exc)
                            self.after(0, lambda msg=msg: fail(msg))
                            return
                        state["token"], state["login"] = tok, login
                        self.account = login
                        self.after(0, self.draw_chip)
                        self.after(0, stage_form)
                        return
                    if err == "slow_down":
                        wait += 5
                    elif err != "authorization_pending":
                        self.after(0, lambda: fail("Sign-in was cancelled or expired."))
                        return
            threading.Thread(target=work, daemon=True).start()

        def show_code(flow):
            if not d.winfo_exists():
                return
            clear()
            para("Open the page below, type this code, and press Authorize.",
                 "Sign in with GitHub")
            tk.Label(body, text=flow["user_code"], bg=T["card2"], fg=T["accent"],
                     font=("Consolas", -sc(30), "bold"), padx=sc(20), pady=sc(10)
                     ).pack(anchor="w", pady=sc(6))
            Button(body, "Open " + flow["verification_uri"].replace("https://", ""),
                   lambda: webbrowser.open(flow["verification_uri"]), h=38
                   ).pack(anchor="w", pady=sc(6))
            para("Waiting for you to finish in the browser...")

        def fail(msg):
            if not d.winfo_exists():
                return
            clear()
            para(msg, "Could not finish", T["bad"])
            Button(body, "Back", stage_intro, kind="ghost", h=38).pack(anchor="w")

        def stage_form():
            if not d.winfo_exists():
                return
            clear()
            para(f"Signed in as {state['login']}.", "Your details", T["accent"])
            lab_dir = os.path.join(APP_DIR, "labeled_frames")
            try:
                with open(os.path.join(lab_dir, "labels.json"), encoding="utf-8") as f:
                    labels = json.load(f)
            except Exception:
                labels = {}
            pics = [(n, pt) for n, pt in labels.items()
                    if pt is not None and os.path.exists(os.path.join(lab_dir, n))]
            if not pics:
                para("You have no labelled pictures yet. Go to Tools > Review "
                     "misses, click the reticle in a few debug pictures, then come back.")
                Button(body, "Close", d.destroy, kind="ghost", h=38).pack(anchor="w")
                return
            vars_ = {}

            def entry(label, width=14):
                r = tk.Frame(body, bg=T["card"])
                r.pack(fill="x", pady=sc(3))
                tk.Label(r, text=label, bg=T["card"], fg=T["muted"], font=F(12),
                         width=26, anchor="w").pack(side="left")
                e = tk.Entry(r, width=width, bg=T["card2"], fg=T["text"],
                             insertbackground=T["text"], relief="flat", font=F(13),
                             highlightthickness=1, highlightbackground=T["line"],
                             highlightcolor=T["accent"])
                e.pack(side="left", ipady=sc(3))
                return e
            e_zone = entry("Tweak Zone (0 to 100 %)")
            e_sens = entry("Sensitivity (0.1 to 10)")
            e_name = entry("Reticle / weapon name", 26)
            tk.Label(body, text="Pictures (pick up to 3)", bg=T["card"], fg=T["muted"],
                     font=F(12)).pack(anchor="w", pady=(sc(10), sc(2)))
            box = tk.Frame(body, bg=T["card"])
            box.pack(fill="x")
            for n, pt in pics[:12]:
                v = tk.BooleanVar(value=False)
                vars_[n] = v
                tk.Checkbutton(box, text=n, variable=v, bg=T["card"], fg=T["text"],
                               selectcolor=T["card2"], activebackground=T["card"],
                               activeforeground=T["text"], font=F(12)
                               ).pack(anchor="w")
            msg = tk.Label(body, text="", bg=T["card"], fg=T["bad"], font=F(12))
            msg.pack(anchor="w", pady=(sc(6), 0))

            def send():
                chosen = [(os.path.join(lab_dir, n), labels[n]) for n, v in vars_.items() if v.get()]
                err = contribute.validate_inputs(e_zone.get(), e_sens.get(),
                                                 e_name.get(), chosen)
                if err:
                    msg.config(text=err)
                    return
                title, text, comments = contribute.build_submission(
                    e_zone.get(), e_sens.get(), e_name.get(), chosen, VERSION)
                send_btn.set_enabled(False)
                msg.config(text="Sending...", fg=T["accent"])

                def work():
                    try:
                        contribute.submit(repo, state["token"], title, text, comments)
                        self.after(0, thanks)
                    except Exception as exc:
                        m = (str(exc) if isinstance(exc, RuntimeError)
                             else contribute.explain_error(exc))
                        if "expired" in m:
                            contribute.forget_token()
                            state.update(token=None, login=None)
                        self.after(0, lambda: (msg.config(text=m, fg=T["bad"]),
                                               send_btn.set_enabled(True)))
                threading.Thread(target=work, daemon=True).start()
            bar = tk.Frame(body, bg=T["card"])
            bar.pack(fill="x", pady=(sc(10), 0))
            send_btn = Button(bar, "Send", send, h=38)
            send_btn.pack(side="left")
            Button(bar, "Cancel", d.destroy, kind="ghost", h=38).pack(side="left", padx=sc(8))
            d.update_idletasks()

        def thanks():
            if not d.winfo_exists():
                return
            clear()
            para("Thank you for sending them! The owner will check them and, "
                 "if they look good, they ship in a later update.", "Thank you")
            Button(body, "Close", d.destroy, h=38).pack(anchor="w")

        stage_intro()
        self._show_dialog(d)

    def record_problem(self):
        if not self.running():
            self.snack("Start the overlay first, then press Record.")
            return
        self.rec_btn.set_enabled(False)
        self.rec_btn.text = "Recording..."
        self.rec_btn.draw()

        def tick(n):
            if n < 10:
                self.send_cmd("snap")
                self.after(1000, lambda: tick(n + 1))
            else:
                self.rec_btn.text = "Record"
                self.rec_btn.set_enabled(True)
                self.do_report()
        tick(0)

    def open_dir(self, name):
        p = os.path.join(APP_DIR, name)
        os.makedirs(p, exist_ok=True)
        os.startfile(p)

    def refresh_calib(self):
        c = self.cfg.data["calibration"]
        if c.get("gain_x"):
            self.calib_lbl.config(
                text=f"Saved {c.get('date', '')}: {abs(c['gain_x']):.0f} / "
                     f"{abs(c['gain_y']):.0f} px per full push, error {c['err']:.1f} px")
        else:
            self.calib_lbl.config(text="Not calibrated yet (it also learns by itself while you play).")

    def run_calibration(self):
        """Hide the app, show Fortnite, and guide the 15 s test from a small window."""
        if getattr(self, "calib_win", None) is not None:
            return
        if self.padobj is None or getattr(self, "pad_kind", "none") == "none":
            self.pad_rescan(first=True)
        if self.running():
            self.resume_after_calib = True
            self.stop_engine()
            self.after(400, self._calib_when_stopped)
        else:
            self.proc = None
            self.start_engine(["--calibrate-stick", "15"])
        self.calib_open()

    def _calib_when_stopped(self):
        if self.running():
            self.after(400, self._calib_when_stopped)
            return
        self.resume_after_calib = True
        self.proc = None
        self.start_engine(["--calibrate-stick", "15"])

    def calib_open(self):
        self.calib_t0 = time.time()
        self.calib_seen = None
        w = tk.Toplevel(self)
        self.calib_win = w
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.configure(bg=T["accent"])
        W, H = sc(440), sc(250)
        w.geometry(f"{W}x{H}+{(self.winfo_screenwidth() - W) // 2}+{sc(40)}")
        box = tk.Frame(w, bg=T["card"])
        box.pack(fill="both", expand=True, padx=sc(2), pady=sc(2))
        tk.Label(box, text="Stick calibration", bg=T["card"], fg=T["text"],
                 font=F(18, True)).pack(anchor="w", padx=sc(18), pady=(sc(14), sc(2)))
        self.calib_msg = tk.Label(box, text="Getting ready...", bg=T["card"], fg=T["accent"],
                                  font=F(14, True), justify="left", wraplength=sc(400))
        self.calib_msg.pack(anchor="w", padx=sc(18))
        tk.Label(box, text="1. Keep the game reticle on screen.\n2. Push the RIGHT stick slowly in "
                           "every direction.\n3. Do some full pushes too.\nDon't shoot or build.",
                 bg=T["card"], fg=T["muted"], font=F(12), justify="left").pack(
            anchor="w", padx=sc(18), pady=(sc(8), sc(6)))
        self.calib_bar = tk.Canvas(box, width=sc(400), height=sc(12), bg=T["card2"],
                                   highlightthickness=0)
        self.calib_bar.pack(padx=sc(18), pady=(sc(4), sc(6)))
        Button(box, "Cancel", lambda: self.calib_close("Calibration cancelled", cancel=True),
               kind="ghost", h=30).pack(anchor="e", padx=sc(18))
        # do not take the keyboard focus away from the game
        try:
            w.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(w.winfo_id()) or w.winfo_id()
            style = ctypes.windll.user32.GetWindowLongW(hwnd, -20)
            ctypes.windll.user32.SetWindowLongW(hwnd, -20, style | 0x08000000 | 0x80)
        except Exception:
            pass
        self.iconify()
        self.after(250, self.focus_game)
        self.calib_tick()

    def focus_game(self):
        """Bring the Fortnite window to the front (if it can be found)."""
        user32 = ctypes.windll.user32
        found = []
        EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def cb(hwnd, _l):
            if user32.IsWindowVisible(hwnd):
                n = user32.GetWindowTextLengthW(hwnd)
                if n:
                    buf = ctypes.create_unicode_buffer(n + 1)
                    user32.GetWindowTextW(hwnd, buf, n + 1)
                    if buf.value.strip().lower() == "fortnite":
                        found.append(hwnd)
            return True
        try:
            user32.EnumWindows(EnumProc(cb), 0)
            if found:
                user32.ShowWindow(found[0], 9)
                user32.SetForegroundWindow(found[0])
        except Exception:
            pass
        if not found:
            self.calib_msg.config(text="Open Fortnite (windowed or borderless) and stay in the match.")

    def calib_tick(self):
        w = getattr(self, "calib_win", None)
        if w is None:
            return
        try:
            st = (self.status or {}).get("status")
            el = time.time() - self.calib_t0
            if st == "calibrating" and self.calib_seen is None:
                self.calib_seen = time.time()
            if self.calib_seen is not None:
                spent = time.time() - self.calib_seen
                k = min(1.0, spent / 19.0)
                if spent < 4:
                    self.calib_msg.config(text=f"Get ready... starting in {int(4 - spent) + 1}")
                else:
                    self.calib_msg.config(text=f"Move the right stick now: {max(0, int(19 - spent))} s left")
                self.calib_bar.delete("all")
                self.calib_bar.create_rectangle(0, 0, sc(400) * k, sc(12), fill=T["accent"], outline="")
            if self.calib_seen is not None and st != "calibrating" and time.time() - self.calib_seen > 17:
                self.calib_finish()
                return
            if self.calib_seen is None and el > 25:
                self.calib_close("Calibration did not start. Is Fortnite open with the reticle on?", cancel=True)
                return
        except tk.TclError:
            return
        self.after(150, self.calib_tick)

    def calib_finish(self):
        self.after(900, lambda: self.cfg.reload_if_changed())
        ok = bool(self.cfg.data["calibration"].get("gain_x"))
        self.calib_close("Calibration finished. Open Controller to see the result.")

    def calib_close(self, msg, cancel=False):
        w = getattr(self, "calib_win", None)
        self.calib_win = None
        if cancel and self.running():
            self.stop_engine()
        if w is not None:
            try:
                w.destroy()
            except tk.TclError:
                pass
        self.deiconify()
        self.lift()
        self.after(1200, lambda: (self.cfg.reload_if_changed(), self.refresh_calib()
                                  if hasattr(self, "calib_lbl") and self.calib_lbl.winfo_exists() else None))
        self.snack(msg, 4500)

    def clear_calibration(self):
        self.cfg.data["calibration"] = {}
        self._save()
        self.refresh_calib()
        self.snack("Calibration cleared")

    def run_selfcheck(self):
        self.chk_btn.set_enabled(False)
        self.chk_txt.config(state="normal")
        self.chk_txt.delete("1.0", "end")
        self.chk_txt.insert("end", "Running...\n")
        self.chk_txt.config(state="disabled")

        def work():
            try:
                r = subprocess.run([python_exe(), os.path.join(APP_DIR, "run_tests.py")],
                                   cwd=APP_DIR, capture_output=True, text=True,
                                   creationflags=NO_WINDOW, timeout=600)
                out = (r.stdout or "") + (r.stderr or "")
            except Exception as exc:
                out = f"Could not run: {exc}"
            self.after(0, lambda: self._selfcheck_done(out))
        threading.Thread(target=work, daemon=True).start()

    def _selfcheck_done(self, out):
        self.chk_btn.set_enabled(True)
        self.chk_txt.config(state="normal")
        self.chk_txt.delete("1.0", "end")
        self.chk_txt.insert("end", out.strip() or "No output.")
        self.chk_txt.config(state="disabled")
        self.snack("Self-check finished")

    def do_report(self):
        try:
            path = make_report(self.cfg)
            self.clipboard_clear()
            self.clipboard_append(path)
            subprocess.Popen(["explorer", "/select,", path])
            self.snack("Report saved (path copied)")
        except Exception as exc:
            messagebox.showerror("Reticle Overlay", f"Could not make the report: {exc}")

    # ---- SETTINGS
    def build_settings(self, parent):
        wrap = self.pad(parent)
        heading(wrap, "Settings", "Display, game and updates."
                ).pack(anchor="w", pady=(0, sc(16)))
        d = self.cfg.data["display"]
        g = self.cfg.data["game"]
        a = card(wrap, "Display")
        a.pack(fill="x")
        row(a, "Show FPS in the game", "A small readout in the top-left corner: fps, "
                                       "detect time, status.",
            lambda p: Toggle(p, d["show_fps"], lambda v: self.cset(("display", "show_fps"), v)))
        row(a, "On-screen messages", "Short notes like Locked, Reticle lost, Stick sync ready.",
            lambda p: Toggle(p, d["toasts"], lambda v: self.cset(("display", "toasts"), v)))
        row(a, "Write a debug log", "Needed for problem reports. Takes effect on the next start.",
            lambda p: Toggle(p, d["debug_log"], lambda v: self.cset(("display", "debug_log"), v)))
        tk.Frame(a, bg=T["card"], height=sc(8)).pack()

        ap = self.cfg.data["app"]
        ar = card(wrap, "Look of the app", "The app restarts to apply a change.")
        ar.pack(fill="x", pady=(sc(14), 0))
        row(ar, "Theme", None, lambda p: Segmented(
            p, [("dark", "Dark"), ("light", "Light")], ap["theme"],
            self.set_theme, h=32))
        row(ar, "Intro animation", "A short animation when the app opens.",
            lambda p: Toggle(p, ap.get("intro", True),
                             lambda v: self.cset(("app", "intro"), bool(v))))
        sw = row(ar, "Accent colour", None,
                 lambda p: tk.Frame(p, bg=T["card"]))
        for col in ACCENTS:
            cv = tk.Canvas(sw, width=sc(26), height=sc(26), bg=T["card"],
                           highlightthickness=0, cursor="hand2")
            cv.create_oval(2, 2, sc(24), sc(24), fill=col,
                           outline=T["text"] if col == ap["accent"] else T["card"],
                           width=sc(2))
            cv.pack(side="left", padx=sc(3))
            cv.bind("<Button-1>", lambda e, c=col: self.set_accent(c))
        tk.Frame(ar, bg=T["card"], height=sc(8)).pack()

        hk = card(wrap, "Hotkeys", "Click a key to change it. They work while the game has focus.")
        hk.pack(fill="x", pady=sc(14))
        keys = [(k, k) for k in eng.KEY_VK]
        hot = self.cfg.data["hotkeys"]
        for act, label in (("preset", "Next look"), ("snap", "Save a debug picture"),
                           ("toggle", "Crosshair on / off"), ("recenter", "Recenter"),
                           ("quit", "Quit the overlay")):
            row(hk, label, None, lambda p, a=act: Cycle(
                p, keys, hot[a], lambda v, a=a: self.set_hotkey(a, v), w=110,
                skip=lambda v, a=a: any(v == hot[o] for o in hot if o != a)))
        tk.Frame(hk, bg=T["card"], height=sc(8)).pack()

        b = card(wrap, "Game")
        b.pack(fill="x", pady=sc(14))
        row(b, "Only work when Fortnite is the active window",
            "Hides the crosshair and stops searching when you click away.",
            lambda p: Toggle(p, g["only_when_focused"],
                             lambda v: self.cset(("game", "only_when_focused"), v)))
        row(b, "Start with Fortnite",
            "This app starts the overlay when the game opens and stops it when it closes.",
            lambda p: Toggle(p, g["autostart_with_game"],
                             lambda v: self.cset(("game", "autostart_with_game"), v)))
        self.win_toggle = row(
            b, "Start this app with Windows", "Adds a shortcut to your Startup folder.",
            lambda p: Toggle(p, self.startup_on(), self.set_startup))
        row(b, "Keep an icon in the tray",
            "The X button hides the window instead of quitting. Right-click the "
            "icon to open, start / stop, change look, or quit.",
            lambda p: Toggle(p, self.cfg.data["app"]["tray"], self.set_tray))
        row(b, "Mini status panel", "A tiny always-on-top box with fps and status. "
            "Drag it; double-click to close. Also in the Ctrl+K menu.",
            lambda p: Toggle(p, self.cfg.data["app"]["mini"], lambda v: self.toggle_mini(bool(v))))
        row(b, "New look every day", "Picks a different look each day when the app opens.",
            lambda p: Toggle(p, self.cfg.data["app"]["daily_look"],
                             lambda v: self.cset(("app", "daily_look"), bool(v))))
        row(b, "Smaller window", "A compact window size. Restart the app to apply.",
            lambda p: Toggle(p, self.cfg.data["app"]["compact"],
                             lambda v: self.cset(("app", "compact"), bool(v))))
        row(b, "Larger text", "Bigger letters everywhere. Restart the app to apply.",
            lambda p: Toggle(p, self.cfg.data["app"]["large_text"],
                             lambda v: self.cset(("app", "large_text"), bool(v))))
        row(b, "High contrast", "Brighter text and stronger lines. Restart the app to apply.",
            lambda p: Toggle(p, self.cfg.data["app"]["high_contrast"],
                             lambda v: self.cset(("app", "high_contrast"), bool(v))))
        row(b, "Desktop shortcut", "Puts a Reticle Overlay icon on your desktop.",
            lambda p: Button(p, "Create", self.desktop_shortcut, kind="ghost", h=34))
        tk.Frame(b, bg=T["card"], height=sc(8)).pack()

        c = card(wrap, "Updates",
                 "The app asks api.github.com for the newest release at launch and then every few "
                 "hours while it is open (no personal data is sent). It only works while the app is "
                 "open. By default it asks before it updates anything.")
        c.pack(fill="x")
        u = self.cfg.data["updates"]
        rr = tk.Frame(c, bg=T["card"])
        rr.pack(fill="x", padx=sc(18), pady=(sc(8), sc(4)))
        tk.Label(rr, text="Repository", bg=T["card"], fg=T["muted"],
                 font=F(12)).pack(side="left")
        self.repo = tk.Entry(rr, width=28, bg=T["card2"], fg=T["text"],
                             insertbackground=T["text"], relief="flat",
                             font=F(13), highlightthickness=1,
                             highlightbackground=T["line"],
                             highlightcolor=T["accent"])
        self.repo.insert(0, u["repo"])
        self.repo.pack(side="left", padx=sc(10), ipady=sc(4))
        self.repo.bind("<FocusOut>", lambda e: self.cset(("updates", "repo"), self.repo.get().strip()))
        self.repo.bind("<Return>", lambda e: self.cset(("updates", "repo"), self.repo.get().strip()))
        Button(rr, "Check now", self.do_update_check, kind="ghost", h=34).pack(side="left")
        self.upd_lbl = tk.Label(c, text=f"You have v{VERSION}.", bg=T["card"],
                                fg=T["muted"], font=F(12), justify="left")
        self.upd_lbl.pack(anchor="w", padx=sc(18), pady=(sc(2), sc(4)))
        self.rb_btn = Button(c, "Go back to the previous version", self.rollback,
                             kind="ghost", h=32, size=12)
        if list_backups():
            self.rb_btn.pack(anchor="w", padx=sc(18), pady=(0, sc(6)))
        self.upd_btn = Button(c, "Open release page", self.open_release, kind="ghost", h=32, size=12)
        row(c, "Check while the app is open", "How often the app looks again after it has started.",
            lambda p: Cycle(p, [(0, "Launch only"), (1, "Every hour"), (6, "Every 6 hours"),
                                (24, "Every day")], u["check_hours"],
                            lambda v: self.cset(("updates", "check_hours"), int(v)), w=150))
        row(c, "Install updates automatically", "Downloads and installs by itself when the "
            "overlay is not running, then asks if you want to restart. You can always go back to "
            "the previous version below.",
            lambda p: Toggle(p, u["auto_install"], lambda v: self.cset(("updates", "auto_install"), bool(v))))
        self.bg_row = row(c, "Update when the app is closed", "Creates a Windows scheduled task "
            "that runs updater.py once a day at 12:00 (a few seconds, talks only to "
            "api.github.com). It installs a new version only if neither the app nor the "
            "overlay is open. Turn the switch off to remove the task.",
            lambda p: Toggle(p, u["background"] and self.bg_task_exists(),
                             lambda v: self.after(50, lambda: self.set_background(bool(v)))))
        self.remind_toggle = row(c, "Remind me about updates on launch", None,
            lambda p: Toggle(p, u["remind"],
                             lambda v: self.cset(("updates", "remind"), v)))
        tk.Frame(c, bg=T["card"], height=sc(8)).pack()

        e = card(wrap, "About")
        e.pack(fill="x", pady=sc(14))
        tk.Label(e, text=f"Reticle Overlay {VERSION}\nFolder: {APP_DIR}\n"
                         "Windows, windowed or borderless mode only. Not for ranked "
                         "or tournaments. Nothing leaves this PC.",
                 bg=T["card"], fg=T["muted"], font=F(12), justify="left",
                 wraplength=sc(680)).pack(anchor="w", padx=sc(18), pady=(sc(6), sc(10)))
        er = tk.Frame(e, bg=T["card"])
        er.pack(anchor="w", padx=sc(18), pady=(0, sc(16)))
        Button(er, "Reset all settings", self.reset_settings, kind="danger", h=34).pack(side="left")
        Button(er, "Open app folder", lambda: os.startfile(APP_DIR), kind="ghost",
               h=34).pack(side="left", padx=sc(10))
        Button(er, "Report a bug", self.report_bug, kind="ghost", h=34).pack(
            side="left")

    def build_community(self, parent):
        wrap = self.pad(parent)
        heading(wrap, "Community", "Your GitHub account, sharing looks, and "
                "helping the project.").pack(anchor="w", pady=(0, sc(16)))
        a = card(wrap, "Your account")
        a.pack(fill="x")
        r = tk.Frame(a, bg=T["card"])
        r.pack(fill="x", padx=sc(18), pady=(sc(10), sc(6)))
        av = tk.Canvas(r, width=sc(64), height=sc(64), bg=T["card"], highlightthickness=0)
        av.pack(side="left")
        av.create_oval(2, 2, sc(62), sc(62), fill=T["accent_d"], outline=T["accent"], width=sc(2))
        av.create_text(sc(32), sc(32), text=(self.account or "?")[0].upper(),
                       fill=T["text"], font=F(26, True))
        mid = tk.Frame(r, bg=T["card"])
        mid.pack(side="left", padx=sc(16))
        tk.Label(mid, text=self.account or "Not signed in", bg=T["card"], fg=T["text"],
                 font=F(20, True)).pack(anchor="w")
        tk.Label(mid, text=("Signed in with GitHub." if self.account else
                            "Optional. Sign in to put your name in the app and tie "
                            "contributions to you."),
                 bg=T["card"], fg=T["muted"], font=F(12), wraplength=sc(420),
                 justify="left").pack(anchor="w")
        if self.account:
            Button(r, "Sign out", self.sign_out, kind="ghost", h=36).pack(side="right")
        else:
            Button(r, "Sign in with GitHub", self.sign_in_dialog, h=40).pack(side="right")
        tk.Label(a, text="The app works fully without signing in. Sign-in only reads your "
                         "public name. Syncing your looks between PCs is planned.",
                 bg=T["card"], fg=T["muted"], font=F(11), wraplength=sc(640),
                 justify="left").pack(anchor="w", padx=sc(18), pady=(sc(4), sc(14)))

        b = card(wrap, "Share looks with friends",
                 "A look code is a short line of text. Send it in a message; your friend pastes it.")
        b.pack(fill="x", pady=sc(14))
        self.code_var = tk.StringVar(value=self.look_code())
        e = tk.Entry(b, textvariable=self.code_var, state="readonly", bg=T["card2"],
                     fg=T["text"], relief="flat", font=("Consolas", -sc(12)),
                     readonlybackground=T["card2"], highlightthickness=1,
                     highlightbackground=T["line"])
        e.pack(fill="x", padx=sc(18), pady=(sc(8), sc(8)), ipady=sc(6))
        br = tk.Frame(b, bg=T["card"])
        br.pack(fill="x", padx=sc(18), pady=(0, sc(16)))
        Button(br, "Copy my current look", self.export_look, h=36).pack(side="left")
        Button(br, "Paste a friend's code", self.import_look, kind="ghost", h=36).pack(
            side="left", padx=sc(8))

        self.build_gallery(wrap)
        self.build_friends(wrap)

        c = card(wrap, "Help the project")
        c.pack(fill="x")
        row(c, "Contribute reticle shots", "Send pictures with your Tweak Zone and "
            "sensitivity (public on GitHub, reviewed by the owner).",
            lambda p: Button(p, "Open", self.contribute_dialog, kind="ghost", h=34))
        row(c, "Report a bug", "Opens a prefilled GitHub issue in your browser.",
            lambda p: Button(p, "Report", self.report_bug, kind="ghost", h=34))
        row(c, "Project page", "Releases, notes and source on GitHub.",
            lambda p: Button(p, "Open", lambda: webbrowser.open(
                "https://github.com/" + (self.cfg.data["updates"]["repo"] or eng.DEFAULT_REPO)),
                kind="ghost", h=34))
        tk.Frame(c, bg=T["card"], height=sc(8)).pack()

    def gallery(self):
        try:
            with open(os.path.join(APP_DIR, "looks", "gallery.json"), encoding="utf-8") as f:
                out = []
                for it in json.load(f)[:60]:
                    out.append((str(it["name"])[:24], str(it.get("by", ""))[:24],
                                eng.sanitize_style(dict(it["style"]))))
                return out
        except Exception:
            return []

    def build_gallery(self, wrap):
        g = self.gallery()
        c = card(wrap, "Gallery", "Looks from the project. Click one to use it. "
                 "Add yours in looks/gallery.json and open a pull request.")
        c.pack(fill="x", pady=(0, sc(14)))
        if not g:
            tk.Label(c, text="No gallery file found.", bg=T["card"], fg=T["muted"],
                     font=F(12)).pack(anchor="w", padx=sc(18), pady=sc(10))
            return
        wk = g[int(time.strftime("%V")) % len(g)]
        tk.Label(c, text=f"Look of the week: {wk[0]}", bg=T["card"], fg=T["accent"],
                 font=F(13, True)).pack(anchor="w", padx=sc(18), pady=(sc(6), 0))
        grid = tk.Frame(c, bg=T["card"])
        grid.pack(anchor="w", padx=sc(14), pady=(sc(6), sc(14)))

        def use(name):
            for n, _b, st in g:
                if n == name:
                    self.undo_t = 0
                    self.push_undo()
                    self.cfg.data["style"] = dict(st)
                    self.cfg.data["preset"] = self.matching_preset() or "Custom"
                    self._save()
                    self.refresh_crosshair()
                    self.snack("Using: " + n)
        for i, (n, _b, st) in enumerate(g):
            PresetCard(grid, n, st, n == wk[0], use, w=96, h=78).grid(
                row=i // 6, column=i % 6, padx=sc(4), pady=sc(4))

    def build_friends(self, wrap):
        c = card(wrap, "Friends' looks", "Save the look codes friends send you. "
                 "Copy their code, type their name, press Save.")
        c.pack(fill="x", pady=(0, sc(14)))
        r = tk.Frame(c, bg=T["card"])
        r.pack(fill="x", padx=sc(18), pady=(sc(8), sc(6)))
        nv = tk.StringVar()
        tk.Entry(r, textvariable=nv, width=16, bg=T["card2"], fg=T["text"], relief="flat",
                 insertbackground=T["text"], font=F(13)).pack(side="left", ipady=sc(5))

        def add():
            name = nv.get().strip()[:24]
            try:
                code = self.clipboard_get().strip()
                eng.sanitize_style(json.loads(base64.urlsafe_b64decode(code[4:]).decode()))
                assert code.startswith("RL1:")
            except Exception:
                self.snack("Copy a look code first (starts with RL1:)")
                return
            if not name:
                self.snack("Type your friend's name first")
                return
            self.cfg.data["friends"][name] = code
            self._save()
            self.rebuild_page("community")
        Button(r, "Save code from clipboard", add, kind="ghost", h=34).pack(side="left", padx=sc(8))
        for name, code in self.cfg.data["friends"].items():
            fr = tk.Frame(c, bg=T["card"])
            fr.pack(fill="x", padx=sc(18), pady=sc(2))
            tk.Label(fr, text=name, bg=T["card"], fg=T["text"], font=F(13, True)).pack(side="left")

            def use(code=code, name=name):
                st = eng.sanitize_style(json.loads(base64.urlsafe_b64decode(code[4:]).decode()))
                self.undo_t = 0
                self.push_undo()
                self.cfg.data["style"] = st
                self.cfg.data["preset"] = self.matching_preset() or "Custom"
                self._save()
                self.refresh_crosshair()
                self.snack(f"Using {name}'s look")

            def rm(name=name):
                self.cfg.data["friends"].pop(name, None)
                self._save()
                self.rebuild_page("community")
            Button(fr, "Remove", rm, kind="ghost", h=30).pack(side="right")
            Button(fr, "Use", use, h=30).pack(side="right", padx=sc(6))
        tk.Frame(c, bg=T["card"], height=sc(12)).pack()

    def rebuild_page(self, name):
        if name in self.pages:
            self.pages[name].destroy()
            del self.pages[name]
        cur, self.page_name = self.page_name, None
        self.show_page(cur, animate=False)

    def look_code(self):
        raw = json.dumps(self.cfg.data["style"], separators=(",", ":"))
        return "RL1:" + base64.urlsafe_b64encode(raw.encode()).decode()

    def sign_out(self):
        contribute.forget_token()
        self.set_account(None)
        self.snack("Signed out")

    def sign_in_dialog(self):
        cid = contribute.client_id(self.cfg.data.get("contribute", {}).get("client_id", "")
                                   if isinstance(self.cfg.data.get("contribute"), dict) else "")
        d = self._dialog("Sign in with GitHub", 520)
        body = tk.Frame(d, bg=T["card"])
        body.pack(fill="both", expand=True, padx=sc(26), pady=sc(22))
        st = {"stop": False}
        d.protocol("WM_DELETE_WINDOW", lambda: (st.update(stop=True), d.destroy()))

        def text(msg, title=None, col=None):
            for w in body.winfo_children():
                w.destroy()
            if title:
                tk.Label(body, text=title, bg=T["card"], fg=T["text"],
                         font=F(19, True)).pack(anchor="w", pady=(0, sc(8)))
            tk.Label(body, text=msg, bg=T["card"], fg=col or T["muted"], font=F(13),
                     wraplength=sc(470), justify="left").pack(anchor="w", pady=(0, sc(8)))

        def work():
            try:
                flow = contribute.start_device_flow(cid)
            except Exception as exc:
                msg = err_text(exc)
                self.after(0, lambda msg=msg: text(msg, "Could not start", T["bad"]))
                return
            self.after(0, lambda: show(flow))
            t_end = time.time() + int(flow.get("expires_in", 600))
            wait = int(flow.get("interval", 5))
            while not st["stop"] and time.time() < t_end:
                time.sleep(wait)
                try:
                    tok, err = contribute.poll_device_flow(cid, flow["device_code"])
                    if tok:
                        login = contribute.whoami(tok)
                        contribute.save_token(tok, login)
                        self.after(0, lambda: done(login))
                        return
                except Exception as exc:
                    msg = err_text(exc)
                    self.after(0, lambda msg=msg: text(msg, "Could not finish", T["bad"]))
                    return
                if err == "slow_down":
                    wait += 5
                elif err and err != "authorization_pending":
                    self.after(0, lambda: text("Sign-in was cancelled or ran out of time.",
                                               "Not signed in", T["bad"]))
                    return

        def show(flow):
            if not d.winfo_exists():
                return
            text("Open the page, type this code, and press Authorize.", "Sign in with GitHub")
            tk.Label(body, text=flow["user_code"], bg=T["card2"], fg=T["accent"],
                     font=("Consolas", -sc(30), "bold"), padx=sc(20), pady=sc(10)
                     ).pack(anchor="w", pady=sc(6))
            Button(body, "Open github.com/login/device",
                   lambda: webbrowser.open(flow["verification_uri"]), h=38).pack(anchor="w", pady=sc(6))
            tk.Label(body, text="Waiting for you to finish in the browser...", bg=T["card"],
                     fg=T["muted"], font=F(12)).pack(anchor="w")

        def done(login):
            if d.winfo_exists():
                d.destroy()
            self.set_account(login)
            self.snack(f"Signed in as {login}", 3000)

        if not cid:
            text("Sign-in is not set up in this copy.", "Sign in", T["warn"])
        else:
            text("Contacting GitHub...", "Sign in with GitHub")
            threading.Thread(target=work, daemon=True).start()
        self._show_dialog(d)

    # ---- CONTROLLER
    def pad_info(self):
        """(kind, text) for the controller that is plugged in."""
        pad = eng.Stick()
        self.padobj = pad
        if pad.kind == "xinput":
            return "xinput", (f"Xbox-type controller (XInput pad {pad.slot + 1}). "
                              "Fire is read from RT.")
        if pad.kind == "joystick":
            return "joystick", (f'PlayStation-type controller "{pad.name}" (through Windows). '
                                "Fire is read from R2 unless you taught another button.")
        return "none", "No controller found. Plug one in, then press Rescan."

    def explain_fire(self):
        kind, text = self.pad_info()
        d = self._dialog("Grow when you fire", 520)
        tk.Label(d, text="Grow when you fire", bg=T["card"], fg=T["text"],
                 font=F(19, True)).pack(anchor="w", padx=sc(24), pady=(sc(22), sc(8)))
        msg = (f"{text}\n\nThe mouse's left button also counts. This is the same trigger "
               "you shoot with: the app only watches it, it does not change your game "
               "controls and sends nothing.\n\nOn a Playstation pad Windows may name the "
               "buttons differently. Press 'Test it' and pull your trigger to check it "
               "lights up. If it doesn't, use 'Learn my fire button'.")
        tk.Label(d, text=msg, bg=T["card"], fg=T["muted"], font=F(13), justify="left",
                 wraplength=sc(480)).pack(anchor="w", padx=sc(24))
        bar = tk.Frame(d, bg=T["card"])
        bar.pack(anchor="e", padx=sc(24), pady=sc(20))
        Button(bar, "Test it", lambda: (d.destroy(), self.show_page("controller")),
               kind="ghost", h=38).pack(side="left", padx=(0, sc(8)))
        Button(bar, "OK", d.destroy, h=38).pack(side="left")
        self._show_dialog(d)

    def set_pulse(self, v):
        self.style_set(pulse=bool(v))
        if v:
            self.explain_fire()

    def build_controller(self, parent):
        wrap = self.pad(parent)
        heading(wrap, "Controller", "See what your pad sends, set the fire button, "
                "teach the stick.").pack(anchor="w", pady=(0, sc(16)))
        a = card(wrap, "Button checker", "Move the sticks and press buttons. If it moves here, "
                 "the app can see it.")
        a.pack(fill="x")
        self.pad_lbl = tk.Label(a, text="", bg=T["card"], fg=T["accent"], font=F(13, True),
                                justify="left", wraplength=sc(640))
        self.pad_lbl.pack(anchor="w", padx=sc(18), pady=(sc(8), sc(4)))
        self.pad_cv = tk.Canvas(a, width=sc(660), height=sc(150), bg=T["card2"],
                                highlightthickness=0)
        self.pad_cv.pack(padx=sc(18), pady=(sc(4), sc(8)))
        self.pad_btns = tk.Label(a, text="", bg=T["card"], fg=T["muted"], font=F(12),
                                 justify="left", wraplength=sc(640))
        self.pad_btns.pack(anchor="w", padx=sc(18))
        br = tk.Frame(a, bg=T["card"])
        br.pack(fill="x", padx=sc(18), pady=(sc(8), sc(16)))
        Button(br, "Rescan", self.pad_rescan, kind="ghost", h=34).pack(side="left")
        Button(br, "Rumble test", self.rumble_test, kind="ghost", h=34).pack(side="left", padx=sc(8))
        Button(br, "Dead zone test (3 s)", self.deadzone_test, kind="ghost", h=34).pack(side="left")
        self.pad_rescan(first=True)
        self.after(60, self.pad_loop)

        f = card(wrap, "Fire button", "Used by 'Grow when you fire'. Xbox pads use RT. PlayStation "
                 "pads use R2. The left mouse button always counts.")
        f.pack(fill="x", pady=sc(14))
        self.fire_lbl = tk.Label(f, text="", bg=T["card"], fg=T["muted"], font=F(12),
                                 justify="left", wraplength=sc(640))
        self.fire_lbl.pack(anchor="w", padx=sc(18), pady=(sc(6), sc(2)))
        row(f, "Grow when you fire", "Crosshair opens a little while you hold the fire button.",
            lambda p: Toggle(p, self.cfg.data["style"]["pulse"], self.set_pulse))
        fr = tk.Frame(f, bg=T["card"])
        fr.pack(fill="x", padx=sc(18), pady=(sc(8), sc(16)))
        Button(fr, "Learn my fire button", self.learn_fire_dialog, kind="ghost", h=36).pack(side="left")
        Button(fr, "Reset to RT / R2", self.reset_fire, kind="ghost", h=36).pack(side="left", padx=sc(8))
        self.refresh_fire_label()

        c = card(wrap, "Stick sync",
                 "Teaches the tool the exact reticle offset of your Tweak Zone "
                 "setting. Open a creative match, keep the game reticle visible, "
                 "press Start, then push the right stick slowly in every "
                 "direction, with some full pushes. Takes 15 seconds.")
        c.pack(fill="x")
        t = self.cfg.data["tracking"]
        row(c, "Use controller stick", "Learns how your stick moves the reticle. Needs a restart.",
            lambda p: Toggle(p, t["use_stick"],
                             lambda v: self.cset(("tracking", "use_stick"), v, True)))
        cr = tk.Frame(c, bg=T["card"])
        cr.pack(fill="x", padx=sc(18), pady=(sc(10), sc(16)))
        Button(cr, "Calibrate stick (15 s)", self.run_calibration, h=38).pack(side="left")
        Button(cr, "Clear", self.clear_calibration, kind="ghost", h=38).pack(
            side="left", padx=sc(10))
        self.calib_lbl = tk.Label(cr, text="", bg=T["card"], fg=T["muted"],
                                  font=F(12), justify="left")
        self.calib_lbl.pack(side="left", padx=sc(8))
        self.refresh_calib()

        self.build_gamepad_card(wrap)
        self.build_tweak_card(wrap)

        d = card(wrap, "Shortcut on the pad")
        d.pack(fill="x", pady=sc(14))
        pads = [(k, k if k != "off" else "Off") for k in eng.PAD_COMBOS]
        row(d, "Crosshair on / off", "Hold the buttons together. Works with an Xbox-type pad.",
            lambda p: Cycle(p, pads, self.cfg.data["pad_toggle"],
                            lambda v: self.cset(("pad_toggle",), v), w=150))
        tk.Frame(d, bg=T["card"], height=sc(8)).pack()

    def rumble_test(self):
        if self.padobj.rumble():
            self.snack("Rumble sent")
        else:
            self.snack("Rumble works with Xbox-type pads only")

    def deadzone_test(self):
        """Hands off for 3 s: how far does the right stick drift by itself?"""
        self.dz = {"until": time.time() + 3.0, "max": 0.0}
        self.snack("Let go of the sticks for 3 seconds...", 3200)
        self.after(3300, self.deadzone_done)

    def deadzone_done(self):
        dz = getattr(self, "dz", None)
        if not dz:
            return
        m = dz["max"]
        self.dz = None
        cal = self.cfg.data["calibration"].get("dead", 0)
        msg = f"Your stick drifts up to {m:.2f} at rest. "
        if m < 0.05:
            msg += "That is clean."
        elif m < 0.15:
            msg += "A little drift. A game dead zone of about %.2f hides it." % (m + 0.03)
        else:
            msg += "That is a lot. Your stick may be worn."
        self.snack(msg, 6000)

    def gp_sig(self):
        g = self.cfg.data["game_pad"]
        return (f"hip {g['hip_x']}/{g['hip_y']} ads {g['ads_x']}/{g['ads_y']} "
                f"{g['curve'][:3]} dz{g['deadzone']} ts{g['tweak_sens']:g}")

    def build_gamepad_card(self, wrap):
        g = self.cfg.data["game_pad"]
        c = card(wrap, "My in-game controller settings",
                 "Copy these from Fortnite's controller settings (1 to 100 %). They tell the app "
                 "how your stick behaves, so the Tweak Zone helper compares like with like.")
        c.pack(fill="x", pady=(sc(14), 0))
        self.gp_vars = {}

        def entry(parent, key, width=5):
            v = tk.StringVar(value=str(g[key]))
            self.gp_vars[key] = v
            tk.Entry(parent, textvariable=v, width=width, bg=T["card2"], fg=T["text"], relief="flat",
                     insertbackground=T["text"], font=F(13), highlightthickness=1,
                     highlightbackground=T["line"], highlightcolor=T["accent"]).pack(
                side="left", padx=(sc(6), sc(14)), ipady=sc(4))

        def line(label, pairs):
            r = tk.Frame(c, bg=T["card"])
            r.pack(fill="x", padx=sc(18), pady=(sc(8), 0))
            tk.Label(r, text=label, bg=T["card"], fg=T["text"], font=F(13, True), width=24,
                     anchor="w").pack(side="left")
            for lab, key in pairs:
                tk.Label(r, text=lab, bg=T["card"], fg=T["muted"], font=F(12)).pack(side="left")
                entry(r, key)
        line("Hipfire sensitivity %", [("Horizontal", "hip_x"), ("Vertical", "hip_y")])
        line("Aim (ADS) sensitivity %", [("Horizontal", "ads_x"), ("Vertical", "ads_y")])
        line("Tweak Zone %", [("", "tweak")])
        line("Tweak Sensitivity (0.1 to 10)", [("", "tweak_sens")])
        line("Dead zone % (in game)", [("", "deadzone")])
        r = tk.Frame(c, bg=T["card"])
        r.pack(fill="x", padx=sc(18), pady=(sc(10), 0))
        tk.Label(r, text="Aim curve", bg=T["card"], fg=T["text"], font=F(13, True), width=24,
                 anchor="w").pack(side="left")
        self.gp_curve = g["curve"]

        def set_curve(v):
            self.gp_curve = v
        Segmented(r, [("linear", "Linear"), ("exponential", "Exponential")], g["curve"],
                  set_curve, h=32).pack(side="left")
        row(c, "Use these in the stick fit", "Experimental. Lets the tool take your dead zone and "
            "curve into account when it learns how the stick moves the reticle. Calibrate again "
            "after changing it.",
            lambda p: Toggle(p, g["use_in_fit"], self.gp_use_toggle))
        br = tk.Frame(c, bg=T["card"])
        br.pack(fill="x", padx=sc(18), pady=(sc(8), sc(16)))
        Button(br, "Save my settings", self.save_gamepad, h=36).pack(side="left")

    def gp_use_toggle(self, v):
        self.cfg.data["game_pad"]["use_in_fit"] = bool(v)
        self._save()
        self.snack("Calibrate the stick again for best results" if v else "Stick fit uses the plain stick")

    def save_gamepad(self):
        g = dict(self.cfg.data["game_pad"])
        try:
            for k in ("hip_x", "hip_y", "ads_x", "ads_y"):
                v = int(float(self.gp_vars[k].get().replace(",", ".")))
                if not 1 <= v <= 100:
                    raise ValueError(f"{k.replace('_', ' ')} must be 1 to 100")
                g[k] = v
            tz = float(self.gp_vars["tweak"].get().replace(",", "."))
            if not 0 <= tz <= 100:
                raise ValueError("Tweak Zone must be 0 to 100")
            g["tweak"] = tz
            ts = float(self.gp_vars["tweak_sens"].get().replace(",", "."))
            if not 0.1 <= ts <= 10:
                raise ValueError("Tweak Sensitivity must be 0.1 to 10")
            g["tweak_sens"] = round(ts, 2)
            dz = int(float(self.gp_vars["deadzone"].get().replace(",", ".")))
            if not 0 <= dz <= 50:
                raise ValueError("Dead zone must be 0 to 50")
            g["deadzone"] = dz
        except ValueError as exc:
            self.snack(str(exc) if "must" in str(exc) else "Type numbers only", 4000)
            return
        g["curve"] = self.gp_curve
        self.cfg.data["game_pad"] = g
        self._save()
        if hasattr(self, "tz_var"):
            self.tz_var.set(f"{g['tweak']:g}")
        self.snack("Saved")

    def build_tweak_card(self, wrap):
        c = card(wrap, "Tweak Zone helper", "Tell the app which Tweak Zone % you play, calibrate, "
                 "then save. With two or more saved points it can estimate the % you need for "
                 "a reticle reach you like. An estimate, not a promise.")
        c.pack(fill="x", pady=(sc(14), 0))
        r = tk.Frame(c, bg=T["card"])
        r.pack(fill="x", padx=sc(18), pady=(sc(8), sc(4)))
        tk.Label(r, text="My Tweak Zone %", bg=T["card"], fg=T["muted"], font=F(12)).pack(side="left")
        self.tz_var = tk.StringVar(value=f"{self.cfg.data['game_pad']['tweak']:g}")
        tk.Entry(r, textvariable=self.tz_var, width=6, bg=T["card2"], fg=T["text"], relief="flat",
                 insertbackground=T["text"], font=F(13)).pack(side="left", padx=sc(8), ipady=sc(4))
        Button(r, "Save with my calibration", self.save_tweak, kind="ghost", h=34).pack(side="left")
        r2 = tk.Frame(c, bg=T["card"])
        r2.pack(fill="x", padx=sc(18), pady=(sc(4), sc(4)))
        tk.Label(r2, text="I want a reach of (px)", bg=T["card"], fg=T["muted"], font=F(12)).pack(side="left")
        self.reach_var = tk.StringVar(value="120")
        tk.Entry(r2, textvariable=self.reach_var, width=6, bg=T["card2"], fg=T["text"], relief="flat",
                 insertbackground=T["text"], font=F(13)).pack(side="left", padx=sc(8), ipady=sc(4))
        Button(r2, "Estimate", self.estimate_tweak, kind="ghost", h=34).pack(side="left")
        self.tz_lbl = tk.Label(c, text="", bg=T["card"], fg=T["accent"], font=F(12, True),
                               justify="left", wraplength=sc(620))
        self.tz_lbl.pack(anchor="w", padx=sc(18), pady=(sc(4), sc(2)))
        self.tz_cv = tk.Canvas(c, width=sc(620), height=sc(130), bg=T["card2"], highlightthickness=0)
        self.tz_cv.pack(padx=sc(18), pady=(sc(4), sc(16)), anchor="w")
        self.draw_tweak()

    def tweak_gain(self):
        cal = self.cfg.data["calibration"]
        if not cal.get("gain_x"):
            return None
        return (abs(cal["gain_x"]) + abs(cal["gain_y"])) / 2.0

    def save_tweak(self):
        try:
            tz = float(self.tz_var.get().replace(",", "."))
            assert 0 < tz <= 100
        except Exception:
            self.snack("Type your Tweak Zone as a number, like 7.5")
            return
        g = self.tweak_gain()
        if g is None:
            self.snack("Calibrate the stick first (Stick sync card above)")
            return
        h = [x for x in self.cfg.data["tweak_history"] if abs(x["tz"] - tz) > 1e-6]
        h.append({"tz": tz, "gain": round(g, 1), "date": time.strftime("%Y-%m-%d %H:%M"),
                  "sig": self.gp_sig()})
        self.cfg.data["tweak_history"] = h[-20:]
        self._save()
        self.draw_tweak()
        self.snack("Saved")

    def estimate_tweak(self):
        allh = self.cfg.data["tweak_history"]
        h = [x for x in allh if x.get("sig", "") == self.gp_sig()]
        try:
            want = float(self.reach_var.get().replace(",", "."))
        except ValueError:
            self.snack("Type the reach in pixels, like 120")
            return
        if not h:
            self.snack("No saved point matches your current game settings. Save one first." if allh
                       else "Save at least one point first", 4000)
            return
        k = sum(x["gain"] / x["tz"] for x in h) / len(h)      # px per %
        self.tz_lbl.config(text=f"For a reach of {want:.0f} px try about "
                                f"{want / k:.1f} % Tweak Zone (assumes reach grows evenly with the %).")

    def draw_tweak(self):
        cv = self.tz_cv
        h = sorted([x for x in self.cfg.data["tweak_history"] if x.get("sig", "") == self.gp_sig()],
                   key=lambda x: x["tz"])
        cv.delete("all")
        W, H = sc(620), sc(130)
        if not h:
            cv.create_text(W / 2, H / 2, text="Points saved with your current game settings show up here",
                           fill=T["muted"], font=F(12))
            self.tz_lbl.config(text="")
            return
        xs, ys = [x["tz"] for x in h], [x["gain"] for x in h]
        x1, y1 = max(xs) * 1.15, max(ys) * 1.15
        pts = [(sc(40) + (W - sc(60)) * a / x1, H - sc(24) - (H - sc(40)) * b / y1) for a, b in zip(xs, ys)]
        cv.create_line(sc(40), H - sc(24), W - sc(10), H - sc(24), fill=T["line"])
        cv.create_line(sc(40), sc(10), sc(40), H - sc(24), fill=T["line"])
        cv.create_text(sc(40), H - sc(10), text="Tweak Zone %", fill=T["muted"], font=F(10), anchor="w")
        cv.create_text(sc(6), sc(10), text="px", fill=T["muted"], font=F(10), anchor="w")
        if len(pts) > 1:
            cv.create_line(*[c for p in pts for c in p], fill=T["accent_d"], width=sc(2))
        for (px, py), a, b in zip(pts, xs, ys):
            cv.create_oval(px - sc(4), py - sc(4), px + sc(4), py + sc(4), fill=T["accent"], outline="")
            cv.create_text(px, py - sc(12), text=f"{a:g}% / {b:.0f}px", fill=T["text"], font=F(10))
        if len(h) >= 2:
            ratios = [x["gain"] / x["tz"] for x in h]
            spread = (max(ratios) - min(ratios)) / (sum(ratios) / len(ratios)) * 100
            self.tz_lbl.config(text="Your points are %s (spread %.0f %%)." % (
                "very even, so the estimate is reliable" if spread < 15 else
                "uneven, so treat the estimate loosely", spread))

    def pad_rescan(self, first=False):
        kind, text = self.pad_info()
        self.pad_kind = kind
        self.pad_lbl.config(text=text, fg=T["accent"] if kind != "none" else T["warn"])
        if not first:
            self.snack("Rescanned")

    def fire_pressed(self, raw):
        if raw["kind"] == "xinput":
            return raw["rt"] > 120
        fire = eng.fire_for(self.cfg, self.padobj)
        if fire["joy_axis"]:
            v = raw["axes"].get(fire["joy_axis"], fire["axis_rest"])
            return (v - fire["axis_rest"]) * fire["axis_dir"] > 20000
        return fire["joy_button"] >= 0 and bool(raw["buttons"] & (1 << fire["joy_button"]))

    def pad_loop(self):
        cv = getattr(self, "pad_cv", None)
        try:
            if cv is None or not cv.winfo_exists():
                return
            if cv.winfo_ismapped():
                self.paint_pad(cv)
        except tk.TclError:
            return
        self.after(50, self.pad_loop)

    def paint_pad(self, cv):
        raw = self.padobj.raw()
        cv.delete("all")
        W, H = sc(660), sc(150)
        R = sc(52)
        if raw["kind"] == "xinput":
            sticks = ((sc(110), raw["lx"], raw["ly"], "Left stick"),
                      (sc(260), raw["rx"], raw["ry"], "Right stick"))
        elif raw["kind"] == "joystick":
            ax = raw["axes"]
            nz = lambda v: (v - 32767.5) / 32767.5          # noqa: E731
            sticks = ((sc(110), nz(ax.get("dwXpos", 32767)), -nz(ax.get("dwYpos", 32767)), "Left stick"),
                      (sc(260), nz(ax.get(self.padobj.axes[0], 32767)),
                       -nz(ax.get(self.padobj.axes[1], 32767)), "Right stick"))
        else:
            cv.create_text(W / 2, H / 2, text="No controller found", fill=T["muted"], font=F(14))
            return
        dzr = self.cfg.data["calibration"].get("dead", 0) or 0
        dz = getattr(self, "dz", None)
        for cx, x, y, lab in sticks:
            cv.create_oval(cx - R, H / 2 - R, cx + R, H / 2 + R, outline=T["line"], width=sc(2))
            if lab == "Right stick":
                self.trail.append((x, y))
                if dz is not None and time.time() < dz["until"]:
                    dz["max"] = max(dz["max"], (x * x + y * y) ** 0.5)
                n = len(self.trail)
                for i, (tx_, ty_) in enumerate(self.trail):
                    cv.create_oval(cx + tx_ * R * 0.75 - 2, H / 2 - ty_ * R * 0.75 - 2,
                                   cx + tx_ * R * 0.75 + 2, H / 2 - ty_ * R * 0.75 + 2,
                                   fill=mix(T["card2"], T["accent"], (i + 1) / n * 0.7), outline="")
                if dzr > 0:
                    rr = R * 0.75 * dzr
                    cv.create_oval(cx - rr, H / 2 - rr, cx + rr, H / 2 + rr, outline=T["warn"], dash=(3, 3))
            cv.create_oval(cx - R / 2, H / 2 - R / 2, cx + R / 2, H / 2 + R / 2, outline=T["line"])
            k = R * 0.75
            cv.create_oval(cx + x * k - sc(9), H / 2 - y * k - sc(9), cx + x * k + sc(9),
                           H / 2 - y * k + sc(9), fill=T["accent"], outline="")
            cv.create_text(cx, H - sc(8), text=lab, fill=T["muted"], font=F(11))
        fire = self.fire_pressed(raw)
        names = ("LT", "RT") if raw["kind"] == "xinput" else ("L2", "R2")
        vals = ((raw["lt"] / 255.0, names[0]), (raw["rt"] / 255.0, names[1])) \
            if raw["kind"] == "xinput" else (
                (1.0 if raw["buttons"] & (1 << 6) else 0.0, names[0]),
                (1.0 if fire else 0.0, names[1]))
        for i, (v, lab) in enumerate(vals):
            x0 = sc(380) + i * sc(70)
            cv.create_rectangle(x0, sc(20), x0 + sc(40), sc(120), outline=T["line"])
            cv.create_rectangle(x0, sc(120) - v * sc(100), x0 + sc(40), sc(120),
                                fill=T["accent"] if (fire and lab == names[1]) or v > 0.5 else T["accent_d"],
                                outline="")
            cv.create_text(x0 + sc(20), sc(8), text=lab, fill=T["text"], font=F(12, True))
        cv.create_text(sc(540), sc(40), text="FIRE", fill=T["muted"], font=F(12, True))
        cv.create_oval(sc(520), sc(55), sc(560), sc(95), fill=T["accent"] if fire else T["card"],
                       outline=T["line"], width=sc(2))
        cv.create_text(sc(540), sc(115), text="pressed" if fire else "released",
                       fill=T["accent"] if fire else T["muted"], font=F(12))
        if raw["kind"] == "xinput":
            btn = [n for bit, n in ((1, "Up"), (2, "Down"), (4, "Left"), (8, "Right"),
                                    (0x10, "Start"), (0x20, "Back"), (0x40, "L3"), (0x80, "R3"),
                                    (0x100, "LB"), (0x200, "RB"), (0x1000, "A"), (0x2000, "B"),
                                    (0x4000, "X"), (0x8000, "Y")) if raw["buttons"] & bit]
        else:
            btn = [f"button {i + 1}" for i in range(32) if raw["buttons"] & (1 << i)]
        self.pad_btns.config(text="Buttons down: " + (", ".join(btn) if btn else "none"))

    def refresh_fire_label(self):
        f = self.cfg.data["fire"]
        if getattr(self, "pad_kind", "none") == "xinput":
            txt = "Xbox pad: fire = RT (nothing to set)."
        elif f["joy_axis"]:
            txt = f"Learned: fire = pad axis {f['joy_axis'][3:5]} ({'+' if f['axis_dir'] > 0 else '-'})."
        elif f["joy_button"] >= 0:
            txt = f"PlayStation pad: fire = R2 (button {f['joy_button'] + 1})."
        else:
            txt = "Fire button is not set."
        self.fire_lbl.config(text=txt)

    def reset_fire(self):
        self.cfg.data["fire"] = dict(eng.DEFAULTS["fire"])
        self.cfg.data["fire_profiles"].pop((self.padobj.name or self.padobj.kind)[:60], None)
        self._save()
        self.refresh_fire_label()
        self.snack("Fire button reset to RT / R2")

    def learn_fire_dialog(self):
        if self.padobj.kind == "none":
            self.snack("No controller found")
            return
        if self.padobj.kind == "xinput":
            self.snack("Xbox pads use RT. Pull RT and watch the checker above.", 3500)
            return
        d = self._dialog("Learn my fire button", 480)
        lbl = tk.Label(d, text="", bg=T["card"], fg=T["text"], font=F(16, True),
                       wraplength=sc(430), justify="left")
        lbl.pack(anchor="w", padx=sc(24), pady=(sc(24), sc(10)))
        sub = tk.Label(d, text="", bg=T["card"], fg=T["muted"], font=F(13))
        sub.pack(anchor="w", padx=sc(24), pady=(0, sc(24)))
        st = {"phase": 0, "rest": None, "held": None, "t0": time.time()}

        def tick():
            if not d.winfo_exists():
                return
            el = time.time() - st["t0"]
            if st["phase"] == 0:
                lbl.config(text="Let go of everything")
                sub.config(text=f"Sampling in {max(0, 2 - el):.0f}...")
                if el >= 2:
                    st["rest"] = self.padobj.raw()
                    st["phase"], st["t0"] = 1, time.time()
                    st["best"] = None
            elif st["phase"] == 1:
                lbl.config(text="Now HOLD your fire trigger")
                sub.config(text=f"Keep holding... {max(0, 3 - el):.0f}")
                r = self.padobj.raw()
                if sum(abs(r["axes"].get(n, 0) - st["rest"]["axes"].get(n, 0))
                       for n in eng.JOY_AXES) >= sum(
                        abs(st["best"]["axes"].get(n, 0) - st["rest"]["axes"].get(n, 0))
                        for n in eng.JOY_AXES) if st["best"] else True:
                    st["best"] = r
                if r["buttons"] & ~st["rest"]["buttons"]:
                    st["best"] = r
                if el >= 3:
                    res = eng.learn_fire(st["rest"], st["best"])
                    if res:
                        self.cfg.data["fire"] = res
                        self.cfg.data["fire_profiles"][
                            (self.padobj.name or self.padobj.kind)[:60]] = dict(res)
                        self._save()
                        lbl.config(text="Got it!")
                        sub.config(text="Your fire button is saved.")
                    else:
                        lbl.config(text="Nothing changed")
                        sub.config(text="I did not see any button or trigger move. Try again.")
                    self.refresh_fire_label()
                    st["phase"] = 2
                    self.after(1600, d.destroy)
                    return
            self.after(60, tick)
        tick()
        self._show_dialog(d)

    def set_theme(self, v):
        self.cset(("app", "theme"), v)
        self._save()
        self.after(250, self.relaunch)

    def set_accent(self, col):
        self.cset(("app", "accent"), col)
        self._save()
        self.after(250, self.relaunch)

    def set_tray(self, v):
        self.cset(("app", "tray"), bool(v))
        self.apply_tray()

    def set_hotkey(self, act, key):
        self.cfg.data["hotkeys"][act] = key
        self._save()
        self.snack(f"{act}: {key}")

    def startup_on(self):
        return os.path.exists(os.path.join(startup_folder(), APP_LNK))

    def set_startup(self, on):
        folder = startup_folder()
        lnk = os.path.join(folder, APP_LNK)
        try:
            if on:
                os.makedirs(folder, exist_ok=True)
                ok = app_shortcut(folder)
                self.snack("Will start with Windows" if ok else "Could not create the shortcut")
                if not ok:
                    self.win_toggle.set(False)
            else:
                if os.path.exists(lnk):
                    os.remove(lnk)
                self.snack("Will not start with Windows")
            self.cset(("app", "start_with_windows"), bool(on))
        except Exception as exc:
            self.snack(f"Failed: {exc}")
            self.win_toggle.set(False)

    def desktop_shortcut(self):
        ok = app_shortcut(desktop_folder())
        self.snack("Desktop shortcut created" if ok else "Could not create the shortcut")

    def do_update_check(self, auto=False):
        repo = self.cfg.data["updates"]["repo"].strip() or eng.DEFAULT_REPO
        if not auto and hasattr(self, "repo") and self.repo.winfo_exists():
            repo = self.repo.get().strip() or eng.DEFAULT_REPO
            self.cset(("updates", "repo"), repo)

        def work():
            res, err = check_updates(repo)
            self.after(0, lambda: self._update_done(res, err, auto))
        threading.Thread(target=work, daemon=True).start()
        if not auto:
            self.snack("Checking for updates...")

    TASK = "ReticleOverlayUpdater"

    def bg_task_exists(self):
        try:
            r = subprocess.run(["schtasks", "/Query", "/TN", self.TASK], capture_output=True,
                               creationflags=NO_WINDOW, timeout=15)
            return r.returncode == 0
        except Exception:
            return False

    def set_background(self, on):
        """Create or remove the daily Windows scheduled task that runs updater.py."""
        try:
            if on:
                cmd = (f'"{python_exe(windowless=True)}" "{os.path.join(APP_DIR, "updater.py")}"')
                r = subprocess.run(["schtasks", "/Create", "/TN", self.TASK, "/SC", "DAILY",
                                    "/ST", "12:00", "/TR", cmd, "/F"], capture_output=True,
                                   text=True, creationflags=NO_WINDOW, timeout=20)
            else:
                r = subprocess.run(["schtasks", "/Delete", "/TN", self.TASK, "/F"],
                                   capture_output=True, text=True, creationflags=NO_WINDOW, timeout=20)
            ok = r.returncode == 0 or (not on and not self.bg_task_exists())
        except Exception as exc:
            ok, r = False, None
            self.snack(f"Could not change the scheduled task: {exc}", 5000)
        if ok:
            self.cset(("updates", "background"), bool(on))
            self.snack("Background updates on: checks once a day at 12:00" if on
                       else "Background updates off", 4000)
        else:
            if r is not None:
                self.snack("Windows refused: " + (r.stderr or r.stdout or "").strip()[:120], 6000)
            self.cfg.data["updates"]["background"] = self.bg_task_exists()
        return ok

    def update_timer(self):
        """While the app is open: look for updates every few hours."""
        u = self.cfg.data["updates"]
        hours = u.get("check_hours", 6)
        if (u["remind"] and hours > 0 and not getattr(self, "upd_busy", False)
                and time.time() - self.last_auto >= hours * 3600):
            self.last_auto = time.time()
            self.do_update_check(auto=True)
        self.after(60000, self.update_timer)

    def auto_install(self, tag, zurl):
        """Download and install in the background, then offer a restart."""
        if getattr(self, "upd_busy", False):
            return
        self.upd_busy = True
        self.snack(f"Installing update {tag} in the background...", 3500)

        def work():
            ok, msg = install_update(zurl)
            self.after(0, lambda: self._auto_installed(tag, ok, msg))
        threading.Thread(target=work, daemon=True).start()

    def _auto_installed(self, tag, ok, msg):
        self.upd_busy = False
        if not ok:
            self.snack("Automatic update failed: " + msg, 6000)
            return
        self.updated_to = tag
        self.update_info = None
        if messagebox.askyesno("Reticle Overlay", f"Updated to {tag}.\n\nRestart the app now to use it?"):
            if self.running():
                self.stop_engine()
            self.relaunch()
            self.after(600, self.on_close)
        else:
            self.snack(f"{tag} is installed. It starts next time you open the app.", 5000)

    def _update_done(self, res, err, auto=False):
        self.update_info = None
        if err:
            msg = err
        else:
            tag, url, zurl = res
            if newer(tag, VERSION):
                msg = f"New version {tag} is available (you have v{VERSION})."
                self.update_info = (tag, url, zurl)
                if tag == getattr(self, "updated_to", None):
                    self.update_info = None
                    return
            else:
                msg = f"You are up to date (v{VERSION}, latest {tag})."
        if hasattr(self, "upd_lbl") and self.upd_lbl.winfo_exists():
            self.upd_lbl.config(text=msg, fg=T["accent"] if self.update_info else T["muted"])
            if self.update_info and not self.upd_btn.winfo_ismapped():
                self.upd_btn.pack(anchor="w", padx=sc(18), pady=(0, sc(8)),
                                  before=self.upd_lbl.master.winfo_children()[-1])
        if self.update_info and auto and self.cfg.data["updates"]["auto_install"] \
                and not self.running():
            self.auto_install(self.update_info[0], self.update_info[2])
        elif self.update_info and auto and self.running():
            # never pop a window over a match: just say it quietly, once
            if getattr(self, "announced", None) != self.update_info[0]:
                self.announced = self.update_info[0]
                self.snack(f"Update {self.update_info[0]} is ready. Install it from Settings > Updates "
                           "when you are done playing.", 6000)
        elif self.update_info:
            self.ask_update()
        elif not auto:
            self.snack(msg)

    def ask_update(self):
        """Dark dialog: Update now / Not now / Don't remind me."""
        if getattr(self, "upd_dlg", None) and self.upd_dlg.winfo_exists():
            return
        tag, url, zurl = self.update_info
        d = self.upd_dlg = tk.Toplevel(self)
        d.title("Update available")
        d.configure(bg=T["card"])
        d.resizable(False, False)
        d.transient(self)
        tk.Label(d, text="Update available", bg=T["card"], fg=T["text"],
                 font=F(18, True)).pack(anchor="w", padx=sc(24), pady=(sc(22), sc(4)))
        tk.Label(d, text=f"Version {tag} is ready. You have v{VERSION}.\n"
                         "Update now? The app will restart.",
                 bg=T["card"], fg=T["muted"], font=F(13), justify="left"
                 ).pack(anchor="w", padx=sc(24), pady=(0, sc(16)))
        self.upd_status = tk.Label(d, text="", bg=T["card"], fg=T["accent"], font=F(12))
        self.upd_status.pack(anchor="w", padx=sc(24))
        bar = tk.Frame(d, bg=T["card"])
        bar.pack(anchor="w", padx=sc(24), pady=(sc(8), sc(22)))
        self.upd_btns = [
            Button(bar, "Update now", self.start_update, h=38),
            Button(bar, "Not now", self.close_update_dlg, kind="ghost", h=38),
            Button(bar, "Don't remind me again", self.never_remind, kind="ghost", h=38)]
        for i, b in enumerate(self.upd_btns):
            b.pack(side="left", padx=(0 if i == 0 else sc(10), 0))
        d.protocol("WM_DELETE_WINDOW", self.close_update_dlg)
        d.update_idletasks()
        x = self.winfo_rootx() + (self.winfo_width() - d.winfo_width()) // 2
        y = self.winfo_rooty() + (self.winfo_height() - d.winfo_height()) // 3
        d.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        try:
            hwnd = ctypes.windll.user32.GetParent(d.winfo_id())
            v = ctypes.c_int(1)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(v), 4)
        except Exception:
            pass
        d.grab_set()
        d.focus_set()

    def close_update_dlg(self):
        if getattr(self, "upd_busy", False):
            return
        if getattr(self, "upd_dlg", None) and self.upd_dlg.winfo_exists():
            self.upd_dlg.destroy()

    def never_remind(self):
        self.cset(("updates", "remind"), False)
        if hasattr(self, "remind_toggle") and self.remind_toggle.winfo_exists():
            self.remind_toggle.set(False)
        self.close_update_dlg()
        self.snack("OK. Turn reminders back on in Settings > Updates.", 3500)

    def start_update(self):
        if getattr(self, "upd_busy", False):
            return
        self.upd_busy = True
        for b in self.upd_btns:
            b.set_enabled(False)
        self.upd_status.config(text="Updating. Please wait...", fg=T["accent"])
        zurl = self.update_info[2]

        def work():
            if self.running():
                self.after(0, self.stop_engine)
                time.sleep(2.0)
            ok, msg = install_update(zurl)
            self.after(0, lambda: self._update_installed(ok, msg))
        threading.Thread(target=work, daemon=True).start()

    # ---- small dialogs: welcome wizard, what's new
    def _dialog(self, title, w=560):
        d = tk.Toplevel(self)
        d.title(title)
        d.configure(bg=T["card"])
        d.resizable(False, False)
        d.transient(self)
        d.minsize(sc(w), 10)
        return d

    def _show_dialog(self, d):
        d.update_idletasks()
        x = self.winfo_rootx() + (self.winfo_width() - d.winfo_width()) // 2
        y = self.winfo_rooty() + (self.winfo_height() - d.winfo_height()) // 4
        d.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        try:
            hwnd = ctypes.windll.user32.GetParent(d.winfo_id())
            v = ctypes.c_int(1 if T["bg"] == DARK["bg"] else 0)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(v), 4)
        except Exception:
            pass
        d.focus_set()

    def changelog_section(self, version):
        try:
            with open(os.path.join(APP_DIR, "CHANGELOG.md"), encoding="utf-8") as f:
                txt = f.read()
        except OSError:
            return ""
        out, on = [], False
        for line in txt.splitlines():
            if line.startswith("## "):
                if on:
                    break
                on = line[3:].strip() == version
                continue
            if on and line.strip():
                line = line.replace("`", "")
                if line.startswith(" ") and out:
                    out[-1] += " " + line.strip()      # wrapped line: join it
                else:
                    out.append(line)
        return "\n".join(out)

    def show_whatsnew(self):
        self.cfg.data["app"]["last_seen"] = VERSION
        self._save()
        body = self.changelog_section(VERSION)
        if not body:
            return
        d = self._dialog("What's new", 520)
        tk.Label(d, text=f"What's new in {VERSION}", bg=T["card"], fg=T["text"],
                 font=F(18, True)).pack(anchor="w", padx=sc(24), pady=(sc(22), sc(8)))
        tk.Label(d, text=body, bg=T["card"], fg=T["muted"], font=F(13), justify="left",
                 wraplength=sc(500)).pack(anchor="w", padx=sc(24))
        Button(d, "Got it", d.destroy, h=38).pack(anchor="e", padx=sc(24), pady=sc(20))
        self._show_dialog(d)

    def show_wizard(self):
        """First-run guide: side panel with progress, animated step changes."""
        d = tk.Toplevel(self)
        d.title("Welcome")
        d.configure(bg=T["card"])
        d.resizable(False, False)
        d.transient(self)
        W, H = sc(780), sc(470)
        d.geometry(f"{W}x{H}")
        steps = [("welcome", "Welcome"), ("look", "Pick a look"),
                 ("pad", "Your controller"), ("stick", "Teach the stick"),
                 ("ready", "Ready")]
        st = {"i": 0, "scene": None, "busy": False}
        left = tk.Canvas(d, width=sc(230), height=H, bg=T["side"], highlightthickness=0)
        left.pack(side="left", fill="y")
        right = tk.Frame(d, bg=T["card"])
        right.pack(side="left", fill="both", expand=True)
        body = tk.Frame(right, bg=T["card"])
        body.place(x=0, y=0, relwidth=1, height=H - sc(78))
        bar = tk.Frame(right, bg=T["card"])
        bar.place(x=sc(30), y=H - sc(66), relwidth=1, width=-sc(60), height=sc(48))
        t0 = time.perf_counter()

        def draw_left():
            if not d.winfo_exists():
                return
            left.delete("all")
            t = time.perf_counter() - t0
            cx, cy, R = sc(115), sc(86), sc(34)
            spin = (t * 40) % 360
            for k in range(4):
                left.create_arc(cx - R, cy - R, cx + R, cy + R, start=spin + k * 90 + 25,
                                extent=40, style="arc", outline=T["accent"], width=sc(3))
            left.create_oval(cx - sc(5), cy - sc(5), cx + sc(5), cy + sc(5),
                             fill=T["text"], outline="")
            left.create_text(cx, sc(150), text="Reticle Overlay", fill=T["text"], font=F(15, True))
            left.create_text(cx, sc(172), text="made by linuxenabled", fill=T["muted"], font=F(10))
            y = sc(220)
            for n, (_k, label) in enumerate(steps):
                on, done = n == st["i"], n < st["i"]
                col = T["accent"] if on else (T["text"] if done else T["muted"])
                left.create_oval(sc(30), y - sc(7), sc(44), y + sc(7),
                                 fill=T["accent"] if (on or done) else T["side"],
                                 outline=T["accent"] if (on or done) else T["line"], width=sc(2))
                if done:
                    left.create_line(sc(33), y, sc(36), y + sc(3), sc(41), y - sc(3),
                                     fill=T["on_accent"], width=sc(2))
                left.create_text(sc(56), y, text=label, anchor="w", fill=col, font=F(13, on))
                if n < len(steps) - 1:
                    left.create_line(sc(37), y + sc(9), sc(37), y + sc(31),
                                     fill=T["accent"] if done else T["line"], width=sc(2))
                y += sc(40)
            d.after(40, draw_left)

        def finish():
            sc_ = st.get("scene")
            if sc_ in self.scenes:
                self.scenes.remove(sc_)
            self.cfg.data["app"]["wizard_done"] = True
            self.cfg.data["app"]["last_seen"] = VERSION
            self._save()
            d.destroy()

        def para(parent, title, txt):
            tk.Label(parent, text=title, bg=T["card"], fg=T["text"],
                     font=F(24, True)).pack(anchor="w", pady=(0, sc(8)))
            tk.Label(parent, text=txt, bg=T["card"], fg=T["muted"], font=F(13),
                     justify="left", wraplength=sc(480)).pack(anchor="w")

        def content(i):
            key = steps[i][0]
            f = tk.Frame(body, bg=T["card"])
            inner = tk.Frame(f, bg=T["card"])
            inner.pack(fill="both", expand=True, padx=sc(30), pady=(sc(28), 0))
            if key == "welcome":
                big, small = self.greeting()
                para(inner, big, "This app draws your own crosshair on top of the game "
                     "reticle, even when Tweak Zone moves that reticle off the middle.\n\n"
                     "Keep the game reticle turned ON and play in windowed or borderless "
                     "mode. Not for ranked or tournaments. Nothing leaves your PC except "
                     "the update check and things you choose to send.")
                if not self.account:
                    Button(inner, "Sign in with GitHub (optional)", self.sign_in_dialog,
                           kind="ghost", h=38).pack(anchor="w", pady=(sc(18), 0))
            elif key == "look":
                para(inner, "Pick a look", "Click one. You can change everything later in Crosshair.")
                scn = Scene(inner, 470, 96, self.cfg, zoom=1.7, bgcol=T["card"])
                scn.pack(anchor="w", pady=sc(10))
                self.scenes.append(scn)
                st["scene"] = scn
                grid = tk.Frame(inner, bg=T["card"])
                grid.pack(anchor="w")
                cards = {}

                def pick(name):
                    self.cfg.apply_preset(name)
                    scn.set_style(self.cfg.data["style"])
                    for n, c in cards.items():
                        c.select(n == name)
                names = list(self.cfg.all_presets().items())[:8]
                for n, (name, sty) in enumerate(names):
                    c = PresetCard(grid, name, sty, name == self.cfg.data["preset"], pick, w=86, h=70)
                    c.grid(row=n // 5, column=n % 5, padx=sc(3), pady=sc(3))
                    cards[name] = c
            elif key == "pad":
                kind, text = self.pad_info()
                para(inner, "Your controller", text + "\n\nThe app reads the right stick "
                     "to know where Tweak Zone moves the reticle, and RT / R2 for the "
                     "'grow when you fire' option. Open Controller any time to test your "
                     "buttons.")
            elif key == "stick":
                para(inner, "Teach it your stick", "Tweak Zone moves the reticle when you "
                     "push the right stick. A 15 second calibration teaches the app by "
                     "how much, so it finds the reticle faster and holds it better.\n\n"
                     "Open a creative match, then use Controller > Calibrate stick. "
                     "You can skip this for now.")
            else:
                h = self.cfg.data["hotkeys"]
                para(inner, "You are ready", "Press Start on the Home page, then play.\n\n"
                     f"{h['preset']}   next look\n{h['toggle']}   crosshair on / off\n"
                     f"{h['snap']}   save a debug picture\n{h['quit']}   quit the overlay")
            return f

        cur = {"f": None}

        def render(direction=1):
            i = st["i"]
            for w in bar.winfo_children():
                w.destroy()
            old = cur["f"]
            new = content(i)
            cur["f"] = new
            new.place(x=sc(40) * direction, y=0, relwidth=1, relheight=1)
            st["busy"] = True

            def stepf(t):
                new.place(x=int(sc(40) * direction * (1 - t)), y=0, relwidth=1, relheight=1)
                if old is not None:
                    old.place(x=-int(sc(30) * direction * t), y=0, relwidth=1, relheight=1)

            def fin():
                st["busy"] = False
                if old is not None:
                    old.destroy()
            Anim(new).run(280, stepf, fin, ease=ease_io)
            if i > 0:
                Button(bar, "Back", lambda: go(-1), kind="ghost", h=40).pack(side="left")
            Button(bar, "Skip", finish, kind="ghost", h=40).pack(side="left", padx=sc(8))
            if i < len(steps) - 1:
                Button(bar, "Next", lambda: go(1), h=40, w=110).pack(side="right")
            else:
                Button(bar, "Start the overlay",
                       lambda: (None if self.running() else self.toggle_engine(), finish()),
                       h=40).pack(side="right")
                Button(bar, "Done", finish, kind="ghost", h=40).pack(side="right", padx=sc(8))

        def go(n):
            if st["busy"]:
                return
            st["i"] = max(0, min(len(steps) - 1, st["i"] + n))
            render(n)
        d.protocol("WM_DELETE_WINDOW", finish)
        d.update_idletasks()
        x = self.winfo_rootx() + (self.winfo_width() - W) // 2
        y = self.winfo_rooty() + (self.winfo_height() - H) // 3
        d.geometry(f"{W}x{H}+{max(x, 0)}+{max(y, 0)}")
        try:
            hwnd = ctypes.windll.user32.GetParent(d.winfo_id())
            v = ctypes.c_int(1 if T["bg"] == DARK["bg"] else 0)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(v), 4)
        except Exception:
            pass
        render(1)
        draw_left()
        d.focus_set()

    def relaunch(self):
        try:
            subprocess.Popen([python_exe(windowless=True),
                              os.path.join(APP_DIR, "ReticleApp.pyw")],
                             cwd=APP_DIR, creationflags=NO_WINDOW)
        except Exception as exc:
            messagebox.showerror("Reticle Overlay", f"Could not restart: {exc}")
            return
        self.on_close()

    def _update_installed(self, ok, msg):
        self.upd_busy = False
        if not ok:
            self.upd_status.config(text=msg, fg=T["bad"])
            return
        self.upd_status.config(text="Done. Restarting...", fg=T["accent"])
        self.update_idletasks()
        try:
            subprocess.Popen([python_exe(windowless=True),
                              os.path.join(APP_DIR, "ReticleApp.pyw")],
                             cwd=APP_DIR, creationflags=NO_WINDOW)
        except Exception as exc:
            messagebox.showerror("Reticle Overlay",
                                 f"Updated, but could not restart: {exc}\nOpen the app again.")
        self.on_close()

    def rollback(self):
        if not messagebox.askyesno("Reticle Overlay",
                                   "Go back to the version before the last update?\n"
                                   "The app will restart."):
            return
        if self.running():
            self.stop_engine()
            time.sleep(1.5)
        ok, msg = restore_backup()
        if ok:
            self.relaunch()
        else:
            self.snack(msg)

    def open_release(self):
        if self.update_info:
            webbrowser.open(self.update_info[1])

    def report_bug(self, crash=False):
        """Open a prefilled GitHub issue in the browser. The user presses submit."""
        import urllib.parse
        repo = self.cfg.data["updates"]["repo"].strip() or eng.DEFAULT_REPO
        body = (f"**What happened?**\n\n\n**What did you expect?**\n\n\n---\n"
                f"App {VERSION}, Python {sys.version.split()[0]}, "
                f"Windows {sys.getwindowsversion().major}.{sys.getwindowsversion().build}\n"
                "Tip: attach a report zip from Tools > Make report if you can.")
        if crash:
            try:
                with open(os.path.join(LOGS_DIR, "crashes.txt"), encoding="utf-8") as f:
                    body += "\n\nRecent crashes:\n" + "".join(f.readlines()[-6:])
            except OSError:
                pass
        q = urllib.parse.urlencode({"title": "Crash: " if crash else "Bug: ", "body": body})
        webbrowser.open(f"https://github.com/{repo}/issues/new?{q}")

    def reset_settings(self):
        if messagebox.askyesno("Reticle Overlay", "Reset every setting and all saved looks?"):
            was = self.running()
            self.cfg.data = eng.sanitize(eng._merge(eng.DEFAULTS, {}))
            self._save()
            for sf in self.pages.values():
                sf.destroy()
            self.pages = {}
            name, self.page_name = self.page_name, None
            self.scenes = []
            self.show_page(name, animate=False)
            if was:
                self.restart_soon()
            self.snack("Settings reset")

    # ---- screenshots for testing the look
    def take_shots(self, folder):
        from PIL import ImageGrab
        os.makedirs(folder, exist_ok=True)
        order = ["home", "crosshair", "controller", "tracking", "tools", "community", "settings"]

        def step(i):
            if i >= len(order):
                self.destroy()
                return
            self.show_page(order[i], animate=False)
            self.update()

            def grab():
                x, y = self.winfo_rootx(), self.winfo_rooty()
                im = ImageGrab.grab(bbox=(x, y, x + self.winfo_width(),
                                          y + self.winfo_height()))
                im.save(os.path.join(folder, f"app_{order[i]}.png"))
                step(i + 1)
            self.after(700, grab)
        step(0)

    def apply_tray(self):
        want = bool(self.cfg.data["app"]["tray"])
        if want and self.tray is None:
            t = traymod.Tray(ICON_ICO, "Reticle Overlay",
                             [("open", "Open Reticle Overlay"),
                              ("toggle", "Start / stop the overlay"),
                              ("look", "Next look")]
                             + [(f"look:{n}", f"Look: {n}")
                                for n in list(self.cfg.all_presets())[:8]]
                             + [("-", "-"), ("quit", "Quit")])
            self.tray = t if t.ok else None
            if self.tray is None:
                self.snack("Could not create the tray icon")
        elif not want and self.tray is not None:
            self.tray.close()
            self.tray = None

    def tray_events(self):
        t = self.tray
        while t is not None and not t.events.empty():
            ev = t.events.get()
            if ev == "open":
                self.deiconify()
                self.lift()
                self.focus_force()
            elif ev == "toggle":
                self.toggle_engine()
            elif ev == "look":
                self.cfg.cycle_preset()
                self.refresh_crosshair()
            elif ev.startswith("look:"):
                self.use_preset(ev[5:])
            elif ev == "quit":
                self.on_close()
                return

    def remember_window(self):
        try:
            if self.state() == "normal" and not self.cfg.data["app"]["compact"]:
                self.cfg.data["app"]["geometry"] = self.geometry()
                self._save()
            self.save_stats()
        except Exception:
            pass

    def close_request(self):
        self.remember_window()
        """The window's X button: hide to the tray if it is on, else quit."""
        if self.tray is not None:
            self.withdraw()
        else:
            self.on_close()

    def on_close(self):
        self.remember_window()
        if self.tray is not None:
            self.tray.close()
            self.tray = None
        if self.running():
            self.stop_engine()
            t0 = time.time()
            while self.running() and time.time() - t0 < 3.0:
                self.status = self.status_fresh()
                time.sleep(0.1)
            if self.proc is not None and self.proc.poll() is None:
                self.proc.terminate()
        self.cfg.save()
        self.destroy()


def main():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    shots = None
    if "--shots" in sys.argv:
        shots = sys.argv[sys.argv.index("--shots") + 1]
    App(shots).mainloop()


if __name__ == "__main__":
    main()
