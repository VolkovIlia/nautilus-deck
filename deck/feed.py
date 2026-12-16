"""Quote diagnostics. The strategy remains authoritative for freshness."""


def snapshot(*, now_ns, quote_ns, fresh, subscribed, first_trade, cash_available):
    if now_ns < first_trade:
        state = "scheduled"
    elif not subscribed:
        state = "idle"
    elif quote_ns is None:
        state = "waiting"
    elif quote_ns > now_ns:
        state = "future"
    else:
        state = "fresh" if fresh else "stale"
    return dict(
        state=state,
        quote_ms=quote_ns // 1_000_000 if quote_ns is not None else None,
        cash_available=cash_available,
    )


def project(run, now):
    """Age a snapshot on the server, including when a worker stops publishing."""
    if run["phase"] not in ("running", "paused", "stale"):
        return
    feed = run.get("feed")
    if not isinstance(feed, dict):
        run.update(bid=None, ask=None, feed=dict(state="unknown"))
        return
    if type(feed.get("quote_ms")) is not int:
        feed.pop("quote_ms", None)
        if feed.get("state") == "fresh":
            feed["state"] = "unknown"
    if (
        run["phase"] == "stale"
        or not isinstance(feed.get("state"), str)
        or (
            feed.get("state") == "fresh"
            and (
                type(feed.get("max_age_ms")) is not int
                or not 0 < feed["max_age_ms"] <= 15000
                or not run.get("ask")
                or not run.get("bid")
            )
        )
    ):
        feed["state"] = "unknown"
    if feed.get("quote_ms") is not None:
        age = int(now * 1000) - feed["quote_ms"]
        feed["age_ms"] = age
        if feed["state"] == "fresh":
            if age < 0:
                feed["state"] = "future"
            elif age > feed["max_age_ms"]:
                feed["state"] = "stale"
    if feed["state"] != "fresh":
        run.update(bid=None, ask=None)
