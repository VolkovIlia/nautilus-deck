"""Exercise a clean standard-only Linux install without a broker or adjacent fork."""

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from playwright.sync_api import sync_playwright


def verify(page, packaged):
    url = "http://127.0.0.1:8787"
    page.set_default_timeout(15000)
    page.goto(url)
    initial = page.request.get(url + "/api/v1/state").json()
    assert initial["system"]["engines"] == ["standard"]
    assert not initial["live"]
    if packaged:
        notices = page.request.get(url + "/THIRD_PARTY.txt")
        assert notices.ok
        for library in (
            "svelte",
            "clsx",
            "@lucide/svelte",
            "fancy-canvas",
            "lightweight-charts",
            "vite",
        ):
            assert library in notices.text().splitlines()
    page.locator(".bots .botrow").first.click()
    dialog = page.locator("form.dialog")
    assert dialog.get_by_label("Движок").input_value() == "standard"
    dialog.get_by_text("Запустить", exact=True).click()
    page.locator(".entry").first.click()
    dialog.locator("canvas").first.wait_for()
    dialog.get_by_text("Заявки · 10", exact=True).click()
    dialog.locator(".desk .orderrow").first.wait_for()
    assert dialog.locator(".desk .orderrow").count() == 10
    print("PASS standard synthetic backtest and 10 orders", flush=True)
    dialog.locator(".x").click()
    page.get_by_label("Меню", exact=True).click()
    page.locator("nav button").nth(4).click()
    training = page.locator(".training")
    training.get_by_text("Запустить тренажёр", exact=True).click()
    dialog.get_by_text("Запустить", exact=True).click()
    try:
        waiting = page.locator(".desk .waiting")
        waiting.locator("progress").wait_for()
        waiting.locator("svg circle").nth(11).wait_for(timeout=25000)
        page.mouse.move(0, 0)
        waiting.screenshot(
            path="/tmp/deck-warmup.png",
            style=".dock,.toast{visibility:hidden!important}",
        )
        assert not waiting.locator(".order-level, .fill-marker").count()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.locator(".desk .orderrow").filter(has_text="EMA Trend").first.wait_for(
            timeout=90000
        )
        marker = page.locator(".desk .limit-marker").first
        marker.wait_for()
        assert marker.evaluate("""m => {
            const axis = m.ownerSVGElement.querySelector('.limit-price')
            return axis && m.getBoundingClientRect().right < axis.getBoundingClientRect().left
        }""")
        assert not waiting.count()
        page.locator(".desk .pricechart").first.screenshot(
            path="/tmp/deck-first-order.png",
            style=".dock,.toast{visibility:hidden!important}",
        )
        training.get_by_text("Пауза", exact=True).click()
        dialog.get_by_text("Подтвердить", exact=True).click()
        training.get_by_text("Продолжить", exact=True).wait_for()
        runs = page.request.get(url + "/api/v1/state").json()["runs"]
        node = next(r for r in runs if r["mode"] == "Training")
        assert node["phase"] == "paused" and node["engine"] == "standard"
        assert any(o["origin"] == "robot" for o in node["order_log"])
        print("PASS standard robot order and pause", flush=True)
    finally:
        if dialog.is_visible():
            dialog.locator(".x").click()
        stop = training.get_by_text("Остановить узел", exact=True)
        if stop.is_visible():
            stop.click()
            dialog.get_by_text("Подтвердить", exact=True).click()
            training.get_by_text("Запустить тренажёр", exact=True).wait_for()
            print("PASS stop via long Linux socket path", flush=True)


def check(root):
    assert not (root / ".engine").exists()
    assert (root / ".upstream/bin/python").is_file()
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        home = Path(tmp) / ("робот-" * 10)
        assert len(os.fsencode(home)) > 107
        env = dict(PATH=os.environ["PATH"], HOME=tmp, DECK_HOME=str(home), FORK=tmp)
        browser = pw.chromium.launch()
        server = subprocess.Popen(["./deploy/start.sh", "demo"], cwd=root, env=env)
        try:
            page = browser.new_page(
                viewport=dict(width=390, height=844), has_touch=True
            )
            for _ in range(100):
                if server.poll() is not None:
                    raise RuntimeError("Demo failed to start. Check port 8787.")
                if (home / "demo/deck.db").exists():
                    try:
                        response = page.request.get(
                            "http://127.0.0.1:8787/api/v1/state"
                        )
                    except Exception:
                        pass
                    else:
                        if response.ok:
                            break
                time.sleep(0.1)
            else:
                raise TimeoutError("Demo failed to start")
            verify(page, (root / "RELEASE").is_file())
        finally:
            browser.close()
            server.terminate()
            server.wait(15)


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
