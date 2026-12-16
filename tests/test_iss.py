import asyncio

import httpx
import pytest
from fastapi import HTTPException

from deck.iss import MoexISS


def test_http_reference(monkeypatch):
    header = ["LOTSIZE", "MINSTEP", "DECIMALS", "SECID", "BOARDID", "CURRENCYID"]
    row = [10, 0.01, 2, "SBER", "TQBR", "SUR"]
    payload = dict(columns=header, data=[row])

    def respond(request):
        assert request.url.host == "iss.moex.com"
        assert request.url.path.endswith("/TQBR/securities/SBER.json")
        assert request.url.params["iss.only"] == "securities"
        assert "authorization" not in request.headers
        return httpx.Response(200, json=dict(securities=payload))

    http = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: http(transport=httpx.MockTransport(respond), **kw),
    )
    reader = MoexISS("public", "")
    assert asyncio.run(reader.share("SBER")) == dict(
        symbol="SBER", precision=2, step="0.01", lot=10
    )
    for i, bad in enumerate([10.1, 0.001, 1, "GAZP", "OTHER", "USD"]):
        payload["data"] = [row[:i] + [bad] + row[i + 1 :]]
        with pytest.raises(HTTPException) as e:
            asyncio.run(reader.share("SBER"))
        assert e.value.status_code == 502
    payload["columns"] = ["SECID"] * len(header)
    with pytest.raises(HTTPException):
        asyncio.run(reader.share("SBER"))


def test_invalid_ohlc():
    row = dict(begin="2025-08-25 10:00:00", open=300.1, high=301, low=299, close=300.75)
    reader = MoexISS("public", "")

    async def sample(*args, **kwargs):
        return rows

    reader.table = sample
    for rows in (
        [row, row],
        [row | dict(high=290)],
        [row | dict(low=-1)],
        [row | dict(close="NaN")],
    ):
        with pytest.raises(HTTPException):
            asyncio.run(reader.market("SBER"))
