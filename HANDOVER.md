# Fortnite reticle-tracking crosshair overlay — handover

Written 2026-12-11. This file is the full brief. Send it with the code.
`handover_package.md` holds this text **plus** the complete source of both
files, so you can send that one file on its own.

---

## 1. What the tool is

A small Windows tool that draws a crosshair on the **game's own reticle**, not
on the middle of the screen.

Why: in Fortnite's **Tweak Zone** mode the reticle moves away from the screen
middle while the camera stays still. A normal fixed overlay crosshair then
points at the wrong place. This tool captures a small square around the middle
of the screen, finds the white reticle in it, and moves the crosshair to that
point.

It also reads the right stick of a controller and tries to predict where the
reticle will go next, so the crosshair moves with it instead of step by step.

Language: Python 3.12, Windows only. Libraries: `numpy`, `mss`, `tkinter`
(all standard or already installed). No build step. The engine is one file:
`reticle_overlay.py` (about 2800 lines, still runs on its own). Since v1.0.0 the
app window is a second file, `reticle_app.py` (see section 15). The user agreed
to this split; the engine itself must stay one file.

## 2. How to run

```
pip install numpy mss          # once
python reticle_overlay.py      # normal use
python reticle_overlay.py --verbose     # print score/offset each second
python reticle_overlay.py --selftest    # 9 synthetic checks, no window
python reticle_overlay.py --calibrate   # guided record of every reticle
python reticle_overlay.py --padtest 20  # live view of the pad axes
python reticle_overlay.py --detector v2 # old detector, for comparison
python check_detect.py                  # replay 3 old screenshots
```

Hotkeys (they work while the game has focus): **F8** crosshair on/off,
**F9** recenter (new search at the screen middle), **F10** quit.

Window mode: **windowed or borderless**. Exclusive fullscreen hides overlays.
Windows display scaling must be 100%.

## 3. Crosshair colour legend

- **Red** – no reticle found.
- **Yellow** – reticle found and locked, but stick prediction not proven yet.
- **Green** – reticle found and working (fit proven, prediction in use).

## 4. How detection works (detector v3, current)

1. `mss` grabs a 284x284 square at the screen middle (size from `Sizes`;
   `--zone` sets the search radius, default 130 px).
2. `_white_mask` keeps pixels with min channel ≥ `WHITE_MIN` (232) and
   max-min ≤ `WHITE_SPREAD` (30). Fortnite's reticle is pure white; sky,
   grass, trail and HUD are tinted or darker.
3. HUD boxes (`HUD_RECTS`) are masked out: minimap, health/shield, ammo,
   kill feed. The overlay window itself is now **excluded from screen
   capture** (`SetWindowDisplayAffinity` with `WDA_EXCLUDEFROMCAPTURE`) so the
   tool never sees its own crosshair. Before that fix the crosshair covered
   part of the reticle and the center was about 10 px off.
4. `find_reticle` scores candidate centers with `_score`:
   - mirror symmetry left↔right (`sym`) and, in free mode, up↔down (`sym_y`),
   - all 8 angular sectors occupied (`surround`), so a one-sided trail fails,
   - an even radial band (`band`),
   - a dark middle (`hole`), so a center on a line fails,
   - a size window (`min_pixels` … `max_pixels`).
   Free mode (`free=True`) accepts any small symmetric shape: 4-dash cross,
   4-arc ring, square brackets, dot with arcs.
5. Fast path: search only ±20 px around the last good point. Slow path: full
   grid over the zone, keep the 6 best, refine at 1 px steps.
6. Aim dot: when you aim (ADS) some weapons hide the outer reticle and leave
   **one dot of about 4 white pixels**. `_find_dot` looks ±34 px around the
   last point (or the frame middle on a cold start), takes the **smallest**
   isolated white blob (a dash is longer, so it must not win) and puts the
   center on the middle of those dot pixels.
7. `Detector` adds: two-frame agreement (`_agree`), frame difference gating,
   a learned pattern snapshot (`ReticleModel`, `--no-learn` turns it off),
   hold-then-drift after a loss, and a soft score limit that relaxes while
   lost (`MIN_LOCKED` → `MIN_LOST` → `MIN_LOST_LONG`).
