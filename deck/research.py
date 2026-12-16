"""Small comparison records derived from immutable, completed backtests."""

import hashlib
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo


def input_evidence(rows, start_ns, end_ns):
    """Fingerprint the queried bar sequence, including the final fold's warm-up."""
    digest = hashlib.sha256()
    count = 0
    for b in rows:
        if start_ns <= b.ts_init <= end_ns:
            digest.update(
                (
                    "|".join(
                        map(
                            str,
                            (
                                b.ts_event,
                                b.ts_init,
                                b.open,
                                b.high,
                                b.low,
                                b.close,
                                b.volume,
                            ),
                        )
                    )
                    + "\n"
                ).encode()
            )
            count += 1
    return dict(sha256=digest.hexdigest(), bars=count)


def commission(run, currency):
    fills = run.get("fills")
    if not isinstance(fills, list) or len(fills) >= 5000:
        return None
    if not fills and run["result"].get("closed_positions") != 0:
        return None
    total = Decimal(0)
    for fill in fills:
        amount, _, unit = (fill.get("fee") or "").partition(" ")
        if unit != currency or not Decimal(amount).is_finite():
            return None
        total += Decimal(amount)
    return format(total, "f")


def report(run):
    result = run["result"]
    strategy = run["strategy"]
    currency = result.get("currency", "RUB")
    venue = run.get("venue", "MOEX")
    tz = ZoneInfo("Europe/Moscow" if venue == "MOEX" else "America/New_York")
    window = (
        result.get("window")
        or (run.get("selection") or {}).get("test")
        or [run["start"], run["end"]]
    )
    net = Decimal(result.get("net_pnl", result.get("net_pnl_rub")))
    final = Decimal(result.get("final_cash", result.get("final_cash_rub")))
    initial = final - net
    if not initial.is_finite() or initial <= 0 or len(window) != 2 or not run["curve"]:
        raise ValueError("Invalid backtest")
    daily = {}
    last = None
    for ts, value, _ in run["curve"]:
        if last is not None and ts < last:
            raise ValueError("Invalid equity timestamps")
        last = ts
        day = datetime.fromtimestamp(ts, tz).date().isoformat()
        equity = Decimal(value)
        if not equity.is_finite() or not window[0] <= day <= window[1]:
            raise ValueError("Invalid equity point")
        daily[day] = equity
    if equity != final or len(daily) > 367:
        raise ValueError("Incomplete equity series")
    points = [
        dict(time=day, value=round(float((v / initial - 1) * 100), 6))
        for day, v in daily.items()
    ]
    return dict(
        id=run["id"],
        name=strategy["name"],
        version=strategy["version"],
        symbol=strategy["symbol"],
        venue=venue,
        engine=run["engine"],
        signal=result.get("signal", strategy["signal"]),
        fast=result["fast"],
        slow=result["slow"],
        ticks=strategy["ticks"],
        allocation=strategy.get("allocation", 80),
        plugin=strategy.get("plugin"),
        code=run.get("code"),
        data=run.get("data") or "",
        evidence=run.get("evidence"),
        window=window,
        training=(run.get("selection") or {}).get("training"),
        gaps=run.get("gaps"),
        currency=currency,
        initial=format(initial, "f"),
        net=format(net, "f"),
        return_pct=points[-1]["value"],
        daily=points,
        fee=result["fee"],
        commission=commission(run, currency),
        drawdown=result["max_drawdown"],
        orders=result["orders"],
        positions=result.get("closed_positions"),
        sharpe=result.get("sharpe"),
        hold=result.get("hold_pct"),
    )
