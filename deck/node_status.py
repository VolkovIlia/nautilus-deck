"""Atomic node snapshots with two rotating slots for unchanged order history."""

import hashlib
import json
import os
from pathlib import Path

FIELDS = ("order_log", "fills")
ACTIVE = ("running", "paused")


def encode(value):
    return json.dumps(value, default=str, separators=(",", ":")).encode()


def stamp(path):
    try:
        info = path.stat()
        return info.st_ino, info.st_size, info.st_mtime_ns
    except FileNotFoundError:
        return None


class Publisher:
    """One writer per new run directory. Publish the reference last."""

    def __init__(self, directory):
        self.root = Path(directory)
        self.slot = 0
        self.digest = self.signature = None

    def replace(self, path, raw):
        pending = self.root / "next"
        pending.write_bytes(raw)
        os.replace(pending, path)

    def publish(self, status):
        target = self.root / "status.json"
        if status["phase"] not in ACTIVE or not any(status.get(k) for k in FIELDS):
            self.replace(target, encode(status))
            if self.signature is not None:
                # The standalone final report is already visible. A stalled reader
                # will reopen it if its slot has disappeared during cleanup.
                for slot in (0, 1):
                    try:
                        (self.root / f"orders-{slot}.json").unlink(missing_ok=True)
                    except OSError:
                        pass
                self.digest = self.signature = None
            return

        body = status.copy()
        raw = encode({key: body.pop(key) for key in FIELDS if key in body})
        digest = hashlib.sha256(raw).hexdigest()
        slot, signature = self.slot, self.signature
        if (
            digest != self.digest
            or stamp(self.root / f"orders-{slot}.json") != signature
        ):
            slot = 1 - slot
            path = self.root / f"orders-{slot}.json"
            self.replace(path, raw)
            signature = stamp(path)

        # Older readers cannot reconstruct this snapshot. Keep them read-only.
        body["_history"] = [slot, digest, body["phase"]]
        body["phase"] = "stale"
        self.replace(target, encode(body))
        self.slot, self.digest, self.signature = slot, digest, signature


def read(path):
    # A slow reader might lose its slot to two successive updates.
    for _ in range(3):
        data = json.loads(path.read_bytes())
        if not isinstance(data, dict):
            raise ValueError("Invalid node status")
        if "_history" not in data:
            return data
        ref = data.pop("_history")
        if not isinstance(ref, list) or len(ref) != 3:
            raise ValueError("Invalid history reference")
        slot, digest, phase = ref
        if (
            type(slot) is not int
            or slot not in (0, 1)
            or phase not in ACTIVE
            or data.get("phase") != "stale"
            or any(key in data for key in FIELDS)
        ):
            raise ValueError("Invalid history reference")
        try:
            raw = (path.parent / f"orders-{slot}.json").read_bytes()
        except FileNotFoundError:
            continue
        if hashlib.sha256(raw).hexdigest() != digest:
            continue
        orders = json.loads(raw)
        if (
            not isinstance(orders, dict)
            or not orders
            or any(
                key not in FIELDS or not isinstance(value, list)
                for key, value in orders.items()
            )
        ):
            raise ValueError("Invalid history payload")
        data.update(orders, phase=phase)
        return data
    raise ValueError("History does not match the node snapshot")
