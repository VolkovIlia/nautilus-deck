"""Measure JSON payload bytes for a synthetic hour, without waiting for wall time."""

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from deck.node_status import Publisher, read


class Meter(Publisher):
    header = history = changes = 0

    def replace(self, path, raw):
        super().replace(path, raw)
        if path.name == "status.json":
            self.header += len(raw)
        else:
            self.history += len(raw)
            self.changes += 1


def measure(directory):
    writer = Meter(directory)
    prior = 0
    status = dict(
        phase="running",
        cash="300000.00",
        units="0",
        events=[dict(time=i, message="Snapshot", orders=0) for i in range(60)],
        candles=[[i * 60, "300.01", "300.20", "300.00", "300.12"] for i in range(180)],
        order_log=[
            dict(
                id=f"O-{i:08}",
                closed=True,
                status="FILLED",
                origin="robot",
                events=[
                    dict(
                        kind="OrderFilled",
                        ns=str(1700000000000000000 + j),
                        qty="10",
                        price="300.01",
                    )
                    for j in range(5)
                ],
            )
            for i in range(100)
        ],
        fills=[
            dict(
                order=f"O-{i // 5:08}",
                time=i,
                qty="10",
                price="300.01",
                fee="1.50",
                side="BUY",
            )
            for i in range(500)
        ],
        orders=[],
    )
    for second in range(3600):
        status.update(updated=1700000000 + second, bid=str(300 + (second % 100) / 100))
        if second and second % 60 == 0:
            uid = f"O-{100 + second // 60:08}"
            status["order_log"] = [dict(status["order_log"][0], id=uid)] + status[
                "order_log"
            ][:-1]
            status["fills"] = (
                status["fills"][5:]
                + [dict(status["fills"][0], order=uid, time=second)] * 5
            )
        prior += len(json.dumps(status, default=str).encode())
        writer.publish(status)
        if second % 60 in (0, 59):
            assert read(directory / "status.json") == status
    total = writer.header + writer.history
    assert writer.changes == 60 and total < prior * 0.25
    return dict(
        ticks=3600,
        history_writes=writer.changes,
        prior_bytes=prior,
        header_bytes=writer.header,
        history_bytes=writer.history,
        total_bytes=total,
        reduction_percent=round(100 * (1 - total / prior), 2),
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as work:
        print(json.dumps(measure(Path(work)), indent=2))
