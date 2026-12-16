import pytest

from deck.reconcile import compare


@pytest.fixture
def case():
    order = dict(
        venue_id="x",
        id="client",
        side="BUY",
        closed=False,
        price="315.40",
        qty="100",
        filled="40",
        status="PARTIALLY_FILLED",
    )
    node = dict(
        phase="running",
        mode="Live",
        id="one",
        instrument_uid="sber",
        lot_size=10,
        units="40",
        cash="400.01",
        cash_locked="99.99",
        cash_total="500",
        strategy={"symbol": "SBER"},
        orders=[order],
        order_log=[order],
    )
    remote = dict(
        orderId="x",
        instrumentUid="sber",
        lotsRequested="10",
        lotsExecuted="4",
        direction="ORDER_DIRECTION_BUY",
        initialSecurityPrice=dict(currency="rub", units="315", nano=400000000),
        executionReportStatus="EXECUTION_REPORT_STATUS_PARTIALLYFILL",
    )
    snapshot = dict(
        brokerOrders=[remote],
        cash=dict(
            money=[dict(currency="rub", units="400", nano=10000000)],
            blocked=[dict(currency="RUB", units="99", nano=990000000)],
        ),
        positions=[dict(instrumentUid="sber", quantity=dict(units="40"))],
    )
    return node, snapshot


def test_units_and_identity(case):
    node, snapshot = case
    view = compare(*case)
    assert view["consistent"] and view["available"]
    assert view["position"] == "same"
    assert view["position_delta"] == "0"
    o = view["rows"][0]
    assert o["result"] == "same" and o["broker"]["filled_shares"] == "40"
    snapshot["brokerOrders"][0]["orderId"] = "client"
    assert [r["result"] for r in compare(*case)["rows"]] == ["node_only", "broker_only"]
    node["order_log"][0]["venue_id"] = None
    assert compare(*case)["rows"][0]["result"] == "unverified"
    snapshot["positions"][0]["quantity"]["units"] = "41"
    assert compare(*case)["position"] == "different"
    snapshot["positions"] = []
    assert compare(*case)["held"] == "0"
    snapshot["positions"] = [{}]
    assert compare(*case)["held"] is None


@pytest.mark.parametrize(
    "change,field",
    [
        ({"lotsExecuted": "3"}, "filled"),
        ({"lotsRequested": "11"}, "quantity"),
        (
            {"initialSecurityPrice": dict(currency="RUB", units=315, nano=400000001)},
            "price",
        ),
        ({"direction": "ORDER_DIRECTION_SELL"}, "side"),
        ({"instrumentUid": "other"}, "instrument"),
        ({"executionReportStatus": "EXECUTION_REPORT_STATUS_NEW"}, "status"),
    ],
)
def test_mismatch(case, change, field):
    case[1]["brokerOrders"][0].update(change)
    o = compare(*case)["rows"][0]
    assert o["result"] == "different" and field in o["differences"]


def test_unavailable(case):
    node, snapshot = case
    node.pop("lot_size")
    assert compare(*case)["rows"][0]["result"] == "unverified"
    snapshot["brokerOrders"] = None
    view = compare(*case)
    assert not view["available"] and view["rows"][0]["result"] == "unverified"
    node.pop("order_log")
    assert not compare(*case)["consistent"]


@pytest.mark.parametrize("idx,name", [(0, "order_log"), (1, "brokerOrders")])
def test_duplicate_id(case, idx, name):
    case[idx][name] *= 2
    rows = compare(*case)["rows"]
    assert len(rows) == 3 and all(r["result"] == "ambiguous" for r in rows)


