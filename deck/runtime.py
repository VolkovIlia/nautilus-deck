import hashlib
import json
import os
import secrets
import signal
import socket
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from . import alerts, commands, feed, observations, order_archive, profiles
from .adapters import adapter, client
from .broker import amount
from .engine import interpreter, pinned
from .history_reader import VENUES
from .node_status import read as read_status
from .reference import provision
from .resources import headroom, storage
from .runtime_errors import check
from .store import audit, base, db, demo, fork, get, put, state, unseal
from .supervision import clock, fresh_local, pulse

msk = timezone(timedelta(hours=3))
python = interpreter(fork, pinned, sys.executable)
standard = Path(
    os.environ.get("DECK_NAUTILUS_PYTHON", base / ".upstream/bin/python")
).absolute()


def engines():
    return {
        name: exe
        for name, exe in {"russian": python, "standard": standard}.items()
        if exe.is_file() and os.access(exe, os.X_OK)
    }


processes = {}
epoch = secrets.token_hex(16)
DISK_RESERVE_MIB = int(os.getenv("DECK_DISK_RESERVE_MIB", "0"))
if DISK_RESERVE_MIB < 0:
    raise ValueError("DECK_DISK_RESERVE_MIB must be non-negative")
disk_interrupted = False


def require_space():
    check(
        not storage(state, DISK_RESERVE_MIB)["blocked"],
        "Дисковый резерв недоступен. Проверьте раздел «Система».",
    )


def supervise(*, shutdown=False):
    if demo:
        return
    global disk_interrupted, epoch
    blocked = storage(state, DISK_RESERVE_MIB)["blocked"]
    if blocked and not disk_interrupted:
        # Even if the worker misses a brief revocation, require a fresh review.
        epoch = secrets.token_hex(16)
    disk_interrupted = blocked
    enabled = not shutdown and not blocked and os.getenv("DECK_LIVE") == "1"
    for (uid,) in db.execute(
        "SELECT id FROM run_log WHERE summary IS NULL AND mode='Live'"
    ).fetchall():
        if not active(lookup(uid)):
            continue
        try:
            pulse(state / uid, epoch if enabled else "")
        except OSError:
            # Missing or old permits force the worker into recovery.
            continue


signals = ["trend", "breakout", "reversion", "passive"]
defaults = [
    dict(
        id=str(n),
        name=name,
        symbol=sym,
        signal=signals[n],
        fast=8,
        slow=32,
        ticks=0,
        version=1,
    )
    for n, (name, sym) in enumerate(
        [("EMA Trend", "SBER"), ("Donchian", "GAZP"), ("RSI Reversal", "LKOH")]
    )
]
risk_defaults = dict(order=10, position=100, loss=1000, purchase=10000, gross=50000)


def plugins():
    return {
        f.stem: f for f in (base / "strategies").glob("*.py") if f.stem.isidentifier()
    }


def strategy_plugin(s):
    p = plugins().get(s["plugin"])
    check(p and not demo, "Модуль недоступен")
    try:
        digest = hashlib.sha256(p.read_bytes()).hexdigest()
    except OSError:
        raise HTTPException(409, "Модуль недоступен") from None
    if s.get("module_hash"):
        check(s["module_hash"] == digest, "Код модуля изменился. Повторите бэктест.")
    if s.get("tested"):
        check(
            s["tested"].get("code") == digest,
            "Код модуля изменился. Повторите бэктест.",
        )
    return str(p), digest


def strategies():
    return get("strategies", defaults)


def connection(id):
    c = next((x for x in get("keys", []) if x["id"] == id), None)
    check(c and not demo, "Выберите подключение")
    return c, client(c.get("adapter", "tbank"), c["env"], unseal(c["secret"]))


