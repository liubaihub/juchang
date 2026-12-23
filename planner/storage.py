"""SQLite storage. All reads and writes use a single account scope."""
from contextlib import contextmanager
from datetime import datetime
import json
from pathlib import Path
import sqlite3
from uuid import uuid4


class MissingSession(Exception):
    pass


class StaleSession(Exception):
    pass


def dump(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def now():
    return datetime.now().isoformat(timespec="microseconds")


class Store:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connection(self):
        con = sqlite3.connect(self.path, timeout=5)
        con.row_factory = sqlite3.Row
        try:
            with con:
                yield con
        finally:
            con.close()

    def initialize(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as con:
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("BEGIN IMMEDIATE")
            if con.execute("PRAGMA user_version").fetchone()[0] > 1:
                raise RuntimeError("数据库版本较新，请升级应用后再打开")
            con.execute("""CREATE TABLE IF NOT EXISTS sessions (
                id TEXT PRIMARY KEY, title TEXT NOT NULL, updated TEXT NOT NULL,
                version INTEGER NOT NULL DEFAULT 0, data TEXT NOT NULL,
                owner TEXT NOT NULL DEFAULT 'local')""")
            # Existing desktop records always remain in the local namespace.
            if "owner" not in {col["name"] for col in con.execute("PRAGMA table_info(sessions)")}:
                con.execute("ALTER TABLE sessions ADD COLUMN owner TEXT NOT NULL DEFAULT 'local'")
            con.execute("""CREATE TABLE IF NOT EXISTS turns (
                session_id TEXT NOT NULL, version INTEGER NOT NULL, entry TEXT NOT NULL,
                PRIMARY KEY(session_id, version))""")
            con.execute("""CREATE INDEX IF NOT EXISTS sessions_owner_updated
                           ON sessions(owner, updated DESC, id DESC)""")
            con.execute("PRAGMA user_version=1")

    def check(self):
        with self.connection() as con:
            con.execute("SELECT owner FROM sessions LIMIT 1")
            con.execute("SELECT version FROM turns LIMIT 1")

    def create(self, owner):
        sid = uuid4().hex
        state = {"brief": {}, "plan": None}
        stamp = now()
        with self.connection() as con:
            con.execute("INSERT INTO sessions(id,owner,title,updated,data) VALUES(?,?,?,?,?)",
                        (sid, owner, "新活动", stamp, dump(state)))
        return dict(id=sid, title="新活动", updated=stamp, version=0,
                    history=[], history_before=None, **state)

    def summaries(self, owner, limit, offset):
        with self.connection() as con:
            return [dict(row) for row in con.execute(
                """SELECT id,title,updated,version FROM sessions
                   WHERE owner=? ORDER BY updated DESC, id DESC LIMIT ? OFFSET ?""",
                (owner, limit, offset))]

    @staticmethod
    def _history(con, sid, limit, before):
        rows = con.execute("""SELECT version,entry FROM turns WHERE session_id=? AND version<?
                              ORDER BY version DESC LIMIT ?""", (sid, before, limit + 1)).fetchall()
        return dict(history_before=rows[limit-1]["version"] if len(rows) > limit else None,
                    history=[json.loads(x["entry"]) for x in reversed(rows[:limit])])

    def load(self, owner, sid, limit=30, before=None):
        with self.connection() as con:
            con.execute("BEGIN")
            row = con.execute("""SELECT id,title,updated,version,data FROM sessions
                                 WHERE owner=? AND id=?""", (owner, sid)).fetchone()
            if row is None:
                raise MissingSession
            data = dict(row)
            data.update(json.loads(data.pop("data")))
            data.update(self._history(con, sid, limit, before or data["version"] + 1))
            return data

    def commit(self, owner, sid, expected, state, title, entry, *, delta):
        # The model has finished before we acquire the write lock.
        stamp = now()
        with self.connection() as con:
            changed = con.execute(
                """UPDATE sessions SET data=?,version=version+1,updated=?,title=?
                   WHERE id=? AND owner=? AND version=?""",
                (dump(state), stamp, title, sid, owner, expected))
            if not changed.rowcount:
                raise StaleSession
            if entry is not None:
                con.execute("INSERT INTO turns VALUES(?,?,?)", (sid, expected + 1, dump(entry)))
            if delta:
                return dict(id=sid, title=title, version=expected + 1, updated=stamp, **state,
                            history=[entry] if entry else [], delta=True)
            return dict(id=sid, title=title, version=expected + 1, updated=stamp, **state,
                        **self._history(con, sid, 30, expected + 2))