def test_recovery_requires_all_orders_for_this_instrument(case):
    from deck.reconcile import matches_recovery, recovery_state

    run, snapshot = case
    run.update(phase="paused", recovery=True)

    def matches():
        return matches_recovery(run, compare(*case))

    assert not matches()
    run["recovery_state"] = recovery_state(
        run["id"], run["units"], run["order_log"], ("400.01", "99.99", "500")
    )
    assert matches()
    extra = dict(snapshot["brokerOrders"][0], orderId="foreign", instrumentUid="other")
    snapshot["brokerOrders"].append(extra)
    assert matches()
    assert compare(*case)["rows"][-1]["other_instrument"]
    extra.pop("instrumentUid")
    assert not compare(*case)["rows"][-1]["other_instrument"]
    extra["figi"] = "other"
    assert not matches()
    extra["instrumentUid"] = "sber"
    assert not matches()
    snapshot["brokerOrders"].pop()
    snapshot["positions"][0]["quantity"]["units"] = "41"
    assert not matches()
    snapshot["positions"][0]["quantity"]["units"] = "40"
    run["order_log"][0]["updated"] = "changed"
    assert not matches()
    run["order_log"][0].pop("updated")
    snapshot["brokerOrders"][0]["lotsExecuted"] = "5"
    assert not matches()
    snapshot["brokerOrders"] = None
    assert not matches()


def test_startup_checks_three_positions_and_unclaimed_orders(case):
    from deck.reconcile import recovery_state, startup_verdict

    run, snapshot = case
    run.update(orders=[], order_log=[], prior_units="40", feed={"cash_available": True})
    run["startup_state"] = recovery_state(
        run["id"], run["units"], [], ("400.01", "99.99", "500")
    )
    assert startup_verdict(*case) == "orders"
    other = snapshot["brokerOrders"][0]
    other["instrumentUid"] = "other"
    assert startup_verdict(*case) == "matched"
    del other["instrumentUid"]
    assert startup_verdict(*case) == "orders"
    snapshot["brokerOrders"] = []
    run["prior_units"] = "0"
    assert startup_verdict(*case) == "position"
    run["prior_units"] = "40"
    snapshot["positions"] = []
    assert startup_verdict(*case) == "position"
    run.update(prior_units="0", units="0")
    assert startup_verdict(*case) == "changed"
    run["startup_state"] = recovery_state(
        run["id"], run["units"], [], ("400.01", "99.99", "500")
    )
    assert startup_verdict(*case) == "matched"
    snapshot["brokerOrders"] = None
    assert startup_verdict(*case) == "unavailable"
    snapshot["brokerOrders"] = []
    run["feed"]["cash_available"] = False
    assert startup_verdict(*case) == "unavailable"


def test_wallet_exact_and_confirmation_scope(case):
    from deck.reconcile import matches_recovery, recovery_state, wallet_values

    node, snapshot = case
    node.update(phase="paused", recovery=True)
    state = node["recovery_state"] = recovery_state(
        node["id"], node["units"], node["order_log"], wallet_values(node)
    )
    assert matches_recovery(node, compare(*case))
    # A release/relock with no change to total must invalidate confirmation.
    node.update(cash="400.02", cash_locked="99.98")
    assert compare(*case)["wallet"]["result"] == "different"
    snapshot["cash"]["money"][0]["nano"] = 20000000
    snapshot["cash"]["blocked"][0]["nano"] = 980000000
    view = compare(*case)
    assert view["wallet"]["result"] == "same"
    assert not matches_recovery(node, view)
    assert state != recovery_state(
        node["id"], node["units"], node["order_log"], wallet_values(node)
    )
    snapshot["cash"]["money"][0]["nano"] += 1
    wallet = compare(*case)["wallet"]
    assert (
        wallet["result"] == "different"
        and wallet["rows"][0]["broker"] == "400.020000001"
    )


@pytest.mark.parametrize(
    "bad",
    [
        None,
        {},
        dict(money=[], blocked=[]),
        dict(money=[dict(currency="USD", units=500)], blocked=[]),
        dict(money=[dict(currency="rub", units=500)] * 2, blocked=[]),
        dict(money=[dict(currency="rub", units=500)], blocked=None),
        dict(
            money=[dict(currency="rub", units=500)],
            blocked=[dict(currency="rub", units=-1)],
        ),
        dict(money=[dict(currency="rub", units=500, nano=10**9)], blocked=[]),
    ],
)
def test_wallet_requires_unambiguous_rub(case, bad):
    from deck.reconcile import startup_verdict

    run, snapshot = case
    run.update(
        orders=[], order_log=[], prior_units="40", feed=dict(cash_available=True)
    )
    snapshot.update(
        totalAmountPortfolio=dict(currency="rub", units=500), brokerOrders=[], cash=bad
    )
    assert compare(*case)["wallet"]["result"] == "unverified"
    assert startup_verdict(*case) == "cash"


