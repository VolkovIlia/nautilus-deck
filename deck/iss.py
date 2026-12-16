"""Public historical TQBR data. No credentials or execution endpoints."""

import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

import httpx
from fastapi import HTTPException

MOSCOW = timezone(timedelta(hours=3))
BASE = "https://iss.moex.com/iss/engines/stock/markets/shares/boards/TQBR/securities/"


def quote(value):
    price = Decimal(str(value))
    if (
        not price.is_finite()
        or not 0 < price < 10**10
        or price.as_tuple().exponent < -9
    ):
        raise ValueError("invalid price")
    return {"units": str(int(price)), "nano": int((price - int(price)) * 10**9)}


class MoexISS:
    def __init__(self, env, token):
        if env != "public" or token:
            raise ValueError("Public ISS does not accept credentials")

    async def accounts(self):
        return []

    async def table(self, symbol, name, **params):
        if not re.fullmatch("[A-Z0-9]{1,12}", symbol):
            raise HTTPException(422, "Тикер")
        path = symbol + ("/candles" if name == "candles" else "") + ".json"
        try:
            async with httpx.AsyncClient(timeout=12) as client:
                response = await client.get(
                    BASE + path, params={"iss.meta": "off", "iss.only": name, **params}
                )
                response.raise_for_status()
                table = response.json()[name]
            columns = table["columns"]
            if len(columns) != len(set(columns)):
                raise ValueError()
            return [dict(zip(columns, row, strict=True)) for row in table["data"]]
        except (httpx.HTTPError, ValueError, TypeError, KeyError):
            raise HTTPException(
                502, "MOEX ISS недоступна или вернула некорректные данные"
            ) from None

    async def share(self, symbol):
        rows = await self.table(symbol, "securities")
        try:
            (row,) = (
                r
                for r in rows
                if r["SECID"] == symbol
                and r["BOARDID"] == "TQBR"
                and r["CURRENCYID"] in ("RUB", "SUR")
            )
            lot, scale, step = (
                int(row["LOTSIZE"]),
                int(row["DECIMALS"]),
                Decimal(str(row["MINSTEP"])),
            )
            if not (
                Decimal(str(row["LOTSIZE"])) == lot
                and Decimal(str(row["DECIMALS"])) == scale
                and 0 < lot <= 10**7
                and 0 <= scale <= 9
                and step.is_finite()
                and step > 0
                and step == step.quantize(Decimal(1).scaleb(-scale))
            ):
                raise ValueError()
            return dict(
                symbol=symbol, lot=lot, step=f"{step:.{scale}f}", precision=scale
            )
        except (ValueError, KeyError, TypeError, InvalidOperation, OverflowError):
            raise HTTPException(502, "Проверьте параметры инструмента TQBR") from None

    async def market(self, symbol):
        now = datetime.now(MOSCOW)
        rows = await self.table(
            symbol,
            "candles",
            **{
                "from": str(now.date() - timedelta(days=6)),
                "till": str(now.date()),
                "interval": 60,
            },
        )
        candles = []
        try:
            for row in rows:
                t = (
                    datetime.strptime(row["begin"], "%Y-%m-%d %H:%M:%S")
                    .replace(tzinfo=MOSCOW)
                    .isoformat()
                )
                if candles and t <= candles[-1]["time"]:
                    raise ValueError()
                lo, op, close, hi = [
                    Decimal(str(row[k])) for k in ("low", "open", "close", "high")
                ]
                if not (lo <= op <= hi and lo <= close <= hi):
                    raise ValueError()
                candles.append(
                    dict(
                        time=t,
                        **{
                            field: quote(row[field])
                            for field in ("open", "high", "low", "close")
                        },
                    )
                )
        except (ValueError, KeyError, TypeError, InvalidOperation):
            raise HTTPException(
                502, "MOEX ISS недоступна или вернула некорректные данные"
            ) from None
        return dict(candles=candles, book=None)
