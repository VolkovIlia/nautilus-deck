"""Exercise the actual Paper route without a broker, clock patches or an exchange."""

import asyncio
import json
import os
import socket
import sys
import tempfile
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from deck.node_status import read as read_status
from deck.market_service import serve
from deck.paper_protocol import HOUR


class Provider:
    broken = False
    step = "0.05"
    bid = "299.95"
    ask = "300.00"

    def __init__(self):
        self.ticks = 0
        self.requests = []

    async def instrument(self, symbol):
        self.requests.append("instrument")
        return dict(
            symbol=symbol,
            venue="MOEX",
            board="TQBR",
            currency="RUB",
            lot=20 if self.broken else 10,
            step=self.step,
        )

    async def quotes(self, symbol):
        self.requests.append("quotes")
        while not self.broken:
            self.ticks += 1
            yield dict(
                symbol=symbol,
                ns=time.time_ns(),
                bid=self.bid,
                ask=self.ask,
                bid_size=10,
                ask_size=10,
            )
            await asyncio.sleep(0.5)

    async def bars(self, symbol, start, end):
        self.requests.append("bars")
        return [
            dict(
                symbol=symbol,
                ns=t,
                open="290.00",
                high="302.00",
                low="289.00",
                close="300.00",
                volume=10000,
            )
            for t in range(end - 5 * HOUR, end + 1, HOUR)
            if t >= start
        ]


async def exercise():
    with (
        tempfile.TemporaryDirectory() as work,
        socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as cmd,
        tempfile.TemporaryFile() as logs,
    ):
        path = Path(work)
        endpoint = path / "market.sock"
        provider = Provider()
        ready = asyncio.Event()
        task = asyncio.create_task(serve(endpoint, provider, ready))
        await asyncio.wait_for(ready.wait(), 3)
        fork = Path(
            os.environ.get("FORK", ROOT.parent / "nautilus_trader-moex-tbank")
        ).absolute()
        proc = await asyncio.create_subprocess_exec(
            fork / "python/.venv/bin/python",
            "-I",
            ROOT / "deck/launch.py",
            cwd=work,
            env=dict(
                FORK=str(fork),
                HOME=work,
                PATH="/usr/bin:/bin",
                RAYON_NUM_THREADS="1",
                TOKIO_WORKER_THREADS="2",
            ),
            stdin=asyncio.subprocess.PIPE,
            stdout=logs,
            stderr=logs,
        )
        job = dict(
            id=str(uuid.uuid4()),
            mode="Paper",
            engine="russian",
            adapter="local_feed",
            account="",
            paper_socket=str(endpoint),
            strategy=dict(symbol="SBER", fast=2, slow=4, ticks=0, signal="trend"),
            risk=dict(order=100, position=100),
            until="2099-12-31",
        )
        proc.stdin.write(json.dumps(job).encode())
        await proc.stdin.drain()
        proc.stdin.close()

        async def wait(predicate, timeout=12):
            deadline = time.monotonic() + timeout
            state = {}
            while time.monotonic() < deadline:
                if (path / "status.json").exists():
                    state = read_status(path / "status.json")
                    if predicate(state):
                        return state
                if proc.returncode is not None:
                    break
                await asyncio.sleep(0.12)
            raise AssertionError((provider.requests[-8:], str(state)[-1100:]))

        async def send(op, expect="processed", order="", price="290.00"):
            uid = str(uuid.uuid4())
            cmd.sendto(
                json.dumps(
                    dict(
                        id=uid, op=op, at=time.time(), qty=30, price=price, order=order
                    )
                ).encode(),
                str(path / "control"),
            )
            receipt = (await wait(lambda s: s.get("receipt", {}).get("id") == uid))[
                "receipt"
            ]
            assert receipt["state"] == expect, receipt
            return receipt

        try:
            state = await wait(lambda s: s.get("feed", {}).get("state") == "fresh")
            print("FRESH", state.get("stream"), flush=True)
            assert state["bid"] == "299.95" and state["lot_size"] == 10
            assert (await send("buy", "blocked", price="290.01"))[
                "reason"
            ] == "Price off tick"
            await send("buy")
            order = (await wait(lambda s: s.get("orders")))["orders"][0]["id"]
            provider.broken = True
            state = await wait(lambda s: s.get("stream", {}).get("retries", 0) >= 2)
            assert not state["bid"] and state["orders"][0]["id"] == order
            assert (await send("replace", "blocked", order))["reason"] == "Stale quote"
            await send("cancel", order=order)
            await wait(lambda s: not s["orders"])
            provider.broken = False
            await wait(lambda s: s.get("bid"))
            await send("buy", price="300.05")
            state = await wait(lambda s: s.get("fills"))
            assert state["order_log"][0]["origin"] == "manual"
            assert state["fills"][0]["qty"] == "10"
            print("FILL", state["fills"][-1], flush=True)
            state = await wait(lambda s: s.get("warmup", {}).get("ready"), 35)
            assert state["stream"]["history"] == "ready"
            await send("stop")
            assert await asyncio.wait_for(proc.wait(), 15) == 0
            await wait(lambda s: s["phase"] == "stopped")
            print(
                "PASS Paper socket, warmup, stale, reject replace, cancel, reconnect and fill",
                flush=True,
            )
        except BaseException:
            logs.seek(0)
            print(logs.read().decode(errors="replace")[-1700:])
            raise
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


if __name__ == "__main__":
    asyncio.run(exercise())