def readrun(r, full=False):
    path = state / r["id"] / "status.json"
    proc = processes.get(r["id"])
    if proc and proc.poll() is not None:
        del processes[r["id"]]
    try:
        data = read_status(path) if path.exists() else {"phase": "starting"}
        if not isinstance(data, dict) or not isinstance(data.get("phase"), str):
            raise ValueError()
    except (ValueError, OSError):
        data = {
            "phase": "stale",
            "error": "Снимок повреждён. Сверьте состояние с брокером.",
        }
    if data["phase"] in ["starting", "running", "paused", "stale"]:
        try:
            if Path(f"/proc/{r['pid']}/cwd").resolve(strict=True) != path.parent:
                raise OSError()
        except OSError:
            data["phase"] = "unknown"
            data["error"] = (
                "Процесс завершился без итогового отчёта. Команды не повторялись."
            )
        if data["phase"] in ["running", "paused"] and not fresh_local(data, "updated"):
            data["phase"] = "stale"
        if (
            data["phase"] == "starting"
            and r["mode"] not in ("Backtest", "Data")
            and time.time() - r.get("at", 0) > 240
        ):
            data.update(phase="stale", error="Истекло время подключения")
    if r["mode"] in ("Backtest", "Data") and (path.parent / "stop.request").exists():
        data["stopping"] = active(data)
        if data["phase"] == "unknown":
            data.update(phase="stopped", error="")
    now = time.time()
    data.pop("boottime", None)
    feed.project(data, now)
    if active(data) and r.get("start_at"):
        data["remaining_ms"] = max(0, int((r["start_at"] - now) * 1000))
    if not full:
        data.pop("curve", None)
        if r["mode"] == "Backtest" or not active(data):
            data.pop("candles", None)
            data.pop("order_log", None)
        else:
            data["order_log"] = [
                o
                for i, o in enumerate(data.get("order_log", []))
                if i < 12 or not o["closed"]
            ]
        data["fill_count"] = len(data.get("fills", []))
        data.pop("fills", None)
        events = data.get("events", [])
        data["events"] = [
            e for e in events if "fast" in e or e["message"].startswith("Submit")
        ][-5:]
    return r | data


def active(r):
    return r["phase"] in ["starting", "running", "paused", "stale"]


PAGE_SIZE = 25


def add_run(rec):
    db.execute(
        "INSERT INTO run_log(id,mode,account,symbol,meta) VALUES(?,?,?,?,?)",
        (
            rec["id"],
            rec["mode"],
            rec.get("account", ""),
            rec["strategy"]["symbol"],
            json.dumps(rec),
        ),
    )


def migrate():
    db.executescript("""
      CREATE TABLE IF NOT EXISTS run_log(
      seq INTEGER PRIMARY KEY, id TEXT UNIQUE NOT NULL, mode TEXT NOT NULL,
      account TEXT NOT NULL, symbol TEXT NOT NULL, meta TEXT NOT NULL,
      phase TEXT, summary TEXT);
      CREATE INDEX IF NOT EXISTS run_mode ON run_log(mode,seq);
      CREATE INDEX IF NOT EXISTS run_account ON run_log(mode,account,seq);
      CREATE INDEX IF NOT EXISTS run_pending ON run_log(seq) WHERE summary IS NULL;
      CREATE TABLE IF NOT EXISTS latest_failure(mode TEXT PRIMARY KEY, at INTEGER);
      CREATE TRIGGER IF NOT EXISTS note_failure AFTER UPDATE OF phase ON run_log
      WHEN NEW.phase IN ('failed','unknown') AND NEW.mode IN ('Live','Sandbox','Paper','Shadow')
      BEGIN
        INSERT OR REPLACE INTO latest_failure VALUES (NEW.mode, CAST(strftime('%s','now') AS INTEGER));
      END;
    """)
    # Earlier versions kept all metadata in one newest-first JSON array.
    db.execute("BEGIN IMMEDIATE")
    try:
        legacy = get("runs")
        if legacy is not None:
            for rec in reversed(legacy):
                add_run(rec)
            db.execute("DELETE FROM kv WHERE k='runs'")
        # Index completed snapshots once, in the same transaction, before serving clients.
        for row in pending():
            materialize(row)
        db.commit()
    except BaseException:
        db.rollback()
        raise


