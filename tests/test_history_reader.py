import asyncio
from datetime import date
from types import SimpleNamespace

import pytest

from deck import adapters
from deck.history_reader import CsvReader, normalize, prepare

DAY = date(2026, 8, 3)
BAR = dict(
    time="2026-08-03T11:00:00+03:00",
    open="210",
    high="211.00",
    low="209.05",
    close="210.55",
    volume="1000",
    step="0.05",
    lot="10",
)


def payload(*bars):
    return dict(venue="MOEX", symbol="SBER", currency="RUB", bars=bars)


@pytest.mark.parametrize(
    "change",
    [
        dict(time="2026-08-03T11:00:00"),
        dict(time="2026-08-03T23:00:00Z"),
        dict(time="2026-08-03T11:01:00+03:00", open="0"),
        dict(volume="-1"),
        dict(volume=3.5),
        dict(lot=True),
        dict(lot="0"),
        dict(step="0"),
        dict(open="210.54"),
        dict(high="209.90"),
        dict(close="NaN"),
        dict(low="212"),
        dict(close="1e9999"),
        dict(close=210.55),
        dict(high="99999999999"),
    ],
)
def test_reject_invalid_hours(change):
    with pytest.raises(ValueError):
        normalize(payload(BAR | change), "MOEX", "SBER", DAY, DAY)


def test_integrity():
    later = BAR | dict(time="2026-08-03T09:00:00Z")
    data = normalize(payload(BAR, later), "MOEX", "SBER", DAY, DAY)
    assert data["rows"][0][1:] == ["210.00", "211.00", "209.05", "210.55", 1000]
    for response in [
        payload(),
        payload(BAR, BAR),
        payload(later, BAR),
        payload(BAR, later | dict(lot=1)),
        payload(BAR, later | dict(step="0.01")),
        payload(BAR) | dict(currency="USD"),
        payload(BAR) | dict(symbol="GAZP"),
    ]:
        with pytest.raises(ValueError):
            normalize(response, "MOEX", "SBER", DAY, DAY)


def test_history_extension_receives_only_reader_inputs(monkeypatch):
    class Source:
        def __init__(self, env, token):
            assert env == "sandbox" and token == "fixture-only"

        async def history(self, symbol, start, end):
            assert (symbol, start, end) == ("SBER", DAY, DAY)
            return payload(BAR | dict(other="fixture-only"))

    spec = adapters.Adapter("Other", Source, ("sandbox",), ("Data",))
    monkeypatch.setattr(
        adapters, "entry_points", lambda **kw: [SimpleNamespace(load=lambda: spec)]
    )
    monkeypatch.setitem(adapters.adapters, "other", adapters.registry("other")["other"])
    job = dict(
        adapter="other",
        source="other",
        environment="sandbox",
        mode="Data",
        venue="MOEX",
        token="fixture-only",
        start=str(DAY),
        end=str(DAY),
        strategy=dict(symbol="SBER"),
    )
    for override in [dict(mode="Live"), dict(venue="XNAS"), dict(source="MOEX")]:
        with pytest.raises(ValueError):
            asyncio.run(prepare(job | override))
    asyncio.run(prepare(job))
    assert "fixture-only" not in repr(job)
    assert len(job["history"]["rows"]) == 1


def test_csv_refuses_links(monkeypatch, tmp_path):
    monkeypatch.setenv("DECK_CSV_DIR", str(tmp_path))
    (tmp_path / "other.csv").write_text("private")
    (tmp_path / "SBER.MOEX.csv").symlink_to(tmp_path / "other.csv")
    reader = CsvReader("public", "", venue="MOEX")
    data = asyncio.run(reader.history("SBER", DAY, DAY))
    with pytest.raises(OSError):
        normalize(data, "MOEX", "SBER", DAY, DAY)
    with pytest.raises(ValueError):
        asyncio.run(reader.history("../SBER", DAY, DAY))


def test_csv_names_reserved(monkeypatch):
    monkeypatch.delenv("DECK_CSV_DIR", raising=False)
    assert "csv_moex" not in adapters.registry("")
    with pytest.raises(ValueError, match="Invalid adapter name"):
        adapters.registry("csv_moex")
