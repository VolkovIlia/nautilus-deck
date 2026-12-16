"""Validate hourly equity bars before handing them to the isolated native engine."""

import asyncio
import csv
import json
import os
import re
import stat
import sys
import tempfile
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

VENUES = {
    "MOEX": ("Europe/Moscow", "RUB"),
    "XNAS": ("America/New_York", "USD"),
    "XNYS": ("America/New_York", "USD"),
}
FIELDS = ("time", "open", "high", "low", "close", "volume", "step", "lot")


class CsvReader:
    def __init__(self, env, token, *, venue):
        if env != "public" or token:
            raise ValueError()
        self.venue = venue

    async def accounts(self):
        return []

    async def history(self, symbol, start, end):
        if not re.fullmatch("[A-Z0-9]{1,12}", symbol):
            raise ValueError()
        root = Path(os.environ["DECK_CSV_DIR"])
        path = root / f"{symbol}.{self.venue}.csv"
        zone, currency = VENUES[self.venue]

        def records():
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "r", encoding="utf-8-sig", newline="") as stream:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_size > 32 * 1024 * 1024:
                    raise ValueError()
                rows = csv.reader(stream, strict=True)
                if tuple(next(rows)) != FIELDS:
                    raise ValueError()
                for values in rows:
                    row = dict(zip(FIELDS, values, strict=True))
                    day = instant(row["time"]).astimezone(ZoneInfo(zone)).date()
                    if start <= day <= end:
                        yield row
                after = os.fstat(fd)
                if (
                    info.st_mtime_ns != after.st_mtime_ns
                    or info.st_size != after.st_size
                ):
                    raise ValueError()

        return dict(symbol=symbol, venue=self.venue, currency=currency, bars=records())


def instant(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"\d{4}-\d\d-\d\dT\d\d:\d\d:00(?:Z|[+-]\d\d:\d\d)", value
    ):
        raise ValueError()
    return datetime.fromisoformat(value)


def price(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9]{1,9}(?:\.[0-9]{1,9})?", value
    ):
        raise ValueError()
    result = Decimal(value)
    if result <= 0:
        raise ValueError()
    return result


def integer(value, maximum):
    if not re.fullmatch(r"[0-9]{1,15}", str(value)) or int(value) > maximum:
        raise ValueError()
    return int(value)


def normalize(payload, venue, symbol, start, end):
    zone, currency = VENUES[venue]
    if (payload["symbol"], payload["venue"], payload["currency"]) != (
        symbol,
        venue,
        currency,
    ):
        raise ValueError()
    rows = []
    for row in payload["bars"]:
        if len(rows) >= 9000:
            raise ValueError()
        stamp = instant(row["time"])
        ts = int(stamp.timestamp()) * 10**9
        if (
            not (start <= stamp.astimezone(ZoneInfo(zone)).date() <= end)
            or ts <= 0
            or (rows and ts - rows[-1][0] < 3600 * 10**9)
        ):
            raise ValueError()
        tick = price(row["step"])
        size = integer(row["lot"], 10**7)
        if not rows:
            step, lot = tick, size
        if not size or step != tick or lot != size:
            raise ValueError()
        prices = [price(row[k]) for k in FIELDS[1:5]]
        op, hi, lo, close = prices
        if any(p % step for p in prices) or not (lo <= op <= hi and lo <= close <= hi):
            raise ValueError()
        rows.append(
            [
                ts,
                *(format(p.quantize(step), "f") for p in prices),
                integer(row["volume"], 10**12),
            ]
        )
    if not rows:
        raise ValueError()
    return dict(step=format(step, "f"), lot=lot, rows=rows)


async def prepare(job):
    from deck.adapters import adapter, client

    key = job["adapter"]
    provider = adapter(key)
    if (
        job["mode"] != "Data"
        or job["source"] != key
        or provider.venue != job["venue"]
        or key in ("tbank", "moex")
        or "Data" not in provider.capabilities
    ):
        raise ValueError()
    reader = client(key, job["environment"], job.pop("token"))
    args = (
        job["strategy"]["symbol"],
        date.fromisoformat(job["start"]),
        date.fromisoformat(job["end"]),
    )
    payload = await asyncio.wait_for(reader.history(*args), timeout=120)
    job["history"] = normalize(payload, provider.venue, *args)


def handoff(engine, launcher):
    # Keep one PID and working directory so cancellation also covers the fetch.
    job = json.load(sys.stdin)
    asyncio.run(prepare(job))
    with tempfile.TemporaryFile(dir=".") as stream:
        stream.write(json.dumps(job).encode())
        stream.seek(0)
        os.dup2(stream.fileno(), 0, inheritable=True)
        env = {
            k: v
            for k, v in os.environ.items()
            if k not in ("DECK_ADAPTERS", "DECK_CSV_DIR")
        }
        os.execve(engine, [engine, "-I", str(launcher)], env)