8. Stick sync: `Stick` reads XInput first, else the Windows joystick API
   (`winmm.joyGetPosEx`), which is how a PS5 DualSense Edge appears on this
   PC (pad 1, "Microsoft PC-joystick driver", axes **Z and R**). The tool
   learns pixels-per-stick-gain from clean hits, needs `STICK_PROVEN_HITS`
   (60) clean hits and `STICK_FITS` (6) fit updates before it predicts, and
   drops the fit after 3 disagreements beyond `STICK_MISS_PX` (22 px). The
   stick may steer alone for at most `PRED_MAX_FRAMES` (4) frames.

## 5. Measured behaviour (last calibration, 2026-12-11)

7 guided steps, 20 frames each, 284x284, replay of `find_reticle(free, dots)`
chained from the previous hit, score limit 0.40:

| step | found | offset mean (px) | spread (px) | score |
|------|-------|------------------|-------------|-------|
| rifle hip | 20/20 | (+0.4, −0.5) | (0.5, 0.3) | 0.95–1.00 |
| rifle aim | 20/20 | (−0.5, −0.5) | (0.0, 0.0) | 0.55 (dot) |
| shotgun hip | 20/20 | (−0.8, −0.1) | (0.4, 0.4) | 0.85–0.94 |
| shotgun aim | 20/20 | (+0.4, −0.1) | (0.5, 0.4) | 0.96–1.00 |
| other hip | 20/20 | (+0.4, −0.1) | (0.5, 0.4) | 0.79–1.00 |
| other aim | 20/20 | (−0.5, −0.5) | (0.0, 0.0) | 0.55 (dot) |
| pickaxe | 0/20 | – | – | none |

`python reticle_overlay.py --selftest` = 9/9 PASS. `check_detect.py` exit 0.

Reticle shape measured from real frames: hip cross dashes at radius 20–26 px,
2 px thick; ADS cross dashes at radius ≈ 11 px; ADS ring radius ≈ 12 px;
ADS dot = 4 white pixels.

**Key fact for the aim (ADS) state.** When aiming, Fortnite blends the outer
reticle into the background. On the recorded aim frames the dashes are a faint
teal, about RGB (70, 175, 155) with a channel spread near 100, and the whole
frame holds only **4 pure-white pixels**: the centre dot, (248, 250, 248), at
radius about 11 px dashes around it. So a lower white limit cannot help — it
would pass the teal grass too. The aim point must come from the dot alone,
which is what `_find_dot` does. Do not "fix" this by lowering `WHITE_MIN`.

The pickaxe finds nothing. That is probably correct (no reticle, only the
swing trail), but it is not proven.

## 6. Known problems and open questions

1. **No live-match test by the assistant.** Nobody has watched the crosshair
   follow the reticle in a real match since the last changes. First job: run
   `--verbose`, play a match, read the log.
2. **Pickaxe step finds nothing** (see above).
2a. **Aim state rests on 4 pixels.** The outer reticle is not white while
   aiming (see section 5). The dot score is fixed at `DOT_SCORE` 0.55, so
   there is no confidence signal: a bright 4-pixel speck in the scene (a
   white pixel of smoke, snow or a highlight) scores the same as the dot.
   A two-frame check helps but the dot path is the weakest link.
3. **Pattern learning can learn the wrong thing.** `ReticleModel` saves the
   shape of whatever scores above `LEARN_SCORE` (0.68). On the desktop, white
   window text can become the pattern. It is off in tests (`--no-learn`).
4. **Stick prediction may not be linear.** Fortnite applies its own
   acceleration and response curve. A straight pixel-per-stick gain is an
   approximation. It is gated (60 hits, 3-strike drop) but never measured
   against real camera movement.
5. **Cold start while aiming** only works because `_find_dot` falls back to
   the frame middle; the search radius there is `sz.dot_r` (34 px).
6. **Zone is manual.** `--zone 130` must be at least as big as the furthest
   the reticle leaves the middle, or tracking is lost at the edge.
7. **Fixed 1080p design.** `Sizes` scales with screen height, but `HUD_RECTS`
   are 1080p numbers, and nothing reads the Windows DPI setting.
8. **CPU cost not measured.** A full slow-path search covers the whole zone
   at every frame while lost.
9. **Old detector v2 is only for comparison.** Do not improve it; keep it
   working as `--detector v2`.
10. **No config file.** Every setting is a constant or a CLI flag.

## 7. Suggested work, in order

1. Read a `--verbose` log from a real match and fix what fails (the log line
   `max N px` tells you the largest reticle distance seen, so it also sets
   `--zone`).
