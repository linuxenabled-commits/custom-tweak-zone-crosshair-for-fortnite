# Changelog

## 1.3.0

- Crosshair page: "Drag to edit". Grab round handles to change size, gap, thickness and dot.
- README: a note that this is a vibe-coded hobby project, with where to ask questions.

## 1.2.1

- Tools > Contribute reticle shots is switched on (GitHub sign-in app added).

## 1.2.0

Crosshair
- 3 new shapes (chevron, triangle, brackets) and 2 new looks.
- Outline on bright scenes (automatic), grow when you fire (mouse or right trigger).
- Look per reticle type (for example a different look while scoped).
- Copy / paste look codes to share looks.

App
- Light theme and accent colours. Rebindable hotkeys. Controller button combo for on / off.
- Tray icon (optional): the X button hides the window, right-click for the menu.
- First-run welcome and a "what's new" window after each update.
- This session graph and a heat map of where the reticle sits.
- Report a bug button (opens a prefilled GitHub issue).

Safety
- The overlay restarts itself if it crashes (3 tries), and the crash is noted in logs/.
- Updates keep a backup; "Go back to the previous version" in Settings.
- GitHub Actions runs the offline tests on every push.

Detection and tools
- Reticle lost messages say why (gold pop-up, very bright, very dark, outside the zone).
- Tools > Review misses: click where the reticle really was; those frames join the test set.
- Tools > Record 10 seconds: saves 10 debug pictures and makes a report.
- Stick calibration is ignored if the screen size changed.
- Tools > Contribute reticle shots: sign in with GitHub and send pictures with your Tweak
  Zone and sensitivity (public issue, reviewed by the owner). Needs the owner setup in
  docs/OWNER_SETUP.md.
- Helper scripts moved into tools/.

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
