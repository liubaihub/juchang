from io import BytesIO
import sqlite3

import pytest

from planner.backup import export_snapshot, restore_copy
from planner.storage import Store


def test_backup_includes_live_wal_and_restores_to_new_database(tmp_path):
    store = Store(tmp_path / "活动.db")
    store.initialize()
    stream = BytesIO()
    with store.connection() as reader:
        reader.execute("BEGIN")
        reader.execute("SELECT * FROM sessions").fetchall()
        row = store.create("site:teacher")
        store.commit("site:teacher", row["id"], 0, {"brief": {}, "plan": None}, "读书会",
                     {"text": "保留在备份中"}, delta=False)
        assert (tmp_path / "活动.db-wal").stat().st_size > 0
        export_snapshot(store.path, stream)

    store.create("site:teacher")
    stream.seek(0)
    path = restore_copy(tmp_path, stream)
    assert path != store.path and len(store.summaries("site:teacher", 10, 0)) == 2
    recovered = Store(path)
    recovered.initialize()
    assert len(recovered.summaries("site:teacher", 10, 0)) == 1
    assert recovered.load("site:teacher", row["id"])["history"] == [{"text": "保留在备份中"}]
    assert recovered.summaries("site:student", 10, 0) == []


def test_invalid_backup_does_not_replace_database(tmp_path):
    store = Store(tmp_path / "campus.db")
    store.initialize()
    with pytest.raises((sqlite3.Error, ValueError)):
        restore_copy(tmp_path, BytesIO(b"bad backup"))
    assert list(tmp_path.glob("*.db")) == [store.path]
    store.check()
