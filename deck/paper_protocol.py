"""Small read-only interface between a local market-data service and Deck Paper."""

import asyncio
import json
from contextlib import asynccontextmanager
from decimal import Decimal

if __package__:
    from .history_reader import integer, price
else:
    from history_reader import integer, price

SECOND = 10**9
HOUR = 3600 * SECOND


def reference(row, symbol):
    if (row["symbol"], row["venue"], row["board"], row["currency"]) != (
        symbol,
        "MOEX",
        "TQBR",
        "RUB",
    ):
        raise ValueError()
    step = price(row["step"])
    lot = integer(row["lot"], 10**7)
    if not lot:
        raise ValueError()
    return dict(symbol=symbol, step=format(step, "f"), lot=lot)


def stamp(row):
    ns = row["ns"]
    if type(ns) != int or not 0 < ns < 2**63:
        raise ValueError()
    return ns


def prices(row, ref, *fields):
    if row["symbol"] != ref["symbol"]:
        raise ValueError()
    tick = Decimal(ref["step"])
    values = [price(row[k]) for k in fields]
    if any(v % tick for v in values):
        raise ValueError()
    return [v.quantize(tick) for v in values]


def quote(row, ref, now, last):
    ns = stamp(row)
    if ns <= last or not 0 <= now - ns <= 15 * SECOND:
        raise ValueError()
    bid, ask = prices(row, ref, "bid", "ask")
    sizes = [integer(row[field], 10**12) for field in ("bid_size", "ask_size")]
    if bid > ask or not all(sizes):
        raise ValueError()
    return ns, bid, ask, *sizes


def history(rows, ref, start, end, now):
    if not isinstance(rows, list) or len(rows) > 512:
        raise ValueError()
    result = []
    for row in rows:
        ns = stamp(row)
        if (
            not start <= ns <= min(end, now)
            or ns % HOUR
            or (result and ns <= result[-1][0])
        ):
            raise ValueError()
        op, hi, lo, close = prices(row, ref, "open", "high", "low", "close")
        if not lo <= op <= hi or not lo <= close <= hi:
            raise ValueError()
        result.append((ns, op, hi, lo, close, integer(row["volume"], 10**12)))
    return result


async def receive(reader):
    raw = await reader.readline()
    if not raw.endswith(b"\n"):
        raise ConnectionError()
    obj = json.loads(raw)
    if not isinstance(obj, dict):
        raise ValueError()
    return obj


@asynccontextmanager
async def connect(path, symbol, op, **params):
    async with asyncio.timeout(5):
        reader, writer = await asyncio.open_unix_connection(
            path, limit=196608 if op == "bars" else 4096
        )
    try:
        writer.write(
            json.dumps(dict(version=1, op=op, symbol=symbol, **params)).encode() + b"\n"
        )
        await writer.drain()
        yield reader
    finally:
        writer.close()


async def describe(path, symbol):
    async with asyncio.timeout(5):
        async with connect(path, symbol, "instrument") as reader:
            return reference(await receive(reader), symbol)
