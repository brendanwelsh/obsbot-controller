"""OBSBOT vendor protocol: V3 frames sent to the UVC Extension Unit.

Reverse-engineered protocol (Tiny 2, verified compatible with Tiny 3):
https://github.com/lxman/obsbot-mcp/blob/master/PROTOCOL.md

Frame: 60 bytes, zero padded.
  [0]     0xAA magic
  [1]     flags: 0x25 = SET with nested payload, 0x01 = header-only GET
  [2:4]   seq u16le
  [4:6]   len u16le = 12 (bytes covered by header token)
  [6:8]   token u16le = CRC-16/USB over frame[0:12] with token zeroed
  [8]     sender = 0x0A (host)
  [9]     receiver (subsystem: 0x02 camera, 0x03 gimbal, 0x04 AI)
  [10:12] cmd u16le
  [12+]   nested payload segment (when payload non-empty):
          len2 u16le @12, token2 u16le @14 (CRC over [12:16+len2] with token2
          zeroed), data @16
"""
from __future__ import annotations

import struct


def crc16_usb(data: bytes) -> int:
    """CRC-16/USB: poly 0xA001 (reflected), init 0xFFFF, xorout 0xFFFF."""
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc ^ 0xFFFF


FLAG_SET = 0x25
FLAG_GET = 0x01
SENDER_HOST = 0x0A

RECEIVER_CAMERA = 0x02
RECEIVER_GIMBAL = 0x03
RECEIVER_AI = 0x04


def build_frame(seq: int, cmd: int, receiver: int, payload: bytes = b"",
                flags: int = FLAG_SET) -> bytes:
    frame = bytearray(60)
    frame[0] = 0xAA
    frame[1] = flags
    frame[2:4] = struct.pack("<H", seq & 0xFFFF)
    frame[4:6] = struct.pack("<H", 12)
    frame[8] = SENDER_HOST
    frame[9] = receiver
    frame[10:12] = struct.pack("<H", cmd)
    frame[6:8] = struct.pack("<H", crc16_usb(bytes(frame[0:12])))
    if payload:
        n = len(payload)
        frame[12:14] = struct.pack("<H", n)
        frame[16:16 + n] = payload
        seg = bytes(frame[12:16 + n])
        frame[14:16] = struct.pack("<H", crc16_usb(seg))
    return bytes(frame)


# ---------------------------------------------------------------------------
# Command encoders. Each returns (cmd, receiver, payload).
# ---------------------------------------------------------------------------

def cmd_recenter():
    """GIM_SET_MOTOR — return gimbal to home pose."""
    return 0x00C3, RECEIVER_GIMBAL, bytes(6)


def cmd_gimbal_speed(yaw_dps: float, pitch_dps: float, roll_dps: float = 0.0):
    """AI_SET_GIM_SPEED — continuous velocity move, deg/s.

    Wire payload order is [roll, pitch, yaw]. Firmware velocity-yaw is inverted
    relative to position-yaw; negate so +yaw pans the camera's view left,
    matching the position command convention.
    """
    return 0x6484, RECEIVER_AI, struct.pack("<fff", roll_dps, pitch_dps, -yaw_dps)


def cmd_gimbal_move_to(yaw_deg: float, pitch_deg: float, roll_deg: float = 0.0):
    """AI_SET_GIM_MOTOR_DEG — absolute motor-degree move."""
    return 0x6444, RECEIVER_AI, struct.pack("<fff", roll_deg, pitch_deg, yaw_deg)


AI_TRACK_MODES = {
    # name: (subject, view) — subject 0=human 1=animal.
    # Views 0-4 are hardware-verified; 5/6 are the codes that follow the
    # sequence and line up with OBSBOT Center's extra framings.
    "human-normal": (0, 0),
    "human-auto-view": (0, 1),
    "human-close-up": (0, 2),
    "human-half-body": (0, 3),
    "human-full-body": (0, 4),
    "human-headless": (0, 5),
    "human-lower-body": (0, 6),
    "animal-normal": (1, 0),
    "animal-auto-view": (1, 1),
    "animal-close-up": (1, 2),
}


def cmd_ai_track_enable(mode: str = "human-normal"):
    """AI_SET_AI_TRACK_MODE — enable AI tracking with a framing mode."""
    subject, view = AI_TRACK_MODES[mode]
    return 0x0584, RECEIVER_AI, struct.pack("<II", subject, view)


