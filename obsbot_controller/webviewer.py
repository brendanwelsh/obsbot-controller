"""Local web server: dashboard, skin viewer, OBS dock, and the control API.

Serves (localhost only, port 8765+):
  /            dashboard SPA (virtual joystick, zoom, presets, settings)
  /viewer      skin-only controller viewer (OBS browser source friendly)
  /obs-dock    compact OBS-native-styled camera dock
  /state       live JSON telemetry (the worker's full telemetry dict)
  /control     POST {cmd, arg} -> worker command queue
  /skins-list  skins under skins/web (folders with skin.json)
  /web/*       app static assets, /skins/* skin folders
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PKG_WEB = Path(__file__).resolve().parent / "web"
PROJECT_ROOT = Path(__file__).resolve().parent.parent
SKINS_WEB = PROJECT_ROOT / "skins" / "web"

DEFAULT_PORT = 8765

MIME = {".html": "text/html; charset=utf-8", ".css": "text/css",
        ".js": "application/javascript", ".png": "image/png",
        ".jpg": "image/jpeg", ".svg": "image/svg+xml", ".gif": "image/gif",
        ".json": "application/json", ".md": "text/plain; charset=utf-8"}

ALLOWED_COMMANDS = {
    "recenter", "gimbal_home", "zoom_home", "ai_toggle", "sleep_toggle",
    "ui_move", "ui_zoom", "set_zoom", "preset_save", "preset_recall",
    "calibrate", "set_config", "set_controller", "bind", "bind_cancel",
    "set_image", "image_auto", "image_reset", "ai_test", "ai_mode",
    "track_speed", "zone_track", "group_mode", "hand_track", "auto_zoom",
    "control_enable", "ai_work_mode",
}
THUMBS_DIR = PROJECT_ROOT / "preset-thumbs"
MAX_THUMB_BYTES = 2 * 1024 * 1024


def _skins_payload() -> list[dict]:
    skins = []
    if SKINS_WEB.exists():
        for folder in sorted(SKINS_WEB.iterdir()):
            meta_path = folder / "skin.json"
            if not meta_path.exists():
                continue
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            skins.append({
                "id": folder.name,
                "name": meta.get("name", folder.name),
                "css": f"/skins/{folder.name}/{meta.get('css', 'skin.css')}",
                "match": meta.get("match", []),
                "credit": meta.get("credit", ""),
            })
    return skins


def _make_handler(holder: dict):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # keep the console quiet
            pass

        def _send(self, code: int, body: bytes, ctype: str):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_json(self, obj):
            self._send(200, json.dumps(obj, default=str).encode(),
                       "application/json")

        def _send_file(self, path: Path):
            if not path.is_file():
                self._send(404, b"not found", "text/plain")
                return
            ctype = MIME.get(path.suffix.lower(), "application/octet-stream")
            self._send(200, path.read_bytes(), ctype)

        def _static(self, root: Path, rel: str):
            target = (root / rel).resolve()
            try:
                if not target.is_relative_to(root.resolve()):
                    raise ValueError
            except ValueError:
                self._send(403, b"forbidden", "text/plain")
                return
            if target.is_dir():
                target = target / "index.html"
            self._send_file(target)

        def do_OPTIONS(self):
            self._send(204, b"", "text/plain")

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/state":
                app = holder.get("app")
                t = dict(app.telemetry) if app and app.telemetry else {}
                t["app_error"] = holder.get("error")
                self._send_json(t)
            elif path == "/skins-list":
                self._send_json(_skins_payload())
            elif path in ("/", "/index.html"):
                self._send_file(PKG_WEB / "index.html")
            elif path == "/viewer":
                self._send_file(PKG_WEB / "viewer.html")
            elif path == "/obs-dock":
                self._send_file(PKG_WEB / "obsdock.html")
            elif path.startswith("/web/"):
                self._static(PKG_WEB, path[len("/web/"):])
            elif path.startswith("/skins/"):
                self._static(SKINS_WEB, path[len("/skins/"):])
            elif path.startswith("/preset-thumb/"):
                slot = path[len("/preset-thumb/"):].split(".")[0]
                if slot in ("1", "2", "3"):
                    self._send_file(THUMBS_DIR / f"slot-{slot}.jpg")
                else:
                    self._send(404, b"not found", "text/plain")
            else:
                self._send(404, b"not found", "text/plain")

        def do_POST(self):
            path = self.path.split("?")[0]
            if path.startswith("/preset-thumb/"):
                slot = path[len("/preset-thumb/"):]
                length = int(self.headers.get("Content-Length", 0))
                if slot not in ("1", "2", "3") or not 0 < length <= MAX_THUMB_BYTES:
                    self._send(400, b'{"ok": false}', "application/json")
                    return
                THUMBS_DIR.mkdir(exist_ok=True)
                (THUMBS_DIR / f"slot-{slot}.jpg").write_bytes(
                    self.rfile.read(length))
                self._send_json({"ok": True})
                return
            if path != "/control":
                self._send(404, b"not found", "text/plain")
                return
            app = holder.get("app")
            if app is None:
                self._send(503, b'{"ok": false, "error": "app not ready"}',
                           "application/json")
                return
            try:
                length = int(self.headers.get("Content-Length", 0))
                data = json.loads(self.rfile.read(length) or b"{}")
                cmd = data.get("cmd")
                if cmd not in ALLOWED_COMMANDS:
                    self._send(400, b'{"ok": false, "error": "unknown cmd"}',
                               "application/json")
                    return
                app.commands.put((cmd, data.get("arg")))
                self._send_json({"ok": True})
            except (ValueError, json.JSONDecodeError):
                self._send(400, b'{"ok": false, "error": "bad json"}',
                           "application/json")

    return Handler


class _Server(ThreadingHTTPServer):
    # On Windows, SO_REUSEADDR lets a second process bind an in-use port
    # without an error (connections keep going to the first process). Disable
    # it so an occupied port raises OSError and the port scan below works.
    allow_reuse_address = False


def ensure_server(holder: dict, port: int = DEFAULT_PORT) -> int:
    """Start the viewer server once per process; returns the port."""
    if "webserver" in holder:
        return holder["webserver_port"]
    handler = _make_handler(holder)
    srv = None
    for p in range(port, port + 10):  # tolerate an occupied port
        try:
            srv = _Server(("127.0.0.1", p), handler)
            port = p
            break
        except OSError:
            continue
    if srv is None:
        raise RuntimeError("no free port for web viewer")
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    holder["webserver"] = srv
    holder["webserver_port"] = port
    return port
