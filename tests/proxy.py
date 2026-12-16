"""Loopback acceptance test for the shipped Caddyfile, with a disposable owner."""

import base64
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import uuid
from contextlib import ExitStack, contextmanager

import httpx
import pyotp
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from playwright.sync_api import sync_playwright
from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.sync.client import connect

ROOT = Path(__file__).resolve().parents[1]
CADDY = os.environ.get("CADDY", "caddy")
PROTO = json.loads((ROOT / "deck/protocol.json").read_text())["version"]


@contextmanager
def process(args, **kw):
    with subprocess.Popen(args, **kw) as proc:
        try:
            yield proc
        finally:
            proc.terminate()
            try:
                proc.wait(8)
            except subprocess.TimeoutExpired:
                proc.kill()


def certificate(work):
    cert = work / "cert.pem"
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
            "-addext",
            "subjectAltName=IP:127.0.0.1",
            "-keyout",
            "key.pem",
            "-out",
            cert,
        ],
        cwd=work,
        check=True,
        stderr=subprocess.DEVNULL,
    )
    public = x509.load_pem_x509_certificate(cert.read_bytes()).public_key()
    raw = public.public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return ssl.create_default_context(cafile=str(cert)), base64.b64encode(
        hashlib.sha256(raw).digest()
    ).decode()


def check(url, tls, pin, password, seed, proxy, start_proxy):
    with (
        sync_playwright() as pw,
        httpx.Client(base_url=url, verify=tls, trust_env=False) as client,
    ):
        browser = pw.chromium.launch(
            args=["--no-sandbox", "--ignore-certificate-errors-spki-list=" + pin]
        )
        page = browser.new_page(
            viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True
        )
        page.set_default_timeout(10000)
        page.goto(url)
        assert client.get("/api/v1/state").status_code == 401
        page.locator("input[type=password]").fill(password)
        if time.time() % 30 > 27:
            time.sleep(3)
        page.locator("input[autocomplete=one-time-code]").fill(pyotp.TOTP(seed).now())
        with page.expect_websocket() as opening:
            page.locator(".auth form button.primary").click()
        assert opening.value.url == url.replace("https:", "wss:") + "/api/v1/stream"
        page.locator("nav").first.wait_for(state="attached")
        page.wait_for_function(
            "performance.getEntriesByType('resource').some(r => r.name.includes('/api/v1/state') && r.nextHopProtocol === 'h2')"
        )
        cookie = next(c for c in page.context.cookies() if c["name"] == "deck")
        assert (
            cookie["secure"] and cookie["httpOnly"] and cookie["sameSite"] == "Strict"
        )
        client.cookies.set("deck", cookie["value"])
        state = client.get("/api/v1/state")
        assert state.status_code == 200 and state.json()["live"] is False
        assert state.headers["strict-transport-security"] == "max-age=31536000"
        assert state.headers["cache-control"] == "no-store"
        assert state.headers["x-deck-protocol"] == PROTO
        print("PASS Caddy mobile HTTPS, HTTP/2, TOTP, authenticated state", flush=True)

        warning = page.locator(".connection-warning")
        warning.wait_for(state="hidden")
        proxy.kill()
        proxy.wait(5)
        warning.wait_for(state="visible")
        assert opening.value.is_closed()
        with page.expect_websocket(timeout=15000) as reconnect:
            start_proxy()
        warning.wait_for(state="hidden", timeout=15000)
        assert not reconnect.value.is_closed()
        assert reconnect.value.url == opening.value.url
        assert page.locator(".auth").count() == 0
        print(
            "PASS automatic mobile WebSocket reconnect after proxy outage", flush=True
        )

        stream = opening.value.url
        headers = {"Cookie": "deck=" + cookie["value"]}
        for origin, auth in [("https://other.invalid", headers), (url, {})]:
            try:
                with connect(
                    stream, ssl=tls, origin=origin, additional_headers=auth, proxy=None
                ):
                    raise AssertionError("Unexpected stream access")
            except InvalidStatus as e:
                assert e.response.status_code == 403
        with connect(
            stream, ssl=tls, origin=url, additional_headers=headers, proxy=None
        ) as ws:
            seq = json.loads(ws.recv(timeout=5))["seq"]
            command = dict(
                op="strategy",
                id=str(uuid.uuid4()),
                config=dict(
                    name="ProxyCheck",
                    symbol="SBER",
                    signal="trend",
                    fast=8,
                    slow=32,
                    ticks=0,
                ),
            )
            api_headers = {"Origin": url, "X-Deck-Protocol": PROTO}
            assert (
                client.post(
                    "/api/v1/command",
                    json=command,
                    headers={**api_headers, "Origin": "https://other.invalid"},
                ).status_code
                == 403
            )
            assert (
                client.post(
                    "/api/v1/command", json=command, headers={"Origin": url}
                ).status_code
                == 409
            )
            result = page.evaluate(
                """async ([protocol, command]) => {
                const send = async size => {
                  const r = await fetch('/api/v1/command',{method:'POST',
                    headers:{'X-Deck-Protocol':protocol,'Content-Type':'application/json'},
                    body:JSON.stringify(command).padEnd(size,' ')})
                  return r.status
                }
                return [await send(16385),await send(16384)]
            }""",
                [PROTO, command],
            )
            assert result == [413, 200], result
            deadline = time.monotonic() + 7
            while json.loads(ws.recv(timeout=5))["seq"] <= seq:
                assert time.monotonic() < deadline
            assert "ProxyCheck" in client.get("/api/v1/state").text
            print(
                "PASS command origin, protocol, 16384-byte boundary and WebSocket update",
                flush=True,
            )
            assert (
                client.post(
                    "/api/v1/logout", json={}, headers={"Origin": url}
                ).status_code
                == 200
            )
            assert client.get("/api/v1/state", headers=headers).status_code == 401

            try:
                while True:
                    ws.recv(timeout=5)
            except ConnectionClosed:
                assert ws.close_code == 4401
        print("PASS logout revokes stream and cookie")
        browser.close()