@pytest.fixture
def trades(case):
    from deck.reconcile import statement

    node, snapshot = case
    order = node["order_log"][0]
    state = snapshot["brokerOrders"][0]
    order["events"] = [
        dict(
            kind="OrderFilled",
            venue_order_id="x",
            trade_id=trade,
            last_px="315.40",
            last_qty=str(qty * 10),
            currency="RUB",
            journal_fee=dict(state="final", amount="0.35 RUB"),
        )
        for trade, qty in [("a", 1), ("b", 3)]
    ]
    state.update(
        stages=[
            dict(
                tradeId=trade,
                quantity=str(qty),
                price=dict(units="315", nano=400000000, currency="rub"),
            )
            for trade, qty in [("b", 3), ("a", 1)]
        ],
        executedCommission=dict(currency="rub", nano=700000000),
    )
    return order, state, lambda: statement(node, order, state)["executions"]


def test_execution_detail(trades):
    order, state, read = trades
    result = read()
    assert result["result"] == "same" and result["complete"]
    assert result["fee"]["result"] == "same"
    assert result["rows"][0]["broker"] == dict(qty="10", price="315.4")
    state["executedCommission"]["nano"] += 1
    assert read()["fee"]["result"] == "different"
    order["events"][0]["journal_fee"]["state"] = "provisional"
    assert read()["fee"]["result"] == "unverified" and read()["fee"]["local"] is None
    state["stages"][0]["price"]["nano"] -= 1
    assert read()["result"] == "different" and read()["rows"][0]["id"] == "b"
    state["stages"][0]["tradeId"] = "c"
    assert {row["result"] for row in read()["rows"]} == {
        "same",
        "node_only",
        "broker_only",
    }


@pytest.mark.parametrize(
    "reason",
    [
        "duplicate",
        "missing",
        "invalid",
        "currency",
        "identity",
        "venue",
        "empty",
        "wrong_total",
        "side",
        "qty",
        "invalid_price",
    ],
)
def test_incomplete_execution_detail(trades, reason):
    order, state, read = trades
    if reason == "duplicate":
        state["stages"][1]["tradeId"] = "b"
    elif reason == "missing":
        state["stages"].pop()
    elif reason == "invalid":
        state["stages"] = None
    elif reason == "currency":
        state["stages"][1]["price"]["currency"] = "USD"
    elif reason == "identity":
        state["instrumentUid"] = "other"
    elif reason == "venue":
        order["events"][0]["venue_order_id"] = "prior"
    elif reason == "empty":
        order["events"] = []
    elif reason == "wrong_total":
        state["lotsExecuted"] = "5"
    elif reason == "side":
        state["direction"] = "ORDER_DIRECTION_SELL"
    elif reason == "qty":
        state["stages"][0]["quantity"] = "0.5"
    else:
        order["events"][1]["last_px"] = "NaN"
    result = read()
    assert not result["complete"] and result["result"] == "unverified"
    assert not result["fee"] or result["fee"]["result"] == "unverified"
    assert all(r["result"] not in ("node_only", "broker_only") for r in result["rows"])

def test_reconciliation_deltas(case):
    node, broker = case
    node["units"] = "51"
    broker["cash"]["money"][0]["nano"] += 1
    view = compare(*case)
    assert view["position_delta"] == "-11"
    assert view["wallet"]["rows"][0]["delta"] == "0.000000001"
    broker.pop("positions")
    broker.pop("cash")
    view = compare(*case)
    assert view["position_delta"] is None
    assert all(r["delta"] is None for r in view["wallet"]["rows"])
