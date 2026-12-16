"""Lossless native order projection for the UI. Never infer fills from submissions."""

import json
from decimal import Decimal


def decision_record(raw, manual):
    """Only restore the decision fields emitted at submission, never arbitrary cache data."""
    if not isinstance(raw, dict):
        return None
    kinds = ("manual",) if manual else ("entry", "exit", "schedule", "risk", "quote")
    if raw.get("kind") not in kinds:
        return None
    fields = {
        "kind": str,
        "signal": str,
        "rule": str,
        "plugin": str,
        "ns": str,
        "fast": int,
        "slow": int,
        "ema_fast": str,
        "ema_slow": str,
        "rsi": str,
        "upper": str,
        "enter": bool,
        "exit": bool,
        "close": str,
        "reference": str,
        "ticks": int,
        "requested": str,
        "quantity": str,
        "limit": str,
    }
    if any(
        k not in fields or type(v) is not fields[k] or len(str(v)) > 80
        for k, v in raw.items()
    ):
        return None
    if not {"quantity", "reference", "requested", "ticks"} <= raw.keys():
        return None
    if "ns" in raw and (not raw["ns"].isdigit() or len(raw["ns"]) > 20):
        return None
    if manual and raw.keys() - {
        "kind",
        "quantity",
        "reference",
        "requested",
        "ticks",
        "limit",
    }:
        return None
    return raw.copy()


class OrderSources:
    """Attribute an order to its creating run even after cache replay."""

    def __init__(self, job):
        self.persistent = job["mode"] in ("Sandbox", "Live")
        self.run_id = job.get("id")
        self.strategy = job["strategy"]
        self.submitted = {}

    def record(self, cache, order, manual, decision=None):
        source = {"origin": "manual" if manual else "robot"}
        detail = decision_record(decision, manual)
        if detail:
            source["decision"] = detail
        key = str(order.client_order_id)
        if self.persistent:
            source.update(
                source_run=self.run_id,
                source_name=self.strategy["name"],
                source_version=self.strategy["version"],
            )
            cache.add(
                "deck.origin.v1." + str(order.init_id),
                json.dumps(dict(client=key, **source), ensure_ascii=False).encode(),
            )
        self.submitted[(key, str(order.init_id))] = source

    def project(self, cache, order):
        client = str(order.client_order_id)
        source = self.submitted.get((client, str(order.init_id)))
        restored = self.persistent and source is None
        if restored:
            raw = cache.get("deck.origin.v1." + str(order.init_id))
            if raw and len(raw) <= 2048:
                try:
                    record = json.loads(bytes(raw))
                    if (
                        isinstance(record, dict)
                        and record.get("client") == client
                        and record.get("origin") in ("manual", "robot")
                        and isinstance(record.get("source_name"), str)
                        and isinstance(record.get("source_version"), int)
                        and isinstance(record.get("source_run"), str)
                    ):
                        source = {
                            k: record[k]
                            for k in (
                                "origin",
                                "source_name",
                                "source_run",
                                "source_version",
                            )
                        }
                        detail = decision_record(
                            record.get("decision"), record["origin"] == "manual"
                        )
                        if detail:
                            source["decision"] = detail
                except (ValueError, TypeError):
                    pass
        source = source or {"origin": "unknown"}
        view = order_view(order, source["origin"])
        view.update(source)
        if self.persistent:
            view["restored"] = restored
        return view


def order_view(order, origin):
    events = []
    for e in order.events():
        row = dict(kind=type(e).__name__, ns=str(e.ts_event))
        for field in (
            "last_px",
            "last_qty",
            "commission",
            "price",
            "reason",
            "quantity",
            "trade_id",
            "venue_order_id",
            "currency",
        ):
            value = getattr(e, field, None)
            if value is not None:
                row[field] = str(value)[:256]
        events.append(row)
    return dict(
        id=str(order.client_order_id),
        venue_id=str(order.venue_order_id) if order.venue_order_id else None,
        side="BUY" if order.is_buy else "SELL",
        qty=str(order.quantity),
        price=str(order.price) if getattr(order, "price", None) is not None else None,
        avg=str(order.avg_px) if order.avg_px is not None else None,
        filled=str(order.filled_qty),
        remaining=str(order.leaves_qty),
        status=str(order.status),
        closed=order.is_closed,
        origin=origin,
        created=str(order.ts_init),
        updated=str(order.ts_last),
        events=events,
    )


def candle(rows, ts, bid, *, seconds=60):
    bucket = ts // (seconds * 10**9) * seconds
    if not rows or rows[-1][0] < bucket:
        rows.append([bucket, bid, bid, bid, bid])
        del rows[:-180]
    elif rows[-1][0] == bucket:
        bar = rows[-1]
        bar[2] = max(bid, bar[2], key=Decimal)
        bar[3] = min(bid, bar[3], key=Decimal)
        bar[4] = bid


def reconcile_fees(orders, execution, instrument):
    """Read the scoped T-Bank journal only after the native node releases it.

    Keep original engine events. Never assign fees by time, price or quantity alone.
    """
    fills = [
        (order, event)
        for order in orders
        for event in order["events"]
        if event["kind"] == "OrderFilled"
    ]
    if not fills:
        return "empty"
    try:
        required = {
            (e.get("venue_order_id") or o.get("venue_id"), e.get("trade_id"))
            for o, e in fills
        }
        by_trade = {}
        for fact in execution.retained_execution_facts(instrument_id=instrument):
            if (
                fact.instrument_id != instrument
                or fact.account_id != execution.account_id
            ):
                continue
            key = str(fact.venue_order_id), str(fact.trade_id)
            if key in required:
                by_trade[key] = None if key in by_trade else fact
        matched = []
        for order, event in fills:
            venue = event.get("venue_order_id") or order.get("venue_id")
            key = venue, event.get("trade_id")
            if not all(key) or key not in by_trade:
                matched.append((event, {"state": "missing"}))
                continue
            fact = by_trade[key]
            if (
                fact is None
                or (
                    fact.client_order_id is not None
                    and str(fact.client_order_id) != order["id"]
                )
                or str(fact.order_side) != order["side"]
                or fact.last_qty.as_decimal() != Decimal(event["last_qty"])
                or fact.last_px.as_decimal() != Decimal(event["last_px"])
            ):
                matched.append((event, {"state": "conflict"}))
                continue
            matched.append(
                (
                    event,
                    dict(
                        state=fact.commission_state,
                        amount=str(fact.commission)
                        if fact.commission is not None
                        else None,
                    ),
                )
            )
    except Exception:
        # Journal ownership or incomplete reconciliation must not mask node outcome.
        return "unavailable"
    for event, fee in matched:
        event["journal_fee"] = fee
    return "read"


def outcome(info):
    """Describe the observed branch without re-running strategy or cache reads."""
    if "reason" in info:
        return info["reason"]
    if info.get("working"):
        return "working"
    if "cash" not in info:
        return "balance"
    if info["halted"]:
        return "risk"
    if "units" not in info:
        return "unknown"
    units = Decimal(info["units"])
    if info["effective_exit"]:
        return "flat" if not units else "unknown"
    if units:
        return "holding"
    return "size" if info["enter"] else "wait"