def cmd_ai_track_disable():
    """AI_SET_CANCEL_TARGET — stop tracking the current target."""
    return 0x0504, RECEIVER_AI, b""


def cmd_ai_group_disable():
    """AI_CANCEL_AUTO_GROUP — disable auto group framing."""
    return 0x0644, RECEIVER_AI, b""


def cmd_ai_enable(enabled: bool):
    """AI_SET_AI_ENABLE — master switch for the AI engine."""
    return 0x0244, RECEIVER_AI, struct.pack("<I", 1 if enabled else 0)


def cmd_auto_zoom_enable(enabled: bool):
    """AI_SET_AI_AUTO_ZOOM_ENABLE — firmware auto-framing zoom."""
    return 0x0A44, RECEIVER_AI, struct.pack("<I", 1 if enabled else 0)


# Tiny 3 AI modes. This enum is NOT the Tiny 2 one — OBSBOT renumbered it,
# which is why Tiny 2 framing commands silently do the wrong thing here.
# Source: OBSBOT Center OSC definition (SetAiMode, Tiny 3 / Tiny 3 Lite row),
# and confirmed on hardware: the value is echoed back in AI status byte 1.
AI_WORK_MODES = {
    0: "Human tracking - single",
    1: "Human tracking - group",
    2: "Voice tracking",
    3: "Desk mode",
    4: "Hand tracking",
    5: "Whiteboard",
}


def cmd_ai_work_mode(mode: int):
    """AI_SET_AI_WORK_MODE — the AI selector the Tiny 3 actually honours."""
    return 0x0284, RECEIVER_AI, struct.pack("<I", mode)


def cmd_zoom_ratio(ratio: float):
    """AI_SET_CAMERA_ZOOM_RATIO — vendor absolute zoom (1.0 = wide)."""
    return 0x6884, RECEIVER_AI, struct.pack("<f", ratio)


def cmd_track_speed(level: int):
    """AI_SET_TRACK_MODE — tracking responsiveness (0 standard, 2 sport)."""
    return 0x0CC4, RECEIVER_AI, struct.pack("<I", level)


def cmd_zone_track_enable(enabled: bool):
    """AI_SET_ZONE_TRACK_ENABLE — zone tracking on/off."""
    return 0x08C4, RECEIVER_AI, struct.pack("<I", 1 if enabled else 0)


def cmd_group_mode(enabled: bool):
    """AI_SET_AUTO_GROUP / AI_CANCEL_AUTO_GROUP — group (multi-person) framing."""
    if enabled:
        return 0x0604, RECEIVER_AI, bytes(8)
    return 0x0644, RECEIVER_AI, b""


def cmd_hand_track(enabled: bool):
    """AI_SET_HAND_TRACK — hand/gesture tracking."""
    return 0x2244, RECEIVER_AI, struct.pack("<I", 1 if enabled else 0)


def cmd_preset_recall(slot0: int):
    """AI_SET_GIMBAL_PRESET_TRIG — recall on-device preset (0-based slot)."""
    return 0x39C4, RECEIVER_AI, struct.pack("<Iffff", slot0, 1.0, 1.0, 1.0, 1.0)


def cmd_preset_add(slot0: int, yaw: float, pitch: float, roll: float,
                   zoom_ratio: float):
    """AI_SET_GIMBAL_PRESET_ADD — create preset with pose; -1000 sentinel."""
    return 0x3944, RECEIVER_AI, struct.pack(
        "<Ifffff", slot0, yaw, pitch, roll, zoom_ratio, -1000.0)


def cmd_preset_update(slot0: int, yaw: float, pitch: float, roll: float,
                      zoom_ratio: float):
    """AI_SET_GIMBAL_PRESET_UPDATE — overwrite preset (same shape as ADD)."""
    return 0x3E04, RECEIVER_AI, struct.pack(
        "<Ifffff", slot0, yaw, pitch, roll, zoom_ratio, -1000.0)


def cmd_wake_sleep(sleep: bool):
    """CAM_SET_DEV_STATUS — wake (0) / sleep (1)."""
    return 0xA0C2, RECEIVER_CAMERA, struct.pack("<I", 1 if sleep else 0)
