"""Main control loop: gamepad -> OBSBOT camera."""
from __future__ import annotations

import json
import queue
import time
from dataclasses import dataclass, field
from pathlib import Path

from comtypes import COMError

from . import protocol
from .camera import ObsbotCamera
from .gamepad import Gamepad
from .profiles import BUTTON_ACTIONS, Profile, load_profiles

PROJECT_ROOT = Path(__file__).resolve().parent.parent


@dataclass
class Config:
    camera: str = "OBSBOT"
    update_hz: float = 30.0
    pan_dps: float = 90.0
    tilt_dps: float = 60.0
    zoom_units_per_s: float = 60.0
    expo: float = 0.6
    slow_multiplier: float = 0.35
    fast_multiplier: float = 2.0
    ignore_controllers: list[str] = field(default_factory=lambda: ["Keychron"])
    controller: str | dict | None = None  # lock: name substring or {name, guid}
    ai_off_on_start: bool = True
    ai_on_on_exit: bool = False
    ai_track_mode: str = "human-normal"
    recenter_resets_zoom: bool = True
    # On-screen joystick/arrow direction sense (gamepad inversion lives in
    # the controller profile; these cover the dashboard/dock/panel controls).
    ui_invert_pan: bool = True
    ui_invert_tilt: bool = True
    # Nintendo-layout pads report face buttons in a different order than the
    # positional SDL convention the skins draw; flip if A/B and X/Y light up
    # on the wrong buttons.
    face_swap_ab_xy: bool = False

    @classmethod
    def load(cls, path: Path) -> "Config":
        if not path.exists():
            return cls()
        data = json.loads(path.read_text(encoding="utf-8"))
        speeds = data.get("speeds", {})
        mods = data.get("modifiers", {})
        return cls(
            camera=data.get("camera", "OBSBOT"),
            update_hz=float(data.get("update_hz", 30.0)),
            pan_dps=float(speeds.get("pan_dps", 90.0)),
            tilt_dps=float(speeds.get("tilt_dps", 60.0)),
            zoom_units_per_s=float(speeds.get("zoom_units_per_s", 60.0)),
            expo=float(data.get("expo", 0.6)),
            slow_multiplier=float(mods.get("slow", 0.35)),
            fast_multiplier=float(mods.get("fast", 2.0)),
            ignore_controllers=data.get("ignore_controllers", ["Keychron"]),
            controller=data.get("controller"),
            ai_off_on_start=bool(data.get("ai_off_on_start", True)),
            ai_on_on_exit=bool(data.get("ai_on_on_exit", False)),
            ai_track_mode=data.get("ai_track_mode", "human-normal"),
            recenter_resets_zoom=bool(data.get("recenter_resets_zoom", True)),
            ui_invert_pan=bool(data.get("ui_invert_pan", True)),
            ui_invert_tilt=bool(data.get("ui_invert_tilt", True)),
            face_swap_ab_xy=bool(data.get("face_swap_ab_xy", False)),
        )

    def save(self, path: Path) -> None:
        data = {
            "camera": self.camera,
            "update_hz": self.update_hz,
            "speeds": {"pan_dps": self.pan_dps, "tilt_dps": self.tilt_dps,
                       "zoom_units_per_s": self.zoom_units_per_s},
            "expo": self.expo,
            "modifiers": {"slow": self.slow_multiplier,
                          "fast": self.fast_multiplier},
            "ignore_controllers": self.ignore_controllers,
            "controller": self.controller,
            "ai_off_on_start": self.ai_off_on_start,
            "ai_on_on_exit": self.ai_on_on_exit,
            "ai_track_mode": self.ai_track_mode,
            "recenter_resets_zoom": self.recenter_resets_zoom,
            "ui_invert_pan": self.ui_invert_pan,
            "ui_invert_tilt": self.ui_invert_tilt,
            "face_swap_ab_xy": self.face_swap_ab_xy,
        }
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def expo_curve(v: float, expo: float) -> float:
    """Blend linear and cubic response: fine control near center, full speed
    at the edges."""
    return (1.0 - expo) * v + expo * (v ** 3)


