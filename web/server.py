"""Local web server for the patch tools. Standard library only.

Usage:
  python web/server.py [--port 8000] [--host 127.0.0.1] [--db data/library.db]
then open http://127.0.0.1:8000

API (JSON in and out; patch files travel as base64. Only the library (#16) is stored, in SQLite):
  GET  /api/meta                                   devices, firmwares, guitars, quick fixes, Claude ready?
  GET  /api/tones                                  saved tones
  /api/library/...                                 the patch library (#16), see library_api.py
  POST /api/make     {tone, guitar, pickup, ...}   -> {file, name, recipe, report, breakdown}  (#14; Zoom: zoom, POD Go: pgp)
  POST /api/zoom/sysex {patch, device, action, slot, pedal} -> {messages, notes}  (#19, Zoom over USB MIDI)
  POST /api/zoom/decode {hex}                      -> {patch, unknown}  (a dump read from the pedal)
  POST /api/translate {source: prst|zoom|pgp, device} -> make-style result + {missing, source}  (#20)
  GET  /api/ir/cabs                                -> the Ampero's cabs, to find IRs for  (#18)
  POST /api/ir/suggest {cab} or {family, group, size} -> IR packs for that cab  (#18)
  POST /api/ir/online {cab} or {gear, family, group, size} -> starts a web search for free IRs (#39)
  GET  /api/ir/online?job=<job>                    -> {status: running|done|error, packs, summary}
  POST /api/ir/convert {files: [{name, data}], channel, keep_delay, normalize} -> converted IRs  (#17)
  POST /api/describe {file, firmware}              -> breakdown (Ampero .prst, Zoom .zoom.json or POD Go .pgp)
  POST /api/apply    {file, firmware, edits}       -> {file, changes, by_hand, breakdown}
"""
from __future__ import annotations

import base64
import binascii
import json
import mimetypes
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import device_edit  # noqa: E402
import ir_api  # noqa: E402
import library_api  # noqa: E402
import make_api  # noqa: E402
import patch_api  # noqa: E402

STATIC = HERE / "static"
MAX_BODY = 256 * 1024
# Strict browser policy: only this site's own scripts, styles and data; no framing, no plugins.
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; "
       "connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; "
       "frame-ancestors 'none'")
IR_MAX_BODY = 32 * 1024 * 1024   # /api/ir/convert carries WAV files or a zipped IR pack (base64)


def _file(body: dict) -> bytes:
    try:
        return base64.b64decode(body.get("file", ""), validate=True)
    except (binascii.Error, TypeError, ValueError):
        raise ValueError("file must be base64") from None


def handle_api(path: str, body: dict | None, query: str = "", key: str | None = None,
               name: str | None = None) -> tuple[int, dict]:
    """(status, JSON reply). Kept apart from the handler class so tests can call it.

    key/name: the X-Player-Key / X-Player-Name headers (library routes only)."""
    try:
        if path.startswith("/api/library/"):
            if body is not None and not isinstance(body, dict):
                return 400, {"error": "POST a JSON object"}
            return library_api.handle(path, query, body, key, name)
        if path == "/api/meta" and body is None:
            return 200, {**patch_api.meta(), **make_api.meta()}
        if path == "/api/ir/cabs" and body is None:
            return 200, ir_api.cabs()
        if path == "/api/ir/online" and body is None:
            return 200, ir_api.online_status(query)
        if path == "/api/tones" and body is None:
            return 200, {"tones": make_api.library()}
        if body is None or not isinstance(body, dict):
            return 405 if body is None else 400, {"error": "POST a JSON object"}
        if path == "/api/make":
            return 200, make_api.make(body)
        if path == "/api/zoom/sysex":
            return 200, make_api.zoom_plan(body)
        if path == "/api/zoom/decode":
            return 200, make_api.zoom_decode(body)
        if path == "/api/ir/convert":
            return 200, ir_api.convert(body)
        if path == "/api/ir/suggest":
            return 200, ir_api.suggest(body)
        if path == "/api/ir/online":
            return 200, ir_api.online(body)
        if path == "/api/translate":
            return 200, make_api.translate(body)
        firmware = str(body.get("firmware", "4.0"))
        if path in ("/api/describe", "/api/apply"):
            data = _file(body)
            device = device_edit.detect(data)        # the file says which device it's for
            if device == "ampero":
                describe = lambda d: {**patch_api.describe(d, firmware), **patch_api.DEVICE_INFO}  # noqa: E731
                change = lambda d, e: patch_api.apply(d, e, firmware)  # noqa: E731
            else:
                describe = lambda d: device_edit.describe(d, device)  # noqa: E731
                change = lambda d, e: device_edit.apply(d, e, device)  # noqa: E731
            if path == "/api/describe":
                return 200, describe(data)
            data, changes, by_hand = change(data, body.get("edits") or {})
            return 200, {"file": base64.b64encode(data).decode("ascii"), "changes": changes,
                         "by_hand": by_hand, "breakdown": describe(data)}
        return 404, {"error": "no such API"}
    except ValueError as e:
        return 400, {"error": str(e)}
    except (TypeError, KeyError, AttributeError) as e:  # wrong JSON shapes, e.g. a list where a number goes
        return 400, {"error": f"bad request ({type(e).__name__}: {e})"}


