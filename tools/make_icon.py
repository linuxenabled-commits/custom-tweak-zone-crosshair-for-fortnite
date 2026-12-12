"""Draws the app icon (a reticle) into assets/reticle.png and assets/reticle.ico.

Only numpy and the standard library are used. Run:  python make_icon.py
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import os
import struct
import zlib

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, "assets")


def render(size):
    """RGBA image of the icon, drawn 4x larger and shrunk for smooth edges."""
    n = size * 4
    yy, xx = np.mgrid[0:n, 0:n].astype(np.float32)
    u = (xx + 0.5) / n * 2 - 1          # -1 .. 1
    v = (yy + 0.5) / n * 2 - 1
    # rounded square background with a soft vertical gradient
    r = 0.42
    qx, qy = np.abs(u) - (1 - r - 0.04), np.abs(v) - (1 - r - 0.04)
    d = np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(
        np.maximum(qx, qy), 0) - r
    inside = d <= 0
    top = np.array([27, 35, 46], np.float32)
    bot = np.array([10, 13, 18], np.float32)
    t = ((v + 1) / 2)[..., None]
    img = np.zeros((n, n, 4), np.float32)
    img[..., :3] = top * (1 - t) + bot * t
    img[..., 3] = inside * 255

    accent = np.array([61, 220, 151], np.float32)
    rad = np.hypot(u, v)
    ang = (np.degrees(np.arctan2(v, u)) + 360) % 360

    def paint(mask, col, a=1.0):
        m = (mask & inside)[..., None]
        img[..., :3] = np.where(m, img[..., :3] * (1 - a) + col * a, img[..., :3])

    # ring with four gaps
    in_gap = np.zeros_like(rad, bool)
    for c in (0, 90, 180, 270):
        dd = np.abs(((ang - c + 180) % 360) - 180)
        in_gap |= dd < 17
    ring = (np.abs(rad - 0.50) < 0.055) & ~in_gap
    # glow behind the ring
    glow = np.exp(-((rad - 0.50) / 0.16) ** 2) * 0.22
    paint(inside, accent, 0.0)
    img[..., :3] += (glow[..., None] * accent * inside[..., None])
    paint(ring, accent)
    # four ticks pointing in, in the gaps
    for c in (0, 90, 180, 270):
        dd = np.abs(((ang - c + 180) % 360) - 180)
        tick = (rad > 0.16) & (rad < 0.34) & (dd < 3.2)
        paint(tick, accent)
    # centre dot
    paint(rad < 0.075, np.array([255, 255, 255], np.float32))
    img = np.clip(img, 0, 255)
    # shrink 4x4 -> 1 (premultiplied by alpha for clean edges)
    a = img[..., 3:4] / 255.0
    pm = img[..., :3] * a
    pm = pm.reshape(size, 4, size, 4, 3).mean(axis=(1, 3))
    al = a.reshape(size, 4, size, 4, 1).mean(axis=(1, 3))
    rgb = np.where(al > 1e-4, pm / np.maximum(al, 1e-4), 0)
    out = np.concatenate([rgb, al * 255], axis=2)
    return np.clip(out, 0, 255).astype(np.uint8)


def png_bytes(rgba):
    h, w = rgba.shape[:2]
    raw = b"".join(b"\x00" + rgba[y].tobytes() for y in range(h))

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def main():
    os.makedirs(OUT, exist_ok=True)
    sizes = [16, 24, 32, 48, 64, 128, 256]
    pngs = [png_bytes(render(s)) for s in sizes]
    with open(os.path.join(OUT, "reticle.png"), "wb") as f:
        f.write(pngs[-1])
    head = struct.pack("<HHH", 0, 1, len(sizes))
    entries, blobs, offset = b"", b"", 6 + 16 * len(sizes)
    for s, data in zip(sizes, pngs):
        entries += struct.pack("<BBBBHHII", 0 if s >= 256 else s,
                               0 if s >= 256 else s, 0, 0, 1, 32,
                               len(data), offset + len(blobs))
        blobs += data
    with open(os.path.join(OUT, "reticle.ico"), "wb") as f:
        f.write(head + entries + blobs)
    print("wrote", os.path.join(OUT, "reticle.png"), "and reticle.ico")


if __name__ == "__main__":
    main()
