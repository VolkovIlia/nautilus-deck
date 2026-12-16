"""Small, credential-free health exchange via a private directory on tmpfs."""

import json
import os
import re
import secrets
import time
from pathlib import Path

MODES = ("Live", "Sandbox", "Paper", "Shadow")
REASONS = ("failed", "stale", "quotes", "review", "journal", "expired")
CODES = ("api", "disk") + tuple(f"{m}.{r}" for m in MODES for r in REASONS)
TTL = 20
TEST_TIMEOUT = 30
TEST_INTERVAL = 60


def clock():
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def directory():
    root = os.getenv("DECK_WATCH_DIR")
    if root and os.path.isabs(root) and os.getenv("DECK_DEMO") != "1":
        return Path(root)


def write(path, **data):
    tmp = path.with_suffix(".next")
    tmp.write_text(json.dumps(dict(data, tick=clock())))
    os.replace(tmp, path)


def read(path):
    try:
        with path.open("rb") as f:
            raw = f.read(8193)
        if len(raw) <= 8192:
            data = json.loads(raw)
            if (
                isinstance(data, dict)
                and type(data.get("tick")) in (int, float)
                and 0 <= data["tick"] <= clock()
            ):
                return data
    except (OSError, ValueError, RecursionError, OverflowError):
        pass
    return {}


def collect(nodes, capacity, failures, now):
    codes = set()
    if capacity["warning"]:
        codes.add("disk")
    for mode in MODES:
        if 0 <= now - failures.get(mode, -1e10) < 1800:
            codes.add(mode + ".failed")
    for node in nodes:
        mode = node["mode"]
        if mode not in MODES:
            continue
        if node["phase"] == "stale":
            codes.add(mode + ".stale")
        if node.get("recovery") or node.get("review"):
            codes.add(mode + ".review")
        if node.get("expired"):
            codes.add(mode + ".expired")
        if node.get("journal_error") or node.get("archive_error"):
            codes.add(mode + ".journal")
        if node["phase"] == "running" and node.get("feed", {}).get("state") in (
            "unknown",
            "waiting",
            "future",
            "stale",
        ):
            codes.add(mode + ".quotes")
    return sorted(codes)


def codes_from(data):
    codes = data.get("codes")
    if isinstance(codes, list) and all(c in CODES for c in codes):
        return sorted(set(codes))
    return ["api"]


def current(root):
    data = read(root / "health.json")
    return codes_from(data) if clock() - data.get("tick", -TTL) < TTL else ["api"]


def test_status(root):
    request = read(root / "test.json")
    key = request.get("key")
    at = request.get("at")
    if (
        not isinstance(key, str)
        or not re.fullmatch("[0-9a-f]{24}", key)
        or type(at) is not int
        or not 0 < at < 10**11
    ):
        return None
    age = clock() - request["tick"]
    result = read(root / "test-result.json")
    phase = "waiting"
    if result.get("key") == key and result.get("phase") in (
        "sending",
        "accepted",
        "failed",
    ):
        phase = result["phase"]
    if phase in ("waiting", "sending") and age >= TEST_TIMEOUT:
        phase = "unknown"
    return dict(key=key, at=at, phase=phase, cooldown=max(0, TEST_INTERVAL - int(age)))


def request_test(root):
    key = secrets.token_hex(12)
    write(root / "test.json", key=key, at=int(time.time()))
    return dict(reference=key[:6])


def status():
    root = directory()
    if not root:
        return None
    data = read(root / "watch.json")
    test = test_status(root)
    if test:
        test["reference"] = test.pop("key")[:6]
    return dict(
        can_test=data.get("can_test") is True,
        test=test,
        online=clock() - data.get("tick", -TTL) < TTL,
        codes=current(root),
        pending=data.get("pending") is True,
        sent=data.get("sent")
        if type(data.get("sent")) is int and 0 < data["sent"] < 10**11
        else None,
    )
