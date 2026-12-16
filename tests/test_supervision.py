from deck import supervision as sv


def test_resume_requires_current_review(tmp_path, monkeypatch):
    now = 100
    monkeypatch.setattr(sv, "clock", lambda: now)
    node = sv.Supervisor("a", tmp_path)
    sv.pulse(tmp_path, "a")
    assert node.check()
    now += sv.TTL - 1
    assert node.check()
    now += 1
    assert not node.check()
    assert not node.available
    old = node.review
    assert old and not node.check(old)
    sv.pulse(tmp_path, "b")
    assert not node.check(old)
    assert node.available and node.review != old
    assert not node.check(old)
    assert node.check(node.review)
    # A fast API restart must be noticed even within a single polling interval.
    sv.pulse(tmp_path, "c")
    assert not node.check()
    assert node.check(node.review)
    # A suspended worker cannot skip an outage if the file was renewed in between.
    now += sv.TTL + 1
    sv.pulse(tmp_path, "c")
    assert not node.check()
    assert node.check(node.review)
    sv.pulse(tmp_path, "")
    assert not node.check()


def test_invalid_permit(tmp_path, monkeypatch):
    monkeypatch.setattr(sv, "clock", lambda: 5)
    node = sv.Supervisor("a", tmp_path)
    assert not node.check()
    for payload in (b"", b"\x80", b"a nan", b"a inf", b"a 6", b"a -10", b"a 4 5"):
        (tmp_path / "permit").write_bytes(payload)
        assert not node.check(node.review)
        assert not node.available


def test_startup_is_scoped_and_expires(tmp_path, monkeypatch):
    now = 100
    monkeypatch.setattr(sv, "clock", lambda: now)
    node = sv.Startup("run", tmp_path)
    assert node.poll("first") == "checking"
    sv.startup_result(tmp_path, "run", "matched", "first")
    assert node.poll("first") == "matched"
    assert node.poll("first") == "checking"
    sv.startup_result(tmp_path, "other", "matched", "first")
    assert node.poll("first") == "changed"
    sv.startup_result(tmp_path, "run", "matched", "first")
    assert node.poll("second") == "changed"
    sv.startup_result(tmp_path, "run", "matched", "first")
    now += 5
    assert node.poll("first") == "changed"
    (tmp_path / "startup.result").write_text("bad")
    assert node.poll("first") == "unavailable"
    now += 15
    sv.startup_result(tmp_path, "run", "matched", "first")
    assert node.poll("first") == "timeout"


def test_schedule_does_not_consume_check_window(tmp_path, monkeypatch):
    now = 20
    monkeypatch.setattr(sv, "clock", lambda: now)
    monkeypatch.setattr(sv.time, "time_ns", lambda: now * 10**9)
    node = sv.Startup("run", tmp_path)
    assert node.poll("first", 300 * 10**9) == "scheduled"
    now = 299
    assert node.poll("first", 300 * 10**9) == "scheduled"
    now = 300
    assert node.poll("first", 300 * 10**9) == "checking"
    now = 301
    sv.startup_result(tmp_path, "run", "matched", "first")
    assert node.poll("first", 300 * 10**9) == "matched"
    now = 299
    assert node.poll("first", 300 * 10**9) == "changed"


def test_local_age_includes_suspend_and_ignores_wall_adjustment(monkeypatch):
    monkeypatch.setattr(sv, "clock", lambda: 100)
    monkeypatch.setattr(sv.time, "time", lambda: 500)
    for key in ("updated", "at"):
        assert sv.fresh_local({key: 999, "boottime": 92}, key)
        assert sv.fresh_local({key: 1, "boottime": 100}, key)
        for stamp in (91.99, 101, float("nan"), None, "99", True, 10**500):
            assert not sv.fresh_local({key: 500, "boottime": stamp}, key)
        assert sv.fresh_local({key: 499}, key)
        assert not sv.fresh_local({key: 501}, key)
        assert not sv.fresh_local({key: 491}, key)
