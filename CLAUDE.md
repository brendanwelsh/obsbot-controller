# obsbot-controller

Gamepad control for OBSBOT Tiny-series PTZ webcams on Windows. Python 3.12,
no build step, no tests yet. Run everything from the project root.

## Commands

```powershell
python -m obsbot_controller               # tkinter control panel (default)
python -m obsbot_controller --cli         # console control loop
python -m obsbot_controller --list        # enumerate cameras/controllers
python -m obsbot_controller --test        # camera self-test (moves gimbal ~1 degree)
python -m obsbot_controller --input-test  # live gamepad values
pip install -r requirements.txt           # pygame, comtypes, pygrabber
```

## Architecture

Two independent USB control channels to the camera, both through one
DirectShow filter bound in `dshow.py`:

1. **Standard UVC** (`IAMCameraControl`): absolute pan (±130°), tilt (±90°),
   zoom (0–100). Works on any UVC PTZ camera. Fallback path.
2. **Vendor extension unit** (`IKsControl.KsProperty` on the XU topology node,
   property-set GUID `{9A1E7291-6843-4683-6D92-39BC7906EE49}`, selector 2):
   60-byte CRC-framed commands (`protocol.py`) for velocity gimbal moves,
   AI-tracking toggle, recenter, sleep/wake. Protocol reverse-engineered from
   the Tiny 2 (github.com/lxman/obsbot-mcp PROTOCOL.md), verified on Tiny 3.

Module map:
- `protocol.py` — pure functions: CRC-16/USB, V3 frame builder, command encoders
- `dshow.py` — all COM/ctypes plumbing (comtypes + pygrabber device enum)
- `camera.py` — `ObsbotCamera`: both channels + capability detection + `self_test()`
- `gamepad.py` — pygame joystick wrapper, hot-plug, deadzone/trigger normalization
- `profiles.py` — JSON controller profiles from `profiles/`, matched by joystick name
- `app.py` — `ControllerApp` 30 Hz loop + `Config` (from `config.json`).
  UI integration: `commands` queue in, `telemetry` dict out, `stop_requested`.
- `ui.py` — tkinter panel; worker thread owns ALL COM + pygame state (and must
  call comtypes.CoInitialize — COM is per-thread), the UI thread only touches
  the queue/telemetry/stop flag. Live controls display + in-app binding.
- `webviewer.py` — HTTP server (always on, port 8765+, localhost): /state
  (full telemetry), POST /control (whitelisted commands -> worker queue),
  pages / (dashboard SPA), /viewer (skin viewer), /obs-dock (OBS-styled dock),
  static /web/* + /skins/*.
- `web/` — renderer.js (GPV-exact DOM/behavior so GamepadViewer CSS skins
  work verbatim; SDL->W3C index translation lives here), viewer.html,
  index.html + app.js + app.css (dashboard: virtual joystick, presets,
  settings, calibration modal), obsdock.html (also mirrored in the
  C:\Projects\obsbot-obs-dock repo).
- Presets: app-side presets.json is the source of truth (Tiny 3 firmware
  ACKs but ignores third-party preset WRITES; reads of Center-created slots
  work via XU flat selectors 12/13 — see camera.preset_list). Recall =
  absolute UVC moves re-asserted by _pump_recall until arrival (verified
  round-trip within 1 degree).
- Calibration: worker-side state machine in app.py (_handle_calibration) —
  deadzone sampling then directional prompts; saves into the active profile.
- `__main__.py` — argparse CLI (UI is the default entry)

Controller lock: `config.controller` is null (first pad), a name substring,
or `{name, guid}` (guid wins — needed because an 8BitDo in X-input mode and a
real Xbox pad share a name). When the locked pad is absent the app WAITS; it
never falls back to another controller. The UI dropdown writes this back to
config.json.

## Hardware facts (verified live on this machine's Tiny 3, 2026-07-30)

- Camera enumerates as "OBSBOT Tiny 3 StreamCamera"; skip "Virtual" devices.
- Vendor sign conventions: +yaw pans view LEFT (protocol.py already negates on
  encode so callers pass "+ = left"); +pitch tilts DOWN. UVC tilt + = up.
- Single UVC zoom writes get reverted (by OBSBOT Center and/or firmware);
  **continuous assertion at the loop rate wins**. Never rely on one-shot zoom.
- `pygame._sdl2.controller` hard-crashes (exit code 5) on this setup — use
  `pygame.joystick` only.
- The user's 8BitDo SN30 Pro+ in Switch mode enumerates as "Nintendo Switch
  Pro Controller" (6 axes, 20 buttons); SDL exposes standard axis/button order
  (0=LX 1=LY 2=RX 3=RY 4=LT 5=RT; buttons 0=south 1=east 3=north ... 11-14=dpad).
- "Keychron Link" enumerates as a joystick; it's a keyboard dongle — ignored
  via `config.json`.
- `pygame.joystick.quit()` + `init()` re-fires JOYDEVICEADDED for every
  device. Never re-init the module to rescan (it turned every poll into a
  rescan and ate all input); `get_count()` is live while events are pumped.
- A DualSense is also sometimes connected; the app takes the first
  non-ignored pad, so which one is "active" depends on connection order.
- Sleep UX: while the camera sleeps, ANY input wakes it (a sleeping camera
  must never look like a dead app — this was a real support incident).
- Dumb mode: the firmware/Center re-enables tracking behind our back and the
  camera "keeps recentering" (another real incident). `disable_all_auto()`
  (cancel target + cancel group + auto-zoom off + AI engine off) is re-sent
  every 3 s while dumb mode is on. One-shot disables are NOT sufficient.

## Conventions

- User-facing console strings: ASCII only (cp1252 console mangles em dashes).
- COM calls raise `comtypes.COMError`; camera-facing code catches it and
  degrades (vendor channel optional, `has_vendor_channel`).
- Profiles map *actions* (pan/tilt/zoom/recenter/...) to axis/button indices;
  add controllers by adding JSON to `profiles/`, never by editing code.
- Speed limits and stick response live in `config.json`, not constants.
