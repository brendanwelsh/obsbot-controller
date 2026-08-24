"""Tkinter control panel.

The camera + gamepad loop runs in a worker thread (it owns all COM and pygame
state — COM is explicitly initialized there); the UI thread reads
``app.telemetry`` and pushes commands through ``app.commands``. Nothing else
crosses the thread boundary.
"""
from __future__ import annotations

import subprocess
import sys
import threading
import tkinter as tk
from tkinter import ttk
from pathlib import Path

from .app import Config, ControllerApp

AUTO_LABEL = "Auto (first available)"

AXIS_ROWS = [
    ("pan", "Pan"),
    ("tilt", "Tilt"),
    ("zoom", "Zoom (stick)"),
    ("zoom_out_trigger", "Zoom out (analog trigger)"),
    ("zoom_in_trigger", "Zoom in (analog trigger)"),
]
BUTTON_ROWS = [
    ("recenter", "Recenter gimbal + zoom"),
    ("gimbal_home", "Center pan/tilt (stick click)"),
    ("zoom_home", "Reset zoom (stick click)"),
    ("ai_toggle", "Toggle manual / AI tracking"),
    ("sleep_toggle", "Sleep / wake camera"),
    ("slow", "Precision speed (hold)"),
    ("fast", "Turbo speed (hold)"),
    ("zoom_full_in", "Zoom all the way in"),
    ("zoom_full_out", "Zoom all the way out"),
    ("preset_1", "Preset 1  tap=go, hold=save"),
    ("preset_2", "Preset 2  tap=go, hold=save"),
    ("preset_3", "Preset 3  tap=go, hold=save"),
]

ACTIVE = "#1a7f37"
IDLE = "#999999"
BINDING = "#b06000"

# Friendly names for SDL-standard indices ("btn 1" means nothing to a human).
# SDL numbers buttons by POSITION; the printed letter depends on the pad:
# Nintendo/8BitDo SNES layout prints B on the south button, Xbox prints A.
BTN_NAMES_STD = {0: "A/South", 1: "B/East", 2: "X/West", 3: "Y/North",
                 4: "Select", 5: "Home", 6: "Start", 7: "L3", 8: "R3",
                 9: "L/LB", 10: "R/RB", 11: "D-Up", 12: "D-Down",
                 13: "D-Left", 14: "D-Right"}
BTN_NAMES_NIN = {0: "B (south)", 1: "A (east)", 2: "Y (west)", 3: "X (north)",
                 4: "Select/-", 5: "Home", 6: "Start/+", 7: "L3", 8: "R3",
                 9: "L", 10: "R", 11: "D-Up", 12: "D-Down",
                 13: "D-Left", 14: "D-Right"}
AXIS_NAMES = {0: "LStick X", 1: "LStick Y", 2: "RStick X", 3: "RStick Y",
              4: "ZL/LT", 5: "ZR/RT"}


def is_nintendo_layout(controller_name: str) -> bool:
    name = (controller_name or "").lower()
    return any(k in name for k in ("nintendo", "switch", "8bitdo", "snes"))


def btn_label(idx: int, nintendo: bool = False) -> str:
    names = BTN_NAMES_NIN if nintendo else BTN_NAMES_STD
    return f"{names.get(idx, f'btn {idx}')} (b{idx})"


def axis_label(idx: int) -> str:
    return f"{AXIS_NAMES.get(idx, f'axis {idx}')} (a{idx})"


