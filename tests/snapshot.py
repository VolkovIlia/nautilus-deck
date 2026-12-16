"""Offline smoke test for an installed release with no fork checkout."""

import argparse
import asyncio
import json
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path


def emulated_python(work):
    """Use a separate native ARM interpreter for the workers only."""
    from deploy.check_native import verify

    verify(root / ".engine/python", "aarch64", True)
    qemu = shutil.which(os.environ.get("QEMU_AARCH64", "qemu-aarch64"))
    if not qemu:
        raise RuntimeError("Missing qemu-aarch64")
    runtime = Path(os.environ["ARM64_PYTHON"]).resolve(strict=True)
    sysroot = Path(os.environ["ARM64_SYSROOT"]).resolve(strict=True)
    prefix = [
        str(Path(qemu).resolve()),
        "-cpu",
        "cortex-a72",
        "-L",
        str(sysroot),
        str(runtime),
    ]
    subprocess.run(
        prefix
        + [
            "-IB",
            "-c",
            "import platform,sys; assert platform.machine() == 'aarch64' and sys.version_info[:2] == (3, 14)",
        ],
        check=True,
        timeout=30,
    )
    launcher = Path(work) / "python-arm64"
    launcher.write_text("#!/bin/sh\nexec " + shlex.join(prefix) + ' -B "$@"\n')
    launcher.chmod(0o700)
    return launcher


async def training(api):
    import httpx

    origin = api.origin
    async with (
        api.lifespan(api.app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=api.app),
            base_url=origin,
            headers={"origin": origin, api.protocol_header: api.protocol},
        ) as client,
    ):

        async def get(path, **params):
            res = await client.get("/api/v1/" + path, params=params)
            res.raise_for_status()
            return res.json()

        async def send(op, **params):
            res = await client.post(
                "/api/v1/command", json=dict(id=str(uuid.uuid4()), op=op, **params)
            )
            if res.is_error:
                raise RuntimeError(f"{op}: {res.text}")
            return res.json()

        index = await client.get("/")
        index.raise_for_status()
        assets = re.findall(r'(?:src|href)="(/assets/[^"]+)"', index.text)
        for suffix in (".js", ".css"):
            [path] = [asset for asset in assets if asset.endswith(suffix)]
            content = await client.get(path)
            content.raise_for_status()
            assert (
                content.content and "text/html" not in content.headers["content-type"]
            )
        state = await get("state")
        assert state["demo"] and not state["live"] and not state["keys"]
        default = next(s for s in state["strategies"] if s["id"] == "0")
        strategy = await send(
            "strategy",
            config=dict(default, id="", name="Snapshot EMA", fast=2, slow=4, ticks=2),
        )
        begun = time.monotonic()
        rss = {"api": [], "node": []}
        uid = (
            await send(
                "start", strategy=strategy["id"], mode="Training", engine="russian"
            )
        )["id"]
        proc = api.rt.processes[uid]

        async def wait(predicate, seconds=120 if args.emulate_arm64 else 45):
            async with asyncio.timeout(seconds):
                while True:
                    state = await get("state")
                    for sample in state["processes"]:
                        if sample["run"] in (None, uid):
                            rss["node" if sample["run"] else "api"].append(
                                sample["rss"]
                            )
                    node = next(r for r in state["runs"] if r["id"] == uid)
                    if node["phase"] in ("failed", "unknown"):
                        raise RuntimeError(node.get("error", node["phase"]))
                    if predicate(node):
                        return node
                    await asyncio.sleep(0.4)

        try:
            active = await wait(
                lambda n: any(
                    o["origin"] == "robot" and int(o["filled"]) > 0
                    for o in n.get("order_log", [])
                )
            )
            order = next(
                o
                for o in active["order_log"]
                if o["origin"] == "robot" and int(o["filled"]) > 0
            )
            assert order["decision"]["kind"] == "entry" and order["side"] == "BUY"
            assert order["decision"]["limit"] == order["price"]
            print(
                "PASS robot",
                order["id"],
                order["status"],
                order["filled"],
                "/",
                order["qty"],
                flush=True,
            )
            first_fill = round(time.monotonic() - begun, 3)
            await send("pause", run=uid)
            paused = await wait(lambda n: n["phase"] == "paused")
            commands = ["pause"]
            if paused.get("orders"):
                commands.append("cancel")
                await send("cancel", run=uid)
                await wait(lambda n: not n.get("orders"))
            await send("stop", run=uid)
            await wait(lambda n: n["phase"] == "stopped")
            assert await asyncio.to_thread(proc.wait, 20) == 0
            commands.append("stop")
            receipts = (await get("commands", run=uid))["rows"]
            assert [r["op"] for r in reversed(receipts)] == commands
            assert all(r["stage"] == "processed" for r in receipts), receipts
            saved = await get(
                "order-archive",
                run=uid,
                origin="robot",
                client_id=order["id"],
                strategy=strategy["id"],
                strategy_version=1,
                executed=True,
            )
            [archived] = saved["rows"]
            [record] = archived["order_log"]
            assert record["id"] == order["id"] and record["closed"]
            assert (
                int(record["filled"]) >= int(order["filled"])
                and record["decision"] == order["decision"]
            )
            assert any(event["kind"] == "OrderFilled" for event in record["events"])
            print(
                "PASS pause, stop and archived robot fill",
                record["status"],
                record["filled"],
                "/",
                record["qty"],
            )
            return dict(
                first_fill_seconds=first_fill,
                sampled_max_rss_mib={
                    name: max(values, default=None) for name, values in rss.items()
                },
                samples={name: len(values) for name, values in rss.items()},
                commands=commands,
                status=record["status"],
                filled=record["filled"],
                quantity=record["qty"],
            )
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()


