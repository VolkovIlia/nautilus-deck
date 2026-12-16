"""Measure an isolated demo API under a native training node and a concurrent backtest."""

import argparse
import gzip
import json
import os
import platform
import socket
import sqlite3
import statistics
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

import httpx
from footprint import seed
from websockets.sync.client import connect

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "http://127.0.0.1:8787"


def measure(client, engine, seconds):
    def command(op, **params):
        res = client.post(
            "/api/v1/command", json=dict(id=str(uuid.uuid4()), op=op, **params)
        )
        res.raise_for_status()
        return res.json()

    def state(params=None):
        response = client.get("/api/v1/state", params=params)
        response.raise_for_status()
        return response

    for _ in range(100):
        try:
            if state().json()["demo"]:
                break
        except httpx.TransportError:
            time.sleep(0.1)
    else:
        raise RuntimeError("Demo unavailable")
    initial = state().json()
    assert len(initial["run_page"]) == 25 and initial["before"]
    idle = initial["processes"][0]
    time.sleep(3)
    idle = state().json()["processes"][0]
    uid = command("start", mode="Training", strategy="0", engine=engine, manual=True)[
        "id"
    ]

    def wait(predicate, timeout=20):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            row = next(r for r in state().json()["runs"] if r["id"] == uid)
            assert row["phase"] not in ("failed", "unknown"), row["phase"]
            if predicate(row):
                return row
            time.sleep(0.2)
        raise TimeoutError("Training node did not reach expected state")

    times = []
    rss = []
    worker = []
    sizes = []
    full_sizes = []
    gzip_sizes = []
    full_gzip_sizes = []
    previous = {}
    reused = 0
    try:
        wait(lambda r: r.get("bid") is not None)
        command("buy", run=uid, qty=10, price="290.00")
        order = wait(lambda r: r.get("orders"))["orders"][0]["id"]
        with connect(
            "ws://127.0.0.1:8787/api/v1/stream", origin=ORIGIN, proxy=None
        ) as updates:
            backtest = command("start", mode="Backtest", strategy="0", engine=engine)[
                "id"
            ]
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                updates.recv(timeout=10)
                t = time.perf_counter()
                response = client.get(
                    "/api/v1/state",
                    params=dict(before=initial["before"], compact=1),
                    headers={"X-Deck-State": previous.get("_versions", "")},
                )
                response.raise_for_status()
                data = response.json()
                for key in ("audit", "catalogs", "plugins", "strategies", "adapters"):
                    if key not in data:
                        data[key] = previous[key]
                prior = {r["id"]: r for r in previous.get("runs", [])}
                for index, row in enumerate(data["runs"]):
                    section = row.pop("_reuse", None)
                    if section == "history":
                        data["runs"][index] = prior[row["id"]]
                    elif section == "orders":
                        row["order_log"] = prior[row["id"]]["order_log"]
                        if row["id"] == uid:
                            reused += 1
                times.append(1000 * (time.perf_counter() - t))
                previous = data
                full = json.dumps(
                    {k: v for k, v in data.items() if k != "_versions"},
                    ensure_ascii=False,
                    separators=(",", ":"),
                ).encode()
                sizes.append(len(response.content))
                full_sizes.append(len(full))
                gzip_sizes.append(len(gzip.compress(response.content, compresslevel=5)))
                full_gzip_sizes.append(len(gzip.compress(full, compresslevel=5)))
                assert uid not in data["run_page"]
                node = next(r for r in data["runs"] if r["id"] == uid)
                assert node["phase"] == "running"
                assert any(o["id"] == order for o in node["order_log"])
                rss.append(data["processes"][0]["rss"])
                worker.append(
                    next(p["rss"] for p in data["processes"] if p["run"] == uid)
                )
            assert reused and sum(sizes) < sum(full_sizes)
            test = next(r for r in state().json()["runs"] if r["id"] == backtest)
            assert test["phase"] == "done" and test["result"]["orders"] > 0, test[
                "phase"
            ]
            command("pause", run=uid)
            wait(lambda r: r["phase"] == "paused")
            command("cancel", run=uid, order=order)
            wait(lambda r: not r["orders"])
    finally:
        command("stop", run=uid)
        wait(lambda r: r["phase"] == "stopped")
    dist = ROOT / "web/dist"
    index = (dist / "index.html").read_text()
    sizes_gzip = {
        f.name: len(gzip.compress(f.read_bytes()))
        for f in (dist / "assets").iterdir()
        if f.suffix in (".js", ".css")
    }
    entry = sum(n for name, n in sizes_gzip.items() if f'"/assets/{name}"' in index)
    chart = sum(n for name, n in sizes_gzip.items() if name.startswith("PriceSeries-"))
    assert entry and chart and "PriceSeries-" not in index
    return dict(
        architecture=platform.machine(),
        engine=engine,
        requested_seconds=seconds,
        samples=len(times),
        api_idle_rss_mib=idle["rss"],
        api_idle_cpu_percent=idle["cpu"],
        peak_sampled_api_rss_mib=max(rss),
        peak_sampled_training_rss_mib=max(worker),
        median_state_ms=round(statistics.median(times), 2),
        max_state_ms=round(max(times), 2),
        reused_order_logs=reused,
        total_compact_bytes=sum(sizes),
        total_full_bytes=sum(full_sizes),
        gzip_compact_bytes=sum(gzip_sizes),
        gzip_full_bytes=sum(full_gzip_sizes),
        max_state_bytes=max(sizes),
        js_css_gzip_bytes=sum(sizes_gzip.values()),
        index_js_css_gzip_bytes=entry,
        lazy_chart_gzip_bytes=chart,
        backtest_orders=test["result"]["orders"],
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine", choices=["russian", "standard"], default="russian")
    parser.add_argument("--seconds", type=int, default=20)
    args = parser.parse_args()
    if not 5 <= args.seconds <= 1700:
        parser.error("Use 5 to 1700 seconds within the 30-minute training session.")
    with tempfile.TemporaryDirectory() as home, socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", 8787))
        directory = Path(home, "demo")
        directory.mkdir()
        with sqlite3.connect(directory / "deck.db") as db:
            db.execute("create table kv(k text primary key,v text)")
            db.execute(
                "insert into kv values('runs',?)", (json.dumps(seed(directory, 200)),)
            )
        db.close()
        env = dict(
            os.environ,
            DECK_HOME=home,
            DECK_DEMO="1",
            DECK_LIVE="0",
            DECK_ORIGIN=ORIGIN,
            DECK_ADAPTERS="",
        )
        server = subprocess.Popen(
            [
                ROOT / ".venv/bin/uvicorn",
                "deck.api:app",
                "--fd",
                str(sock.fileno()),
                "--log-level",
                "warning",
            ],
            cwd=ROOT,
            env=env,
            pass_fds=(sock.fileno(),),
        )
        try:
            with httpx.Client(
                base_url=ORIGIN,
                headers={
                    "origin": ORIGIN,
                    "X-Deck-Protocol": json.loads(
                        (ROOT / "deck/protocol.json").read_text()
                    )["version"],
                },
                trust_env=False,
                timeout=5,
            ) as client:
                print(json.dumps(measure(client, args.engine, args.seconds), indent=2))
        finally:
            server.terminate()
            server.wait(15)


if __name__ == "__main__":
    main()
