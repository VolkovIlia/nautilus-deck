"""Stateless conditional sections for a single authenticated dashboard snapshot."""

import hashlib
import json
import secrets

_KEY = secrets.token_bytes(32)
CATALOG = ("audit", "catalogs", "plugins", "strategies", "adapters")
TERMINAL = ("done", "stopped", "failed", "unknown")


def tag(value):
    encoded = json.dumps(
        value, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode()
    return hashlib.blake2s(encoded, key=_KEY, digest_size=16).hexdigest()


def compact(state, previous):
    """Only reuse whole groups. Never merge individual order fields across ticks."""
    runs = state["runs"]
    closed = {r["id"]: r for r in runs if r["phase"] in TERMINAL}
    orders = {
        r["id"]: r["order_log"]
        for r in runs
        if r["id"] not in closed and "order_log" in r
    }
    versions = [tag({k: state[k] for k in CATALOG}), tag(closed), tag(orders)]
    prior = previous.split(".") if len(previous) == 98 else []
    catalog, history, log = [
        len(prior) == 3 and prior[i] == v for i, v in enumerate(versions)
    ]
    result = {k: v for k, v in state.items() if not (catalog and k in CATALOG)}
    result["_versions"] = ".".join(versions)
    result["runs"] = []
    for run in runs:
        uid = run["id"]
        if history and uid in closed:
            run = {"id": uid, "_reuse": "history"}
        elif log and uid in orders:
            run = {k: v for k, v in run.items() if k != "order_log"}
            run["_reuse"] = "orders"
        result["runs"].append(run)
    return result
