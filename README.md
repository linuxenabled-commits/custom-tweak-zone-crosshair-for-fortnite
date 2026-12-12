# Reticle Overlay

A crosshair overlay for **Fortnite with Tweak Zone**. Tweak Zone moves the game's
reticle away from the middle of the screen. A normal custom crosshair stays in the
middle, so it is wrong. This tool finds the game reticle on screen and draws your
crosshair on it.

It only **reads the screen** (a small square around the middle) and **draws a window**.
It never plays the game, never touches game files, and sends nothing off your PC.

> Windowed or borderless mode only. Keep the game reticle **ON**. Screen overlays are
> third-party software: do not use this in ranked or tournaments.

## Quick start

1. Install Python 3.12 and the libraries: `pip install -r requirements.txt`
2. Double-click **`ReticleApp.pyw`**.
3. Press **Start overlay**. Open Fortnite in windowed or borderless mode.
4. Use the **Crosshair** page to pick a look. Changes show in the game at once.

No app? Run `start_overlay.bat`, or `python reticle_overlay.py --verbose --log`.

## The app

| Page | What it does |
|------|--------------|
| Home | Start / stop, live fps, detect time, tracking quality, stick sync |
| Crosshair | Live preview, 13 looks, shapes, size, thickness, gap, dot, outline, colour, opacity, save your own looks |
| Tracking | Smoothing, latency lead, search zone, frame limit, fast re-check, rest when idle |
| Tools | 15-second stick calibration, self-check, problem report, test shots |
| Settings | fps readout, on-screen messages, start with Fortnite / Windows, updates |

Hotkeys in the game: **F6** next look, **F7** save a debug picture, **F8** crosshair on/off,
**F9** recenter, **F10** quit the overlay.

Crosshair colours (default): green = locked, yellow = locked but stick sync not proven yet,
red = no reticle found.

## What it can track

White reticles, grey thin reticles, the dot with four dashes, the dot with two dashes and a
tick, the orange scope caret (tracks the tip), see-through reticles (the bow), and orange
holo / red-dot / bracket sights. It remembers the last kind it saw, re-checks weak locks
quickly while you aim, and rests when no reticle is on screen.

## Files

| File | Purpose |
|------|---------|
| `reticle_overlay.py` | The engine: detection, tracking, overlay. Runs on its own too |
| `reticle_app.py`, `ReticleApp.pyw` | The app window |
| `settings.json` | Your settings (made on first change, not in git) |
| `run_tests.py` | One command that runs every check |
| `offset_test.py`, `check_detect.py`, `replay_samples.py`, `bench_*.py` | Test and benchmark scripts |
| `snaps_match*/`, `samples/` | Real recorded frames used by the tests |
| `HANDOVER.md` | Long technical notes for whoever works on it next |

## Tests

```
python run_tests.py
```

Checks the self-test, 57 recorded frames (nothing that was found may get lost), your
full-screen test shots with fake Tweak Zone offsets, settings, smoothing, calibration and
speed. To test a new weapon, put a full-screen screenshot (reticle in the middle) into
`crosshair_train_shots/` and run it again.

## Updates

**Settings > Updates** can ask GitHub for the newest release. It sends one request to
`api.github.com` and no personal data. It is off until you press *Check now*. It never
installs anything by itself; update with `git pull`.

## Problems

**Tools > Make report** zips the log, trace, debug pictures and settings into `reports/`.
Nothing is uploaded: you decide who gets the file.
