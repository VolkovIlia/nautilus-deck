import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
import urllib.request
import uuid
from contextlib import contextmanager
from pathlib import Path

from playwright.sync_api import sync_playwright


@contextmanager
def demo():
    with tempfile.TemporaryDirectory() as home:
        server = subprocess.Popen(
            ["./deploy/start.sh", "demo"], env={**os.environ, "DECK_HOME": home}
        )
        try:
            for attempt in range(50):
                if server.poll() is not None:
                    raise RuntimeError("Free port 8787 first")
                try:
                    with urllib.request.urlopen(
                        "http://127.0.0.1:8787/api/v1/state", timeout=1
                    ) as r:
                        if r.status == 200:
                            break
                except OSError:
                    time.sleep(0.1)
            yield
        finally:
            server.terminate()
            server.wait(10)


def mobile_dialog(browser):
    phone = browser.new_page(
        viewport=dict(width=400, height=750),
        has_touch=True,
        is_mobile=True,
        device_scale_factor=2.7,
    )
    phone.set_default_timeout(6000)
    phone.goto("http://127.0.0.1:8787")
    row = phone.locator(".bots .botrow").first
    row.wait_for()
    row.evaluate("el=>el.scrollIntoView({block:'center'})")
    y = phone.evaluate("scrollY")
    assert y > 0
    row.tap()
    dialog = phone.locator("form.dialog")
    dialog.locator("h2").wait_for()
    assert dialog.locator("select").first.input_value() == "0"

    def fits():
        phone.wait_for_function("""() => {
            const d=document.querySelector('form.dialog'), v=visualViewport, box=d.getBoundingClientRect()
            return Math.abs(box.y-v.offsetTop)<1 && Math.abs(box.height-v.height)<1 && d.scrollWidth<=d.clientWidth+1
        }""")

    fits()
    assert dialog.evaluate("d=>d.scrollTop===0")
    phone.wait_for_timeout(350)
    phone.screenshot(path="/tmp/mobile-launch.png", scale="css")
    phone.evaluate("""() => {
      Object.defineProperties(visualViewport,{height:{configurable:true,value:390},offsetTop:{configurable:true,value:22}})
      visualViewport.dispatchEvent(new Event('resize'))
    }""")
    fits()
    assert dialog.evaluate("d=>{d.scrollTop=d.scrollHeight;return d.scrollTop>0}")
    close = dialog.locator(".x")
    assert close.bounding_box()["y"] < 80
    close.tap()
    assert abs(phone.evaluate("scrollY") - y) < 2
    assert phone.evaluate("!document.documentElement.classList.contains('dialog-open')")
    phone.close()


