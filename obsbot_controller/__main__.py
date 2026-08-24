"""CLI entry point.

    python -m obsbot_controller              start the app + open the UI
    python -m obsbot_controller --no-browser run without opening a browser
    python -m obsbot_controller --list       list cameras and controllers
    python -m obsbot_controller --test       camera self-test
    python -m obsbot_controller --input-test show live gamepad values
    python -m obsbot_controller --ai on|off  one-shot AI tracking toggle
    python -m obsbot_controller --recenter   one-shot gimbal recenter
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import webbrowser
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    ap = argparse.ArgumentParser(prog="obsbot-controller",
                                 description="Gamepad control for OBSBOT PTZ webcams")
    ap.add_argument("--no-browser", action="store_true",
                    help="run the app without opening the UI in a browser")
    ap.add_argument("--list", action="store_true", help="list cameras and controllers")
    ap.add_argument("--test", action="store_true", help="camera self-test")
    ap.add_argument("--input-test", action="store_true",
                    help="show live gamepad axis/button values")
    ap.add_argument("--ai", choices=["on", "off"], help="one-shot AI tracking toggle")
    ap.add_argument("--recenter", action="store_true", help="one-shot recenter")
    ap.add_argument("--camera", default=None, help="camera name substring")
    ap.add_argument("--profile", default=None, help="path to a controller profile JSON")
    ap.add_argument("--config", default=str(PROJECT_ROOT / "config.json"),
                    help="path to config.json")
    args = ap.parse_args()

    from .app import Config
    cfg = Config.load(Path(args.config))
    camera_match = args.camera or cfg.camera

    if args.list:
        from . import dshow
        print("cameras:")
        for i, n in enumerate(dshow.list_video_devices()):
            print(f"  [{i}] {n}")
        from .gamepad import Gamepad
        from .profiles import load_profiles
        pad = Gamepad(load_profiles(PROJECT_ROOT / "profiles"),
                      ignore=cfg.ignore_controllers)
        import pygame
        print("controllers:")
        for i in range(pygame.joystick.get_count()):
            j = pygame.joystick.Joystick(i)
            print(f"  [{i}] {j.get_name()} (axes={j.get_numaxes()} "
                  f"buttons={j.get_numbuttons()})")
        if pad.connected and pad.profile:
            print(f"active: {pad.name} -> profile '{pad.profile.name}'")
        return 0

    if args.test:
        from .camera import ObsbotCamera
        cam = ObsbotCamera(camera_match)
        print(json.dumps(cam.self_test(), indent=2, default=str))
        return 0

    if args.ai:
        from .camera import ObsbotCamera
        cam = ObsbotCamera(camera_match)
        ok = cam.set_ai_tracking(args.ai == "on")
        print(f"AI tracking {args.ai}: {'ok' if ok else 'FAILED (no vendor channel)'}")
        return 0 if ok else 1

    if args.recenter:
        from .camera import ObsbotCamera
        cam = ObsbotCamera(camera_match)
        cam.recenter()
        print("recentered")
        return 0

    if args.input_test:
        from .gamepad import Gamepad
        from .profiles import load_profiles
        pad = Gamepad(load_profiles(PROJECT_ROOT / "profiles"),
                      ignore=cfg.ignore_controllers)
        if not pad.connected:
            print("no controller found")
            return 1
        print(f"controller: {pad.name} - move sticks / press buttons, Ctrl+C to quit")
        try:
            while True:
                pad.poll()  # keeps hotplug working
                axes, buttons = pad.raw_state()
                a = " ".join(f"a{i}:{v:+.2f}" for i, v in enumerate(axes))
                b = "".join(str(i % 10) if v else "." for i, v in enumerate(buttons))
                print(f"\r{a}  [{b}]   ", end="", flush=True)
                time.sleep(0.05)
        except KeyboardInterrupt:
            print()
        return 0

    # --- normal run: worker loop + web UI (the UI is the browser) ---
    from .app import ControllerApp
    from .profiles import Profile
    from .webviewer import ensure_server
    override = Profile.load(Path(args.profile)) if args.profile else None
    app = ControllerApp(cfg, profile_override=override,
                        camera_match=camera_match,
                        config_path=Path(args.config))
    port = ensure_server({"app": app})
    url = f"http://127.0.0.1:{port}/"
    print(f"OBSBOT Controller running\n  UI:       {url}\n"
          f"  OBS dock: {url}obs-dock\n  overlay:  {url}viewer?transparent=1\n")
    if not args.no_browser:
        webbrowser.open(url)
    app.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
