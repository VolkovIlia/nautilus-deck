import json
import sqlite3
from datetime import date
from pathlib import Path

import pytest

from deck import commands, order_archive


@pytest.fixture
def store(tmp_path):
    path = tmp_path / "deck.db"
    db = sqlite3.connect(path, isolation_level=None)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE run_log(id TEXT PRIMARY KEY,mode,account,meta)")
    for run, account in [("a", "11"), ("b", "22")]:
        db.execute(
            "INSERT INTO run_log VALUES (?,'Sandbox',?,?)",
            (
                run,
                account,
                json.dumps(
                    dict(
                        strategy=dict(id=run, name="EMA", symbol="SBER", version=2),
                        connection="never-expose",
                    )
                ),
            ),
        )
    order_archive.setup(db)
    workers = [commands.Journal(run, path) for run in ("a", "b")]
    yield db, *(order_archive.Recorder(w) for w in workers)
    for w in workers:
        w.db.close()
    db.close()


def order(i):
    return dict(
        id=str(i),
        venue_id=f"venue-{i}",
        origin="robot",
        updated=str(100 * 10**9),
        events=[dict(kind="OrderAccepted")],
        closed=False,
    )


def test_paging_and_exact_scope(store):
    db, a, b = store
    rows = [order(i) for i in range(135)]
    a.record(rows, [])
    changes = a.db.total_changes
    a.record(rows, [])
    assert changes == a.db.total_changes
    first = order_archive.page(db)
    assert len(first["rows"]) == 12 and "never-expose" not in repr(first)
    b.record([dict(order(0), origin="manual")], [])
    a.record([dict(order(0), closed=True)], [])
    cursor = first
    found = []
    while True:
        found.extend(r["order_log"][0]["id"] for r in cursor["rows"])
        if not cursor["before"]:
            break
        cursor = order_archive.page(db, before=cursor["before"])
    assert found == list(map(str, reversed(range(135))))
    assert len(order_archive.page(db, search="venue-0")["rows"]) == 2
    assert not order_archive.page(db, account="11", mode="Live")["rows"]
    assert order_archive.page(db, search="0", account="11", origin="robot")["rows"][0][
        "order_log"
    ][0]["closed"]
    assert order_archive.page(db, search="0", origin="manual")["rows"][0]["id"] == "b"
    assert not order_archive.page(db, run="a", origin="manual")["rows"]
    a.record([dict(order(500), venue_id="0")], [])
    exact = order_archive.page(db, run="a", client_id="0")["rows"]
    assert len(exact) == 1 and exact[0]["order_log"][0]["id"] == "0"


def test_settlement_and_failed_write(store):
    db, a, _ = store
    candles = [[t, "1", "2", "1", "2"] for t in range(120)]
    row = dict(order(1), events=[dict(kind="OrderFilled")])
    db.execute("BEGIN IMMEDIATE")
    with pytest.raises(sqlite3.OperationalError):
        a.record([row], candles)
    db.rollback()
    assert not a.seen
    a.record([row], candles)
    frozen = order_archive.page(db)["rows"][0]
    assert len(frozen["candles"]) == 69 and frozen["candles"][-1][0] == 100
    assert not a.prior_fills([row])
    archived = a.prior_fills([])
    archived[0]["events"][0]["journal_fee"] = dict(state="final", amount="2 RUB")
    a.settle(archived)
    settled = order_archive.page(db)["rows"][0]
    assert (
        settled["observed"] == frozen["observed"]
        and settled["candles"] == frozen["candles"]
    )
    assert settled["order_log"] == archived


def test_filtered_pages_during_writes(store):
    db, a, _ = store
    path = Path(db.execute("PRAGMA database_list").fetchone()[2])

    def row(i):
        return dict(
            order(i),
            side="BUY" if i % 2 else "SELL",
            status="CANCELED",
            created=str(1767214800000000000 + i),
            closed=True,
            events=[dict(kind="OrderFilled"), dict(kind="OrderCanceled")],
        )

    a.record([row(i) for i in range(60)], [])
    filters = dict(
        side="BUY",
        status="CANCELED",
        executed=True,
        start=date(2026, 1, 1),
        end=date(2026, 1, 1),
    )
    first = order_archive.read_page(path, **filters)
    a.record([row(61)], [])
    db.execute("BEGIN IMMEDIATE")
    try:
        # Worker and API use different connections. Pages must remain readable.
        db.execute("DELETE FROM order_archive")
        found = []
        cursor = first
        while True:
            found.extend(r["order_log"][0]["id"] for r in cursor["rows"])
            if not cursor["before"]:
                break
            cursor = order_archive.read_page(path, before=cursor["before"], **filters)
        assert found == list(map(str, range(59, 0, -2)))
    finally:
        db.rollback()


def test_strategy_scope_follows_original_submission(store):
    db, a, b = store
    a.record([order(1)], [])
    b.record(
        [
            order(2),
            dict(order(3), restored=True, source_run="a", source_version=2),
            dict(order(4), restored=True, origin="unknown"),
            dict(order(5), restored=True, source_run="missing"),
        ],
        [],
    )

    def clients(**kw):
        return [r["order_log"][0]["id"] for r in order_archive.page(db, **kw)["rows"]]

    assert clients(strategy="a", strategy_version=2) == ["3", "1"]
    assert clients(strategy="b") == ["2"]
    assert clients(strategy="a", run="b") == ["3"]
    assert clients(strategy="a", strategy_version=1) == []
    assert clients(run="b") == ["5", "4", "3", "2"]
