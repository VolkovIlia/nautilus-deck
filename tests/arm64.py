"""Offline Cortex-A72 runtime checks, invoked by deploy/check-arm64.sh."""

import io
import json
import os
import platform
import re
import runpy
import secrets
import sys
import time
import uuid
from pathlib import Path

root = Path(__file__).resolve().parents[1]
if not __debug__ or platform.machine() != "aarch64" or sys.version_info[:2] != (3, 14):
    raise SystemExit("Expected ARM64 CPython 3.14 without -O")
packages = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(root), str(packages)]


async def panel():
    import httpx
    import psycopg
    import pyotp
    from argon2 import PasswordHasher
    from cryptography.fernet import Fernet

    from deck import api
    from deck.store import key, put, seal

    assert psycopg.pq.__impl__ == "binary"
    print("PASS ARM64 libpq", psycopg.pq.version(), flush=True)
    key.write_bytes(Fernet.generate_key())
    password = secrets.token_urlsafe(24)
    seed = pyotp.random_base32()
    put(
        "owner",
        dict(password=PasswordHasher().hash(password), seed=seal(seed), codes=[]),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=api.app),
        base_url=api.origin,
        headers={"origin": api.origin, api.protocol_header: api.protocol},
    ) as client:
        index = (await client.get("/")).raise_for_status()
        assets = re.findall(r'(?:src|href)="(/assets/[^"]+)"', index.text)
        for suffix in (".js", ".css"):
            [path] = [asset for asset in assets if asset.endswith(suffix)]
            content = (await client.get(path)).raise_for_status()
            assert (
                content.content and "text/html" not in content.headers["content-type"]
            )
        print("PASS ARM64 dashboard HTML, JS and CSS", flush=True)
        assert (await client.get("/api/v1/state")).status_code == 401
        # A first Argon2 verification under emulation may cross a TOTP boundary.
        for _ in range(2):
            stamp = int(time.time())
            login = await client.post(
                "/api/v1/login",
                json=dict(password=password, code=pyotp.TOTP(seed).at(stamp)),
            )
            if login.is_success or int(time.time()) // 30 == stamp // 30:
                break
        login.raise_for_status()
        state = (await client.get("/api/v1/state")).raise_for_status().json()
        assert not state["demo"] and not state["live"] and not state["keys"]
        config = dict(
            state["strategies"][0],
            id="",
            name="ARM64 EMA",
            symbol="SBER",
            signal="trend",
            fast=8,
            slow=32,
            ticks=0,
        )
        saved = await client.post(
            "/api/v1/command",
            json=dict(id=str(uuid.uuid4()), op="strategy", config=config),
        )
        uid = saved.raise_for_status().json()["id"]
        state = (await client.get("/api/v1/state")).raise_for_status().json()
        strategy = next(s for s in state["strategies"] if s["id"] == uid)
        assert strategy["name"] == config["name"] and strategy["version"] == 1
        (await client.post("/api/v1/logout")).raise_for_status()
        assert (await client.get("/api/v1/state")).status_code == 401
        Path("strategy.json").write_text(json.dumps(strategy))
        print("PASS ARM64 owner TOTP, save strategy, SQLite readback, logout")


def worker(test):
    candidate = packages / "candidate"
    standard = test == "backtest"
    home = root if standard else candidate
    if not standard:
        sys.path.insert(0, str(candidate / ".engine/python"))
    from nautilus_trader import _libnautilus

    expected = (
        packages / "nautilus_trader" if standard else candidate / ".engine/python"
    )
    assert Path(_libnautilus.__file__).resolve().is_relative_to(expected)
    if not standard:
        from nautilus_trader.adapters.russian import (
            TBankProductionExecutionClientConfig,
            TBankSandboxExecutionClientConfig,
        )
        from nautilus_trader.infrastructure import PostgresCacheConfig

        assert PostgresCacheConfig
        for cls in (
            TBankProductionExecutionClientConfig,
            TBankSandboxExecutionClientConfig,
        ):
            assert hasattr(cls, "retained_execution_facts")
        print(
            "PASS ARM64 T-Bank Sandbox, Production and PostgreSQL imports", flush=True
        )

    if test == "paper":
        job = json.loads((root / "tests/paper.json").read_text())
        assert job["mode"] == "Paper" and job["offline_build"] is True
    else:
        job = json.loads((root / "tests/sample.json").read_text())
        job.update(strategy=json.loads(Path("strategy.json").read_text()))
        assert job["mode"] == "Backtest"
    job["engine"] = "standard" if standard else "russian"
    # Each worker gets an empty directory, so an earlier status cannot pass the test.
    Path(test).mkdir()
    os.chdir(test)
    sys.stdin = io.StringIO(json.dumps(job))
    runpy.run_path(str(home / "deck/launch.py"), run_name="__main__")
    status = json.loads(Path("status.json").read_text())
    if test == "paper":
        assert status["phase"] == "built" and not Path("control").exists()
        print("PASS ARM64 T-Bank Paper node built offline")
        return
    assert (
        status["phase"] == "done" and status["result"]["instrument"] == "SBER-TQBR.MOEX"
    )
    assert len(status["fills"]) == 8
    print("PASS ARM64", job["engine"], "NautilusTrader SBER backtest, 8 fills")


if __name__ == "__main__":
    if Path.cwd().resolve() != packages / "run":
        raise SystemExit("Use deploy/check-arm64.sh with an isolated work directory")
    if sys.argv[2] == "panel" and any(Path.cwd().iterdir()):
        raise SystemExit("Expected an empty workspace")
    for name in list(os.environ):
        if name.startswith("DECK_"):
            del os.environ[name]
    os.environ.update(
        DECK_HOME=str(Path.cwd() / "data"),
        DECK_KEY=str(Path.cwd() / "test.key"),
        DECK_ORIGIN="https://deck.test",
        DECK_LIVE="0",
        FORK=str(Path.cwd() / "absent"),
    )
    if sys.argv[2] == "panel":
        import uvloop

        uvloop.run(panel())
    elif sys.argv[2] in ("backtest", "russian", "paper"):
        worker(sys.argv[2])
    else:
        raise SystemExit("Unsupported test")
