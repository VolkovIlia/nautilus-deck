from types import SimpleNamespace

import pytest

from deck.research import commission, input_evidence, report


def test_bar_identity_includes_warmup_and_volume():
    def bar(t, v):
        return SimpleNamespace(
            ts_init=t, ts_event=t - 1, open=1, high=2, low=1, close=2, volume=v
        )

    original = input_evidence([bar(1, 1), bar(2, 2), bar(3, 3)], 1, 2)
    assert original["bars"] == 2
    assert original == input_evidence([bar(1, 1), bar(2, 2)], 1, 2)
    assert original != input_evidence([bar(1, 2), bar(2, 2)], 1, 2)


def test_partial_or_mixed_fee_data_is_not_zero():
    r = dict(fills=[{"fee": "0.02 RUB"}, {"fee": "0.01 RUB"}])
    assert commission(r, "RUB") == "0.03"
    r["fills"].append({"fee": None})
    assert commission(r, "RUB") is None
    r["fills"][-1]["fee"] = "0.01 USD"
    assert commission(r, "RUB") is None
    assert commission(dict(fills=[dict(fee="1 RUB")] * 5000), "RUB") is None


def test_exchange_date_and_incomplete_curve():
    # 2026-01-01 02:00 UTC is still December 31 in New York.
    r = dict(
        id="id",
        engine="standard",
        venue="XNAS",
        strategy=dict(name="AAPL", signal="trend", version=1, symbol="AAPL", ticks=0),
        result=dict(
            currency="USD",
            window=["2025-12-31", "2025-12-31"],
            fee="0",
            net_pnl="5",
            final_cash="105",
            fast=1,
            slow=2,
            orders=2,
            max_drawdown="0",
        ),
        curve=[[1767232799, "107", "1"], [1767232800, "105", "1"]],
    )
    assert report(r)["daily"] == [dict(time="2025-12-31", value=5)]
    r["curve"].pop()
    with pytest.raises(ValueError):
        report(r)