2. Make the aim-dot path solid: per-weapon dot size, keep the dot when the
   outer reticle is also visible, sub-pixel refinement (started).
3. Guard pattern learning: only save a pattern while the shape score is high
   **and** the reticle has moved and followed the stick, so desktop text is
   never learned.
4. Save settings to a small JSON file next to the script: zone, offsets,
   stick gain, learned pattern.
5. Add a debug window (second tk window) that shows the captured square, the
   white mask and the chosen center. This makes every tuning change visible.
6. Measure CPU and frame rate, then cut work on the slow path.
7. Only then touch stick prediction: log predicted vs real position, plot the
   error, and keep the 3-strike drop.

## 8. Rules that must not change

- Game reticle stays **ON** (Game UI > Reticle). With it off there is nothing
  to find.
- Windowed or borderless fullscreen only.
- Not for ranked or tournaments. It is third-party software.
- Keep it flat: Python + numpy + mss + tkinter. No compiled parts.
- Keep `--detector v2` working, the owner compares the two in a match.
- Keep the red / yellow / green crosshair colour code.
- Keep the guided calibration (`--calibrate`, grey "get ready" wait then red
  "RECORDING" step). The owner uses it to send fresh frames.
- Do not make the tool send data anywhere, and do not make it play the game
  for the owner. It only draws a crosshair.

## 9. Prompt to give the model

> You are taking over a Windows Python tool: `reticle_overlay.py`. Read
> `HANDOVER.md` first, then the whole file. It draws a crosshair on the
> Fortnite Tweak Zone reticle, which moves away from the screen middle.
>
> It already works on recorded frames: 20/20 hits on hip fire, aim and
> shotgun steps, about 0.5 px offset, `--selftest` 9/9 PASS. The open problem
> is live play: the owner says the crosshair does not stay on the reticle.
> See section 6 of `HANDOVER.md` for the full list of gaps.
>
> Your job, in this order:
> 1. Read the code and describe the pipeline back in 10 lines, so I can check
>    you understood it. Name the exact functions you rely on.
> 2. Find why the crosshair would sit beside the reticle or lose it in a real
>    match, using the recorded frames in `samples/` as ground truth. Do not
>    guess: write a small replay script that runs the real detector over the
>    frames and prints found/offset/score per step.
> 3. Fix the cause with the smallest change, and keep `--selftest` and
>    `check_detect.py` passing. Give me the exact commands to run and the
>    numbers before and after.
> 4. Then improve, one item at a time, in the order of section 7 of
>    `HANDOVER.md`. Do not do all of them at once, and do not refactor the
>    file into modules.
>
> Rules: Python 3.12, Windows, only numpy + mss + tkinter. Keep `--detector
> v2` working. Keep the red/yellow/green colour code and the `--calibrate`
> flow. Do not add anything that sends data off the PC. Ask me for a fresh
> `--verbose` log or a new `--calibrate` run when you need real frames.
> Reply in short, simple sentences.

## 10. What the owner should send

1. `handover_package.md` — this text and all the source in one file.
2. `reticle_handover.zip` — the same, plus `samples/` (14 PNG frames of the
   seven reticle states and the old screenshots). Images matter: the detector
   is tuned against them.
3. A `--verbose` log from one match, if they have one.


## 11. Update 2026-12-11 (after live matches)

- Live frames (`snaps/`) showed the pickaxe/melee reticle is a thin grey `( . )`
  with pixels near (236,230,229), (211,215,212) over grass. `WHITE_MIN` 232
  missed it, which is why it was "lost" most of the time. `WHITE_MIN` is now
  205. The `pickaxe` sample step DOES have a reticle (section 5 was wrong).
- Fresh searches lean towards the screen middle (`prior_factor`, 90 px scale).
- Pattern learning is off by default (`--learn` turns it on).
- Stick fit learns only from shape hits, not from aim-dot hits.
- New: `start_overlay.bat`, `--log` (reticle_log.txt), F7 / auto debug pictures
  in `snaps/`, `replay_samples.py`, `sweep_threshold.py`, `test_self_capture.py`.
- Match 3: some aim reticles are a 2x2 centre dot plus 4 diagonal dashes about
  33 px out. The shape score for that is only ~0.49, so lone white lines won.
  `_find_dot_ring` finds a small isolated dot with dashes in all four quarters
  (mirrored through the dot) and returns it first. Full search grid is 5 px
  (was 4): cold search 38 ms -> 24 ms on recorded frames.
