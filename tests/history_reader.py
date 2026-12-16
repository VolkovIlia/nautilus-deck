"""CSV adapter -> native Parquet -> native cash strategy, without a network."""

import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

base = Path(__file__).resolve().parents[1]
fork = Path(
    os.environ.get("FORK", base.parent / "nautilus_trader-moex-tbank")
).absolute()
standard = Path(
    os.environ.get("DECK_NAUTILUS_PYTHON", base / ".upstream/bin/python")
).absolute()
sample = json.loads((base / "tests/sample.json").read_bytes())


def fixture(root, venue, symbol):
    zone = ZoneInfo("Europe/Moscow" if venue == "MOEX" else "America/New_York")
    lines = ["time,open,high,low,close,volume,step,lot"]
    for i in range(50):
        d = datetime(2026, 7, 15, tzinfo=zone) + timedelta(days=i)
        if d.weekday() >= 5:
            continue
        for hour in range(10, 19 if venue == "MOEX" else 17):
            t = d.replace(hour=hour)
            px = Decimal(230 + (i % 6) * 3) + Decimal(hour) / 10
            lines.append(
                f"{t.isoformat()},{px},{px + 1},{px - 1},{px},100000,0.01,{10 if venue == 'MOEX' else 1}"
            )
    (root / f"{symbol}.{venue}.csv").write_text("\n".join(lines) + "\n")


def exercise(engine, venue, symbol):
    exe = standard if engine == "standard" else fork / "python/.venv/bin/python"
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        fixture(root, venue, symbol)
        key = "csv_" + venue.lower()
        job = sample | dict(
            engine=engine,
            venue=venue,
            strategy=sample["strategy"] | dict(symbol=symbol),
        )
        env = dict(
            HOME=work, PATH="/usr/bin:/bin", RAYON_NUM_THREADS="1", FORK=str(fork)
        )

        def execute(config, command, env, reject=False):
            result = subprocess.run(
                [command, "-I", base / "deck/launch.py"],
                cwd=work,
                env=env,
                input=json.dumps(config).encode(),
                capture_output=True,
                timeout=30,
            )
            status = json.loads((root / "status.json").read_text())
            if reject:
                assert result.returncode != 0 and status["phase"] == "failed"
                assert "Данные каталога изменились" in status["error"]
                return
            assert result.returncode == 0 and status["phase"] == "done", (
                status.get("error"),
                result.stderr[-1100:],
            )
            (root / "status.json").unlink()
            return status

        data = execute(
            job
            | dict(
                start="2026-07-15",
                mode="Data",
                source=key,
                adapter=key,
                environment="public",
                token="",
            ),
            sys.executable,
            env | dict(DECK_READER_ENGINE=str(exe), DECK_CSV_DIR=work),
        )
        assert data["result"] > 200
        assert (
            data["evidence"]["bars"] == data["result"] and len(data["candles"]) == 120
        )
        job["catalog_check"] = {
            k: data[k]
            for k in ("result", "lot_size", "price_step", "currency", "evidence")
        }
        report = execute(job | dict(data=str(root / "data")), exe, env)
        assert report["order_log"] and report["fills"]
        job["catalog_check"]["evidence"]["sha256"] = "0" * 64
        execute(job | dict(data=str(root / "data")), exe, env, reject=True)
        assert (
            report["result"]["currency"]
            == data["currency"]
            == ("RUB" if venue == "MOEX" else "USD")
        )
        print(
            engine,
            venue,
            data["result"],
            len(report["order_log"]),
            report["result"]["net_pnl"],
            flush=True,
        )
        return report["order_log"]


if __name__ == "__main__":
    assert exercise("standard", "MOEX", "SBER") == exercise("russian", "MOEX", "SBER")
    exercise("standard", "XNAS", "AAPL")
    exercise("standard", "XNYS", "IBM")
