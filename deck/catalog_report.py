"""Inspect a single-instrument capture by reading the actual native catalog."""

from research import input_evidence


def inspect_capture(data, iid, bars, expected, original=None):
    (instrument,) = data.instruments()
    rows = data.query_bars([str(bars)])
    if (
        instrument.id != iid
        or not rows
        or len(rows) != expected
        or (original is not None and original != rows)
        or any(a.ts_event >= b.ts_event for a, b in zip(rows, rows[1:]))
    ):
        raise ValueError("Catalog mismatch")
    return dict(
        result=len(rows),
        first_bar=rows[0].ts_event // 10**9,
        last_bar=rows[-1].ts_event // 10**9,
        lot_size=str(instrument.lot_size) if instrument.lot_size else None,
        price_step=str(instrument.price_increment),
        currency=str(instrument.quote_currency),
        evidence=input_evidence(rows, 0, 2**64 - 1),
        candles=[
            [b.ts_event // 10**9, str(b.open), str(b.high), str(b.low), str(b.close)]
            for b in rows[-120:]
        ],
    )
