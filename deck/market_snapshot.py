"""Validate adapter data before rendering a price series or matching order levels."""

import time
from datetime import datetime
from decimal import Decimal

from .reconcile import quotation


def price(value):
    result = quotation(value)
    if result is None or not 0 < result < 10**12:
        raise ValueError("Invalid price")
    return result


def timestamp(raw):
    when = datetime.fromisoformat(raw)
    if when.utcoffset() is None or when.microsecond:
        raise ValueError("Expected whole seconds and UTC offset")
    return int(when.timestamp())


def normalize(source, symbol):
    if source.get("symbol", symbol) != symbol:
        raise ValueError("Unexpected instrument")
    candles = source["candles"]
    if not isinstance(candles, list) or len(candles) > 2048:
        raise ValueError("Invalid candle count")
    rows = []
    previous = None
    precision = 2
    for bar in candles:
        ts = timestamp(bar["time"])
        if previous is not None and ts <= previous:
            raise ValueError("Out of order")
        previous = ts
        fields = ["open", "high", "low", "close"]
        op, high, low, close = values = [price(bar[k]) for k in fields]
        if not (low <= op <= high and low <= close <= high):
            raise ValueError("Invalid range")
        precision = max(
            precision, *(-v.normalize().as_tuple().exponent for v in values)
        )
        rows.append(dict(time=bar["time"], **{k: bar[k] for k in fields}))
    book = source.get("book")
    if book is None:
        return dict(candles=rows, precision=precision, book=None)
    raw_time = book.get("orderbookTs", book.get("orderBookTs"))
    event = None
    if raw_time is not None:
        instant = datetime.fromisoformat(raw_time)
        if instant.utcoffset() is None or not 0 < instant.timestamp() <= time.time():
            raise ValueError("Invalid book timestamp")
        event = instant.timestamp()
    levels = {}
    best = {}
    for side in ("bids", "asks"):
        raw = book.get(side, [])
        if not isinstance(raw, list) or len(raw) > 100:
            raise ValueError("Invalid depth")
        prices = {}
        for row in raw:
            value = price(row["price"])
            precision = max(precision, -value.normalize().as_tuple().exponent)
            qty = str(row["quantity"])
            if (
                value in prices
                or not qty.isascii()
                or not qty.isdigit()
                or len(qty) > 20
                or int(qty) <= 0
            ):
                raise ValueError("Invalid depth level")
            prices[value] = dict(
                price=row["price"],
                decimal=format(value.normalize(), "f"),
                quantity=str(int(qty)),
            )
        ordered = sorted(prices, reverse=side == "bids")
        if ordered:
            best[side] = ordered[0]
        levels[side] = [prices[p] for p in ordered]
    spread = best.get("asks", Decimal(0)) - best.get("bids", Decimal(0))
    consistent = book.get("isConsistent", True) is True and (
        len(best) < 2 or spread > 0
    )
    return dict(
        candles=rows,
        precision=precision,
        book=dict(
            **levels,
            consistent=consistent,
            event=event,
            spread=format(spread.normalize(), "f")
            if consistent and len(best) == 2
            else None,
        ),
    )
