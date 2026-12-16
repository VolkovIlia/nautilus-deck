"""Read bounded pages backwards from the append-only worker event log."""

import json
import math
import os

SCAN = 512 * 1024
PAYLOAD = 192 * 1024
LIMIT = 200


def finite(value):
    n = float(value)
    if not math.isfinite(n):
        raise ValueError("nonfinite value")
    return n


def page(path, kind, before=0, generation=""):
    try:
        stream = path.open("rb")
    except FileNotFoundError:
        if before or generation:
            raise ValueError("history removed") from None
        return dict(records=[], before=0, end=0, generation="", damaged=0)
    with stream:
        info = os.fstat(stream.fileno())
        version = str(info.st_ino)
        if (generation and generation != version) or before > info.st_size:
            raise ValueError("history changed")
        end = before or info.st_size
        # Include the byte just before the scan to recognize exact line boundaries.
        start = max(0, end - SCAN - 1)
        stream.seek(start)
        data = stream.read(end - start)
        if len(data) != end - start or (before and not data.endswith(b"\n")):
            raise ValueError("invalid cursor")
    # Ignore the unfinished last write. Never parse the fragment at the left edge.
    pos = data.rfind(b"\n") + 1
    end = start + pos
    if not pos and start:
        raise ValueError("record exceeds scan limit")
    records = []
    used = damaged = 0
    while pos and len(records) < LIMIT:
        left = data.rfind(b"\n", 0, pos - 1) + 1
        if not left and start:
            if pos == len(data):
                raise ValueError("record exceeds scan limit")
            break
        line = data[left:pos]
        try:
            event = json.loads(line, parse_float=finite, parse_constant=finite)
            if (
                not isinstance(event, dict)
                or type(event.get("time")) not in (int, float)
                or abs(event["time"]) > 8640000000000
            ):
                raise ValueError()
        except (ValueError, RecursionError):
            damaged += 1
            pos = left
            continue
        decision = (
            event.get("evaluation") if event.get("message") == "Evaluation" else None
        )
        if kind == "events" or (
            isinstance(decision, dict)
            and (
                kind == "all"
                or (kind == "orders") == (decision.get("reason") == "submitted")
            )
        ):
            if records and used + len(line) > PAYLOAD:
                break
            records.append(event)
            used += len(line)
        pos = left
    return dict(
        records=records[::-1],
        before=start + pos,
        end=end,
        generation=version,
        damaged=damaged,
    )
