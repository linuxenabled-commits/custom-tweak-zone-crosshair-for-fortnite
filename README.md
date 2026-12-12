# Reticle Overlay

![Tour of the app](docs/demo.gif)

More help: [wiki pages](docs/wiki/Home.md), [changelog](CHANGELOG.md), [signing notes](docs/SIGNING.md).

> **A note from the author:** this is just a vibe-coded project made for fun. I'll try to make
> it better over time. If you have questions, open an issue on this repo (or use **Settings >
> About > Report a bug** in the app) and I'll see it there.

A crosshair overlay for **Fortnite with Tweak Zone**. Tweak Zone moves the game's
reticle away from the middle of the screen. A normal custom crosshair stays in the
middle, so it is wrong. This tool finds the game reticle on screen and draws your
crosshair on it.

It only **reads the screen** (a small square around the middle) and **draws a window**.
It never plays the game, never touches game files, and sends nothing off your PC.

> Windowed or borderless mode only. Keep the game reticle **ON**. Screen overlays are
> third-party software: do not use this in ranked or tournaments.

## Install (3 clicks)

1. Click the green **Code** button on this page, then **Download ZIP**, and unzip it anywhere.
2. Double-click **`Install.bat`**. It sets everything up (and offers to install Python if you
   don't have it), then puts a **Reticle Overlay** icon on your desktop.
3. Open the icon, press **Start overlay**, and play Fortnite in windowed or borderless mode.

Then use the **Crosshair** page to pick a look. Changes show in the game at once.

![Home](docs/screens/app_home.png)
![Crosshair](docs/screens/app_crosshair.png)

No app? Run `start_overlay.bat`, or `python reticle_overlay.py --verbose --log`.

## The app

| Page | What it does |
|------|--------------|
| Home | Start / stop, live fps, detect time, tracking quality, stick sync |
| Crosshair | Live preview, 15 looks, 10 shapes, size, thickness, gap, dot, outline (also automatic on bright scenes), grow when firing, colour, opacity, your own looks, share looks as codes, a look per reticle type |
| Controller | Button checker, fire button (RT / R2), stick calibration, pad shortcut |
| Community | Optional GitHub sign-in, share look codes, contribute, report a bug |
| Tracking | Motion smoothness, smoothing, latency lead, search zone, frame limit, fast re-check, rest when idle |
| Tools | 15-second stick calibration, self-check, review misses, record 10 s, problem report, contribute reticle shots |
| Settings | fps readout, messages, theme and accent colour, hotkeys, controller combo, tray icon, start with Fortnite / Windows, updates |

Default hotkeys in the game (all can be changed in Settings): **F6** next look, **F7** save a
debug picture, **F8** crosshair on/off, **F9** recenter, **F10** quit the overlay.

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
| `contribute.py`, `tray.py` | Optional GitHub contribution sender, tray icon |
| `tools/` | Test, benchmark and owner scripts (`offset_test.py`, `check_detect.py`, `import_contributions.py`, ...) |
| `docs/` | Owner setup and contributing notes |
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

Every launch the app asks GitHub for the newest release (one request to `api.github.com`,
no personal data). If there is one, a window asks: **Update now** (downloads it, keeps a
backup, restarts), **Not now** (asks again next launch) or **Don't remind me again** (turn it
back on in Settings > Updates). **Go back to the previous version** is in the same place.

## Contribute reticle shots

Tools > Contribute lets you sign in with GitHub and send reticle pictures with your Tweak Zone
% and sensitivity. They are posted as a public issue, the owner reviews them, and good ones
ship in later updates. It is opt-in and the app lists exactly what is sent first. See
`docs/CONTRIBUTING.md` and (for the owner) `docs/OWNER_SETUP.md`.

## Problems

**Tools > Make report** zips the log, trace, debug pictures and settings into `reports/`.
Nothing is uploaded: you decide who gets the file.