- `bench_frames.py` prints hits and timing for every recorded frame.
- Match 4: found 64% of log samples (match 1: 23%). Misses left were screens with
  no reticle (skydive, inventory, social panel, scope). One real bug: when the
  search is anchored (last hit or stick prediction) a piece of the `( . )`
  brackets near the anchor beat the true centre. `find_reticle` now re-runs a
  fresh search when a tracked hit scores under `STRONG_HIT` (0.75) and keeps the
  better one. Recovery test: 114 of 116 wrong-anchor tries give the true centre.
- Stick fit is proven then dropped every few seconds (~14 times in match 4).
  Stick prediction is the next thing to judge: it may be worth disabling.
- Match 5 (trace, 10k frames): stick -> reticle offset is LINEAR with no lag
  (gain ~21 px x, ~25 px y per full stick; rmse 3.4/4.3 px; curves add nothing).
  The live hint had median error 1.6 px and never >22 px. The "fit dropped"
  events were all caused by weak lone-dot hits (score 0.55) on frames with no
  real reticle. Fix: `_follow_check` ignores weak dot hits, and `detect` rejects
  a lone dot >22 px from the hint while the stick is pushed. `analyze_trace.py`
  repeats this analysis on `reticle_trace.csv`.
- Zone/speed: measured real offsets (trace, 5800 hits): reticle stays within
  ~25-30 px of the middle at full stick; far hits (>40 px, 1.7%) were junk, mostly
  with the stick at rest. Default zone is now 70 (`DEFAULT_ZONE`), capture margin
  40 px, pixel list kept 34 px beyond the zone. Cold search 27 ms -> ~8 ms.
- Two passes: `find_reticle` tries `WHITE_STRICT` (232) first and only tries the
  loose `WHITE_MIN` (205) if the strict result is missing or under `STRONG_HIT`.
  Needed because 205 alone spoils a pure-white reticle over bright scenery
  (check_detect img2) while 232 alone misses the thin grey `( . )` over grass.
- Known gap: red-dot / optical scopes show a YELLOW reticle inside the scope
  (no white reticle). It also moves with the stick (about +16 px seen). Not
  tracked yet; the crosshair goes red and drifts home to the screen middle.
- Scope support (match 6 snaps): the red-dot scope draws an ORANGE reticle
  (caret `^`, two tiny carets, a vertical stem 50-90 px under the tip, side
  bars). The owner wants the caret TIP tracked. `_find_scope` finds a thin
  orange caret with a stem under it (thin lines only; solid orange areas are
  removed by `_thin`). It runs from `find_reticle` only when the white result is
  missing or under `STRONG_HIT`, and sets `KIND[0] = "scope"`. Scope hits do not
  feed the stick fit. Tested on 6 scope frames (tip right on the apex; one at
  +16 px) and 43 non-scope frames (no false hits). Zone default is 90 because the
  scope tip was seen up to ~60 px from the middle. selftest case 9 covers it.
- Match 7 (with scope): found 83% of log samples, 88% of 18k trace frames,
  median 121 fps, 2 stick-fit drops. Lost snaps: 3 were bus / loading screens
  (correct), 1 was a faint beige `+` of four small dashes (about (165,130,105)
  over brown ground, low contrast, probably the bow reticle) that no mask sees.
  Rare in play; a local-contrast pass would be the way if it matters.
  Slow stretches (40-80 ms) only at match start (bus, loading), not in play.

## 12. Update (faint reticle + smoothness)

