"""Judge the stick prediction from reticle_trace.csv. Run: python analyze_trace.py"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
import csv, numpy as np
rows = list(csv.DictReader(open("reticle_trace.csv")))
f = lambda v: np.nan if v == "" else float(v)
t = np.array([f(r["t"]) for r in rows]); sx = np.array([f(r["stick_x"]) for r in rows]); sy = np.array([f(r["stick_y"]) for r in rows])
ox = np.array([f(r["off_x"]) for r in rows]); oy = np.array([f(r["off_y"]) for r in rows]); sc = np.array([f(r["score"]) for r in rows])
ok = (~np.isnan(ox)) & (sc >= 0.6) & (~np.isnan(sx))
# drop outliers: reticle never really goes beyond 60 px
ok &= np.hypot(ox, oy) < 60
n = len(t); dt = np.diff(t, prepend=t[0])
def lowpass(x, tau):
    y = np.zeros(n); 
    for i in range(1, n):
        a = 1 - np.exp(-dt[i] / tau) if tau > 0 else 1.0
        y[i] = y[i-1] + a * (x[i] - y[i-1])
    return y
sxn, syn = np.nan_to_num(sx), np.nan_to_num(sy)
def fit(X, Y, m):
    A = np.stack(X, 1)[m]; b = Y[m]
    c, *_ = np.linalg.lstsq(A, b, rcond=None); return c
def rmse(pred, Y, m): return float(np.sqrt(np.mean((pred[m] - Y[m]) ** 2)))
print(f"{ok.sum()} usable frames of {n}")
print("baseline: reticle at screen middle (0,0): rmse x %.1f y %.1f" % (rmse(np.zeros(n), ox, ok), rmse(np.zeros(n), oy, ok)))
# previous good hit as prediction (what tracking already does)
prevx = np.roll(ox, 1); prevy = np.roll(oy, 1); m2 = ok & np.roll(ok, 1)
print("baseline: previous frame hit:            rmse x %.1f y %.1f" % (rmse(prevx, ox, m2), rmse(prevy, oy, m2)))
best = None
for flip in (1, -1):
    for tau in (0, 0.03, 0.06, 0.1, 0.15, 0.25, 0.4):
        lx, ly = lowpass(sxn, tau), lowpass(syn * flip, tau)
        gx = fit([lx], ox, ok)[0]; gy = fit([ly], oy, ok)[0]
        r = (rmse(gx * lx, ox, ok), rmse(gy * ly, oy, ok))
        if best is None or sum(r) < sum(best[0]): best = (r, flip, tau, gx, gy)
        print(f"linear flip_y={flip:+d} tau={tau:4.2f}: gain x {gx:6.1f} y {gy:6.1f}  rmse x {r[0]:.1f} y {r[1]:.1f}")
print("best:", best)
# curve: offset vs stick magnitude, with best tau/flip
r_, flip, tau, gx, gy = best
lx, ly = lowpass(sxn, tau), lowpass(syn * flip, tau)
for k, nm in ((1, "linear"), (2, "square-ish"), (3, "cubic")):
    X = [np.sign(lx) * np.abs(lx) ** (1 / k), ] if False else [lx, lx*np.abs(lx), lx*lx*lx]
    cx = fit(X[:k], ox, ok); Y = [ly, ly*np.abs(ly), ly*ly*ly]; cy = fit(Y[:k], oy, ok)
    px = sum(c*x for c, x in zip(cx, X[:k])); py = sum(c*x for c, x in zip(cy, Y[:k]))
    print(f"poly terms {k}: rmse x {rmse(px, ox, ok):.1f} y {rmse(py, oy, ok):.1f}")
# fraction within 22px (STICK_MISS_PX) of prediction with best linear model
px, py = gx * lx, gy * ly
d = np.hypot(px - ox, py - oy); active = ok & (np.hypot(sxn, syn) >= 0.3)
print("active stick frames:", active.sum(), " within 22 px:", float((d[active] <= 22).mean()), " within 8 px:", float((d[active] <= 8).mean()))
# what the live tool used as hint
hint = np.array([[f(r["hint_x"]), f(r["hint_y"])] for r in rows]); hm = ~np.isnan(hint[:,0]) & ok
if hm.sum():
    dh = np.hypot(hint[hm,0]-ox[hm], hint[hm,1]-oy[hm]); print("live hint frames:", hm.sum(), "median err %.1f, 90pct %.1f, >22px %.0f%%" % (np.median(dh), np.percentile(dh,90), 100*(dh>22).mean()))
