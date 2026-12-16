import sqlite3
import time
import uuid

import pytest

from deck import commands


@pytest.fixture
def journal(tmp_path):
    path = tmp_path / "deck.db"
    db = sqlite3.connect(path, isolation_level=None)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE run_log(id TEXT PRIMARY KEY,mode,account,symbol,phase)")
    db.executemany(
        "INSERT INTO run_log VALUES (?,'Training','','SBER',NULL)",
        [("first",), ("second",)],
    )
    commands.setup(db)
    worker = commands.Journal("first", path)
    yield db, worker
    worker.db.close()
    db.close()


def packet():
    return dict(
        id=str(uuid.uuid4()),
        op="buy",
        order="",
        price="290.01",
        qty=10,
        at=time.time(),
        review="never-store-me",
        epoch="private-epoch",
    )


def test_once_bound_to_worker_and_intent(journal):
    db, w = journal
    p = packet()
    commands.request(db, "first", p)
    assert not w.begin(p | dict(price="299"))
    assert not w.begin(p | dict(op="sell"))
    assert w.begin(p)
    assert not w.begin(p)
    with pytest.raises(sqlite3.IntegrityError):
        commands.request(db, "second", p)
    wrong = packet()
    commands.request(db, "second", wrong)
    assert not w.begin(wrong)
    assert "never-store-me" not in repr(db.execute("SELECT * FROM dispatch").fetchall())
    assert "private-epoch" not in repr(commands.page(db))


def test_crash_and_late_receipt(journal):
    db, w = journal
    p = packet()
    commands.request(db, "first", p)
    assert w.begin(p)
    w.target("order1")
    assert commands.page(db)["rows"][0]["stage"] == "received"
    db.execute("UPDATE run_log SET phase='unknown'")
    row = commands.page(db)["rows"][0]
    assert row["stage"] == "unknown" and row["orders"] == [dict(id="order1")]
    assert not w.begin(p)
    w.finish(dict(id=p["id"], state="processed", at=time.time()))
    partial = dict(
        id="order1", status="PARTIALLY_FILLED", closed=False, filled="1", qty="10"
    )
    w.observe([partial])
    row = commands.page(db, search="order1")["rows"][0]
    assert row["stage"] == "processed" and row["orders"][0]["filled"] == "1"
    w.observe([partial | dict(status="CANCELED", closed=True)])
    assert commands.page(db)["rows"][0]["orders"][0]["status"] == "CANCELED"
    assert not w.watching


def test_history_cursor_and_timeout(journal):
    db, w = journal
    for _ in range(27):
        commands.request(db, "first", packet() | dict(at=time.time() - 15))
    result = commands.page(db)
    assert len(result["rows"]) == 25 and all(
        r["stage"] == "unknown" for r in result["rows"]
    )
    commands.request(db, "second", packet())
    assert len(commands.page(db, before=result["before"])["rows"]) == 2
    assert len(commands.page(db, run="second")["rows"]) == 1
    assert len(commands.page(db, search=result["rows"][0]["id"])["rows"]) == 1


def test_clock_reversal_does_not_extend_pending_indicator(journal):
    db, worker = journal
    p = packet() | dict(at=time.time() + 3600)
    commands.request(db, "first", p)
    assert commands.page(db)["rows"][0]["stage"] == "unknown"
    assert worker.begin(p)
    assert commands.page(db)["rows"][0]["stage"] == "unknown"
    worker.finish(dict(id=p["id"], state="blocked", reason="Timeout", at=time.time()))
    assert commands.page(db)["rows"][0]["stage"] == "blocked"
