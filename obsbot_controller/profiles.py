"""Controller profiles: map physical gamepad axes/buttons to camera actions.

A profile is a JSON file in the ``profiles/`` directory:

    {
      "name": "SDL standard gamepad",
      "match": ["*"],                  // joystick-name substrings; "*" = fallback
      "axes":    {"pan": 0, "tilt": 1, "zoom": 3,
                  "zoom_out_trigger": 4, "zoom_in_trigger": 5},
      "invert":  {"pan": false, "tilt": false, "zoom": false},
      "buttons": {"recenter": 0, "ai_toggle": 1, "sleep_toggle": 3,
                  "slow": 9, "fast": 10, "zoom_in": 11, "zoom_out": 12},
      "deadzone": 0.15,
      "trigger_rest": -1.0             // resting value of trigger axes
    }

Actions: pan/tilt (left stick), zoom (right stick), zoom triggers, and the
buttons above. Any action can be omitted. New controllers = new JSON file, no
code changes.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

AXIS_ACTIONS = ("pan", "tilt", "zoom", "zoom_out_trigger", "zoom_in_trigger")
BUTTON_ACTIONS = ("recenter", "gimbal_home", "zoom_home", "ai_toggle",
                  "sleep_toggle", "slow", "fast",
                  "zoom_in", "zoom_out", "zoom_full_in", "zoom_full_out",
                  "speed_up", "speed_down",
                  "preset_1", "preset_2", "preset_3")


@dataclass
class Profile:
    name: str
    match: list[str]
    axes: dict[str, int]
    invert: dict[str, bool] = field(default_factory=dict)
    buttons: dict[str, int] = field(default_factory=dict)
    deadzone: float = 0.15
    trigger_rest: float = -1.0
    path: str = ""

    @classmethod
    def load(cls, path: Path) -> "Profile":
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            name=data.get("name", path.stem),
            match=data.get("match", []),
            axes=data.get("axes", {}),
            invert=data.get("invert", {}),
            buttons=data.get("buttons", {}),
            deadzone=float(data.get("deadzone", 0.15)),
            trigger_rest=float(data.get("trigger_rest", -1.0)),
            path=str(path),
        )

    def save(self) -> None:
        if not self.path:
            return
        data = {"name": self.name, "match": self.match, "axes": self.axes,
                "invert": self.invert, "buttons": self.buttons,
                "deadzone": self.deadzone, "trigger_rest": self.trigger_rest}
        Path(self.path).write_text(json.dumps(data, indent=2) + "\n",
                                   encoding="utf-8")

    def matches(self, joystick_name: str) -> bool:
        name = joystick_name.lower()
        return any(m != "*" and m.lower() in name for m in self.match)

    def is_fallback(self) -> bool:
        return "*" in self.match


def load_profiles(directory: Path) -> list[Profile]:
    profiles = []
    for f in sorted(directory.glob("*.json")):
        try:
            profiles.append(Profile.load(f))
        except (json.JSONDecodeError, KeyError) as e:
            print(f"warning: skipping profile {f.name}: {e}")
    return profiles


def pick_profile(profiles: list[Profile], joystick_name: str) -> Profile | None:
    for p in profiles:
        if p.matches(joystick_name):
            return p
    for p in profiles:
        if p.is_fallback():
            return p
    return None
