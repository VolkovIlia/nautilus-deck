"""Offline native node command smoke test. Never loads any connection."""

import json
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "deck"))
from node_status import read as read_status
from supervision import clock, pulse, startup_result

fork = root.parent / "nautilus_trader-moex-tbank"


def exercise(engine, manual=True):
    job = json.loads((root / "tests/sample.json").read_text())
    job.update(
        id=str(uuid.uuid4()),
        mode="Training",
        manual=manual,
        engine=engine,
        venue="MOEX",
        risk=dict(order=100, position=100, purchase=50000),
    )
    job["strategy"].update(fast=2, slow=4, ticks=2)
    py = (
        root / ".upstream" if engine == "standard" else fork / "python/.venv"
    ) / "bin/python"
    with (
        tempfile.TemporaryDirectory() as home,
        tempfile.TemporaryFile() as logs,
        socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock,
    ):
        base = Path(home)
        epoch = "first"
        guarded = engine == "russian" and manual
        if engine == "russian":
            job.update(id=str(uuid.uuid4()), startup_check=True)
        if guarded:
            job["supervisor"] = epoch
            pulse(base, epoch)
        proc = subprocess.Popen(
            [str(py), "-I", root / "deck/launch.py"],
            cwd=base,
            stdin=subprocess.PIPE,
            stdout=logs,
            stderr=logs,
            env=dict(
                FORK=str(fork),
                HOME=home,
                PATH="/usr/bin:/bin",
                RAYON_NUM_THREADS="1",
                TOKIO_WORKER_THREADS="2",
            ),
        )
        proc.stdin.write(json.dumps(job).encode())
        proc.stdin.close()

        def wait(predicate):
            d = {}
            for step in range(140):
                if guarded and epoch and step % 20 == 0:
                    pulse(base, epoch)
                if (base / "status.json").exists():
                    d = read_status(base / "status.json")
                    if predicate(d):
                        return d
                if proc.poll() is not None:
                    break
                time.sleep(0.1)
            raise AssertionError(str(d)[-1150:])

        def send(
            op,
            price="290.00",
            order="",
            state="processed",
            review="",
            recovery_state="",
            trade_state="",
            delay=0,
        ):
            uid = uuid.uuid4().hex
            sock.sendto(
                json.dumps(
                    dict(
                        id=uid,
                        op=op,
                        epoch=epoch,
                        review=review,
                        recovery_state=recovery_state,
                        trade_state=trade_state,
                        at=time.time(),
                        boottime=clock() - delay,
                        qty=100,
                        price=price,
                        order=order,
                    )
                ).encode(),
                str(base / "control"),
            )
            s = wait(lambda d: d.get("receipt", {}).get("id") == uid)
            print(engine, op, s["receipt"], flush=True)
            assert s["receipt"]["state"] == state
            if delay:
                assert s["receipt"]["reason"] == "Timeout"

        try:
            first = wait(lambda s: s.get("bid") and s.get("cash"))
            assert 0 <= clock() - first["boottime"] <= 8
            assert first["lot_size"] == 10 and first["price_step"] == "0.01"
            assert first["feed"]["state"] == "fresh" and first["feed"]["cash_available"]
            assert 0 <= first["updated"] * 1000 - first["feed"]["quote_ms"] < 5000
            if engine == "russian":
                assert first["phase"] == "paused" and first["startup"] == "checking"
                assert not first["orders"]
                if manual:
                    send("buy", state="blocked")
                    send("resume", state="blocked")
                    startup_result(base, job["id"], "matched", first["startup_state"])
                    wait(
                        lambda s: (
                            s.get("startup") == "matched" and s["phase"] == "running"
                        )
                    )
                else:
                    startup_result(base, job["id"], "position", first["startup_state"])
                    held = wait(lambda s: s.get("recovery"))
                    assert held["phase"] == "paused" and held["startup"] == "position"
                    assert not held["orders"]
                    send("resume", recovery_state=held["recovery_state"])
            if manual:
                before = wait(
                    lambda s: s.get("trade_state") and s["phase"] == "running"
                )
                send(
                    "buy", "290.001", state="blocked", trade_state=before["trade_state"]
                )
                send("buy", trade_state=before["trade_state"])
                pending = wait(
                    lambda s: s.get("orders") and s["orders"][0]["status"] == "ACCEPTED"
                )
                order = pending["orders"][0]["id"]
                assert before["trade_state"] != pending["trade_state"]
                send(
                    "replace",
                    "292.00",
                    order,
                    state="blocked",
                    trade_state=before["trade_state"],
                )
                send("replace", "291.00", order, trade_state=pending["trade_state"])
                wait(
                    lambda s: s.get("orders") and float(s["orders"][0]["price"]) == 291
                )
                if guarded:
                    epoch = ""
                    pulse(base, epoch)
                    interrupted = wait(
                        lambda s: s.get("review") and s["phase"] == "paused"
                    )
                    assert (
                        not interrupted["api_online"]
                        and interrupted["orders"][0]["id"] == order
                    )
                    send("replace", "292.00", order, state="blocked")
                    send("cancel", order=order)
                    epoch = "second"
                    pulse(base, epoch)
                    ready = wait(lambda s: s.get("api_online") and s.get("review"))
                    assert (
                        ready["phase"] == "paused"
                        and ready["review"] != interrupted["review"]
                    )
                    send("resume", state="blocked", review=interrupted["review"])
                    assert interrupted["recovery_state"] != ready["recovery_state"]
                    send(
                        "resume",
                        state="blocked",
                        review=ready["review"],
                        recovery_state=interrupted["recovery_state"],
                    )
                    send(
                        "resume",
                        review=ready["review"],
                        recovery_state=ready["recovery_state"],
                    )
                    wait(lambda s: s["phase"] == "running" and not s["recovery"])
                else:
                    send("cancel", order=order)
                wait(lambda s: not s["orders"])
                send("pause")
                send("resume", state="blocked", delay=9)
                assert read_status(base / "status.json")["phase"] == "paused"
                send("buy", state="blocked")
                send("resume")
                send("buy", "301.00")
                s = wait(lambda s: float(s["units"]) > 0)
                assert s["order_log"][0]["status"] == "PARTIALLY_FILLED"
                assert all(
                    o["origin"] == "manual"
                    and o["decision"]["kind"] == "manual"
                    and "ema_fast" not in o["decision"]
                    for o in s["order_log"]
                )
                assert "evaluation" not in s and "warmup" not in s
                print([(o["status"], o["filled"]) for o in s["order_log"]], flush=True)
                if s["orders"]:
                    send("cancel")
                    wait(lambda s: not s["orders"])
                send("close", "298.00")
                wait(lambda s: float(s["units"]) == 0)
            else:
                snapshot = wait(lambda s: s.get("order_log"))
                assert snapshot["warmup"] == dict(count=4, target=4, ready=True)
                assert snapshot["evaluation"]["ns"]
                first = snapshot["order_log"][0]
                assert first["origin"] == "robot"
                d = first["decision"]
                assert d["kind"] == "entry" and d["enter"] and d["ticks"] == 2
                assert d["limit"] == first["price"] and d["reference"] == d["close"]
                assert float(d["ema_fast"]) > float(d["ema_slow"])
            if manual:
                send("buy", "290.00")
                pending = wait(
                    lambda s: s["orders"] and s["orders"][0]["status"] == "ACCEPTED"
                )
            send("stop")
            assert proc.wait(12) == 0
            final = wait(lambda s: s.get("phase") == "stopped")
            if manual:
                assert final["orders"] == pending["orders"]
                for field in ("cash", "cash_locked", "cash_total"):
                    assert final[field] is not None and final[field] == pending[field]
                assert float(final["units"]) == 0
        except BaseException:
            logs.seek(0)
            print(logs.read().decode(errors="replace")[-1600:])
            raise
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()


if __name__ == "__main__":
    for engine in ["standard", "russian"]:
        exercise(engine)
        exercise(engine, False)
