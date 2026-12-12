# Changelog

## 1.1.0

- Update check on every launch (repo is preset). If a newer release exists, a dialog asks:
  Update now / Not now (asks again next launch) / Don't remind me again (off until you turn
  it on in Settings > Updates).
- "Update now" downloads the release from GitHub, copies the files over the app folder
  (settings, logs and reports are untouched) and restarts the app. A git checkout uses
  `git pull` instead.

## 1.0.0

First full app.

- App window: Home, Crosshair, Tracking, Tools, Settings. Dark, animated, live preview.
- Crosshair looks: 7 shapes, size, thickness, gap, dot, outline, colour, opacity, 13 built-in
  looks, your own saved looks, F6 to cycle in the game.
- Settings file (`settings.json`) read live by the overlay.
- On-screen fps readout and short messages (Locked, Reticle lost, Stick sync ready).
- Tracking: fast re-check of weak locks, reticle memory, latency lead, frame limit, rest
  when no reticle, pause when Fortnite is not the active window.
- Stick calibration (15 s) with separate x and y gain, used from the first frame.
- New reticle kinds: see-through (bow), orange / holo / red-dot sights, dot with dashes and tick.
- Smoothing with a speed-adaptive filter (1 euro).
- Tools: self-check (`run_tests.py`), problem report zip, test shots folder.
- Start with Fortnite, start with Windows, desktop shortcut, optional GitHub update check.