def materialize(row, full=False):
    seq, meta, summary = row
    rec = json.loads(meta)
    if full:
        return readrun(rec, True)
    if summary is not None:
        return rec | json.loads(summary)
    snapshot = readrun(rec)
    if not active(snapshot):
        # If the worker exited between the read and the PID check, recheck its final publication.
        if snapshot["phase"] == "unknown":
            snapshot = readrun(rec)
        if snapshot["phase"] in ("done", "stopped", "failed", "unknown"):
            fields = {k: v for k, v in snapshot.items() if k not in rec or rec[k] != v}
            db.execute(
                "UPDATE run_log SET phase=?,summary=? WHERE seq=? AND summary IS NULL",
                (snapshot["phase"], json.dumps(fields), seq),
            )
    return snapshot


def lookup(uid, full=False):
    if not uid:
        return None
    row = db.execute(
        "SELECT seq,meta,summary FROM run_log WHERE id=?", (uid,)
    ).fetchone()
    return materialize(row, full) if row else None


def pending():
    return db.execute(
        "SELECT seq,meta,summary FROM run_log WHERE summary IS NULL ORDER BY seq DESC"
    ).fetchall()


migrate()
commands.setup(db)
order_archive.setup(db)
observations.setup(db)


def runs():
    return [materialize(row) for row in pending()]


def watch_health():
    root = alerts.directory()
    if not root:
        return
    nodes = [
        materialize(row)
        for row in db.execute(
            """SELECT seq,meta,summary FROM run_log WHERE summary IS NULL
           AND mode IN ('Live','Sandbox','Paper','Shadow')"""
        ).fetchall()
    ]
    failures = dict(db.execute("SELECT mode,at FROM latest_failure"))
    codes = alerts.collect(
        nodes, storage(state, DISK_RESERVE_MIB), failures, time.time()
    )
    alerts.write(root / "health.json", codes=codes)


def reap():
    # A worker may exit just after it writes a final report.
    for uid, proc in list(processes.items()):
        if proc.poll() is not None:
            del processes[uid]
            lookup(uid)


def watch():
    # Closed sessions never publish again. No directory scan on the WebSocket hot path.
    for (uid,) in db.execute(
        "SELECT id FROM run_log WHERE summary IS NULL ORDER BY seq"
    ):
        try:
            stamp = (state / uid / "status.json").stat().st_mtime_ns
        except OSError:
            stamp = None
        yield uid, stamp


def page(kind="", before=0, detail=""):
    where = ["seq < ?"]
    args = [before or 2**63 - 1]
    if kind:
        where.append("mode=?")
        args.append(kind)
    rows = db.execute(
        "SELECT seq,meta,summary FROM run_log WHERE "
        + " AND ".join(where)
        + " ORDER BY seq DESC LIMIT ?",
        (*args, PAGE_SIZE + 1),
    ).fetchall()
    cursor = rows[PAGE_SIZE - 1][0] if len(rows) > PAGE_SIZE else 0
    selected = rows[:PAGE_SIZE]
    latest = db.execute("""SELECT seq,meta,summary FROM run_log WHERE seq IN
          (SELECT max(seq) FROM run_log WHERE mode IN ('Live','Sandbox') GROUP BY mode,account)""").fetchall()
    all_rows = {row[0]: row for row in [*selected, *latest, *pending()]}
    if detail:
        row = db.execute(
            "SELECT seq,meta,summary FROM run_log WHERE id=?", (detail,)
        ).fetchone()
        if row:
            all_rows[row[0]] = row
    records = {
        seq: materialize(all_rows[seq]) for seq in sorted(all_rows, reverse=True)
    }
    if detail:
        for seq, r in records.items():
            if r["id"] == detail:
                records[seq] = materialize(all_rows[seq], True)
                break
    return dict(
        runs=list(records.values()),
        run_page=[records[row[0]]["id"] for row in selected],
        before=cursor,
        broker_heads=[records[row[0]]["id"] for row in latest],
    )


