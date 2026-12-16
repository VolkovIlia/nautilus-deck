"""Read-only comparison of TQBR order snapshots. Never infer ownership by ticker."""

from collections import Counter
from decimal import Decimal, InvalidOperation, localcontext


def number(raw, *, integer=False):
    if isinstance(raw, bool) or not isinstance(raw, (str, int)) or len(str(raw)) > 40:
        return None
    try:
        n = Decimal(raw)
        if (
            not n.is_finite()
            or n.adjusted() > 20
            or n.as_tuple().exponent < -9
            or (integer and n != int(n))
        ):
            return None
        return n
    except InvalidOperation:
        return None


def quotation(m):
    if not isinstance(m, dict) or not ("units" in m or "nano" in m):
        return None
    units = number(m.get("units", 0), integer=True)
    nano = number(m.get("nano", 0), integer=True)
    if units is None or nano is None or abs(nano) >= 10**9 or units * nano < 0:
        return None
    return units + nano / 10**9


def key(value):
    return value if isinstance(value, str) and value.strip() else None


def delta(local, remote):
    if local is None or remote is None:
        return None
    with localcontext() as ctx:
        ctx.prec = 50
        return format(remote - local, "f")


def other_instrument(item, uid):
    return bool(
        uid
        and item["result"] == "broker_only"
        and item["broker_uid"]
        and item["broker_uid"] != uid
    )


def wallet_values(run):
    return tuple(run.get(field) for field in ("cash", "cash_locked", "cash_total"))


def broker_cash(rows, *, optional=False):
    if optional and rows == []:
        return Decimal(0)
    if not isinstance(rows, list) or len(rows) != 1:
        return None
    row = rows[0]
    if not isinstance(row, dict) or str(row.get("currency", "")).lower() != "rub":
        return None
    value = quotation(row)
    return value if value is not None and value >= 0 else None


def wallet_comparison(run, snapshot):
    """Match the fork's explicit RUB wallet. Portfolio valuation includes securities."""
    with localcontext() as ctx:
        ctx.prec = 50
        wallet = snapshot.get("cash")
        wallet = wallet if isinstance(wallet, dict) else {}
        free = broker_cash(wallet.get("money"))
        locked = broker_cash(wallet.get("blocked"), optional=True)
        total = free + locked if free is not None and locked is not None else None
        raw = wallet_values(run)
        native = tuple(number(v) for v in raw)
        valid = (
            all(n is not None and n >= 0 for n in native)
            and native[0] + native[1] == native[2]
        )
        rows = []
        for field, value, local, remote in zip(
            ("free", "locked", "total"), raw, native, (free, locked, total)
        ):
            verified = local is not None and local >= 0 and remote is not None
            rows.append(
                dict(
                    field=field,
                    delta=delta(local, remote) if verified else None,
                    local=value if local is not None else None,
                    broker=format(remote, "f") if remote is not None else None,
                    result="unverified"
                    if not verified
                    else "same"
                    if local == remote
                    else "different",
                )
            )
        return dict(
            rows=rows,
            result="unverified"
            if not valid or total is None
            else "same"
            if native == (free, locked, total)
            else "different",
        )


def compare(run, snapshot):
    uid = key(run.get("instrument_uid"))
    lot = number(run.get("lot_size"), integer=True)
    if lot is not None and lot <= 0:
        lot = None
    broker = snapshot.get("brokerOrders")
    local = run.get("order_log")
    available = isinstance(broker, list) and all(isinstance(o, dict) for o in broker)
    orders = broker if available else []
    projected = isinstance(local, list)
    working = [o for o in local or [] if o.get("closed") is False] if projected else []
    actual = run.get("orders")
    consistent = (
        projected
        and isinstance(actual, list)
        and Counter(o.get("id") for o in working)
        == Counter(o.get("id") for o in actual)
    )
    left = Counter(key(o.get("venue_id")) for o in working)
    right = Counter(key(o.get("orderId")) for o in orders)
    unique = {
        key(o.get("orderId")): o for o in orders if right[key(o.get("orderId"))] == 1
    }
    rows = []
    used = set()
    for order in working:
        venue = key(order.get("venue_id"))
        other = unique.get(venue) if venue and left[venue] == 1 else None
        if not available or not venue:
            reason = "unverified"
        elif left[venue] > 1 or right[venue] > 1:
            reason = "ambiguous"
        else:
            reason = "node_only"
        if other is not None:
            used.add(venue)
        rows.append(row(order, other, lot, uid, reason))
    for other in orders:
        venue = key(other.get("orderId"))
        if venue not in used:
            reason = "broker_only" if consistent and venue else "unverified"
            if venue and (left[venue] > 1 or right[venue] > 1):
                reason = "ambiguous"
            rows.append(row(None, other, lot, uid, reason))

    for item in rows:
        item["other_instrument"] = other_instrument(item, uid)

    positions = snapshot.get("positions")
    held = None
    if (
        uid
        and isinstance(positions, list)
        and all(isinstance(p, dict) and key(p.get("instrumentUid")) for p in positions)
    ):
        matched = [p for p in positions if p["instrumentUid"] == uid]
        if len(matched) == 1:
            held = quotation(matched[0].get("quantity"))
        elif not matched:
            held = Decimal(0)
    units = number(run.get("units"))
    return dict(
        run=run["id"],
        mode=run["mode"],
        symbol=run["strategy"]["symbol"],
        phase=run["phase"],
        updated=run.get("updated"),
        available=available,
        consistent=consistent,
        rows=rows,
        lot=str(lot) if lot else None,
        units=run.get("units"),
        position_delta=delta(units, held),
        held=str(held) if held is not None else None,
        wallet=wallet_comparison(run, snapshot),
        position="unverified"
        if held is None or units is None
        else "same"
        if held == units
        else "different",
    )