class Handler(BaseHTTPRequestHandler):
    server_version = "PatchTools/1"

    def _send(self, status: int, payload: bytes, ctype: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=(), midi=(self)")
        self.end_headers()
        self.wfile.write(payload)

    def _json(self, status: int, obj: dict) -> None:
        self._send(status, json.dumps(obj).encode("utf-8"), "application/json; charset=utf-8")

    def _player(self) -> tuple[str | None, str | None]:
        name = self.headers.get("X-Player-Name")
        return self.headers.get("X-Player-Key"), unquote(name) if name else None

    def do_GET(self) -> None:  # noqa: N802
        path, _, query = self.path.partition("?")
        if path.startswith("/api/"):
            self._json(*self._safe(path, None, query))
            return
        rel = "index.html" if path in ("/", "") else path.lstrip("/")
        target = (STATIC / rel).resolve()
        if not target.is_relative_to(STATIC) or not target.is_file():
            self._json(404, {"error": "not found"})
            return
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        self._send(200, target.read_bytes(), ctype)

    def do_POST(self) -> None:  # noqa: N802
        path, _, query = self.path.partition("?")
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0:
            self._json(400, {"error": "bad Content-Length"})
            return
        if length > (IR_MAX_BODY if path == "/api/ir/convert" else MAX_BODY):
            self._json(413, {"error": "request too large" + (" (24 MB of IR files at a time)" if path == "/api/ir/convert" else "")})
            return
        try:
            body = json.loads(self.rfile.read(length) or b"null")
        except json.JSONDecodeError:
            self._json(400, {"error": "body must be JSON"})
            return
        self._json(*self._safe(path, body if body is not None else {}, query))

    def _safe(self, path: str, body, query: str) -> tuple[int, dict]:
        """Any unexpected error becomes a plain 500 answer (logged here), never a dropped connection."""
        try:
            return handle_api(path, body, query, *self._player())
        except Exception:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            return 500, {"error": "something went wrong on the server; the details are in its log"}

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write(f"{self.address_string()} {fmt % args}\n")


def main(args: list[str]) -> int:
    import os
    if "--db" in args:
        os.environ["PATCH_LIBRARY_DB"] = args[args.index("--db") + 1]
    port = int(args[args.index("--port") + 1]) if "--port" in args else 8000
    host = args[args.index("--host") + 1] if "--host" in args else "127.0.0.1"
    make_api.LOCAL_SERVER = host in ("127.0.0.1", "localhost", "::1")
    srv = ThreadingHTTPServer((host, port), Handler)
    print(f"Patch tools on http://{host}:{port}  (Ctrl+C to stop)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
