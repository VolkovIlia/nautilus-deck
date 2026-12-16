"""Write native MOEX history using the public TQBR reference instead of broker IDs."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from nautilus_trader.adapters.russian import (
    MoexHistoryClient,
    MoexSecurity,
    RussianBarMapping,
)
from nautilus_trader.model import (
    BarType,
    Currency,
    Equity,
    InstrumentId,
    Price,
    Quantity,
    Symbol,
)
from nautilus_trader.persistence import ParquetDataCatalog


async def capture_iss(job, client=None):
    ref = job["share"]
    ticker = job["strategy"]["symbol"]
    if ref["symbol"] != ticker or job["source"] != "MOEX" or job.get("token"):
        raise ValueError("Invalid public reference")
    iid = InstrumentId.from_str(f"{ticker}-TQBR.MOEX")
    tick = Price.from_str(ref["step"])
    equity = Equity(
        iid,
        Symbol(ticker),
        Currency.from_str("RUB"),
        ref["precision"],
        tick,
        0,
        0,
        lot_size=Quantity.from_str(str(ref["lot"])),
    )
    msk = timezone(timedelta(hours=3))
    start = datetime.fromisoformat(job["start"]).replace(tzinfo=msk)
    end = datetime.fromisoformat(job["end"]).replace(tzinfo=msk) + timedelta(days=1)
    if end > datetime.now(msk):
        raise ValueError("Use completed trading days")
    kind = BarType.from_str(f"{iid}-1-HOUR-LAST-EXTERNAL")
    source = client or MoexHistoryClient(timeout_secs=20)
    history = await source.history(
        MoexSecurity("stock", "shares", "TQBR", ticker),
        RussianBarMapping(kind, ref["precision"], 0, "1"),
        start,
        end,
        max_pages=40,
    )
    bars = history.replay(assumed_delay_ns=10**9)
    if not bars:
        raise ValueError("Empty history")
    previous = 0
    for bar in bars:
        if (
            bar.bar_type != kind
            or bar.ts_event <= previous
            or any(
                price.as_decimal() % tick.as_decimal()
                for price in (bar.open, bar.high, bar.low, bar.close)
            )
        ):
            raise ValueError("Inconsistent historical data")
        previous = bar.ts_event
    out = Path("data")
    out.mkdir(mode=0o700)
    digest, archive = history.to_archive()
    (out / f"{digest}.isshist").write_bytes(archive)
    (out / "catalog").mkdir(mode=0o700)
    db = ParquetDataCatalog(str((out / "catalog").absolute()))
    db.write_instruments([equity])
    db.write_bars(bars)
    metadata = dict(
        source="moex_iss",
        archive_sha256=digest,
        assumed_delay_ns=10**9,
        ticker=ticker,
        instrument_id=str(iid),
        iss_reference=ref,
        count=len(bars),
        first=bars[0].ts_init,
        last=bars[-1].ts_init,
    )
    (out / "universe.json").write_text(
        json.dumps(
            dict(
                start=start.isoformat(),
                end=end.isoformat(),
                instruments=[metadata],
                failures={},
            )
        )
    )
    return len(bars)
