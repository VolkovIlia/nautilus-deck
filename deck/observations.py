"""One bounded resource and feed summary per running node, sampled without a UI."""

import json
import platform
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from .node_status import read as read_status
from . import feed, resources

MODES = ("Paper", "Shadow", "Sandbox", "Live")
INTERVAL = 60
MAX_GAP = 90


def setup(db):
    db.execute(
        "CREATE TABLE IF NOT EXISTS observation(run TEXT PRIMARY KEY, data TEXT NOT NULL)"
    )


def metric(group, key, value):
    if value is None:
        return
    stats = group.setdefault(key, dict(n=0, total=0, peak=value))
    stats["n"] += 1
    stats["total"] = round(stats["total"] + value, 3)
    stats["peak"] = max(stats["peak"], value)


def sample(report, node, api, process, temp, group, session, tick, now):
    if not report:
        report.update(
            first=now,
            arch=platform.machine(),
            samples=0,
            groups={},
            gaps=0,
            covered=0,
            streak=0,
            longest=0,
            unhealthy=0,
            fresh=0,
            unavailable=0,
            reviews=0,
            missing=0,
        )
    state = node.get("feed", {}).get("state")
    healthy = node["phase"] == "running" and not any(
        node.get(k)
        for k in ("expired", "review", "recovery", "archive_error", "journal_error")
    )
    if not process or not api:
        report["missing"] += 1
        healthy = False
    if state == "fresh":
        report["fresh"] += 1
    elif state not in ("idle", "scheduled"):
        report["unavailable"] += 1
        healthy = False
    if node.get("review") or node.get("recovery"):
        report["reviews"] += 1
    if not healthy:
        report["unhealthy"] += 1
    if report["samples"]:
        elapsed = tick - report["tick"]
        if (
            report["session"] != session
            or not 0 < elapsed <= MAX_GAP
            or abs(now - report["last"] - elapsed) > 5
        ):
            report["gaps"] += 1
            report["streak"] = 0
        elif healthy and report["healthy"]:
            report["covered"] += elapsed
            report["streak"] += elapsed
            report["longest"] = max(report["streak"], report["longest"])
        else:
            report["streak"] = 0
    stats = report["groups"].setdefault(group, dict(count=0))
    stats["count"] += 1
    metric(stats, "temperature", temp)
    metric(stats, "api_rss", api.get("rss"))
    metric(stats, "node_rss", process.get("rss"))
    if api and process:
        metric(stats, "combined_rss", api["rss"] + process["rss"])
    if state == "fresh":
        metric(stats, "age_ms", node["feed"].get("age_ms"))
    # The first interval across a change of workload cannot be attributed to one group.
    if (
        report.get("group") == group
        and report.get("session") == session
        and 0 < tick - report["tick"] <= MAX_GAP
    ):
        metric(stats, "api_cpu", api.get("cpu"))
        metric(stats, "node_cpu", process.get("cpu"))
    report.update(
        session=session,
        tick=tick,
        last=now,
        samples=report["samples"] + 1,
        healthy=healthy,
        group=group,
    )


class Sampler:
    def __init__(self, root):
        self.root = root
        self.session = secrets.token_hex(12)
        self.previous = {}
        self.due = {}

    def poll(self, records, connected, research):
        tick = int(time.clock_gettime(time.CLOCK_BOOTTIME))
        ids = {r["id"] for r in records}
        self.due = {k: v for k, v in self.due.items() if k in ids}
        due = [r for r in records if tick >= self.due.get(r["id"], 0)]
        self.previous = {k: v for k, v in self.previous.items() if k in ids}
        if not due:
            return
        now = time.time()
        group = ("connected" if connected else "headless") + (
            "_research" if research else ""
        )
        try:
            temp = round(
                int(Path("/sys/class/thermal/thermal_zone0/temp").read_text()) / 1000, 1
            )
        except (ValueError, OSError):
            temp = None
        with closing(
            sqlite3.connect(
                (self.root / "deck.db").as_uri() + "?mode=rw",
                uri=True,
                timeout=0.25,
                isolation_level=None,
            )
        ) as db:
            for run in due:
                uid = run["id"]
                try:
                    node = read_status(self.root / uid / "status.json")
                except FileNotFoundError:
                    node = {"phase": "starting"}
                except (ValueError, OSError):
                    node = {"phase": "stale"}
                if not isinstance(node, dict):
                    node = {"phase": "stale"}
                if node.get("phase") == "starting":
                    if now - run.get("at", 0) <= 240:
                        continue
                    node["phase"] = "stale"
                if node.get("phase") not in ("running", "paused", "stale"):
                    continue
                if (
                    type(node.get("updated")) not in (int, float)
                    or not -1 <= now - node["updated"] <= 8
                ):
                    node["phase"] = "stale"
                feed.project(node, now)
                cache = self.previous.setdefault(uid, {})
                procs = {
                    p["run"]: p
                    for p in resources.usage(
                        [dict(run, phase=node["phase"])], self.root, cache
                    )
                }
                if uid not in procs:
                    continue
                row = db.execute(
                    "SELECT data FROM observation WHERE run=?", (uid,)
                ).fetchone()
                report = json.loads(row[0]) if row else {}
                sample(
                    report,
                    node,
                    procs.get(None, {}),
                    procs[uid],
                    temp,
                    group,
                    self.session,
                    tick,
                    int(now),
                )
                db.execute(
                    "INSERT OR REPLACE INTO observation VALUES (?,?)",
                    (uid, json.dumps(report, separators=(",", ":"))),
                )
                self.due[uid] = tick + INTERVAL


def report(db, run, strategies, risk, build, plugin):
    row = db.execute(
        "SELECT data FROM observation WHERE run=?", (run["id"],)
    ).fetchone()
    stats = json.loads(row[0]) if row else None
    if stats:
        for key in ("session", "tick"):
            stats.pop(key, None)
    strategy = run["strategy"]
    match = next((s for s in strategies if s["id"] == strategy["id"]), None)
    return dict(
        run=run["id"],
        mode=run["mode"],
        phase=run["phase"],
        manual=bool(run.get("manual")),
        started=run.get("at"),
        account=run.get("account", ""),
        strategy=strategy,
        risk=run.get("risk"),
        engine=run.get("engine_build"),
        code=run.get("code"),
        same_strategy=strategy == match
        and (not strategy.get("plugin") or bool(plugin and plugin == run.get("code"))),
        same_risk=risk == run.get("risk"),
        current_risk=risk,
        same_engine=bool(
            build
            and build.get("status") == "verified"
            and build == run.get("engine_build")
        ),
        interval=INTERVAL,
        max_gap=MAX_GAP,
        stats=stats,
        generated=int(time.time()),
    )
