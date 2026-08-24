"""Gamepad input via pygame/SDL. Works over USB and Bluetooth identically —
SDL sees the same logical device either way, so pairing mode changes nothing
here (though a controller may present a different *name* per mode, which the
profile matcher handles).
"""
from __future__ import annotations

import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", "1")

import pygame  # noqa: E402

from .profiles import Profile, pick_profile  # noqa: E402


class Gamepad:
    """One active joystick, mapped through a Profile. Hot-plug aware."""

    def __init__(self, profiles: list[Profile], ignore: list[str] | None = None,
                 forced_profile: Profile | None = None,
                 lock: str | dict | None = None):
        pygame.init()
        pygame.joystick.init()
        self.profiles = profiles
        self.ignore = [s.lower() for s in (ignore or [])]
        self.forced_profile = forced_profile
        # lock: None = first available; str = name substring;
        # {"name":..., "guid":...} = specific device (guid wins, name fallback)
        self.lock = lock
        self.joystick: pygame.joystick.JoystickType | None = None
        self.profile: Profile | None = None
        self._prev_buttons: dict[str, bool] = {}
        self.scan()

    # -- device management ---------------------------------------------------

    def _ignored(self, name: str) -> bool:
        return any(s in name.lower() for s in self.ignore)

    def _matches_lock(self, j) -> bool:
        if self.lock is None:
            return True
        if isinstance(self.lock, str):
            return self.lock.lower() in j.get_name().lower()
        guid = self.lock.get("guid")
        if guid and j.get_guid() == guid:
            return True
        name = self.lock.get("name")
        return bool(name) and name.lower() in j.get_name().lower()

    def set_lock(self, lock: str | dict | None) -> bool:
        """Change the controller lock and re-attach. Returns connected state."""
        self.lock = lock
        self.joystick = None
        self.profile = None
        self._prev_buttons = {}
        return self.scan()

    def list_pads(self) -> list[dict]:
        pads = []
        for i in range(pygame.joystick.get_count()):
            j = pygame.joystick.Joystick(i)
            pads.append({"index": i, "name": j.get_name(), "guid": j.get_guid(),
                         "ignored": self._ignored(j.get_name())})
        return pads

    def scan(self) -> bool:
        """(Re)pick the first non-ignored joystick. Returns True if connected.

        Never quit/re-init the joystick module here: re-initializing re-fires
        JOYDEVICEADDED for every device, which turned every poll into a rescan
        (reopening the device each tick and eating all input). get_count() is
        live in pygame 2 as long as events are pumped.
        """
        for i in range(pygame.joystick.get_count()):
            j = pygame.joystick.Joystick(i)
            if self._ignored(j.get_name()) or not self._matches_lock(j):
                continue
            self.joystick = j
            self.profile = self.forced_profile or pick_profile(
                self.profiles, j.get_name())
            self._prev_buttons = {}
            return True
        self.joystick = None
        self.profile = None
        return False

    @property
    def connected(self) -> bool:
        return self.joystick is not None

    @property
    def name(self) -> str:
        return self.joystick.get_name() if self.joystick else "(none)"

    # -- polling -------------------------------------------------------------

    def poll(self) -> dict:
        """Pump events, return {axes: {action: -1..1}, pressed: {action: bool},
        held: {action: bool}, hotplug: bool}."""
        hotplug = False
        for event in pygame.event.get():
            if event.type == pygame.JOYDEVICEREMOVED:
                if (self.joystick is not None
                        and event.instance_id == self.joystick.get_instance_id()):
                    self.joystick = None
                    self.profile = None
                    hotplug = True
            elif event.type == pygame.JOYDEVICEADDED and self.joystick is None:
                hotplug = True
        if hotplug and self.joystick is None:
            self.scan()
        axes: dict[str, float] = {}
        pressed: dict[str, bool] = {}
        held: dict[str, bool] = {}
        if self.joystick is None or self.profile is None:
            return {"axes": axes, "pressed": pressed, "held": held,
                    "hotplug": hotplug}
        p = self.profile
        n_axes = self.joystick.get_numaxes()
        for action, idx in p.axes.items():
            if idx >= n_axes:
                continue
            v = self.joystick.get_axis(idx)
            if action.endswith("_trigger"):
                # Normalize trigger from [rest..1] to [0..1].
                rest = p.trigger_rest
                v = (v - rest) / (1.0 - rest) if rest != 1.0 else 0.0
                v = max(0.0, min(1.0, v))
            else:
                if p.invert.get(action, False):
                    v = -v
                if abs(v) < p.deadzone:
                    v = 0.0
                else:
                    # Rescale so motion starts at 0 right outside the deadzone.
                    sign = 1.0 if v > 0 else -1.0
                    v = sign * (abs(v) - p.deadzone) / (1.0 - p.deadzone)
            axes[action] = v
        n_buttons = self.joystick.get_numbuttons()
        for action, idx in p.buttons.items():
            if idx >= n_buttons:
                continue
            down = bool(self.joystick.get_button(idx))
            held[action] = down
            pressed[action] = down and not self._prev_buttons.get(action, False)
            self._prev_buttons[action] = down
        return {"axes": axes, "pressed": pressed, "held": held, "hotplug": hotplug}

    # -- diagnostics ---------------------------------------------------------

    def raw_state(self) -> tuple[list[float], list[bool]]:
        pygame.event.pump()
        if self.joystick is None:
            return [], []
        j = self.joystick
        return ([j.get_axis(i) for i in range(j.get_numaxes())],
                [bool(j.get_button(i)) for i in range(j.get_numbuttons())])
