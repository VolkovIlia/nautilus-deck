"""Restart real API processes against a native simulator classified as Live in an isolated DB.
No broker configuration or external credentials. Worker always receives mode=Training.
"""

import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import httpx
import pyotp
from argon2 import PasswordHasher
from cryptography.fernet import Fernet

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from deck.node_status import read as read_status

fork = root.parent / "nautilus_trader-moex-tbank"
origin = "http://127.0.0.1:8787"


def check():
    with tempfile.TemporaryDirectory() as home, socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        os.environ.update(
            DECK_HOME=home,
            DECK_KEY=home + "/key",
            DECK_ADAPTERS="",
            DECK_ORIGIN=origin,
            DECK_DEMO="0",
            DECK_LIVE="0",
        )
        from deck import runtime as rt
        from deck import store

        store.key.write_bytes(Fernet.generate_key())
        password = secrets.token_urlsafe(24)
        totp = pyotp.TOTP(pyotp.random_base32())
        codes = [secrets.token_urlsafe(16) for i in range(4)]
        store.put(
            "owner",
            dict(
                password=PasswordHasher().hash(password),
                seed=store.seal(totp.secret),
                codes=[store.digest(c) for c in codes],
            ),
        )
        uid = str(uuid.uuid4())
        directory = store.state / uid
        directory.mkdir()
        job = json.loads((root / "tests/sample.json").read_text())
        job.update(
            id=uid,
            journal_commands=True,
            mode="Training",
            manual=True,
            engine="russian",
            venue="MOEX",
            risk=dict(order=100, position=100),
        )
        worker = subprocess.Popen(
            [fork / "python/.venv/bin/python", "-I", root / "deck/launch.py"],
            cwd=directory,
            env=dict(
                FORK=str(fork),
                HOME=str(directory),
                PATH="/usr/bin:/bin",
                RAYON_NUM_THREADS="1",
                TOKIO_WORKER_THREADS="2",
            ),
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        server = None
        client = httpx.Client(
            base_url=f"http://127.0.0.1:{port}/api/v1/",
            headers={
                "origin": origin,
                "X-Deck-Protocol": json.loads(
                    (root / "deck/protocol.json").read_text()
                )["version"],
                "host": origin.split("//")[1],
            },
            trust_env=False,
        )

        # Only the read-only account snapshot is synthetic. The actual API,
        # socket, journal, supervisor and Training worker run across restarts.
        Path(home, "fixture_app.py").write_text("""
from deck.api import app
from deck.broker import TBank
from deck import runtime
from deck.resources import storage
runtime.DISK_RESERVE_MIB = 1
def capacity(root,reserve):
    if (root/"pressure").exists():
        return dict(free=0,total=1048576,reserve=reserve,warning=True,blocked=True)
    return storage(root,reserve)
runtime.storage=capacity
async def snapshot(self, account):
    assert self.token == 'simulation' and account == 'simulation'
    return dict(positions=[], brokerOrders=[], cash=dict(money=[dict(currency='rub',units='300000')],blocked=[]), totalAmountPortfolio=dict(currency='RUB',units='300000'))
TBank.overview=snapshot
""")
        store.put(
            "keys",
            [
                dict(
                    id="sim",
                    env="production",
                    name="simulation",
                    secret=store.seal("simulation"),
                    accounts=[
                        dict(id="simulation", access="ACCOUNT_ACCESS_LEVEL_FULL_ACCESS")
                    ],
                )
            ],
        )

        def start(enabled):
            nonlocal server
            server = subprocess.Popen(
                [
                    root / ".venv/bin/uvicorn",
                    "--app-dir",
                    home,
                    "fixture_app:app",
                    "--fd",
                    str(sock.fileno()),
                    "--log-level",
                    "warning",
                ],
                pass_fds=[sock.fileno()],
                env=dict(os.environ, PYTHONPATH=str(root), DECK_LIVE=str(int(enabled))),
                cwd=root,
            )
            for _ in range(100):
                assert server.poll() is None
                try:
                    assert client.get("state", timeout=1).status_code == 401
                    break
                except httpx.TransportError:
                    time.sleep(0.1)
            else:
                raise TimeoutError("API did not start")
            client.post(
                "login", json=dict(password=password, code=codes.pop())
            ).raise_for_status()

        def wait(predicate, offline=False):
            for _ in range(100):
                if offline:
                    r = read_status(directory / "status.json")
                else:
                    r = client.get("state").raise_for_status().json()["runs"][0]
                if predicate(r):
                    return r
                assert worker.poll() is None
                time.sleep(0.2)
            raise TimeoutError((r["phase"], r.get("receipt")))

        def command(op, **kw):
            cid = str(uuid.uuid4())
            client.post(
                "command", json=dict(id=cid, op=op, run=uid, **kw)
            ).raise_for_status()
            r = wait(lambda r: r.get("receipt", {}).get("id") == cid)
            assert r["receipt"]["state"] == "processed"

        try:
            rt.add_run(
                dict(
                    id=uid,
                    mode="Live",
                    strategy=job["strategy"],
                    account="simulation",
                    connection="sim",
                    instrument_uid="sim",
                    lot_size=10,
                    at=int(time.time()),
                    pid=worker.pid,
                )
            )
            start(True)
            job["supervisor"] = (directory / "permit").read_text().split()[0]
            assert job["mode"] == "Training"
            with worker.stdin:
                worker.stdin.write(json.dumps(job).encode())
            ready = wait(lambda r: r.get("bid") and r.get("api_online"))
            command(
                "buy",
                code=totp.now(),
                price="290.00",
                qty=10,
                trade_state=ready["trade_state"],
            )
            order = wait(lambda r: r.get("orders"))["orders"][0]["id"]
            server.kill()
            server.wait(5)
            interrupted = wait(
                lambda r: r.get("review") and r["phase"] == "paused", True
            )
            assert interrupted["orders"][0]["id"] == order
            print("PASS API crash detected, order preserved", flush=True)
            start(False)
            r = wait(lambda r: not r["api_online"] and r["phase"] == "paused")
            assert r["orders"][0]["id"] == order and r["pid"] == worker.pid

            def linked():
                return (
                    client.get("commands", params={"search": order})
                    .raise_for_status()
                    .json()["rows"]
                )

            assert linked()[0]["orders"][0]["status"] == "ACCEPTED", linked()
            command("cancel", order=order)
            wait(lambda r: not r["orders"])
            print(
                "PASS Live disabled, same process and order, cancellation accepted",
                flush=True,
            )
            server.terminate()
            server.wait(5)
            start(True)
            r = wait(lambda r: r.get("api_online") and r["phase"] == "paused")
            assert r["recovery"] and r["review"] != interrupted["review"]
            while int(time.time() // 30) <= store.get("last", 0):
                time.sleep(0.3)
            view = (
                client.get(
                    "portfolio", params={"connection": "sim", "account": "simulation"}
                )
                .raise_for_status()
                .json()["comparison"]
            )
            assert view["recovery_state"] == r["recovery_state"], view
            command(
                "resume",
                code=totp.now(),
                review=r["review"],
                recovery_state=view["recovery_state"],
            )
            wait(lambda r: r["phase"] == "running" and not r["recovery"])
            pressure = store.state / "pressure"
            pressure.touch()
            paused = wait(lambda r: r["phase"] == "paused" and not r["api_online"])
            assert paused["recovery"] and not (directory / "permit").exists()
            assert client.get("state").json()["system"]["storage"]["blocked"]
            pressure.unlink()
            restored = wait(lambda r: r["api_online"] and r["review"])
            assert restored["phase"] == "paused" and restored["recovery"]
            print(
                "PASS simulated disk shortage pauses the supervised worker and requires review after recovery",
                flush=True,
            )
            server.terminate()
            server.wait(5)
            assert not (directory / "permit").exists()
            wait(lambda r: not r["api_online"] and r["phase"] == "paused", True)
            start(False)
            archive = (
                client.get(
                    "order-archive",
                    params={
                        "search": order,
                        "mode": "Live",
                        "account": "simulation",
                        "origin": "manual",
                    },
                )
                .raise_for_status()
                .json()["rows"]
            )
            assert len(archive) == 1 and archive[0]["id"] == uid
            saved = archive[0]["order_log"][0]
            assert (
                saved["id"] == order
                and saved["closed"]
                and saved["status"] == "CANCELED"
            )
            assert any(e["kind"] == "OrderAccepted" for e in saved["events"])
            assert any(e["kind"] == "OrderCanceled" for e in saved["events"])
            print(
                "PASS archived native order and events across API restarts", flush=True
            )
            history = linked()
            assert [r["op"] for r in history] == ["cancel", "buy"]
            assert all(
                r["stage"] == "processed" and r["orders"][0]["status"] == "CANCELED"
                for r in history
            ), history
            print(
                "PASS durable command receipts and cancellation across restarts",
                flush=True,
            )
            print("PASS graceful shutdown revoked permit", flush=True)
            command("stop")
            assert worker.wait(12) == 0
            print("PASS supervised resume with fresh TOTP and stop", flush=True)
        finally:
            client.close()
            for proc in (server, worker):
                if proc and proc.poll() is None:
                    proc.kill()
                    proc.wait(5)


if __name__ == "__main__":
    check()
