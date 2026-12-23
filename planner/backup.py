"""Offline restore to a new file, online SQLite export including committed WAL data."""
from contextlib import closing
from datetime import datetime, timezone
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile


def readonly(path):
    return closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True))


def verify(path):
    with readonly(path) as db:
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("备份损坏，无法恢复")
        if db.execute("PRAGMA user_version").fetchone()[0] != 1:
            raise ValueError("备份版本不兼容，请使用对应版本的程序")
        db.execute("SELECT id,owner,title,updated,version,data FROM sessions LIMIT 0")
        db.execute("SELECT session_id,version,entry FROM turns LIMIT 0")


def export_snapshot(database, stream):
    with tempfile.TemporaryDirectory(dir=database.parent) as tmp:
        snapshot = Path(tmp) / "snapshot.db"
        with readonly(database) as source, closing(sqlite3.connect(snapshot)) as dest:
            source.backup(dest)
            dest.execute("PRAGMA journal_mode=DELETE")
        verify(snapshot)
        with snapshot.open("rb") as f:
            shutil.copyfileobj(f, stream)


def restore_copy(folder, stream):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        snapshot = Path(tmp) / "restore.db"
        with snapshot.open("xb") as f:
            shutil.copyfileobj(stream, f)
        verify(snapshot)
        # Create a fresh destination. Never replace the live file or reuse its WAL.
        with tempfile.NamedTemporaryFile(prefix=f"restored-{stamp}-", suffix=".db",
                                         dir=folder, delete=False) as f:
            with snapshot.open("rb") as source:
                shutil.copyfileobj(source, f)
        return Path(f.name)


if __name__ == "__main__":
    db = Path(os.environ["PLANNER_DB"])
    if sys.argv[1:] == ["save"] and not sys.stdout.isatty():
        export_snapshot(db, sys.stdout.buffer)
    elif sys.argv[1:] == ["restore"] and not sys.stdin.isatty():
        restored = restore_copy(db.parent, sys.stdin.buffer)
        print("PLANNER_DB_FILE=" + restored.name)
    else:
        raise SystemExit("请使用 save > 备份文件 或 restore < 备份文件")
