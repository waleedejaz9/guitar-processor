"""Tests for the patch library (web/library.py, web/library_api.py). Run: python tests/test_library.py"""
from __future__ import annotations

import base64
import secrets
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "web"))
sys.path.insert(0, str(ROOT / "ampero"))
import library_api  # noqa: E402
from library import Library, Player  # noqa: E402
from prst import Patch  # noqa: E402
from server import handle_api  # noqa: E402

PRST = (ROOT / "patches/packs/tele-worship/03-wp-dotted.prst").read_bytes()
FILE = base64.b64encode(PRST).decode()
OWNER, FRIEND = secrets.token_urlsafe(32), secrets.token_urlsafe(32)


def fresh():
    library_api.use(Library(":memory:"))


def call(path, body=None, key=None, name=None, query=""):
    return handle_api(path, body, query, key, name)


def save(key=OWNER, **extra):
    status, r = call("/api/library/save", {"file": FILE, "note": "first", **extra}, key, "Owner")
    assert status == 200, r
    return r


def test_versions():
    fresh()
    tok = save(title="Dotted lead", recipe={"name": "x", "guitar": {"profile": "squier-tele-affinity"}})["token"]
    assert save(token=tok, note="more reverb")["version"] == 2
    _, d = call(f"/api/library/p/{tok}", None, OWNER)
    assert d["mine"] and d["versions"] == 2 and d["guitar"] == "squier-tele-affinity"
    assert [v["note"] for v in d["history"]] == ["more reverb", "first"]
    assert [bool(v["has_recipe"]) for v in d["history"]] == [False, True]
    _, v1 = call(f"/api/library/p/{tok}/v/1", None, OWNER)
    assert base64.b64decode(v1["file"]) == PRST and v1["recipe"]["name"] == "x"
    _, mine = call("/api/library/mine", None, OWNER)
    assert [p["title"] for p in mine["patches"]] == ["Dotted lead"]
    assert call("/api/library/mine", None, OWNER, query="q=nothing-like-this")[1]["patches"] == []


def test_private_until_shared():
    fresh()
    tok = save()["token"]
    for key in (FRIEND, None):
        assert call(f"/api/library/p/{tok}", None, key)[0] == 404
        assert call(f"/api/library/p/{tok}/v/1", None, key)[0] == 404
    assert call(f"/api/library/p/{tok}/rate", {"stars": 5}, FRIEND)[0] == 404
    assert call(f"/api/library/p/{tok}/update", {"shared": True}, FRIEND)[0] == 404
    assert call(f"/api/library/p/{tok}/update", {"shared": True}, OWNER)[0] == 200
    status, d = call(f"/api/library/p/{tok}", None, FRIEND)
    assert status == 200 and not d["mine"] and d["owner_name"] == "Owner"
    assert call(f"/api/library/p/{tok}", None, None)[0] == 200  # link works without a key
    call(f"/api/library/p/{tok}/update", {"shared": False}, OWNER)
    assert call(f"/api/library/p/{tok}", None, FRIEND)[0] == 404


def test_only_owner_changes():
    fresh()
    tok = save()["token"]
    call(f"/api/library/p/{tok}/update", {"shared": True}, OWNER)
    assert call("/api/library/save", {"file": FILE, "token": tok}, FRIEND)[0] == 403
    assert call(f"/api/library/p/{tok}/update", {"title": "mine now"}, FRIEND)[0] == 403
    assert call(f"/api/library/p/{tok}/delete", {}, FRIEND)[0] == 403
    assert call(f"/api/library/p/{tok}/update", {"title": "  "}, OWNER)[0] == 400
    assert call(f"/api/library/p/{tok}/update", {"title": "Renamed"}, OWNER)[0] == 200
    assert call(f"/api/library/p/{tok}", None, OWNER)[1]["title"] == "Renamed"


def test_ratings():
    fresh()
    tok = save()["token"]
    call(f"/api/library/p/{tok}/update", {"shared": True}, OWNER)
    assert call(f"/api/library/p/{tok}/rate", {"stars": 4, "comment": "nice"}, FRIEND, "Friend")[1] == \
        {"count": 1, "average": 4.0}
    assert call(f"/api/library/p/{tok}/rate", {"stars": 2}, FRIEND, "Friend")[1]["average"] == 2.0  # re-rate replaces
    assert call(f"/api/library/p/{tok}/rate", {"stars": 5}, OWNER)[1] == {"count": 2, "average": 3.5}
    assert call(f"/api/library/p/{tok}/rate", {"stars": 6}, FRIEND)[0] == 400
    assert call(f"/api/library/p/{tok}/rate", {"stars": 1}, None)[0] == 403  # needs a key
    _, d = call(f"/api/library/p/{tok}", None, FRIEND)
    assert ("Friend", True) in [(r["name"], r["mine"]) for r in d["ratings"]]
    assert call(f"/api/library/p/{tok}/rate", {"stars": 0}, FRIEND)[1] == {"count": 1, "average": 5.0}


