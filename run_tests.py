"""Runs every check in one go. Exit code 0 = all passed.

    python run_tests.py                  # run everything
    python run_tests.py --update-baseline  # accept the current results as the new baseline

What is checked:
  * the engine's own --selftest and check_detect.py
  * every recorded frame (snaps_match*, samples/): a frame that used to give a
    hit must still give a hit of the same kind (tests_baseline.json)
  * your full-screen test shots (crosshair_train_shots/): found where they are
    after a fake Tweak Zone offset
  * settings, styles, smoothing, stick calibration and version helpers
  * speed: the locked detect time on recorded frames
"""
import glob
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)

import numpy as np                                    # noqa: E402
from PIL import Image                                 # noqa: E402

import reticle_overlay as ro                          # noqa: E402

BASELINE = os.path.join(HERE, "tests_baseline.json")
RESULTS = []


def report(name, ok, detail=""):
    RESULTS.append((name, ok, detail))
    print(("PASS  " if ok else "FAIL  ") + name + (f"   {detail}" if detail else ""),
          flush=True)


def run(args, timeout=600):
    r = subprocess.run([sys.executable] + args, cwd=HERE, capture_output=True,
                       text=True, timeout=timeout)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def frame_of(path, down=False):
    rgb = np.asarray(Image.open(path).convert("RGB"))
    if down:
        rgb = rgb[::2, ::2]
    fr = np.empty(rgb.shape[:2] + (4,), np.uint8)
    fr[..., 0], fr[..., 1], fr[..., 2], fr[..., 3] = rgb[..., 2], rgb[..., 1], rgb[..., 0], 255
    return fr


def recorded_frames():
    files = [(f, False) for f in sorted(glob.glob("snaps_match*/*_small.png"))]
    files += [(f, True) for f in sorted(glob.glob("samples/*_f*.png"))]
    return files


def classify_all():
    sz = ro.Sizes(1080)
    out = {}
    for f, d in recorded_frames():
        fr = frame_of(f, d)
        hit = None
        for k in range(2):
            ro.PREV[0] = ""
            ro.SCOPE_LAST[0] = None
            ro.CALLS[0] = k
            hit = ro.find_reticle(fr, sz, None, min_score=0.4, free=True, dots=True)
            if hit:
                break
        out[f.replace("\\", "/")] = "none" if hit is None else ro.KIND[0]
    return out


