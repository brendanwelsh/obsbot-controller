# Adding / remapping controllers

Controllers are described by JSON profiles in `profiles/`. The app picks a
profile by matching the joystick's name against each profile's `match` list;
if nothing matches, the `"*"` fallback profile (`default.json`) is used. Most
modern pads (Xbox, PlayStation, Switch Pro, 8BitDo) follow SDL's standard
axis/button order, so the fallback usually just works.

## Anatomy of a profile

```json
{
  "name": "My Pad",
  "match": ["substring of joystick name", "another name"],
  "axes": {
    "pan": 0,                 // left stick X
    "tilt": 1,                // left stick Y
    "zoom": 3,                // right stick Y
    "zoom_out_trigger": 4,    // left trigger (optional)
    "zoom_in_trigger": 5      // right trigger (optional)
  },
  "invert": { "pan": false, "tilt": false, "zoom": false },
  "buttons": {
    "recenter": 0,            // A / south
    "ai_toggle": 1,           // B / east   — toggles "controller mode"
    "sleep_toggle": 3,        // Y / north
    "slow": 9,                // LB — hold for fine movement
    "fast": 10,               // RB — hold for fast movement
    "zoom_in": 11,            // D-pad up (optional)
    "zoom_out": 12            // D-pad down (optional)
  },
  "deadzone": 0.15,
  "trigger_rest": -1.0        // what the trigger axis reads when released
}
```

Every action is optional — omit what your controller doesn't have.

## Recipe for a new controller

1. Plug it in (or pair it) and run:
   `python -m obsbot_controller --list`
   Note the exact joystick name.
2. Run `python -m obsbot_controller --input-test`. Move each stick and press
   each button; the display shows which axis/button number changes.
3. Copy `profiles/default.json` to `profiles/my-pad.json`, set `name`, put the
   joystick name (or a unique substring of it) in `match`, and fill in the
   numbers you observed.
4. Run `python -m obsbot_controller --list` again — the `active:` line should
   show your new profile.

Direction conventions (flip with `invert` if your pad differs):

- pan: stick right = camera pans right
- tilt: stick up = camera tilts up
- zoom: stick up = zoom in

## SDL standard reference (what default.json assumes)

Axes: 0 = left X, 1 = left Y, 2 = right X, 3 = right Y, 4 = left trigger,
5 = right trigger (rest at -1).

Buttons: 0 = south (A), 1 = east (B), 2 = west (X), 3 = north (Y), 4 = back,
5 = guide, 6 = start, 7 = left stick click, 8 = right stick click, 9 = LB,
10 = RB, 11–14 = D-pad up/down/left/right.

Heads-up on Nintendo-style pads: SDL numbers buttons by *position*, not label —
button 0 is the bottom button, which Nintendo prints as "B". The profiles here
use positions, so muscle memory ("bottom button recenters") is consistent
across controllers even when the printed letters differ.
