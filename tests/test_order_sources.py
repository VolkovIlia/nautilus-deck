from types import SimpleNamespace

import pytest

from deck.order_view import OrderSources


class Cache(dict):
    def add(self, key, value):
        self[key] = value


def order():
    return SimpleNamespace(
        client_order_id="test",
        init_id="init",
        events=lambda: [],
        venue_order_id="venue",
        is_buy=True,
        quantity=10,
        price=290,
        avg_px=None,
        filled_qty=0,
        leaves_qty=10,
        status="ACCEPTED",
        is_closed=False,
        ts_init=1,
        ts_last=2,
    )


def sources(run):
    return OrderSources(dict(id=run, mode="Live", strategy={"name": run, "version": 3}))


@pytest.mark.parametrize("bad", [None, b"", b"[1]", b"not-json", b"{}", b"a" * 2049])
def test_unverified_sources(bad):
    cache = Cache()
    cache["deck.origin.v1.init"] = bad
    view = sources("later").project(cache, order())
    assert view["origin"] == "unknown" and "source_name" not in view


def test_id_reuse():
    cache = Cache()
    first = sources("first")
    earlier = order()
    first.record(cache, earlier, True)
    other = order()
    other.init_id = "second"
    later = sources("later")
    later.record(cache, other, False)
    assert later.project(cache, earlier)["origin"] == "manual"
    assert later.project(cache, other)["origin"] == "robot"
    earlier.client_order_id = "unexpected"
    assert later.project(cache, earlier)["origin"] == "unknown"


def test_locked_journal_preserves_report():
    from deck.order_view import reconcile_fees

    def locked(**kwargs):
        raise RuntimeError("locked")

    event = dict(
        kind="OrderFilled", last_qty="10", last_px="123", commission="1.00 RUB"
    )
    orders = [dict(events=[event])]
    assert (
        reconcile_fees(orders, SimpleNamespace(retained_execution_facts=locked), "SBER")
        == "unavailable"
    )
    assert event["commission"] == "1.00 RUB" and "journal_fee" not in event


def test_decision_is_pinned_before_repricing_and_restored():
    cache = Cache()
    saved = order()
    first = sources("creator")
    evidence = dict(
        kind="entry",
        signal="trend",
        quantity="10",
        limit="290",
        requested="12",
        ticks=2,
        reference="289.98",
        fast=5,
        slow=20,
        ema_fast="290.01",
        ema_slow="290.00",
        rsi="57",
        upper="291",
        close="289.98",
        ns="1787565600000000000",
        enter=True,
        exit=False,
    )
    first.record(cache, saved, False, evidence)
    saved.price = 293
    evidence["limit"] = "293"
    view = sources("other").project(cache, saved)
    assert view["restored"] and view["price"] == "293"
    assert view["decision"]["limit"] == "290"
    assert view["decision"] == first.project(cache, saved)["decision"]
    assert view["source_run"] == "creator"


def test_manual_and_malformed_decisions_do_not_leak():
    import json

    cache = Cache()
    saved = order()
    first = sources("creator")
    first.record(cache, saved, True, dict(kind="entry", ema_fast="123"))
    assert "decision" not in first.project(cache, saved)
    key = "deck.origin.v1.init"
    cache[key] = json.dumps(
        json.loads(cache[key]) | dict(decision=dict(kind="manual", secret="private"))
    ).encode()
    restored = sources("other").project(cache, saved)
    assert restored["origin"] == "manual" and "decision" not in restored
