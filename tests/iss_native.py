"""Write public history to a real native catalog using a deterministic transport fixture."""

import asyncio
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "deck"), str(ROOT / ".engine/python")]
from catalog_report import inspect_capture
from iss_catalog import capture_iss
from nautilus_trader.model import Bar, BarType, Price, Quantity
from nautilus_trader.persistence import ParquetDataCatalog


class Sample:
    async def history(self, security, mapping, start, end, max_pages):
        assert max_pages == 40 and start.isoformat() == "2025-08-25T00:00:00+03:00"
        assert end.isoformat() == "2025-08-27T00:00:00+03:00"
        return self

    def replay(self, assumed_delay_ns):
        kind = BarType.from_str("SBER-TQBR.MOEX-1-HOUR-LAST-EXTERNAL")
        ts = int(datetime(2025, 8, 25, 8, tzinfo=timezone.utc).timestamp() * 1e9)
        return [
            Bar(
                kind,
                *map(Price.from_str, ["300.00", "301.00", "299.00", "300.50"]),
                Quantity.from_str("980"),
                ts,
                ts + assumed_delay_ns,
            )
        ]

    def to_archive(self):
        return "fixture", b"offline mock"


job = dict(
    strategy=dict(symbol="SBER"),
    source="MOEX",
    share=dict(symbol="SBER", step="0.01", lot=10, precision=2),
    start="2025-08-25",
    end="2025-08-26",
)
with tempfile.TemporaryDirectory() as home:
    os.chdir(home)
    assert asyncio.run(capture_iss(job, Sample())) == 1
    db = ParquetDataCatalog(str(Path("data/catalog").absolute()))
    rows = db.query_bars(
        ["SBER-TQBR.MOEX-1-HOUR-LAST-EXTERNAL"], 0, 1800000000000000000
    )
    assert len(rows) == 1 and str(rows[0].close) == "300.50"
    assert (
        json.loads(Path("data/universe.json").read_text())["instruments"][0][
            "iss_reference"
        ]
        == job["share"]
    )
    summary = inspect_capture(db, rows[0].bar_type.instrument_id, rows[0].bar_type, 1)
    assert summary["currency"] == "RUB" and summary["lot_size"] == "10"
    print("PASS native MOEX catalog and hourly bar round trip")
