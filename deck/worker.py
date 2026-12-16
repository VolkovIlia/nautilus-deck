"""One isolated fork interpreter per run. Secrets arrive only on stdin."""

import asyncio
import fcntl
import hashlib
import json
import math
import os
import random
import resource
import socket
import sqlite3
import statistics
import sys
import time
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent))
from catalog_report import inspect_capture
from commands import Journal
from feed import snapshot as feed_snapshot
from node_status import Publisher
from order_archive import Recorder
from order_view import OrderSources, candle, order_view, outcome, reconcile_fees
from reconcile import recovery_state
from research import input_evidence
from supervision import Startup, Supervisor, clock as boot_clock, fresh_local

job = json.load(sys.stdin)
mode = job["mode"]
build_only = mode == "Paper" and bool(job.get("offline_build"))
streaming = bool(job.get("paper_socket"))
if streaming and (
    mode not in ("Paper", "Shadow")
    or job.get("token")
    or job.get("account")
    or job.get("profile")
    or job.get("venue", "MOEX") != "MOEX"
):
    raise ValueError("Invalid simulated feed route")
journal = Journal(job["id"]) if job.get("journal_commands") else None
archive = Recorder(journal) if journal else None
guard = (
    Supervisor(job["supervisor"])
    if mode == "Live" or (mode == "Training" and job.get("supervisor"))
    else None
)
strategy = job["strategy"]
official = job.get("engine") == "standard"
venue = job.get("venue", "MOEX")
if not official:
    root = Path(os.environ["FORK"])
    snapshot = Path(__file__).resolve().parents[1] / ".engine"
    build = job.get("engine_build")
    if build:
        import hashlib

        if build.get("manifest"):
            if (
                hashlib.sha256((snapshot / "SHA256SUMS").read_bytes()).hexdigest()
                != build["manifest"]
            ):
                raise RuntimeError("Engine changed before launch")
        elif snapshot.exists():
            raise RuntimeError("Unexpected engine snapshot")
    if snapshot.is_dir():
        root = snapshot
        sys.path.insert(0, str(root / "python"))
        from nautilus_trader import _libnautilus

        if not Path(_libnautilus.__file__).resolve().is_relative_to(root):
            raise RuntimeError("Engine loaded outside the snapshot")
if official or mode == "Training":
    if mode not in ("Backtest", "Training") and not (
        mode == "Data" and "history" in job
    ):
        raise ValueError("Unsupported standard engine mode")
    import standard as bt

    bt.configure(venue)
    WeeklyCash = bt.Cash
    session_zone = bt.zone
    settlement = bt.currency
    catalog = bt
else:
    sys.path.insert(0, str(root / "examples/live/russian"))
    import weekly_backtest as bt
    import weekly_catalog as catalog
    import weekly_live as paper
    from nautilus_trader.adapters import russian as ru
    from weekly_strategy import MOSCOW, RUB, WeeklyCash, WeeklyCashConfig

    session_zone = MOSCOW
    settlement = RUB
from nautilus_trader.adapters.sandbox import SandboxExecutionClientFactory
from nautilus_trader.common import Environment
from nautilus_trader.infrastructure import PostgresCacheConfig
from nautilus_trader.live import LiveNode, LiveRiskEngineConfig
from nautilus_trader.model import (
    Bar,
    Equity,
    InstrumentId,
    OrderSide,
    Price,
    Quantity,
    StrategyId,
    Symbol,
    TraderId,
)
from nautilus_trader.persistence import ParquetDataCatalog

iid = InstrumentId.from_str(
    strategy["symbol"] + ("-TQBR.MOEX" if venue == "MOEX" else "." + venue)
)
bars = catalog.bar_type(iid)
status = {"phase": "starting", "events": [], "curve": [], "fills": [], "orders": []}


publisher = Publisher(Path.cwd())


def publish(**kw):
    status.update(kw, updated=time.time(), boottime=boot_clock())
    publisher.publish(status)


def event(message, **kw):
    record = dict(time=int(time.time()), message=message) | kw
    if message != "Evaluation":
        status["events"] = (status["events"] + [record])[-60:]
    with open("history.jsonl", "a") as f:
        print(json.dumps(record, default=str), file=f)


def sample():
    Path("sample").mkdir()
    data = ParquetDataCatalog(str(Path("sample").absolute()))
    price = lambda x: Price.from_str(f"{x:.2f}")
    eq = Equity(
        iid,
        Symbol(strategy["symbol"]),
        settlement,
        2,
        price(0.01),
        0,
        0,
        lot_size=Quantity.from_str("10" if venue == "MOEX" else "1"),
    )
    data.write_instruments([eq])
    rng = random.Random(strategy["symbol"])
    rows = []
    last = 274
    for day in range(90):
        d = bt.instant("2026-07-01") + timedelta(days=day)
        if d.weekday() >= 5:
            continue
        for hour in range(10, 19 if venue == "MOEX" else 17):
            t = bt.ns(d + timedelta(hours=hour))
            close = last + rng.gauss(0.035, 0.77) + 0.34 * math.sin(len(rows) / 9)
            rows.append(
                Bar(
                    bars,
                    price(last),
                    price(max(last, close) + 0.22),
                    price(min(last, close) - 0.23),
                    price(close),
                    Quantity.from_str("1000000"),
                    t,
                    t + 10**9,
                )
            )
            last = close
    data.write_bars(rows)
    return Path("sample").absolute()


