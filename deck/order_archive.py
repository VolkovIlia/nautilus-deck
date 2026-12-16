"""Read-only UI history, independent of the broker's execution journal."""

import hashlib
import json
import sqlite3
import time
from contextlib import closing
from datetime import date


def setup(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS order_archive(
            seq INTEGER PRIMARY KEY, run TEXT NOT NULL, client TEXT NOT NULL,
            venue TEXT, origin TEXT NOT NULL, observed REAL NOT NULL,
            data TEXT NOT NULL, candles TEXT NOT NULL, filled INTEGER NOT NULL,
            UNIQUE(run,client)
        );
        CREATE INDEX IF NOT EXISTS archived_source ON order_archive(
            coalesce(json_extract(data,'$.source_run'),run),seq);
        CREATE INDEX IF NOT EXISTS archived_strategy ON run_log(
            json_extract(meta,'$.strategy.id'),json_extract(meta,'$.strategy.version'),id);
        CREATE INDEX IF NOT EXISTS archived_run ON order_archive(run,seq);
        CREATE INDEX IF NOT EXISTS archived_client ON order_archive(client,seq);
        CREATE INDEX IF NOT EXISTS archived_venue ON order_archive(venue,seq);
        CREATE INDEX IF NOT EXISTS archived_origin ON order_archive(origin,seq);
        CREATE INDEX IF NOT EXISTS archived_created ON order_archive(
            CAST(json_extract(data,'$.created') AS INTEGER),seq);
        CREATE INDEX IF NOT EXISTS archived_side ON order_archive(
            json_extract(data,'$.side'),seq);
        CREATE INDEX IF NOT EXISTS archived_status ON order_archive(
            json_extract(data,'$.status'),seq);
        CREATE INDEX IF NOT EXISTS archived_fills ON order_archive(seq) WHERE filled=1;
    """)


class Recorder:
    def __init__(self, journal):
        self.db = journal.db
        self.run = journal.run
        self.seen = {}

    def record(self, orders, candles):
        changes = []
        hashes = {}
        for order in orders:
            client = order["id"]
            raw = json.dumps(order, separators=(",", ":"))
            digest = hashlib.sha256(raw.encode()).digest()
            if self.seen.get(client) == digest:
                continue
            hashes[client] = digest
            end = int(order["updated"]) // 10**9
            rows = [bar for bar in candles if bar[0] <= end][-69:]
            changes.append(
                (
                    self.run,
                    client,
                    order.get("venue_id"),
                    order["origin"],
                    time.time(),
                    raw,
                    json.dumps(rows, separators=(",", ":"), default=str),
                    any(e["kind"] == "OrderFilled" for e in order["events"]),
                )
            )
        if not changes:
            return
        self.db.execute("BEGIN IMMEDIATE")
        try:
            self.db.executemany(
                """INSERT INTO order_archive
                (run,client,venue,origin,observed,data,candles,filled)
                VALUES (?,?,?,?,?,?,?,?)
                ON CONFLICT(run,client) DO UPDATE SET
                venue=excluded.venue, origin=excluded.origin, observed=excluded.observed,
                data=excluded.data,candles=excluded.candles,filled=excluded.filled""",
                changes,
            )
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise
        self.seen.update(hashes)

    def prior_fills(self, recent):
        present = {o["id"] for o in recent}
        return [
            json.loads(data)
            for client, data in self.db.execute(
                "SELECT client,data FROM order_archive WHERE run=? AND filled=1",
                (self.run,),
            )
            if client not in present
        ]

    def settle(self, orders):
        # Only fee evidence changes after disposal. Preserve capture times and prices.
        updates = [
            (json.dumps(o, separators=(",", ":")), self.run, o["id"])
            for o in orders
            if any("journal_fee" in e for e in o["events"])
        ]
        if updates:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                self.db.executemany(
                    "UPDATE order_archive SET data=? WHERE run=? AND client=?", updates
                )
                self.db.commit()
            except BaseException:
                self.db.rollback()
                raise


def read_page(path, **filters):
    # Keep disk reads and JSON decoding off the supervisor's event loop.
    with closing(
        sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)
    ) as db:
        db.execute("PRAGMA cache_size=-1024")
        return page(db, **filters)


def midnight(day, offset=0):
    # Fixed MSK, identical to the UI clock. Keep all nine fractional digits.
    days = (day - date(1970, 1, 1)).days + offset
    return max(0, min((days * 86400 - 10800) * 10**9, 2**63 - 1))


def page(
    db,
    before=0,
    run="",
    account="",
    mode="",
    origin="",
    search="",
    client_id="",
    symbol="",
    side="",
    status="",
    executed=False,
    start=None,
    end=None,
    strategy="",
    strategy_version=None,
):
    where = ["a.seq<?"]
    args = [before or 2**63 - 1]
    for column, value in (
        ("r.symbol", symbol),
        ("json_extract(a.data,'$.side')", side),
        ("json_extract(a.data,'$.status')", status),
        ("a.run", run),
        ("a.client", client_id),
        ("r.account", account),
        ("r.mode", mode),
        ("a.origin", origin),
    ):
        if value:
            where.append(column + "=?")
            args.append(value)
    if strategy or strategy_version:
        # A later node can observe an order submitted by another strategy.
        source = []
        if strategy:
            source.append("json_extract(meta,'$.strategy.id')=?")
            args.append(strategy)
        if strategy_version:
            source.append("json_extract(meta,'$.strategy.version')=?")
            args.append(strategy_version)
        where.append(
            "coalesce(json_extract(a.data,'$.source_run'),a.run) IN "
            "(SELECT id FROM run_log WHERE " + " AND ".join(source) + ")"
        )
        where.append(
            "(json_extract(a.data,'$.restored') IS NOT 1 "
            "OR json_extract(a.data,'$.source_run') IS NOT NULL)"
        )
    if executed:
        where.append("a.filled=1")
    if start:
        where.append("CAST(json_extract(a.data,'$.created') AS INTEGER)>=?")
        args.append(midnight(start))
    if end:
        where.append("CAST(json_extract(a.data,'$.created') AS INTEGER)<?")
        args.append(midnight(end, 1))
    if search:
        where.append("(a.client=? OR a.venue=? OR a.run=?)")
        args.extend([search] * 3)
    records = db.execute(
        """SELECT a.seq,a.run,r.mode,r.account,r.meta,a.observed,a.data,a.candles
        FROM order_archive a JOIN run_log r ON r.id=a.run WHERE """
        + " AND ".join(where)
        + " ORDER BY a.seq DESC LIMIT 13",
        args,
    ).fetchall()
    rows = []
    for seq, uid, kind, number, meta, observed, data, candles in records[:12]:
        strategy = json.loads(meta)["strategy"]
        rows.append(
            dict(
                id=uid,
                mode=kind,
                account=number,
                strategy={k: strategy.get(k) for k in ("name", "version", "symbol")},
                observed=observed,
                order_log=[json.loads(data)],
                candles=json.loads(candles),
            )
        )
    return dict(rows=rows, before=records[11][0] if len(records) > 12 else 0)