class ControllerApp:
    def __init__(self, config: Config, profile_override: Profile | None = None,
                 camera_match: str | None = None,
                 config_path: Path | None = None):
        self.cfg = config
        self.config_path = config_path
        self.camera = ObsbotCamera(camera_match or config.camera)
        profiles = load_profiles(PROJECT_ROOT / "profiles")
        self.pad = Gamepad(profiles, ignore=config.ignore_controllers,
                           forced_profile=profile_override,
                           lock=config.controller)
        # used for the bindings display when no controller is attached
        self._fallback_profile = (profile_override or self.pad.profile
                                  or (profiles[0] if profiles else None))
        self.zoom_pos = float(self.camera.get_position()[2])
        self.pan_pos = float(self.camera.get_position()[0])
        self.tilt_pos = float(self.camera.get_position()[1])
        self.use_vendor_speed = self.camera.has_vendor_channel
        self.moving = False
        self.zooming = False
        self.asleep = False
        self.last_activity = time.monotonic()
        # UI integration: commands in, telemetry out (worker thread owns
        # camera + pygame; the UI thread only touches these two).
        self.commands: queue.Queue = queue.Queue()
        self.telemetry: dict = {}
        self.stop_requested = False
        self._last_pos_read = 0.0
        self._last_pad_list = 0.0
        self.binding_action: str | None = None
        self._bind_axis_baseline: list[float] = []
        self._bind_prev_buttons: list[bool] = []
        # Manual mode: controller is primary, all camera automation suppressed
        # and re-suppressed every few seconds.
        self.manual_mode = config.ai_off_on_start
        self._last_manual_assert = 0.0
        self._preset_pending: dict[str, float | None] = {}
        self.zoom_glide: float | None = None
        self._last_zoom_target = -1
        self._last_zoom_write = 0.0
        # On-screen movement controls (UI buttons held down).
        self.ui_move = (0.0, 0.0)
        self.ui_zoom = 0.0
        # App-side presets (device preset writes are ignored by Tiny 3
        # firmware; app presets are the reliable primary store).
        self.presets_path = (config_path.parent if config_path
                             else PROJECT_ROOT) / "presets.json"
        self.presets: dict[str, dict] = self._load_presets()
        self.recall_target: dict | None = None
        self._device_presets: list = []
        self._last_device_preset_read = 0.0
        # Calibration wizard state (None when idle).
        self.calibration: dict | None = None
        self.ai_test: dict | None = None
        # Master switch: when off the app makes NO camera writes at all, so a
        # stuck stick or a fighting app can be shut out instantly.
        self.control_enabled = True
        self.ai_opts: dict = {"track_speed": "standard", "zone_track": False,
                              "group_mode": False, "hand_track": False,
                              "auto_zoom": True}
        self._last_image_read = 0.0
        self._last_ai_read = 0.0
        # How the camera looked when we attached — "Reset all" restores this
        # rather than driver defaults (whose gain default is near-black).
        try:
            self._image_baseline = self.camera.image_controls()
        except COMError:
            self._image_baseline = {}

    # -- actions (shared by gamepad buttons and UI commands) -----------------

    def do_recenter(self) -> None:
        self.recall_target = None  # a recenter always wins over a recall
        self.camera.recenter()
        if self.cfg.recenter_resets_zoom:
            self.zoom_pos = 0.0
            self.zoom_glide = float(self.camera.zoom_range[0])
        print("\n[recenter]")

    # -- presets (app-side store; recalled via absolute moves) ---------------

    def _load_presets(self) -> dict:
        try:
            return json.loads(self.presets_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}

    def _save_presets(self) -> None:
        self.presets_path.write_text(
            json.dumps(self.presets, indent=2) + "\n", encoding="utf-8")

    def do_preset_save(self, slot: int, name: str | None = None) -> None:
        try:
            pan, tilt, zoom = self.camera.get_position()
        except COMError:
            return
        self.presets[str(slot)] = {
            "name": name or f"Preset {slot}", "pan": pan, "tilt": tilt,
            "zoom": zoom}
        self._save_presets()
        # Best effort: also push to the on-device slot so OBSBOT Center can
        # see it (accepted on Tiny 2; Tiny 3 firmware ignores it — harmless).
        self.camera.preset_save(slot)
        print(f"\n[preset {slot} saved: pan {pan} tilt {tilt} zoom {zoom}]")

    def do_preset_recall(self, slot: int) -> None:
        p = self.presets.get(str(slot))
        if p is None:
            # No app preset — try the on-device slot (works for presets
            # created in OBSBOT Center).
            self.camera.preset_recall(slot)
            print(f"\n[device preset {slot} recall requested]")
            return
        self.recall_target = {"pan": p["pan"], "tilt": p["tilt"],
                              "zoom": p["zoom"], "since": time.monotonic()}
        self.camera.gimbal_stop()
        self.moving = False
        self._seek_pose(p["pan"], p["tilt"])
        self.zoom_glide = float(p["zoom"])
        print(f"\n[preset {slot}: pan {p['pan']} tilt {p['tilt']} zoom {p['zoom']}]")

    def _seek_pose(self, pan: int, tilt: int) -> None:
        """Drive the gimbal to an absolute pose.

        The vendor move-to-angle command is a real absolute move and lands far
        more reliably than repeated UVC absolute writes; UVC is the fallback.
        """
        if self.camera.has_vendor_channel:
            # vendor yaw is +left, matching UVC pan; pitch is +down
            self.camera.move_to(float(pan), float(-tilt))
        self.camera.set_pan(pan)
        self.camera.set_tilt(tilt)

    def _pump_recall(self) -> None:
        """Re-assert an in-flight preset recall until the gimbal arrives
        (single UVC absolute writes can be missed while the gimbal moves)."""
        t = self.recall_target
        if t is None:
            return
        if not self.manual_mode:
            # AI tracking owns the gimbal; don't tug against it.
            self.recall_target = None
            return
        try:
            pan, tilt, _zoom = self.camera.get_position()
        except COMError:
            return
        arrived = abs(pan - t["pan"]) <= 1 and abs(tilt - t["tilt"]) <= 1
        timed_out = time.monotonic() - t["since"] > 10.0
        if arrived or timed_out:
            self.recall_target = None
            return
        self._seek_pose(t["pan"], t["tilt"])

    def do_ai_toggle(self) -> None:
        """Toggle between manual mode (controller primary, all automation off)
        and AI tracking mode."""
        if self.manual_mode:
            self.manual_mode = False
            self.camera.set_ai_tracking(True, self.cfg.ai_track_mode)
            print("\n[AI tracking enabled]")
        else:
            self.manual_mode = True
            self.camera.disable_all_auto()
            self._last_manual_assert = time.monotonic()
            print("\n[Manual control: camera automation off]")

    def do_sleep_toggle(self) -> None:
        self.recall_target = None
        if self.asleep:
            self.camera.wake()
        else:
            self.camera.gimbal_stop()
            self.camera.sleep()
        self.asleep = not self.asleep
        print(f"\n[{'sleeping' if self.asleep else 'awake'}]")

    def set_controller_lock(self, lock) -> None:
        self.cfg.controller = lock
        self.pad.set_lock(lock)
        if self.config_path:
            self.cfg.save(self.config_path)

    def _drain_commands(self) -> None:
        while True:
            try:
                cmd, arg = self.commands.get_nowait()
            except queue.Empty:
                return
            try:
                self._dispatch_command(cmd, arg)
            except (TypeError, ValueError, IndexError, KeyError) as e:
                # Never let a malformed API arg kill the control loop.
                print(f"\n[ignored bad command {cmd!r}: {e}]")

    @staticmethod
    def _preset_slot(arg) -> int:
        slot = int(arg)
        if not 1 <= slot <= 3:
            raise ValueError(f"preset slot out of range: {slot}")
        return slot

    # Commands that never touch the camera, so they stay usable while the
    # master switch is off.
    SAFE_WHILE_PAUSED = {"control_enable", "set_config", "set_controller",
                         "bind", "bind_cancel", "calibrate"}

    def _dispatch_command(self, cmd: str, arg) -> None:
            if not self.control_enabled and cmd not in self.SAFE_WHILE_PAUSED:
                print(f"\n[control paused - ignored '{cmd}']")
                return
            if cmd == "recenter":
                self.do_recenter()
            elif cmd == "ai_toggle":
                self.do_ai_toggle()
            elif cmd == "sleep_toggle":
                self.do_sleep_toggle()
            elif cmd == "set_controller":
                self.set_controller_lock(arg)
            elif cmd == "bind":
                self.camera.gimbal_stop()
                self.moving = False
                self.binding_action = arg
                self._bind_axis_baseline = []
                _, buttons = self.pad.raw_state()
                self._bind_prev_buttons = list(buttons)
            elif cmd == "bind_cancel":
                self.binding_action = None
            elif cmd == "ui_move":
                x, y = float(arg[0]), float(arg[1])
                if self.cfg.ui_invert_pan:
                    x = -x
                if self.cfg.ui_invert_tilt:
                    y = -y
                self.ui_move = (max(-1.0, min(1.0, x)),
                                max(-1.0, min(1.0, y)))
            elif cmd == "ui_zoom":
                self.ui_zoom = max(-1.0, min(1.0, float(arg)))
            elif cmd == "set_zoom":
                lo, hi, _, _ = self.camera.zoom_range
                self.zoom_glide = max(float(lo), min(float(hi), float(arg)))
            elif cmd == "gimbal_home":
                self.recall_target = None
                self.camera.recenter()
            elif cmd == "zoom_home":
                self.zoom_glide = float(self.camera.zoom_range[0])
            elif cmd == "preset_save":
                self.do_preset_save(self._preset_slot(arg))
            elif cmd == "preset_recall":
                self.do_preset_recall(self._preset_slot(arg))
            elif cmd == "calibrate":
                if arg == "start":
                    self._calibrate_start()
                else:
                    self.calibration = None
            elif cmd == "set_config":
                self._apply_config(arg or {})
            elif cmd == "set_image":
                name = str(arg["prop"])
                if name not in self.camera.IMAGE_PROPS:
                    raise ValueError(f"unknown image prop {name}")
                self.camera.set_image(name, int(arg["value"]))
                self._last_image_read = 0.0  # refresh telemetry promptly
            elif cmd == "image_auto":
                name = str(arg["prop"])
                if name not in self.camera.IMAGE_PROPS:
                    raise ValueError(f"unknown image prop {name}")
                self.camera.set_image_auto(name, bool(arg.get("auto")))
                self._last_image_read = 0.0
            elif cmd == "control_enable":
                self.control_enabled = bool(arg)
                if not self.control_enabled:
                    self.camera.gimbal_stop()
                    self.moving = False
                    self.recall_target = None
                    self.zoom_glide = None
                    self.ui_move = (0.0, 0.0)
                    self.ui_zoom = 0.0
                print(f"\n[camera control {'ENABLED' if arg else 'PAUSED'}]")
            elif cmd == "ai_mode":
                mode = str(arg)
                if mode not in protocol.AI_TRACK_MODES:
                    raise ValueError(f"unknown AI mode {mode}")
                self.cfg.ai_track_mode = mode
                self.manual_mode = False
                self.camera.set_ai_tracking(True, mode)
                if self.config_path:
                    self.cfg.save(self.config_path)
                print(f"\n[AI tracking mode: {mode}]")
            elif cmd == "track_speed":
                level = {"slow": 1, "standard": 0, "fast": 2}[str(arg)]
                self.camera.set_track_speed(level)
                self.ai_opts["track_speed"] = str(arg)
            elif cmd == "zone_track":
                self.camera.set_zone_tracking(bool(arg))
                self.ai_opts["zone_track"] = bool(arg)
            elif cmd == "group_mode":
                self.camera.set_group_mode(bool(arg))
                self.ai_opts["group_mode"] = bool(arg)
            elif cmd == "hand_track":
                self.camera.set_hand_tracking(bool(arg))
                self.ai_opts["hand_track"] = bool(arg)
            elif cmd == "auto_zoom":
                self.camera.set_auto_zoom(bool(arg))
                self.ai_opts["auto_zoom"] = bool(arg)
            elif cmd == "ai_work_mode":
                mode = int(arg)
                if mode not in protocol.AI_WORK_MODES:
                    raise ValueError(f"unknown AI mode: {mode}")
                self.manual_mode = False
                self.camera.set_ai_work_mode(mode)
                self._last_ai_read = 0.0
                print(f"\n[AI work mode {mode}]")
            elif cmd == "ai_test":
                self.manual_mode = False
                self.camera.set_ai_tracking(True, self.cfg.ai_track_mode)
                self.ai_test = {"until": time.monotonic() + 20.0,
                                "samples": [], "next": 0.0}
                self.telemetry["ai_test_result"] = ""
            elif cmd == "image_reset":
                if arg == "defaults":
                    self.camera.apply_obsbot_defaults()
                else:
                    self.camera.reset_image(self._image_baseline)
                self._last_image_read = 0.0

    def _apply_config(self, values: dict) -> None:
        cfg = self.cfg
        for key, attr in (("pan_dps", "pan_dps"), ("tilt_dps", "tilt_dps"),
                          ("zoom_units_per_s", "zoom_units_per_s"),
                          ("expo", "expo"), ("slow", "slow_multiplier"),
                          ("fast", "fast_multiplier")):
            if key in values:
                try:
                    setattr(cfg, attr, float(values[key]))
                except (TypeError, ValueError):
                    pass
        for key in ("recenter_resets_zoom", "ai_on_on_exit",
                    "ui_invert_pan", "ui_invert_tilt", "face_swap_ab_xy"):
            if key in values:
                setattr(cfg, key, bool(values[key]))
        if self.config_path:
            cfg.save(self.config_path)

    def _move_gimbal(self, px: float, py: float, speed_mult: float,
                     dt: float) -> bool:
        """Drive pan/tilt from normalized input (-1..1). Returns active."""
        cfg = self.cfg
        active = (px != 0.0 or py != 0.0)
        if self.use_vendor_speed:
            if active:
                # +yaw pans view left; input right must pan right -> negate.
                # +pitch tilts down; input up is negative -> direct.
                self.camera.gimbal_speed(-px * cfg.pan_dps * speed_mult,
                                         py * cfg.tilt_dps * speed_mult)
                self.moving = True
            elif self.moving:
                self.camera.gimbal_stop()
                self.moving = False
        else:
            if not active and self.moving:
                self.moving = False
            if active:
                if not self.moving:
                    pan, tilt, _ = self.camera.get_position()
                    self.pan_pos, self.tilt_pos = float(pan), float(tilt)
                    self.moving = True
                self.pan_pos -= px * cfg.pan_dps * speed_mult * dt
                self.tilt_pos -= py * cfg.tilt_dps * speed_mult * dt
                lo, hi, _, _ = self.camera.pan_range
                self.pan_pos = max(lo, min(hi, self.pan_pos))
                lo, hi, _, _ = self.camera.tilt_range
                self.tilt_pos = max(lo, min(hi, self.tilt_pos))
                self.camera.set_pan(round(self.pan_pos))
                self.camera.set_tilt(round(self.tilt_pos))
        return active

    def _apply_zoom(self, zv: float, speed_mult: float, dt: float) -> None:
        """Drive zoom toward a target, writing only while it changes.

        Zoom is stable on this camera once written — verified holding for 30 s
        untouched with OBSBOT Center closed. (Earlier this re-asserted zoom at
        10 Hz forever, believing the firmware reverted it; the real cause was
        Center overwriting it, and the constant writing fought the camera's
        own auto-zoom.) The vendor zoom-ratio command is ignored on this
        firmware, so this uses standard UVC.
        """
        cfg = self.cfg
        lo, hi, _, _ = self.camera.zoom_range
        if zv != 0.0:
            self.zoom_glide = None          # live zooming overrides a glide
            self.zoom_pos += zv * cfg.zoom_units_per_s * speed_mult * dt
            self.zoom_pos = max(lo, min(hi, self.zoom_pos))
        elif self.zoom_glide is not None:
            step = cfg.zoom_units_per_s * 1.5 * dt
            if abs(self.zoom_glide - self.zoom_pos) <= step:
                self.zoom_pos = self.zoom_glide
                self.zoom_glide = None
            else:
                self.zoom_pos += step if self.zoom_glide > self.zoom_pos else -step
            self.zoom_pos = max(lo, min(hi, self.zoom_pos))

        # Zoom is unreliable on this camera: repeated tests show a written
        # value sometimes holding for 30 s, sometimes drifting back to 1x
        # within 15 s, and sometimes not taking at all. So re-assert it at a
        # low rate while WE own the framing. Tracking is excluded because the
        # camera drives its own auto-zoom then, and writing over it makes the
        # picture pump.
        now = time.monotonic()
        target = round(self.zoom_pos)
        if target != self._last_zoom_target:
            self.camera.set_zoom(target)
            self._last_zoom_target = target
            self._last_zoom_write = now
        elif (self.manual_mode and target > lo
                and now - self._last_zoom_write >= 1.0):
            self.camera.set_zoom(target)
            self._last_zoom_write = now

    # -- calibration wizard --------------------------------------------------

    CAL_STEPS = [
        ("center", "Let go of both sticks (measuring drift)..."),
        ("pan", "Push the LEFT stick fully RIGHT"),
        ("tilt", "Push the LEFT stick fully UP"),
        ("zoom", "Push the RIGHT stick fully UP"),
    ]

    def _calibrate_start(self) -> None:
        if self.pad.profile is None:
            return
        self.camera.gimbal_stop()
        self.moving = False
        axes, _ = self.pad.raw_state()
        self.calibration = {
            "step": 0, "until": time.monotonic() + 2.0,
            "baseline": list(axes), "drift": [0.0] * len(axes),
            "await_release": False,
        }

    def _handle_calibration(self) -> str:
        cal = self.calibration
        profile = self.pad.profile
        if profile is None:
            self.calibration = None
            return "calibration cancelled: controller disconnected"
        axes, _ = self.pad.raw_state()
        base = cal["baseline"]
        deltas = [v - (base[i] if i < len(base) else 0.0)
                  for i, v in enumerate(axes)]
        step_name, prompt = self.CAL_STEPS[cal["step"]]

        if step_name == "center":
            for i, d in enumerate(deltas):
                cal["drift"][i] = max(cal["drift"][i], abs(d))
            if time.monotonic() >= cal["until"]:
                drift = max(cal["drift"][:4] or [0.0])
                profile.deadzone = round(
                    min(0.4, max(0.08, drift * 2 + 0.03)), 3)
                # Re-snapshot rest: if anything was deflected when the wizard
                # started, the stale baseline would deadlock await_release
                # and mis-bind axes.
                cal["baseline"] = list(axes)
                cal["step"] = 1
                cal["await_release"] = False
            return f"calibrating: {prompt}"

        if cal["await_release"]:
            if all(abs(d) < 0.25 for d in deltas):
                cal["await_release"] = False
                cal["baseline"] = list(axes)  # fresh rest reference
            return "calibrating: let the stick return to center..."

        hit = next((i for i, d in enumerate(deltas) if abs(d) > 0.6), None)
        if hit is not None:
            d = deltas[hit]
            if step_name == "pan":
                # px positive must pan right; stick right must read positive.
                profile.axes["pan"] = hit
                profile.invert["pan"] = d < 0
            elif step_name == "tilt":
                # stick up must read negative (up = tilt up).
                profile.axes["tilt"] = hit
                profile.invert["tilt"] = d > 0
            elif step_name == "zoom":
                # stick up must read negative (up = zoom in).
                profile.axes["zoom"] = hit
                profile.invert["zoom"] = d > 0
            if cal["step"] + 1 >= len(self.CAL_STEPS):
                profile.save()
                self.calibration = None
                self.telemetry["calibration_done"] = (
                    f"calibrated: deadzone {profile.deadzone}, "
                    f"pan a{profile.axes['pan']}, tilt a{profile.axes['tilt']}, "
                    f"zoom a{profile.axes['zoom']}")
                return "calibration complete - saved to profile"
            cal["step"] += 1
            cal["await_release"] = True
        return f"calibrating: {prompt}"

    def _handle_ai_test(self) -> str:
        """Enable AI tracking and watch for autonomous gimbal motion.

        The Tiny 3 ACKs vendor AI commands whether or not it acts on them, so
        the only trustworthy check is whether the gimbal moves by itself with
        a subject in frame.
        """
        t = self.ai_test
        now = time.monotonic()
        if now >= t["next"]:
            try:
                pan, tilt, _z = self.camera.get_position()
                t["samples"].append((pan, tilt))
            except COMError:
                pass
            t["next"] = now + 0.7
        remaining = t["until"] - now
        if remaining > 0:
            spread = 0
            if t["samples"]:
                pans = [s[0] for s in t["samples"]]
                tilts = [s[1] for s in t["samples"]]
                spread = max(max(pans) - min(pans), max(tilts) - min(tilts))
            return (f"AI tracking test: stay in frame and move around "
                    f"({remaining:.0f}s left, motion so far {spread}deg)")
        pans = [s[0] for s in t["samples"]] or [0]
        tilts = [s[1] for s in t["samples"]] or [0]
        spread = max(max(pans) - min(pans), max(tilts) - min(tilts))
        self.ai_test = None
        if spread >= 2:
            self.telemetry["ai_test_result"] = (
                f"AI tracking WORKS - the camera moved {spread}deg on its own.")
        else:
            self.telemetry["ai_test_result"] = (
                "No autonomous movement. Either no subject was in frame, or "
                "this camera ignores third-party AI commands - use OBSBOT "
                "Center or the camera's gesture control to toggle tracking.")
        return self.telemetry["ai_test_result"]

    def _handle_binding(self) -> str:
        """Capture the next button press / axis excursion for the pending
        action, write it into the active profile, and persist it."""
        action = self.binding_action
        profile = self.pad.profile
        if profile is None:
            self.binding_action = None
            return "binding cancelled: no controller"
        axes, buttons = self.pad.raw_state()
        if action in BUTTON_ACTIONS:
            for i, down in enumerate(buttons):
                was = i < len(self._bind_prev_buttons) and self._bind_prev_buttons[i]
                if down and not was:
                    profile.buttons[action] = i
                    profile.save()
                    self.binding_action = None
                    self.telemetry["last_bound"] = f"{action} -> button {i}"
                    return f"bound {action} to button {i}"
            self._bind_prev_buttons = list(buttons)
            return f"binding '{action}': press a button..."
        if not self._bind_axis_baseline:
            self._bind_axis_baseline = list(axes)
        for i, v in enumerate(axes):
            base = (self._bind_axis_baseline[i]
                    if i < len(self._bind_axis_baseline) else 0.0)
            if abs(v - base) > 0.6:
                profile.axes[action] = i
                profile.save()
                self.binding_action = None
                self.telemetry["last_bound"] = f"{action} -> axis {i}"
                return f"bound {action} to axis {i}"
        return f"binding '{action}': move a stick/trigger..."

    def _update_telemetry(self, status: str) -> None:
        now = time.monotonic()
        if now - self._last_pos_read > 0.5 and not self.asleep:
            try:
                pan, tilt, zoom = self.camera.get_position()
                self.telemetry.update(pan=pan, tilt=tilt, zoom=zoom)
            except COMError:
                pass
            self._last_pos_read = now
        if now - self._last_pad_list > 2.0:
            self.telemetry["pads"] = self.pad.list_pads()
            self._last_pad_list = now
        if (self.camera.has_vendor_channel
                and now - self._last_device_preset_read > 5.0):
            self._device_presets = self.camera.preset_list()
            self._last_device_preset_read = now
        # Status reads are informational and move nothing, so they keep
        # working while control is paused — otherwise the UI would have to
        # guess exactly when honesty matters most.
        if now - self._last_ai_read > 1.5:
            live = self.camera.read_ai_state()
            if live is not None:
                self.telemetry["ai_live"] = live
            self._last_ai_read = now
        # While the camera sleeps its image properties read back garbage
        # (brightness 18208, white balance 0) — keep the last good values
        # rather than publishing nonsense to the UI.
        if now - self._last_image_read > 2.0 and not self.asleep:
            try:
                fresh = self.camera.image_controls()
                b = fresh.get("brightness")
                if b and b["min"] <= b["value"] <= b["max"]:
                    self.telemetry["image"] = fresh
            except COMError:
                pass
            self._last_image_read = now
        # Publish the binding map even with no pad attached, so the UI can
        # always show what each control does.
        p = self.pad.profile or self._fallback_profile
        if self.pad.connected:
            raw_axes, raw_buttons = self.pad.raw_state()
            self.telemetry.update(
                raw_axes=[round(v, 2) for v in raw_axes],
                raw_buttons=[int(b) for b in raw_buttons])
        else:
            self.telemetry.update(raw_axes=[], raw_buttons=[])
        self.telemetry.update(
            mapping_axes=dict(p.axes) if p else {},
            mapping_buttons=dict(p.buttons) if p else {},
            deadzone=p.deadzone if p else 0.15,
            trigger_rest=p.trigger_rest if p else -1.0,
            profile_path=p.path if p else "",
        )
        self.telemetry.update(
            binding=self.binding_action,
            control_enabled=self.control_enabled,
            manual=self.manual_mode,
            presets=self.presets,
            device_presets=self._device_presets,
            calibrating=self.calibration is not None,
            recalling=self.recall_target is not None,
            config={
                "pan_dps": self.cfg.pan_dps,
                "tilt_dps": self.cfg.tilt_dps,
                "zoom_units_per_s": self.cfg.zoom_units_per_s,
                "expo": self.cfg.expo,
                "slow": self.cfg.slow_multiplier,
                "fast": self.cfg.fast_multiplier,
                "recenter_resets_zoom": self.cfg.recenter_resets_zoom,
                "ai_on_on_exit": self.cfg.ai_on_on_exit,
                "ui_invert_pan": self.cfg.ui_invert_pan,
                "ui_invert_tilt": self.cfg.ui_invert_tilt,
                "face_swap_ab_xy": self.cfg.face_swap_ab_xy,
            },
            ai_mode=self.cfg.ai_track_mode,
            ai_modes=list(protocol.AI_TRACK_MODES.keys()),
            ai_opts=self.ai_opts,
            status=status,
            camera_name=self.camera.name,
            vendor=self.use_vendor_speed,
            controller=self.pad.name,
            connected=self.pad.connected,
            locked=self.cfg.controller,
            profile=self.pad.profile.name if self.pad.profile else "",
            ai=self.camera.ai_tracking,
            asleep=self.asleep,
            pan_range=self.camera.pan_range[:2],
            tilt_range=self.camera.tilt_range[:2],
            zoom_range=self.camera.zoom_range[:2],
        )

    # -- lifecycle -----------------------------------------------------------

    def start(self) -> None:
        cam = self.camera
        print(f"camera     : {cam.name}")
        print(f"  pan {cam.pan_range[:2]}  tilt {cam.tilt_range[:2]}  "
              f"zoom {cam.zoom_range[:2]}")
        print(f"  vendor channel: {'yes - smooth speed control' if self.use_vendor_speed else 'no - UVC absolute fallback'}")
        print(f"controller : {self.pad.name}")
        if self.pad.profile:
            print(f"  profile: {self.pad.profile.name}")
        if self.cfg.ai_off_on_start:
            ok = cam.disable_all_auto()
            print(f"mode       : {'MANUAL (camera automation off)' if ok else 'AI toggle unavailable'}")
        print("controls   : left stick = pan/tilt, right stick = zoom, "
              "A = recenter, B = AI toggle, Y = sleep/wake, "
              "LB = slow, RB = fast, triggers = zoom")
        print("Ctrl+C to quit.\n")

    def shutdown(self) -> None:
        self.camera.gimbal_stop()
        if self.cfg.ai_on_on_exit:
            self.camera.set_ai_tracking(True, self.cfg.ai_track_mode)
            print("\nAI tracking re-enabled.")
        print("\nstopped.")

    # -- per-tick logic ------------------------------------------------------

    def tick(self, dt: float) -> str:
        self._drain_commands()
        state = self.pad.poll()
        if not self.control_enabled:
            # Passive: read state only, never write to the camera.
            return "CONTROL PAUSED - the app is not touching the camera"
        if not self.pad.connected:
            # On-screen movement still works without a gamepad.
            if not self.asleep:
                if self.ui_move != (0.0, 0.0):
                    self.recall_target = None  # manual input beats a recall
                self._pump_recall()
                self._move_gimbal(self.ui_move[0], self.ui_move[1], 1.0, dt)
                self._apply_zoom(self.ui_zoom, 1.0, dt)
            if self.cfg.controller:
                want = (self.cfg.controller if isinstance(self.cfg.controller, str)
                        else self.cfg.controller.get("name", "?"))
                return f"no gamepad - waiting for: {want} (on-screen controls active)"
            return "no gamepad connected (on-screen controls active)"

        if self.binding_action:
            return self._handle_binding()
        if self.calibration:
            return self._handle_calibration()
        if self.ai_test:
            return self._handle_ai_test()
        self._pump_recall()

        # Manual mode is asserted ONCE when it is entered, never on a timer.
        # A periodic re-assert fights the camera's own tracking and makes the
        # gimbal judder between our command and its.

        axes, pressed, held = state["axes"], state["pressed"], state["held"]
        cfg = self.cfg

        speed_mult = 1.0
        if held.get("slow"):
            speed_mult = cfg.slow_multiplier
        elif held.get("fast"):
            speed_mult = cfg.fast_multiplier

        # --- sleep/wake first: while asleep, any input wakes and is otherwise
        # swallowed, so a sleeping camera never looks like a dead app ---
        if pressed.get("sleep_toggle"):
            self.do_sleep_toggle()
            return ("camera sleeping - press any button to wake"
                    if self.asleep else "awake")
        if self.asleep:
            any_input = (any(v for k, v in pressed.items() if k != "sleep_toggle")
                         or any(abs(v) > 0.05 for v in axes.values()))
            if any_input:
                self.camera.wake()
                self.asleep = False
                print("\n[awake]")
            return "camera sleeping - press any button to wake"

        # --- buttons ---
        if pressed.get("recenter"):
            self.do_recenter()
        if pressed.get("gimbal_home"):
            # L3: center pan/tilt only â€” zoom/framing untouched.
            self.camera.recenter()
            print("\n[gimbal centered]")
        if pressed.get("zoom_home"):
            # R3: glide zoom back to minimum â€” framing untouched.
            self.zoom_glide = float(self.camera.zoom_range[0])
            print("\n[zoom -> home]")
        if pressed.get("ai_toggle"):
            self.do_ai_toggle()
        if pressed.get("speed_up") or pressed.get("speed_down"):
            step = 15 if pressed.get("speed_up") else -15
            cfg.pan_dps = max(15.0, min(180.0, cfg.pan_dps + step))
            cfg.tilt_dps = max(10.0, min(120.0, round(cfg.pan_dps * 0.66)))
            if self.config_path:
                cfg.save(self.config_path)
            print(f"\n[gimbal speed {cfg.pan_dps:.0f} deg/s]")
        if pressed.get("zoom_full_in"):
            self.zoom_glide = float(self.camera.zoom_range[1])
            print("\n[zoom -> max]")
        if pressed.get("zoom_full_out"):
            self.zoom_glide = float(self.camera.zoom_range[0])
            print("\n[zoom -> min]")
        # Presets: tap = recall, hold >1.2s = save current pose.
        now = time.monotonic()
        for slot, action in ((1, "preset_1"), (2, "preset_2"), (3, "preset_3")):
            if pressed.get(action):
                self._preset_pending[action] = now
            elif held.get(action):
                t0 = self._preset_pending.get(action)
                if t0 and now - t0 > 1.2:
                    self.do_preset_save(slot)
                    self._preset_pending[action] = None
            else:
                t0 = self._preset_pending.get(action)
                if t0:
                    self.do_preset_recall(slot)
                    self._preset_pending[action] = None
        # --- pan/tilt: gamepad sticks merged with on-screen buttons ---
        px = expo_curve(axes.get("pan", 0.0), cfg.expo)
        py = expo_curve(axes.get("tilt", 0.0), cfg.expo)
        px = max(-1.0, min(1.0, px + self.ui_move[0]))
        py = max(-1.0, min(1.0, py + self.ui_move[1]))
        if px != 0.0 or py != 0.0:
            self.recall_target = None  # manual movement cancels a recall
        active = self._move_gimbal(px, py, speed_mult, dt)

        # --- zoom: stick up = in, plus triggers and on-screen buttons ---
        zv = -expo_curve(axes.get("zoom", 0.0), cfg.expo)
        zv += axes.get("zoom_in_trigger", 0.0)
        zv -= axes.get("zoom_out_trigger", 0.0)
        if held.get("zoom_in"):
            zv += 1.0
        if held.get("zoom_out"):
            zv -= 1.0
        zv = max(-1.0, min(1.0, zv + self.ui_zoom))
        self._apply_zoom(zv, speed_mult, dt)

        ai = self.camera.ai_tracking
        ai_str = {True: "AI:on", False: "AI:off", None: "AI:?"}[ai]
        return (f"pan/tilt {'*' if active else ' '} zoom {self.zoom_pos:5.1f} "
                f"{ai_str} x{speed_mult:.2f} [{self.pad.name[:30]}]")

    def run(self, quiet: bool = False) -> None:
        if not quiet:
            self.start()
        elif self.cfg.ai_off_on_start:
            self.camera.disable_all_auto()
        interval = 1.0 / self.cfg.update_hz
        last = time.monotonic()
        try:
            while not self.stop_requested:
                now = time.monotonic()
                dt = min(now - last, 0.1)
                last = now
                try:
                    status = self.tick(dt)
                except COMError:
                    status = "camera error - retrying"
                    time.sleep(0.5)
                except Exception as e:  # never let one tick kill the worker
                    import traceback
                    traceback.print_exc()
                    status = f"internal error (recovered): {e}"
                    time.sleep(0.5)
                self._update_telemetry(status)
                if not quiet:
                    print(f"\r{status:<78}", end="", flush=True)
                sleep_for = interval - (time.monotonic() - now)
                if sleep_for > 0:
                    time.sleep(sleep_for)
        except KeyboardInterrupt:
            pass
        finally:
            self.shutdown()