def statement(run, order, state):
    lot = number(run.get("lot_size"), integer=True)
    view = row(
        order,
        state,
        lot if lot and lot > 0 else None,
        key(run.get("instrument_uid")),
        "",
        terminal=True,
    )
    view["local_uid"] = key(run.get("instrument_uid"))
    view["executions"] = execution_comparison(view, order, state, lot)
    return view


def row(local, broker, lot, uid, reason, *, terminal=False):
    a = local or {}
    b = broker or {}
    instrument = key(b.get("instrumentUid"))
    price = b.get("initialSecurityPrice")
    rub = quotation(price)
    if rub is not None and (
        str(price.get("currency", "")).lower() != "rub" or rub <= 0
    ):
        rub = None
    side = {"ORDER_DIRECTION_BUY": "BUY", "ORDER_DIRECTION_SELL": "SELL"}.get(
        str(b.get("direction"))
    )
    requested = number(b.get("lotsRequested"), integer=True)
    executed = number(b.get("lotsExecuted"), integer=True)
    if requested is not None and requested <= 0:
        requested = None
    if executed is not None and (executed < 0 or (requested and executed > requested)):
        executed = None
    same_instrument = uid and uid == instrument
    multiplier = lot if same_instrument else None
    statuses = {
        "EXECUTION_REPORT_STATUS_NEW": "ACCEPTED",
        "EXECUTION_REPORT_STATUS_PARTIALLYFILL": "PARTIALLY_FILLED",
    }
    if terminal:
        statuses.update(
            EXECUTION_REPORT_STATUS_FILL="FILLED",
            EXECUTION_REPORT_STATUS_CANCELLED="CANCELED",
            EXECUTION_REPORT_STATUS_REJECTED="REJECTED",
        )
    status = statuses.get(str(b.get("executionReportStatus")))
    fields = dict(
        status=(
            a.get("status"),
            status,
        ),
        instrument=(uid, instrument),
        side=(a.get("side"), side),
        price=(number(a.get("price")), rub),
        quantity=(
            number(a.get("qty"), integer=True),
            requested * multiplier if multiplier and requested else None,
        ),
        filled=(
            number(a.get("filled"), integer=True),
            executed * multiplier if multiplier and executed is not None else None,
        ),
    )
    differences = []
    missing = []
    if local and broker:
        for name, (x, y) in fields.items():
            if x is None or y is None:
                missing.append(name)
            elif x != y:
                differences.append(name)
        reason = "different" if differences else "unverified" if missing else "same"
    return dict(
        venue=a.get("venue_id") or b.get("orderId"),
        client=a.get("id"),
        instrument=instrument or b.get("figi"),
        broker_uid=instrument,
        result=reason,
        differences=differences,
        missing=missing,
        local={k: a.get(k) for k in ("side", "qty", "filled", "price", "status")}
        if local
        else None,
        broker=dict(
            side=side,
            qty=b.get("lotsRequested"),
            filled=b.get("lotsExecuted"),
            price=format(rub, "f") if rub is not None else None,
            shares=str(fields["quantity"][1])
            if fields["quantity"][1] is not None
            else None,
            filled_shares=str(fields["filled"][1])
            if fields["filled"][1] is not None
            else None,
            status=b.get("executionReportStatus"),
            **({"normalized": status} if terminal else {}),
        )
        if broker is not None
        else None,
    )


def recovery_state(run_id, units, orders, wallet):
    """Bind the confirmation to native open orders, partial executions and the RUB wallet."""
    import hashlib
    import json

    rows = sorted(
        tuple(
            str(o.get(k))
            for k in (
                "id",
                "venue_id",
                "side",
                "price",
                "qty",
                "filled",
                "status",
                "updated",
            )
        )
        for o in orders
        if o.get("closed") is False
    )
    return hashlib.sha256(
        json.dumps([run_id, str(units), rows, wallet]).encode()
    ).hexdigest()


def matches_recovery(run, comparison):
    """Other instruments in the account are outside this node's scope."""
    uid = key(run.get("instrument_uid"))
    return bool(
        uid
        and run.get("recovery")
        and run["phase"] == "paused"
        and comparison["consistent"]
        and comparison["available"]
        and comparison["position"] == "same"
        and comparison["wallet"]["result"] == "same"
        and comparison["lot"]
        and run.get("recovery_state")
        == recovery_state(run["id"], run["units"], run["order_log"], wallet_values(run))
        and all(
            r["result"] == "same"
            or other_instrument(r, uid)
            for r in comparison["rows"]
        )
    )


