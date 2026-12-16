from types import SimpleNamespace

import pytest

from deck import adapters
from deck.paper_protocol import HOUR, SECOND, history, quote, reference

ref = dict(
    symbol="SBER", venue="MOEX", board="TQBR", currency="RUB", lot=10, step="0.05"
)
tick = dict(
    symbol="SBER", ns=HOUR, bid="300.00", ask="300.05", bid_size=10, ask_size=20
)
bar = dict(
    symbol="SBER",
    ns=HOUR,
    open="301.00",
    high="301.00",
    low="300.00",
    close="300.05",
    volume=10000,
)


@pytest.mark.parametrize(
    "change",
    [
        dict(symbol="LKOH"),
        dict(bid="300.01"),
        dict(bid="300.10"),
        dict(ask="NaN"),
        dict(bid_size=0),
        dict(ask_size=True),
        dict(ns=HOUR + 1),
        dict(ns=HOUR - 16 * SECOND),
        dict(ns=str(HOUR)),
    ],
)
def test_bad_quote(change):
    with pytest.raises(ValueError):
        quote(tick | change, ref, HOUR, 0)


def test_closed_bars():
    rows = history([bar], ref, 0, HOUR, HOUR)
    assert rows[0][0] == HOUR and rows[0][-1] == 10000
    for bad in (
        [bar, bar],
        [bar | dict(ns=HOUR - 1)],
        [bar | dict(close="300.06")],
        [bar | dict(low="301.00")],
        [bar | dict(ns=2 * HOUR)],
        [bar | dict(symbol="GAZP")],
    ):
        with pytest.raises(ValueError):
            history(bad, ref, 0, 2 * HOUR, HOUR)
    with pytest.raises(ValueError):
        history([bar], ref, HOUR + 1, 2 * HOUR, 2 * HOUR)


def test_ref_and_replay():
    assert reference(ref, "SBER")["lot"] == 10
    for bad in (
        dict(currency="USD"),
        dict(board="TQTF"),
        dict(lot=0),
        dict(venue="XNAS"),
        dict(step="-1"),
    ):
        with pytest.raises(ValueError):
            reference(ref | bad, "SBER")
    assert quote(tick, ref, HOUR, 0)[0] == HOUR
    with pytest.raises(ValueError):
        quote(tick, ref, HOUR, HOUR)


def test_installed_paper_sources(monkeypatch):
    spec = adapters.Adapter(
        "Other",
        adapters.LocalFeed,
        ("public",),
        ("Paper", "Shadow"),
        paper_socket="/tmp/test-feed.sock",
    )
    monkeypatch.setattr(
        adapters, "entry_points", lambda **kw: [SimpleNamespace(load=lambda: spec)]
    )
    assert adapters.registry("other")["other"] == spec
    from dataclasses import replace

    for override in [
        dict(venue="XNAS"),
        dict(paper_socket="relative"),
        dict(paper_socket=""),
        dict(capabilities=("Paper", "Live")),
        dict(capabilities=("Sandbox",)),
    ]:
        invalid = replace(spec, **override)
        monkeypatch.setattr(
            adapters,
            "entry_points",
            lambda **kw: [SimpleNamespace(load=lambda: invalid)],
        )
        with pytest.raises(ValueError):
            adapters.registry("other")