def launch_ui(cfg: Config, config_path: Path,
              camera_match: str | None = None) -> int:
    holder: dict = {}

    def worker():
        import comtypes
        comtypes.CoInitialize()  # this thread owns all COM objects
        try:
            app = ControllerApp(cfg, camera_match=camera_match,
                                config_path=config_path)
            holder["app"] = app
            app.run(quiet=True)
        except Exception as e:  # surfaced in the UI status line
            holder["error"] = str(e)
        finally:
            comtypes.CoUninitialize()

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()

    # Start the viewer web server immediately so OBS browser sources work
    # without opening the viewer window first.
    from .webviewer import ensure_server
    ensure_server(holder)

    root = tk.Tk()
    root.title("OBSBOT Controller")
    root.minsize(520, 800)
    root.columnconfigure(0, weight=1)

    pad_opts = {"padx": 10, "pady": 4, "sticky": "ew"}

    def send(cmd, arg=None):
        app = holder.get("app")
        if app:
            app.commands.put((cmd, arg))

    def open_viewer(holder: dict):
        from .webviewer import ensure_server
        port = ensure_server(holder)
        url = f"http://127.0.0.1:{port}/"
        try:
            import webview  # noqa: F401 — only checking availability
            subprocess.Popen([sys.executable, "-m", "obsbot_controller",
                              "--viewer-window", "--port", str(port)])
        except ImportError:
            import webbrowser
            webbrowser.open(url)

    # -- camera header -------------------------------------------------------
    cam_label = ttk.Label(root, text="connecting to camera...",
                          font=("Segoe UI", 11, "bold"))
    cam_label.grid(row=0, column=0, **pad_opts)

    # -- controller picker ---------------------------------------------------
    picker = ttk.LabelFrame(root, text="Controller")
    picker.grid(row=1, column=0, **pad_opts)
    picker.columnconfigure(0, weight=1)
    combo = ttk.Combobox(picker, state="readonly", values=[AUTO_LABEL])
    combo.grid(row=0, column=0, padx=8, pady=6, sticky="ew")
    pad_status = ttk.Label(picker, text="...")
    pad_status.grid(row=1, column=0, padx=8, pady=(0, 6), sticky="w")
    combo_pads: list[dict] = []

    def on_pick(_event=None):
        idx = combo.current()
        if idx <= 0:
            send("set_controller", None)
        else:
            p = combo_pads[idx - 1]
            send("set_controller", {"name": p["name"], "guid": p["guid"]})

    combo.bind("<<ComboboxSelected>>", on_pick)

    # -- quick actions -------------------------------------------------------
    actions = ttk.Frame(root)
    actions.grid(row=2, column=0, **pad_opts)
    for c in range(3):
        actions.columnconfigure(c, weight=1)
    ttk.Button(actions, text="Recenter",
               command=lambda: send("recenter")).grid(
        row=0, column=0, padx=4, sticky="ew")
    mode_btn = ttk.Button(actions, text="Mode: ...",
                          command=lambda: send("ai_toggle"))
    mode_btn.grid(row=0, column=1, padx=4, sticky="ew")
    sleep_btn = ttk.Button(actions, text="Sleep",
                           command=lambda: send("sleep_toggle"))
    sleep_btn.grid(row=0, column=2, padx=4, sticky="ew")
    ttk.Button(actions, text="Open Dashboard",
               command=lambda: open_viewer(holder)).grid(
        row=1, column=0, columnspan=2, padx=4, pady=(4, 0), sticky="ew")
    ttk.Button(actions, text="Calibrate",
               command=lambda: send("calibrate", "start")).grid(
        row=1, column=2, padx=4, pady=(4, 0), sticky="ew")

    # -- on-screen camera movement ------------------------------------------
    movef = ttk.LabelFrame(root, text="Move camera (hold buttons, or use arrow"
                                      " keys / +,- while this window is focused)")
    movef.grid(row=3, column=0, **pad_opts)
    dpad = ttk.Frame(movef)
    dpad.grid(row=0, column=0, padx=12, pady=6)
    zoomf = ttk.Frame(movef)
    zoomf.grid(row=0, column=1, padx=18, pady=6)
    movef.columnconfigure(0, weight=1)
    movef.columnconfigure(1, weight=1)

    def hold_button(parent, text, press_cmd, press_arg, release_arg,
                    width=4):
        b = ttk.Button(parent, text=text, width=width)
        b.bind("<ButtonPress-1>", lambda e: send(press_cmd, press_arg))
        b.bind("<ButtonRelease-1>", lambda e: send(press_cmd, release_arg))
        return b

    MOVE = 0.65  # on-screen buttons move at 65% of max speed
    hold_button(dpad, "▲", "ui_move", (0, -MOVE), (0, 0)).grid(row=0, column=1)
    hold_button(dpad, "◀", "ui_move", (-MOVE, 0), (0, 0)).grid(row=1, column=0)
    ttk.Button(dpad, text="⌂", width=4,
               command=lambda: send("gimbal_home")).grid(row=1, column=1)
    hold_button(dpad, "▶", "ui_move", (MOVE, 0), (0, 0)).grid(row=1, column=2)
    hold_button(dpad, "▼", "ui_move", (0, MOVE), (0, 0)).grid(row=2, column=1)

    hold_button(zoomf, "Zoom +", "ui_zoom", MOVE, 0.0, width=8).grid(
        row=0, column=0, pady=2)
    hold_button(zoomf, "Zoom -", "ui_zoom", -MOVE, 0.0, width=8).grid(
        row=1, column=0, pady=2)
    zoom_row = ttk.Frame(zoomf)
    zoom_row.grid(row=2, column=0, pady=2)
    ttk.Button(zoom_row, text="1x", width=3,
               command=lambda: send("set_zoom", 0)).pack(side="left", padx=1)
    ttk.Button(zoom_row, text="Max", width=4,
               command=lambda: send("set_zoom", 100)).pack(side="left", padx=1)

    # keyboard: arrows pan/tilt, +/- zoom (press-and-hold via KeyRelease)
    def on_key(event, down: bool):
        key = event.keysym
        if key == "Up":
            send("ui_move", (0, -MOVE) if down else (0, 0))
        elif key == "Down":
            send("ui_move", (0, MOVE) if down else (0, 0))
        elif key == "Left":
            send("ui_move", (-MOVE, 0) if down else (0, 0))
        elif key == "Right":
            send("ui_move", (MOVE, 0) if down else (0, 0))
        elif key in ("plus", "equal", "KP_Add"):
            send("ui_zoom", MOVE if down else 0.0)
        elif key in ("minus", "KP_Subtract"):
            send("ui_zoom", -MOVE if down else 0.0)

    root.bind("<KeyPress>", lambda e: on_key(e, True))
    root.bind("<KeyRelease>", lambda e: on_key(e, False))

    # -- position bars -------------------------------------------------------
    bars = ttk.LabelFrame(root, text="Camera position")
    bars.grid(row=4, column=0, **pad_opts)
    bars.columnconfigure(1, weight=1)
    bar_vars = {}
    for i, (name, lo, hi) in enumerate(
            [("pan", -130, 130), ("tilt", -90, 90), ("zoom", 0, 100)]):
        ttk.Label(bars, text=name.capitalize(), width=5).grid(
            row=i, column=0, padx=(8, 4), pady=2, sticky="w")
        bar = ttk.Progressbar(bars, maximum=hi - lo)
        bar.grid(row=i, column=1, pady=2, sticky="ew")
        val = ttk.Label(bars, text="-", width=6, anchor="e")
        val.grid(row=i, column=2, padx=8, pady=2)
        bar_vars[name] = (bar, val, lo)

    # -- gamepad bindings (live) --------------------------------------------
    controls = ttk.LabelFrame(root, text="Gamepad bindings (live)")
    controls.grid(row=5, column=0, **pad_opts)
    controls.columnconfigure(1, weight=1)
    rows: dict[str, dict] = {}

    def add_row(r: int, action: str, label: str, is_axis: bool):
        dot = tk.Label(controls, text="●", fg=IDLE, font=("Segoe UI", 10))
        dot.grid(row=r, column=0, padx=(8, 2))
        ttk.Label(controls, text=label).grid(row=r, column=1, sticky="w")
        mapped = ttk.Label(controls, text="-", width=15, foreground="#555")
        mapped.grid(row=r, column=2, padx=2)
        value = ttk.Label(controls, text="", width=6, anchor="e",
                          foreground="#555")
        value.grid(row=r, column=3, padx=2)
        btn = ttk.Button(controls, text="Bind", width=7,
                         command=lambda a=action: on_bind(a))
        btn.grid(row=r, column=4, padx=(2, 8), pady=1)
        rows[action] = {"dot": dot, "mapped": mapped, "value": value,
                        "btn": btn, "is_axis": is_axis}

    def on_bind(action: str):
        app = holder.get("app")
        if not app:
            return
        if app.telemetry.get("binding") == action:
            send("bind_cancel")
        else:
            send("bind", action)

    r = 0
    for action, label in AXIS_ROWS:
        add_row(r, action, label, True)
        r += 1
    ttk.Separator(controls, orient="horizontal").grid(
        row=r, column=0, columnspan=5, sticky="ew", pady=3)
    r += 1
    for action, label in BUTTON_ROWS:
        add_row(r, action, label, False)
        r += 1
    profile_label = ttk.Label(controls, text="", foreground="#777")
    profile_label.grid(row=r, column=0, columnspan=5, padx=8, pady=(2, 0),
                       sticky="w")
    ttk.Label(controls, foreground="#777", justify="left", text=(
        "Green dot = that input is active right now. Bind = click, then press"
        " the button/stick you want.\nPresets: tap to fly to the saved shot,"
        " hold 1.2s to save the current shot.")).grid(
        row=r + 1, column=0, columnspan=5, padx=8, pady=(0, 6), sticky="w")

    # -- status footer -------------------------------------------------------
    status_label = ttk.Label(root, text="starting...", foreground="#666")
    status_label.grid(row=6, column=0, **pad_opts)

    # -- periodic refresh ----------------------------------------------------
    def refresh_controls(t: dict):
        raw_axes = t.get("raw_axes", [])
        raw_buttons = t.get("raw_buttons", [])
        m_axes = t.get("mapping_axes", {})
        m_buttons = t.get("mapping_buttons", {})
        deadzone = t.get("deadzone", 0.15)
        rest = t.get("trigger_rest", -1.0)
        binding = t.get("binding")
        nintendo = is_nintendo_layout(t.get("controller", ""))
        for action, w in rows.items():
            if binding == action:
                w["btn"].config(text="Cancel")
                w["dot"].config(fg=BINDING)
                w["mapped"].config(text="press...")
                w["value"].config(text="")
                continue
            w["btn"].config(text="Bind")
            if w["is_axis"]:
                idx = m_axes.get(action)
                if idx is None or idx >= len(raw_axes):
                    w["mapped"].config(text="unbound")
                    w["dot"].config(fg=IDLE)
                    w["value"].config(text="")
                    continue
                v = raw_axes[idx]
                if action.endswith("_trigger"):
                    norm = (v - rest) / (1.0 - rest) if rest != 1.0 else 0.0
                    active = norm > 0.1
                else:
                    active = abs(v) > deadzone
                w["mapped"].config(text=axis_label(idx))
                w["value"].config(text=f"{v:+.2f}")
                w["dot"].config(fg=ACTIVE if active else IDLE)
            else:
                idx = m_buttons.get(action)
                if idx is None or idx >= len(raw_buttons):
                    w["mapped"].config(text="unbound")
                    w["dot"].config(fg=IDLE)
                    continue
                down = bool(raw_buttons[idx])
                w["mapped"].config(text=btn_label(idx, nintendo))
                w["dot"].config(fg=ACTIVE if down else IDLE)

    def refresh():
        nonlocal combo_pads
        if "error" in holder:
            cam_label.config(text="camera error")
            status_label.config(text=holder["error"], foreground="#b00")
            root.after(1000, refresh)
            return
        app = holder.get("app")
        if app and app.telemetry:
            t = app.telemetry
            vendor = ("full control" if t.get("vendor")
                      else "basic control (UVC only)")
            cam_label.config(text=f"{t.get('camera_name', '?')}  ({vendor})")
            if t.get("connected"):
                lock_note = " (locked)" if t.get("locked") else " (auto)"
                pad_status.config(
                    text=f"connected: {t.get('controller')}{lock_note} - "
                         f"profile: {t.get('profile', '')}",
                    foreground="#080")
            else:
                pad_status.config(text=t.get("status", "no controller"),
                                  foreground="#b00")
            for name in ("pan", "tilt", "zoom"):
                if name in t:
                    bar, val, lo = bar_vars[name]
                    bar["value"] = t[name] - lo
                    val.config(text=str(t[name]))
            refresh_controls(t)
            path = t.get("profile_path", "")
            profile_label.config(
                text=f"bindings save to: {Path(path).name}" if path else "")
            if t.get("manual"):
                mode_btn.config(text="Mode: Manual control")
            else:
                mode_btn.config(text="Mode: AI tracking")
            sleep_btn.config(text="Wake" if t.get("asleep") else "Sleep")
            status_label.config(text=t.get("status", ""), foreground="#666")
            # refresh the pad dropdown only when the device list changes
            pads = [p for p in t.get("pads", []) if not p["ignored"]]
            if pads != combo_pads:
                combo_pads = pads
                values = [AUTO_LABEL] + [p["name"] for p in pads]
                combo["values"] = values
                lock = t.get("locked")
                if not lock:
                    combo.current(0)
                else:
                    guid = lock.get("guid") if isinstance(lock, dict) else None
                    name = (lock if isinstance(lock, str)
                            else lock.get("name", ""))
                    sel = 0
                    for i, p in enumerate(pads):
                        if (guid and p["guid"] == guid) or \
                                (name and name.lower() in p["name"].lower()):
                            sel = i + 1
                            break
                    combo.current(sel)
        root.after(100, refresh)

    def on_close():
        app = holder.get("app")
        if app:
            app.stop_requested = True
        thread.join(timeout=2)
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    root.after(100, refresh)
    root.mainloop()
    return 0
