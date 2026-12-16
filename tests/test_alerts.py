from types import SimpleNamespace

import pytest

from deck import alerts, watch


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DECK_WATCH_DIR", str(tmp_path))
    monkeypatch.setenv("DECK_DEMO", "0")
    ctx = SimpleNamespace(now=100, messages=[], root=tmp_path)
    monkeypatch.setattr(alerts, "clock", lambda: ctx.now)
    ctx.health = lambda *codes: alerts.write(tmp_path / "health.json", codes=codes)
    return ctx


def test_minimal_snapshot_and_expiry(env, monkeypatch):
    nodes = [
        dict(
            mode="Live",
            phase="running",
            feed={"state": "stale"},
            account="SECRET",
            error="SECRET",
            journal_error=True,
        ),
        dict(mode="Paper", phase="stale", recovery=True),
        dict(mode="Training", phase="stale"),
        dict(mode="Shadow", phase="running", feed={"state": "idle"}),
    ]
    codes = alerts.collect(nodes, {"warning": True}, {"Sandbox": 5, "Live": 0}, 1800)
    assert codes == [
        "Live.journal",
        "Live.quotes",
        "Paper.review",
        "Paper.stale",
        "Sandbox.failed",
        "disk",
    ]
    env.health(*codes)
    assert alerts.status()["codes"] == codes
    env.health("SECRET")
    assert alerts.status()["codes"] == ["api"]
    env.health()
    env.now += 20
    assert alerts.current(env.root) == ["api"]
    monkeypatch.setenv("DECK_DEMO", "1")
    assert alerts.status() is None


def test_downtime_delivery_error_and_recovery(env):
    def send(text):
        env.messages.append(text)
        if len(env.messages) == 2:
            raise TimeoutError()
        return True

    monitor = watch.Monitor(env.root, "en", send)
    monitor.poll()
    assert not env.messages
    env.health()
    monitor.poll()
    assert alerts.status()["online"]
    env.now += 20
    monitor.poll()
    assert alerts.status()["pending"]
    assert "heartbeat missing" in env.messages[-1]
    env.health()
    env.now += 10
    monitor.poll()
    assert len(env.messages) == 2
    env.now += 6
    monitor.poll()
    assert "Earlier delivery failed" in env.messages[-1]
    assert (
        "heartbeat missing" in env.messages[-1]
        and "No current warnings" in env.messages[-1]
    )
    assert not alerts.status()["pending"]
    watch.Monitor(env.root, "en", send).poll()
    assert len(env.messages) == 3
    env.now += 21
    assert not alerts.status()["online"]


def test_quote_grace_and_short_incident(env):
    def send(text):
        env.messages.append(text)
        return True

    monitor = watch.Monitor(env.root, "ru", send)
    for t in (100, 110, 120, 130, 140):
        env.now = t
        env.health("Live.quotes")
        monitor.poll()
    assert len(env.messages) == 2 and "котировок" in env.messages[-1]
    env.health()
    monitor.poll()
    env.now += 2
    env.health("disk")
    monitor.poll()
    env.now += 9
    env.health()
    monitor.poll()
    assert "Ранее" in env.messages[-1] and "место" in env.messages[-1]


@pytest.mark.parametrize(
    "url",
    [
        "http://example.org",
        "https://u:p@host",
        "https://host/foo#secret",
        "https:///",
        "https://host\n",
    ],
)
def test_endpoint(url):
    with pytest.raises(ValueError):
        watch.transport(url, "token")


def test_test_message_separate_from_incident_retry(env):
    def send(text):
        env.messages.append(text)
        return len(env.messages) != 2

    monitor = watch.Monitor(env.root, "en", send)
    env.health()
    monitor.poll()
    env.now += 11
    env.health("Live.review")
    ref = alerts.request_test(env.root)["reference"]
    monitor.poll()
    assert "Review required" in env.messages[-1]
    assert alerts.status()["test"]["phase"] == "waiting"
    monitor.poll()
    assert env.messages[-1] == f"Nautilus Deck\nTest notification · {ref}"
    info = alerts.status()
    assert info["pending"] and info["codes"] == ["Live.review"]
    assert info["test"]["phase"] == "accepted"
    watch.Monitor(env.root, "en", send).poll()
    assert sum("Test notification" in text for text in env.messages) == 1


@pytest.mark.parametrize("crash", [False, True])
def test_test_message_never_replayed_after_error_or_restart(env, crash):
    env.health()
    monitor = watch.Monitor(env.root, "ru", lambda _: True)
    monitor.poll()
    sent = alerts.status()["sent"]
    alerts.request_test(env.root)

    def send(text):
        env.messages.append(text)
        if crash:
            raise RuntimeError("simulated crash")
        raise TimeoutError()

    monitor.send = send
    if crash:
        with pytest.raises(RuntimeError):
            monitor.poll()
    else:
        monitor.poll()
    watch.Monitor(env.root, "ru", send).poll()
    env.now += 31
    env.health()
    monitor.poll()
    info = alerts.status()
    assert info["test"]["phase"] == ("unknown" if crash else "failed")
    assert len(env.messages) == 1 and "Тестовое оповещение" in env.messages[0]
    assert not info["pending"] and info["sent"] == sent
    assert info["test"]["cooldown"] == 29


def test_expired_test_not_sent(env):
    alerts.request_test(env.root)
    env.now += 60
    env.health()
    m = watch.Monitor(env.root, "en", lambda text: env.messages.append(text) or True)
    m.poll()
    m.poll()
    assert len(env.messages) == 1 and "Test notification" not in env.messages[0]
    assert alerts.status()["test"]["cooldown"] == 0


def test_broken_probe_file_does_not_stop_monitor(env):
    env.health()
    monitor = watch.Monitor(
        env.root, "en", lambda text: env.messages.append(text) or True
    )
    monitor.poll()
    alerts.request_test(env.root)
    (env.root / "test.lock").mkdir()
    env.now += 12
    monitor.poll()
    assert len(env.messages) == 1
    assert alerts.read(env.root / "watch.json")["tick"] == env.now
    env.health("Live.stale")
    monitor.poll()
    assert "Node stopped updating" in env.messages[-1]