if not __debug__:
    raise SystemExit("Run without -O to enable checks")
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument(
    "--report", type=Path, help="Write successful results to a new JSON file"
)
parser.add_argument(
    "--emulate-arm64",
    action="store_true",
    help="Run only the engine under QEMU Cortex-A72. Requires an extracted ARM64 snapshot.",
)
args = parser.parse_args()
if args.report and args.report.exists():
    parser.error("Choose an unused report filename")
root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
with tempfile.TemporaryDirectory() as work:
    os.environ.update(
        DECK_HOME=work,
        DECK_DEMO="1",
        DECK_LIVE="0",
        DECK_ORIGIN="http://127.0.0.1:8787",
        DECK_ADAPTERS="",
        FORK=str(Path(work) / "absent"),
    )
    from deck import api

    rt = api.rt
    assert rt.pinned.current()["status"] == "verified"
    python = rt.engines()["russian"]
    assert python == Path(sys.executable)
    if args.emulate_arm64:
        python = rt.python = emulated_python(work)
        print(
            "ARM64 emulation, host API. Memory and latency include QEMU overhead.",
            flush=True,
        )
    q = api.Command(
        id=str(uuid.uuid4()),
        op="start",
        strategy="0",
        engine="russian",
        mode="Backtest",
    )
    run = asyncio.run(rt.start(q, lambda: None))
    proc = rt.processes[q.id]
    try:
        assert proc.wait(timeout=120) == 0
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    res = rt.lookup(q.id, full=True)
    assert (
        res["phase"] == "done"
        and res["fills"]
        and res["engine_build"] == rt.pinned.current()
    )
    print(
        "PASS snapshot backtest",
        res["result"]["instrument"],
        len(res["fills"]),
        "fills",
    )
    paper = json.loads((root / "tests/paper.json").read_text())
    assert paper["mode"] == "Paper" and paper["offline_build"] is True
    paper["engine_build"] = run["engine_build"]
    subprocess.run(
        [python, "-I", root / "deck/launch.py"],
        cwd=work,
        stdout=subprocess.DEVNULL,
        input=json.dumps(paper).encode(),
        env={"FORK": os.environ["FORK"], "HOME": work, "PATH": "/usr/bin:/bin"},
        check=True,
        timeout=120,
    )
    assert json.loads((Path(work) / "status.json").read_text())["phase"] == "built"
    print("PASS snapshot Paper build without credentials or fork checkout")
    results = asyncio.run(training(api))
    release = root / "RELEASE"
    report = dict(
        arch=platform.machine(),
        worker="qemu-cortex-a72" if args.emulate_arm64 else "native",
        python=platform.python_version(),
        release=release.read_text().strip() if release.is_file() else None,
        engine=rt.pinned.current(),
        backtest_fills=len(res["fills"]),
        paper="built",
        training=results,
    )
    print(json.dumps(results))
    if args.report:
        with args.report.open("x") as stream:
            json.dump(report, stream, indent=2)
            stream.write("\n")
