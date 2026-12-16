from copy import deepcopy

from deck.updates import CATALOG, compact


def test_changing_order_or_ownership_replaces_whole_log():
    order = dict(id="same", price="250.01", filled="10", events=[dict(trade_id="t1")])
    run = dict(
        id="sandbox",
        mode="Sandbox",
        phase="running",
        trade_state="aaa",
        order_log=[order],
    )
    state = {k: [] for k in CATALOG}
    state.update(runs=[run], live=False, risk=dict(order=10))
    initial = compact(state, "")
    previous = initial["_versions"]
    original = deepcopy(initial)
    delta = compact(state, previous)
    assert "order_log" not in delta["runs"][0] and initial == original
    state["risk"]["order"] = 20
    run.update(phase="paused", bid="220", trade_state="bbb")
    delta = compact(state, previous)
    assert delta["risk"]["order"] == 20
    assert delta["runs"] == [
        dict(
            id="sandbox",
            phase="paused",
            mode="Sandbox",
            trade_state="bbb",
            bid="220",
            _reuse="orders",
        )
    ]
    for update in (
        dict(filled="20"),
        dict(price="250.02"),
        dict(events=[dict(trade_id="late")]),
        dict(closed=True),
    ):
        order.update(update)
        delta = compact(state, previous)
        assert delta["runs"] == [run] and "_reuse" not in delta["runs"][0]
        previous = delta["_versions"]
    run.update(id="other", mode="Live")
    assert compact(state, previous)["runs"] == [run]
    run.update(phase="stopped")
    assert compact(state, previous)["runs"] == [run]
    assert compact(state, "malformed")["runs"] == [run]
