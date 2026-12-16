"""Offline checks for a trusted MOEX installation. Never import deck.store or start nodes."""

from importlib import import_module
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]


def configuration():
    origin = os.environ["DECK_ORIGIN"]
    url = urlsplit(origin)
    host = url.hostname or ""
    if (
        url.scheme != "https"
        or len(host) > 253
        or not all(
            re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
            for label in host.split(".")
        )
        or host == "deck.example.org"
        or origin != "https://" + host + (f":{url.port}" if url.port else "")
        or url.port == 443
        or os.environ.get("DECK_LIVE", "0") != "0"
    ):
        raise ValueError


def owner():
    from argon2 import extract_parameters
    from cryptography.fernet import Fernet
    from pyotp import TOTP

    home = Path(os.environ["DECK_HOME"])
    key = Path(os.environ["DECK_KEY"])
    database = home / "deck.db"
    if (
        not home.is_absolute()
        or not key.is_absolute()
        or key.resolve().is_relative_to(home.resolve())
        or (home / ".deck-recovery").exists()
        or any(p.stat().st_mode & 0o077 for p in (home, database, key))
        or not os.access(database, os.W_OK)
    ):
        raise ValueError
    with tempfile.TemporaryFile(dir=home) as probe:
        probe.write(b"deck")
        probe.flush()
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
        raw = db.execute("SELECT v FROM kv WHERE k='owner'").fetchone()[0]
    entry = json.loads(raw)
    extract_parameters(entry["password"])
    seed = Fernet(key.read_bytes().strip()).decrypt(entry["seed"]).decode()
    TOTP(seed).at(0)


def web():
    for module in (
        "argon2",
        "cryptography.fernet",
        "fastapi",
        "httpx",
        "psycopg",
        "pyotp",
        "qrcode",
        "uvicorn",
        "uvloop",
    ):
        import_module(module)

    if not os.access(ROOT / "deploy/start.sh", os.X_OK):
        raise ValueError
    for name in ("deck/api.py", "deck/worker.py", "web/dist/index.html"):
        if not (ROOT / name).read_bytes():
            raise ValueError
    if (ROOT / "RELEASE").exists():
        subprocess.run(
            ["sha256sum", "--quiet", "-c", "WEB-SHA256SUMS"],
            cwd=ROOT,
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


def engine():
    sys.path.insert(0, str(ROOT))
    from deck.engine import SQL, interpreter, pinned

    fork = Path(
        os.environ.get("FORK", ROOT.parent / "nautilus_trader-moex-tbank")
    ).resolve()
    identity = pinned.current()
    if identity["status"] not in ("external", "verified"):
        raise ValueError
    snapshot = identity["status"] == "verified"
    root = ROOT / ".engine" if snapshot else fork
    executable = interpreter(fork, pinned, sys.executable)
    if not all(os.access(root / "schema/sql" / name, os.R_OK) for name in SQL):
        raise ValueError
    subprocess.run(
        [
            str(executable),
            "-IB",
            "-c",
            """
import sys
from pathlib import Path
root = Path(sys.argv[1])
if sys.argv[2] == 'verified':
    sys.path.insert(0, str(root / 'python'))
    from nautilus_trader import _libnautilus
    if not Path(_libnautilus.__file__).resolve().is_relative_to(root):
        raise ValueError
sys.path.insert(0, str(root / 'examples/live/russian'))
import weekly_backtest, weekly_catalog, weekly_live, weekly_strategy
from nautilus_trader.adapters.russian import TBankProductionExecutionClientConfig, TBankSandboxExecutionClientConfig
from nautilus_trader.infrastructure import PostgresCacheConfig
from nautilus_trader.live import LiveNode, LiveRiskEngineConfig
""",
            str(root),
            identity["status"],
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=45,
        check=True,
    )


def main():
    checks = [
        ("DECK_ORIGIN (canonical HTTPS) and DECK_LIVE=0", configuration),
        ("DECK_HOME, private deck.db, DECK_KEY and owner TOTP", owner),
        ("Python dependencies, deploy/start.sh and web assets", web),
        ("Nautilus MOEX, T-Bank adapters and SQL schema", engine),
    ]
    failed = False
    for label, check in checks:
        try:
            check()
        except Exception:
            # No exception text, URLs, credentials or file contents in journald.
            print("FAIL", label, flush=True)
            failed = True
        else:
            print("PASS", label, flush=True)
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