with demo(), sync_playwright() as p:
    b = p.chromium.launch(args=["--no-sandbox"])
    stale = b.new_page(viewport=dict(width=390, height=844))
    stale.set_default_timeout(8000)
    stale.goto("http://127.0.0.1:8787")
    stale.locator(".bots .botrow").first.click()
    stale.locator("form.dialog").wait_for()
    commands = []
    stale.on(
        "request",
        lambda r: commands.append(r.url) if r.url.endswith("/command") else None,
    )

    def incompatible(route):
        response = route.fetch()
        assert (
            route.request.headers["x-deck-protocol"]
            == response.headers["x-deck-protocol"]
        )
        route.fulfill(
            response=response, headers={**response.headers, "x-deck-protocol": "future"}
        )

    stale.route("**/api/v1/state?**", incompatible, times=1)
    stale.evaluate("window.dispatchEvent(new Event('online'))")
    stale.get_by_text("Обновите страницу", exact=True).wait_for()
    assert not stale.locator("form.dialog").count() and not commands
    stale.screenshot(path="/tmp/deck-outdated.png")
    stale.get_by_text("Обновить страницу", exact=True).click()
    stale.locator(".bots .botrow").first.wait_for()
    assert not commands and not stale.locator("form.dialog").count()
    stale.close()
    print("PASS incompatible server update closes draft without replay")
    mobile_dialog(b)
    page = b.new_page(viewport=dict(width=1420, height=980))
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on(
        "console", lambda msg: print(msg.text[:240]) if msg.type == "error" else None
    )
    page.add_init_script("""
        window.opens=0
        window.WebSocket=class extends WebSocket {
          constructor(...args) {
            super(...args)
            window.opens++
            this.addEventListener("message",e=>{ if(window.silent) e.stopImmediatePropagation() })
          }
        }
        const original=window.fetch
        window.fetch=(url,options)=>{
          if(window.freeze && String(url).startsWith("/api/v1/state?")){
            return new Promise((resolve,reject)=>options.signal.addEventListener("abort",()=>{
              window.aborted=true
              reject(options.signal.reason)
            },{once:true}))
          }
          return original(url,options)
        }
    """)
    page.goto("http://127.0.0.1:8787")
    page.wait_for_timeout(900)
    print(page.locator("body").inner_text()[:250])
    page.screenshot(path="/tmp/deck.png")
    page.set_viewport_size(dict(width=390, height=844))
    page.wait_for_timeout(300)
    page.screenshot(path="/tmp/mobile.png")
    page.set_default_timeout(6000)
    assert page.locator(".desk .orderrow").count() == 5
    page.get_by_title("English", exact=True).click()
    assert page.locator("html").get_attribute("lang") == "en"
    assert page.locator(".desk .status").first.inner_text() == "Partially filled"
    assert "315.40" in page.locator(".desk").inner_text()
    assert "315.82 ₽" in page.locator(".pulse").inner_text()
    assert "40 of 100 shares" in page.locator(".desk").inner_text()
    details = page.locator(".desk .executions")
    details.locator("summary").click()
    assert details.locator("article").count() == 2
    assert "-12,622.31 ₽" in details.inner_text() and "6.31 ₽" in details.inner_text()
    assert "DEMO-101" in details.inner_text() and "DEMO-102" in details.inner_text()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.get_by_title("Русский", exact=True).click()
    assert "-12\u00a0622,31 ₽" in details.inner_text()
    page.locator(".focus").screenshot(
        path="/tmp/fees-mobile.png", style=".dock{visibility:hidden!important}"
    )
    page.get_by_title("English", exact=True).click()
    page.reload()
    page.get_by_text("New run", exact=True).wait_for()
    for i in range(11):
        page.get_by_label("Menu", exact=True).click()
        page.locator("nav button").nth(i).click()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), i
    manifest = Path(".engine/SHA256SUMS")
    build_id = (
        hashlib.sha256(manifest.read_bytes()).hexdigest() if manifest.exists() else None
    )
    if build_id:
        page.locator(".build summary").click()
        assert build_id in page.locator(".build").inner_text()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.locator(".build").screenshot(
            path="/tmp/deck-engine-en.png", style=".dock{visibility:hidden!important}"
        )
    page.get_by_label("Menu", exact=True).click()
    page.locator("nav button").first.click()
    page.get_by_title("Русский", exact=True).click()
    page.get_by_text("Активные 3", exact=True).first.click()
    assert page.locator(".desk .orderrow").count() == 3
    page.locator(".desk .orderrow").nth(1).click()
    assert page.locator(".ticker").inner_text() == "GAZP"
    page.get_by_text("Новый запуск", exact=True).click()
    page.get_by_text("Запустить", exact=True).click()
    page.locator(".entry").first.wait_for()
    page.set_viewport_size(dict(width=400, height=750))
    page.locator(".entry").first.click()
    page.get_by_text("Sharpe", exact=False).first.wait_for()
    page.locator(".dialog canvas").first.wait_for()
    page.wait_for_function(
        """() => {
            const dialog = document.querySelector('form.dialog')
            return dialog.clientHeight === innerHeight &&
                dialog.getBoundingClientRect().top === 0 && dialog.scrollTop === 0
        }"""
    )
    page.screenshot(
        path="/tmp/mobile-report.png", style=".toast{visibility:hidden!important}"
    )
    if build_id:
        page.locator(".dialog .build summary").click()
        assert build_id in page.locator(".dialog .build").inner_text()
        page.locator(".dialog .build summary").click()
    page.get_by_text("Сделки", exact=True).click()
    page.get_by_text("Покупка 820 288,55 118,31 RUB", exact=False).first.wait_for()
    assert "-1393,37 RUB" in page.locator(".dialog .stats").inner_text()
    print(page.locator(".dialog").inner_text()[:350])
    page.get_by_text("Решения", exact=True).click()
    replay = page.locator(".replay")
    replay.locator("select").select_option("skip")
    replay.locator("h3").wait_for()
    assert not replay.locator("code").count() or "отмену" in replay.inner_text()
    page.set_viewport_size(dict(width=390, height=844))
    assert replay.evaluate("el=>el.scrollWidth<=el.clientWidth+1")
    replay.screenshot(
        path="/tmp/replay-mobile.png", style=".toast{visibility:hidden!important}"
    )
    replay.locator("select").select_option("orders")
    assert replay.locator("input").get_attribute("max") == "9"
    replay.locator("code").wait_for()
    replay.get_by_label("Назад", exact=True).click()
    assert replay.locator("input").input_value() == "8"
    replay.screenshot(
        path="/tmp/replay-ru.png", style=".toast{visibility:hidden!important}"
    )
    page.get_by_title("English", exact=True).evaluate("el=>el.click()")
    replay.get_by_text("Robot submitted an order", exact=True).wait_for()
    assert not re.search("[а-яё]", replay.inner_text(), re.I)
    replay.screenshot(
        path="/tmp/replay-en.png", style=".toast{visibility:hidden!important}"
    )
    page.get_by_title("Русский", exact=True).evaluate("el=>el.click()")
    client_id = replay.locator("article code").inner_text()
    replay.get_by_text("Показать заявку", exact=True).click()
    assert replay.locator(".desk .id").inner_text().strip() == client_id
    assert replay.locator(".orderrow").count() == 1
    assert replay.evaluate("el=>el.scrollWidth<=el.clientWidth+1")
    replay.get_by_text("Скрыть заявку", exact=True).click()
    page.set_viewport_size(dict(width=1420, height=980))
    replay.locator("select").select_option("events")
    latest = replay.locator("pre").inner_text()
    replay.get_by_text("Раньше", exact=True).click()
    replay.get_by_text("Страница 2", exact=True).wait_for()
    assert replay.locator("pre").inner_text() != latest
    replay.get_by_text("Позже", exact=True).click()
    replay.get_by_text("Страница 1", exact=True).wait_for()
    assert replay.locator("pre").inner_text() == latest
    page.locator("pre").wait_for()
    page.get_by_text("Заявки · 10", exact=True).click()
    page.locator(".historical .orderrow").first.wait_for()
    assert page.locator(".historical .orderrow").count() == 10
    assert (
        page.locator(".historical .orderrow").filter(has_text="Отменена").count() == 2
    )
    assert (
        page.locator(".historical .orderrow").filter(has_text="Исполнена").count() == 8
    )
    page.set_viewport_size(dict(width=1420, height=980))
    page.wait_for_timeout(300)
    page.locator(".historical").screenshot(path="/tmp/orders.png")
    page.set_viewport_size(dict(width=390, height=844))
    dialog = page.locator("form.dialog")
    page.wait_for_function(
        "() => document.querySelector('form.dialog').clientHeight === innerHeight"
    )
    dialog.evaluate("el=>el.scrollTop=el.scrollHeight")
    dialog.get_by_text("Создать из этой версии", exact=True).click()
    dialog.get_by_text("Параметры стратегии", exact=True).wait_for()
    page.wait_for_function(
        "() => document.querySelector('form.dialog').scrollTop === 0"
    )
    assert dialog.evaluate(
        "el=>el.getBoundingClientRect().top===0 && el.clientHeight===innerHeight"
    )
    page.screenshot(
        path="/tmp/mobile-strategy.png", style=".toast{visibility:hidden!important}"
    )
    page.keyboard.press("Escape")
    for i in range(11):
        page.get_by_label("Меню", exact=True).click()
        page.locator("nav button").nth(i).click()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), i
    page.get_by_label("Меню", exact=True).click()
    page.locator("nav button").nth(2).click()
    page.get_by_text("Стратегия", exact=True).click()
    page.get_by_label("Название").fill("EMA 5/20")
    page.get_by_label("Быстрый период").fill("5")
    page.get_by_label("Медленный период").fill("20")
    page.get_by_text("Сохранить", exact=True).click()
    page.get_by_text("EMA 5/20", exact=True).first.wait_for()
    page.get_by_text("Стратегия", exact=True).click()
    page.get_by_label("Название").fill("Example")
    page.get_by_label("Быстрый период").fill("2")
    page.get_by_label("Медленный период").fill("4")
    page.get_by_label("Отступ цены, тиков").fill("2")
    page.get_by_text("Сохранить", exact=True).click()
    page.get_by_text("Example", exact=True).first.wait_for()
    page.get_by_label("Меню", exact=True).click()
    page.locator("nav button").nth(5).click()
    page.locator(".pin-test").first.click()
    panel = page.locator(".compare")
    panel.locator(".run").wait_for()
    page.get_by_text("Новый запуск", exact=True).click()
    page.get_by_label("Движок").select_option("standard")
    page.get_by_text("Запустить", exact=True).click()
    failed = (
        page.locator(".test-row").filter(has_text="Example").filter(has_text="Ошибка")
    )
    failed.first.wait_for(timeout=13000)
    assert not failed.locator(".pin-test").count()
    page.get_by_text("Новый запуск", exact=True).click()
    page.get_by_label("Движок").select_option("standard")
    page.get_by_label("Стратегия и инструмент").select_option(
        label="EMA 5/20 · SBER · v1"
    )
    page.get_by_text("Запустить", exact=True).click()
    page.locator(".test-row").filter(has_text="EMA 5/20").filter(
        has_text="RUB"
    ).locator(".pin-test").first.click(timeout=13000)
    panel.locator(".graph").wait_for()
    assert panel.locator("polyline").count() == 2
    assert "936,27 RUB" in panel.inner_text()
    assert "Входные свечи совпадают" in panel.inner_text()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    panel.locator("input").press("Home")
    assert "03.08.2026" in panel.locator(".graph header").inner_text()
    panel.locator("input").press("End")
    assert "28.08.2026" in panel.locator(".graph header").inner_text()
    panel.locator("input").blur()
    panel.screenshot(
        path="/tmp/lab-mobile.png", style=".dock,.toast{visibility:hidden!important}"
    )
    page.set_viewport_size(dict(width=1420, height=980))
    page.wait_for_timeout(300)
    panel.screenshot(path="/tmp/lab.png", style=".toast{visibility:hidden!important}")
    page.get_by_title("English", exact=True).click()
    assert (
        "936.27 RUB" in panel.inner_text() and "Input bars match" in panel.inner_text()
    )
    with page.expect_download() as downloaded:
        panel.get_by_text("JSON", exact=True).click()
    assert downloaded.value.suggested_filename == "backtests.json"
    page.get_by_title("Русский", exact=True).click()
    page.set_viewport_size(dict(width=390, height=844))
    page.get_by_text("Новый запуск", exact=True).click()
    page.get_by_label("Движок").select_option("standard")
    page.get_by_label("Площадка").select_option("XNAS")
    page.get_by_text("Запустить", exact=True).click()
    page.locator(".entry").filter(has_text="XNAS").filter(
        has_text="USD"
    ).first.wait_for(timeout=10000)
    page.locator(".test-row").filter(has_text="XNAS").locator(".pin-test").first.click()
    panel.locator(".warning").first.wait_for()
    assert not panel.locator(".graph").count()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    panel.get_by_label("Убрать C").click()
    panel.locator(".graph").wait_for()
    page.get_by_label("Меню", exact=True).click()
    page.locator("nav button").nth(4).click()
    page.get_by_text("Запустить тренажёр", exact=True).click()
    page.get_by_text("Запустить", exact=True).click()
    try:
        page.locator(".training").get_by_text("Пауза", exact=True).wait_for(
            timeout=10000
        )
        page.locator(".desk .orderrow").filter(has_text="Example").first.wait_for(
            timeout=15000
        )
        page.locator('.training .feed[data-state="fresh"]').wait_for()
        page.locator(".training .evaluation").wait_for(timeout=5000)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.locator(".dock button").nth(2).click()
        highlight = page.locator(".cards .robot-orders")
        highlight.wait_for()
        assert (
            "Исполнено" in highlight.inner_text() and "Робот" in highlight.inner_text()
        )
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.locator(".cards .panel").filter(
            has=page.locator(".robot-orders")
        ).first.screenshot(
            path="/tmp/robot-highlight.png",
            style=".toast,.dock{visibility:hidden!important}",
        )
        page.locator(".cards .panel").filter(
            has=page.locator(".robot-orders")
        ).get_by_text("Заявки стратегии", exact=True).click()
        scoped = page.locator(".order-archive")
        scoped.locator(".focus").filter(has_text="Example").wait_for()
        assert scoped.get_by_label("Источник", exact=True).input_value() == "robot"
        assert "Все версии" in scoped.inner_text()
        scoped.locator(".filter summary").click()
        scoped.get_by_label("Версия стратегии", exact=True).fill("1")
        scoped.get_by_text("Найти", exact=True).click()
        scoped.locator(".focus").filter(has_text="v1").wait_for()
        scoped.locator(".filter summary").click()
        page.locator(".dialog").evaluate("d=>d.scrollTop=0")
        assert scoped.evaluate("e=>e.scrollWidth<=e.clientWidth")
        page.screenshot(
            path="/tmp/strategy-orders.png", style=".toast{visibility:hidden!important}"
        )
        page.locator(".dialog .x").click()
        highlight.click()
        view = page.locator(".dialog")
        view.locator(".desk .id").first.wait_for()
        assert "Example" in view.locator(".focus").inner_text()
        assert view.evaluate(
            "d=>d.clientHeight===innerHeight && d.scrollWidth<=d.clientWidth"
        )
        page.screenshot(
            path="/tmp/robot-inspect.png", style=".toast{visibility:hidden!important}"
        )
        view.locator(".x").click()
        page.locator(".dock button").first.click()
        page.locator(".bots .robot-orders").wait_for()
        page.get_by_label("Меню", exact=True).click()
        page.locator("nav button").nth(4).click()
        print(page.locator(".desk").inner_text()[:450])
        page.set_viewport_size(dict(width=1420, height=980))
        page.wait_for_timeout(300)
        page.screenshot(path="/tmp/training.png")

        # The client must discard a patch from a different base and ask for all sections.
        def missing_base(route):
            response = route.fetch()
            snapshot = response.json()
            assert route.request.headers.get("x-deck-state")
            snapshot.pop("audit", None)
            snapshot["_versions"] = "0" * 32 + snapshot["_versions"][32:]
            route.fulfill(response=response, json=snapshot)

        page.route("**/api/v1/state?**", missing_base, times=1)
        with page.expect_response(
            lambda r: (
                "/api/v1/state?" in r.url and "x-deck-state" not in r.request.headers
            ),
            timeout=10000,
        ) as renewed:
            page.locator(".training .evaluation").wait_for()
        assert "audit" in renewed.value.json()
        page.locator(".desk .orderrow").filter(has_text="Example").first.wait_for()

        # Simulate eviction from the 100 recent orders. The archive and replay
        # are served by the real training worker and API.
        def evicted(route):
            response = route.fetch(headers={"x-deck-state": ""})
            snapshot = response.json()
            for row in snapshot["runs"]:
                if row["mode"] == "Training":
                    row.pop("order_log", None)
            route.fulfill(response=response, json=snapshot)

        page.route("**/api/v1/state?**", evicted)
        try:
            page.locator(".training").get_by_text("Решения", exact=True).click()
            replay.locator("select").select_option("orders")
            archived_id = replay.locator("article code").inner_text()
            page.locator(".dialog").get_by_text("Заявки ·", exact=False).first.wait_for(
                state="hidden"
            )
            with page.expect_response("**/api/v1/order-archive?**") as response:
                replay.get_by_text("Показать заявку", exact=True).click()
            assert response.value.ok and "client_id=" in response.value.url
            assert replay.locator(".desk .id").inner_text().strip() == archived_id
            assert not replay.locator(".desk button.danger").count()
            page.keyboard.press("Escape")
        finally:
            page.unroute_all(behavior="wait")
        lost = []

        def drop(route):
            lost.append(route.request.post_data_json["id"])
            assert route.fetch().ok
            route.abort()

        page.route("**/api/v1/command", drop, times=1)
        page.locator(".training").get_by_text("Пауза", exact=True).click()
        page.get_by_text("Подтвердить", exact=True).click()
        page.locator(".uncertain").wait_for()
        assert lost[0] in page.locator(".uncertain").inner_text()
        page.locator(".uncertain").get_by_text("Команды узлов").click()
        page.locator(".commands").get_by_text("Обработана узлом", exact=True).wait_for(
            timeout=9500
        )
        assert page.locator(".commands article").count() == 1
        assert page.locator(".commands input").input_value() == lost[0]
        page.locator("nav button").nth(4).click()

        def malformed(route):
            lost.append(route.request.post_data_json["id"])
            response = route.fetch()
            assert response.ok
            route.fulfill(response=response, json={})

        page.route("**/api/v1/command", malformed, times=1)
        page.locator(".training").get_by_text("Продолжить", exact=True).click()
        page.get_by_text("Подтвердить", exact=True).click()
        notices = page.locator(".uncertain")
        notices.nth(1).wait_for()
        assert page.evaluate("JSON.parse(sessionStorage['deck.unconfirmed'])") == lost
        replayed = []
        page.on(
            "request",
            lambda r: replayed.append(r.url) if r.url.endswith("/command") else None,
        )
        page.set_viewport_size(dict(width=360, height=740))
        page.reload()
        notices.nth(1).wait_for()
        assert notices.count() == 2 and lost[1] in notices.first.inner_text()
        assert notices.first.evaluate("el=>el.scrollWidth <= el.clientWidth")
        notices.first.get_by_text("Команды узлов").click()
        page.locator(".commands article").first.wait_for()
        assert page.locator(".commands input").input_value() == lost[1]
        notices.first.get_by_label("Закрыть").click()
        page.reload()
        notices.first.wait_for()
        assert notices.count() == 1 and lost[0] in notices.first.inner_text()
        notices.first.get_by_label("Закрыть").click()
        assert not page.evaluate("sessionStorage.getItem('deck.unconfirmed')")
        assert not replayed
        page.set_viewport_size(dict(width=1420, height=980))
        page.locator("nav button").nth(4).click()
        print(
            "PASS multiple lost command responses, mobile reload, no resubmission",
            flush=True,
        )
    except Exception:
        print(page.locator("body").inner_text()[-900:])
        raise
    finally:
        if page.locator(".training").get_by_text("Остановить узел", exact=True).count():
            page.locator(".training").get_by_text("Остановить узел", exact=True).click()
            page.get_by_text("Подтвердить", exact=True).click()
            page.get_by_text("Запустить тренажёр", exact=True).wait_for(timeout=10000)

    def send(op, **params):
        res = page.request.post(
            "http://127.0.0.1:8787/api/v1/command",
            headers={
                "Origin": "http://127.0.0.1:8787",
                "X-Deck-Protocol": json.loads(
                    (
                        Path(__file__).resolve().parents[1] / "deck/protocol.json"
                    ).read_text()
                )["version"],
            },
            data=dict(id=str(uuid.uuid4()), op=op, **params),
        )
        assert res.ok, res.text()
        return res.json()

    node = send("start", mode="Training", strategy="0", manual=True)["id"]

    def wait_node(predicate):
        for _ in range(80):
            state = page.request.get("http://127.0.0.1:8787/api/v1/state").json()
            r = next(r for r in state["runs"] if r["id"] == node)
            if predicate(r):
                return r
            time.sleep(0.15)
        raise TimeoutError(r["phase"])

    try:
        wait_node(lambda r: r.get("bid"))
        send("buy", run=node, qty=10, price="290.00")
        client = wait_node(lambda r: r.get("orders"))["orders"][0]["id"]
        page.locator(".desk .controls").get_by_text("Изменить цену", exact=True).click()
        modal = page.locator("form.dialog")
        modal.locator(".trade-preview").wait_for()
        assert "10 × 290,00 ₽" in modal.inner_text()
        send("replace", run=node, order=client, price="291.00")
        modal.get_by_text("Изменились позиция", exact=False).wait_for()
        assert modal.get_by_text("Подтвердить", exact=True).is_disabled()
        modal.locator(".x").click()
        wait_node(lambda r: r.get("orders") and float(r["orders"][0]["price"]) == 291)
        page.locator(".desk .controls").first.wait_for()

        def lag(route):
            response = route.fetch()
            state = response.json()
            for item in state["runs"]:
                if item["id"] == node:
                    item["feed"]["age_ms"] = 6100
                    item["receipt"] = dict(
                        id=str(uuid.uuid4()),
                        op="resume",
                        at=time.time(),
                        state="blocked",
                        reason="Timeout",
                    )
            route.fulfill(response=response, json=state)

        page.route("**/api/v1/state?**", lag)
        try:
            page.locator('.training .feed[data-state="stale"]').wait_for()
            page.get_by_text("Команда просрочена.", exact=False).first.wait_for()
            controls = page.locator(".desk .controls").first
            assert controls.get_by_text("Изменить цену", exact=True).is_disabled()
            assert controls.get_by_text("Отменить заявку", exact=True).is_enabled()
            assert page.locator(".desk .heading strong").first.inner_text() == "—"
            assert "Спрос" not in page.locator(".training .feed").inner_text()
            page.get_by_title("English", exact=True).click()
            page.locator(".training").get_by_text("Stale quote", exact=True).wait_for()
            page.get_by_text(
                "The command expired before processing", exact=False
            ).first.wait_for()
            page.get_by_title("Русский", exact=True).click()
        finally:
            page.unroute_all(behavior="wait")
        page.locator('.training .feed[data-state="fresh"]').wait_for()
        assert not page.locator(".training .evaluation").count()
        assert controls.get_by_text("Изменить цену", exact=True).is_enabled()
        # Keep receiving WebSocket events but hang a state response.
        controls.get_by_text("Изменить цену", exact=True).click()
        modal.locator(".trade-preview").wait_for()
        page.evaluate("window.freeze=true")
        warning = modal.locator(".connection-warning")
        warning.wait_for(timeout=13000)
        assert "Возраст снимка" in warning.inner_text()
        assert modal.get_by_text("Подтвердить", exact=True).is_disabled()
        page.wait_for_function("window.aborted", timeout=6000)
        page.evaluate("window.freeze=false")
        # A second request can already be in flight when the first one times out.
        warning.wait_for(state="hidden", timeout=14000)
        assert modal.get_by_text("Подтвердить", exact=True).is_enabled()
        modal.locator(".x").click()
        before = page.evaluate("window.silent=true;window.opens")
        warning = page.locator(".connection-warning")
        warning.get_by_text("WebSocket недоступен", exact=False).wait_for(timeout=19000)
        page.wait_for_function(
            "previous => window.opens > previous", arg=before, timeout=6000
        )
        assert page.locator(".node-entry").get_by_text("Купить").is_disabled()
        assert page.locator(".desk .heading strong").first.inner_text() == "—"
        page.set_viewport_size(dict(width=390, height=844))
        warning.screenshot(path="/tmp/connection-warning.png")
        page.locator(".training").get_by_text("Пауза", exact=True).click()
        modal.get_by_text("Подтвердить", exact=True).click()
        wait_node(lambda r: r["phase"] == "paused")
        resume = page.locator(".training").get_by_text("Продолжить", exact=True)
        resume.wait_for(timeout=7000)
        page.evaluate("window.silent=false")
        warning.wait_for(state="hidden", timeout=10000)
        resume.click()
        modal.get_by_text("Подтвердить", exact=True).click()
        wait_node(lambda r: r["phase"] == "running")
        page.locator(".training").get_by_text("Пауза", exact=True).wait_for()
        assert controls.get_by_text("Изменить цену", exact=True).is_enabled()
        page.set_viewport_size(dict(width=1420, height=980))
        send("cancel", run=node, order=client)
        wait_node(lambda r: not r.get("orders") and r["order_log"][0]["closed"])
    finally:
        send("stop", run=node)
        wait_node(lambda r: r["phase"] == "stopped")
    page.get_by_text("Архив заявок", exact=True).click()
    archive = page.locator(".order-archive")
    archive.locator(".orderrow").first.wait_for()
    search = archive.get_by_label("Поиск в архиве заявок")
    search.fill(client)
    search.press("Enter")
    archive.locator(".focus").filter(has_text=client).wait_for()
    assert archive.locator(".orderrow").count() == 1
    assert "Отменена" in archive.locator(".focus").inner_text()
    assert "291,00" in archive.locator(".focus").inner_text()
    archive.locator(".decision summary").click()
    assert "Ручное поручение" in archive.locator(".decision").inner_text()
    assert "290,00" in archive.locator(".decision").inner_text()
    assert "EMA" not in archive.locator(".decision").inner_text()
    archive.locator(".decision summary").click()
    assert not archive.locator(".controls").count()
    assert archive.locator(".plot svg").count() == 1
    page.set_viewport_size(dict(width=1420, height=1200))
    page.locator(".dialog").screenshot(
        path="/tmp/order-archive.png", style=".toast,.dock{visibility:hidden!important}"
    )
    archive.locator(".filter summary").click()
    archive.get_by_label("Тикер", exact=True).fill("sber")
    archive.get_by_label("Статус заявки").select_option("CANCELED")
    archive.get_by_label("Сторона", exact=True).select_option("BUY")
    archive.get_by_label("Создана с · МСК").fill("2020-01-01")
    archive.get_by_label("По дату · МСК").fill("2099-12-31")
    find = archive.get_by_text("Найти", exact=True)
    assert "дек" in archive.locator(".filter summary").inner_text()
    assert archive.get_by_text("JSON", exact=True).is_disabled()
    find.click()
    archive.locator(".focus").filter(has_text=client).wait_for()
    page.locator(".dialog").screenshot(
        path="/tmp/filters.png", style=".toast,.dock{visibility:hidden!important}"
    )
    archive.get_by_label("Есть исполнения").check()
    find.click()
    archive.get_by_text("В архиве нет подходящих снимков заявок.").wait_for()
    archive.get_by_text("Сбросить фильтры").click()
    archive.locator(".filter summary").click()
    archive.get_by_label("Источник", exact=True).select_option("robot")
    archive.get_by_text("В архиве нет подходящих снимков заявок.").wait_for()
    search.fill("")
    search.press("Enter")
    archive.locator(".orderrow").filter(has_text="Example").first.wait_for()
    page.set_viewport_size(dict(width=390, height=844))
    assert page.locator(".dialog").evaluate("e => e.scrollWidth <= e.clientWidth")
    archive.locator(".filter summary").click()
    archive.get_by_label("Есть исполнения").check()
    find.click()
    archive.locator(".orderrow").filter(has_text="Example").first.wait_for()
    assert page.locator(".dialog").evaluate("e => e.scrollWidth <= e.clientWidth")
    archive.locator(".filter summary").click()
    page.set_viewport_size(dict(width=390, height=2000))
    page.wait_for_function(
        "() => document.querySelector('.overlay').clientHeight === innerHeight"
    )
    assert page.locator(".dialog").evaluate("e => e.scrollHeight <= e.clientHeight")
    page.locator(".dialog").screenshot(
        path="/tmp/order-archive-mobile.png",
        style=".toast,.dock{visibility:hidden!important}",
    )
    page.keyboard.press("Escape")
    page.set_viewport_size(dict(width=1420, height=980))
    page.get_by_title("English", exact=True).click()
    page.get_by_text("Order archive", exact=True).click()
    archive.get_by_label("Search order archive").fill(node)
    archive.get_by_label("Search order archive").press("Enter")
    archive.locator(".focus").filter(has_text=client).wait_for()
    assert "Cancelled" in archive.locator(".focus").inner_text()
    archive.get_by_text("Order filters").click()
    archive.get_by_label("Order status").select_option("CANCELED")
    archive.get_by_text("Find", exact=True).click()
    archive.locator(".focus").filter(has_text=client).wait_for()
    page.keyboard.press("Escape")
    page.get_by_title("Русский", exact=True).click()
    page.locator("nav button").nth(8).click()
    panel = page.locator(".commands")
    panel.locator("input").fill(client)
    panel.locator("input").press("Enter")
    panel.locator("article").filter(has_text="Купить").wait_for()
    assert panel.locator("article").count() == 3
    assert panel.get_by_text("Обработана узлом", exact=True).count() == 3
    assert panel.get_by_text("Отменена", exact=False).count() == 3
    panel.locator(".command").first.click()
    assert client in panel.locator(".details").inner_text()
    panel.screenshot(
        path="/tmp/commands.png", style=".toast{visibility:hidden!important}"
    )
    page.set_viewport_size(dict(width=390, height=844))
    page.get_by_title("English", exact=True).click()
    panel.get_by_text("Order command history", exact=True).wait_for()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.get_by_title("Русский", exact=True).click()
    page.get_by_label("Меню", exact=True).click()
    page.locator("nav button").nth(5).click()
    page.get_by_text("Новый запуск", exact=True).click()
    page.get_by_label("Стратегия и инструмент").select_option(
        label="EMA Trend · SBER · v1"
    )
    page.get_by_label("Сравнить периоды и проверить на отложенных данных").check()
    page.get_by_text("Запустить", exact=True).click()
    row = (
        page.locator(".test-row")
        .filter(has_text="17.08.2026")
        .filter(has_text="RUB")
        .first
    )
    row.locator(".entry").click(timeout=15000)
    page.get_by_text("Сохранить параметры теста", exact=True).click()
    dialog = page.locator(".dialog")
    assert "8 / 32" in dialog.inner_text()
    periods = dialog.locator("strong.teal").inner_text()
    assert periods.replace(" ", "") in row.inner_text()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    dialog.screenshot(
        path="/tmp/promote.png", style=".toast,.dock{visibility:hidden!important}"
    )
    assert "0,0005" in dialog.inner_text()
    page.keyboard.press("Escape")
    page.get_by_title("English", exact=True).click()
    page.locator(".test-row").filter(has_text="17/08/2026").first.locator(
        ".entry"
    ).click()
    page.get_by_text("Save tested parameters", exact=True).click()
    assert "0.0005" in dialog.inner_text() and "17/08/2026" in dialog.inner_text()
    dialog.screenshot(
        path="/tmp/promote-en.png", style=".toast,.dock{visibility:hidden!important}"
    )
    page.keyboard.press("Escape")
    page.get_by_title("Русский", exact=True).click()
    row.locator(".entry").click()
    page.get_by_text("Сохранить параметры теста", exact=True).click()
    page.get_by_label("Название").fill("Tested")
    with page.expect_response("**/api/v1/command") as received:
        page.get_by_text("Сохранить", exact=True).click()
    saved = received.value.json()
    assert saved["tested"]["optimized"] and saved["tested"]["synthetic"], saved
    card = page.locator("section.panel").filter(has_text="Tested").first
    card.get_by_text("Запуск", exact=True).wait_for()
    assert (
        periods in card.inner_text() and saved["tested"]["run"][:8] in card.inner_text()
    )
    card.get_by_text("Запуск", exact=True).click()
    edited = send("strategy", config=dict(saved, name="Edited", allocation=50, ticks=3))
    dialog.get_by_text("Версия стратегии изменилась", exact=False).wait_for()
    assert dialog.get_by_text("Запустить", exact=True).is_disabled()
    page.keyboard.press("Escape")
    history_card = page.locator("section.panel").filter(has_text="Edited").first
    history_card.locator(".version-link").click()
    versions = dialog.locator(".versions")
    versions.locator(".diff").wait_for()
    assert dialog.evaluate(
        "e=> e.scrollWidth<=e.clientWidth && e.clientHeight===innerHeight"
    )
    assert saved["tested"]["run"][:8] in versions.inner_text()
    assert versions.locator(".diff .teal").count() >= 3
    assert dialog.locator(".primary").is_disabled()
    versions.get_by_role("checkbox").check()
    assert dialog.locator(".primary").is_enabled()
    dialog.evaluate("e=>e.scrollTop=0")
    page.screenshot(
        path="/tmp/versions-mobile.png", style=".toast{visibility:hidden!important}"
    )
    send("strategy", config=dict(edited, ticks=4))
    versions.get_by_text("Версия стратегии изменилась", exact=False).wait_for()
    assert dialog.locator(".primary").is_disabled()
    page.keyboard.press("Escape")
    page.get_by_title("English", exact=True).click()
    history_card.locator(".version-link").click()
    versions.get_by_text("v1", exact=True).click()
    versions.get_by_text("Version history", exact=True).wait_for()
    assert "Save settings from v1" in versions.inner_text()
    versions.get_by_role("checkbox").check()
    versions.get_by_text("v2", exact=True).click()
    assert not versions.get_by_role("checkbox").is_checked()
    versions.get_by_text("v1", exact=True).click()
    versions.get_by_role("checkbox").check()
    with page.expect_response("**/api/v1/command") as received:
        dialog.get_by_text("Restore as a new version", exact=True).click()
    restored = received.value.json()
    assert restored["version"] == 4 and restored["restored_from"] == 1
    assert (
        restored["tested"] == saved["tested"]
        and restored["allocation"] == saved["allocation"]
    )
    card.locator(".version-link").filter(has_text="v4").wait_for()
    page.get_by_title("Русский", exact=True).click()
    print("PASS strategy versions, stale tab and restoring tested settings")
    page.context.set_offline(True)
    page.goto(Path("docs/preview.html").resolve().as_uri())
    page.get_by_text("Бэктест · 10 заявок").click()
    assert page.locator(".orderrow").count() == 10
    why = page.locator(".decision")
    assert "Сигнал входа" in why.inner_text()
    why.locator("summary").click()
    assert "297,235835" in why.inner_text() and "EMA(8) > EMA(32)" in why.inner_text()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.locator(".focus").screenshot(path="/tmp/decision-mobile.png")
    page.locator(".orderrow").nth(4).click()
    assert "Выход по расписанию" in why.inner_text()
    assert not why.evaluate("e=>e.open")
    page.locator(".orderrow").nth(2).click()
    assert "Сигнал выхода" in why.inner_text()
    assert page.locator(".status").inner_text() == "Исполнена"
    page.locator(".executions summary").click()
    fills = page.locator(".executions")
    assert (
        "116,64 RUB" in fills.inner_text() and "233\u00a0163,36 ₽" in fills.inner_text()
    )
    assert "MOEX-1-8" in fills.inner_text()
    page.get_by_text("Демо · 5 заявок").click()
    assert page.locator(".orderrow").count() == 5
    assert page.locator(".order-level").count() == 3
    assert page.locator(".fill-marker").count() == 2
    assert page.locator(".reprice").count() == 1
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.locator(".pricechart").screenshot(path="/tmp/chart-mobile.png")
    page.locator(".level[title=D-1744]").click()
    assert "D-1744" in page.locator(".focus").inner_text()
    page.get_by_text("Только выбранная", exact=True).click()
    assert page.locator(".order-level").count() == 1
    assert page.locator(".reprice").count() == 1
    assert page.locator(".fill-marker").count() == 0
    page.get_by_text("Показать соседние", exact=True).click()
    page.locator(".level[title=D-1748]").click()
    assert "D-1748" in page.locator(".focus").inner_text()
    page.set_viewport_size(dict(width=1260, height=920))
    page.wait_for_timeout(300)
    page.locator(".overview").screenshot(path="/tmp/chart-ru.png")
    page.get_by_text("English", exact=True).click()
    page.set_viewport_size(dict(width=1260, height=920))
    page.wait_for_timeout(200)
    page.screenshot(path="/tmp/orders-en.png", full_page=True)
    page.get_by_text("Backtest · 10 orders").click()
    assert page.locator(".decision-marker").count() == 1
    page.get_by_text("▲ Decision bar", exact=True).click()
    assert why.evaluate("e=>e.open")
    assert "Entry signal" in why.inner_text() and "297.235835" in why.inner_text()
    page.locator(".overview").screenshot(path="/tmp/decision-en.png")
    assert page.locator(".orderrow").filter(has_text="Cancelled").count() == 2
    assert page.locator(".orderrow").filter(has_text="Filled").count() == 8
    broken = b.new_page(viewport=dict(width=390, height=844))
    broken.on("pageerror", lambda e: errors.append(str(e)))
    broken.set_default_timeout(6000)
    broken.route("**/PriceSeries-*.js", lambda route: route.abort())
    broken.goto("http://127.0.0.1:8787")
    broken.get_by_text("График не загрузился", exact=False).first.wait_for()
    assert broken.locator(".desk .orderrow").count() == 5
    broken.locator(".desk .orderrow").nth(1).click()
    assert broken.locator(".desk .focus").is_visible()
    broken.close()
    assert errors == [], errors
    b.close()
