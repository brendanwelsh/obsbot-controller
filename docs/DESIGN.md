# Design: production web app + controller stack

Goal: a turnkey, OBSBOT-Center-like control app whose differentiator is
first-class gamepad support, plus an OBS dock. Single Python process; the
tkinter panel and every web surface talk to one worker loop.

## Process architecture

```
worker thread (owns COM + pygame)          UI surfaces (read state, send cmds)
┌─────────────────────────────┐            ┌──────────────────────────────┐
│ ControllerApp.tick @30 Hz   │  telemetry │ tkinter panel (config, bind) │
│  gamepad → camera           │ ─────────► │ web dashboard  /             │
│  calibration state machine  │  commands  │ skin viewer    /viewer       │
│  manual-mode re-assertion   │ ◄───────── │ OBS dock       /obs-dock     │
└─────────────────────────────┘   queue    └──────────────────────────────┘
```

HTTP (webviewer.py, port 8765+, localhost only):
- `GET /state` — full telemetry JSON @ poll rate (axes, buttons, mappings,
  camera position/ranges, mode, presets, calibration step, skin match hint)
- `POST /control` — `{cmd, arg}` → worker command queue. Commands: recenter,
  gimbal_home, zoom_home, ai_toggle, sleep_toggle, ui_move [x,y], ui_zoom v,
  set_zoom units, preset_recall n, preset_save n, calibrate start/cancel,
  set_config {key: value} (speeds, expo, reset behavior)
- `GET /skins-list` — folders under skins/web with skin.json
- static: `/web/*` (app assets), `/skins/*` (skin folders), pages `/`,
  `/viewer`, `/obs-dock`

## Skin system — exact GamepadViewer contract

The renderer reproduces gamepadviewer.com's DOM and runtime behavior so GPV
custom CSS skins work **verbatim** (research: official DOM uses `data-name`
attributes; classes are for skins):

- Root `.controller.custom` (+ `.disconnected` when no pad), containers
  `.triggers/.bumpers/.touchpad/.quadrant.p0/.meta/.arrows/.abxy/.sticks/
  .wheels/.dpad` with the official child spans and `data-name` attrs.
- Buttons: class `pressed` at value>0.25. Analog triggers: inline
  `opacity = value`. Sticks: inline `margin-left/top = ±22px·axis` +
  `rotateX/rotateY` tilt. SDL order is translated to W3C standard order
  (SDL 4=select,5=meta,6=start,7/8=stick-click,9/10=bumpers,11-14=dpad,
  axes 4/5 = analog triggers).
- Skin = folder with `skin.json` `{name, css, match[]}` + CSS + local assets.
  Swap = replace one `<link>` href in place (no navigation), re-fit on load.
- Fit-to-frame: after CSS loads, measure `.controller` box; apply
  `transform: scale(min(cw/w, ch/h))`. vw-unit skins (ds5-white) are viewport
  driven, so the viewer lives in an iframe on the dashboard — the iframe IS
  its viewport, so both px- and vw-based skins fit.

Bundled skins (all GPV-format, local assets):
| folder | source | license |
|---|---|---|
| ds5-white | brendanwelsh/playstation-ds5-white (user's own) | user's |
| elite-2-white | brendanwelsh/elite-series-2-white (user's own) | user's |
| sn30-pro-plus | azzco/gamepadviewer-skins (exact SN30 Pro+ w/ grips) | CC0 |
| sn30-pro | Tamoketh/SN30Pro_GPV (author gave user permission) | permission |

Official gamepadviewer.com artwork is proprietary (per their "Adopt a Skin"
program) — never vendored. Auto-select: skin.json `match` substrings against
the connected pad name; user override persists (localStorage + config).

## Dashboard (/)

Left column (controls): virtual joystick (pointer-drag knob, radial clamp,
sends `ui_move` at 30 Hz, snap-back on release, °/s readout), vertical zoom
slider + hold buttons + 1x/Max, preset tiles P1-P3 (click = recall; save via
hold or save-toggle; tiles show stored pose read from the camera = the same
slots OBSBOT Center shows), recenter/center-pan-tilt/reset-zoom, mode toggle
(Manual vs AI tracking), sleep, position bars. Right column: skin viewer
iframe + skin picker + bindings legend. Settings drawer: speeds, expo,
"recenter also resets zoom" toggle, exit behavior. Calibration wizard modal
(guided: center sticks → deadzone; directional prompts → axis+invert per
control; writes profile JSON).

## Calibration (worker-side state machine)

States: `center` (2 s sampling → per-axis drift → deadzone = max(0.1,
drift·2+0.03)) → `pan` ("push LEFT stick RIGHT") → `tilt` ("push LEFT stick
UP") → `zoom` ("push RIGHT stick UP") → `done` (profile saved). Detection:
axis whose |value−baseline| > 0.6; sign sets `invert` so camera follows the
convention (right = pan right, up = tilt up, up = zoom in). Cancel anytime.
Exposed via telemetry `calibration: {step, prompt}`; driven from tkinter
button or dashboard modal.

## Presets = OBSBOT Center presets

On-device slots 1-3 (the same ones Center displays). Write: framed V3
ADD/UPDATE + RECALL commands. Read: XU flat selectors 12 (occupancy list,
echo-write resets cursor) and 13 (entry cursor: pitch/yaw ×0.01°, zoom ×0.01,
base64 name) — hardware-verified protocol from lxman/obsbot-mcp.

## OBS dock (second repo: obsbot-obs-dock)

A compact page styled to match native OBS (Yami palette, OBS control colors)
served at `/obs-dock`; source of truth lives in `C:\Projects\obsbot-obs-dock`
(own repo, static HTML/CSS/JS hitting this app's HTTP API) with install
README: OBS → Docks → Custom Browser Docks → `http://127.0.0.1:8765/obs-dock`.
The main app bundles a copy so it's turnkey without the second repo.

## Reliability rules (carried forward)

- One-shot camera writes get reverted → continuous assertion for zoom and a
  3 s re-assert loop for manual mode.
- Hot-plug: never re-init the SDL joystick module; controller lock by GUID.
- While asleep, any input wakes. COM lives on the worker thread only.
