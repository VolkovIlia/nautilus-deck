import pytest

from deck import feed


@pytest.mark.parametrize(
    "now,quote,fresh,subscribed,first,state",
    [
        (1, None, False, False, 2, "scheduled"),
        (1, 1, True, False, 0, "idle"),
        (1, None, False, True, 0, "waiting"),
        (1, 2, False, True, 0, "future"),
        (2, 1, False, True, 0, "stale"),
        (2, 1, True, True, 0, "fresh"),
    ],
)
def test_feed_state(now, quote, fresh, subscribed, first, state):
    result = feed.snapshot(
        now_ns=now,
        quote_ns=quote,
        fresh=fresh,
        subscribed=subscribed,
        first_trade=first,
        cash_available=False,
    )
    assert result["state"] == state and not result["cash_available"]


@pytest.mark.parametrize(
    "now,phase,state",
    [
        (115, "paused", "fresh"),
        (115.01, "running", "stale"),
        (100, "stale", "unknown"),
        (99, "running", "future"),
    ],
)
def test_aging(now, phase, state):
    run = dict(
        phase=phase,
        bid="100",
        ask="101",
        feed=dict(quote_ms=100000, state="fresh", max_age_ms=15000),
    )
    feed.project(run, now)
    assert run["feed"]["state"] == state
    assert (run["bid"], run["ask"]) == (
        ("100", "101") if state == "fresh" else (None, None)
    )


@pytest.mark.parametrize(
    "data",
    [
        None,
        {},
        {"state": "fresh"},
        {"state": "fresh", "quote_ms": 100000, "max_age_ms": None},
        {"state": "fresh", "quote_ms": "bad"},
    ],
)
def test_unconfirmed_snapshot(data):
    run = dict(phase="running", bid="100", ask="101", feed=data)
    feed.project(run, 100)
    assert (
        run["bid"] is None and run["ask"] is None and run["feed"]["state"] == "unknown"
    )
