"""API liveness for a local worker. Both processes share Linux CLOCK_BOOTTIME."""

import os
import secrets
import time
from pathlib import Path

TTL = 10


def clock():
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def fresh_local(message, wall_key):
    """Measure local IPC age across suspend. Older peers only send wall time."""
    if "boottime" in message:
        now, stamp = clock(), message["boottime"]
    else:
        now, stamp = time.time(), message.get(wall_key)
    return type(stamp) in (int, float) and 0 <= stamp <= now and stamp >= now - 8


def pulse(directory, epoch):
    path = directory / "permit"
    if not epoch:
        path.unlink(missing_ok=True)
        return
    temp = directory / "permit.next"
    temp.write_text(f"{epoch} {clock()}")
    os.replace(temp, path)


class Supervisor:
    def __init__(self, epoch, directory=Path(".")):
        self.path = directory / "permit"
        self.epoch = epoch
        self.deadline = None
        self.review = ""
        self.available = False

    def check(self, review=""):
        previous = self.available
        try:
            epoch, raw = self.path.read_text().split()
            stamp = float(raw)
        except (ValueError, OSError):
            epoch, stamp = "", 0
        now = clock()
        self.available = bool(epoch) and 0 <= now - stamp < TTL
        interrupted = (
            not self.available
            or epoch != self.epoch
            or self.deadline is not None
            and now >= self.deadline
        )
        if interrupted and (not self.review or epoch != self.epoch or previous):
            self.review = secrets.token_hex(16)
        self.epoch = epoch
        self.deadline = stamp + TTL
        if not interrupted and self.review and review == self.review:
            self.review = ""
        return not self.review


def startup_result(directory, run, verdict, fingerprint):
    """Publish a single-use startup decision in this launch's private directory."""
    import json

    temp = directory / "startup.next"
    temp.write_text(json.dumps([run, verdict, fingerprint, clock()]))
    os.replace(temp, directory / "startup.result")


class Startup:
    def __init__(self, run, directory=Path(".")):
        self.path = directory / "startup.result"
        self.run = run
        self.deadline = None

    def poll(self, fingerprint, first_ns=0):
        import json

        if first_ns and time.time_ns() < first_ns:
            return "scheduled" if self.deadline is None else "changed"
        now = clock()
        if self.deadline is None:
            self.deadline = now + 20
        if now >= self.deadline:
            return "timeout"
        try:
            run, verdict, expected, stamp = json.loads(self.path.read_bytes())
            self.path.unlink()
            if run != self.run or fingerprint != expected or not 0 <= now - stamp < 5:
                return "changed"
            if verdict in (
                "matched",
                "position",
                "cash",
                "orders",
                "unavailable",
                "changed",
                "interrupted",
            ):
                return verdict
        except FileNotFoundError:
            return "checking"
        except (OSError, ValueError, TypeError):
            pass
        return "unavailable"
