"""High-level OBSBOT camera: standard UVC PTZ plus vendor extension commands."""
from __future__ import annotations

import base64
import struct
import time

from comtypes import COMError

from . import dshow, protocol
from .dshow import CAM_PAN, CAM_TILT, CAM_ZOOM


class ObsbotCamera:
    def __init__(self, name_match: str = "OBSBOT"):
        self.dev = dshow.CameraDevice(name_match)
        self._seq = 0
        self.pan_range = self.dev.get_range(CAM_PAN)       # (lo, hi, step, default)
        self.tilt_range = self.dev.get_range(CAM_TILT)
        self.zoom_range = self.dev.get_range(CAM_ZOOM)
        self.ai_tracking = None  # unknown until toggled

    @property
    def name(self) -> str:
        return self.dev.name

    @property
    def has_vendor_channel(self) -> bool:
        return self.dev.xu is not None

    # -- standard UVC absolute PTZ ------------------------------------------

    def get_position(self) -> tuple[int, int, int]:
        return (self.dev.get(CAM_PAN), self.dev.get(CAM_TILT), self.dev.get(CAM_ZOOM))

    def set_pan(self, deg: int) -> None:
        lo, hi, _, _ = self.pan_range
        self.dev.set(CAM_PAN, max(lo, min(hi, deg)))

    def set_tilt(self, deg: int) -> None:
        lo, hi, _, _ = self.tilt_range
        self.dev.set(CAM_TILT, max(lo, min(hi, deg)))

    def set_zoom(self, units: int) -> None:
        lo, hi, _, _ = self.zoom_range
        self.dev.set(CAM_ZOOM, max(lo, min(hi, units)))

    # -- vendor channel ------------------------------------------------------

    def _send(self, cmd_tuple) -> bool:
        if self.dev.xu is None:
            return False
        cmd, receiver, payload = cmd_tuple
        self._seq = 1 if self._seq >= 0xFFFF else self._seq + 1
        frame = protocol.build_frame(self._seq, cmd, receiver, payload)
        try:
            self.dev.xu.send(frame)
            return True
        except COMError:
            return False

    def gimbal_speed(self, yaw_dps: float, pitch_dps: float) -> bool:
        return self._send(protocol.cmd_gimbal_speed(yaw_dps, pitch_dps))

    def move_to(self, yaw_deg: float, pitch_deg: float) -> bool:
        """Absolute vendor move (AI_SET_GIM_MOTOR_DEG)."""
        return self._send(protocol.cmd_gimbal_move_to(yaw_deg, pitch_deg))

    def gimbal_stop(self) -> bool:
        return self._send(protocol.cmd_gimbal_speed(0.0, 0.0))

    def recenter(self) -> bool:
        if self._send(protocol.cmd_recenter()):
            return True
        # Fallback: standard UVC absolute to defaults.
        self.set_pan(self.pan_range[3])
        self.set_tilt(self.tilt_range[3])
        return True

    def disable_all_auto(self) -> bool:
        """Dumb mode: kill every autonomous behavior — target tracking, group
        framing, auto-zoom, and the AI engine itself. Called repeatedly while
        controller mode is active so nothing can quietly re-enable them."""
        ok = self._send(protocol.cmd_ai_track_disable())
        self._send(protocol.cmd_ai_group_disable())
        self._send(protocol.cmd_auto_zoom_enable(False))
        self._send(protocol.cmd_ai_enable(False))
        if ok:
            self.ai_tracking = False
        return ok

    def set_ai_tracking(self, enabled: bool, mode: str = "human-normal") -> bool:
        if enabled:
            # Manual mode switches the AI engine itself off; turning tracking
            # back on has to re-enable the engine first or the track-mode
            # command lands on a disabled subsystem.
            self._send(protocol.cmd_ai_enable(True))
            time.sleep(0.15)
            ok = self._send(protocol.cmd_ai_track_enable(mode))
        else:
            ok = self._send(protocol.cmd_ai_track_disable())
            self._send(protocol.cmd_ai_group_disable())
        if ok:
            self.ai_tracking = enabled
        return ok

    def read_ai_state(self) -> dict | None:
        """Ask the camera what its AI engine is actually doing.

        AI_GET_QUICK_STATUS (0x0104) answers a header-only GET (flags 0x01)
        with a real V3 frame. Byte 0 of its payload is 1 while tracking is
        running and 0 when it is not — verified by toggling on hardware. This
        is the camera's own answer, not an echo of what we sent.
        """
        if self.dev.xu is None:
            return None
        self._seq = 1 if self._seq >= 0xFFFF else self._seq + 1
        frame = protocol.build_frame(self._seq, 0x0104, protocol.RECEIVER_AI,
                                     b"", flags=protocol.FLAG_GET)
        try:
            self.dev.xu.send(frame)
            time.sleep(0.05)
            reply = self.dev.xu.get(2)
        except COMError:
            return None
        if not reply or reply[0] != 0xAA:
            return None
        n = int.from_bytes(reply[12:14], "little")
        if not 0 < n <= 44:
            return None
        payload = reply[16:16 + n]
        if not payload:
            return None
        return {"tracking": bool(payload[0]),
                "work_mode": payload[1] if len(payload) > 1 else None,
                "raw": payload.hex()}

    def set_ai_work_mode(self, mode: int) -> bool:
        return self._send(protocol.cmd_ai_work_mode(int(mode)))

    def set_track_speed(self, level: int) -> bool:
        return self._send(protocol.cmd_track_speed(level))

    def set_zone_tracking(self, enabled: bool) -> bool:
        return self._send(protocol.cmd_zone_track_enable(enabled))

    def set_group_mode(self, enabled: bool) -> bool:
        return self._send(protocol.cmd_group_mode(enabled))

    def set_hand_tracking(self, enabled: bool) -> bool:
        return self._send(protocol.cmd_hand_track(enabled))

    def set_auto_zoom(self, enabled: bool) -> bool:
        return self._send(protocol.cmd_auto_zoom_enable(enabled))

    def preset_recall(self, slot: int) -> bool:
        """Recall on-device gimbal preset (slot 1-3)."""
        return self._send(protocol.cmd_preset_recall(slot - 1))

    def preset_save(self, slot: int) -> bool:
        """Save the current pose into a preset slot (1-3)."""
        try:
            pan, tilt, zoom = self.get_position()
        except COMError:
            return False
        # Vendor pose: yaw = UVC pan (+ = left), pitch = -UVC tilt (+ = down),
        # zoom as ratio (UVC 0..100 units -> 1.0..2.0).
        zoom_ratio = 1.0 + zoom / 100.0
        ok = self._send(protocol.cmd_preset_update(
            slot - 1, float(pan), float(-tilt), 0.0, zoom_ratio))
        self._send(protocol.cmd_preset_add(
            slot - 1, float(pan), float(-tilt), 0.0, zoom_ratio))
        return ok

    def preset_list(self) -> list[dict]:
        """Read the on-device preset slots (the same ones OBSBOT Center
        shows) via XU flat selectors 12 (occupancy) + 13 (entry cursor).

        Protocol (hardware-verified, lxman/obsbot-mcp): GET sel 12 ->
        count + slot indices; echo the exact bytes back (SET sel 12) to reset
        the cursor; then GET sel 13 count times, each returning
        [status, slotIdx, _, _, pitch:i16 x0.01deg, yaw:i16 x0.01deg,
        zoom:u8 x0.01ratio, _, name: base64 ascii].
        """
        if self.dev.xu is None:
            return []
        try:
            occ = self.dev.xu.get(12)
            count = occ[0]
            if count == 0 or count > 3:
                return []
            self.dev.xu.set_raw(12, occ[:1 + count])
            presets = []
            for _ in range(count):
                entry = self.dev.xu.get(13)
                if entry[0] == 0x02:  # cursor exhausted
                    break
                pitch = struct.unpack_from("<h", entry, 4)[0] / 100.0
                yaw = struct.unpack_from("<h", entry, 6)[0] / 100.0
                zoom_ratio = entry[8] / 100.0
                raw_name = entry[10:].split(b"\x00")[0]
                try:
                    name = base64.b64decode(raw_name).decode("utf-8", "replace")
                except Exception:
                    name = raw_name.decode("ascii", "replace")
                presets.append({
                    "slot": entry[1] + 1,
                    "pan": round(yaw, 1),          # vendor yaw == UVC pan
                    "tilt": round(-pitch, 1),      # vendor pitch + = down
                    "zoom": round((zoom_ratio - 1.0) * 100),
                    "name": name.strip() or f"Preset {entry[1] + 1}",
                })
            return presets
        except COMError:
            return []

    def wake(self) -> bool:
        return self._send(protocol.cmd_wake_sleep(sleep=False))

    def sleep(self) -> bool:
        return self._send(protocol.cmd_wake_sleep(sleep=True))

    # -- image controls (UVC VideoProcAmp + exposure/focus) ------------------

    IMAGE_PROPS = {
        # name: (interface, property id)
        "brightness": ("proc", dshow.PROC_BRIGHTNESS),
        "contrast": ("proc", dshow.PROC_CONTRAST),
        "hue": ("proc", dshow.PROC_HUE),
        "saturation": ("proc", dshow.PROC_SATURATION),
        "sharpness": ("proc", dshow.PROC_SHARPNESS),
        "gamma": ("proc", dshow.PROC_GAMMA),
        "white_balance": ("proc", dshow.PROC_WHITE_BALANCE),
        "backlight": ("proc", dshow.PROC_BACKLIGHT),
        "gain": ("proc", dshow.PROC_GAIN),
        "exposure": ("cam", 4),
        "focus": ("cam", 6),
        # Extra controls this camera exposes beyond the usual set. wb_mode is
        # a white-balance MODE selector (0-3, firmware default 3) and a wrong
        # value shows up as a persistent colour cast that no Kelvin value
        # fixes; anti_flicker wrong for local mains shows up as dark banding.
        "wb_mode": ("proc", dshow.PROC_WB_COMPONENT),
        "anti_flicker": ("proc", dshow.PROC_POWERLINE),
    }

    def _image_iface(self, kind):
        return self.dev.proc_amp if kind == "proc" else self.dev.cam_ctrl

    def image_controls(self) -> dict:
        """All supported image properties with ranges and current values."""
        out = {}
        for name, (kind, pid) in self.IMAGE_PROPS.items():
            iface = self._image_iface(kind)
            if iface is None:
                continue
            try:
                lo, hi, step, default, caps = iface.GetRange(pid)
                value, flags = iface.Get(pid)
            except COMError:
                continue
            out[name] = {"min": lo, "max": hi, "step": step,
                         "default": default, "value": value,
                         "auto": bool(flags & dshow.FLAGS_AUTO),
                         "can_auto": bool(caps & dshow.FLAGS_AUTO)}
        return out

    def set_image(self, name: str, value: int) -> bool:
        kind, pid = self.IMAGE_PROPS[name]
        iface = self._image_iface(kind)
        if iface is None:
            return False
        try:
            lo, hi, _, _, _ = iface.GetRange(pid)
            iface.Set(pid, max(lo, min(hi, int(value))), dshow.FLAGS_MANUAL)
            return True
        except COMError:
            return False

    def set_image_auto(self, name: str, auto: bool) -> bool:
        kind, pid = self.IMAGE_PROPS[name]
        iface = self._image_iface(kind)
        if iface is None:
            return False
        try:
            value, _flags = iface.Get(pid)
            iface.Set(pid, value,
                      dshow.FLAGS_AUTO if auto else dshow.FLAGS_MANUAL)
            return True
        except COMError:
            return False

    # OBSBOT Center's own defaults, confirmed against this camera's firmware
    # (GetRange default) — the five colour sliders all centre at 50, white
    # balance 5000K with auto on, exposure/focus auto, backlight 9.
    OBSBOT_DEFAULTS = {
        "brightness": (50, False), "contrast": (50, False),
        "hue": (50, False), "saturation": (50, False),
        "sharpness": (50, False), "backlight": (9, False),
        "white_balance": (5000, True), "exposure": (-5, True),
        "focus": (0, True), "wb_mode": (3, False),
    }

    def apply_obsbot_defaults(self) -> None:
        """Restore the camera to OBSBOT Center's documented default look.

        Gain is deliberately left alone: its firmware 'default' is 1, which is
        near-black on this camera, and auto exposure manages it in practice.
        """
        for name, (value, auto) in self.OBSBOT_DEFAULTS.items():
            if name not in self.IMAGE_PROPS:
                continue
            kind, pid = self.IMAGE_PROPS[name]
            iface = self._image_iface(kind)
            if iface is None:
                continue
            try:
                lo, hi, _s, _d, caps = iface.GetRange(pid)
                use_auto = auto and bool(caps & dshow.FLAGS_AUTO)
                iface.Set(pid, max(lo, min(hi, value)),
                          dshow.FLAGS_AUTO if use_auto else dshow.FLAGS_MANUAL)
            except COMError:
                continue

    def reset_image(self, baseline: dict | None = None) -> None:
        """Restore image settings.

        With a baseline (captured when the app started) this puts the camera
        back exactly how the user had it. Driver "defaults" are NOT a safe
        target: this camera reports gain default 1 against a working value of
        19, so a plain defaults-reset visibly darkens the picture.
        """
        for name, (kind, pid) in self.IMAGE_PROPS.items():
            iface = self._image_iface(kind)
            if iface is None:
                continue
            try:
                if baseline and name in baseline:
                    b = baseline[name]
                    iface.Set(pid, b["value"],
                              dshow.FLAGS_AUTO if b["auto"]
                              else dshow.FLAGS_MANUAL)
                    continue
                _lo, _hi, _step, default, caps = iface.GetRange(pid)
                flags = (dshow.FLAGS_AUTO if caps & dshow.FLAGS_AUTO
                         else dshow.FLAGS_MANUAL)
                iface.Set(pid, default, flags)
            except COMError:
                continue

    # -- diagnostics ---------------------------------------------------------

    def self_test(self) -> dict:
        """Non-destructive check of both control channels."""
        report = {"name": self.name, "uvc": False, "vendor": self.has_vendor_channel}
        try:
            pan, tilt, zoom = self.get_position()
            report["uvc"] = True
            report["position"] = {"pan": pan, "tilt": tilt, "zoom": zoom}
            report["pan_range"] = self.pan_range[:2]
            report["tilt_range"] = self.tilt_range[:2]
            report["zoom_range"] = self.zoom_range[:2]
        except COMError as e:
            report["uvc_error"] = str(e)
        if self.has_vendor_channel:
            # Tiny nudge over the vendor speed channel proves the XU accepts
            # frames: 5 deg/s for 200 ms is barely perceptible.
            moved = self.gimbal_speed(5.0, 0.0)
            time.sleep(0.2)
            self.gimbal_stop()
            time.sleep(0.2)
            self.gimbal_speed(-5.0, 0.0)
            time.sleep(0.2)
            self.gimbal_stop()
            report["vendor_send_ok"] = moved
        return report
