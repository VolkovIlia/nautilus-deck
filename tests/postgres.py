"""Start a disposable local cluster. Never connect to a configured service."""

import asyncio
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import psycopg
from fastapi import HTTPException
from psycopg import sql

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))


def check():
    with tempfile.TemporaryDirectory() as home:
        tmp = Path(home)
        os.environ.update(
            DECK_HOME=home + "/state",
            DECK_KEY=home + "/master",
            DECK_DEMO="0",
            DECK_LIVE="0",
            DECK_ADAPTERS="",
            DECK_ORIGIN="https://local.test",
        )
        from cryptography.fernet import Fernet

        from deck import api, profiles, store

        store.key.write_bytes(Fernet.generate_key())
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        bin = Path(os.environ.get("PG_BIN") or Path(shutil.which("initdb")).parent)
        data = tmp / "db"
        subprocess.run(
            [
                bin / "initdb",
                "-D",
                data,
                "-U",
                "postgres",
                "--no-locale",
                "-E",
                "UTF8",
                "--auth-host=scram-sha-256",
                "--auth-local=trust",
            ],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        ctl = [bin / "pg_ctl", "-D", data, "-w"]
        subprocess.run(
            [
                *ctl,
                "start",
                "-l",
                tmp / "log",
                "-o",
                f"-p {port} -k {home} -h 127.0.0.1",
            ],
            check=True,
        )
        try:
            password = secrets.token_urlsafe(28)
            with psycopg.connect(
                host=home,
                port=port,
                user="postgres",
                dbname="postgres",
                autocommit=True,
            ) as db:
                db.execute(
                    sql.SQL("CREATE ROLE deck_user LOGIN PASSWORD {}").format(
                        sql.Literal(password)
                    )
                )
                db.execute("CREATE DATABASE deck_test OWNER deck_user")
            settings = dict(
                port=port,
                username="deck_user",
                database="deck_test",
                password=password,
                initialize=True,
            )
            connection = dict(
                env="sandbox",
                accounts=[dict(id="123", access="ACCOUNT_ACCESS_LEVEL_FULL_ACCESS")],
            )
            q = api.Command(
                id=str(uuid.uuid4()),
                op="cache",
                mode="Sandbox",
                account="123",
                confirm="123",
                cache=settings,
            )

            def allow():
                pass

            config = q.cache.params()

            def verify(account="123", init=True, session=allow):
                return asyncio.run(
                    profiles.verify(config, "Sandbox", account, init, session)
                )

            def reject(fn, status=409):
                try:
                    fn()
                except HTTPException as e:
                    assert e.status_code == status and password not in e.detail
                    print("Rejected", e.detail, flush=True)
                else:
                    raise AssertionError("Unexpected success")

            with psycopg.connect(
                host=home,
                port=port,
                user="deck_user",
                dbname="deck_test",
                autocommit=True,
            ) as db:
                db.execute("CREATE TABLE unrelated(n integer)")
                reject(verify)
                db.execute("DROP TABLE unrelated")
                calls = []

                def revoked():
                    calls.append(True)
                    if len(calls) == 2:
                        raise HTTPException(401, "expired")

                reject(lambda: verify(session=revoked), 401)
                assert db.execute(
                    "SELECT to_regclass('public.order_event')"
                ).fetchone() == (None,)
                asyncio.run(profiles.configure(store.state, q, connection, allow))
                print(
                    "PostgreSQL",
                    profiles.info(store.state, "Sandbox", "123"),
                    flush=True,
                )
                assert not list(store.state.rglob("postgres.json"))
                assert password not in str(store.get("cache:Sandbox:123"))
                assert (
                    asyncio.run(profiles.load(store.state, "Sandbox", "123", allow))
                    == config
                )
                db.execute(
                    "INSERT INTO currency VALUES ('RUB',2,643,'Russian Ruble','FIAT')"
                )
                db.execute("""INSERT INTO instrument (id,kind,raw_symbol,asset_class,quote_currency,price_precision,size_precision,price_increment,lot_size,margin_init,margin_maint,ts_event,ts_init)
                            VALUES ('SBER-TQBR.MOEX','EQUITY','SBER','EQUITY','RUB',2,0,'0.01','10','0','0','1','1')""")
                original = []
                for phase in ("create", "restore", "partial", "reload"):
                    partial = phase in ("partial", "reload")
                    if phase == "partial":
                        assert len(original) == 2
                        # Local DB fixture only. Native LiveNode cannot combine Python
                        # data clients with PostgreSQL; exercise its replay path here.
                        inserted = db.execute(
                            """
                            INSERT INTO order_event
                            (id,kind,trader_id,strategy_id,instrument_id,client_order_id,
                            venue_order_id,account_id,trade_id,order_side,order_type,
                            last_px,last_qty,currency,liquidity_side,ts_event,ts_init,commission)
                            SELECT %s,'OrderFilled',trader_id,strategy_id,instrument_id,client_order_id,
                            venue_order_id,account_id,'TEST-FILL-1','BUY','LIMIT',
                            '289.52','10','RUB','MAKER',%s,%s,'1.45 RUB'
                            FROM order_event WHERE kind='OrderAccepted' AND client_order_id=%s
                        """,
                            (
                                str(uuid.uuid4()),
                                str(time.time_ns()),
                                str(time.time_ns()),
                                original[1]["id"],
                            ),
                        )
                        assert inserted.rowcount == 1
                    with (tmp / "node.log").open("wb") as log:
                        with subprocess.Popen(
                            [
                                store.fork / "python/.venv/bin/python",
                                "-I",
                                root / "tests/postgres_native.py",
                                phase,
                            ],
                            stdin=subprocess.PIPE,
                            stdout=log,
                            stderr=subprocess.STDOUT,
                            cwd=home,
                            env=dict(
                                PATH="/usr/bin:/bin",
                                HOME=home,
                                RAYON_NUM_THREADS="1",
                                TOKIO_WORKER_THREADS="2",
                            ),
                        ) as proc:
                            proc.stdin.write(json.dumps(config).encode())
                            proc.stdin.close()
                            observed = False
                            try:
                                for _ in range(120):
                                    if proc.poll() is not None:
                                        break
                                    observed |= db.execute(
                                        "SELECT EXISTS(SELECT FROM pg_stat_activity WHERE datname=current_database() AND client_addr='127.0.0.1')"
                                    ).fetchone()[0]
                                    if (
                                        phase == "create"
                                        and (tmp / "create.json").is_file()
                                        and db.execute(
                                            "SELECT COUNT(*) FROM order_event WHERE kind='OrderAccepted'"
                                        ).fetchone()
                                        == (2,)
                                    ):
                                        proc.kill()
                                        break
                                    time.sleep(0.1)
                                if proc.poll() is None:
                                    proc.kill()
                                assert proc.wait() == (
                                    -9 if phase == "create" else 0
                                ), (
                                    (tmp / "node.log")
                                    .read_text()
                                    .replace(password, "***")[-1400:]
                                )
                                assert observed
                                print(
                                    "PASS native LiveNode connected to the isolated database",
                                    flush=True,
                                )
                            finally:
                                if proc.poll() is None:
                                    proc.kill()
                    assert db.execute(
                        "SELECT kind, COUNT(*) FROM order_event GROUP BY kind ORDER BY kind"
                    ).fetchall() == [
                        ("OrderAccepted", 2),
                        *([("OrderFilled", 1)] if partial else []),
                        ("OrderInitialized", 2),
                        ("OrderSubmitted", 2),
                    ]
                    rows = json.loads((tmp / (phase + ".json")).read_text())
                    assert len(rows) == 2
                    for row, origin in zip(rows, ["manual", "robot"], strict=True):
                        assert row.pop("restored") == (phase != "create")
                        assert (
                            row["origin"] == origin
                            and row["source_run"] == "create"
                            and row["source_name"] == "First"
                            and row["source_version"] == 2
                        )
                        if origin == "robot":
                            assert row["decision"]["ema_fast"] == "290.06"
                            assert row["decision"]["kind"] == "entry"
                        else:
                            assert row["decision"]["kind"] == "manual"
                            assert "ema_fast" not in row["decision"]
                        assert (
                            row["status"]
                            == (
                                "PARTIALLY_FILLED"
                                if partial and origin == "robot"
                                else "ACCEPTED"
                            )
                            and not row["closed"]
                            and row["venue_id"]
                        )
                    if partial:
                        [fill] = [
                            e for e in rows[1]["events"] if e["kind"] == "OrderFilled"
                        ]
                        assert (
                            fill["trade_id"] == "TEST-FILL-1"
                            and fill["venue_order_id"] == rows[1]["venue_id"]
                        )
                        assert (
                            fill["last_qty"] == "10"
                            and fill["commission"] == "1.45 RUB"
                        )
                        assert fill["last_px"] == "289.52" and fill["currency"] == "RUB"
                        assert (
                            rows[1]["filled"] == "10" and rows[1]["remaining"] == "20"
                        )
                    if phase in ("create", "partial"):
                        original = rows
                    else:
                        assert rows == original, (rows, original)
                    print(
                        "PASS",
                        phase,
                        "working orders, sources and event replay",
                        flush=True,
                    )
                from deck import archive, bundle

                bundle.PG_DUMP = str(bin / "pg_dump")
                phrase = secrets.token_urlsafe(27)
                target = tmp / "restored"
                encrypted = tmp / "backup.bin"
                with encrypted.open("w+b") as output:
                    assert bundle.export(store.state, store.key, output, phrase) == 1
                archive.restore(encrypted, target, phrase)
                recovery = target / ".deck-recovery"
                [entry] = json.loads((recovery / "index.json").read_text())
                assert entry["file"] == "Sandbox-123.dump"
                with psycopg.connect(
                    host=home,
                    port=port,
                    user="postgres",
                    dbname="postgres",
                    autocommit=True,
                ) as admin:
                    admin.execute("CREATE DATABASE deck_recovery OWNER deck_user")
                subprocess.run(
                    [
                        bin / "pg_restore",
                        "--no-owner",
                        "--no-acl",
                        "--exit-on-error",
                        "--single-transaction",
                        "-h",
                        home,
                        "-p",
                        str(port),
                        "-U",
                        "deck_user",
                        "-d",
                        "deck_recovery",
                        recovery / entry["file"],
                    ],
                    check=True,
                )
                with psycopg.connect(
                    host=home, port=port, user="deck_user", dbname="deck_recovery"
                ) as restored:
                    for query in (
                        "SELECT * FROM deck_owner.binding",
                        "SELECT trade_id,last_qty,last_px,commission FROM order_event WHERE kind='OrderFilled'",
                        "SELECT id,value FROM general WHERE id LIKE '%deck.origin.%' ORDER BY id",
                        "SELECT kind, COUNT(*) FROM order_event GROUP BY kind ORDER BY kind",
                    ):
                        rows = db.execute(query).fetchall()
                        assert rows and rows == restored.execute(query).fetchall(), (
                            query,
                            len(rows),
                            len(restored.execute(query).fetchall()),
                        )
                print(
                    "PASS encrypted backup and PG restore with order events and provenance"
                )
                rotated = secrets.token_urlsafe(27)
                db.execute(
                    sql.SQL("ALTER ROLE deck_user PASSWORD {}").format(
                        sql.Literal(rotated)
                    )
                )
                reject(verify)
                settings.update(password=rotated, initialize=False)
                q.cache = profiles.Database(**settings)
                asyncio.run(profiles.configure(store.state, q, connection, allow))
                config["password"] = rotated
                assert (
                    asyncio.run(profiles.load(store.state, "Sandbox", "123", allow))
                    == config
                )
                print("PASS rotated encrypted database credentials", flush=True)
                reject(lambda: verify("999"))
                reject(
                    lambda: asyncio.run(
                        profiles.verify(config, "Live", "123", True, allow)
                    )
                )
                config["password"] = "wrong"
                reject(verify)
                config["password"] = rotated
                db.execute("ALTER TABLE order_event RENAME TO missing")
                reject(lambda: verify(init=False))
                print("PASS isolated PostgreSQL cache", flush=True)
        finally:
            subprocess.run([*ctl, "stop", "-m", "fast"], check=True)


if __name__ == "__main__":
    check()
