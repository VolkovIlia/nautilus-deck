"""Run the pinned fork's Paper node with a controlled local quote outage."""

import json
import runpy
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from deck.node_status import read as read_status

fork = root.parent / "nautilus_trader-moex-tbank"


def worker():
    engine = root / ".engine"
    if not engine.exists():
        engine = fork
    sys.path[:0] = [
        str(root / "deck"),
        str(engine / "python"),
        str(engine / "examples/live/russian"),
    ]
    import training
    from nautilus_trader.adapters import russian
    from weekly_strategy import WeeklyCash

    settings = json.loads((root / "tests/paper.json").read_text())
    _, (instrument,) = russian.TBankInstrumentProvider.from_shares(
        json.dumps([settings["share"]]), time.time_ns()
    )

    def config(*args, **kwargs):
        assert args[1:3] == ("sandbox", "test")
        return training.FeedConfig(instrument=instrument)

    # Keep the fork's account, strategy, order factory and simulated matching.
    # Bypass the exchange calendar and hourly history requests on the test clock.
    WeeklyCash.market_check = WeeklyCash._refresh_quote
    russian.TBankDataClientConfig = config
    russian.TBankDataClientFactory = lambda: training.FeedFactory
    original = training.LocalQuotes._handle_data

    def deliver(self, tick):
        if not Path("freeze").exists():
            original(self, tick)

    training.LocalQuotes._handle_data = deliver
    runpy.run_path(str(root / "deck/launch.py"), run_name="__main__")


def check():
    job = json.loads((root / "tests/paper.json").read_text())
    job.update(offline_build=False, manual=True, risk=dict(order=100, position=100))
    with (
        tempfile.TemporaryDirectory() as home,
        socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as channel,
        tempfile.TemporaryFile() as logs,
    ):
        directory = Path(home)
        status = directory / "status.json"
        freeze = directory / "freeze"
        proc = subprocess.Popen(
            [
                fork / "python/.venv/bin/python",
                "-I",
                Path(__file__).resolve(),
                "worker",
            ],
            cwd=home,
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

        def wait(predicate, timeout=12):
            end = time.monotonic() + timeout
            state = {}
            while time.monotonic() < end:
                if status.exists():
                    state = read_status(status)
                    if predicate(state):
                        return state
                if proc.poll() is not None:
                    break
                time.sleep(0.15)
            raise AssertionError(str(state)[-800:])

        def command(op, order="", expect="processed"):
            uid = str(uuid.uuid4())
            channel.sendto(
                json.dumps(
                    dict(
                        id=uid,
                        op=op,
                        at=time.time(),
                        qty=10,
                        price="290.00",
                        order=order,
                    )
                ).encode(),
                str(directory / "control"),
            )
            receipt = wait(lambda s: s.get("receipt", {}).get("id") == uid)["receipt"]
            assert receipt["state"] == expect, receipt
            return receipt

        try:
            first = wait(lambda s: s.get("feed", {}).get("state") == "fresh")
            assert first["cash"] and first["bid"] and first["ask"]
            command("buy")
            order = wait(lambda s: s.get("orders"))["orders"][0]["id"]
            freeze.touch()
            stale = wait(lambda s: s["feed"]["state"] == "stale", 20)
            assert stale["phase"] == "running" and stale["orders"][0]["id"] == order
            assert stale["bid"] is None and stale["ask"] is None
            assert command("replace", order, "blocked")["reason"] == "Stale quote"
            command("cancel", order)
            wait(lambda s: not s["orders"] and s["order_log"][0]["closed"])
            freeze.unlink()
            wait(lambda s: s["feed"]["state"] == "fresh" and s["ask"])
            command("stop")
            assert proc.wait(18) == 0
            wait(lambda s: s["phase"] == "stopped")
            print(
                "PASS Paper fresh → stale with working order → replace blocked → cancel → recovered → stopped"
            )
        except Exception:
            logs.seek(0)
            print(logs.read().decode(errors="replace")[-2000:])
            raise
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()


if __name__ == "__main__":
    if sys.argv[1:] == ["worker"]:
        worker()
    else:
        check()