def startup_verdict(run, snapshot):
    """Only a clean prior shutdown with no outstanding orders may start automatically."""
    uid = key(run.get("instrument_uid"))
    if not uid or not run.get("feed", {}).get("cash_available"):
        return "unavailable"
    view = compare(run, snapshot)
    if not view["available"] or not view["consistent"] or not view["lot"]:
        return "unavailable"
    if any(
        r["local"] or not r["broker_uid"] or r["broker_uid"] == uid
        for r in view["rows"]
    ):
        return "orders"
    if view["position"] == "unverified":
        return "unavailable"
    if view["position"] != "same" or number(run.get("prior_units")) != number(
        run.get("units")
    ):
        return "position"
    if view["wallet"]["result"] != "same":
        return "cash"
    if run.get("startup_state") != recovery_state(
        run["id"], run["units"], run["order_log"], wallet_values(run)
    ):
        return "changed"
    return "matched"


def rub_value(value):
    if isinstance(value, dict) and str(value.get("currency", "")).lower() == "rub":
        return quotation(value)
    return None


def fill_details(items, venue, multiplier=None):
    """Index unambiguous executions for this exchange order. Keep fees independent."""
    remote = multiplier is not None
    indexed = {}
    fees = Decimal(0)
    complete = True
    if not isinstance(items, list):
        return {}, False, None
    for item in items:
        if not isinstance(item, dict):
            complete = False
            continue
        if not remote:
            if item.get("kind") != "OrderFilled":
                continue
            if item.get("venue_order_id", venue) != venue:
                complete = False
                continue
        identity = key(item.get("tradeId" if remote else "trade_id"))
        if not identity or len(identity) > 256:
            complete = False
            continue
        if identity in indexed:
            complete = False
            indexed[identity] = None
            continue
        qty = number(item.get("quantity" if remote else "last_qty"), integer=True)
        if remote:
            price = rub_value(item.get("price"))
            if qty is not None:
                qty *= multiplier
        else:
            price = (
                number(item.get("last_px"))
                if item.get("currency", "RUB") == "RUB"
                else None
            )
            fee = item.get("journal_fee")
            amount = None
            if isinstance(fee, dict) and fee.get("state") == "final":
                parts = str(fee.get("amount")).split()
                if len(parts) == 2 and parts[1] == "RUB":
                    amount = number(parts[0])
            fees = fees + amount if fees is not None and amount is not None else None
        if price is None or price <= 0 or qty is None or qty <= 0:
            complete = False
            indexed[identity] = None
        else:
            indexed[identity] = (int(qty), price)
    return indexed, complete, fees if complete and indexed and not remote else None


def execution_comparison(view, order, state, lot):
    """A matching cumulative fill alone cannot confirm execution prices or fees."""
    with localcontext() as ctx:
        ctx.prec = 60
        venue = key(order.get("venue_id"))
        valid = bool(
            venue
            and venue == state.get("orderId")
            and view["broker"]["side"] is not None
            and view["broker"]["side"] == order.get("side")
            and view["local_uid"]
            and view["local_uid"] == view["broker_uid"]
            and lot
            and lot > 0
        )
        left = number(order.get("filled"), integer=True)
        right = number(view["broker"]["filled_shares"], integer=True)
        local, ok, fees = fill_details(order.get("events", []), venue)
        if (
            not left
            and not right
            and not local
            and ok
            and not state.get("stages")
            and not number(state.get("lotsExecuted"))
        ):
            return None
        if not valid:
            return dict(result="unverified", rows=[], complete=False, fee=None)
        remote, verified, _ = fill_details(state.get("stages", []), venue, lot)
        full_local = ok and sum(v[0] for v in local.values() if v) == left
        full_remote = verified and sum(v[0] for v in remote.values() if v) == right
        complete = full_local and full_remote

        def display(value):
            if value:
                return dict(qty=str(value[0]), price=format(value[1], "f"))
            return None

        rows = []
        for identity in sorted(local.keys() | remote.keys()):
            a, b = local.get(identity), remote.get(identity)
            if a and b:
                result = "same" if a == b else "different"
            elif complete:
                result = "node_only" if a else "broker_only"
            else:
                result = "unverified"
            rows.append(
                dict(id=identity, local=display(a), broker=display(b), result=result)
            )
        rows.sort(key=lambda r: r["result"] == "same")
        difference = any(r["result"] not in ("same", "unverified") for r in rows)
        result = (
            "different" if difference else "same" if complete and rows else "unverified"
        )
        fee = rub_value(state.get("executedCommission"))
        if not full_local:
            fees = None
        fee_view = dict(
            local=format(fees, "f") if fees is not None else None,
            broker=format(fee, "f") if fee is not None else None,
            result="unverified"
            if fees is None or fee is None or result != "same"
            else "same"
            if fee == fees
            else "different",
        )
        return dict(result=result, rows=rows, complete=complete, fee=fee_view)
