import asyncio

import pytest

from deck.broker import TBank
from deck.market_snapshot import normalize


def level(units, nano=0, quantity=10):
    return dict(price=dict(units=str(units), nano=nano), quantity=quantity)


def test_depth_sorted_without_rounding_or_lost_quantity():
    book = dict(
        bids=[level(300), level(300, 1000, "9007199254740993")],
        asks=[level(301), level(300, 1001)],
    )
    out = normalize(dict(book=book, candles=[]), "SBER")["book"]
    assert out["spread"] == "0.000000001"
    assert out["bids"][0]["decimal"] == "300.000001"
    assert out["bids"][0]["quantity"] == "9007199254740993"
    assert out["asks"][0]["decimal"] == "300.000001001"
    for other in ({"bids": [level(302)]}, {"isConsistent": False}):
        bad = normalize(dict(book=book | other, candles=[]), "SBER")["book"]
        assert not bad["consistent"] and bad["spread"] is None
    single = normalize(dict(book=dict(asks=[level(310)]), candles=[]), "SBER")["book"]
    assert single["consistent"] and single["spread"] is None


def test_candles_and_depth_validation():
    bar = dict(
        time="2026-07-14T10:00:00+03:00",
        open=level(1)["price"],
        close=level(1, 1000)["price"],
        high=level(2)["price"],
        low=level(1)["price"],
    )
    assert normalize(dict(candles=[bar]), "SBER")["precision"] == 6
    for changes in [
        dict(symbol="GAZP"),
        dict(candles=[bar, bar | dict(time="2026-07-14T07:00:00Z")]),
        dict(candles=[bar | dict(time="2026-07-14T11:00:00")]),
        dict(candles=[bar | dict(low=level(2)["price"])]),
        dict(book=dict(bids=[level(1), level(1)])),
        dict(book=dict(asks=[level(10, quantity=-1)])),
        dict(book=dict(asks=[level(0)])),
    ]:
        with pytest.raises(ValueError):
            normalize(dict(candles=[bar]) | changes, "SBER")


def test_tbank_book_must_match_instrument(monkeypatch):
    async def call(path, **body):
        if path.endswith("ShareBy"):
            return dict(instrument=dict(ticker="SBER", uid="expected"))
        assert path.endswith("GetOrderBook")
        return dict(instrumentUid="wrong")

    bank = TBank("sandbox", "fixture")
    monkeypatch.setattr(bank, "call", call)
    with pytest.raises(ValueError, match="Book mismatch"):
        asyncio.run(bank.market("SBER"))


@pytest.mark.parametrize("key", ["orderbookTs", "orderBookTs"])
def test_source_timestamp_and_locked_book(key):
    book = {
        key: "2025-02-03T07:00:00.500Z",
        "bids": [level(1, 1)],
        "asks": [level(1, 1)],
    }
    result = normalize(dict(book=book, candles=[]), "SBER")
    assert result["precision"] == 9
    assert result["book"]["event"] == 1738566000.5
    assert not result["book"]["consistent"]
    book[key] = "2099-12-01T10:00:00Z"
    with pytest.raises(ValueError):
        normalize(dict(book=book, candles=[]), "SBER")