class Robot(WeeklyCash):
    paused = False

    def __init__(self, config):
        config.allocation = Decimal(strategy.get("allocation", 80)) / 100
        super().__init__(config)
        self.sources = OrderSources(job)
        self.changed_orders = set()
        self.assessment = None
        self.pending_signal = None
        self.bar_signal = None
        self.quote_exit = False
        self.order_decision = None
        self.periods = (config.fast, config.slow)
        self.manual_order = False
        self.refresh_orders = True

    def project_orders(self):
        orders = self.cache.orders(instrument_id=iid, strategy_id=self.strategy_id)
        orders = sorted(orders, key=lambda o: o.ts_last, reverse=True)
        recent = []
        observations = []
        for i, order in enumerate(orders):
            visible = mode == "Backtest" or i < 100 or not order.is_closed
            changed = str(order.client_order_id) in self.changed_orders
            if not visible and not changed:
                continue
            view = self.sources.project(self.cache, order)
            if visible:
                recent.append(view)
            # Do not copy the entire closed PostgreSQL history into every restart.
            if journal and (
                changed
                or not order.is_closed
                or not view.get("restored")
                or view["id"] in archive.seen
                or view["id"] in journal.watching
            ):
                observations.append(view)
        status["order_log"] = recent
        if journal:
            try:
                journal.observe(observations)
            except sqlite3.Error:
                status["journal_error"] = True
            try:
                archive.record(reversed(observations), status.get("candles", []))
                self.changed_orders.clear()
            except sqlite3.Error:
                status["archive_error"] = True
        self.refresh_orders = False

    def project_stop(self):
        self.project_orders()

    def on_stop(self):
        try:
            self.project_stop()
        finally:
            super().on_stop()

    def submit_order(self, order, *args, **kwargs):
        # LiveNode may dispatch OrderInitialized after the command handler returns.
        if journal and self.manual_order:
            journal.target(order.client_order_id)
        self.changed_orders.add(str(order.client_order_id))
        decision = self.order_decision
        if decision:
            decision = dict(decision, quantity=str(order.quantity))
            if getattr(order, "price", None) is not None:
                decision["limit"] = str(order.price)
        self.sources.record(self.cache, order, self.manual_order, decision)
        result = super().submit_order(order, *args, **kwargs)
        self.observe(
            reason="submitted",
            order=str(order.client_order_id),
            side="BUY" if order.is_buy else "SELL",
            qty=str(order.quantity),
            price=decision.get("limit") if decision else None,
        )
        return result

    def cancel_order(self, client_order_id, *args, **kwargs):
        result = super().cancel_order(client_order_id, *args, **kwargs)
        self.observe(reason="cancel", order=str(client_order_id))
        return result

    def observe(self, **fields):
        if self.assessment is not None:
            self.assessment.update(fields)

    def _owned_units(self):
        units = super()._owned_units()
        self.observe(units=str(units))
        return units

    def _has_working_orders(self, instrument_id):
        working = super()._has_working_orders(instrument_id)
        self.observe(working=working)
        return working

    def _check_entry_floor(self, account, cash):
        self.observe(cash=str(cash))
        return super()._check_entry_floor(account, cash)

    def update_indicators(self, bar):
        super().update_indicators(bar)
        self.note_bar()

    def note_bar(self):
        if mode != "Backtest" and not job.get("manual"):
            target = self.periods[1]
            count = status.get("warmup", {}).get("count", 0)
            status["warmup"] = dict(
                count=min(count + 1, target),
                target=target,
                ready=bool(self.channel.initialized),
            )

    def on_order_initialized(self, e):
        self.refresh_orders = True

    def signals(self, bar, high):
        decision = super().signals(bar, high)
        if strategy.get("entry"):
            rules = {
                "above": self.fast.value > self.slow.value,
                "below": self.fast.value < self.slow.value,
                "oversold": self.rsi.value < 30,
                "recovered": self.rsi.value >= 55,
                "breakout": float(bar.close.as_decimal()) > high,
                "crossdown": float(bar.close.as_decimal()) < self.fast.value,
            }
            decision = rules[strategy["entry"]], rules[strategy["exit"]]
        if job.get("plugin"):
            decision = plugin.decide(
                bar, self.fast.value, self.slow.value, self.rsi.value, high
            )
        # Tie indicator evidence to this bar only, including the pre-update channel.
        self.pending_signal = (
            bar,
            dict(
                ns=str(bar.ts_event),
                close=str(bar.close),
                fast=self.periods[0],
                slow=self.periods[1],
                ema_fast=str(self.fast.value),
                ema_slow=str(self.slow.value),
                rsi=str(self.rsi.value),
                upper=str(high),
                enter=bool(decision[0]),
                exit=bool(decision[1]),
            ),
        )
        event(
            "Buy" if decision[0] else "Exit" if decision[1] else "Wait",
            time=bar.ts_event // 10**9,
            close=str(bar.close),
            fast=round(self.fast.value, 3),
            slow=round(self.slow.value, 3),
            rsi=round(self.rsi.value, 2),
        )
        return decision

    def _trade_bar(self, bar, enter, exit_now):
        pending, self.pending_signal = self.pending_signal, None
        self.bar_signal = pending[1] if pending and pending[0] is bar else None
        info = self.assessment = (
            dict(
                self.bar_signal,
                time=bar.ts_event // 10**9,
                effective_exit=bool(exit_now),
                volume=str(bar.volume),
            )
            if self.bar_signal
            else None
        )
        try:
            if self.paused:
                self.observe(reason="paused")
            elif mode == "Live" and expired():
                self.observe(reason="expired")
            else:
                super()._trade_bar(bar, enter, exit_now)
            if info is not None:
                info["halted"] = bool(
                    self.halt if official or mode == "Training" else self.risk_halted
                )
                info["reason"] = outcome(info)
                status["evaluation"] = info
                event("Evaluation", time=info["time"], evaluation=info)
        finally:
            self.bar_signal = self.assessment = None
        if mode == "Backtest":
            account = self.portfolio.account(**self.account_scope)
            equity = self.measure_equity(account.balance_total(settlement).as_decimal())
            event(
                "Snapshot",
                time=self.clock.timestamp_ns() // 10**9,
                equity=str(equity),
                cash=str(account.balance_total(settlement).as_decimal()),
                units=str(self._owned_units()),
                close=str(bar.close),
            )
            status["curve"].append([bar.ts_event // 10**9, str(equity), str(bar.close)])

    def supervised(self, review=""):
        if guard is None or guard.check(review):
            return True
        changed = not job.get("recovery")
        self.paused = True
        job["recovery"] = True
        if changed:
            event("API supervision interrupted")
        return False

    def explain(self, side, requested, reference):
        context = dict(
            reference=str(reference),
            requested=str(requested),
            ticks=0 if self.manual_order else strategy["ticks"],
        )
        if self.manual_order:
            return dict(context, kind="manual")
        selling = side == OrderSide.SELL
        halted = self.halt if official or mode == "Training" else self.risk_halted
        if self.quote_exit:
            return dict(
                context, kind="risk" if halted else "quote", ns=str(self.quote.ts_event)
            )
        if not self.bar_signal:
            return None
        context.update(self.bar_signal)
        if selling and halted:
            return dict(context, kind="risk")
        if selling and not context["exit"]:
            return dict(context, kind="schedule")
        kind = "exit" if selling else "entry"
        if job.get("plugin"):
            return dict(context, kind=kind, plugin=strategy["plugin"])
        if strategy.get("entry"):
            return dict(context, kind=kind, rule=strategy[kind])
        return dict(context, kind=kind, signal=strategy["signal"])

    def place(self, side, quantity, *, reference=None):
        if not self.supervised():
            self.observe(reason="supervision")
            if self.manual_order:
                raise Blocked("API supervision interrupted")
            return
        if (
            job.get("recovery")
            or getattr(self, "startup", None)
            or (self.paused and side == OrderSide.BUY)
        ):
            if self.manual_order:
                raise Blocked("Paused")
            self.observe(reason="paused")
            event("Blocked: paused")
            return
        if streaming and not self.quote_fresh():
            if self.manual_order:
                raise Blocked("Stale quote")
            self.observe(reason="quote")
            return
        if mode == "Live" and (not self.quote_fresh() or expired()):
            if self.manual_order:
                raise Blocked("Daily profile expired" if expired() else "Stale quote")
            self.observe(reason="expired" if expired() else "quote")
            event("Blocked: quote or risk expired")
            return
        requested = quantity
        if streaming or mode in ("Live", "Sandbox", "Training"):
            cap = Decimal(job["risk"]["order"])
            lot = self.cache.instrument(iid).lot_size.as_decimal()
            if streaming and side == OrderSide.BUY:
                cap = min(cap, Decimal(job["risk"]["position"]) - self._owned_units())
            quantity = min(quantity, cap) // lot * lot
            if quantity <= 0:
                if self.manual_order:
                    raise Blocked("Quantity or lot")
                self.observe(reason="lot")
                event("Blocked: lot")
                return
        self.order_decision = self.explain(side, requested, reference)
        try:
            super().place(side, quantity, reference=reference)
        finally:
            self.order_decision = None
        self.refresh_orders = True
        event(
            "Submit " + str(side),
            time=self.clock.timestamp_ns() // 10**9,
            quantity=str(quantity),
            price=str(reference),
        )

    def on_order_filled(self, e):
        status["fills"] = (
            status["fills"]
            + [
                dict(
                    time=e.ts_event // 10**9,
                    order=str(e.client_order_id),
                    side=str(e.order_side),
                    qty=str(e.last_qty),
                    price=str(e.last_px),
                    fee=str(e.commission) if e.commission is not None else None,
                )
            ]
        )[-5000 if mode == "Backtest" else -500 :]
        event("Fill", **status["fills"][-1])


def backtest():
    os.nice(10)
    resource.setrlimit(resource.RLIMIT_CPU, (240, 250))
    if hasattr(os, "sched_setaffinity"):
        os.sched_setaffinity(0, {max(os.sched_getaffinity(0))})
    path = sample() if not job.get("data") else Path(job["data"]) / "catalog"
    data = ParquetDataCatalog(str(path))
    if job.get("catalog_check"):
        expected = job["catalog_check"]
        observed = inspect_capture(data, iid, bars, expected["result"])
        if any(observed[k] != value for k, value in expected.items()):
            raise ValueError("Данные каталога изменились. Повторите загрузку.")
    start, end = job["start"], job["end"]
    first = bt.ns(bt.instant(start))
    last = bt.ns(bt.instant(end, bt.last_hour + 1 if official else 19))
    rows = data.query_bars(
        [str(bars)], bt.ns(bt.instant(start) - timedelta(days=14)), last
    )
    status["gaps"] = sum(
        a.ts_event + 3600 * 10**9 < b.ts_event
        and datetime.fromtimestamp(a.ts_event / 1e9, session_zone).date()
        == datetime.fromtimestamp(b.ts_event / 1e9, session_zone).date()
        for a, b in zip(rows, rows[1:])
    )
    if (
        sum(b.ts_init < first for b in rows) < strategy["slow"]
        or rows[-1].ts_event < bt.ns(bt.instant(end, 16))
        or any(a.ts_event >= b.ts_event for a, b in zip(rows, rows[1:]))
    ):
        raise ValueError("coverage")
    if not official:
        bt.WeeklyCash = Robot
    options = {"factory": Robot} if official else {}
    if job.get("optimize"):
        split = bt.instant(end) - timedelta(days=6)
        split -= timedelta(days=split.weekday())
        if split <= bt.instant(start) + timedelta(days=5):
            raise ValueError("Подбор требует минимум три недели")
        training = [start, (split - timedelta(days=3)).date().isoformat()]
        candidates = list(
            dict.fromkeys([(strategy["fast"], strategy["slow"]), (5, 20), (12, 48)])
        )
        scores = []
        for fast, slow in candidates:
            out = bt.run_fold(
                path,
                str(iid),
                strategy["signal"],
                fast,
                slow,
                training,
                Decimal(job["fee"]),
                limit_offset_ticks=strategy["ticks"],
                **options,
            )
            scores.append(
                dict(
                    fast=fast,
                    slow=slow,
                    net=out["net_pnl" if official else "net_pnl_rub"],
                )
            )
        winner = max(scores, key=lambda x: Decimal(x["net"]))
        start = split.date().isoformat()
        strategy.update(fast=winner["fast"], slow=winner["slow"])
        status.update(
            curve=[],
            events=[],
            fills=[],
            selection=dict(
                training=training, scores=scores, winner=winner, test=[start, end]
            ),
        )
        status.pop("evaluation", None)
        # A cursor from a training fold must never address held-out records.
        Path("next-history").write_bytes(b"")
        os.replace("next-history", "history.jsonl")
    result = bt.run_fold(
        path,
        str(iid),
        strategy["signal"],
        strategy["fast"],
        strategy["slow"],
        (start, end),
        Decimal(job["fee"]),
        limit_offset_ticks=strategy["ticks"],
        **options,
    )
    if not official:
        result.update(
            net_pnl=result["net_pnl_rub"],
            final_cash=result["final_cash_rub"],
            currency="RUB",
        )
    status["evidence"] = input_evidence(
        rows, bt.ns(bt.instant(start) - timedelta(days=14)), last
    )
    status["candles"] = [
        [b.ts_event // 10**9, str(b.open), str(b.high), str(b.low), str(b.close)]
        for b in rows
        if b.ts_event >= bt.ns(bt.instant(start))
    ]
    curve = status["curve"]
    if not curve:
        raise ValueError("empty")
    curve.append(
        [
            rows[-1].ts_event // 10**9 + 1,
            result["final_cash" if official else "final_cash_rub"],
            str(rows[-1].close),
        ]
    )
    daily = {
        datetime.fromtimestamp(t, session_zone).date(): float(v) for t, v, _ in curve
    }
    values = [300000, *daily.values()]
    returns = [b / a - 1 for a, b in zip(values, values[1:])]
    sigma = statistics.pstdev(returns)
    down = math.sqrt(statistics.mean(min(0, x) ** 2 for x in returns))
    mean = statistics.mean(returns) * math.sqrt(252)
    pnl = [b - a for a, b in zip(values, values[1:])]
    loss = -sum(min(0, x) for x in pnl)
    trades = []
    running = qty = Decimal(0)
    for fill in status["fills"]:
        if fill["fee"] is None:
            trades.clear()
            break
        sign = 1 if fill["side"] == "BUY" else -1
        size = sign * Decimal(fill["qty"])
        qty += size
        running -= size * Decimal(fill["price"]) + Decimal(fill["fee"].split()[0])
        if qty == 0:
            trades.append(running)
            running = Decimal(0)
    losses = -sum(min(0, x) for x in trades)
    result["pf"] = (
        str(round(sum(max(0, x) for x in trades) / losses, 3)) if losses else None
    )
    result["hold_pct"] = round((float(curve[-1][2]) / float(curve[0][2]) - 1) * 100, 2)
    result.update(
        sharpe=round(mean / sigma, 3) if sigma else None,
        sortino=round(mean / down, 3) if down else None,
        daily_pf=round(sum(max(0, x) for x in pnl) / loss, 3) if loss else None,
    )
    publish(phase="done", result=result)


def expired():
    return time.time() >= job.get("midnight", 0) + 86400


class Managed(Robot):
    startup = Startup(job["id"]) if job.get("startup_check") else None
    paused = bool(job.get("recovery") or startup)

    @staticmethod
    def open_summary(orders):
        return [
            dict(
                id=str(o.client_order_id),
                side=str(o.side),
                qty=str(o.quantity),
                price=str(o.price),
                status=str(o.status),
            )
            for o in orders
        ]

    def project_stop(self):
        self.project_orders()
        orders = self.cache.orders_open(instrument_id=iid, strategy_id=self.strategy_id)
        free, locked, total = self.wallet()
        status.update(
            orders=self.open_summary(orders),
            units=str(self._owned_units()),
            cash=free,
            cash_locked=locked,
            cash_total=total,
        )

    def on_quote(self, quote):
        super().on_quote(quote)
        if (
            quote.instrument_id == iid
            and self.quote_fresh()
            and self.quote.ts_event == quote.ts_event
        ):
            candle(
                status.setdefault("candles", []), quote.ts_event, str(quote.bid_price)
            )

    def _trade_bar(self, bar, enter, exit_now):
        if not job.get("manual"):
            super()._trade_bar(bar, enter, exit_now)

    def _exit_on_quote(self):
        if not job.get("manual"):
            self.quote_exit = True
            try:
                super()._exit_on_quote()
            finally:
                self.quote_exit = False

    def on_start(self):
        if mode in ("Live", "Sandbox") and self.cache.orders_open(
            instrument_id=iid, strategy_id=self.strategy_id
        ):
            self.paused = True
            job["recovery"] = True
            event("Review restored orders")
        super().on_start()
        self.clock.set_timer("deck", timedelta(seconds=1), callback=self.tick)

    def market_check(self):
        if not self.paused and not (mode == "Live" and expired()):
            super().market_check()
        elif self.subscribed:
            self._refresh_quote()

    def tick(self, _):
        self.supervised()
        if mode == "Live" and expired():
            if not self.paused:
                event("Daily profile expired")
            self.paused = True
        instrument = self.cache.instrument(iid)
        if instrument is not None:
            status["price_step"] = str(instrument.price_increment.as_decimal())
            if instrument.lot_size is not None:
                status["lot_size"] = int(instrument.lot_size.as_decimal())
        orders = self.cache.orders_open(instrument_id=iid, strategy_id=self.strategy_id)
        try:
            cmd = json.loads(channel.recv(4096))
        except BlockingIOError:
            cmd = None
        if self.startup:
            fingerprint = self.recovery_state(orders)
            if orders:
                verdict = "orders"
            elif (
                job.get("recovery")
                or (mode == "Live" and expired())
                or (cmd and cmd["op"] in ("pause", "stop", "cancel"))
            ):
                verdict = "interrupted"
            else:
                verdict = self.startup.poll(fingerprint, job.get("first", 0))
            status["startup"] = verdict
            status["startup_state"] = fingerprint if verdict == "checking" else ""
            if verdict not in ("checking", "scheduled"):
                self.startup = None
                self.paused = verdict != "matched"
                job["recovery"] = self.paused
                event("Startup check", result=verdict)
        if cmd:
            self.dispatch(cmd, orders)
        wallet = self.wallet()
        cash = wallet[0]
        feed = feed_snapshot(
            now_ns=self.clock.timestamp_ns(),
            quote_ns=self.quote.ts_event if self.quote is not None else None,
            fresh=self.quote_fresh(),
            subscribed=mode == "Training" or self.subscribed,
            first_trade=self.weekly_config.first_trade,
            cash_available=cash is not None,
        )
        feed["max_age_ms"] = 5000 if mode == "Training" else 15000
        if status.get("feed", {}).get("state") != feed["state"]:
            event("Quote feed", **feed)
        quote = self.quote if feed["state"] == "fresh" else None
        if (
            self.refresh_orders
            or not hasattr(self, "last_projection")
            or boot_clock() - self.last_projection >= 10
        ):
            self.project_orders()
            self.last_projection = boot_clock()
        if not hasattr(self, "snapshot_time") or boot_clock() - self.snapshot_time > 60:
            self.snapshot_time = boot_clock()
            event(
                "Snapshot",
                cash=str(cash),
                units=str(self._owned_units()),
                orders=len(orders),
                bid=str(quote.bid_price) if quote else None,
            )
        publish(
            phase="paused" if self.paused else "running",
            feed=feed,
            recovery=bool(job.get("recovery")),
            trade_state=recovery_state(
                job["id"], self._owned_units(), status.get("order_log", []), wallet
            )
            if job.get("id")
            else "",
            recovery_state=self.recovery_state(orders)
            if job.get("recovery") and job.get("id")
            else "",
            supervised=guard is not None,
            api_online=guard.available if guard else False,
            review=guard.review if guard else "",
            expired=mode == "Live" and expired(),
            cash=cash,
            cash_locked=wallet[1],
            cash_total=wallet[2],
            units=str(self._owned_units()),
            bid=str(quote.bid_price) if quote else None,
            ask=str(quote.ask_price) if quote else None,
            orders=self.open_summary(orders),
        )

    def dispatch(self, cmd, orders):
        emergency = cmd["op"] in ("stop", "pause", "cancel")
        recorded = False
        try:
            if journal:
                try:
                    recorded = journal.begin(cmd)
                except sqlite3.Error:
                    status["journal_error"] = True
                    if not emergency:
                        raise
                else:
                    if not recorded:
                        return
            self.command(cmd, orders)
            result = {"state": "processed"}
        except Blocked as exc:
            result = {"state": "blocked", "reason": str(exc)}
        except Exception as exc:
            result = {"state": "unknown", "reason": type(exc).__name__}
        receipt = dict(id=cmd["id"], op=cmd["op"], at=time.time(), **result)
        status["receipt"] = receipt
        if recorded:
            try:
                journal.finish(receipt)
            except sqlite3.Error:
                status["journal_error"] = True
        event(
            result["state"].capitalize() + " " + cmd["op"],
            id=cmd["id"],
            reason=result.get("reason", ""),
        )

    def wallet(self):
        acc = self.portfolio.account(**self.account_scope)
        if acc is None:
            return (None, None, None)
        return tuple(
            str(m.as_decimal()) if m is not None else None
            for m in (
                acc.balance_free(settlement),
                acc.balance_locked(settlement),
                acc.balance_total(settlement),
            )
        )

    def recovery_state(self, orders):
        return recovery_state(
            job["id"],
            self._owned_units(),
            [order_view(o, "unknown") for o in orders],
            self.wallet(),
        )

    def command(self, c, orders):
        op = c["op"]
        client = self.weekly_config.exec_client
        if not fresh_local(c, "at"):
            raise Blocked("Timeout")
        if (
            op == "resume"
            and (mode in ("Live", "Sandbox") or job.get("startup_check"))
            and time.time_ns() < job.get("first", 0)
        ):
            raise Blocked("Before scheduled start")
        if self.startup and op not in ("stop", "pause", "cancel"):
            raise Blocked("Startup check pending")
        if op in ("buy", "sell", "close", "replace") and self.failure:
            raise Blocked("Node failure")
        if op == "pause":
            self.paused = True
        elif op == "stop":
            self.paused = True
            self.stop_node()
        elif op == "cancel":
            targets = [
                o
                for o in orders
                if not c["order"] or c["order"] == str(o.client_order_id)
            ]
            if c["order"] and not targets:
                raise Blocked("Order no longer active")
            for order in targets:
                if journal:
                    try:
                        journal.target(order.client_order_id)
                    except sqlite3.Error:
                        status["journal_error"] = True
                self.cancel_order(order.client_order_id, client_id=client)
        else:
            if mode == "Live" and expired():
                raise Blocked("Daily profile expired")
            if op == "resume" and (
                mode in ("Live", "Sandbox") or c.get("recovery_state")
            ):
                if not self.paused or bool(job.get("recovery")) != bool(
                    c.get("recovery_state")
                ):
                    raise Blocked("Recovery state changed")
                if job.get("recovery") and c["recovery_state"] != self.recovery_state(
                    orders
                ):
                    raise Blocked("Recovery state changed")
            if guard:
                if c.get("epoch") != guard.epoch or not self.supervised(
                    c.get("review", "") if op == "resume" else ""
                ):
                    raise Blocked("API supervision interrupted")
            if op == "resume":
                if job.get("recovery") and status.get("startup"):
                    status["startup"] = "reviewed"
                job["recovery"] = False
                self.paused = False
                return
            if job.get("recovery"):
                raise Blocked("Awaiting reconciliation review")
            if time.time_ns() < self.weekly_config.first_trade:
                raise Blocked("Before scheduled start")
            if (mode != "Training" and not self.subscribed) or not self.quote_fresh():
                raise Blocked("Stale quote")
            if (mode in ("Live", "Sandbox") or c.get("trade_state")) and (
                not c.get("trade_state")
                or not job.get("id")
                or c["trade_state"] != self.recovery_state(orders)
            ):
                raise Blocked("Trade state changed")
            if not status.get("price_step") or Decimal(c["price"]) % Decimal(
                status["price_step"]
            ):
                raise Blocked("Price off tick")
            if op == "replace":
                if self.paused:
                    raise Blocked("Paused")
                order = next(
                    (o for o in orders if c["order"] == str(o.client_order_id)), None
                )
                if order is None:
                    raise Blocked("Order no longer active")
                if journal:
                    journal.target(order.client_order_id)
                self.modify_order(
                    order.client_order_id,
                    price=Price.from_str(c["price"]),
                    client_id=client,
                )
                return
            if self._has_working_orders(iid):
                raise Blocked("Order pending")
            owned = self._owned_units()
            amount = owned if op == "close" else Decimal(c["qty"])
            lot = self.cache.instrument(iid).lot_size.as_decimal()
            if amount <= 0 or amount % lot or amount > job["risk"]["order"]:
                raise Blocked("Quantity or lot")
            if op == "buy" and time.time_ns() >= self.weekly_config.final_exit:
                raise Blocked("Trading window closed")
            if op == "buy" and (
                self.risk_halted
                or self.paused
                or owned + amount > job["risk"]["position"]
            ):
                raise Blocked("Paused or position cap")
            if op != "buy" and amount > owned:
                raise Blocked("Uncovered sale")
            # Manual DAY orders use the exact entered price without strategy offsets.
            ref = Price.from_str(c["price"])
            saved = self.weekly_config.limit_offset_ticks
            try:
                self.manual_order = True
                self.weekly_config.limit_offset_ticks = 0
                self.place(
                    OrderSide.BUY if op == "buy" else OrderSide.SELL,
                    amount,
                    reference=ref,
                )
            finally:
                self.manual_order = False
                self.weekly_config.limit_offset_ticks = saved

    def on_order_event(self, e):
        self.changed_orders.add(str(e.client_order_id))
        self.refresh_orders = True
        event(type(e).__name__, order=str(e.client_order_id))


class Blocked(Exception):
    pass


async def verify(factory, *args, **kwargs):
    return await factory(*args, **kwargs)


class Training(Managed):
    """Use the same control and order callbacks as a broker-connected node."""

    def on_start(self):
        from nautilus_trader.model import BarType

        self.deadline = time.monotonic() + 1800
        self.training_bars = BarType.from_str(f"{iid}-1-SECOND-BID-EXTERNAL")
        self.weekly_config = self.settings
        self.quote = None
        self.risk_halted = False
        self.subscribe_quotes(iid)
        self.clock.set_timer("deck", timedelta(seconds=1), callback=self.tick)
        event("Training started")

    def on_stop(self):
        self.project_stop()
        self.unsubscribe_quotes(iid)
        if "deck" in self.clock.timer_names():
            self.clock.cancel_timer("deck")

    def tick(self, timer):
        if time.monotonic() >= self.deadline:
            self.paused = True
            self.stop_node()
            return
        super().tick(timer)

    def _has_working_orders(self, instrument):
        return any(not o.is_closed for o in self.cache.orders(instrument_id=instrument))

    def quote_fresh(self):
        return (
            self.quote is not None
            and 0 <= time.time_ns() - self.quote.ts_event <= 5 * 10**9
        )

    def price(self, side, ref):
        if self.manual_order:
            return ref
        return super().price(side, ref)

    def on_quote(self, quote):
        if (
            quote.instrument_id != iid
            or self.quote is not None
            and quote.ts_event <= self.quote.ts_event
        ):
            return
        self.quote = quote
        now = quote.ts_event
        p = quote.bid_price
        ohlc = status.setdefault("candles", [])
        candle(ohlc, now, str(p), seconds=1)
        if self.paused or job.get("manual") or not self.quote_fresh():
            return
        bar = Bar(self.training_bars, p, p, p, p, Quantity.from_str("10000"), now, now)
        high = self.channel.upper
        ready = self.channel.initialized
        for indicator in (self.fast, self.slow, self.rsi, self.channel):
            indicator.handle_bar(bar)
        self.note_bar()
        if not ready:
            return
        enter, exit_now = self.signals(bar, high)
        self._trade_bar(bar, enter, exit_now)


def train():
    from training import node_for

    node = node_for(iid, settlement, strategy["symbol"])
    robot = Training(
        SimpleNamespace(
            iid=iid,
            fast=strategy["fast"],
            slow=strategy["slow"],
            signal=strategy["signal"],
            ticks=strategy["ticks"],
            limit_offset_ticks=strategy["ticks"],
            first_trade=job.get("first", 0),
            final_exit=2**63 - 1,
            exec_client=None,
        )
    )
    robot.stop_node = node.handle().stop
    node.add_strategy(robot)
    try:
        node.run()
    finally:
        node.dispose()
    publish(phase="stopped")


class StreamPaper(Managed):
    """Use the native weekly strategy and a persistent external subscription."""

    def quote_fresh(self):
        stream = status["stream"]
        return (
            stream["connected"]
            and super().quote_fresh()
            and self.quote.ts_event >= stream["since"]
        )

    def market_check(self):
        if not self.subscribed:
            self.subscribe_quotes(iid, client_id=self.weekly_config.data_client)
            self.subscribed = True
        if self.paused:
            return
        now = self.clock.utc_now()
        if not job.get("manual"):
            if (
                self.risk_halted
                or self.clock.timestamp_ns() >= self.weekly_config.final_exit
            ):
                self._cancel_resting_entry()
                self._exit_on_quote()
            if status["stream"]["history"] == "error":
                self.requested_close = None
            self._request_closed_bars(
                now,
                warmup_only=self.clock.timestamp_ns() < self.weekly_config.first_trade
                or not self.last_bar
                and not self.quote_fresh(),
            )


def live():
    from nautilus_trader.live import LiveExecutionEngineConfig
    from nautilus_trader.model import ClientId

    token = None if streaming else job["token"]
    real = mode == "Live"
    account = job["account"]
    sid = StrategyId("DECK-001")
    data_id = ru.TBANK_CLIENT_ID
    exec_id = account_id = None
    builder = (
        LiveNode.builder(
            "DECK",
            TraderId("DECK-001"),
            Environment.LIVE if real else Environment.SANDBOX,
        )
        .with_reconciliation(mode in ("Sandbox", "Live"))
        .with_risk_engine_config(
            LiveRiskEngineConfig(bypass=False, max_order_submit_rate="4/00:01:00")
        )
    )
    if mode in ("Paper", "Shadow"):
        if streaming:
            from paper_client import Config, Factory
            from paper_protocol import describe

            path = job["paper_socket"]
            try:
                ref = asyncio.run(describe(path, strategy["symbol"]))
            except Exception:
                publish(
                    phase="failed",
                    error="Проверьте локальный источник и параметры инструмента TQBR",
                )
                return
            tick = Price.from_str(ref["step"])
            instrument = Equity(
                iid,
                Symbol(ref["symbol"]),
                settlement,
                tick.precision,
                tick,
                0,
                0,
                lot_size=Quantity.from_str(str(ref["lot"])),
            )
            data_id = ClientId("LOCAL")
            status.update(
                lot_size=ref["lot"],
                price_step=ref["step"],
                stream=dict(
                    connected=False,
                    retries=0,
                    history="manual" if job.get("manual") else "waiting",
                ),
            )
            data = Config(
                path=path,
                ref=ref,
                instrument=instrument,
                bars=bars,
                stats=status["stream"],
            )
        else:
            provider, (instrument,) = ru.TBankInstrumentProvider.from_shares(
                json.dumps([job["share"]]), time.time_ns()
            )
            if instrument.id != iid:
                raise ValueError("Reference mismatch")
            mapping = ru.RussianBarMapping(
                bars, instrument.price_precision, 0, str(instrument.lot_size)
            )
            data = ru.TBankDataClientConfig(
                [(mapping, job["share"]["uid"])],
                job["environment"],
                token,
                12,
                provider=provider,
            )
        builder = builder.add_simulated_exec_client(
            "MOEX", SandboxExecutionClientFactory(), paper._paper_execution(iid.venue)
        )
    else:
        directory = Path(job["profile"])
        owner = (directory / "owner.lock").open("a")
        fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        manifest = (directory / "manifest.json").read_text()
        inventory = json.loads(manifest)
        manifests = (
            [json.dumps(x) for x in inventory]
            if isinstance(inventory, list)
            else [manifest]
        )
        mappings = [json.loads(m)["mapping"] for m in manifests]
        selected = [m for m in mappings if m.get("instrument") == str(iid)]
        if len(selected) == 1:
            status.update(
                instrument_uid=selected[0].get("uid"),
                lot_size=selected[0].get("lot_size"),
            )
        terms = (directory / "terms.json").read_text()
        journal = directory / "execution.journal"
        postgres = job.pop("postgres", None) or json.loads(
            (directory / "postgres.json").read_text()
        )
        if real:
            risk = job["risk"]
            profile = dict(
                broker_account=account,
                strategy_id=str(sid),
                day_start_secs=job["midnight"],
                opening_equity_rub_nanos=job["opening"],
                max_daily_loss_rub_nanos=risk["loss"] * 10**9,
                limits={
                    str(iid): dict(
                        max_order_units=risk["order"],
                        max_position_units=risk["position"],
                    )
                },
            )
            exposure = dict(
                max_purchase_rub_nanos=risk["purchase"] * 10**9,
                max_gross_exposure_rub_nanos=risk["gross"] * 10**9,
            )
            execution = asyncio.run(
                verify(
                    ru.TBankProductionExecutionClientConfig.verify,
                    account,
                    token,
                    journal,
                    manifests,
                    terms,
                    [iid],
                    risk_profile_json=json.dumps(profile),
                    exposure_limits_json=json.dumps(exposure),
                )
            )
            factory = ru.TBankProductionExecutionClientFactory()
            data_id = ClientId("TBANK-PRODUCTION-DATA")
            exec_id = ClientId("TBANK-PRODUCTION")
        else:
            verified = asyncio.run(
                verify(ru.verify_tbank_sandbox_instrument, token, manifest, terms)
            )
            execution = ru.TBankSandboxExecutionClientConfig(
                account, token, journal, [verified], terms
            )
            factory = ru.TBankSandboxExecutionClientFactory()
        if iid not in execution.equity_order_scope:
            raise ValueError("Scope mismatch")
        if not journal.exists():
            if (directory / "initialized").exists():
                raise ValueError("Missing journal")
            execution.create_journal()
        (directory / "initialized").touch()
        data = execution.market_data_config([bars])
        account_id = execution.account_id
        builder = (
            builder.with_load_state(True)
            .with_save_state(True)
            .with_timeout_connection_secs(90)
            .with_timeout_reconciliation_secs(120)
            .with_exec_engine_config(
                LiveExecutionEngineConfig(
                    generate_missing_orders=False, load_cache=True
                )
            )
            .with_cache_database_factory(PostgresCacheConfig(**postgres))
            .add_exec_client(str(exec_id) if exec_id else None, factory, execution)
        )
    node = builder.add_data_client(
        str(data_id), Factory if streaming else ru.TBankDataClientFactory(), data
    ).build()
    config = WeeklyCashConfig(
        instrument_id=iid,
        bar_type=bars,
        signal=strategy["signal"],
        fast=strategy["fast"],
        slow=strategy["slow"],
        limit_offset_ticks=strategy["ticks"],
        first_trade=job.get("first", time.time_ns()),
        final_exit=bt.ns(bt.instant(job["until"], 16)),
        live=True,
        data_client=data_id,
        exec_client=exec_id,
        account_id=account_id,
        strategy_id=sid,
    )
    robot = StreamPaper(config) if streaming else Managed(config)
    robot.stop_node = node.handle().stop
    node.add_strategy(robot)
    try:
        if build_only:
            publish(phase="built")
            return
        node.run()
        if robot.failure or robot.denied_orders:
            raise RuntimeError("Node stopped")
    finally:
        node.dispose()
        if mode in ("Live", "Sandbox"):
            del node
            history = list(status.get("order_log", []))
            if archive:
                try:
                    history.extend(archive.prior_fills(history))
                except sqlite3.Error:
                    status["archive_error"] = True
            status["fee_journal"] = reconcile_fees(history, execution, iid)
            if archive and status["fee_journal"] == "read":
                try:
                    archive.settle(history)
                except sqlite3.Error:
                    status["archive_error"] = True
    publish(phase="stopped")


def capture_reader(history):
    path = Path("data/catalog").absolute()
    path.mkdir(parents=True)
    data = ParquetDataCatalog(str(path))
    tick = Price.from_str(history["step"])
    equity = Equity(
        iid,
        Symbol(strategy["symbol"]),
        settlement,
        tick.precision,
        tick,
        0,
        0,
        lot_size=Quantity.from_str(str(history["lot"])),
    )
    data.write_instruments([equity])
    rows = [
        Bar(
            bars,
            Price.from_str(op),
            Price.from_str(hi),
            Price.from_str(lo),
            Price.from_str(close),
            Quantity.from_str(str(volume)),
            ts,
            ts,
        )
        for ts, op, hi, lo, close, volume in history["rows"]
    ]
    data.write_bars(rows)
    publish(phase="done", **inspect_capture(data, iid, bars, len(rows), rows))


def capture():
    if "history" in job:
        capture_reader(job.pop("history"))
        return
    if job.get("adapter") == "moex":
        from iss_catalog import capture_iss

        count = asyncio.run(capture_iss(job))
        data = ParquetDataCatalog(str(Path("data/catalog").absolute()))
        publish(phase="done", **inspect_capture(data, iid, bars, count))
        return
    args = SimpleNamespace(
        reference=Path("shares.json"),
        output=Path("data"),
        start=job["start"],
        end=job["end"],
        tickers=[strategy["symbol"]],
        sandbox_token_file=SimpleNamespace(read_text=lambda: job["token"])
        if job.get("source") == "TBank"
        else None,
    )
    args.reference.write_text(json.dumps([job["share"]]))
    asyncio.run(catalog.build(args))
    count = json.loads((args.output / "universe.json").read_bytes())["instruments"][0][
        "count"
    ]
    data = ParquetDataCatalog(str(Path("data/catalog").absolute()))
    publish(phase="done", **inspect_capture(data, iid, bars, count))


try:
    publish()
    if job.get("plugin"):
        import importlib.util

        spec = importlib.util.spec_from_file_location("custom", job["plugin"])
        plugin = importlib.util.module_from_spec(spec)
        source = Path(job["plugin"]).read_bytes()
        if hashlib.sha256(source).hexdigest() != job.get("code"):
            raise ValueError("Код модуля изменился. Повторите бэктест.")
        exec(compile(source, job["plugin"], "exec", dont_inherit=True), plugin.__dict__)
    if mode == "Backtest":
        backtest()
    elif mode == "Data":
        capture()
    else:
        if not build_only:
            channel = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
            channel.bind("control")
            channel.setblocking(False)
        if mode == "Training":
            train()
        else:
            live()
except BaseException as exc:
    publish(
        phase="failed",
        error=type(exc).__name__
        + (": " + str(exc)[:160] if mode == "Backtest" else ""),
    )
    raise
