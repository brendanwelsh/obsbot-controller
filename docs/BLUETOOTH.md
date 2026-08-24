# Using the controller over Bluetooth

The app doesn't care how the controller is connected — SDL presents the same
logical joystick over USB and Bluetooth. Pair it once in Windows and everything
just works, including hot-swapping mid-session (the app handles
connect/disconnect events and re-attaches automatically).

## Pairing the 8BitDo SN30 Pro+ (Windows 11)

The SN30 Pro+ has four modes, chosen by which button you hold with **Start**
when powering on. Pick one and stick with it — each mode shows up as a
different device name:

| Power on with | Mode | Windows sees | Notes |
|---|---|---|---|
| Start + **X** | X-input | "Xbox 360 Controller" | **Recommended.** Best Windows support, triggers work fully |
| Start + **Y** | Switch | "Nintendo Switch Pro Controller" | What you're using now over USB |
| Start + **B** | D-input | "8BitDo SN30 Pro+" | Plain DirectInput |
| Start + **A** | macOS | — | Don't use on Windows |

Steps:

1. Power the controller on in your chosen mode (e.g. hold **Start + X** until
   the LED blinks).
2. Hold the small **pair button** on the top edge (next to the USB-C port) for
   ~2 seconds — the LED blinks rapidly.
3. Windows: **Settings → Bluetooth & devices → Add device → Bluetooth**, pick
   the controller from the list.
4. Done. Run `python -m obsbot_controller --list` — the controller should
   appear. After the first pairing, just powering the controller on reconnects
   it.

All four modes are covered by the bundled profiles (`profiles/`), so the same
sticks/buttons do the same things regardless of mode. If you switch modes and
something maps oddly, run `python -m obsbot_controller --input-test`, note the
axis/button numbers, and adjust the profile (see CONTROLLERS.md).

## Tips

- If the controller was previously paired in a different mode, remove the old
  entry in Windows Bluetooth settings first — stale pairings are the most
  common source of "it won't reconnect".
- Bluetooth adds a few ms of latency vs USB — irrelevant for camera control.
- The controller auto-sleeps after inactivity; press Start to wake it, and the
  app re-attaches automatically within a second.
- USB and Bluetooth can coexist: plugging in the cable while paired simply
  charges it (in most modes) — the input path stays whatever mode you're in.
