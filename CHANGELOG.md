# Changelog

## 1.5.9

- Tweak Sensitivity (0.1 to 10) added next to Tweak Zone in "My in-game controller settings". The Tweak Zone helper keeps points with different Tweak Sensitivity apart.
- Opt-in background updates (Settings > Updates > "Update when the app is closed"): a Windows scheduled task runs `updater.py` once a day at 12:00. It installs a new version only when neither the app nor the overlay is open, and logs to logs/updater.txt. Turning the switch off removes the task.

## 1.5.8

- Update checks on a timer while the app is open (Settings > Updates: launch only, every hour, every 6 hours (default), every day).
- Optional "Install updates automatically": downloads and installs by itself when the overlay is not running, then asks if you want to restart. While the overlay is running it only shows a quiet note, never a pop-up.
- Note: checks only happen while the app is open.

## 1.5.7

- Faster tracking: the screen is grabbed on a second thread while the last picture is analysed ("Fast capture", Tracking page, on by default). In a desktop test the tracking rate went from 57 to 82 fps. The crosshair itself was already drawn at screen speed with Glide; this makes the data it follows fresher.

## 1.5.6

- Fast stick movement: fixed two causes of the crosshair lagging and jumping. A big step is now measured against the last raw detection (before, it was measured against the smoothed position, which lags, so fast moves were wrongly cut in half), and a fast stick no longer makes the tool wait for a second sighting before following.
- Smoothing opens up while the stick is moving fast, so it stays calm at rest but does not trail.
- Latency lead now goes up to 100 ms (was 30) and can shift the crosshair up to 40 px (was 12).

## 1.5.5

- Controller > "My in-game controller settings": hipfire and aim sensitivity (horizontal and vertical, 1 to 100 %), Tweak Zone %, in-game dead zone and aim curve (linear or exponential).
- The Tweak Zone helper now saves each point together with these settings and only compares points made with the same settings.
- Optional (experimental) "Use these in the stick fit": the tool applies your dead zone and curve when it learns how the stick moves the reticle.

## 1.5.4

- Taskbar pin: the window now tells Windows its name, icon and how to relaunch it, so "Pin to taskbar" gives a Reticle Overlay icon that opens the app (before it pinned a plain Python icon).

## 1.5.3

- Smoother mouse-wheel scrolling in all menus (it eases to the new place instead of jumping).
- Controller checker: on PlayStation pads L2 (button 7) now lights up too; R2 is button 8.
- Calibrate stick now hides the app, brings Fortnite to the front and shows a small guide window with a countdown and a Cancel button. The app comes back when it is done.

## 1.5.2

- Colors: 24 ready-made colors and a Color wheel (hue, saturation, brightness) that applies live.
- Sign-in errors now show the real reason, and are written to logs/signin.txt.
- The stick sync is less quick to give up (needs 5 misses of 30 px instead of 3 of 22 px), so it stays "green" longer.

## 1.5.1

- New `Install.bat`: one double-click installs everything and makes the desktop shortcut.
- Simpler install instructions in the README and wiki.

## 1.5.0

Crosshair
- Use your own PNG as the crosshair (Crosshair > Quick tools). Confidence ring: green when the tool is sure, red when it is guessing.
- Undo / redo (Ctrl+Z / Ctrl+Y) and Compare before / after.
- Gallery of looks and a Look of the week (Community). Save friends' look codes. New look every day (optional).

Controller
- Per-pad fire button profiles. Rumble test (Xbox pads). Dead zone test. Stick trail and dead-zone ring in the button checker.
- Tweak Zone helper: save (Tweak Zone %, reach) points, see a graph, estimate the % for a reach you want.
- The overlay now says when the controller disconnects or comes back, and reconnects by itself.

Tracking
- F9 now forces a full re-search ("re-lock"). Auto smoothing (optional). If the screen size changes the overlay restarts itself.

App
- Ctrl+K command palette, Ctrl+1..7 for pages, mini status panel, tray menu lists looks, remembers window size and place.
- Smaller window, Larger text and High contrast options. A look code on the clipboard is noticed when you come back to the app.
- Your time: hours today, this week and a day streak (stored on this PC only).
- If the overlay keeps crashing the app offers a prefilled bug report (you press Submit yourself).

Project
- demo.gif in the README, a wiki folder (docs/wiki), issue templates, a release workflow that writes notes and SHA-256 checksums, notes on signing (docs/SIGNING.md) and an experimental installer script (installer/).

## 1.4.0

Smoother
- Motion smoothness (Tracking): the crosshair glides between detections while the stick moves
  (Off / Smooth / Extra). Tests: step jitter 2.9 px -> 0.35 px at 300 px/s, same lag.
- Pages slide in and out together, and pages are built in the background so clicks are instant.

Controller
- New Controller page: live button checker (sticks, triggers, fire), PlayStation / Xbox detection.
- Fire button: RT on Xbox pads, R2 on PlayStation pads (or teach it with "Learn my fire button").
  Turning on "Grow when you fire" shows which trigger is read and how to test it.
- Stick sync and the pad shortcut moved here from Tools and Settings.

New look
- Intro animation ("made by linuxenabled"), "Welcome" for new users and "Welcome back" after
  updates or returns (with your GitHub name when signed in).
- New welcome guide with a side panel, steps and animated changes.
- Crosshair page has tabs: Design, Looks, Per reticle. New Community page.
- Optional GitHub sign-in (name in the sidebar, ties contributions to you). Everything works
  without it.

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
