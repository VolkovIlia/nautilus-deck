"""Small persistent command journal shared by the API and local workers."""

import hashlib
import json
import sqlite3
import time
from pathlib import Path


def setup(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS dispatch(
            seq INTEGER PRIMARY KEY, id TEXT UNIQUE NOT NULL, run TEXT NOT NULL,
            op TEXT NOT NULL, requested REAL NOT NULL, payload TEXT NOT NULL, fingerprint TEXT NOT NULL,
            stage TEXT NOT NULL DEFAULT 'pending', received REAL, completed REAL, reason TEXT
        );
        CREATE INDEX IF NOT EXISTS dispatch_run ON dispatch(run, seq);
        CREATE TABLE IF NOT EXISTS targets(
            command TEXT NOT NULL, client TEXT NOT NULL, PRIMARY KEY(command,client)
        );
        CREATE INDEX IF NOT EXISTS target_order ON targets(client,command);
        CREATE TABLE IF NOT EXISTS observations(
            run TEXT NOT NULL, client TEXT NOT NULL, data TEXT NOT NULL,
            PRIMARY KEY(run,client)
        );
    """)


def fingerprint(packet):
    return hashlib.sha256(json.dumps(packet, sort_keys=True).encode()).hexdigest()


def request(db, run, packet):
    op = packet["op"]
    payload = {}
    if op in ("replace", "cancel") and packet["order"]:
        payload["order"] = packet["order"]
    if op in ("buy", "sell", "replace", "close"):
        payload["price"] = packet["price"]
    if op in ("buy", "sell"):
        payload["qty"] = packet["qty"]
    db.execute(
        """INSERT INTO dispatch(id,run,op,requested,payload,fingerprint)
                VALUES (?,?,?,?,?,?)""",
        (packet["id"], run, op, packet["at"], json.dumps(payload), fingerprint(packet)),
    )


def page(db, before=0, run="", search=""):
    where = ["d.seq<?"]
    args = [before or 2**63 - 1]
    if run:
        where.append("d.run=?")
        args.append(run)
    if search:
        where.append(
            "(d.id=? OR d.run=? OR d.id IN (SELECT command FROM targets WHERE client=?))"
        )
        args.extend([search] * 3)
    records = db.execute(
        """SELECT d.seq,d.id,d.run,d.op,d.requested,d.payload,d.stage,d.received,d.completed,d.reason,r.mode,r.account,r.symbol,r.phase
        FROM dispatch d JOIN run_log r ON r.id=d.run WHERE """
        + " AND ".join(where)
        + " ORDER BY d.seq DESC LIMIT 26",
        args,
    ).fetchall()
    rows = []
    for (
        seq,
        uid,
        rid,
        op,
        at,
        payload,
        stage,
        received,
        completed,
        reason,
        mode,
        account,
        symbol,
        phase,
    ) in records[:25]:
        if stage in ("pending", "received") and (
            phase or not 0 <= time.time() - at <= 10
        ):
            stage = "unknown"
        links = db.execute(
            """SELECT t.client,o.data FROM targets t LEFT JOIN observations o
            ON o.run=? AND o.client=t.client WHERE t.command=? ORDER BY t.client""",
            (rid, uid),
        )
        orders = [
            dict(id=client, **(json.loads(data) if data else {}))
            for client, data in links
        ]
        rows.append(
            dict(
                seq=seq,
                id=uid,
                run=rid,
                op=op,
                at=at,
                stage=stage,
                received=received,
                completed=completed,
                reason=reason,
                mode=mode,
                account=account,
                symbol=symbol,
                orders=orders,
                **json.loads(payload),
            )
        )
    return dict(rows=rows, before=rows[-1]["seq"] if len(records) > 25 else 0)


class Journal:
    def __init__(self, run, path=Path("../deck.db")):
        self.db = sqlite3.connect(
            path.resolve().as_uri() + "?mode=rw",
            uri=True,
            isolation_level=None,
            timeout=0.25,
            check_same_thread=False,
        )
        self.run = run
        self.watching = {}
        self.current = None

    def begin(self, packet):
        uid = packet["id"]
        changed = self.db.execute(
            """UPDATE dispatch SET stage='received',received=?
            WHERE id=? AND run=? AND stage='pending' AND fingerprint=?""",
            (time.time(), uid, self.run, fingerprint(packet)),
        ).rowcount
        if changed:
            self.current = uid
        return bool(changed)

    def target(self, client):
        if self.current:
            client = str(client)
            self.db.execute(
                "INSERT INTO targets(command,client) VALUES(?,?)",
                (self.current, client),
            )
            self.watching[client] = None

    def finish(self, receipt):
        self.current = None
        self.db.execute(
            """UPDATE dispatch SET stage=?,completed=?,reason=?
        WHERE id=? AND run=? AND stage='received'""",
            (
                receipt["state"],
                receipt["at"],
                receipt.get("reason"),
                receipt["id"],
                self.run,
            ),
        )

    def observe(self, orders):
        for order in orders:
            client = order["id"]
            if client not in self.watching:
                continue
            data = json.dumps(
                {
                    k: order.get(k)
                    for k in (
                        "venue_id",
                        "status",
                        "side",
                        "qty",
                        "filled",
                        "price",
                        "updated",
                    )
                }
            )
            if self.watching[client] != data:
                self.db.execute(
                    "INSERT OR REPLACE INTO observations VALUES(?,?,?)",
                    (self.run, client, data),
                )
                self.watching[client] = data
            if order["closed"]:
                del self.watching[client]
