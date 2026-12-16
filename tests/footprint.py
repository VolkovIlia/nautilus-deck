"""Measure a fixed legacy snapshot with 200 closed nodes in a temporary state directory."""

import json
import os
import resource
import statistics
import sys
import tempfile
import time
import uuid
from pathlib import Path


def seed(state, count):
    records = []
    for i in range(count):
        uid = str(uuid.uuid4())
        records.append(
            dict(
                id=uid,
                at=i,
                strategy=dict(id="0", version=1, name="Example", symbol="SBER"),
                mode="Training",
                pid=0,
                connection="",
                account="",
            )
        )
        directory = state / uid
        directory.mkdir()
        (directory / "status.json").write_text(
            json.dumps(
                dict(
                    phase="stopped",
                    orders=[],
                    fills=[],
                    candles=[
                        [i, "300.00", "300.05", "299.85", "300.02"] for i in range(180)
                    ],
                    order_log=[
                        dict(
                            id=str(i),
                            closed=True,
                            events=[
                                dict(kind="OrderInitialized", ns="1700000000000000000")
                            ]
                            * 5,
                        )
                        for i in range(12)
                    ],
                )
            )
        )
    return records


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as home:
        os.environ.update(
            DECK_HOME=home,
            DECK_DEMO="0",
            DECK_ORIGIN="https://test.invalid",
            DECK_ADAPTERS="",
        )
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from deck import api
        from deck.store import put

        records = seed(Path(home), 200)
        put("runs", records)
        start = time.perf_counter()
        if hasattr(api.rt, "migrate"):
            api.rt.migrate()
        migrate_ms = (time.perf_counter() - start) * 1000
        durations = []
        for _ in range(11):
            start = time.perf_counter()
            blob = json.dumps(
                api.snapshot(), separators=(",", ":"), ensure_ascii=False
            ).encode()
            durations.append(1000 * (time.perf_counter() - start))
        print(
            json.dumps(
                dict(
                    records=len(records),
                    json_bytes=len(blob),
                    migration_ms=round(migrate_ms, 2),
                    first_ms=round(durations[0], 2),
                    median_ms=round(statistics.median(durations[1:]), 2),
                    peak_mib=round(
                        resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1
                    ),
                )
            )
        )
        assert len(blob) < 65536
        assert len(json.loads(blob)["run_page"]) == 25
        assert len(api.rt.lookup(records[-1]["id"], True)["candles"]) == 180
