"""Library routes (#16). Called from server.handle_api with the player taken from request headers.

  GET  /api/library/mine?q=                     my patches
  POST /api/library/save    {file (.prst, .zoom.json or .pgp), firmware, note, recipe?, title?, guitar?, token?}   token -> new version
  GET  /api/library/p/<token>                   patch, versions, ratings (owner, or anyone if shared)
  GET  /api/library/p/<token>/v/<n>             one version's file (+ recipe)
  POST /api/library/p/<token>/rate    {stars, comment}    (stars 0 removes my rating)
  POST /api/library/p/<token>/update  {title?, shared?}
  POST /api/library/p/<token>/copy    {version?}
  POST /api/library/p/<token>/delete
"""
from __future__ import annotations

import base64
import binascii
import os
import re
from urllib.parse import parse_qs

import device_edit
import patch_api
from library import DEFAULT_DB, Forbidden, Library, NotFound, Player

_lib: Library | None = None


def lib() -> Library:
    global _lib
    if _lib is None:
        _lib = Library(os.environ.get("PATCH_LIBRARY_DB") or DEFAULT_DB)
    return _lib


def use(library: Library) -> None:
    """Point the routes at another library (tests)."""
    global _lib
    _lib = library


def _file(body: dict) -> bytes:
    try:
        return base64.b64decode(body.get("file", ""), validate=True)
    except (binascii.Error, TypeError, ValueError):
        raise ValueError("file must be base64") from None


def breakdown(data: bytes, firmware: str = "4.0") -> dict:
    """The file's breakdown, for any device the site reads (Ampero .prst, Zoom .zoom.json, POD Go .pgp)."""
    device = device_edit.detect(data)
    if device == "ampero":
        return {**patch_api.describe(data, firmware), **patch_api.DEVICE_INFO}
    return device_edit.describe(data, device)


def handle(path: str, query: str, body: dict | None, key: str | None, name: str | None) -> tuple[int, dict]:
    try:
        player = Player(key, name) if key else None
        m = re.fullmatch(r"/api/library/p/([A-Za-z0-9_-]{8,40})(?:/(v/(\d+)|rate|update|copy|delete))?", path)
        if body is None:  # GET
            if path == "/api/library/mine":
                if not player:
                    raise Forbidden("missing player key")
                q = parse_qs(query).get("q", [""])[0]
                return 200, {"patches": lib().mine(player, q)}
            if m and m.group(2) is None:
                return 200, lib().get(m.group(1), player)
            if m and m.group(3):
                return 200, lib().version(m.group(1), int(m.group(3)), player)
            return 404, {"error": "no such API"}

        if not player:
            raise Forbidden("missing player key")
        if path == "/api/library/save":
            data = _file(body)
            firmware = str(body.get("firmware", "4.0"))
            info = breakdown(data, firmware)  # validates the file
            recipe = body.get("recipe")
            if recipe is not None and not isinstance(recipe, dict):
                raise ValueError("recipe must be an object")
            made_for = info.get("made_for")
            guitar = (body.get("guitar") or (recipe or {}).get("guitar", {}).get("profile")
                      or (made_for.get("profile") if isinstance(made_for, dict) else made_for))
            return 200, lib().save(player, data, name=info["name"], firmware=info.get("firmware") or "",
                                   summary=info["summary"], device=info["device_id"],
                                   note=body.get("note") or "", recipe=recipe, title=body.get("title"),
                                   guitar=str(guitar) if guitar else None, token=body.get("token") or None)
        if not m or not m.group(2) or m.group(3):
            return 404, {"error": "no such API"}
        token, action = m.group(1), m.group(2)
        if action == "rate":
            stars = int(body.get("stars", 0))
            if stars == 0:
                lib().unrate(token, player)
                return 200, lib().get(token, player)["rating"]
            return 200, lib().rate(token, player, stars, body.get("comment") or "")
        if action == "update":
            shared = body.get("shared")
            lib().update(token, player, title=body.get("title"),
                         shared=None if shared is None else bool(shared))
            return 200, {"ok": True}
        if action == "copy":
            v = body.get("version")
            return 200, lib().copy(token, int(v) if v else None, player)
        if action == "delete":
            lib().delete(token, player)
            return 200, {"ok": True}
        return 404, {"error": "no such API"}
    except NotFound as e:
        return 404, {"error": str(e)}
    except Forbidden as e:
        return 403, {"error": str(e)}
