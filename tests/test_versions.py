import sqlite3

import pytest

from deck.versions import page, save


def test_catalog_failure_does_not_leave_partial_versions():
    db = sqlite3.connect(":memory:", isolation_level=None)
    db.execute("create table kv(k text primary key, v text)")
    db.execute(
        "CREATE TRIGGER reject BEFORE INSERT ON kv WHEN new.k='strategies' BEGIN SELECT RAISE(ABORT,'full'); END;"
    )
    initial = dict(id="0", version=1)
    with pytest.raises(sqlite3.IntegrityError, match="full"):
        save(db, [initial], initial, dict(initial, version=2))
    assert db.execute("select count(*) from kv").fetchone()[0] == 0
    assert not db.in_transaction
    legacy = dict(initial, version=4)
    result = page(db, legacy, 0)
    assert result["rows"] == [legacy] and result["missing"] == 3


def test_saved_version_cannot_be_overwritten():
    from fastapi import HTTPException

    db = sqlite3.connect(":memory:", isolation_level=None)
    db.execute("create table kv(k text primary key, v text)")
    first = dict(id="0", version=1, name="First")
    save(db, [], None, first)
    with pytest.raises(HTTPException) as exc:
        save(db, [], None, dict(first, name="Duplicate"))
    assert exc.value.status_code == 409
    rows = page(db, dict(first, version=2), 2)
    assert rows["rows"] == [first] and not db.in_transaction