def main():
    update = "--update-baseline" in sys.argv
    t0 = time.time()

    offline = "--offline" in sys.argv        # no screen / game: used by GitHub Actions
    if not offline:
        code, out = run(["reticle_overlay.py", "--selftest"])
        report("engine selftest", code == 0, "" if code == 0 else out[-300:])
    code, out = run(["tools/check_detect.py"])
    report("check_detect (3 real screenshots)", code == 0)

    # recorded frames: nothing that was found may get lost
    kinds = classify_all()
    if update or not os.path.exists(BASELINE):
        json.dump(kinds, open(BASELINE, "w"), indent=0)
        report("recorded frames", True, f"baseline written ({len(kinds)} frames)")
    else:
        base = json.load(open(BASELINE))
        lost = [f for f, k in base.items() if k != "none" and kinds.get(f) != k]
        gained = [f for f, k in base.items() if k == "none" and kinds.get(f, "none") != "none"]
        new = [f for f in kinds if f not in base]
        summary = {}
        for k in kinds.values():
            summary[k] = summary.get(k, 0) + 1
        report("recorded frames keep their hits", not lost,
               f"{len(kinds)} frames {summary}; lost {len(lost)}"
               + (f": {lost[:3]}" if lost else "")
               + (f"; newly found {len(gained)}" if gained else "")
               + (f"; {len(new)} new frames not in baseline" if new else ""))

    # full-screen test shots with a fake Tweak Zone offset
    shots = os.path.join(HERE, "crosshair_train_shots")
    if glob.glob(os.path.join(shots, "*.png")):
        code, out = run(["tools/offset_test.py", shots])
        m = re.search(r"correct (\d+) of (\d+)", out)
        if m:
            ok_n, tot = int(m.group(1)), int(m.group(2))
            report("test shots found after fake offsets", ok_n >= 0.94 * tot,
                   f"{ok_n} of {tot} ({100.0 * ok_n / tot:.0f}%)")
        else:
            report("test shots found after fake offsets", False, out[-200:])
    else:
        report("test shots", True, "folder is empty, skipped")

    # frames you labelled in the app (Tools > Review misses)
    lab = os.path.join("labeled_frames", "labels.json")
    if os.path.exists(lab):
        labels = json.load(open(lab))
        sz_l = ro.Sizes(1080)
        good = 0
        for name, pt in labels.items():
            fr = frame_of(os.path.join("labeled_frames", name))
            hit = None
            for k in range(2):
                ro.PREV[0] = ""
                ro.SCOPE_LAST[0] = None
                ro.CALLS[0] = k
                hit = ro.find_reticle(fr, sz_l, None, min_score=0.4, free=True, dots=True)
                if hit:
                    break
            if pt is None:
                good += hit is None
            elif hit is not None and ((hit[0] - pt[0]) ** 2 + (hit[1] - pt[1]) ** 2) ** 0.5 <= 6:
                good += 1
        pct = 100.0 * good / max(1, len(labels))
        report("your labelled frames", pct >= 90, f"{good} of {len(labels)} ({pct:.0f}%)")

    # speed
    code, out = ("", "") if offline else run(["tools/bench_steady.py"])
    m = re.search(r"mean\s+([\d.]+)\s+ms", out)
    if offline:
        pass
    elif m:
        mean = float(m.group(1))
        report("locked detect speed", mean < 25.0, f"mean {mean:.1f} ms")
    else:
        report("locked detect speed", False, out[-200:])

    # settings and helpers
    cfg = ro.Config(os.path.join(HERE, "_tmp_test_settings.json"))
    try:
        cfg.data["style"]["size"] = 9999
        cfg.data["tracking"]["zone"] = -5
        cfg.data["style"]["color"] = "nonsense"
        cfg.save()
        cfg.load()
        ok = (cfg.data["style"]["size"] == 60 and cfg.data["tracking"]["zone"] == 40
              and cfg.data["style"]["color"] == "#00FF66")
        report("settings are clamped and survive a round trip", ok)
        names = list(cfg.all_presets())
        cfg.apply_preset(names[1])
        cfg.load()
        report("presets apply and reload", cfg.data["preset"] == names[1])
        shapes_ok = True
        for shape in ro.SHAPES:
            st = dict(ro.STYLE_DEFAULT, shape=shape)
            shapes_ok &= len(ro.style_prims(ro.sanitize_style(st), 1.0)) > 0
        report("every crosshair shape produces drawing items", shapes_ok)
    finally:
        for p in (cfg.path, cfg.path + ".tmp"):
            if os.path.exists(p):
                os.remove(p)

    sm = ro.Smoother()
    rng = np.random.default_rng(1)
    raw = [10 + rng.normal(0, 0.5) for _ in range(300)]
    out_ = [sm.step(v, i / 120.0) for i, v in enumerate(raw)]
    report("smoother calms noise at rest",
           np.std(np.diff(out_[60:])) < 0.5 * np.std(np.diff(raw[60:])))

    # stick calibration fit on synthetic data
    rng = np.random.default_rng(2)
    samples = []
    for _ in range(400):
        a = rng.uniform(0, 6.283)
        m = rng.uniform(0.3, 1.0)
        sx, sy = m * np.cos(a), m * np.sin(a)
        samples.append((sx, sy, 21 * sx + rng.normal(0, 1), 25 * sy + rng.normal(0, 1)))
    res = ro.fit_stick_calibration(samples)
    report("stick calibration recovers the gains",
           res is not None and abs(res["gain_x"] - 21) < 1.5 and abs(res["gain_y"] - 25) < 1.5
           and not res["flip_y"], str(res and (float(res["gain_x"]), float(res["gain_y"]))))
    report("stick calibration refuses thin data", ro.fit_stick_calibration(samples[:30]) is None)

    import reticle_app as app                        # noqa: E402
    report("version compare", app.newer("v1.2.0", "1.1.9") and not app.newer("1.0.0", "1.0.0")
           and app.newer("2.0", "1.9.9"))

    import io, tempfile, zipfile, urllib.request            # noqa: E402,E401
    cfgd = ro.sanitize(ro._merge(ro.DEFAULTS, {"updates": {"repo": "", "remind": 0}}))
    report("update settings default and clamp",
           cfgd["updates"]["repo"] == ro.DEFAULT_REPO and cfgd["updates"]["remind"] is False
           and ro.DEFAULTS["updates"]["remind"] is True)
    root = tempfile.mkdtemp()
    report("update zip paths are safe",
           app._safe_target(root, "x/a.py") == os.path.join(os.path.abspath(root), "a.py")
           and app._safe_target(root, "x/../evil.py") is None
           and app._safe_target(root, "x/C:/evil.py") is None
           and app._safe_target(root, "x/.git/config") is None
           and app._safe_target(root, "x") is None)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("repo-v9/reticle_overlay.py", "# new")
        z.writestr("repo-v9/sub/b.txt", "b")
        z.writestr("repo-v9/../../escape.txt", "no")
    real = urllib.request.urlopen
    class _R(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): return False
    urllib.request.urlopen = lambda req, timeout=0: _R(buf.getvalue())
    try:
        ok, msg = app.install_update("https://api.github.com/repos/o/n/zipball/v9", root)
    finally:
        urllib.request.urlopen = real
    report("update installs from a release zip",
           ok and open(os.path.join(root, "reticle_overlay.py")).read() == "# new"
           and os.path.exists(os.path.join(root, "sub", "b.txt"))
           and not os.path.exists(os.path.join(os.path.dirname(root), "escape.txt")), msg)
    root2 = tempfile.mkdtemp()
    with open(os.path.join(root2, "reticle_overlay.py"), "w") as f:
        f.write("# old")
    urllib.request.urlopen = lambda req, timeout=0: _R(buf.getvalue())
    try:
        ok2, _m = app.install_update("https://api.github.com/repos/o/n/zipball/v9", root2)
    finally:
        urllib.request.urlopen = real
    new_txt = open(os.path.join(root2, "reticle_overlay.py")).read()
    rok, _rm = app.restore_backup(root2)
    report("update keeps a backup and rolls back",
           ok2 and new_txt == "# new" and rok
           and open(os.path.join(root2, "reticle_overlay.py")).read() == "# old")
    report("update refuses a foreign download address",
           not app.install_update("https://evil.example/x.zip", tempfile.mkdtemp())[0])

    # contribution flow (no network: everything is mocked)
    import contribute, base64 as _b64                      # noqa: E402,E401
    sys.path.insert(0, "tools")
    import import_contributions as ic                      # noqa: E402
    png = glob.glob("snaps_match2/*_small.png")[0]
    title, text, comments = contribute.build_submission(30, 5.5, "Holo", [(png, [142, 141])], "x")
    meta, imgs = ic.decode_issue(text, comments)
    report("contribution round trip",
           imgs[os.path.basename(png)] == open(png, "rb").read()
           and meta["tweak_zone_percent"] == 30 and meta["images"][0]["point"] == [142, 141]
           and all(len(c) < 65000 for c in comments))
    ok_form = contribute.validate_inputs(30, 5.5, "x", [(png, None)]) is None
    bad = [contribute.validate_inputs(*a) for a in
           ((101, 5, "x", [(png, 1)]), (30, 0.05, "x", [(png, 1)]), (30, 5, " ", [(png, 1)]),
            (30, 5, "x", []), ("a", 5, "x", [(png, 1)]))]
    report("contribution form checks", ok_form and all(bad))
    report("token is stored encrypted",
           contribute.unprotect(contribute.protect(b"abc")) == b"abc"
           and b"abc" not in contribute.protect(b"abc"))
    seen_calls = []
    def fake_req(url, data=None, token=None, method=None, form=False, timeout=15):
        seen_calls.append(url)
        return {"number": 7, "html_url": "u"}
    real_req, real_log = contribute._req, contribute.LOG_PATH
    contribute._req = fake_req
    contribute.LOG_PATH = os.path.join(tempfile.mkdtemp(), "sent.json")
    try:
        url = contribute.submit("o/n", "tok", title, text, comments)
        many = 0
        for _ in range(contribute.DAILY_LIMIT + 1):
            try:
                contribute.submit("o/n", "tok", title, text, comments)
            except RuntimeError:
                many = 1
    finally:
        contribute._req, contribute.LOG_PATH = real_req, real_log
    report("contribution posts issue + comments and limits per day",
           url == "u" and seen_calls[0].endswith("/issues") and len(seen_calls) > 1 and many == 1)
    d2 = ro.sanitize(ro._merge(ro.DEFAULTS, {"hotkeys": {"preset": "F2", "snap": "F2"},
                                             "kind_looks": {"white": "Ring", "bogus": "x"},
                                             "pad_toggle": "nope"}))
    report("hotkeys / kind looks / pad combo are sanitised",
           d2["hotkeys"] == ro.HOTKEY_DEFAULT and d2["kind_looks"] == {"white": "Ring"}
           and d2["pad_toggle"] == "off")

    # glide: smoother motion between detections, small lag, no overshoot
    import math                                            # noqa: E402
    def simulate(mode):
        g = ro.Glide(mode)
        out, truth = [], []
        det_dt, tick_dt, t, nxt = 1 / 30.0, 0.003, 0.0, 0.0
        cur = (0.0, 0.0)
        tdet = 0.0
        while t < 2.0:
            px = 300 * t if t < 1.0 else 300.0           # moves, then stops
            py = 40 * math.sin(t * 3) if t < 1.0 else 40 * math.sin(3.0)
            if t >= nxt:
                cur = (px, py)
                tdet = t
                nxt += det_dt
            out.append(g.update(cur[0], cur[1], t, tdet))
            truth.append((px, py))
            t += tick_dt
        steps = [abs(out[i + 1][0] - out[i][0]) for i in range(len(out) - 1) if 0.3 < i * tick_dt < 0.9]
        lag = float(np.mean([abs(o[0] - q[0]) for o, q in zip(out, truth)
                             if 0.3 < (len(out) and 0) + 0.3]) if False else 0)
        err = float(np.mean([abs(out[i][0] - truth[i][0]) for i in range(len(out)) if 0.3 < i * tick_dt < 0.9]))
        over = max(o[0] for o in out) - 300.0
        return float(np.std(steps)), err, over
    s_off, e_off, _o = simulate("off")
    s_sm, e_sm, o_sm = simulate("smooth")
    report("glide makes motion smoother without lag or overshoot",
           s_sm < 0.4 * s_off and e_sm <= e_off + 2.0 and o_sm < 6.0,
           f"step jitter {s_off:.2f} -> {s_sm:.2f} px, error {e_off:.1f} -> {e_sm:.1f} px, overshoot {o_sm:.1f} px")
    rest = {"axes": {n: 0 for n in ro.JOY_AXES}, "buttons": 0}
    held_btn = {"axes": dict(rest["axes"]), "buttons": 0x80}
    held_axis = {"axes": dict(rest["axes"], dwVpos=65000), "buttons": 0}
    report("fire trigger learning (button and axis)",
           ro.learn_fire(rest, held_btn)["joy_button"] == 7
           and ro.learn_fire(rest, held_axis)["joy_axis"] == "dwVpos"
           and ro.learn_fire(rest, rest) is None)
    broken = ro.sanitize(ro._merge(ro.DEFAULTS, {"fire": None, "hotkeys": 5}))
    report("broken settings sections fall back to defaults",
           broken["fire"]["joy_button"] == 7 and broken["hotkeys"] == ro.HOTKEY_DEFAULT)

    fails = [r for r in RESULTS if not r[1]]
    print()
    print(f"{len(RESULTS) - len(fails)} of {len(RESULTS)} checks passed "
          f"in {time.time() - t0:.0f} s")
    print("ALL PASSED" if not fails else "SOME FAILED")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