def test_copy_and_delete():
    fresh()
    tok = save(title="Original")["token"]
    save(token=tok, note="v2")
    assert call(f"/api/library/p/{tok}/copy", {}, FRIEND)[0] == 404  # not shared yet
    call(f"/api/library/p/{tok}/update", {"shared": True}, OWNER)
    status, c = call(f"/api/library/p/{tok}/copy", {"version": 1}, FRIEND, "Friend")
    assert status == 200
    _, d = call(f"/api/library/p/{c['token']}", None, FRIEND)
    assert d["mine"] and d["title"] == "Original" and d["copied_from"] == tok and not d["shared"]
    assert "Owner's 'Original' v1" in d["history"][0]["note"]
    assert call(f"/api/library/p/{tok}/delete", {}, OWNER)[0] == 200
    assert call(f"/api/library/p/{tok}", None, OWNER)[0] == 404
    assert call(f"/api/library/p/{c['token']}", None, FRIEND)[0] == 200  # the copy survives


def test_bad_input():
    fresh()
    assert call("/api/library/save", {"file": FILE}, None)[0] == 403
    assert call("/api/library/save", {"file": FILE}, "too-short")[0] == 403
    assert call("/api/library/save", {"file": base64.b64encode(b"nope" * 30).decode()}, OWNER)[0] == 400
    assert call("/api/library/save", {"file": FILE, "recipe": [1]}, OWNER)[0] == 400
    assert call("/api/library/save", {"file": FILE, "token": "doesnotexist1"}, OWNER)[0] == 404
    assert call("/api/library/mine", None, None)[0] == 403
    assert call("/api/library/p/x", None, OWNER)[0] == 404
    assert call("/api/library/p/abcdefghij/explode", {}, OWNER)[0] == 404
    assert call("/api/library/save", [1], OWNER)[0] == 400
    long = save(title="t" * 500, note="n" * 5000)["token"]
    _, d = call(f"/api/library/p/{long}", None, OWNER)
    assert len(d["title"]) == 60 and len(d["history"][0]["note"]) == 2000


def test_player_key_is_hashed_and_file_persists():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "lib.db"
        lib = Library(path)
        tok = lib.save(Player(OWNER, "Owner"), PRST, name="WP Dotted", firmware="4.0")["token"]
        again = Library(path)  # reopened from disk
        assert again.get(tok, Player(OWNER))["versions"] == 1
        assert OWNER.encode() not in path.read_bytes()  # only the key's hash is stored
        assert Patch.decode(base64.b64decode(again.version(tok, 1, Player(OWNER))["file"])).name == "WP Dotted"
        del lib, again


def test_zoom_and_pod_go_patches():
    fresh()
    zoom = (ROOT / "patches/g1xon-get-lucky-funk.zoom.json").read_bytes()
    st, r = call("/api/library/save", {"file": base64.b64encode(zoom).decode(), "title": "Get Lucky"}, OWNER, "Owner")
    assert st == 200, r
    _, d = call(f"/api/library/p/{r['token']}", None, OWNER)
    assert d["device"] == "zoom-g1x-on" and d["guitar"] == "squier-affinity-strat-jr-hss"
    assert "FD COMBO" in d["latest"]["summary"] and not d["latest"]["firmware"]
    _, v = call(f"/api/library/p/{r['token']}/v/1", None, OWNER)
    assert base64.b64decode(v["file"]) == zoom
    # an Ampero file can't become a version of a Zoom patch
    st, err = call("/api/library/save", {"file": FILE, "token": r["token"]}, OWNER, "Owner")
    assert st == 400 and "different device" in err["error"], err
    pgp = next((ROOT / "patches").rglob("*.pgp"), None)
    if pgp:
        st, r = call("/api/library/save", {"file": base64.b64encode(pgp.read_bytes()).decode()}, OWNER, "Owner")
        assert st == 200 and call(f"/api/library/p/{r['token']}", None, OWNER)[1]["device"] == "podgo", r
    assert save()["token"]  # Ampero still works


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for t in tests:
        t()
        print("ok  ", t.__name__)
    print(f"{len(tests)} passed")
