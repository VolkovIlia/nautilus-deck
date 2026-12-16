import json

import pytest

from deck import replay


def line(i, padding=0):
    return (
        json.dumps(
            dict(
                time=i,
                message="Evaluation",
                evaluation=dict(
                    reason="submitted" if i % 1000 == 0 else "holding",
                    notes="Ж" * padding,
                ),
            ),
            ensure_ascii=False,
        )
        + "\n"
    ).encode()


def test_large_history_stays_stable_during_append(tmp_path):
    p = tmp_path / "history.jsonl"
    p.write_bytes(b"".join(line(i, 400) for i in range(6001)))
    assert p.stat().st_size > 4_000_000
    for kind in ("orders", "skip", "all", "events"):
        first = replay.page(p, kind)
        data = first
        times = []
        while True:
            assert len(data["records"]) <= 200
            assert data["damaged"] == 0
            assert data["end"] - data["before"] <= replay.SCAN
            times.extend(record["time"] for record in reversed(data["records"]))
            if not data["before"]:
                break
            assert data["before"] < data["end"]
            data = replay.page(p, kind, data["before"], data["generation"])
        assert times == [
            i
            for i in range(6000, -1, -1)
            if kind in ("all", "events") or (i % 1000 == 0) == (kind == "orders")
        ]
    with p.open("ab") as f:
        f.write(line(6001))
    assert replay.page(p, "events", first["end"], first["generation"]) == first
    assert replay.page(p, "events")["records"][-1]["time"] == 6001


def test_partial_writes_and_broken_records(tmp_path):
    p = tmp_path / "history.jsonl"
    p.write_bytes(line(0) + b"broken\n" + line(1)[:-1])
    data = replay.page(p, "events")
    assert data["damaged"] == 1 and len(data["records"]) == 1
    assert data["end"] == len(line(0)) + 7
    with p.open("ab") as f:
        f.write(b"\n")
    assert replay.page(p, "events")["records"][-1]["time"] == 1
    with pytest.raises(ValueError):
        replay.page(p, "events", p.stat().st_size + 1)


def test_invalid_numbers_do_not_break_response(tmp_path):
    p = tmp_path / "history.jsonl"
    p.write_bytes(
        b'{"time":1e999}\n{"time":1,"value":NaN}\n{"time":9999999999999999}\n' + line(5)
    )
    data = replay.page(p, "events")
    assert data["damaged"] == 3
    assert data["records"][0]["time"] == 5


def test_scan_boundary(tmp_path, monkeypatch):
    p = tmp_path / "history.jsonl"
    p.write_bytes(line(1) + line(2))
    monkeypatch.setattr(replay, "SCAN", len(line(2)))
    page = replay.page(p, "all")
    assert page["before"] == len(line(1))
    assert replay.page(p, "all", page["before"])["records"][0]["time"] == 1