def datasets():
    return [
        dict(
            id=uid,
            symbol=sym,
            start=start,
            end=end,
            venue=venue or "MOEX",
            source=source,
        )
        for uid, sym, start, end, venue, source in db.execute("""
        SELECT id,symbol,json_extract(meta,'$.start'),json_extract(meta,'$.end'),json_extract(meta,'$.venue'),json_extract(meta,'$.source')
        FROM run_log WHERE mode='Data' AND phase='done' ORDER BY seq DESC""")
    ]


async def start(q, require_session):
    require_space()
    installed = engines()
    reader = q.mode == "Data" and q.source not in ("MOEX", "TBank")
    engine = (
        q.engine
        if q.engine != "auto"
        else ("russian" if "russian" in installed and q.venue == "MOEX" else "standard")
    )
    check(engine in installed, "Выбранная сборка NautilusTrader не установлена")
    check(
        q.mode in ("Backtest", "Training") or reader or engine == "russian",
        "Подключение Т-Банка требует российского адаптера",
    )
    check(
        q.venue == "MOEX" or engine == "standard" and (q.mode == "Backtest" or reader),
        "Эта площадка требует стандартного BacktestNode",
    )
    build = pinned.current() if engine == "russian" else None
    check(
        not build or build["status"] not in ("invalid", "changed"),
        "Копия движка изменилась или повреждена. Проверьте раздел «Система».",
    )
    s = next((x for x in strategies() if x["id"] == q.strategy), None)
    check(s, "Стратегия не найдена")
    check(
        s["version"] == q.strategy_version,
        "Версия стратегии изменилась. Откройте настройки заново.",
    )
    mode = q.mode
    reap()
    current = runs()
    now = datetime.now(msk)
    check(
        not demo or mode in ("Training", "Backtest") and not q.data,
        "Демо • разрешены локальные тесты",
    )
    if mode in ("Backtest", "Data"):
        host = system()
        check(
            not any(active(r) and r["mode"] in ("Data", "Backtest") for r in current),
            "Лаборатория занята",
        )
        check(0 < (q.end - q.start).days <= 366, "Период от 1 до 366 дней")
        check(
            host["headroom"] >= max(512, RESERVE_MIB), "Недостаточно памяти для теста"
        )
        check(
            os.getloadavg()[0] < max(8, (os.cpu_count() or 1) * 2), "Высокая нагрузка"
        )
    rec = dict(
        id=q.id,
        mode=mode,
        engine=engine,
        engine_build=build,
        venue=q.venue,
        strategy=s,
        at=int(time.time()),
        connection=q.connection,
        account=q.account if mode in ("Live", "Sandbox") else "",
        start=str(q.start),
        end=str(q.end),
        fee=q.fee,
        optimize=q.optimize,
        until=str(q.until),
        manual=q.manual and mode in ("Live", "Sandbox", "Paper", "Training"),
        begin=q.begin,
        source=q.source,
        data=q.data,
        risk=get("risk", risk_defaults),
    )
    if mode == "Training":
        check(
            not any(active(r) and r["mode"] == "Training" for r in current),
            "Тренажёр уже запущен",
        )
        check(
            not (
                q.token
                or q.connection
                or q.account
                or q.data
                or q.begin
                or q.optimize
                or s.get("plugin")
            ),
            "Тренажёр работает без подключений, каталогов и модулей",
        )
        rec.update(
            risk={"order": 100, "position": 100}, source="Synthetic", fee="0.0005"
        )
    job = rec.copy()
    if mode not in ("Backtest", "Data"):
        job["journal_commands"] = True
    if mode != "Data" and s.get("plugin"):
        job["plugin"], rec["code"] = strategy_plugin(s)
        job["code"] = rec["code"]
    if mode == "Backtest":
        if q.data:
            directory = state / "catalogs" / q.data
            captured = lookup(q.data)
            if captured and captured["mode"] == "Data" and captured["phase"] == "done":
                check(
                    captured.get("venue", "MOEX") == q.venue
                    and captured["strategy"]["symbol"] == s["symbol"],
                    "Каталог не соответствует тикеру или площадке",
                )
                if captured.get("evidence"):
                    job["catalog_check"] = {
                        k: captured[k]
                        for k in (
                            "result",
                            "lot_size",
                            "price_step",
                            "currency",
                            "evidence",
                        )
                    }
                directory = state / q.data / "data"
            check((directory / "catalog").is_dir(), "Нет каталога")
            job["data"] = str(directory)
    elif mode != "Training":
        c, b = connection(q.connection)
        check(
            c.get("revision", "") == q.revision,
            "Подключение изменилось. Повторно откройте форму запуска.",
        )
        provider = c.get("adapter", "tbank")
        check(
            mode in adapter(provider).capabilities,
            "Адаптер не поддерживает эту операцию",
        )
        rec["adapter"] = job["adapter"] = provider
        local_feed = mode in ("Paper", "Shadow") and bool(
            adapter(provider).paper_socket
        )
        if local_feed:
            check(
                q.expected_risk and q.expected_risk.model_dump() == rec["risk"],
                "Лимиты изменились. Проверьте текущие значения и повторите подтверждение.",
            )
            job["paper_socket"] = adapter(provider).paper_socket
            rec["feed_name"] = job["feed_name"] = adapter(provider).name
            rec["source"] = job["source"] = provider
        check(
            local_feed
            or (provider == "tbank" and not reader)
            or (provider == "moex" and mode == "Data" and q.source == "MOEX")
            or (
                reader
                and provider not in ("moex", "tbank")
                and provider == q.source
                and adapter(provider).venue == q.venue
            ),
            "Адаптер не поддерживает эту операцию",
        )
        if reader:
            check(
                q.end < datetime.now(ZoneInfo(VENUES[q.venue][0])).date(),
                "Выберите завершённые дни торгов",
            )
            job["token"] = unseal(c["secret"])
        if provider == "moex":
            check(q.end < now.date(), "Для MOEX ISS выберите завершённые дни")
        job.update(environment=c["env"])
        if provider == "tbank" and not (mode == "Data" and q.source == "MOEX"):
            job["token"] = b.token
        if not (reader or local_feed) and mode in ("Data", "Paper", "Shadow"):
            if mode == "Data" and q.source == "TBank":
                check(b.sandbox, "Загрузка истории Т-Банка требует Sandbox")
            job["share"] = await b.share(s["symbol"])
            require_session()

        if mode != "Data":
            check(
                now.date() < q.until <= now.date() + timedelta(days=365),
                "Укажите будущую дату выхода",
            )
        if mode != "Data" and q.begin:
            try:
                begin = datetime.strptime(q.begin, "%Y-%m-%dT%H:%M").replace(tzinfo=msk)
            except ValueError:
                raise HTTPException(422, "Укажите время МСК") from None
            check(begin > now and begin.date() < q.until, "Проверьте время начала")
            check(
                mode != "Live" or begin.date() == now.date(),
                "Для Live укажите начало сегодня",
            )
            rec["start_at"] = int(begin.timestamp())
            job["first"] = rec["start_at"] * 10**9
        if mode in ("Sandbox", "Live"):
            check((mode == "Sandbox") == b.sandbox, "Несовместимый ключ")
            check(
                not any(
                    active(r) and r["mode"] == mode and r["account"] == q.account
                    for r in current
                ),
                "Счёт занят",
            )
            check(
                any(
                    x["id"] == q.account
                    and x["access"] == "ACCOUNT_ACCESS_LEVEL_FULL_ACCESS"
                    for x in c["accounts"]
                ),
                "Нужен полный доступ к счёту",
            )
            directory = profiles.path(state, mode, q.account)
            if mode == "Live":
                check(
                    os.getenv("DECK_LIVE") == "1" and q.confirm == q.account,
                    "Live выключен или счёт не подтверждён",
                )
            cache = await profiles.load(state, mode, q.account, require_session)
            if cache:
                job["postgres"] = cache
            if not (directory / "manifest.json").exists():
                share = await b.share(s["symbol"])
                require_session()
                provision(directory, share, s["symbol"])
            check((directory / "terms.json").exists(), "Нет условий профиля")
            check(
                not db.execute(
                    """SELECT 1 FROM run_log WHERE mode=? AND account=? AND symbol<>?
                      AND (phase IS NULL OR phase NOT IN ('failed','unknown')) LIMIT 1""",
                    (mode, q.account, s["symbol"]),
                ).fetchone(),
                "Используйте закреплённый за счётом инструмент",
            )
            job["profile"] = str(directory)
            if mode == "Live":
                midnight = int(
                    now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
                )
                key = f"opening:{q.account}:{midnight}"
                opening = get(key)
                if opening is None:
                    v = (await b.portfolio(q.account))["totalAmountPortfolio"]
                    require_session()
                    opening = int(Decimal(amount(v)) * 10**9)
                    check(
                        opening > 0 and v["currency"].lower() == "rub",
                        "Проверьте баланс",
                    )
                    put(key, opening)
                job.update(midnight=midnight, opening=opening)
    if mode in ("Live", "Sandbox"):
        row = db.execute(
            "SELECT seq,meta,summary FROM run_log WHERE mode=? AND account=? ORDER BY seq DESC LIMIT 1",
            (mode, q.account),
        ).fetchone()
        previous = materialize(row) if row else None
        if previous and (
            previous["phase"] in ("failed", "unknown")
            or previous.get("orders")
            or previous.get("recovery")
        ):
            rec["recovery"] = job["recovery"] = True
        else:
            rec["prior_units"] = previous.get("units") if previous else "0"
            job["startup_check"] = True
    if mode == "Backtest" and not q.data:
        check(
            q.strategy and str(q.start) >= "2026-07-15" and str(q.end) <= "2026-09-28",
            "Учебный период 15.07–28.09.2026",
        )
    require_session()
    check(
        not build or pinned.current() == build, "Сборка изменилась во время настройки"
    )
    require_space()
    directory = state / q.id
    directory.mkdir(mode=0o700)
    if mode == "Live":
        job["supervisor"] = epoch
        pulse(directory, epoch)
    env = dict(
        FORK=str(fork),
        PATH="/usr/bin:/bin",
        HOME=str(directory),
        RAYON_NUM_THREADS="1",
        TOKIO_WORKER_THREADS="2",
    )
    if os.getenv("SSL_CERT_FILE"):
        env["SSL_CERT_FILE"] = os.environ["SSL_CERT_FILE"]
    if reader:
        env["DECK_READER_ENGINE"] = str(installed[engine])
        env["DECK_ADAPTERS"] = os.getenv("DECK_ADAPTERS", "")
        if os.getenv("DECK_CSV_DIR"):
            env["DECK_CSV_DIR"] = os.environ["DECK_CSV_DIR"]
    proc = subprocess.Popen(
        [
            sys.executable if reader else installed[engine],
            "-I",
            base / "deck/launch.py",
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        cwd=directory,
        env=env,
        start_new_session=True,
    )
    processes[q.id] = proc
    rec["pid"] = proc.pid
    try:
        with proc.stdin:
            # Close stdin on failed registration so the launcher cannot wait forever.
            add_run(rec)
            proc.stdin.write(json.dumps(job).encode())
    except BrokenPipeError:
        raise HTTPException(503, "Запуск прерван. Проверьте историю узла.") from None
    return rec


RESERVE_MIB = int(os.getenv("DECK_RESEARCH_RESERVE_MIB", "0"))
if RESERVE_MIB < 0:
    raise ValueError("DECK_RESEARCH_RESERVE_MIB must be non-negative")
pressure = {}


def abort_research(r):
    # This route can never signal an execution node. Bind a kernel handle before
    # verifying the process identity so PID reuse cannot redirect the signal.
    check(r["mode"] in ("Data", "Backtest") and active(r), "Задание недоступно")
    pid = r["pid"]
    directory = state / r["id"]
    marker = directory / "stop.request"
    try:
        fd = os.pidfd_open(pid)
        try:
            proc = Path(f"/proc/{pid}")
            args = (proc / "cmdline").read_bytes().split(b"\0")
            check(
                (proc / "cwd").resolve(strict=True) == directory
                and args[1:3] == [b"-I", os.fsencode(base / "deck/launch.py")],
                "Задание недоступно",
            )
            marker.touch(mode=0o600)
            try:
                signal.pidfd_send_signal(fd, signal.SIGTERM)
            except OSError:
                marker.unlink(missing_ok=True)
                raise
        finally:
            os.close(fd)
    except (OSError, AttributeError):
        raise HTTPException(
            409, "Не удалось остановить задание. Проверьте его состояние."
        ) from None
    return {"phase": "sent"}


def protect_research():
    if not RESERVE_MIB and not DISK_RESERVE_MIB:
        return
    rows = db.execute(
        "SELECT id FROM run_log WHERE summary IS NULL AND mode IN ('Backtest','Data')"
    ).fetchall()
    ids = {row[0] for row in rows}
    for uid in pressure.keys() - ids:
        del pressure[uid]
    if not ids:
        return
    disk_low = DISK_RESERVE_MIB and storage(state, DISK_RESERVE_MIB)["blocked"]
    reason = "disk_stop" if disk_low else "memory_stop"
    if not disk_low and (not RESERVE_MIB or system()["headroom"] >= RESERVE_MIB):
        pressure.clear()
        return
    for uid in ids:
        previous, retry_at = pressure.get(uid, (None, 0))
        if previous != reason:
            pressure[uid] = (reason, 0)
            continue
        if time.monotonic() < retry_at:
            continue
        pressure[uid] = (reason, time.monotonic() + 30)
        r = lookup(uid)
        if not active(r) or r.get("stopping"):
            continue
        try:
            abort_research(r)
            audit(reason, uid)
        except HTTPException:
            audit(reason + "_failed", uid)


def check_feed(op, r):
    if (
        op in ("resume", "buy", "sell", "replace", "close")
        and r
        and r.get("mode") in ("Sandbox", "Live")
    ):
        check(
            time.time() >= r.get("start_at", 0) and r.get("startup") != "scheduled",
            "Дождитесь назначенного времени запуска",
        )
    if op in ("buy", "sell", "close", "replace") and r:
        check(
            r.get("phase") in ("running", "paused")
            and (r.get("feed") or {}).get("state") == "fresh"
            and r.get("bid")
            and r.get("ask"),
            "Нет актуальной котировки узла",
        )


def check_trade_state(q, r):
    if q.op not in ("buy", "sell", "close", "replace") or not r:
        return
    if r.get("mode") in ("Sandbox", "Live") or q.trade_state:
        check(
            q.trade_state and q.trade_state == r.get("trade_state"),
            "Изменились позиция, деньги или заявки. Откройте форму заново.",
        )


def send(q, r):
    if q.op == "abort":
        return abort_research(r)
    check(
        r["mode"] in ("Training", "Paper", "Shadow", "Sandbox", "Live"),
        "Только работающие торговые узлы",
    )
    check(r["phase"] in ["running", "paused", "stale"], "Узел недоступен")
    check(
        q.op in ["stop", "pause", "cancel"] or r["phase"] != "stale", "Нет обновлений"
    )
    if r["mode"] == "Live" and q.op not in ("stop", "pause", "cancel"):
        check(os.getenv("DECK_LIVE") == "1", "Live выключен")
        require_space()
    if r.get("startup") == "checking":
        check(q.op in ("stop", "pause", "cancel"), "Идёт стартовая сверка")
    if r.get("recovery") and r["phase"] == "paused":
        check(
            q.op in ("stop", "pause", "cancel", "resume"),
            "Сначала завершите сверку и возобновите узел",
        )
    check_feed(q.op, r)
    check_trade_state(q, r)
    if q.op in ["buy", "sell", "close", "replace"]:
        check(Decimal(q.price) > 0, "Укажите цену")
        if r.get("price_step"):
            check(
                Decimal(q.price) % Decimal(r["price_step"]) == 0,
                "Цена должна быть кратна шагу инструмента",
            )
        if r.get("lot_size") and q.op in ("buy", "sell"):
            check(
                q.qty % int(r["lot_size"]) == 0,
                "Количество должно быть кратно лоту",
            )
    if q.op == "replace":
        check(q.order, "Выберите заявку")
    if q.op in ("replace", "cancel") and q.order and r["phase"] != "stale":
        check(
            any(o["id"] == q.order for o in r.get("orders", ())),
            "Заявка уже не активна",
        )
    packet = dict(
        id=q.id,
        at=time.time(),
        boottime=clock(),
        op=q.op,
        order=q.order,
        price=q.price,
        qty=q.qty,
    )
    if q.op in ("buy", "sell", "close", "replace") and q.trade_state:
        packet["trade_state"] = q.trade_state
    if q.op == "resume" and r["mode"] in ("Sandbox", "Live"):
        check(r["phase"] == "paused", "Узел не на паузе")
        if r.get("recovery"):
            check(
                q.recovery_state and q.recovery_state == r.get("recovery_state"),
                "Состояние изменилось. Повторите сверку.",
            )
            packet["recovery_state"] = q.recovery_state
    if r["mode"] == "Live" and q.op not in ("stop", "pause", "cancel"):
        check(
            r.get("supervised"),
            "Обновите торговый узел. Доступны только пауза, отмена и остановка.",
        )
        check(r.get("api_online"), "Нет связи узла с API")
        if q.op == "resume":
            check(
                q.review == r.get("review", ""),
                "Состояние изменилось. Повторите сверку.",
            )
            packet["review"] = q.review
        packet["epoch"] = epoch
    try:
        commands.request(db, r["id"], packet)
    except sqlite3.IntegrityError:
        raise HTTPException(
            409, "Команда уже зарегистрирована • проверьте состояние"
        ) from None
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
        sock.settimeout(0.3)
        try:
            # Linux sun_path holds 107 pathname bytes. Pin the run directory
            # without changing the API process's working directory.
            directory = os.open(
                state / r["id"], os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW
            )
            try:
                sock.sendto(
                    json.dumps(packet).encode(), f"/proc/self/fd/{directory}/control"
                )
            finally:
                os.close(directory)
        except OSError:
            db.execute(
                "UPDATE dispatch SET stage='unsent',completed=? WHERE id=? AND stage='pending'",
                (time.time(), q.id),
            )
            raise HTTPException(
                409, "Доставка не подтверждена • проверьте узел"
            ) from None
    return {"phase": "sent"}


def system():
    temp = Path("/sys/class/thermal/thermal_zone0/temp")
    mem = {
        l.split(":")[0]: int(l.split()[1]) // 1024
        for l in Path("/proc/meminfo").read_text().splitlines()
        if l.startswith(("MemTotal", "MemAvailable"))
    }
    try:
        degrees = round(int(temp.read_text()) / 1000)
    except (ValueError, OSError):
        degrees = None
    capacity = storage(state, DISK_RESERVE_MIB)
    return dict(
        alerts=alerts.status(),
        storage=capacity,
        headroom=headroom(mem["MemAvailable"]),
        reserve=RESERVE_MIB,
        load=round(os.getloadavg()[0], 2),
        cores=os.cpu_count(),
        disk=round(capacity["free"] / 2**30, 1)
        if capacity["free"] is not None
        else None,
        temp=degrees,
        engine=bool(engines()),
        engines=list(engines()),
        russian_build=pinned.report() if "russian" in engines() else None,
        ram=mem["MemTotal"] - mem["MemAvailable"],
        total=mem["MemTotal"],
    )
