"""Private HTTPS acceptance test with a throwaway owner and no brokerage connection."""

import argparse
import asyncio
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

import pyotp
import uvicorn
from argon2 import PasswordHasher
from cryptography.fernet import Fernet
from playwright.sync_api import sync_playwright


def main(alerts_only=False):
    with tempfile.TemporaryDirectory() as home, socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        url = "https://127.0.0.1:" + str(sock.getsockname()[1])
        os.environ.update(
            DECK_ORIGIN=url,
            DECK_DEMO="0",
            DECK_LIVE="0",
            DECK_CSV_DIR=home,
            DECK_WATCH_DIR=home,
            DECK_PAPER_SOCKET=home + "/paper.sock",
            DECK_HOME=home + "/state",
            DECK_KEY=home + "/master",
        )
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from footprint import seed as seed_archive
        from history_reader import fixture
        from local_feed import Provider

        from deck import api, observations, store, watch
        from deck.broker import TBank
        from deck.iss import MoexISS
        from deck.market_service import serve

        async def sample_account(self, account):
            return dict(
                totalAmountPortfolio=dict(units=account, nano=0, currency="rub"),
                cash=dict(
                    money=[dict(currency="rub", units="89", nano=999999999)],
                    blocked=[dict(currency="rub", units="10", nano=1)],
                ),
                positions=[
                    dict(
                        instrumentUid="uid",
                        quantity=dict(units="40"),
                        averagePositionPrice={},
                        currentPrice={},
                    )
                ],
                brokerOrders=[
                    dict(
                        orderId=order,
                        instrumentUid="another" if order == "MOEX-304" else "uid",
                        direction="ORDER_DIRECTION_BUY",
                        lotsRequested="10",
                        lotsExecuted=filled,
                        initialSecurityPrice=dict(
                            currency="rub", units="315", nano=400000000
                        ),
                        executionReportStatus="EXECUTION_REPORT_STATUS_PARTIALLYFILL",
                    )
                    for order, filled in [
                        ("MOEX-301", "4"),
                        ("MOEX-302", "3"),
                        ("MOEX-304", "2"),
                    ]
                ],
            )

        async def cache_probe(config, mode, account, initialize, require_session):
            assert mode == "Sandbox" and account == "111" and initialize
            assert config["password"] == "temporary-test-only"
            require_session()
            return 160002

        api.profiles.verify = cache_probe
        TBank.overview = sample_account
        sandbox_calls = []

        async def broker_reply(self, method, **body):
            if method == "InstrumentsService/ShareBy":
                return dict(instrument=dict(uid=body["id"], ticker=body["id"]))
            if method == "MarketDataService/GetOrderBook":

                def levels(side, sizes):
                    return [
                        dict(
                            price=dict(units="315", nano=(40 + side * i) * 10000000),
                            quantity=str(size),
                        )
                        for i, size in enumerate(sizes, start=int(side == 1))
                    ]

                if body["instrumentId"] == "GAZP":
                    await asyncio.sleep(0.7)
                return dict(
                    instrumentUid=body["instrumentId"],
                    depth=8,
                    orderbookTs=time.strftime(
                        "%Y-%m-%dT%H:%M:%SZ",
                        time.gmtime(
                            time.time() - (120 if body["instrumentId"] == "LKOH" else 0)
                        ),
                    ),
                    bids=levels(-1, [145, 319, 75, 225, 182, 89, 51, 279]),
                    asks=levels(1, [88, 209, 71, 117, 256, 141, 95, 104]),
                    isConsistent=True,
                )
            if method == "MarketDataService/GetCandles":

                def price(n):
                    return dict(units="315", nano=n * 10000000)

                return dict(
                    candles=[
                        dict(
                            time=f"2026-08-03T{i}:00:00Z",
                            open=price(24 + i),
                            high=price(32 + i),
                            low=price(18 + i),
                            close=price(24 + i + (-3 if i % 3 == 0 else 4)),
                        )
                        for i in range(10, 19)
                    ]
                )
            if method == "SandboxService/GetSandboxOrderState":
                assert self.sandbox and self.token == "fake-only"
                assert (
                    body["accountId"] == "222"
                    and body["orderIdType"] == "ORDER_ID_TYPE_EXCHANGE"
                )
                assert body["orderId"] in ("MOEX-301", "MOEX-302")
                first = body["orderId"] == "MOEX-301"
                stages = [
                    dict(
                        tradeId="SANDBOX-1" if first else "SANDBOX-2",
                        quantity="4",
                        price=dict(
                            units="315",
                            nano=400000000 if first else 390000000,
                            currency="rub",
                        ),
                    )
                ]
                if first:
                    stages.append(
                        dict(
                            tradeId="SANDBOX-4",
                            quantity="6",
                            price=dict(units="315", nano=380000000, currency="rub"),
                        )
                    )
                return dict(
                    (await sample_account(self, "222"))["brokerOrders"][
                        0 if first else 1
                    ],
                    lotsExecuted="10" if first else "4",
                    executionReportStatus="EXECUTION_REPORT_STATUS_FILL"
                    if first
                    else "EXECUTION_REPORT_STATUS_PARTIALLYFILL",
                    executedCommission=dict(
                        currency="rub",
                        units="15" if first else "6",
                        nano=770000000 if first else 310000000,
                    ),
                    stages=stages,
                )
            assert self.sandbox and self.token == "fixture-sandbox"
            sandbox_calls.append(method)
            if method == "SandboxService/OpenSandboxAccount":
                assert body == {"name": "Training 01"}
                return {"accountId": "333"}
            if method == "SandboxService/GetSandboxAccounts":
                return dict(
                    accounts=[
                        dict(
                            id="333",
                            name="Training 01",
                            accessLevel="ACCOUNT_ACCESS_LEVEL_FULL_ACCESS",
                            status="ACCOUNT_STATUS_OPEN",
                        )
                    ]
                )
            if method == "SandboxService/SandboxPayIn":
                assert body == dict(
                    accountId="333", amount=dict(units="50000", nano=0, currency="rub")
                )
                return dict(balance=dict(currency="rub", units="50000", nano=0))
            raise AssertionError(method)

        TBank.call = broker_reply

        async def sample(self, symbol, name, **params):
            assert name == "candles"
            return [
                dict(
                    begin=f"2026-08-03 {i}:00:00",
                    open=300,
                    high=301,
                    low=299,
                    close=300.10,
                )
                for i in range(10, 18)
            ]

        MoexISS.table = sample
        fixture(Path(home), "MOEX", "SBER")
        store.key.write_bytes(Fernet.generate_key())
        store.put(
            "keys",
            [
                dict(
                    name="Public ISS",
                    id="sample",
                    env="public",
                    adapter="moex",
                    accounts=[],
                    secret=store.seal(""),
                ),
                dict(
                    name="Local history",
                    id="sample-csv",
                    env="public",
                    adapter="csv_moex",
                    accounts=[],
                    secret=store.seal(""),
                ),
                dict(
                    name="Local stream",
                    id="stream",
                    env="public",
                    adapter="local_feed",
                    accounts=[],
                    secret=store.seal(""),
                ),
                dict(
                    name="New sandbox",
                    id="empty-bank",
                    env="sandbox",
                    accounts=[],
                    revision="r1",
                    secret=store.seal("fixture-sandbox"),
                ),
                dict(
                    name="Test broker",
                    id="paper-test",
                    env="sandbox",
                    accounts=[
                        dict(
                            id=str(n),
                            name=str(n),
                            access="ACCOUNT_ACCESS_LEVEL_FULL_ACCESS",
                        )
                        for n in (111, 222)
                    ],
                    secret=store.seal("fake-only"),
                ),
            ],
        )
        records = seed_archive(store.state, 53)
        for i, r in enumerate(records):
            r["strategy"]["name"] = f"Archive {i:02d}"
        example = records[50]
        example.update(
            mode="Sandbox",
            account="222",
            connection="paper-test",
            manual=False,
            engine_build=api.rt.pinned.current(),
            risk=dict(api.rt.risk_defaults, order=5),
        )
        # Display fixture only. Real sampling is checked separately on the Paper node.
        stats = {}
        for i in range(121):
            observations.sample(
                stats,
                dict(
                    phase="running",
                    feed=dict(state="stale" if i == 40 else "fresh", age_ms=i * 2),
                ),
                dict(cpu=0.4 + i / 200, rss=82),
                dict(cpu=1.8 + i / 500, rss=186 + i / 5),
                49,
                "connected" if i > 60 else "headless",
                "test",
                i * 60,
                int(time.time()) - 7200 + i * 60,
            )
        store.db.execute(
            "INSERT INTO observation VALUES (?,?)", (example["id"], json.dumps(stats))
        )
        log = [
            dict(
                id=f"DECK-{i}",
                origin="robot" if i == 1 else "manual" if i == 2 else "unknown",
                source_name="EMA Trend",
                source_version=7,
                restored=True,
                source_run=records[51]["id"] if i != 3 else None,
                remaining="60",
                avg="315.40",
                created="1797350000000000000",
                updated="1797350001000000000",
                events=[
                    dict(
                        kind="OrderInitialized",
                        ns="1797350000000000000",
                        price="315.40",
                    ),
                    dict(kind="OrderAccepted", ns="1797350000500000000"),
                    dict(
                        kind="OrderFilled",
                        last_px="315.40",
                        last_qty="40",
                        trade_id=f"SANDBOX-{i}",
                        commission="0.00 RUB",
                        journal_fee=dict(state="final", amount="6.31 RUB")
                        if i == 1
                        else dict(state="provisional", amount="6.28 RUB")
                        if i == 2
                        else dict(state="unknown", amount=None),
                        ns="1797350001000000000",
                    ),
                ],
                venue_id=f"MOEX-30{i}",
                closed=False,
                price="315.40",
                side="BUY",
                qty="100",
                filled="40",
                status="PARTIALLY_FILLED",
            )
            for i in [1, 2, 3]
        ]
        (store.state / example["id"] / "status.json").write_text(
            json.dumps(
                dict(
                    phase="stopped",
                    updated=int(time.time()),
                    orders=log,
                    order_log=log,
                    cash="90",
                    cash_locked="10",
                    cash_total="100",
                    lot_size=10,
                    instrument_uid="uid",
                    units="40",
                )
            )
        )
        store.put("runs", records)
        api.rt.migrate()
        password = secrets.token_urlsafe(24)
        totp = pyotp.TOTP(pyotp.random_base32())
        recovery = [secrets.token_urlsafe(15) for _ in range(7)]
        store.put(
            "owner",
            dict(
                password=PasswordHasher().hash(password),
                seed=store.seal(totp.secret),
                codes=[store.digest(c) for c in recovery],
            ),
        )
        cert, key = home + "/cert.pem", home + "/key.pem"
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-days",
                "1",
                "-subj",
                "/CN=localhost",
                "-keyout",
                key,
                "-out",
                cert,
            ],
            stderr=subprocess.DEVNULL,
            check=True,
        )
        provider = Provider()
        provider.step = "0.0005"
        provider.bid = "299.9535"
        provider.ask = "300.0005"

        delivery = threading.Event()

        async def monitor():
            receiver = watch.Monitor(Path(home), "ru", lambda _: delivery.is_set())
            while True:
                receiver.poll()
                await asyncio.sleep(2)

        @asynccontextmanager
        async def running(app):
            async with api.lifespan(app):
                alarm = asyncio.create_task(monitor())
                ready = asyncio.Event()
                task = asyncio.create_task(
                    serve(os.environ["DECK_PAPER_SOCKET"], provider, ready)
                )
                await asyncio.wait_for(ready.wait(), 3)
                try:
                    yield
                finally:
                    task.cancel()
                    alarm.cancel()
                    await asyncio.gather(task, alarm, return_exceptions=True)

        api.app.router.lifespan_context = running
        server = uvicorn.Server(
            uvicorn.Config(
                api.app, ssl_certfile=cert, ssl_keyfile=key, log_level="warning"
            )
        )
        thread = threading.Thread(
            target=server.run, kwargs={"sockets": [sock]}, daemon=True
        )
        uid = "2650e65f-98a8-4769-ac32-123456789abc"
        directory = store.state / uid
        directory.mkdir()
        proc = subprocess.Popen(
            [sys.executable, "-I", store.base / "deck/launch.py"],
            cwd=directory,
            stdin=subprocess.PIPE,
        )
        try:
            api.rt.add_run(
                dict(
                    id=uid,
                    mode="Backtest",
                    strategy=api.rt.defaults[0],
                    at=int(time.time()),
                    pid=proc.pid,
                    account="",
                    start="2026-08-03",
                    end="2026-08-28",
                )
            )
            api.db.execute(
                "INSERT INTO latest_failure VALUES ('Paper',?)", (int(time.time()),)
            )
            thread.start()
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.05)
            assert server.started
            with sync_playwright() as pw:
                browser = pw.chromium.launch(args=["--no-sandbox"])
                errors = []

                def device(width):
                    ctx = browser.new_context(
                        ignore_https_errors=True, viewport=dict(width=width, height=870)
                    )
                    ctx.set_default_timeout(6500)
                    ctx.on(
                        "page",
                        lambda page: page.on(
                            "pageerror", lambda e: errors.append(str(e))
                        ),
                    )
                    page = ctx.new_page()
                    chart_requests = []
                    page.on(
                        "request",
                        lambda r: (
                            chart_requests.append(r.url)
                            if "/PriceSeries-" in r.url
                            else None
                        ),
                    )
                    page.goto(url)
                    page.locator(".auth form").wait_for()
                    assert not chart_requests
                    return page

                def login(page, code, ok=True):
                    page.locator("[autocomplete=current-password]").fill(password)
                    page.locator("[autocomplete=one-time-code]").fill(code)
                    page.locator(".auth .primary").click()
                    if ok:
                        page.locator("header").wait_for()
                        c = next(
                            c for c in page.context.cookies() if c["name"] == "deck"
                        )
                        assert (
                            c["httpOnly"] and c["secure"] and c["sameSite"] == "Strict"
                        )
                    else:
                        page.locator(".auth .red").wait_for()
                        assert not page.locator(
                            "[autocomplete=one-time-code]"
                        ).input_value()

                desktop = device(1420)
                phone = device(390)
                login(desktop, "bad-code", False)
                if time.time() % 30 > 28:
                    time.sleep(2)
                login(desktop, totp.now())
                desktop.locator("nav button").nth(10).click()
                desktop.locator(".process-metrics").filter(
                    has_text="PID " + str(proc.pid)
                ).wait_for()
                desktop.get_by_title("English", exact=True).click()
                desktop.get_by_text("Processes", exact=True).wait_for()
                alerts = desktop.locator(".alerts")
                alerts.get_by_text("Alert delivery failed", exact=True).wait_for(
                    timeout=12000
                )
                delivery.set()
                alerts.get_by_text("Monitor online", exact=True).wait_for(timeout=27000)
                alerts.get_by_text("Paper · Node failure in past 30 minutes").wait_for()
                alerts.get_by_text("Send test", exact=True).click()
                alerts.get_by_text("Cancel", exact=True).click()
                assert not (Path(home) / "test.json").exists()
                alerts.screenshot(
                    path="/tmp/watch-en.png",
                    style=".toast,.dock{visibility:hidden!important}",
                )
                disk = desktop.locator(".storage")
                disk.get_by_text("Measure storage", exact=True).click()
                disk.get_by_text("Deck database and SQLite journals").wait_for()
                assert disk.locator(".part").count() == 5
                disk.screenshot(
                    path="/tmp/storage-en.png",
                    style=".dock,.toast{visibility:hidden!important}",
                )
                desktop.set_viewport_size(dict(width=390, height=844))
                desktop.get_by_title("Русский", exact=True).click()
                disk.get_by_text("База панели и журналы SQLite").wait_for()
                alerts.get_by_text("Paper · Сбой узла за последние 30 минут").wait_for()
                alerts.get_by_text("Отправить тест", exact=True).click()
                alerts.get_by_text("Подтвердить", exact=True).click()
                alerts.get_by_text("Приёмник принял тест", exact=False).wait_for(
                    timeout=20000
                )
                assert alerts.get_by_role("button", name="Отправить тест").is_disabled()
                probe_id = json.loads((Path(home) / "test.json").read_text())["key"]
                assert (
                    probe_id[:6] in alerts.inner_text()
                    and probe_id not in alerts.inner_text()
                )
                alerts.screenshot(
                    path="/tmp/watch-mobile.png",
                    style=".toast,.dock{visibility:hidden!important}",
                )
                assert desktop.evaluate(
                    "document.documentElement.scrollWidth <= innerWidth"
                )
                print(
                    "PASS external alert confirmation, cancellation and mobile receipt",
                    flush=True,
                )
                if alerts_only:
                    assert not errors, errors
                    browser.close()
                    return
                disk.screenshot(
                    path="/tmp/storage.png",
                    style=".dock,.toast{visibility:hidden!important}",
                )
                desktop.set_viewport_size(dict(width=1420, height=870))
                desktop.get_by_title("English", exact=True).click()
                desktop.locator(".process-metrics button").click()
                desktop.get_by_text("Stop job", exact=True).click()
                desktop.get_by_text("Confirm", exact=True).click()
                assert proc.wait(5) < 0
                desktop.locator(".dialog").wait_for(state="hidden")
                desktop.locator("nav button").nth(8).click()
                desktop.get_by_text("Older runs").click()
                desktop.get_by_text("Newer runs").wait_for()
                desktop.get_by_title("Русский", exact=True).click()
                desktop.locator("button.entry").filter(
                    has_text="Archive 25"
                ).first.wait_for()
                desktop.get_by_text("Ранние запуски").click()
                desktop.locator("button.entry").filter(
                    has_text="Archive 52"
                ).first.click()
                desktop.locator(".dialog h2").filter(has_text="Archive 52").wait_for()
                desktop.get_by_text("Заявки · 12").wait_for()
                desktop.keyboard.press("Escape")
                desktop.locator("button.entry").filter(
                    has_text="Archive 50"
                ).first.click()
                desktop.get_by_text("Заявки · 3").click()
                focus = desktop.locator(".dialog .focus")
                focus.get_by_text("EMA Trend · v7", exact=True).wait_for()
                assert records[51]["id"] in focus.inner_text()
                details = focus.locator(".executions")
                details.locator("summary").click()
                assert (
                    "-12\u00a0622,31 ₽" in details.inner_text()
                    and "SANDBOX-1" in details.inner_text()
                )
                assert (
                    "0,00 RUB" in details.inner_text()
                    and "6,31 RUB" in details.inner_text()
                )
                focus.screenshot(
                    path="/tmp/restored.png",
                    style=".toast{visibility:hidden!important}",
                )
                panel = focus.locator(".broker-order")
                panel.locator("button").click()
                panel.get_by_text("Расхождение", exact=True).first.wait_for(
                    timeout=5000
                )
                assert panel.locator("table").first.locator("tr.red").count() == 2
                assert panel.locator("table").first.locator("tr.red").last.locator(
                    "td"
                ).all_inner_texts() == [
                    "40",
                    "100",
                ]
                desktop.set_viewport_size(dict(width=390, height=844))
                assert panel.evaluate("el=>el.scrollWidth <= el.clientWidth")
                fills = panel.locator(".broker-fills")
                assert (
                    "Только у брокера" in fills.inner_text()
                    and "315,38 ₽" in fills.inner_text()
                )
                assert (
                    "15,77 ₽" in fills.inner_text() and "6,31 ₽" in fills.inner_text()
                )
                panel.screenshot(
                    path="/tmp/broker-order.png",
                    style=".toast,.dock{visibility:hidden!important}",
                )
                desktop.set_viewport_size(dict(width=1420, height=870))
                desktop.locator(".dialog .orderrow").nth(1).click()
                assert not panel.locator("table").count()
                assert "Вручную" in focus.inner_text()
                details.locator("summary").click()
                assert (
                    "Предв. комиссия" in details.inner_text()
                    and not details.locator(".net").count()
                )
                panel.locator("button").click()
                fills.locator("tr.red").wait_for(timeout=5000)
                assert (
                    "315,39 ₽" in fills.inner_text()
                    and "315,40 ₽" in fills.inner_text()
                )
                assert "6,28" not in fills.inner_text()
                desktop.get_by_title("English", exact=True).evaluate("el=>el.click()")
                fills.get_by_text("Trade ID", exact=True).wait_for(timeout=5000)
                assert "315.39 ₽" in fills.inner_text()
                panel.screenshot(
                    path="/tmp/broker-fills-en.png",
                    style=".toast,.dock{visibility:hidden!important}",
                )
                desktop.get_by_title("Русский", exact=True).evaluate("el=>el.click()")
                desktop.locator(".dialog .orderrow").nth(2).click()
                assert "Источник неизвестен" in focus.inner_text()
                details.locator("summary").click()
                assert (
                    "Комиссия неизвестна" in details.inner_text()
                    and not details.locator(".net").count()
                )
                desktop.keyboard.press("Escape")
                desktop.get_by_text("Новые запуски").click()
                desktop.locator("button.entry").filter(
                    has_text="Archive 25"
                ).first.wait_for()
                desktop.locator("nav button").nth(3).click()
                desktop.get_by_text("SBER · MOEX · 1H").wait_for()
                desktop.locator("canvas").first.wait_for()
                desktop.get_by_placeholder("Тикер", exact=True).fill("GAZP")
                assert not desktop.get_by_text("SBER · MOEX · 1H").count()
                desktop.locator("nav button").nth(9).click()
                desktop.locator(".entry").filter(has_text="Local history").get_by_text(
                    "Выбрать"
                ).click()
                desktop.locator("nav button").nth(6).click()
                desktop.get_by_text("Загрузить", exact=True).click()
                modal = desktop.locator("form.dialog")
                modal.get_by_text("SBER.MOEX.csv", exact=True).wait_for()
                modal.locator("input[type=date]").first.fill("2026-07-15")
                modal.get_by_text("Запустить", exact=True).click()
                data = (
                    desktop.locator("button.entry").filter(has_text="CSV · MOEX").first
                )
                data.get_by_text("297", exact=True).wait_for(timeout=15000)
                data.click()
                button = modal.get_by_text("Бэктест по этим данным", exact=True)
                button.wait_for()
                modal.locator(".catalog-chart canvas").first.wait_for()
                desktop.set_viewport_size(dict(width=390, height=844))
                desktop.wait_for_timeout(350)
                modal.screenshot(
                    path="/tmp/catalog-mobile.png",
                    style=".toast,.dock{visibility:hidden!important}",
                )
                assert modal.evaluate("e=>e.scrollWidth<=e.clientWidth+1")
                button.click()
                assert modal.get_by_label("Данные", exact=False).first.input_value()
                assert (
                    modal.locator("input[type=date]").first.input_value()
                    == "2026-07-29"
                )
                modal.screenshot(
                    path="/tmp/dataset-mobile.png",
                    style=".toast,.dock{visibility:hidden!important}",
                )
                desktop.set_viewport_size(dict(width=1420, height=870))
                modal.get_by_text("Запустить", exact=True).click()
                desktop.locator(".test-row").filter(has_text="SBER").first.wait_for(
                    timeout=15000
                )
                desktop.locator(".test-row").filter(has_text="SBER").first.locator(
                    ".entry"
                ).click()
                modal.get_by_text("Sharpe", exact=False).first.wait_for(timeout=10000)
                assert "Синтетические цены" not in modal.inner_text()
                desktop.keyboard.press("Escape")
                desktop.locator("nav button").nth(9).click()
                desktop.locator(".entry").filter(has_text="Local stream").get_by_text(
                    "Выбрать"
                ).click()
                desktop.get_by_text("Запустить Paper", exact=True).click()
                assert modal.locator("option[value=Live]").is_disabled()
                assert modal.locator("option[value=Sandbox]").is_disabled()
                assert modal.locator("option[value=Shadow]").is_enabled()
                modal.get_by_text("Запустить", exact=True).click()
                desktop.locator("nav button").nth(4).click()
                strip = desktop.locator(".feed-strip")
                strip.locator('.feed[data-state="fresh"]').wait_for(timeout=15000)
                assert "0,0005" in strip.inner_text()
                desktop.locator(".node-entry").get_by_text("Купить").click()
                assert modal.locator("input[type=number]").input_value() == "10"
                field = modal.get_by_label("Лимитная цена", exact=False)
                field.fill("290,0021")
                assert modal.get_by_text("Подтвердить", exact=True).is_disabled()
                field.fill("290,0025")
                assert (
                    "2\u00a0900,025 ₽" in modal.locator(".trade-preview").inner_text()
                )
                desktop.set_viewport_size(dict(width=390, height=844))
                modal.screenshot(
                    path="/tmp/manual-preview.png",
                    style=".toast,.dock{visibility:hidden!important}",
                )
                desktop.set_viewport_size(dict(width=1420, height=870))
                modal.get_by_text("Подтвердить", exact=True).click()
                row = (
                    desktop.locator(".desk .orderrow").filter(has_text="В рынке").first
                )
                row.wait_for(timeout=10000)
                assert "290,0025" in row.inner_text()
                assert (
                    "290,0025"
                    in desktop.locator(".desk .plot svg").first.text_content()
                )
                desktop.locator(".desk .controls").get_by_text(
                    "Отменить заявку"
                ).wait_for()
                desktop.set_viewport_size(dict(width=1420, height=1000))
                strip.evaluate("el=>el.scrollIntoView({block:'start'})")
                desktop.screenshot(
                    path="/tmp/socket-paper.png",
                    style=".toast{visibility:hidden!important}",
                )
                provider.broken = True
                strip.locator('.feed[data-state="stale"]').wait_for()
                assert (
                    desktop.locator(".node-entry").get_by_text("Купить").is_disabled()
                )
                assert (
                    desktop.locator(".desk .controls")
                    .get_by_text("Отменить заявку")
                    .is_enabled()
                )
                desktop.set_viewport_size(dict(width=390, height=844))
                desktop.get_by_title("English", exact=True).click()
                assert "Reconnects" in strip.inner_text()
                assert (
                    "290.0025" in desktop.locator(".desk .orderrow").first.inner_text()
                )
                assert desktop.evaluate(
                    "document.documentElement.scrollWidth <= innerWidth"
                )
                strip.evaluate("el=>el.scrollIntoView({block:'center'})")
                strip.screenshot(
                    path="/tmp/socket-stale.png",
                    style=".toast,.dock{visibility:hidden!important}",
                )
                desktop.set_viewport_size(dict(width=1420, height=870))
                desktop.get_by_title("Русский", exact=True).click()
                desktop.locator(".desk .controls").get_by_text(
                    "Отменить заявку"
                ).click()
                modal.get_by_text("Подтвердить", exact=True).click()
                desktop.locator(".desk .orderrow").filter(
                    has_text="Отменена"
                ).first.wait_for()
                provider.broken = False
                strip.locator('.feed[data-state="fresh"]').wait_for(timeout=18000)
                for _ in range(70):
                    sample = store.db.execute(
                        """SELECT data FROM observation JOIN run_log ON run_log.id=observation.run WHERE mode='Paper'"""
                    ).fetchone()
                    if sample:
                        break
                    time.sleep(0.1)
                assert (
                    sample
                    and json.loads(sample[0])["groups"]["connected"]["node_rss"]["peak"]
                    > 0
                )
                strip.locator("button").first.click()
                modal.get_by_text("Остановить узел", exact=True).click()
                modal.get_by_text("Подтвердить", exact=True).click()
                strip.wait_for(state="detached", timeout=20000)
                print(
                    "PASS HTTPS owner Paper socket, order, stale UI, cancel and stop",
                    flush=True,
                )
                desktop.reload()
                desktop.locator("nav button").nth(9).click()
                desktop.locator(".entry").filter(has_text="New sandbox").get_by_text(
                    "Выбрать"
                ).click()
                sb = desktop.locator("section.sandbox")
                assert not sb.get_by_text("Пополнить виртуальными рублями").count()
                sb.get_by_text("Открыть счёт Sandbox", exact=True).click()
                sb.get_by_label("Название счёта").fill("Training 01")
                assert sb.locator(".primary").is_disabled()

                def confirm_sandbox():
                    sb.locator("input[type=checkbox]").check()
                    while (
                        time.time() // 30 <= store.get("last", 0)
                        or time.time() % 30 > 28
                    ):
                        time.sleep(0.25)
                    sb.get_by_label("TOTP").fill(totp.now())
                    assert sb.locator("form").evaluate("f=>f.checkValidity()")
                    sb.locator(".primary").click()

                confirm_sandbox()
                sb.get_by_text("Пополнить виртуальными рублями").wait_for()
                assert desktop.locator("main select").input_value() == "333"
                desktop.set_viewport_size(dict(width=390, height=844))
                sb.get_by_text("Пополнить виртуальными рублями").click()
                sb.get_by_label("Виртуальные рубли", exact=True).fill("50000")
                confirm_sandbox()
                sb.get_by_text("Остаток после операции", exact=False).wait_for()
                assert "50 000,00" in sb.inner_text().replace("\xa0", " ")
                assert desktop.evaluate(
                    "document.documentElement.scrollWidth <= innerWidth"
                )
                sb.screenshot(
                    path="/tmp/sandbox-mobile.png",
                    style=".toast,.dock{visibility:hidden!important}",
                )
                desktop.set_viewport_size(dict(width=1420, height=870))
                desktop.get_by_title("English", exact=True).click()
                sb.get_by_text("Balance after deposit", exact=False).wait_for()
                sb.screenshot(
                    path="/tmp/sandbox-en.png",
                    style=".toast,.dock{visibility:hidden!important}",
                )
                desktop.get_by_title("Русский", exact=True).click()
                assert sandbox_calls.count("SandboxService/OpenSandboxAccount") == 1
                assert sandbox_calls.count("SandboxService/SandboxPayIn") == 1
                print(
                    "PASS SandboxService UI with simulated account opening, refresh and deposit",
                    flush=True,
                )
                desktop.locator(".entry").filter(has_text="Test broker").get_by_text(
                    "Выбрать"
                ).click()
                desktop.locator("main select").select_option("222")
                desktop.locator("nav button").nth(1).click()
                desktop.locator(".capital").filter(has_text="222,00").wait_for()
                equity = desktop.locator(".equity")
                positions = desktop.locator(".positions")
                assert "222" in equity.locator(".account-status").inner_text()
                assert positions.locator("tbody td").last.inner_text().strip() == "—"
                refresh = equity.get_by_label("Обновить", exact=True)
                route_pattern = "**/api/v1/portfolio?**"

                def unavailable(route):
                    route.fulfill(status=502, json={"detail": "Broker offline"})

                desktop.route(route_pattern, unavailable)
                refresh.click()
                equity.get_by_text("Broker offline", exact=True).wait_for()
                assert not equity.locator(".capital").count()
                assert not equity.locator(".empty").count()
                assert positions.locator(".count").inner_text() == "—"
                assert positions.get_by_text("JSON", exact=False).is_disabled()
                assert not positions.locator("tbody tr").count()
                desktop.set_viewport_size(dict(width=390, height=844))
                assert equity.evaluate("e => e.scrollWidth <= e.clientWidth")
                equity.screenshot(path="/tmp/account-offline.png")
                desktop.set_viewport_size(dict(width=1420, height=870))
                desktop.get_by_title("English", exact=True).click()
                equity.get_by_text(
                    "Could not refresh account data", exact=True
                ).wait_for()
                desktop.get_by_title("Русский", exact=True).click()
                desktop.unroute(route_pattern, unavailable)

                def empty_account(route):
                    response = route.fetch()
                    data = response.json()
                    data.update(positions=[], cash=None)
                    route.fulfill(response=response, json=data)

                desktop.route(route_pattern, empty_account)
                refresh.click()
                equity.get_by_text("Остатки и блокировки недоступны").wait_for()
                positions.get_by_text("Нет открытых позиций кроме валюты").wait_for()
                assert positions.locator(".count").inner_text() == "0"
                desktop.unroute(route_pattern, empty_account)
                refresh.click()
                positions.locator("tbody tr").first.wait_for()
                assert positions.get_by_text("JSON", exact=False).is_enabled()
                print(
                    "PASS portfolio error, missing prices, partial data and recovery",
                    flush=True,
                )
                desktop.get_by_text("Сверить с брокером", exact=True).click()
                panel = desktop.locator(".reconciliation")
                panel.get_by_text("Только у брокера", exact=True).wait_for(timeout=6000)
                assert panel.locator("article").count() == 4
                assert panel.get_by_text("Только в узле", exact=True).count() == 1
                assert (
                    panel.locator("article")
                    .get_by_text("Расхождение", exact=True)
                    .count()
                    == 1
                )
                wallet = panel.locator(".wallet")
                assert (
                    "89,999999999" in wallet.inner_text()
                    and "10,000000001" in wallet.inner_text()
                )
                assert wallet.locator("tr.red").count() == 2
                assert "Δ -0,000000001" in wallet.inner_text()
                assert "Δ +0,000000001" in wallet.inner_text()
                assert "2 / 3" in panel.locator(".summary").inner_text()
                assert "Другой инструмент" in panel.locator("article").last.inner_text()
                assert "30 / 100" in panel.locator("article").first.inner_text()
                panel.screenshot(
                    path="/tmp/comparison.png",
                    style=".toast{visibility:hidden!important}",
                )
                # Equal client IDs on several nodes must never redirect order actions.
                nodes = []
                for i, (mode, number) in enumerate(
                    [
                        ("Sandbox", "222"),
                        ("Sandbox", "111"),
                        ("Paper", "222"),
                        ("Live", "222"),
                    ]
                ):
                    order = dict(
                        log[0],
                        restored=False,
                        source_run=None,
                        source_name=f"Bot {i}",
                        closed=False,
                    )
                    nodes.append(
                        dict(
                            example,
                            id=f"robot-{i:02d}",
                            mode=mode,
                            account=number,
                            strategy=dict(
                                example["strategy"],
                                name=f"Bot {i}",
                                symbol="SBER",
                                version=7,
                            ),
                            orders=[order],
                            order_log=[order],
                            events=[],
                            phase="running",
                            units="40",
                            lot_size=10,
                            cash="100",
                            bid="315.30",
                            ask="315.50",
                            api_online=True,
                            feed=dict(
                                state="fresh",
                                age_ms=1,
                                max_age_ms=15000,
                                cash_available=True,
                            ),
                        )
                    )

                # Override only browser responses. The server keeps DECK_LIVE=0.
                displayed = dict(
                    order=10, position=100, loss=1000, purchase=10000, gross=50000
                )
                nodes[-1]["risk"] = dict(displayed, order=5, loss=500)

                low_disk = False

                def with_nodes(route):
                    res = route.fetch()
                    data = res.json()
                    data["runs"] = nodes + data["runs"]
                    data["risk"] = dict(displayed)
                    data["live"] = True
                    if low_disk:
                        data["system"]["storage"].update(
                            free=100, reserve=256, blocked=True, warning=True
                        )
                    data["keys"].append(
                        dict(
                            data["keys"][-1],
                            id="prod-test",
                            name="Test Live",
                            env="production",
                        )
                    )
                    route.fulfill(response=res, json=data)

                pattern = "**/api/v1/state?**"
                desktop.route(pattern, with_nodes)
                store.audit("board-test")
                rows = desktop.locator(".desk .orderrow")
                rows.first.wait_for()
                assert rows.count() == 1 and "Sandbox · 222" in rows.first.inner_text()
                desktop.locator("nav button").nth(3).click()
                market = desktop.locator(".market")
                market.get_by_text("SBER", exact=True).click()
                level = market.locator(".level.matched")
                level.wait_for()
                desktop.wait_for_timeout(850)
                assert "315,40" in level.inner_text()
                assert "Спред · 0,01" in market.inner_text()
                marker = market.locator(".depth-order")
                assert marker.count() == 1 and "Bot 0" in marker.inner_text()
                desktop.set_viewport_size(dict(width=390, height=844))
                assert market.evaluate("e=> e.scrollWidth<=e.clientWidth")
                market.locator(".depth").screenshot(
                    path="/tmp/depth-mobile.png",
                    style=".toast,.dock{visibility:hidden!important}",
                )
                marker.click()
                desktop.locator("form.dialog .focus").filter(
                    has_text="DECK-1"
                ).wait_for(timeout=5000)
                desktop.keyboard.press("Escape")
                desktop.set_viewport_size(dict(width=1420, height=870))
                desktop.get_by_title("English", exact=True).click()
                market.get_by_text("Spread · 0.01", exact=False).wait_for(timeout=5000)
                market.screenshot(
                    path="/tmp/depth-en.png",
                    style=".toast{visibility:hidden!important}",
                )
                desktop.get_by_title("Русский", exact=True).click()
                source = market.locator("select")
                source.select_option('["paper-test","111"]')
                marker.filter(has_text="Bot 1").wait_for(timeout=5000)
                assert marker.count() == 1
                source.select_option('["paper-test","222"]')
                marker.filter(has_text="Bot 0").wait_for(timeout=5000)
                market.locator("p.warning").filter(has_text="Снимок устарел").wait_for(
                    timeout=19500
                )
                with desktop.expect_response(
                    lambda r: "/api/v1/market?" in r.url and "SBER" in r.url,
                    timeout=5000,
                ):
                    market.locator(".auto-market input").check()
                market.locator("p.warning").wait_for(state="hidden", timeout=5000)
                level.wait_for()
                market.get_by_text("LKOH", exact=True).click()
                market.get_by_text("LKOH · MOEX · 1H").wait_for()
                market.locator("p.warning").filter(has_text="Снимок устарел").wait_for(
                    timeout=3000
                )
                assert not marker.count()
                desktop.locator("nav button").nth(4).click()
                rows.first.wait_for()
                print(
                    "PASS market depth, delayed symbol, account scope and robot order",
                    flush=True,
                )
                accounts = desktop.locator(".workspace select").first
                scope = desktop.locator(".workspace select").last
                accounts.select_option('["paper-test","111"]')
                target = desktop.locator(".desk .target")
                assert "Sandbox · 111" in target.inner_text()
                assert desktop.locator(".node-entry").count() == 1
                scope.select_option("run:robot-03")
                assert (
                    "Live · 222" in target.inner_text()
                    and "prod-test" in accounts.input_value()
                )
                desktop.locator("nav button").first.click()
                desktop.locator(".title .primary").click()
                review = desktop.locator("form.dialog")
                review.get_by_label("Режим", exact=False).first.select_option(
                    "Live", timeout=4000
                )
                assert review.locator(".limits tbody tr").count() == 5
                assert review.locator(".primary").is_enabled()
                low_disk = True
                store.audit("board-disk-low")
                desktop.locator(".disk-warning").wait_for()
                assert review.locator(".primary").is_disabled()
                assert "Дисковый резерв" in review.inner_text()
                low_disk = False
                store.audit("board-disk-ok")
                desktop.locator(".disk-warning").wait_for(state="hidden")
                assert review.locator(".primary").is_enabled()
                displayed["gross"] = 45000
                store.audit("board-limit-test")
                review.get_by_text("Лимиты изменились", exact=False).wait_for()
                assert review.locator(".primary").is_disabled()
                assert "50" in review.locator(".limits tbody tr").last.inner_text()
                review.get_by_label("Закрыть окно").click()
                desktop.locator("nav button").nth(4).click()
                desktop.locator(".feed-strip button").first.click()
                review.get_by_text("Лимиты запуска", exact=True).click()
                assert review.locator(".limits tbody td").first.inner_text() == "5"
                review.get_by_label("Закрыть окно").click()
                scope.select_option("run:robot-02")
                assert (
                    "Локальное исполнение" in target.inner_text()
                    and "222" not in target.inner_text()
                )
                scope.select_option("all")
                assert rows.count() == 4
                rows.filter(has_text="Bot 1").click()
                desktop.get_by_title("English", exact=True).click()
                assert "Sandbox · 111" in target.inner_text()
                assert "Local execution" in rows.filter(has_text="Bot 2").inner_text()
                assert "Nodes and orders" in desktop.locator(".workspace").inner_text()
                desktop.set_viewport_size(dict(width=390, height=844))
                assert desktop.evaluate(
                    "document.documentElement.scrollWidth <= innerWidth"
                )
                desktop.set_viewport_size(dict(width=1420, height=870))
                desktop.get_by_title("Русский", exact=True).click()
                desktop.locator(".desk").screenshot(
                    path="/tmp/board.png", style=".toast{visibility:hidden!important}"
                )
                desktop.locator("nav button").first.click()
                highlight = desktop.locator(".bots .robot-orders").filter(
                    has_text="Sandbox · 111"
                )
                assert "40 / 100" in highlight.inner_text()
                desktop.get_by_title("English", exact=True).click()
                assert (
                    "40 / 100" in highlight.inner_text()
                    and "315.40" in highlight.inner_text()
                )
                desktop.get_by_title("Русский", exact=True).click()
                highlight.click()
                dialog = desktop.locator("form.dialog")
                assert "Sandbox · 111" in dialog.locator(".desk .target").inner_text()
                assert dialog.locator(".orderrow").count() == 1
                assert dialog.locator(".controls button.danger").count() == 1
                nodes.pop(1)
                store.audit("board-test-drop")
                dialog.get_by_text("Узел больше не активен.", exact=False).wait_for()
                assert not dialog.locator(".controls").count()
                dialog.locator(".x").click()
                desktop.locator("nav button").nth(4).click()
                desktop.locator(".selection-lost").wait_for()
                assert not desktop.locator(".desk .focus").count()
                desktop.locator(".selection-lost button").click()
                assert "Sandbox · 222" in target.inner_text()
                accounts.select_option('["paper-test","222"]')
                # The modal uses the node's connection, not the global portfolio selector.
                node = nodes[0]
                node.update(
                    phase="paused",
                    startup="scheduled",
                    start_at=int(time.time()) + 600,
                    remaining_ms=600000,
                )
                node["feed"]["state"] = "scheduled"
                store.audit("board-scheduled")
                schedule = desktop.locator(".feed-strip .schedule")
                schedule.wait_for()
                assert (
                    "До старта" in schedule.inner_text()
                    and "МСК" in schedule.inner_text()
                )
                desktop.set_viewport_size(dict(width=390, height=844))
                desktop.get_by_title("English", exact=True).click()
                assert "Until start" in schedule.inner_text()
                assert desktop.evaluate(
                    "document.documentElement.scrollWidth <= innerWidth"
                )
                desktop.set_viewport_size(dict(width=1420, height=870))
                desktop.get_by_title("Русский", exact=True).click()
                desktop.locator(".feed-strip button").first.click()
                dlg = desktop.locator("form.dialog")
                assert not dlg.get_by_text("Продолжить", exact=True).count()
                dlg.get_by_label("Закрыть окно").click()
                node.update(phase="paused", startup="checking", remaining_ms=0)
                node["feed"]["state"] = "fresh"
                store.audit("board-starting")
                desktop.get_by_text(
                    "Идёт стартовая сверка", exact=True
                ).first.wait_for()
                assert desktop.locator(".node-entry button").nth(1).is_disabled()
                desktop.locator(".feed-strip button").first.click()
                dlg = desktop.locator("form.dialog")
                assert not dlg.get_by_text("Продолжить", exact=True).count()
                dlg.get_by_label("Закрыть окно").click()
                node.update(startup="position", prior_units="10")
                node.update(
                    phase="paused",
                    recovery=True,
                    recovery_state="a" * 64,
                    connection="paper-test",
                    cash="90",
                    cash_locked="10",
                    cash_total="100",
                )
                store.audit("board-recovery")
                desktop.locator(".feed-strip .startup").filter(
                    has_text="Позиция при запуске"
                ).first.wait_for()
                desktop.locator(".feed-strip button").first.click()
                dlg = desktop.locator("form.dialog")
                allow = False

                def simulate_comparison(route):
                    res = route.fetch()
                    data = res.json()
                    comp = data["comparison"]
                    comp.update(
                        run=node["id"],
                        phase="paused",
                        updated=int(time.time()),
                        units="40",
                        held="40",
                        position="same",
                    )
                    if allow:
                        comp["wallet"]["result"] = "same"
                        for row in comp["wallet"]["rows"]:
                            row.update(result="same", broker=row["local"])
                        comp.update(
                            recovery_state=node["recovery_state"],
                            rows=[comp["rows"][0]],
                        )
                        comp["rows"][0].update(
                            result="same",
                            differences=[],
                            missing=[],
                            client=node["order_log"][0]["id"],
                        )
                    route.fulfill(response=res, json=data)

                portfolio_pattern = "**/api/v1/portfolio?**"
                desktop.route(portfolio_pattern, simulate_comparison)
                dlg.get_by_text("Продолжить", exact=True).click()
                dlg.locator(".reconciliation").wait_for()
                assert dlg.locator(".primary").is_disabled()
                assert not dlg.locator("input[type=checkbox]").count()
                desktop.set_viewport_size(dict(width=390, height=844))
                dlg.locator(".wallet").screenshot(
                    path="/tmp/wallet-mobile.png",
                    style=".toast,.dock{visibility:hidden!important}",
                )
                allow = True
                dlg.get_by_label("Обновить заявки").click()
                dlg.locator("input[type=checkbox]").check()
                assert dlg.locator(".primary").is_enabled()
                desktop.set_viewport_size(dict(width=390, height=844))
                assert dlg.evaluate("e=> e.scrollWidth<=e.clientWidth")
                node["recovery_state"] = "b" * 64
                store.audit("board-recovery-changed")
                dlg.locator("input[type=checkbox]").wait_for(state="detached")
                assert dlg.locator(".primary").is_disabled()
                dlg.get_by_label("Закрыть окно").click()
                desktop.set_viewport_size(dict(width=1420, height=870))
                desktop.unroute(portfolio_pattern, simulate_comparison)
                desktop.locator("nav button").nth(7).click()
                obs = desktop.locator(".observation")
                obs.get_by_text("Показать замеры").click()
                obs.get_by_text("RSS узла · MiB").first.wait_for()
                assert obs.locator(".group").count() == 2
                assert "1 / 121" in obs.inner_text()
                obs.screenshot(
                    path="/tmp/observation.png",
                    style=".toast,.dock{visibility:hidden!important}",
                )
                active = desktop.locator(".active-limits")
                assert active.locator(".changed").count() == 3
                desktop.set_viewport_size(dict(width=390, height=844))
                desktop.get_by_title("English", exact=True).click()
                assert "Next launch" in active.inner_text()
                assert "Node RSS" in obs.inner_text()
                obs.screenshot(
                    path="/tmp/observation-mobile.png",
                    style=".toast,.dock{visibility:hidden!important}",
                )
                assert desktop.evaluate(
                    "document.documentElement.scrollWidth <= innerWidth"
                )
                active.screenshot(
                    path="/tmp/limits-en.png",
                    style=".toast,.dock{visibility:hidden!important}",
                )
                desktop.get_by_title("Русский", exact=True).click()
                active.screenshot(
                    path="/tmp/limits.png",
                    style=".toast,.dock{visibility:hidden!important}",
                )
                desktop.set_viewport_size(dict(width=1420, height=870))
                desktop.get_by_label("Макс. заявка, шт.").fill("101")
                save = desktop.get_by_text("Сохранить лимиты", exact=True)
                assert save.is_disabled()
                desktop.get_by_label("Макс. заявка, шт.").fill("9")
                save.click()
                assert review.locator(".changed").count() == 1
                displayed["order"] = 11
                store.audit("board-limit-conflict")
                review.get_by_text("Лимиты изменились", exact=False).wait_for()
                assert review.locator(".primary").is_disabled()
                review.get_by_label("Закрыть окно").click()
                desktop.get_by_text("Загрузить сохранённые лимиты").click()
                assert desktop.get_by_label("Макс. заявка, шт.").input_value() == "11"
                desktop.unroute(pattern, with_nodes)
                store.audit("board-test-end")
                rows.first.wait_for(state="detached")
                desktop.locator("nav button").nth(9).click()
                desktop.locator(".title .primary").click()
                desktop.get_by_label("API-токен").fill("dummy-draft")
                desktop.get_by_label("Адаптер", exact=True).select_option("moex")
                assert not desktop.get_by_label("API-токен").count()
                desktop.get_by_label("Адаптер", exact=True).select_option("tbank")
                assert desktop.get_by_label("API-токен").input_value() == ""
                desktop.get_by_label("API-токен").fill("dummy-draft")
                phone.get_by_text("English", exact=True).click()
                login(phone, recovery[0])
                phone.get_by_text("Compare with broker", exact=True).click()
                phone.locator(".reconciliation").get_by_text(
                    "Broker only", exact=True
                ).wait_for(timeout=6000)
                phone.locator(".reconciliation").screenshot(
                    path="/tmp/comparison-en.png",
                    style=".dock{visibility:hidden!important}",
                )
                phone.get_by_label("Menu", exact=True).click()
                phone.locator("nav button").nth(10).click()
                backup = phone.locator(".backup")
                backup.get_by_text("Prepare backup").click()
                backup.get_by_label("Current password").fill(password)
                phrase = secrets.token_urlsafe(27)
                backup.get_by_label("Backup password (16 characters minimum)").fill(
                    phrase
                )
                backup.get_by_label("Repeat backup password").fill(phrase)
                while (
                    time.time() // 30 <= store.get("last", 0) or time.time() % 30 > 28
                ):
                    time.sleep(0.2)
                backup.get_by_label("TOTP").fill(totp.now())
                assert backup.locator("form").evaluate("f=>f.checkValidity()")
                backup.locator("button.primary").click()
                backup.locator("a, [role=alert]").first.wait_for(timeout=20000)
                assert not backup.locator("[role=alert]").count(), backup.inner_text()
                backup.locator("a").wait_for()
                assert not backup.locator("input").count()
                with phone.expect_download() as download:
                    backup.locator("a").click()
                from deck import archive

                restored = Path(home) / "restored"
                archive.restore(download.value.path(), restored, phrase)
                assert (restored / "deck.db").is_file() and not api.backup_job
                print("PASS mobile encrypted download and restore", flush=True)
                phone.get_by_label("Menu", exact=True).click()
                phone.locator("nav button").nth(9).click()
                phone.get_by_text("Set up PostgreSQL", exact=True).click()
                cache = phone.locator(".cache")
                cache.locator("input[type=password]").fill("temporary-test-only")
                cache.locator("input[type=checkbox]").check()
                assert cache.locator("button.primary").is_disabled()
                phone.locator("main select").select_option("111")
                phone.get_by_text("Set up PostgreSQL", exact=True).click()
                assert cache.locator("input[type=password]").input_value() == ""
                cache.get_by_label("Database name").fill("deck_test")
                cache.get_by_label("Database user").fill("deck_user")
                cache.locator("input[type=password]").fill("temporary-test-only")
                cache.locator("input[type=checkbox]").check()
                cache.get_by_label("Account number").fill("111")
                cache.screenshot(
                    path="/tmp/cache-en.png", style=".dock{visibility:hidden!important}"
                )
                while (
                    time.time() // 30 <= store.get("last", 0) or time.time() % 30 > 28
                ):
                    time.sleep(0.25)
                cache.locator("input[autocomplete=one-time-code]").fill(totp.now())
                assert cache.locator("form").evaluate("f=>f.checkValidity()")
                cache.locator("button.primary").click()
                cache.get_by_text("Update database password", exact=True).wait_for()
                assert not cache.locator("input[type=password]").count()
                assert "temporary-test-only" not in str(store.get("cache:Sandbox:111"))
                desktop.locator(".auth form").wait_for()
                assert desktop.context.request.get(url + "/api/v1/state").status == 401
                assert not desktop.locator(".dialog").count()
                assert phone.evaluate(
                    "document.documentElement.scrollWidth <= innerWidth"
                )
                login(desktop, recovery[0], False)
                login(desktop, recovery[1])
                assert not desktop.locator(".dialog").count()
                phone.locator(".auth form").wait_for()
                second = desktop.context.new_page()
                second.goto(url)
                second.locator("header").wait_for()
                desktop.context.set_offline(True)
                desktop.get_by_title("Выход", exact=True).click()
                for tab in (desktop, second):
                    tab.get_by_role("alert").wait_for()
                    assert not tab.locator("header").count()
                desktop.context.set_offline(False)
                desktop.locator("[autocomplete=current-password]").wait_for()
                assert desktop.context.request.get(url + "/api/v1/state").status == 401
                assert not api.sessions
                print(
                    "PASS HTTPS, TOTP, recovery, takeover, draft disposal and offline multi-tab logout"
                )
                api.SESSION_SECONDS = 3
                login(phone, recovery[2])
                phone.context.set_offline(True)
                phone.locator(".auth form").wait_for()
                assert not phone.locator("header").count()
                phone.context.set_offline(False)
                assert phone.context.request.get(url + "/api/v1/state").status == 401
                login(phone, recovery[3])
                phone.get_by_title("Sign out", exact=True).click()
                phone.locator("[autocomplete=current-password]").wait_for()
                assert not api.sessions
                assert not errors, errors
                print("PASS offline expiry and explicit mobile logout")
                api.SESSION_SECONDS = 60
                login(phone, recovery[4])
                phone.get_by_label("Menu", exact=True).click()
                phone.locator("nav button").nth(10).click()
                phone.get_by_text("Update password and 2FA").click()
                phone.get_by_label("Current password").fill(password)
                phone.locator(".owner .primary").click()
                phone.locator(".pairing img").wait_for()
                assert phone.locator(".pairing img").evaluate("img=>img.naturalWidth>0")
                assert phone.evaluate(
                    "document.documentElement.scrollWidth <= innerWidth"
                )
                new_seed = phone.locator(".pairing code").first.inner_text()
                next_code = phone.locator(".codes code").first.inner_text()
                phone.get_by_label("I saved the new codes").check()
                phone.get_by_label("Previous TOTP or recovery code").fill(recovery[5])
                if time.time() % 30 > 28:
                    time.sleep(2)
                phone.get_by_label("New authenticator code").fill(
                    pyotp.TOTP(new_seed).now()
                )
                phone.locator(".owner .primary").click()
                phone.locator(".auth form").wait_for()
                login(phone, recovery[6], False)
                login(phone, next_code)
                assert not errors, errors
                print("PASS phone QR, 2FA replacement and recovery code rollover")
                browser.close()
        finally:
            if proc.poll() is None:
                proc.terminate()
            proc.wait(5)
            proc.stdin.close()
            server.should_exit = True
            thread.join(10)
            for child in list(api.rt.processes.values()):
                if child.poll() is None:
                    child.terminate()
                    child.wait(10)
            store.db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--alerts-only", action="store_true")
    main(parser.parse_args().alerts_only)
