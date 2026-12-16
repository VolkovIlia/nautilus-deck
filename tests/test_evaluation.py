import pytest

from deck.order_view import outcome


@pytest.mark.parametrize(
    "change, expected",
    [
        ({"reason": "cancel", "working": True}, "cancel"),
        ({"reason": "lot", "enter": True}, "lot"),
        ({"reason": "submitted", "halted": True}, "submitted"),
        ({"working": True}, "working"),
        ({"halted": True}, "risk"),
        ({"effective_exit": True}, "flat"),
        ({"units": "10.00"}, "holding"),
        ({"enter": True}, "size"),
        ({}, "wait"),
    ],
)
def test_branch(change, expected):
    info = dict(
        units="0.00", cash="20", effective_exit=False, enter=False, halted=False
    )
    assert outcome(info | change) == expected


def test_incomplete_observation():
    assert outcome({}) == "balance"
    assert outcome(dict(cash="15", halted=False)) == "unknown"
