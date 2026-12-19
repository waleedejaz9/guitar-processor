"""Patch library (#16): save patches, keep every version, rate them, share them by link.

Storage is one SQLite file (data/library.db by default, standard library only).

Identity is light on purpose (no accounts yet): each browser makes a random player key and
sends it with every request. The server stores only its SHA-256, so the database can't be
used to act as someone. The key decides what you own; a display name is shown to friends.
Copying the key to another browser gives that browser the same library.

Patches are private until shared. A shared patch can be opened by anyone with its link
(an unguessable token): they can download any version, open it in the editor, rate it and
save a copy into their own library.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = ROOT / "data" / "library.db"

TITLE_MAX = 60
NOTE_MAX = 2000
COMMENT_MAX = 500
NAME_MAX = 40
RECIPE_MAX = 128 * 1024
MAX_PATCHES = 2000      # per player
MAX_VERSIONS = 200      # per patch

SCHEMA = """
CREATE TABLE IF NOT EXISTS patches (
  id INTEGER PRIMARY KEY,
  token TEXT NOT NULL UNIQUE,
  owner TEXT NOT NULL,
  owner_name TEXT NOT NULL,
  title TEXT NOT NULL,
  device TEXT NOT NULL,
  guitar TEXT,
  shared INTEGER NOT NULL DEFAULT 0,
  copied_from TEXT,
  created REAL NOT NULL,
  updated REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS patches_owner ON patches(owner, updated);
CREATE TABLE IF NOT EXISTS versions (
  id INTEGER PRIMARY KEY,
  patch_id INTEGER NOT NULL REFERENCES patches(id) ON DELETE CASCADE,
  number INTEGER NOT NULL,
  name TEXT NOT NULL,
  firmware TEXT NOT NULL,
  prst BLOB NOT NULL,
  recipe TEXT,
  note TEXT NOT NULL DEFAULT '',
  summary TEXT NOT NULL DEFAULT '',
  created REAL NOT NULL,
  UNIQUE (patch_id, number)
);
CREATE TABLE IF NOT EXISTS ratings (
  patch_id INTEGER NOT NULL REFERENCES patches(id) ON DELETE CASCADE,
  rater TEXT NOT NULL,
  rater_name TEXT NOT NULL,
  stars INTEGER NOT NULL CHECK (stars BETWEEN 1 AND 5),
  comment TEXT NOT NULL DEFAULT '',
  created REAL NOT NULL,
  PRIMARY KEY (patch_id, rater)
);
"""


class NotFound(ValueError):
    """No such patch, or not visible to this player (same answer, so links can't be probed)."""


class Forbidden(ValueError):
    pass


class Player:
    def __init__(self, key: str | None, name: str | None = None):
        if not key or not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", key):
            raise Forbidden("missing or malformed player key")
        self.id = hashlib.sha256(key.encode("ascii")).hexdigest()
        self.name = clean_text(name or "", NAME_MAX) or "Guitarist"


def clean_text(s, limit: int) -> str:
    s = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", str(s)).strip()
    return s[:limit]


# For the library's cards: what kind of sound a patch is, and its chain, from the saved recipe
# (device-neutral block types) or, for patches without one, from the summary's "(type)" words.
_SUMMARY_TYPES = re.compile(r"\(([a-z][a-z -]+)\)")
_DRIVE = {"overdrive", "distortion", "fuzz", "boost"}


def _character(chain: list[dict], role: str, summary: str, name: str = "") -> str:
    s, n = summary.lower(), name.lower()
    types = {b["type"] for b in chain if b.get("on", True)}
    gain = max((b.get("gain", 0) for b in chain if b["type"] == "amp"), default=None)
    if "acoustic-body" in types or "acoustic-sim" in types or "acoustic" in s or "acoustic" in n:
        return "Acoustic"
    if role == "ambient" or "auto-swell" in types or re.search(r"ambient|\bpad\b|swell", n):
        return "Ambient"
    if gain is not None:
        if gain >= 3:
            return "High gain"
        if gain == 2 or types & _DRIVE:
            return "Crunch"
        return "Edge of breakup" if gain == 1 else "Clean"
    for word, label in (("extreme high-gain", "High gain"), ("high-gain", "High gain"), ("edge-of-breakup", "Edge of breakup"),
                        ("crunch", "Crunch"), ("clean", "Clean")):
        if word in s:
            return label
    return ""


def brief(recipe_json: str | None, summary: str = "") -> dict:
    """{character, chain: [{type, on}], role, pickup, bpm} for a library card."""
    try:
        r = json.loads(recipe_json) if recipe_json else None
    except ValueError:
        r = None
    if isinstance(r, dict) and isinstance(r.get("chain"), list):
        chain = [{"type": str(b.get("type", "")), "on": b.get("enabled", True) is not False,
                  **({"gain": (b.get("match") or {}).get("gain", 0)} if b.get("type") == "amp" else {})}
                 for b in r["chain"] if isinstance(b, dict) and b.get("type")]
        role = str((r.get("intent") or {}).get("role", ""))
        g = r.get("guitar") or {}
        bpm = (r.get("tempo") or {}).get("bpm")
    else:
        types = _SUMMARY_TYPES.findall(summary or "")
        chain = [{"type": "amp"}] if re.search(r"\bamp\b|tone from", summary or "", re.I) else []
        chain += [{"type": t.replace(" ", "-"), "on": True} for t in types if t != "amp"]
        role, g, bpm, r = "", {}, None, {}
    for b in chain:
        b.setdefault("on", True)
    return {"character": _character(chain, role, summary or "", str(r.get("name", ""))), "role": role,
            "chain": [{k: v for k, v in b.items() if k != "gain"} for b in chain],
            "pickup": g.get("pickup"), "bpm": bpm}


class Library:
    def __init__(self, path: Path | str = DEFAULT_DB):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._mem = sqlite3.connect(":memory:", check_same_thread=False) if self.path == ":memory:" else None
        with self._db() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def _db(self):
        db = self._mem or sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        try:
            if not self._mem:
                db.execute("PRAGMA journal_mode = WAL")
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            if not self._mem:
                db.close()

    # --- reading ---------------------------------------------------------------
    def _patch(self, db, token: str, player: Player | None) -> sqlite3.Row:
        row = db.execute("SELECT * FROM patches WHERE token = ?", (str(token),)).fetchone()
        if row is None or (not row["shared"] and (player is None or row["owner"] != player.id)):
            raise NotFound("no such patch, or it isn't shared")
        return row

    def _own(self, db, token: str, player: Player) -> sqlite3.Row:
        row = self._patch(db, token, player)
        if row["owner"] != player.id:
            raise Forbidden("only the owner can change this patch")
        return row

    @staticmethod
    def _rating(db, pid: int) -> dict:
        r = db.execute("SELECT COUNT(*) n, AVG(stars) avg FROM ratings WHERE patch_id = ?", (pid,)).fetchone()
        return {"count": r["n"], "average": round(r["avg"], 2) if r["avg"] is not None else None}

    def _card(self, db, row, player: Player | None) -> dict:
        latest = db.execute("SELECT number, name, firmware, summary, created, recipe FROM versions WHERE patch_id = ? "
                            "ORDER BY number DESC LIMIT 1", (row["id"],)).fetchone()
        look = brief(latest["recipe"] if latest else None, latest["summary"] if latest else "")
        latest = {k: latest[k] for k in latest.keys() if k != "recipe"} if latest else None
        return {"token": row["token"], "title": row["title"], "device": row["device"], "guitar": row["guitar"],
                "owner_name": row["owner_name"], "mine": player is not None and row["owner"] == player.id,
                "shared": bool(row["shared"]), "copied_from": row["copied_from"],
                "created": row["created"], "updated": row["updated"],
                "versions": latest["number"] if latest else 0,
                "latest": latest, "rating": self._rating(db, row["id"]), "look": look}

    def mine(self, player: Player, query: str = "") -> list[dict]:
        with self._db() as db:
            rows = db.execute("SELECT * FROM patches WHERE owner = ? ORDER BY updated DESC", (player.id,)).fetchall()
            cards = [self._card(db, r, player) for r in rows]
        q = query.strip().lower()
        if q:
            cards = [c for c in cards if q in " ".join(str(x) for x in (
                c["title"], c["guitar"], c["latest"] and c["latest"]["summary"])).lower()]
        return cards

    def get(self, token: str, player: Player | None) -> dict:
        with self._db() as db:
            row = self._patch(db, token, player)
            card = self._card(db, row, player)
            card["history"] = [dict(v) for v in db.execute(
                "SELECT number, name, firmware, note, summary, created, recipe IS NOT NULL AS has_recipe "
                "FROM versions WHERE patch_id = ? ORDER BY number DESC", (row["id"],))]
            card["ratings"] = [{"name": r["rater_name"], "stars": r["stars"], "comment": r["comment"],
                                "created": r["created"], "mine": player is not None and r["rater"] == player.id}
                               for r in db.execute("SELECT * FROM ratings WHERE patch_id = ? ORDER BY created DESC",
                                                   (row["id"],))]
        return card

    def version(self, token: str, number: int, player: Player | None) -> dict:
        with self._db() as db:
            row = self._patch(db, token, player)
            v = db.execute("SELECT * FROM versions WHERE patch_id = ? AND number = ?",
                           (row["id"], int(number))).fetchone()
            if v is None:
                raise NotFound("no such version")
            return {"number": v["number"], "name": v["name"], "firmware": v["firmware"],
                    "file": base64.b64encode(v["prst"]).decode("ascii"),
                    "recipe": json.loads(v["recipe"]) if v["recipe"] else None, "note": v["note"]}

    # --- writing ---------------------------------------------------------------
    def save(self, player: Player, prst: bytes, *, name: str, firmware: str, summary: str = "",
             note: str = "", recipe: dict | None = None, title: str | None = None, device: str = "ampero",
             guitar: str | None = None, token: str | None = None, copied_from: str | None = None) -> dict:
        """New patch (no token) or a new version of one of the player's patches (token)."""
        recipe_json = None
        if recipe is not None:
            recipe_json = json.dumps(recipe, ensure_ascii=False)
            if len(recipe_json) > RECIPE_MAX:
                raise ValueError("recipe is too large")
        now = time.time()
        note = clean_text(note, NOTE_MAX)
        with self._db() as db:
            if token:
                row = self._own(db, token, player)
                if row["device"] != device:
                    raise ValueError(f"that file is for a different device than '{row['title']}': "
                                     "save it as a new patch instead")
                n = db.execute("SELECT MAX(number) FROM versions WHERE patch_id = ?", (row["id"],)).fetchone()[0] or 0
                if n >= MAX_VERSIONS:
                    raise ValueError(f"a patch keeps at most {MAX_VERSIONS} versions")
                pid, number = row["id"], n + 1
                db.execute("UPDATE patches SET updated = ?, owner_name = ? WHERE id = ?", (now, player.name, pid))
            else:
                count = db.execute("SELECT COUNT(*) FROM patches WHERE owner = ?", (player.id,)).fetchone()[0]
                if count >= MAX_PATCHES:
                    raise ValueError(f"a library holds at most {MAX_PATCHES} patches")
                token = secrets.token_urlsafe(12)
                pid = db.execute(
                    "INSERT INTO patches (token, owner, owner_name, title, device, guitar, copied_from, created, updated) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (token, player.id, player.name, clean_text(title or name, TITLE_MAX) or "Untitled", device,
                     guitar, copied_from, now, now)).lastrowid
                number = 1
            db.execute("INSERT INTO versions (patch_id, number, name, firmware, prst, recipe, note, summary, created) "
                       "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                       (pid, number, name, firmware, prst, recipe_json, note, summary, now))
        return {"token": token, "version": number}

    def copy(self, token: str, number: int | None, player: Player) -> dict:
        """Save someone's shared patch (one version) as a new patch in the player's library."""
        with self._db() as db:
            row = self._patch(db, token, player)
            v = db.execute("SELECT * FROM versions WHERE patch_id = ? " +
                           ("AND number = ?" if number else "ORDER BY number DESC LIMIT 1"),
                           (row["id"], int(number)) if number else (row["id"],)).fetchone()
            if v is None:
                raise NotFound("no such version")
            src = dict(row)
        return self.save(player, v["prst"], name=v["name"], firmware=v["firmware"], summary=v["summary"],
                         note=f"Copied from {src['owner_name']}'s '{src['title']}' v{v['number']}",
                         recipe=json.loads(v["recipe"]) if v["recipe"] else None, title=src["title"],
                         device=src["device"], guitar=src["guitar"], copied_from=token)

    def rate(self, token: str, player: Player, stars: int, comment: str = "") -> dict:
        stars = int(stars)
        if not 1 <= stars <= 5:
            raise ValueError("stars must be 1-5")
        with self._db() as db:
            row = self._patch(db, token, player)
            db.execute("INSERT INTO ratings (patch_id, rater, rater_name, stars, comment, created) VALUES (?, ?, ?, ?, ?, ?) "
                       "ON CONFLICT (patch_id, rater) DO UPDATE SET stars = excluded.stars, comment = excluded.comment, "
                       "rater_name = excluded.rater_name, created = excluded.created",
                       (row["id"], player.id, player.name, stars, clean_text(comment, COMMENT_MAX), time.time()))
            return self._rating(db, row["id"])

    def unrate(self, token: str, player: Player) -> None:
        with self._db() as db:
            row = self._patch(db, token, player)
            db.execute("DELETE FROM ratings WHERE patch_id = ? AND rater = ?", (row["id"], player.id))

    def update(self, token: str, player: Player, *, title: str | None = None, shared: bool | None = None) -> None:
        with self._db() as db:
            row = self._own(db, token, player)
            if title is not None:
                t = clean_text(title, TITLE_MAX)
                if not t:
                    raise ValueError("title can't be empty")
                db.execute("UPDATE patches SET title = ? WHERE id = ?", (t, row["id"]))
            if shared is not None:
                db.execute("UPDATE patches SET shared = ? WHERE id = ?", (int(bool(shared)), row["id"]))

    def delete(self, token: str, player: Player) -> None:
        with self._db() as db:
            row = self._own(db, token, player)
            db.execute("DELETE FROM patches WHERE id = ?", (row["id"],))
