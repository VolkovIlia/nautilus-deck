"""Both engines must produce the same execution evidence on the fixed RUB scenario."""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

base = Path(__file__).resolve().parents[1]
fork = Path(
    os.environ.get("FORK", base.parent / "nautilus_trader-moex-tbank")
).absolute()
standard = Path(
    os.environ.get("DECK_NAUTILUS_PYTHON", base / ".upstream/bin/python")
).absolute()
job = json.loads((base / "tests/sample.json").read_bytes())


def evaluate(engine, **changes):
    with TemporaryDirectory() as work:
        python = standard if engine == "standard" else fork / "python/.venv/bin/python"
        proc = subprocess.run(
            [python, "-I", base / "deck/launch.py"],
            cwd=work,
            timeout=30,
            env={
                "FORK": str(fork) if engine == "russian" else "/no-fork",
                "HOME": work,
                "PATH": "/usr/bin:/bin",
                "RAYON_NUM_THREADS": "1",
            },
            input=json.dumps(job | {"engine": engine} | changes).encode(),
            capture_output=True,
        )
        status = json.loads((Path(work) / "status.json").read_text())
        assert not proc.returncode, (status.get("error"), proc.stderr[-500:])
        assert status["phase"] == "done"
        status["evaluations"] = [
            ev["evaluation"]
            for line in (Path(work) / "history.jsonl").read_text().splitlines()
            if (ev := json.loads(line))["message"] == "Evaluation"
        ]
        return status


ru = evaluate("russian")
standard_run = evaluate("standard")
for key in ["curve", "order_log", "fills", "candles"]:
    assert ru[key] == standard_run[key], key
for run in (ru, standard_run):
    records = run["evaluations"]
    assert records[-1] == run["evaluation"]
    assert {"holding", "submitted", "flat"} <= {r["reason"] for r in records}
    submitted = {r["order"]: r for r in records if r["reason"] == "submitted"}
    assert len(submitted) == 10
    for order in run["order_log"]:
        r = submitted[order["id"]]
        assert r["ns"] == order["decision"]["ns"] and r["side"] == order["side"]
assert [r["reason"] for r in ru["evaluations"]] == [
    r["reason"] for r in standard_run["evaluations"]
]
assert {o["decision"]["kind"] for o in ru["order_log"]} == {"entry", "exit", "schedule"}
for o in ru["order_log"]:
    d = o["decision"]
    assert d["limit"] == o["price"] and d["quantity"] == o["qty"]
    assert int(d["ns"]) <= int(o["created"])
    assert d["close"] == d["reference"]
    if d["kind"] == "schedule":
        assert o["side"] == "SELL" and not d["exit"]
    else:
        assert d["signal"] == "trend"
        assert (float(d["ema_fast"]) > float(d["ema_slow"])) == (o["side"] == "BUY")
assert len(ru["fills"]) == 8
assert len(ru["order_log"]) == 10
assert all(x["origin"] == "robot" for x in ru["order_log"])
assert sum(x["status"] == "CANCELED" for x in ru["order_log"]) == 2
assert {x["order"] for x in ru["fills"]} == {
    o["id"] for o in ru["order_log"] if o["status"] == "FILLED"
}
assert ru["result"]["net_pnl"] == standard_run["result"]["net_pnl"] == "-1393.37"
print("MATCH: 10 orders, 8 fills, 2 cancels, all equity and OHLC samples")
usa = evaluate("standard", venue="XNAS", strategy=job["strategy"] | {"symbol": "AAPL"})
assert usa["result"]["currency"] == "USD" and usa["result"]["instrument"] == "AAPL.XNAS"
assert usa["fills"] and all(x["fee"].endswith("USD") for x in usa["fills"])
print("PASS: AAPL.XNAS, standard USD accounting")

sys.path.insert(0, str(base))
from deck.research import report


def compare_view(status, engine):
    return report(
        job
        | status
        | dict(
            id="sample",
            engine=engine,
            strategy=job["strategy"] | dict(name="EMA", version=1),
        )
    )


assert ru["evidence"] == standard_run["evidence"]
a, b = compare_view(ru, "russian"), compare_view(standard_run, "standard")
assert a["daily"] == b["daily"] and a["commission"] == b["commission"] == "936.27"
assert len(a["daily"]) == 20 and a["return_pct"] == -0.464457
print("PASS MOEX daily returns and commission", a["commission"], a["evidence"]["bars"])
fold = evaluate("russian", optimize=True)
report_fold = compare_view(fold, "russian")
assert fold["order_log"]
assert all(
    o["decision"][k] == fold["result"][k]
    for o in fold["order_log"]
    for k in ("fast", "slow")
)
assert report_fold["window"] == fold["selection"]["test"]
assert (
    report_fold["daily"][0]["time"]
    >= report_fold["window"][0]
    > report_fold["training"][1]
)
print("PASS held-out period", report_fold["window"])


custom = evaluate(
    "standard", strategy=job["strategy"] | dict(entry="above", exit="below", ticks=2)
)
assert custom["order_log"]
for o in custom["order_log"]:
    d = o["decision"]
    if d["kind"] in ("entry", "exit"):
        assert d["rule"] == ("above" if o["side"] == "BUY" else "below")
        assert "signal" not in d and "plugin" not in d
    assert d["ticks"] == 2 and d["reference"] != d["limit"]
plugin = base / "strategies/ema_rsi.py"
scripted = evaluate(
    "russian",
    plugin=str(plugin),
    code=hashlib.sha256(plugin.read_bytes()).hexdigest(),
    strategy=job["strategy"] | dict(plugin=plugin.stem),
)
entries = [o["decision"] for o in scripted["order_log"] if o["side"] == "BUY"]
assert entries and all(
    d["plugin"] == plugin.stem and float(d["rsi"]) < 65 and "signal" not in d
    for d in entries
)
print("PASS custom rules, tick offset and trusted Python decision evidence")
