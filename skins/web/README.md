# Viewer skins (GamepadViewer CSS format)

The viewer at `/viewer` reproduces gamepadviewer.com's DOM and runtime
behavior exactly, so **GPV custom CSS skins work verbatim**. A skin is a
folder here containing:

```
my-skin/
  skin.json      { "name": "My Skin", "css": "skin.css",
                   "match": ["dualsense"], "credit": "..." }
  skin.css       GPV custom CSS (targets .controller.custom, .custom .button.a, ...)
  *.png / *.svg  assets, referenced with RELATIVE urls in the css
```

- `match`: controller-name substrings for auto-selection (empty = manual only)
- Skins swap in place from the viewer dropdown; a manual pick persists.

## The DOM your CSS targets (GPV-exact)

`.controller.custom` root (+ `.disconnected`), children: `.triggers` >
`.trigger.left/.right` (+ digital `.trigger-button.left/.right`), `.bumpers` >
`.bumper.left/.right`, `.touchpad`, `.quadrant.p0`, `.meta`, `.arrows` >
`.back`/`.start`, `.abxy` > `.button.a/.b/.x/.y`, `.sticks` >
`.stick.left/.right`, `.wheels` > `.wheel.left/.right`, `.dpad` >
`.face.up/.down/.left/.right`, `.fstick`.

Runtime: buttons get class `pressed`; analog triggers get inline
`opacity: <value>`; sticks get inline `margin-left/top` (±22 px) plus a
rotateX/rotateY tilt. Exactly what gamepadviewer.com's tester does.

## Bundled skins

| folder | source | license |
|---|---|---|
| ds5-white | brendanwelsh/playstation-ds5-white (author's own) | see folder |
| elite-2-white | brendanwelsh/elite-series-2-white (author's own) | see folder |
| sn30-pro-plus | azzco/gamepadviewer-skins | CC0 |
| sn30-pro | Tamoketh/SN30Pro_GPV | author permission |

Official gamepadviewer.com skin artwork is proprietary (their "Adopt a Skin"
program sells per-skin rights) and is not included.
