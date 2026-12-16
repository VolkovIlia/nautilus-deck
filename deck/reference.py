"""Populate a first-run TQBR reference from the broker response."""

import hashlib
import json
import time
from decimal import Decimal

from .broker import amount
from .runtime_errors import check


def provision(directory, share, symbol):
    paths = [directory / name for name in ("manifest.json", "terms.json")]
    check(
        not any(p.exists() for p in paths) and not (directory / "initialized").exists(),
        "Проверьте исходные документы профиля",
    )
    check(
        share["ticker"] == symbol
        and share["classCode"] == "TQBR"
        and share["currency"].lower() == "rub",
        "Нужна акция TQBR в RUB",
    )
    tick = Decimal(amount(share["minPriceIncrement"])).normalize()
    check(tick > 0 and share["lot"] > 0, "Неверный шаг цены или лот")
    instrument = symbol + "-TQBR.MOEX"
    payload = json.dumps(share, sort_keys=True, separators=(",", ":")).encode()
    stamp = time.time_ns()
    manifest = dict(
        mapping=dict(
            instrument=instrument,
            uid=share["uid"],
            lot_size=share["lot"],
            price_precision=max(0, -tick.as_tuple().exponent),
            size_precision=0,
        ),
        family="share",
        ticker=symbol,
        class_code="TQBR",
        position_uid=share["positionUid"],
        exchange=share["exchange"],
    )
    terms = dict(
        id="reference-" + instrument,
        instrument=instrument,
        effective_from=stamp,
        available_at=stamp,
        source_sha256=hashlib.sha256(payload).hexdigest(),
        money=dict(
            currency="RUB",
            lot_size=str(share["lot"]),
            quantity_increment="1",
            price_increment=format(tick, "f"),
            quotation="CurrencyPerUnit",
            margin={},
        ),
    )
    with (directory / "reference.json").open("xb") as f:
        f.write(payload)
    for p, value in zip(paths, [manifest, [terms]]):
        with p.open("x") as out:
            json.dump(value, out)
