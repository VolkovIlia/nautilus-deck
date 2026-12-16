import asyncio
import base64
import json
import logging
import os
import secrets
import sqlite3
import tempfile
import time
from contextlib import asynccontextmanager, suppress
from datetime import date, timedelta
from typing import Literal

import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import (
    FastAPI,
    HTTPException,
    Query,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, SecretStr

from . import (
    bundle,
    observations,
    profiles,
    replay,
    research,
    sandbox,
    updates,
    versions,
)
from . import runtime as rt
from .adapters import adapter, adapters, client
from .market_snapshot import normalize as market_snapshot
from .reconcile import compare, matches_recovery, quotation, startup_verdict, statement
from .resources import inventory, usage
from .runtime import check
from .store import audit, base, db, demo, digest, get, origin, put, seal, state, unseal
from .store import key as master_key
from .supervision import startup_result


async def monitor():
    failed = set()
    while True:
        await asyncio.sleep(2)
        for check_resource in (
            rt.supervise,
            rt.reap,
            rt.protect_research,
            clean_backup,
        ):
            try:
                check_resource()
                failed.discard(check_resource)
            except (OSError, sqlite3.Error) as exc:
                # A temporary filesystem failure must not terminate supervision.
                if check_resource in failed:
                    continue
                failed.add(check_resource)

                logging.getLogger(__name__).warning(
                    "%s: %s", check_resource.__name__, type(exc).__name__
                )


connected_clients = set()


async def sample_nodes():
    sampler = observations.Sampler(state)
    failed = False
    while True:
        try:
            active = [json.loads(row[1]) for row in rt.pending()]
            records = [r for r in active if r["mode"] in observations.MODES]
            research = any(r["mode"] in ("Data", "Backtest") for r in active)
            if records or sampler.due or sampler.previous:
                await asyncio.to_thread(
                    sampler.poll, records, bool(connected_clients), research
                )
            failed = False
        except Exception as exc:
            if not failed:
                logging.getLogger(__name__).warning(
                    "sample_nodes: %s", type(exc).__name__
                )
            failed = True
        await asyncio.sleep(5)


async def publish_health():
    failed = False
    while True:
        try:
            rt.watch_health()
            failed = False
        except Exception as exc:
            # Notification failures must not stop Live supervision.
            if not failed:
                logging.getLogger(__name__).warning(
                    "watch_health: %s", type(exc).__name__
                )
            failed = True
        await asyncio.sleep(4)


@asynccontextmanager
async def lifespan(app):
    rt.supervise()
    task = asyncio.create_task(monitor())
    health = asyncio.create_task(publish_health())
    samples = asyncio.create_task(sample_nodes())
    try:
        yield
    finally:
        task.cancel()
        health.cancel()
        samples.cancel()
        await asyncio.gather(health, samples, return_exceptions=True)
        for pending in list(startup_tasks):
            pending.cancel()
        await asyncio.gather(*startup_tasks, return_exceptions=True)
        if backup_job:
            await backup_job["task"]
            sessions.clear()
            clean_backup()
        rt.supervise(shutdown=True)
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
lock = asyncio.Lock()
SESSION_SECONDS = 8 * 60 * 60
sessions = {}
enrollments = {}
PAIR_SECONDS = 300
fails = []
prefix = "/api/v1"
protocol = json.loads((base / "deck/protocol.json").read_text())["version"]
protocol_header = "X-Deck-Protocol"


class Login(BaseModel):
    password: str = Field(max_length=256)
    code: str = Field(max_length=32)


class Risk(BaseModel):
    order: int = Field(gt=0, le=10000000)
    position: int = Field(gt=0, le=10000000)
    loss: int = Field(gt=0, le=10**10)
    purchase: int = Field(gt=0, le=10**10)
    gross: int = Field(gt=0, le=10**10)


class Strategy(BaseModel):
    version: int = Field(default=1, ge=1)
    id: str = Field(default="", max_length=36)
    name: str = Field(min_length=1, max_length=48)
    symbol: str = Field(pattern="^[A-Z0-9]{2,12}$")
    signal: Literal["trend", "breakout", "reversion", "passive"]
    fast: int = Field(gt=0, lt=80)
    slow: int = Field(gt=1, le=80)
    ticks: int = Field(ge=0, le=100)
    entry: Literal[
        "", "above", "below", "oversold", "recovered", "breakout", "crossdown"
    ] = ""
    exit: Literal[
        "", "above", "below", "oversold", "recovered", "breakout", "crossdown"
    ] = ""
    allocation: int = Field(default=80, ge=1, le=90)
    plugin: str = Field(default="", max_length=40)


class Command(BaseModel):
    id: str = Field(pattern="^[a-f0-9-]{36}$")
    op: Literal[
        "start",
        "cache",
        "alert_test",
        "sandbox_open",
        "sandbox_fund",
        "sandbox_refresh",
        "abort",
        "pause",
        "stop",
        "resume",
        "cancel",
        "replace",
        "buy",
        "sell",
        "close",
        "strategy",
        "promote",
        "restore_strategy",
        "risk",
        "key",
        "delete",
    ]
    code: str = Field(default="", max_length=32)
    cache: profiles.Database | None = None
    rubles: int | None = Field(default=None, gt=0, le=10**9, strict=True)
    previous: str = Field(default="", max_length=36)
    checked: bool = Field(default=False, strict=True)
    strategy_version: int = Field(default=1, ge=1)
    source_version: int = Field(default=0, ge=0, le=2**31 - 1, strict=True)
    config: Strategy | None = None
    risk: Risk | None = None
    expected_risk: Risk | None = None
    token: str = Field(default="", max_length=1024)
    name: str = Field(default="", max_length=40)
    adapter: str = Field(default="tbank", pattern="^[a-z][a-z0-9_]{0,31}$")
    env: Literal["sandbox", "production", "public"] = "sandbox"
    connection: str = Field(default="", max_length=36)
    trade_state: str = Field(default="", pattern="^(?:[a-f0-9]{64})?$")
    recovery_state: str = Field(default="", pattern="^(?:[a-f0-9]{64})?$")
    review: str = Field(default="", pattern="^(?:[a-f0-9]{32})?$")
    revision: str = Field(default="", max_length=36)
    account: str = Field(
        default="", pattern=r"^(?:[A-Za-z0-9_-][A-Za-z0-9_.-]{0,127})?$"
    )
    confirm: str = Field(default="", max_length=128)
    strategy: str = Field(default="", max_length=36)
    engine: Literal["auto", "standard", "russian"] = "auto"
    venue: Literal["MOEX", "XNAS", "XNYS"] = "MOEX"
    mode: Literal[
        "Training", "Backtest", "Data", "Paper", "Shadow", "Sandbox", "Live"
    ] = "Backtest"
    start: date = date(2026, 8, 3)
    end: date = date(2026, 8, 28)
    manual: bool = False
    begin: str = Field(default="", max_length=16)
    until: date = Field(default_factory=lambda: date.today() + timedelta(days=7))
    data: str = Field(default="", pattern="^[a-zA-Z0-9_-]{0,50}$")
    optimize: bool = False
    source: str = Field(default="MOEX", pattern="^(?:MOEX|TBank|[a-z][a-z0-9_]{0,31})$")
    fee: str = Field(default="0.0005", pattern=r"^0\.0[0-9]{1,6}$")
    run: str = Field(default="", max_length=36)
    order: str = Field(default="", max_length=120)
    qty: int = Field(default=1, gt=0, le=10**7)
    price: str = Field(default="0", pattern=r"^[0-9]{1,9}(\.[0-9]{1,8})?$")


def authorized(c):
    return demo or remaining(c) > 0


def remaining(c):
    return sessions.get(c.cookies.get("deck"), 0) - time.monotonic()


@app.middleware("http")
async def guard(req: Request, call_next):
    if req.url.path.startswith("/api/"):
        if (
            req.method != "GET" and req.headers.get("origin") != origin
        ) or req.headers.get("host") != origin.split("//")[1]:
            return Response(status_code=403)
        if req.method == "POST" and "content-length" not in req.headers:
            return Response(status_code=411)
        if int(req.headers.get("content-length") or 0) > 16384:
            return Response(status_code=413)
        if req.url.path != prefix + "/login" and not authorized(req):
            return Response(status_code=401)
        if (
            req.url.path == prefix + "/command"
            and req.method == "POST"
            and req.headers.getlist(protocol_header) != [protocol]
        ):
            return JSONResponse(
                {
                    "detail": "Версия панели устарела. Обновите страницу перед отправкой команды."
                },
                status_code=409,
                headers={protocol_header: protocol, "Cache-Control": "no-store"},
            )
    res = await call_next(req)
    if req.url.path.startswith("/api/"):
        res.headers[protocol_header] = protocol
    if not demo and req.method == "GET" and req.url.path.startswith("/api/"):
        left = remaining(req)
        if left <= 0:
            return Response(status_code=401, headers={"Cache-Control": "no-store"})
        res.headers["X-Deck-Session-Ms"] = str(int(left * 1000))
    res.headers.update(
        {
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; object-src 'none'",
        }
    )
    return res


@app.exception_handler(RequestValidationError)
async def validation(req, e):
    return JSONResponse(
        {"detail": "Проверьте поля • " + str(e.errors()[0]["loc"][-1])}, 422
    )


def rate():
    fails[:] = [t for t in fails if t > time.time() - 60]
    if len(fails) >= 6:
        raise HTTPException(429, "Повторите через минуту")
    fails.append(time.time())


def verify(code, login=False):
    u = get("owner")
    now = int(time.time() // 30)
    if login and digest(code) in u["codes"]:
        u["codes"].remove(digest(code))
        put("owner", u)
    elif (
        code.isascii()
        and code.isdigit()
        and len(code) == 6
        and now > get("last", 0)
        and pyotp.TOTP(unseal(u["seed"])).verify(code, for_time=now * 30)
    ):
        put("last", now)
    else:
        raise HTTPException(403, "Неверный или уже использованный код")
    fails.pop()


async def password_check(password):
    try:
        if not get("owner") or not await asyncio.to_thread(
            PasswordHasher().verify, get("owner")["password"], password
        ):
            raise VerificationError
    except VerificationError:
        raise HTTPException(403, "Проверьте данные входа") from None


@app.post(prefix + "/login")
async def login(q: Login, response: Response):
    if demo:
        raise HTTPException(403, "Недоступно в демо")
    async with lock:
        rate()
        await password_check(q.password)
        verify(q.code, True)
        sid = secrets.token_urlsafe(32)
        sessions.clear()
        enrollments.clear()
        sessions[sid] = time.monotonic() + SESSION_SECONDS
        response.set_cookie(
            "deck",
            sid,
            max_age=SESSION_SECONDS,
            secure=origin.startswith("https"),
            httponly=True,
            samesite="strict",
        )
        audit("login")
        return {}


@app.post(prefix + "/logout")
async def logout(req: Request, response: Response):
    sessions.pop(req.cookies.get("deck"), None)
    enrollments.pop(req.cookies.get("deck"), None)
    response.delete_cookie(
        "deck", secure=origin.startswith("https"), httponly=True, samesite="strict"
    )
    audit("logout")
    return {}


class PairRequest(BaseModel):
    password: str = Field(max_length=256)
    replacement: str = Field(default="", max_length=256)


class PairConfirm(BaseModel):
    id: str = Field(max_length=64)
    code: str = Field(max_length=32)
    new_code: str = Field(pattern=r"^[0-9]{6}$")


def owner_session(req):
    if demo or not authorized(req):
        raise HTTPException(401, "Сессия истекла")
    return req.cookies["deck"]


class BackupRequest(Login):
    phrase: SecretStr = Field(min_length=16, max_length=256)


backup_job = {}


def clean_backup():
    if not backup_job or backup_job["phase"] == "working":
        return
    now = time.monotonic()
    if min(sessions.get(backup_job["sid"], 0), backup_job["expires"]) <= now:
        if file := backup_job.get("file"):
            file.close()
        backup_job.clear()


async def build_backup(phrase):
    file = None
    try:
        file = tempfile.TemporaryFile(dir=rt.state)
        count = await asyncio.to_thread(
            bundle.export, rt.state, master_key, file, phrase.get_secret_value()
        )
        size = os.fstat(file.fileno()).st_size
        audit("backup_ready", str(count))
        backup_job.update(phase="ready", file=file, size=size, count=count)
        file = None
    except Exception:
        backup_job.update(phase="failed")
        audit("backup_failed")
    finally:
        if file:
            file.close()
        backup_job["expires"] = time.monotonic() + 300
        clean_backup()


@app.post(prefix + "/backup")
async def start_backup(q: BackupRequest, req: Request):
    async with lock:
        sid = owner_session(req)
        clean_backup()
        check(
            backup_job.get("phase") not in ("working", "ready"),
            "Архив уже создаётся или готов к скачиванию",
        )
        rt.reap()
        check(
            not rt.processes and not any(rt.active(r) for r in rt.runs()),
            "Остановите все узлы и задания",
        )
        check(
            q.password != q.phrase.get_secret_value(),
            "Выберите отдельный пароль архива",
        )
        rate()
        await password_check(q.password)
        owner_session(req)
        verify(q.code)
        audit("backup_start")
        backup_job.update(
            sid=sid, phase="working", task=asyncio.create_task(build_backup(q.phrase))
        )
        return {"phase": "working"}


@app.get(prefix + "/backup")
async def backup_status(req: Request):
    sid = owner_session(req)
    clean_backup()
    if sid != backup_job.get("sid"):
        return {"phase": "idle"}
    return {k: backup_job[k] for k in ("phase", "size", "count") if k in backup_job}


@app.get(prefix + "/backup/download")
async def download_backup(req: Request):
    sid = owner_session(req)
    clean_backup()
    check(
        req.headers.get("sec-fetch-site") == "same-origin"
        and backup_job.get("sid") == sid
        and backup_job["phase"] == "ready",
        "Архив недоступен",
    )
    audit("backup_download")
    file = backup_job["file"]
    size = backup_job["size"]
    backup_job.clear()

    async def stream():
        with file:
            while authorized(req) and (
                chunk := await asyncio.to_thread(file.read, 256 * 1024)
            ):
                yield chunk

    return StreamingResponse(
        stream(),
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": 'attachment; filename="nautilus-deck.bin"',
            "Content-Length": str(size),
        },
    )


@app.post(prefix + "/owner/prepare")
async def prepare(q: PairRequest, req: Request):
    import qrcode
    from qrcode.image.svg import SvgPathImage

    async with lock:
        sid = owner_session(req)
        check(not q.replacement or len(q.replacement) >= 14, "Пароль от 14 символов")
        rate()
        await password_check(q.password)
        hashed = get("owner")["password"]
        if q.replacement:
            hashed = await asyncio.to_thread(PasswordHasher().hash, q.replacement)
        owner_session(req)
        seed = pyotp.random_base32()
        uri = pyotp.TOTP(seed).provisioning_uri("owner", issuer_name="Nautilus Deck")
        svg = qrcode.make(uri, image_factory=SvgPathImage).to_string()
        codes = [secrets.token_hex(8) for _ in range(8)]
        identifier = secrets.token_urlsafe(24)
        enrollments[sid] = dict(
            id=identifier,
            expires=time.monotonic() + PAIR_SECONDS,
            owner=dict(
                password=hashed, seed=seal(seed), codes=list(map(digest, codes))
            ),
        )
        fails.pop()
        return dict(
            id=identifier,
            seed=seed,
            qr="data:image/svg+xml;base64," + base64.b64encode(svg).decode(),
            codes=codes,
            seconds=PAIR_SECONDS,
        )


@app.post(prefix + "/owner/confirm")
async def confirm_pair(q: PairConfirm, req: Request, response: Response):
    async with lock:
        sid = owner_session(req)
        check(backup_job.get("phase") != "working", "Создаётся резервная копия")
        pair = enrollments.get(sid)
        check(
            pair and q.id == pair["id"] and pair["expires"] > time.monotonic(),
            "Срок настройки истёк. Начните заново.",
        )
        rate()
        candidate = pair["owner"]
        now = int(time.time())
        if not pyotp.TOTP(unseal(candidate["seed"])).verify(q.new_code, for_time=now):
            raise HTTPException(403, "Проверьте код нового приложения")
        # Commit old-factor consumption, the new verifier and replay boundary together.
        db.execute("BEGIN IMMEDIATE")
        try:
            verify(q.code, True)
            put("owner", candidate)
            put("last", now // 30)
            audit("owner_rotated")
            db.commit()
        except BaseException:
            db.rollback()
            raise
        enrollments.clear()
        sessions.clear()
        response.delete_cookie(
            "deck", secure=origin.startswith("https"), httponly=True, samesite="strict"
        )
        return {}


def snapshot(detail="", kind="", before=0):
    batch = rt.page(kind, before, detail)
    return dict(
        demo=demo,
        recovery_left=0 if demo else len((get("owner") or {}).get("codes", [])),
        live=not demo and os.getenv("DECK_LIVE") == "1",
        strategies=rt.strategies(),
        plugins=[] if demo else list(rt.plugins()),
        risk=get("risk", rt.risk_defaults),
        adapters=[a.public(k) for k, a in adapters.items()],
        keys=[
            {k: c[k] for k in ("name", "env", "accounts", "id")}
            | {"adapter": c.get("adapter", "tbank"), "revision": c.get("revision", "")}
            | (
                {"sandbox_result": c["sandbox_result"]}
                if c.get("sandbox_result")
                else {}
            )
            for c in get("keys", [])
        ],
        catalogs=[
            p.name for p in (state / "catalogs").glob("*") if (p / "catalog").is_dir()
        ],
        **batch,
        processes=usage(batch["runs"], rt.state),
        system=rt.system(),
        audit=db.execute(
            "select seq,at,op,detail from audit order by seq desc limit 200"
        ).fetchall(),
    )


@app.get(prefix + "/state")
async def data(
    request: Request,
    compact: bool = False,
    detail: str = "",
    kind: Literal["", "Data", "Backtest"] = "",
    before: int = Query(default=0, ge=0, le=2**63 - 1),
):
    value = snapshot(detail, kind, before)
    if compact:
        return JSONResponse(
            updates.compact(value, request.headers.get("x-deck-state", ""))
        )
    return value


storage_scan = None


@app.get(prefix + "/storage")
async def storage_report():
    global storage_scan
    if (
        storage_scan is None
        or storage_scan.done()
        and (
            storage_scan.cancelled()
            or storage_scan.exception()
            or time.time() - storage_scan.result()["at"] >= 15
        )
    ):
        storage_scan = asyncio.create_task(asyncio.to_thread(inventory, state))
    try:
        return await asyncio.shield(storage_scan)
    except OSError:
        raise HTTPException(503, "Не удалось проверить хранилище.") from None


archive_reads = asyncio.Semaphore(2)


@app.get(prefix + "/order-archive")
async def archived_orders(
    strategy: str = Query(default="", max_length=36),
    strategy_version: int | None = Query(default=None, ge=1, le=2**31 - 1),
    before: int = Query(default=0, ge=0, le=2**63 - 1),
    run: str = Query(default="", max_length=36),
    account: str = Query(default="", max_length=36),
    mode: Literal["", "Training", "Live", "Sandbox", "Shadow", "Paper"] = "",
    origin: Literal["", "robot", "manual", "unknown"] = "",
    search: str = Query(default="", max_length=256),
    client_id: str = Query(default="", max_length=256),
    symbol: str = Query(default="", pattern=r"^[a-zA-Z0-9._-]{0,32}$"),
    side: Literal["", "BUY", "SELL"] = "",
    status: Literal[
        "",
        "INITIALIZED",
        "SUBMITTED",
        "ACCEPTED",
        "PARTIALLY_FILLED",
        "FILLED",
        "CANCELED",
        "EXPIRED",
        "REJECTED",
        "DENIED",
        "PENDING_CANCEL",
        "PENDING_UPDATE",
    ] = "",
    executed: bool = False,
    start: date | None = None,
    end: date | None = None,
):
    check(not (start and end and end < start), "Дата окончания раньше даты начала.")
    async with archive_reads:
        return await asyncio.to_thread(
            rt.order_archive.read_page,
            state / "deck.db",
            strategy=strategy,
            strategy_version=strategy_version,
            before=before,
            run=run,
            account=account,
            mode=mode,
            origin=origin,
            search=search.strip(),
            client_id=client_id,
            symbol=symbol.upper(),
            side=side,
            status=status,
            executed=executed,
            start=start,
            end=end,
        )


@app.get(prefix + "/strategy-versions")
async def strategy_versions(
    strategy: str = Query(min_length=1, max_length=36),
    before: int = Query(default=0, ge=0, le=2**31 - 1),
):
    current = next((x for x in rt.strategies() if x["id"] == strategy), None)
    check(current, "Стратегия не найдена")
    return versions.page(db, current, before)


@app.get(prefix + "/commands")
async def command_history(
    before: int = Query(default=0, ge=0, le=2**63 - 1),
    run: str = Query(default="", max_length=36),
    search: str = Query(default="", max_length=120),
):
    return rt.commands.page(db, before, run, search)


@app.get(prefix + "/datasets")
async def datasets():
    rt.runs()
    return rt.datasets()


@app.get(prefix + "/cache")
async def cache(connection: str, account: str):
    c = next((x for x in get("keys", []) if x["id"] == connection), None)
    check(
        not demo
        and c
        and c.get("adapter", "tbank") == "tbank"
        and any(a["id"] == account for a in c["accounts"]),
        "Выберите счёт",
    )
    return profiles.info(
        rt.state, "Live" if c["env"] == "production" else "Sandbox", account
    )


@app.get(prefix + "/order-state")
async def order_state(
    run: str = Query(min_length=1, max_length=36),
    client_id: str = Query(min_length=1, max_length=256),
    venue: str = Query(min_length=1, max_length=256),
):
    node = rt.lookup(run, full=True)
    check(
        node
        and node["mode"] in ("Sandbox", "Live")
        and node.get("adapter", "tbank") == "tbank",
        "Адаптер не поддерживает эту операцию",
    )
    order = next(
        (o for o in node.get("order_log", []) if o.get("id") == client_id), None
    )
    if not order:
        archived = db.execute(
            "SELECT data FROM order_archive WHERE run=? AND client=?", (run, client_id)
        ).fetchone()
        order = json.loads(archived[0]) if archived else None
    check(
        order and order.get("id") == client_id and order.get("venue_id") == venue,
        "Проверьте ID заявки в журнале узла.",
    )
    c, broker = rt.connection(node.get("connection"))
    account = node.get("account")
    env = "sandbox" if node["mode"] == "Sandbox" else "production"
    check(
        c.get("adapter", "tbank") == "tbank"
        and c["env"] == env
        and account
        and any(a["id"] == account for a in c["accounts"]),
        "Выберите счёт",
    )
    data = await broker.order_state(account, venue)
    check(
        isinstance(data, dict) and data.get("orderId") == venue,
        "Т-Банк не подтвердил ID заявки.",
    )
    return dict(
        observed=int(time.time()), account=account, **statement(node, order, data)
    )


@app.get(prefix + "/portfolio")
async def portfolio(connection: str, account: str):
    c, b = rt.connection(connection)
    check(any(a["id"] == account for a in c["accounts"]), "Выберите счёт")
    check(
        "Portfolio" in adapter(c.get("adapter", "tbank")).capabilities,
        "Адаптер не поддерживает эту операцию",
    )
    started = int(time.time())
    try:
        async with asyncio.timeout(24):
            value = await b.overview(account)
    except TimeoutError:
        raise HTTPException(504, "Истекло время ожидания данных счёта") from None
    if not isinstance(value, dict) or value.get("accountId", account) != account:
        raise HTTPException(502, "Некорректный ответ по счёту")
    total = value.get("totalAmountPortfolio")
    valuation = quotation(total)
    if valuation is None or not isinstance(value.get("positions", []), list):
        raise HTTPException(502, "Некорректный ответ по счёту")
    check(
        str(total.get("currency", "")).lower() == "rub",
        "Нужна оценка портфеля в RUB",
    )
    value["observed"] = int(time.time())
    value["started"] = started
    if c.get("adapter", "tbank") == "tbank" and c["env"] in ("production", "sandbox"):
        mode = "Live" if c["env"] == "production" else "Sandbox"
        node = db.execute(
            "SELECT id FROM run_log WHERE mode=? AND account=? ORDER BY seq DESC LIMIT 1",
            (mode, account),
        ).fetchone()
        if node:
            run = rt.lookup(node[0], full=True)
            result = value["comparison"] = compare(run, value)
            if run.get("recovery") and matches_recovery(run, result):
                result["recovery_state"] = run["recovery_state"]
    history_key = (
        "balance:" + account + ":" + c["env"]
        if c.get("adapter", "tbank") == "tbank"
        else f"balance-reader:{connection}:{account}:{c['env']}"
    )
    rows = get(history_key, [])
    now = int(time.time())
    if not rows or now - rows[-1][0] >= 60:
        rows = (rows + [[now, str(valuation)]])[-1440:]
        put(history_key, rows)
    value["curve"] = rows
    return value


@app.get(prefix + "/market")
async def market(connection: str, symbol: str):
    c, b = rt.connection(connection)
    reader = adapter(c.get("adapter", "tbank"))
    check("Market" in reader.capabilities, "Адаптер не поддерживает эту операцию")
    check(symbol.isascii() and symbol.isalnum() and len(symbol) <= 12, "Тикер")
    started = int(time.time())
    try:
        async with asyncio.timeout(24):
            snapshot = market_snapshot(await b.market(symbol), symbol)
    except TimeoutError:
        raise HTTPException(504, "Истекло время ожидания котировок") from None
    except (AttributeError, ArithmeticError, KeyError, TypeError, ValueError, OSError):
        raise HTTPException(502, "Некорректный ответ источника котировок") from None
    return snapshot | dict(
        started=started,
        symbol=symbol,
        venue=reader.venue,
        provider=reader.name,
        observed=int(time.time()),
    )


@app.get(prefix + "/observation")
async def observation(
    run: str = Query(default="", max_length=36),
    strategy: str = Query(default="", max_length=36),
):
    check(bool(run) != bool(strategy), "Выберите запуск или стратегию")
    if strategy:
        row = db.execute(
            """SELECT id FROM run_log WHERE mode='Sandbox'
            AND json_extract(meta,'$.strategy.id')=?
            AND json_extract(meta,'$.manual')=0 ORDER BY seq DESC LIMIT 1""",
            (strategy,),
        ).fetchone()
        if not row:
            return dict(run=None)
        run = row[0]
    rec = rt.lookup(run)
    check(rec and rec["mode"] in observations.MODES, "Запуск не найден")
    plugin = None
    if rec["strategy"].get("plugin"):
        with suppress(HTTPException, OSError):
            _, plugin = await asyncio.to_thread(rt.strategy_plugin, rec["strategy"])
    return observations.report(
        db,
        rec,
        rt.strategies(),
        get("risk", rt.risk_defaults),
        rt.pinned.current(),
        plugin,
    )


@app.get(prefix + "/comparison")
async def comparison(run: str = Query(max_length=36)):
    rec = rt.lookup(run)
    check(
        rec and rec["mode"] == "Backtest" and rec["phase"] == "done",
        "Выберите завершённый бэктест",
    )
    try:
        # Keep large candle and event logs out of the web response and WebSocket loop.
        return await asyncio.to_thread(lambda: research.report(rt.readrun(rec, True)))
    except (ValueError, TypeError, KeyError, ArithmeticError, OverflowError, OSError):
        raise HTTPException(409, "Неполный отчёт бэктеста") from None


@app.get(prefix + "/replay")
async def decisions(
    run: str = Query(min_length=1, max_length=36),
    kind: Literal["all", "skip", "orders", "events"] = "all",
    before: int = Query(default=0, ge=0, le=2**53 - 1),
    generation: str = Query(default="", max_length=24, pattern=r"^[0-9]*$"),
):
    check(rt.lookup(run), "Запуск не найден")
    try:
        return await asyncio.to_thread(
            replay.page, state / run / "history.jsonl", kind, before, generation
        )
    except (OSError, ValueError):
        raise HTTPException(
            409, "Не удалось прочитать страницу журнала. Обновите историю."
        ) from None


@app.get(prefix + "/history")
async def history(run: str):
    check(rt.lookup(run), "Запуск не найден")
    p = state / run / "history.jsonl"
    if not p.exists():
        return Response(b"")
    return await asyncio.to_thread(history_tail, p)


def history_tail(p):
    with p.open("rb") as f:
        size = os.fstat(f.fileno()).st_size
        if size > 4000000:
            f.seek(size - 4000000)
            f.readline(4000000)
        buf = f.read(max(0, size - f.tell()))
    return Response(
        buf[: buf.rfind(b"\n") + 1],
        media_type="application/x-ndjson",
        headers={"X-History-Truncated": "1" if size > 4000000 else "0"},
    )


@app.websocket(prefix + "/stream")
async def stream(ws: WebSocket):
    if ws.headers.get("origin") != origin or not authorized(ws):
        return await ws.close()
    await ws.accept()
    connected_clients.add(id(ws))
    previous = None
    try:
        while authorized(ws):
            revision = (
                db.total_changes,
                tuple(rt.watch()),
                int(time.time() / 8),
            )
            if revision != previous:
                await ws.send_json(
                    {
                        "seq": db.execute(
                            "select coalesce(max(seq),0) from audit"
                        ).fetchone()[0]
                    }
                )
                previous = revision
            await asyncio.sleep(1)
        await ws.close(code=4401)
    except (WebSocketDisconnect, OSError, RuntimeError):
        return
    finally:
        connected_clients.discard(id(ws))


def broker_for_run(run):
    c, b = rt.connection(run["connection"])
    check(
        c.get("adapter", "tbank") == "tbank"
        and c["env"] == ("sandbox" if run["mode"] == "Sandbox" else "production")
        and any(
            a["id"] == run["account"]
            and a.get("access") == "ACCOUNT_ACCESS_LEVEL_FULL_ACCESS"
            for a in c["accounts"]
        ),
        "Нужен полный доступ к счёту",
    )

    return b


startup_tasks = set()


async def check_startup(uid):
    # No retries or release after API restart. The worker times out to recovery.
    try:
        async with asyncio.timeout(245):
            while True:
                run = rt.lookup(uid)
                if not run or run["phase"] != "starting":
                    break
                await asyncio.sleep(0.5)
        # A scheduled worker stays paused until its own first-trade clock is due.
        # Check for early shutdown occasionally without querying the broker.
        while run and run["phase"] == "paused" and run.get("startup") == "scheduled":
            remaining = run["start_at"] - time.time()
            await asyncio.sleep(min(5.0, max(0.5, remaining)))
            run = rt.lookup(uid)
        if not run or run.get("startup") != "checking" or run["phase"] != "paused":
            return
        if time.time() < run.get("start_at", 0):
            return
        fingerprint = run["startup_state"]
        verdict = "unavailable"
        try:
            async with asyncio.timeout(8):
                broker = broker_for_run(run)
                snapshot = await broker.overview(run["account"])
            verdict = startup_verdict(run, snapshot)
        except (
            HTTPException,
            TimeoutError,
            KeyError,
            ValueError,
            TypeError,
            AttributeError,
        ):
            pass
        latest = rt.lookup(uid)
        if not latest or latest.get("startup") != "checking":
            return
        if latest.get("startup_state") != fingerprint or latest["phase"] != "paused":
            verdict = "changed"
        if (
            latest.get("recovery")
            or db.execute(
                "SELECT 1 FROM dispatch WHERE run=? LIMIT 1", (uid,)
            ).fetchone()
        ):
            verdict = "interrupted"
        if run["mode"] == "Live" and (
            not latest.get("api_online") or os.getenv("DECK_LIVE") != "1"
        ):
            verdict = "interrupted"
        startup_result(rt.state / uid, uid, verdict, fingerprint)
        audit("startup_" + verdict, uid)
    except (TimeoutError, OSError, sqlite3.Error):
        # No result file also means the worker stays on hold.
        return


async def verify_recovery(q, run, require_session):
    changed = "Состояние изменилось. Повторите сверку."
    check(
        run["phase"] == "paused"
        and q.recovery_state
        and q.recovery_state == run.get("recovery_state"),
        changed,
    )
    check(run["mode"] != "Live" or os.getenv("DECK_LIVE") == "1", "Live выключен")
    b = broker_for_run(run)

    def latest():
        return db.execute(
            "SELECT max(seq) FROM dispatch WHERE run=?", (run["id"],)
        ).fetchone()[0]

    before = latest()
    try:
        async with asyncio.timeout(8):
            snapshot = await b.overview(run["account"])
    except (TimeoutError, HTTPException):
        raise HTTPException(409, "Сверка недоступна. Узел остаётся на паузе.") from None
    require_session()
    current = rt.lookup(q.run)
    check(
        current
        and current.get("recovery_state") == q.recovery_state
        and before == latest(),
        changed,
    )
    comparison = compare(current, snapshot)
    check(
        comparison["wallet"]["result"] == "same",
        "Остатки RUB не подтверждены. Обновите сверку.",
    )
    check(
        matches_recovery(current, comparison),
        "Позиция или заявки не подтверждены брокером. Обновите сверку.",
    )
    return current


async def execute(q, require_session):
    op = q.op
    run = rt.lookup(q.run) or {}
    if demo:
        check(
            not q.token
            and (
                (
                    op in ("risk", "strategy", "restore_strategy", "start")
                    and q.mode in ("Backtest", "Training")
                )
                or (op in ("abort", "promote") and run.get("mode") == "Backtest")
                or (
                    op
                    in (
                        "pause",
                        "resume",
                        "cancel",
                        "replace",
                        "stop",
                        "buy",
                        "sell",
                        "close",
                    )
                    and run.get("mode") == "Training"
                )
            ),
            "Недоступно в демо",
        )
    if op == "alert_test":
        check(q.checked, "Подтвердите отправку тестового оповещения.")
        info = rt.alerts.status()
        check(
            info and info["online"] and info["can_test"], "Служба оповещений недоступна"
        )
        check(
            not info["test"] or not info["test"]["cooldown"],
            "Повторная проверка доступна через минуту.",
        )
        try:
            return rt.alerts.request_test(rt.alerts.directory())
        except OSError:
            raise HTTPException(503, "Не удалось записать запрос проверки.") from None
    rt.check_feed(op, run)
    rt.check_trade_state(q, run)
    if not demo and (
        op in ("risk", "delete", "key", "cache", "sandbox_open", "sandbox_fund")
        or (op == "start" and q.mode == "Live")
        or (run.get("mode") == "Live" and op not in ("pause", "cancel", "stop"))
    ):
        rate()
        verify(q.code)
    if op == "risk" or (
        op == "start" and (q.mode == "Live" or q.expected_risk is not None)
    ):
        check(
            q.expected_risk
            and q.expected_risk.model_dump() == get("risk", rt.risk_defaults),
            "Лимиты изменились. Проверьте текущие значения и повторите подтверждение.",
        )
    if op in ("sandbox_open", "sandbox_fund", "sandbox_refresh"):
        c = next((x for x in get("keys", []) if x["id"] == q.connection), None)
        check(
            c
            and not demo
            and c.get("adapter", "tbank") == "tbank"
            and c["env"] == "sandbox",
            "Выберите подключение Т-Банка в Sandbox",
        )
        _, bank = rt.connection(q.connection)
        return await sandbox.execute(
            q, bank, [r for r in rt.runs() if rt.active(r)], require_session
        )
    if op == "cache":
        c = next((x for x in get("keys", []) if x["id"] == q.connection), None)
        check(c and not demo, "Выберите подключение")
        check(
            not any(
                rt.active(r) and r["mode"] == q.mode and r["account"] == q.account
                for r in rt.runs()
            ),
            "Остановите узел",
        )
        if q.cache and q.cache.initialize:
            check(
                not db.execute(
                    "SELECT 1 FROM run_log WHERE account=? AND mode=? LIMIT 1",
                    (q.account, q.mode),
                ).fetchone(),
                "Есть файлы старого профиля. Проверьте восстановление на сервере.",
            )
        await profiles.configure(rt.state, q, c, require_session)
        return {}
    if op in ("strategy", "promote", "restore_strategy"):
        s = q.config
        tested = None
        items = rt.strategies()
        if op == "restore_strategy":
            current = next((x for x in items if x["id"] == q.strategy), None)
            check(current, "Стратегия не найдена")
            check(
                current["version"] == q.strategy_version,
                "Версия стратегии изменилась. Откройте настройки заново.",
            )
            check(
                not q.config
                and not q.run
                and 0 < q.source_version < q.strategy_version,
                "Выберите предыдущую версию",
            )
            source = versions.snapshot(db, current, q.source_version)
            check(source, "Снимок версии недоступен")
            s = Strategy.model_validate(dict(source, version=q.strategy_version))
            tested = source.get("tested")
            if s.plugin:
                check(
                    source.get("module_hash") or (tested or {}).get("code"),
                    "У этой версии нет контрольной суммы модуля. Создайте копию и повторите тест.",
                )
        elif op == "promote":
            base = run.get("strategy") or {}
            result = run.get("result") or {}
            selection = run.get("selection") or {}
            expected = selection.get("winner") if run.get("optimize") else base
            window = (
                selection.get("test")
                if run.get("optimize")
                else [run.get("start"), run.get("end")]
            )
            invalid = "Нужен завершённый бэктест с подтверждёнными параметрами"
            check(
                run.get("mode") == "Backtest"
                and run.get("phase") == "done"
                and q.name.strip()
                and s is None
                and expected
                and window
                and result.get("window") == window
                and result.get("signal") == base.get("signal")
                and all(
                    type(result.get(k)) is int and result[k] == expected.get(k)
                    for k in ("fast", "slow")
                )
                and base.get("version")
                and base.get("id"),
                invalid,
            )
            try:
                s = Strategy.model_validate(
                    base
                    | dict(
                        id="",
                        version=1,
                        name=q.name.strip(),
                        fast=result["fast"],
                        slow=result["slow"],
                    )
                )
            except ValueError:
                raise HTTPException(409, invalid) from None
            tested = dict(
                run=q.run,
                source_id=base["id"],
                source_version=base["version"],
                engine=run["engine"],
                venue=run.get("venue", "MOEX"),
                window=window,
                optimized=bool(selection),
                synthetic=not run.get("data"),
                code=run.get("code"),
            )
            if s.plugin:
                rt.strategy_plugin(dict(plugin=s.plugin, tested=tested))
        check(s and s.fast < s.slow, "Быстрый период должен быть меньше медленного")
        check(
            bool(s.entry) == bool(s.exit)
            and (not s.entry or s.entry != s.exit and not s.plugin),
            "Выберите разные условия входа и выхода без Python",
        )
        check(not s.plugin or not demo and s.plugin in rt.plugins(), "Нет модуля")
        old = next((a for a in items if a["id"] == s.id), None)
        check(old or not s.id, "Нет стратегии")
        check(
            not old or old["version"] == s.version,
            "Версия стратегии изменилась. Откройте настройки заново.",
        )
        obj = s.model_dump() | dict(
            id=s.id or q.id, version=old["version"] + 1 if old else 1
        )
        if tested:
            obj["tested"] = tested
        if op == "restore_strategy":
            obj["restored_from"] = q.source_version
        if s.plugin:
            _, obj["module_hash"] = rt.strategy_plugin(
                source if op == "restore_strategy" else obj
            )
        obj["saved_at"] = int(time.time())
        versions.save(db, items, old, obj)
        return obj
    if op == "risk":
        check(
            q.risk
            and q.risk.order <= q.risk.position
            and q.risk.purchase <= q.risk.gross,
            "Проверьте лимиты",
        )
        put("risk", q.risk.model_dump())
    elif op in ("key", "delete"):
        check(not demo, "Демо • ключи отключены")
        check(
            not q.connection
            or not any(
                rt.active(x) and x["connection"] == q.connection for x in rt.runs()
            ),
            "Остановите узел",
        )
        items = [x for x in get("keys", []) if x["id"] != q.connection]
        if op == "key":
            check(q.name.strip(), "Укажите имя и токен")
            if q.connection:
                check(
                    any(
                        k["id"] == q.connection
                        and k.get("adapter", "tbank") == q.adapter
                        for k in get("keys", [])
                    ),
                    "Нельзя сменить адаптер существующего подключения",
                )
            broker = client(q.adapter, q.env, q.token.strip())
            accounts = await broker.accounts()
            check(
                isinstance(accounts, list)
                and all(
                    isinstance(a, dict) and isinstance(a.get("id"), str) and a["id"]
                    for a in accounts
                ),
                "Выберите счёт",
            )
            check(len({a["id"] for a in accounts}) == len(accounts), "Выберите счёт")
            require_session()
            items.append(
                dict(
                    id=q.connection or q.id,
                    name=q.name,
                    env=q.env,
                    adapter=q.adapter,
                    revision=q.id,
                    accounts=[
                        {k: a.get(k, "") for k in ("id", "name", "access")}
                        for a in accounts
                    ],
                    secret=seal(q.token.strip()),
                )
            )
        put("keys", items)
    elif op == "start":
        started = await rt.start(q, require_session)
        if started.get("mode") in ("Sandbox", "Live") and not started.get("recovery"):
            task = asyncio.create_task(check_startup(started["id"]))
            startup_tasks.add(task)
            task.add_done_callback(startup_tasks.discard)
        return started
    else:
        check(run, "Запуск не найден")
        if (
            op == "resume"
            and run["mode"] in ("Sandbox", "Live")
            and run.get("recovery")
        ):
            run = await verify_recovery(q, run, require_session)
        return rt.send(q, run)
    return {}


@app.post(prefix + "/command")
async def command(q: Command, req: Request):
    def require_session():
        if not authorized(req):
            raise HTTPException(401, "Сессия истекла")

    # Emergency actions should not queue behind broker metadata requests.
    gate = asyncio.Lock() if q.op in ("cancel", "pause", "stop") else lock
    async with gate:
        if gate is lock:
            check(backup_job.get("phase") != "working", "Создаётся резервная копия")
        require_session()
        try:
            audit("request", q.op, q.id)
        except sqlite3.IntegrityError:
            raise HTTPException(
                409, "Команда уже зарегистрирована • проверьте состояние"
            ) from None
        try:
            result = await execute(q, require_session)
        except Exception:
            audit("failed", q.op + " " + q.id)
            raise
        audit(
            q.op,
            (q.run or q.strategy or q.connection or q.id)
            + " "
            + (q.mode if q.op == "start" else ""),
        )
        return result


app.mount("/", StaticFiles(directory=base / "web/dist", html=True, check_dir=False))
