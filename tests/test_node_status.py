import json
from pathlib import Path

import pytest

from deck.node_status import Publisher, read, stamp


def node(n):
    return dict(
        phase="running",
        updated=n,
        cash=str(n),
        order_log=[dict(id=str(n), closed=False)],
        fills=[dict(order=str(n))],
    )


def test_order_payload_reused_until_execution_and_removed_at_stop(tmp_path):
    writer = Publisher(tmp_path)
    path = tmp_path / "status.json"
    initial = node(1)
    writer.publish(initial)
    assert read(path) == initial
    assert json.loads(path.read_bytes())["phase"] == "stale"
    [slot] = tmp_path.glob("orders-*.json")
    before = stamp(slot)
    for i in range(50):
        changed = dict(initial, updated=i, phase="paused", cash=str(i))
        writer.publish(changed)
        assert read(path) == changed
    assert stamp(slot) == before
    for i in range(2, 20):
        writer.publish(node(i))
        assert read(path) == node(i)
        assert len(list(tmp_path.glob("orders-*.json"))) == 2
    ended = dict(node(20), phase="stopped")
    writer.publish(ended)
    assert json.loads(path.read_bytes()) == ended == read(path)
    assert list(tmp_path.iterdir()) == [path]


def test_interrupted_publication_preserves_previous_pair(tmp_path, monkeypatch):
    writer = Publisher(tmp_path)
    path = tmp_path / "status.json"
    writer.publish(node(1))
    original = writer.replace

    def fail_header(target, data):
        if target == path:
            raise OSError("no space")
        original(target, data)

    with monkeypatch.context() as m:
        m.setattr(writer, "replace", fail_header)
        with pytest.raises(OSError):
            writer.publish(node(2))
    assert read(path) == node(1)
    writer.publish(node(3))
    assert read(path) == node(3)


@pytest.mark.parametrize("remove", [False, True])
def test_bad_history_never_reused_and_next_publication_repairs(tmp_path, remove):
    writer = Publisher(tmp_path)
    path = tmp_path / "status.json"
    writer.publish(node(1))
    [slot] = tmp_path.glob("orders-*.json")
    if remove:
        slot.unlink()
    else:
        slot.write_bytes(b'{"fills":[]}')
    with pytest.raises(ValueError):
        read(path)
    writer.publish(node(1))
    assert read(path) == node(1)


def test_slow_reader_retries_after_two_updates(tmp_path, monkeypatch):
    writer = Publisher(tmp_path)
    path = tmp_path / "status.json"
    writer.publish(node(1))
    original = Path.read_bytes
    pending = True

    def delayed(self):
        nonlocal pending
        raw = original(self)
        if self == path and pending:
            pending = False
            writer.publish(node(2))
            writer.publish(node(3))
        return raw

    monkeypatch.setattr(Path, "read_bytes", delayed)
    assert read(path) == node(3)
