"""Optional standalone notifier. Does not import the API, owner store or broker."""

import fcntl
import http.client
import os
import signal
import time
from urllib.parse import urlsplit

from . import alerts

LABELS = {
    "api": ("Нет сигнала от панели", "Panel heartbeat missing"),
    "disk": ("Проверьте свободное место", "Check disk space"),
    "failed": ("Сбой узла за последние 30 минут", "Node failure in past 30 minutes"),
    "stale": ("Узел не обновляется", "Node stopped updating"),
    "quotes": ("Нет актуальных котировок", "No fresh quotes"),
    "review": ("Требуется сверка", "Review required"),
    "journal": ("Ошибка записи журнала", "Journal write error"),
    "expired": ("Истёк дневной допуск", "Daily authorization expired"),
}


def message(codes, lang, missed=False, earlier=()):
    index = int(lang == "en")
    lines = ["Nautilus Deck"]
    if missed:
        lines.append(
            (
                "Ранее доставка не удалась. Проверьте события.",
                "Earlier delivery failed. Check events.",
            )[index]
        )
    if earlier:
        lines.append(("Ранее", "Earlier")[index])
        lines.extend(message(earlier, lang).splitlines()[1:])
        lines.append(("Сейчас", "Now")[index])
    for code in codes:
        mode, _, reason = code.rpartition(".")
        lines.append((mode + " · " if mode else "") + LABELS[reason][index])
    if not codes:
        lines.append(
            (
                "Служба на связи. Текущих предупреждений нет.",
                "Monitor online. No current warnings.",
            )[index]
        )
    return "\n".join(lines)


def transport(url, token):
    endpoint = urlsplit(url)
    if (
        endpoint.scheme != "https"
        or not endpoint.hostname
        or endpoint.username is not None
        or endpoint.fragment
        or not url.isascii()
        or not token.isascii()
        or any(ord(c) <= 32 for c in url + token)
    ):
        raise ValueError("Invalid endpoint")
    port = endpoint.port
    path = (endpoint.path or "/") + ("?" + endpoint.query if endpoint.query else "")
    headers = {"Content-Type": "text/plain; charset=utf-8"}
    if token:
        headers["Authorization"] = "Bearer " + token

    def send(text):
        conn = http.client.HTTPSConnection(endpoint.hostname, port, timeout=5)
        try:
            conn.request("POST", path, body=text.encode(), headers=headers)
            return 200 <= conn.getresponse().status < 300
        finally:
            conn.close()

    return send


class Monitor:
    def __init__(self, root, lang, send):
        self.root = root
        self.lang = lang
        self.send = send
        self.path = root / "watch.json"
        previous = alerts.read(self.path)
        self.sent = previous.get("sent", 0)
        self.delivered = alerts.codes_from(previous) if self.sent else None
        self.pending = previous.get("pending") is True
        self.earlier = set(alerts.codes_from({"codes": previous.get("earlier", [])}))
        self.retry = 0
        self.delay = 15
        self.waiting = {}
        self.started = alerts.clock()

    def send_test(self):
        if not (self.root / "test.json").exists():
            return
        with (self.root / "test.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return
            test = alerts.test_status(self.root)
            if not test or test["phase"] != "waiting":
                return
            key = test["key"]
            receipt = self.root / "test-result.json"
            # Persist the claim before HTTPS. Never replay a test after a crash.
            alerts.write(receipt, key=key, phase="sending")
            label = "Test notification" if self.lang == "en" else "Тестовое оповещение"
            try:
                ok = self.send(f"Nautilus Deck\n{label} · {key[:6]}")
            except (OSError, http.client.HTTPException):
                ok = False
            alerts.write(receipt, key=key, phase="accepted" if ok else "failed")

    def poll(self):
        now = alerts.clock()
        codes = alerts.current(self.root)
        if (
            codes == ["api"]
            and now - self.started < alerts.TTL
            and self.delivered is None
        ):
            return
        self.waiting = {
            c: self.waiting.get(c, now) for c in codes if c.endswith(".quotes")
        }
        ready = [
            c
            for c in codes
            if c not in self.waiting
            or now - self.waiting[c] >= 30
            or c in (self.delivered or [])
        ]
        if ready != self.delivered:
            self.earlier.update(set(ready) - set(self.delivered or []))
        if (
            ready != self.delivered or self.pending or self.earlier
        ) and now >= self.retry:
            try:
                ok = self.send(
                    message(
                        ready,
                        self.lang,
                        self.pending,
                        sorted(self.earlier.difference(ready)),
                    )
                )
            except (OSError, http.client.HTTPException):
                ok = False
            self.pending = not ok
            if ok:
                self.sent = int(time.time())
                self.delivered = ready
                self.earlier.clear()
                self.delay = 15
                self.retry = now + 10
            else:
                self.retry = now + self.delay
                self.delay = min(self.delay * 2, 300)
        else:
            # At most one network request per cycle. Incidents go first.
            try:
                self.send_test()
            except OSError:
                # A failed test handoff must not stop heartbeat reporting.
                pass
        alerts.write(
            self.path,
            can_test=True,
            codes=self.delivered or [],
            sent=self.sent,
            pending=self.pending,
            earlier=sorted(self.earlier),
        )


def main():
    root = alerts.directory()
    if not root:
        raise SystemExit("Set DECK_WATCH_DIR for owner mode")
    try:
        send = transport(
            os.environ["DECK_ALERT_URL"], os.getenv("DECK_ALERT_TOKEN", "")
        )
    except (KeyError, ValueError):
        raise SystemExit("Invalid notification configuration") from None
    monitor = Monitor(root, os.getenv("DECK_ALERT_LANG", "ru"), send)

    def timeout(*_):
        raise TimeoutError()

    signal.signal(signal.SIGALRM, timeout)
    while True:
        # Bound DNS and slow responses as well as individual socket operations.
        signal.alarm(10)
        monitor.poll()
        signal.alarm(0)
        time.sleep(4)


if __name__ == "__main__":
    main()
