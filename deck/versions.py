"""Append-only strategy snapshots in the same SQLite transaction as the catalog."""

import json

from .runtime_errors import check

PAGE = 12


def key(strategy, version):
    return f"version:{strategy}:{version}"


def snapshot(db, current, version):
    if current["version"] == version:
        return current
    if not 0 < version < current["version"]:
        return None
    row = db.execute(
        "SELECT v FROM kv WHERE k=?", (key(current["id"], version),)
    ).fetchone()
    if not row:
        return None
    item = json.loads(row[0])
    if item.get("id") != current["id"] or item.get("version") != version:
        return None
    return item


def page(db, current, before):
    # Bound reads even on a legacy catalog with missing versions.
    start = min(current["version"], before - 1 if before else current["version"])
    end = max(0, start - PAGE)
    rows = [snapshot(db, current, n) for n in range(start, end, -1)]
    return dict(
        current=current["version"],
        rows=[r for r in rows if r],
        missing=len(rows) - sum(bool(r) for r in rows),
        next=end + 1 if end else 0,
    )


def save(db, items, previous, item):
    identifier = item["id"]
    db.execute("SAVEPOINT strategy_change")
    try:
        # Legacy built-ins may only exist in the active catalog.
        if previous:
            db.execute(
                "INSERT OR IGNORE INTO kv VALUES (?,?)",
                (key(identifier, previous["version"]), json.dumps(previous)),
            )
        inserted = db.execute(
            "INSERT INTO kv VALUES (?,?) ON CONFLICT(k) DO NOTHING",
            (key(identifier, item["version"]), json.dumps(item)),
        )
        check(
            inserted.rowcount == 1,
            "Версия стратегии изменилась. Откройте настройки заново.",
        )
        catalog = [item, *(s for s in items if s["id"] != identifier)]
        db.execute(
            "INSERT OR REPLACE INTO kv VALUES ('strategies',?)", (json.dumps(catalog),)
        )
    except BaseException:
        db.execute("ROLLBACK TO strategy_change")
        raise
    finally:
        db.execute("RELEASE strategy_change")