def main():
    with (
        tempfile.TemporaryDirectory() as tmp,
        socket.socket() as upstream,
        socket.socket() as frontend,
    ):
        work = Path(tmp)
        upstream.bind(("127.0.0.1", 0))
        upstream.listen()
        frontend.bind(("127.0.0.1", 0))
        url = "https://127.0.0.1:" + str(frontend.getsockname()[1])
        tls, pin = certificate(work)
        os.environ.update(
            DECK_HOME=tmp + "/state",
            DECK_KEY=tmp + "/master",
            DECK_ORIGIN=url,
            DECK_LIVE="0",
            DECK_DEMO="0",
        )
        sys.path.insert(0, str(ROOT))
        from deck import store

        password, seed = secrets.token_urlsafe(24), pyotp.random_base32()
        store.key.write_bytes(store.Fernet.generate_key())
        store.put(
            "owner",
            dict(
                password=store.PasswordHasher().hash(password),
                seed=store.seal(seed),
                codes=[],
            ),
        )
        store.db.close()
        config = (
            (ROOT / "deploy/Caddyfile")
            .read_text()
            .replace(
                "deck.example.org {", url + " {\n bind 127.0.0.1\n tls cert.pem key.pem"
            )
            .replace("127.0.0.1:8787", "127.0.0.1:" + str(upstream.getsockname()[1]))
        )
        assert "bind 127.0.0.1" in config and "127.0.0.1:8787" not in config
        (work / "Caddyfile").write_text("{\n admin off\n auto_https off\n}\n" + config)
        env = dict(os.environ, XDG_CONFIG_HOME=tmp, XDG_DATA_HOME=tmp, HOME=tmp)
        frontend.close()
        with (
            process(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "deck.api:app",
                    "--fd",
                    str(upstream.fileno()),
                    "--no-access-log",
                ],
                cwd=ROOT,
                pass_fds=(upstream.fileno(),),
            ) as app,
            ExitStack() as servers,
        ):

            def start_proxy():
                return servers.enter_context(
                    process([CADDY, "run", "--config", "Caddyfile"], cwd=work, env=env)
                )

            proxy = start_proxy()
            upstream.close()
            for _ in range(100):
                assert app.poll() is None and proxy.poll() is None
                try:
                    if (
                        httpx.get(
                            url, verify=tls, trust_env=False, timeout=1
                        ).status_code
                        == 200
                    ):
                        break
                except httpx.RequestError:
                    pass
                time.sleep(0.1)
            else:
                raise TimeoutError("Caddy startup")
            check(url, tls, pin, password, seed, proxy, start_proxy)


if __name__ == "__main__":
    main()
