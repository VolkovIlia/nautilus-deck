"""Use native execution facts from the pinned fork, without credentials or network."""

import sys
from pathlib import Path
from types import SimpleNamespace

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / "deck"), str(root / ".engine/python")]
from nautilus_trader.model import ExecutionFillFact
from order_view import reconcile_fees


def fill(state, amount, **changes):
    return ExecutionFillFact.from_dict(
        dict(
            account_id="TBANK-001",
            instrument_id="SBER-TQBR.MOEX",
            venue_order_id="v-1",
            trade_id="t-1",
            order_side="BUY",
            last_qty="10",
            last_px="271.01",
            commission={"state": state, "amount": amount}
            if amount
            else {"state": state},
            liquidity_side="NO_LIQUIDITY_SIDE",
            client_order_id="c-1",
            venue_position_id=None,
            ts_event=90,
            ts_init=95,
        )
        | changes
    )


def project(facts):
    event = dict(
        kind="OrderFilled",
        last_qty="10",
        last_px="271.01",
        trade_id="t-1",
        venue_order_id="v-1",
        commission="0.00 RUB",
    )
    order = dict(id="c-1", venue_id="replaced", side="BUY", events=[event])
    scope = fill("unknown", None)
    execution = SimpleNamespace(
        account_id=scope.account_id,
        retained_execution_facts=lambda instrument_id: facts,
    )
    assert reconcile_fees([order], execution, scope.instrument_id) == "read"
    assert event["commission"] == "0.00 RUB"
    return event["journal_fee"]


for state, amount in [
    ("unknown", None),
    ("provisional", "1.21 RUB"),
    ("final", "1.27 RUB"),
    ("final", "0.00 RUB"),
]:
    assert project([fill(state, amount)]) == dict(state=state, amount=amount)
for key, value in dict(
    client_order_id="different", order_side="SELL", last_qty="9", last_px="271.02"
).items():
    assert project([fill("final", "1.27 RUB", **{key: value})])["state"] == "conflict"
for key, value in dict(
    account_id="TBANK-002",
    instrument_id="GAZP-TQBR.MOEX",
    venue_order_id="v-2",
    trade_id="t-2",
).items():
    assert project([fill("final", "1.27 RUB", **{key: value})])["state"] == "missing"
assert project([fill("final", "1.00 RUB")] * 2)["state"] == "conflict"
print(
    "PASS native unknown, provisional and final fees, scope, replaced orders, duplicate facts"
)
