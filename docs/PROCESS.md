# How this was built (2026-07-30)

Build log + technical findings, so future work doesn't re-derive any of it.

## Goal

Control an OBSBOT Tiny 3 with an 8BitDo SN30 Pro+ gamepad on Windows: one
stick pan/tilt, one stick zoom, plus a toggle to shut off the camera's AI
auto-tracking ("controller mode"). Extensible to other controllers.

## Step 1 — how do you even command this camera?

Candidates considered:

1. **OBSBOT Center integrations** (OSC/remote): requires Center running,
   thinly documented. Rejected as primary path.
2. **Standard UVC PTZ controls**: OBSBOT Tiny cameras expose pan/tilt/zoom as
   plain UVC Camera Terminal controls, reachable on Windows via DirectShow
   `IAMCameraControl`. Verified live — works.
3. **Vendor USB extension unit**: the community reverse-engineered the Tiny 2's
   vendor protocol ([lxman/obsbot-mcp PROTOCOL.md](https://github.com/lxman/obsbot-mcp)).
   Verified live that the Tiny 3 speaks the same protocol on the same XU GUID.

The app uses **both**: vendor channel for smooth velocity gimbal moves, AI
toggle, recenter, sleep/wake; standard UVC for zoom and for position readback,
and as a full fallback when no vendor channel exists.

## Step 2 — live findings on the Tiny 3

Probed with throwaway scripts before writing the real app:

- `IAMCameraControl.GetRange`: Pan [-130..130] step 1 (degrees), Tilt
  [-90..90], Zoom [0..100], Roll [-180..180] step 90 (not used). Caps flag 2 =
  manual.
- Pan/tilt absolute sets physically move the gimbal. Position readback is live
  (updates during a slew), not a setpoint echo.
- **Zoom one-shot writes get reverted** within ~1 s (OBSBOT Center and/or
  firmware re-asserts its own state). Writing the target every loop tick wins
  cleanly and ramps smoothly. This shaped the whole zoom design: continuous
  assertion, never one-shot.
- The XU vendor channel accepted frames on the first candidate node
  (KSNODETYPE_DEV_SPECIFIC node, property set = Tiny 2's descriptor GUID
  `{9A1E7291-...EE49}`). `AI_SET_GIM_SPEED` at 30°/s for 1 s moved pan by
  ~20° (firmware ramps acceleration). Sign check confirmed +yaw = view left.

## Step 3 — vendor protocol summary (what protocol.py implements)

60-byte frames to XU selector 2 via `IKsControl.KsProperty`
(`KSPROPERTY_TYPE_SET | KSPROPERTY_TYPE_TOPOLOGY`, `KSP_NODE` with the XU
node id). Frame: `AA 25 | seq u16 | len=12 u16 | crc u16 | 0A | receiver |
cmd u16 | nested payload (len2 u16, crc2 u16, data)`. CRC-16/USB (poly 0xA001
reflected, init/xorout 0xFFFF) over the region with the CRC field zeroed.

Commands used (receiver / cmd / payload):

| Action | recv | cmd | payload |
|---|---|---|---|
| gimbal speed | 0x04 | 0x6484 | roll,pitch,yaw float32 LE, deg/s (wire yaw inverted) |
| gimbal move-to | 0x04 | 0x6444 | roll,pitch,yaw float32 LE, motor degrees |
| recenter | 0x03 | 0x00C3 | 6 zero bytes |
| AI track enable | 0x04 | 0x0584 | subject u32, view u32 (0,0 = human normal) |
| AI track disable | 0x04 | 0x0504 | none |
| cancel group framing | 0x04 | 0x0644 | none |
| wake/sleep | 0x02 | 0xA0C2 | u32: 0 wake, 1 sleep |

Full protocol reference: lxman/obsbot-mcp `PROTOCOL.md` and
`tiny2_specification.md` (Tiny 2, but Tiny 3-compatible per our testing).

## Step 4 — controller input

- `pygame.joystick` (SDL) reads any pad, USB or Bluetooth, same code path.
- **`pygame._sdl2.controller` was tried and hard-crashes** (access violation,
  exit code 5) on pygame 2.6.1 / SDL 2.28.4 / Win11 — avoided.
- SDL's HID drivers expose Switch-Pro-style and XInput pads with the same
  standard axis/button ordering, so one default profile covers most hardware;
  JSON profiles (see CONTROLLERS.md) cover the rest.
- The SN30 Pro+ in Switch mode enumerates as "Nintendo Switch Pro Controller".
  A "Keychron Link" keyboard dongle also enumerates as a joystick — hence the
  `ignore_controllers` config.

## Step 5 — control loop design

30 Hz. Pan/tilt: stick → expo curve → deg/s → `AI_SET_GIM_SPEED` every tick
while deflected, `(0,0)` once on release (UVC absolute integration as
fallback). Zoom: float accumulator integrated by stick velocity, written as
UVC absolute every tick while active (survives Center interference). Idle
resync: positions re-read from the camera when a gesture starts, so AI/Center
moves never cause jumps. Buttons edge-detected; hot-plug via SDL device
events with automatic re-scan.

## Known limitations / future ideas

- Gimbal presets (save/recall slots) exist in the vendor protocol — not mapped
  to buttons yet.
- Vendor GET/readback (framed replies) is unreliable per upstream research;
  we track AI state optimistically (last commanded value).
- If OBSBOT Center's UI is open it may visually disagree about AI state until
  refreshed.
- Linux/macOS: protocol.py is portable; dshow.py would need v4l2/UVC
  equivalents.