- Faint reticle (the bow's four-dash `+`, white at ~40% opacity): `_faint_mask`
  keeps pixels whose three channels all rose by the same fraction of their
  headroom over the local 9x9 mean (a see-through white overlay signature; shading
  and texture do not have it). `FAINT_SCORE` 0.85. Found on both recorded bow
  frames (113540, 121827), no false hits on the other 47 frames.
- `find_reticle` order: strict white, loose white, scope caret, faint cross. If the
  last hit was a scope or faint one (`PREV`), that kind is tried first. Weak hits
  (score < `STRONG_HIT`) are double-checked / other kinds are tried only every
  `RECHECK_EVERY` (8th) frame; with no hit at all they are tried every frame.
- Cost: steady locked detect mean 18.7 -> 12.6 ms (max 71 -> 55 ms) on recorded
  frames; wrong-start recovery within 8 frames 150 / 152.
- Smoothness: `Smoother` (1 euro filter, `SMOOTH_FC/BETA/DC`) replaces the old
  `SMOOTHING` constant. Simulated stick flicks: resting jitter 0.83 -> 0.26 px,
  rms error 0.57 -> 0.40 px. `--raw` turns it off. Overlay: `timeBeginPeriod(1)`,
  3 ms tick, redraw only when the crosshair moved >= 0.25 px. When no reticle for
  over `LONG_LOST_FRAMES` (90) the search sleeps `LONG_LOST_SLEEP` (30 ms) per loop.
- Trace now also logs `kind` (white / scope / faint) and `ms` per frame.
- Benchmarks: `bench_steady.py` (locked cost), `bench_frames.py` (hits+timing),
  `sweep_threshold.py`, `analyze_trace.py`. Smoke-test pictures live in
  `snaps_smoketest/` and are ignored by the benchmarks.

## 13. Update (crosshair training shots)

- User supplied 17 full-screen creative-mode shots (`crosshair_train_shots/`) of
  many weapons, all with the reticle at screen middle. `offset_test.py FOLDER`
  crops each around a fake offset (6 shifts) to test tracking; `crosshair_train_check.py
  FOLDER` lists hits and writes `_sheet.png`.
- New kind `"warm"` (`_warm_mask`, `_try_warm`): orange / salmon sights (holo ring,
  red-dot scope, orange bracket reticles). Gates: warm pixels 6..`WARM_MAX`(900) (gold
  medal pop-ups have 2600+, they were false hits without the cap); lone blob only
  if <= `WARM_DOT_MAX`(150) warm pixels; score >= `WARM_SCORE` 0.55.
- Result on the shifted-crop test: 81/102 -> 92/102. Old recorded frames unchanged
  (white 31, scope 6, faint 2, none 14). Selftest, check_detect pass.
- Still weak: frame 123443517 (tiny 3-dot reticle between two tall brackets; found
  ~5 px off at 0.55), shifts >=40 px on holo / bracket / grey cross (outside the
  normal 25-30 px stray).

## 14. Update (creative session with the new reticles)

- Live trace (5.9k frames): white 4143, warm 1233, none 507, faint 14, scope 14;
  detect mean 9.0 ms, p95 40 ms. User saw 2 wrong spots (snaps_match8):
  1. orange-bracket reticle: stuck ~20 px off for a moment; offline it recovers in
     1 frame (weak 0.55 hit, full re-search only every 8th frame). Not changed.
  2. dot + two slanted dashes above + tick below: tracker sat on the tick (~10 px
     low). New `_find_dot_tri` (called after `_find_dot_ring`) returns the dot,
     score 0.78. Shifted-crop test 92 -> 98 of 102. Old frames unchanged.


## 15. Update (v1.0.0: the full app)

The user asked for a full modern app. The engine stays one file; the window is
`reticle_app.py` (launched by `ReticleApp.pyw`, no console). Both are plain tkinter,
numpy, mss (Pillow only in test scripts).

How they talk (files next to the program, no network, no shared memory):
- `settings.json`: the app writes it, the overlay reloads it when its mtime changes
  (about every 0.4 s). `Config`, `DEFAULTS`, `PRESETS`, `sanitize*` live in the engine.
  Crosshair style / look / opacity, smoothing, lead, fps cap, fast recheck, idle,
  focus pause, fps readout, toasts apply live. `zone` and `use_stick` need a restart
  (the app restarts the overlay itself).
- `status.json`: written by the overlay twice a second (status, fps, ms, kind, tracking
  quality, stick proven, game running / focused, pid). The app treats it as stale after
  2.5 s. `--status` turns it on; the app passes it.
- `cmd.txt` (words: snap recenter toggle quit) and `stop.flag`: how the app controls
  a running overlay. A second overlay is refused by a named mutex (exit code 3).
- `--settings FILE`, `--calibrate-stick [SECONDS]`, `--version`, `--allow-multiple`.

Engine additions: crosshair `Drawer` / `style_prims` (7 shapes, outline, custom or
status colour, opacity); on-screen toasts and fps readout (canvas text, hidden from
capture like the crosshair); `Smoother` strength from settings; latency lead (stick
speed * `lead_ms` through the fitted gain, capped 12 px); `FORCE` = fast recheck of a
weak hit while the stick is pushed or the hit jumped; `LASTKIND` / `MEMORY_ON` =
reticle memory (try the last kind first, also after a loss; off in tests); idle
throttle (30 ms after 90 lost frames, 100 ms after 600); `fps_cap`; pause when the
game is running but another window has focus (`game_running`, `foreground_exe`,
`is_game_exe`); stick calibration (`fit_stick_calibration`, separate x / y gain, dead
zone, saved in settings, preloaded as a proven fit only when error <= 6 px; the
follow check still drops it at once if wrong); log rotation into `logs/` (6 kept);
hotkey F6 cycles the look. `RETICLE_SHOW_IN_CAPTURE=1` is a test switch so a screenshot
can see the overlay.

App: custom canvas widgets (Button, Toggle, Slider, Segmented, PresetCard, Nav) with
easing animations; pages slide in; live `Scene` preview reuses the engine `Drawer`.
Update check: opt-in, one GET to api.github.com/repos/OWNER/NAME/releases/latest, no
user data, never installs. `python reticle_app.py --shots DIR` saves a screenshot of
every page (test aid).

Tests: `python run_tests.py` (12 checks, about 25 s). Baseline of the recorded frames
is `tests_baseline.json` (`--update-baseline` after adding frames on purpose).
`.gitignore` keeps settings, logs, reports, debug pictures, the user's gameplay
screenshots and the large `_wide` pictures out of git.


## 16. Version 1.2.0 additions

- New files: `contribute.py` (GitHub device-flow sign-in, DPAPI-encrypted token, builds and
  posts a public issue with pictures as base64 comments), `tray.py` (ctypes tray icon),
  `tools/` (all helper scripts, they add the root to sys.path), `docs/OWNER_SETUP.md`,
  `.github/workflows/` (tests, contribution triage / silent block list).
- The rule "nothing leaves the PC" now has two opt-in exceptions, both started by a user click:
  the update check (api.github.com) and Tools > Contribute. Do not add any other network use.
- Engine: hotkeys and a pad combo come from settings; `kind_looks` swaps the look per reticle
  kind (temporary, `Config.kind_style`, never saved); `outline_auto` uses mean brightness of the
  capture; `pulse` reads the mouse button / right trigger; lost reasons via `WARM_BIG`;
  calibration is stored with `screen_h` and ignored if the screen size differs.
- App: themes (`apply_theme`), `Cycle` button, review-misses dialog (writes
  `labeled_frames/`), the crash restart logic (`engine_crashed`), backups (`make_backup`,
  `restore_backup`), the welcome wizard and what's-new window.
- `run_tests.py --offline` is what GitHub Actions runs (no screen needed).
- Not done: single-exe build, teach-a-new-reticle learning, flick prediction, fix for the 4
  remaining >=40 px offset misses.

## 17. Versions 1.4.0 and 1.5.0 additions

- **Glide** (engine): moves the crosshair between detections; `tracking.glide` off/smooth/extra.
- **Fire input**: `Stick.trigger(fire)`, `learn_fire`, `fire` plus per-pad `fire_profiles` (key = pad name), `fire_for(cfg, stick)`.
- **Pages**: Home, Crosshair (tabs Design / Looks / Per reticle), Controller, Tracking, Tools, Community, Settings. Never assign `self.pad` in the App (it is a method); the Stick object is `self.padobj`.
- **Intro/splash** `show_splash`, `greeting()`; setting `app.intro`. New wizard `show_wizard` (side panel, 5 steps).
- **GitHub sign-in** is optional (device flow in `contribute.py`); account chip in the sidebar; `set_account`.
- **1.5.0 engine**: style keys `confidence` and `image` (PNG file name inside `crosshairs/`, shape "image"); `Drawer.draw(x, y, color, conf)`; `Stick.connected()/rumble()`; pad connect/disconnect toasts and re-scan; screen-size watch (exit code 4 = restart me); F9 recenter sets `FORCE`; `tracking.smooth_auto`; `auto_strength`.
- **1.5.0 app**: undo/redo/compare (`push_undo`), command palette `open_palette` (Ctrl+K), mini panel, stats in `stats.json` (not in settings), friends/gallery (`looks/gallery.json`, made by `tools/make_gallery.py`), Tweak Zone helper (`tweak_history`), accessibility settings, remembered window geometry.
- Still open: language options, upvotes on looks, drag-and-drop of look codes, learning reticles by name, a real installer (see `installer/`), code signing (`docs/SIGNING.md`).
- Do not delete the user's `settings.json` while testing. Tests should point `eng.Config.__init__.__defaults__` at a temp path (see `_tmp/feat_t.py`).
