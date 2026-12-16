import os
import tempfile
import uuid
from pathlib import Path

import pyotp
from argon2 import PasswordHasher
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

home = Path(tempfile.mkdtemp())
os.environ.update(
    DECK_HOME=str(home / "data"),
    DECK_KEY=str(home / "master"),
    DECK_DEMO="0",
    DECK_ORIGIN="https://deck.test",
    DECK_LIVE="0",
)
import pytest

from deck import api
from deck.broker import TBank
from deck.store import get, key, put, seal, unseal

key.write_bytes(Fernet.generate_key())
seed = pyotp.random_base32()
owner = dict(
    password=PasswordHasher().hash("long password test"),
    seed=seal(seed),
    codes=[api.digest("rescue")],
)
client = TestClient(
    api.app,
    base_url=api.origin,
    headers={"origin": api.origin, api.protocol_header: api.protocol},
)
path = "/api/v1/"


def post(op, **kw):
    return client.post(path + "command", json={"id": str(uuid.uuid4()), "op": op} | kw)


@pytest.fixture(autouse=True)
def reset():
    api.sessions.clear()
    api.fails.clear()
    client.cookies.clear()
    put("last", 0)
    put("owner", owner)
    put("keys", [])
    api.db.execute("DELETE FROM run_log")
    put("runs", [])


def fresh_code():
    # Allow time for request handling and password verification at slot boundaries.
    import time

    seconds_left = 30 - time.time() % 30
    if seconds_left < 1:
        time.sleep(seconds_left + 0.02)
    return pyotp.TOTP(seed).now()


def login(code="rescue"):
    return client.post(
        path + "login", json={"password": "long password test", "code": code}
    )


def test_login():
    assert client.get(path + "state").status_code == 401
    assert login("invalid").status_code == 403
    response = login()
    assert response.status_code == 200
    assert (
        "HttpOnly" in response.headers["set-cookie"]
        and "Secure" in response.headers["set-cookie"]
    )
    assert login().status_code == 403
    assert client.get(path + "state").status_code == 200
    assert (
        client.post(
            path + "logout", headers={"origin": "https://elsewhere"}
        ).status_code
        == 403
    )
    assert client.post(path + "logout").status_code == 200
    assert client.get(path + "state").status_code == 401


def test_totp_replay():
    code = fresh_code()
    assert login(code).status_code == 200
    assert login(code).status_code == 403


def test_denials():
    login()
    assert post("start", mode="Live", strategy="0").status_code == 403
    assert (
        post("start", mode="Live", strategy="0", code=fresh_code()).status_code == 409
    )
    assert (
        post("start", mode="Sandbox", strategy="0", account="../secret").status_code
        == 422
    )
    assert post("start", strategy="0", data="../../deck").status_code == 422
    assert post("buy", price="1").status_code == 409
    assert post("strategy", config=dict(api.rt.defaults[0], fast=70)).status_code == 409
    assert not api.rt.page()["runs"]


def test_idempotent():
    login()
    id = str(uuid.uuid4())
    data = dict(id=id, config=dict(api.rt.defaults[0], id=""))
    assert post("strategy", **data).status_code == 200
    assert post("strategy", **data).status_code == 409
    assert sum(x["id"] == id for x in api.rt.strategies()) == 1


def test_secrets(monkeypatch):
    async def accounts(self):
        return [{"id": "900", "name": "A", "access": "ACCOUNT_ACCESS_LEVEL_READ_ONLY"}]

    monkeypatch.setattr(TBank, "accounts", accounts)
    login()
    token = "fake-secret-token"
    response = post("key", name="mock", token=token, code=fresh_code())
    assert response.status_code == 200
    c = get("keys")[0]
    assert token not in c["secret"] and unseal(c["secret"]) == token
    assert token not in client.get(path + "state").text
    assert (
        post(
            "start",
            strategy="0",
            mode="Sandbox",
            account="900",
            connection=c["id"],
            revision=c["revision"],
        ).status_code
        == 409
    )
    assert token not in post("key", token=token, account="../").text


def test_profile(tmp_path):
    import json

    from deck.reference import provision

    row = json.loads(Path("tests/paper.json").read_text())["share"]
    provision(tmp_path, row, "SBER")
    assert (
        json.loads((tmp_path / "terms.json").read_text())[0]["money"]["price_increment"]
        == "0.01"
    )
    assert (
        json.loads((tmp_path / "manifest.json").read_text())["mapping"]["instrument"]
        == "SBER-TQBR.MOEX"
    )
    with pytest.raises(api.HTTPException):
        provision(tmp_path, row, "SBER")


def test_archive(tmp_path):
    from cryptography.exceptions import InvalidTag

    from deck.archive import backup, restore

    d = tmp_path / "data"
    d.mkdir()
    (d / "example").write_text("sensitive")
    backup(d, tmp_path / "backup", "test")
    with pytest.raises(InvalidTag):
        restore(tmp_path / "backup", tmp_path / "out", "wrong")
    restore(tmp_path / "backup", tmp_path / "out", "test")
    assert (tmp_path / "out/example").read_text() == "sensitive"


def test_readrun_handles_corrupt_and_dead_process(tmp_path, monkeypatch):
    from deck import runtime

    monkeypatch.setattr(runtime, "state", tmp_path)
    run = dict(id="gone", pid=99999999, mode="Live")
    directory = tmp_path / run["id"]
    directory.mkdir()
    d = directory / "status.json"
    for text in ['{"phase":', "null", '{"phase":"running"}']:
        d.write_text(text)
        assert runtime.readrun(run)["phase"] == "unknown"


def test_stale_worker_emergency_only(tmp_path, monkeypatch):
    import json
    import socket
    import subprocess
    import sys

    from deck import runtime

    monkeypatch.setattr(runtime, "state", tmp_path)
    directory = tmp_path / "socket"
    directory.mkdir()
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as receiver:
        receiver.bind(str(directory / "control"))
        receiver.settimeout(1)
        proc = subprocess.Popen(
            [sys.executable, "-c", "import time;time.sleep(20)"], cwd=directory
        )
        try:
            run = dict(id="socket", pid=proc.pid, mode="Live")
            import time

            (directory / "status.json").write_text(
                json.dumps(
                    dict(
                        phase="running",
                        updated=time.time() + 3600,
                        boottime=runtime.clock() - 9,
                    )
                )
            )
            snapshot = runtime.readrun(run)
            assert snapshot["phase"] == "stale"
            for op in ("buy", "replace", "resume", "close"):
                with pytest.raises(api.HTTPException):
                    runtime.send(
                        api.Command(id=str(uuid.uuid4()), op=op, price="1"), snapshot
                    )
            for op in ("pause", "cancel", "stop"):
                q = api.Command(id=str(uuid.uuid4()), op=op)
                assert runtime.send(q, snapshot) == {"phase": "sent"}
                packet = json.loads(receiver.recv(4096))
                assert packet["id"] == q.id
                assert 0 <= runtime.clock() - packet["boottime"] < 8
        finally:
            proc.terminate()
            proc.wait(3)
    assert runtime.readrun(run)["phase"] == "unknown"


def test_recovery_and_order_scope(monkeypatch):
    monkeypatch.setenv("DECK_LIVE", "1")
    r = dict(id="worker", mode="Live", phase="paused", recovery=True)
    with pytest.raises(api.HTTPException, match="сверку"):
        api.rt.send(api.Command(id=str(uuid.uuid4()), op="buy", price="1"), r)
    r.update(recovery=False, phase="running", orders=[dict(id="new")])
    with pytest.raises(api.HTTPException, match="активна"):
        api.rt.send(api.Command(id=str(uuid.uuid4()), op="cancel", order="old"), r)


def test_engine_guard():
    login()
    assert (
        post("start", engine="standard", mode="Paper", strategy="0").status_code == 409
    )
    assert (
        post("start", engine="russian", venue="XNAS", strategy="0").status_code == 409
    )
    assert (
        post(
            "start", mode="Sandbox", account=str(uuid.uuid4()), strategy="0"
        ).status_code
        == 409
    )
    assert not api.rt.page()["runs"]


def test_training_rejects_broker_and_demo_cannot_target_live(monkeypatch):
    monkeypatch.setattr(api, "demo", True)
    monkeypatch.setattr(api.rt, "demo", True)
    monkeypatch.setattr(api.rt, "engines", lambda: {"russian": "unused"})
    monkeypatch.setattr(
        api.rt,
        "lookup",
        lambda uid: {"id": "real", "mode": "Live", "phase": "running"} if uid else None,
    )
    for op in ("pause", "resume", "cancel", "replace", "stop", "buy", "sell", "close"):
        assert post(op, mode="Training", run="real").status_code == 409
    for extra in (
        {"connection": "test"},
        {"account": "test"},
        {"data": "catalog"},
        {"token": "synthetic"},
    ):
        assert post("start", mode="Training", strategy="0", **extra).status_code == 409


def test_expiry_and_no_session_after_replacement():
    assert login().status_code == 200
    previous = client.cookies.get("deck")
    state = client.get(path + "state")
    assert 0 < int(state.headers["X-Deck-Session-Ms"]) <= 28800000
    assert state.headers["cache-control"] == "no-store"
    assert login(fresh_code()).status_code == 200
    assert previous not in api.sessions
    api.sessions[client.cookies.get("deck")] = 0
    assert post("strategy", config=dict(api.rt.defaults[0], id="")).status_code == 401
    assert client.get(path + "state").status_code == 401


def test_revoke_while_verifying_key(monkeypatch):
    async def accounts(self):
        api.sessions.clear()
        return [{"id": "900", "access": "ACCOUNT_ACCESS_LEVEL_FULL_ACCESS"}]

    monkeypatch.setattr(TBank, "accounts", accounts)
    login()
    assert post("key", name="test", token="dummy", code=fresh_code()).status_code == 401
    assert get("keys") == []


@pytest.mark.parametrize("mode", ["Paper", "Sandbox", "Live"])
def test_revoke_during_start(monkeypatch, tmp_path, mode):
    import json
    from types import SimpleNamespace

    async def share(symbol):
        api.sessions.clear()
        return json.loads(Path("tests/paper.json").read_text())["share"]

    monkeypatch.setattr(api.rt, "state", tmp_path)
    monkeypatch.setattr(api.rt, "engines", lambda: {"russian": "unused"})
    monkeypatch.setenv("DECK_LIVE", "1")
    account = "900"
    directory = tmp_path / "profiles" / mode / account
    directory.mkdir(parents=True)
    (directory / "postgres.json").write_text("{}")
    c = dict(
        env="production",
        accounts=[dict(id=account, access="ACCOUNT_ACCESS_LEVEL_FULL_ACCESS")],
    )
    b = SimpleNamespace(share=share, token="dummy", sandbox=mode == "Sandbox")
    monkeypatch.setattr(api.rt, "connection", lambda _: (c, b))
    login()
    res = post(
        "start",
        mode=mode,
        strategy="0",
        account=account,
        confirm=account,
        expected_risk=get("risk", api.rt.risk_defaults),
        connection="test",
        code=fresh_code(),
    )
    assert res.status_code == 401
    assert not (directory / "manifest.json").exists()
    assert api.rt.page()["runs"] == []


def test_owner_rotation():
    assert login(fresh_code()).status_code == 200
    prepare = path + "owner/prepare"
    confirm = path + "owner/confirm"
    assert client.post(prepare, json=dict(password="wrong")).status_code == 403
    next_password = "replacement password test"
    request = dict(password="long password test", replacement=next_password)
    first = client.post(prepare, json=request).json()
    response = client.post(prepare, json=request)
    assert response.headers["cache-control"] == "no-store"
    second = response.json()
    assert len(set(second["codes"])) == 8
    for secret in [second["seed"], *second["codes"], next_password]:
        assert secret not in client.get(path + "state").text
    code = pyotp.TOTP(second["seed"]).now()
    attempt = dict(id=second["id"], code="rescue", new_code=code)
    assert client.post(confirm, json=attempt | dict(id=first["id"])).status_code == 409
    wrong = "000000" if code != "000000" else "111111"
    assert client.post(confirm, json=attempt | dict(new_code=wrong)).status_code == 403
    assert client.post(confirm, json=attempt | dict(code="wrong")).status_code == 403
    assert get("owner") == owner
    attempt["new_code"] = pyotp.TOTP(second["seed"]).now()
    assert client.post(confirm, json=attempt).status_code == 200
    assert not api.sessions and not api.enrollments
    assert unseal(get("owner")["seed"]) == second["seed"]
    assert login(second["codes"][0]).status_code == 403

    def next_login(otp):
        return client.post(path + "login", json=dict(password=next_password, code=otp))

    assert next_login("rescue").status_code == 403
    assert next_login(second["codes"][0]).status_code == 200
    assert client.get(path + "state").json()["recovery_left"] == 7


def test_pairing_deadline():
    login()
    pair = client.post(
        path + "owner/prepare", json=dict(password="long password test")
    ).json()
    api.enrollments[client.cookies.get("deck")]["expires"] = 0
    assert (
        client.post(
            path + "owner/confirm",
            json=dict(
                id=pair["id"], code="rescue", new_code=pyotp.TOTP(pair["seed"]).now()
            ),
        ).status_code
        == 409
    )
    assert unseal(get("owner")["seed"]) == seed
    assert client.post(path + "logout").status_code == 200
    assert not api.enrollments


def test_setup_consumes_enrollment_code(monkeypatch, capsys):
    import getpass

    from deck import store

    put("owner", None)
    monkeypatch.setattr(getpass, "getpass", lambda prompt: "long password test")
    monkeypatch.setattr(pyotp, "random_base32", lambda: seed)
    monkeypatch.setattr("builtins.input", lambda prompt: fresh_code())
    store.setup()
    capsys.readouterr()
    assert len(get("owner")["codes"]) == 8
    used = pyotp.TOTP(seed).at(get("last") * 30)
    assert login(used).status_code == 403


def test_market_identity_and_bad_response(monkeypatch):
    login()
    put(
        "keys",
        [
            dict(
                name="Sandbox",
                id="quote-reader",
                env="sandbox",
                accounts=[],
                secret=seal("test"),
            )
        ],
    )
    query = dict(connection="quote-reader", symbol="SBER")
    response = dict(
        instrumentUid="uid",
        depth=8,
        orderbookTs="2026-01-05T10:00:00Z",
        bids=[dict(price=dict(units="123", nano=500000000), quantity="3")],
        asks=[],
    )

    async def call(self, path, **body):
        if path.endswith("ShareBy"):
            assert body["id"] == "SBER"
            return dict(instrument=dict(uid="uid", ticker="SBER"))
        if path.endswith("GetCandles"):
            return dict(candles=[])
        assert path.endswith("GetOrderBook") and body == dict(
            instrumentId="uid", depth=8
        )
        if isinstance(book, Exception):
            raise book
        return book

    monkeypatch.setattr(TBank, "call", call)
    book = response
    value = client.get(path + "market", params=query).json()
    assert value["book"]["bids"][0]["decimal"] == "123.5"
    assert value["book"]["event"] < value["started"] <= value["observed"]
    for book in [
        response | dict(instrumentUid="wrong"),
        response | dict(depth=3),
        response | dict(bids=response["bids"] * 9),
        response | dict(orderbookTs="bad"),
        TimeoutError(),
    ]:
        result = client.get(path + "market", params=query)
        assert result.status_code == (504 if isinstance(book, TimeoutError) else 502)
        assert set(result.json()) == {"detail"}


def test_public_moex_only(monkeypatch):
    from deck.iss import MoexISS

    async def table(self, symbol, name, **params):
        assert name == "candles" and symbol == "SBER"
        return [
            dict(
                begin="2025-08-25 10:00:00", open=300.1, high=301, low=299, close=300.75
            )
        ]

    monkeypatch.setattr(MoexISS, "table", table)
    monkeypatch.setattr(api.rt, "engines", lambda: {"russian": "unused"})
    login()
    assert (
        post(
            "key",
            name="public",
            env="public",
            adapter="moex",
            code=fresh_code(),
        ).status_code
        == 200
    )
    data = client.get(path + "state").json()
    key = data["keys"][0]
    assert key["adapter"] == "moex" and "secret" not in key and not key["accounts"]
    connection = key["id"]
    quote = client.get(
        path + "market", params=dict(connection=connection, symbol="SBER")
    ).json()
    assert quote["candles"][0]["close"] == dict(units="300", nano=750000000)
    assert quote["book"] is None and quote["symbol"] == "SBER"
    stale = post(
        "start", strategy="0", connection=connection, revision="old", mode="Data"
    )
    assert (
        stale.status_code == 409 and "Подключение изменилось" in stale.json()["detail"]
    )
    for mode in ("Paper", "Sandbox", "Shadow", "Data"):
        assert (
            post(
                "start",
                strategy="0",
                connection=connection,
                revision=key["revision"],
                mode=mode,
                source="TBank",
            ).status_code
            == 409
        )
    put("last", 0)
    assert (
        post(
            "start",
            strategy="0",
            connection=connection,
            revision=key["revision"],
            mode="Live",
            code=fresh_code(),
        ).status_code
        == 409
    )
    assert not api.rt.page()["runs"]


def test_extension_registry_and_routing(monkeypatch):
    from types import SimpleNamespace

    from deck import adapters

    class Reader:
        def __init__(self, env, token):
            assert env == "sandbox" and token == "fixture"

        async def accounts(self):
            return [dict(id="other", name="reader", private="private")]

        async def overview(self, account):
            return dict(
                totalAmountPortfolio=dict(units=700, nano=0, currency="rub"),
                positions=[],
                brokerOrders=[],
                cash=None,
            )

        async def market(self, symbol):
            return dict(candles=[], book=None)

    spec = adapters.Adapter(
        "Installed reader", Reader, ("sandbox",), ("Portfolio", "Market")
    )
    monkeypatch.setattr(
        adapters, "entry_points", lambda **kw: [SimpleNamespace(load=lambda: spec)]
    )
    monkeypatch.setitem(adapters.adapters, "other", adapters.registry("other")["other"])
    login()
    assert (
        post(
            "key",
            adapter="other",
            name="reader",
            token="fixture",
            code=fresh_code(),
        ).status_code
        == 200
    )
    state = client.get(path + "state").json()
    connection = state["keys"][0]["id"]
    assert "private" not in state["keys"][0]["accounts"][0]
    assert (
        client.get(
            path + "market", params=dict(connection=connection, symbol="SBER")
        ).json()["provider"]
        == "Installed reader"
    )
    assert (
        client.get(
            path + "portfolio", params=dict(connection=connection, account="other")
        ).json()["curve"][0][1]
        == "700"
    )
    put("last", 0)
    assert (
        post(
            "key",
            connection=connection,
            adapter="moex",
            env="public",
            name="public",
            code=fresh_code(),
        ).status_code
        == 409
    )
    spec = adapters.Adapter("bad", Reader, ("sandbox",), ("Live",))
    with pytest.raises(ValueError):
        adapters.registry("other")


def test_legacy_tbank(monkeypatch):
    login()
    put(
        "keys",
        [
            dict(
                id="old",
                env="sandbox",
                name="Legacy",
                secret=seal("legacy"),
                accounts=[],
            )
        ],
    )
    assert client.get(path + "state").json()["keys"][0]["adapter"] == "tbank"
    _, broker = api.rt.connection("old")
    assert isinstance(broker, TBank) and broker.token == "legacy" and broker.sandbox


def test_archive_recovery_is_independent_of_pages(monkeypatch, tmp_path):
    import json

    from footprint import seed as seed_archive

    from deck import runtime as rt

    monkeypatch.setattr(rt, "state", tmp_path)
    login()
    records = seed_archive(tmp_path, 65)
    records[-1].update(mode="Sandbox", account="123")
    records[-2].update(mode="Backtest")
    records[-3].update(mode="Data", start="2026-01-01", end="2026-03-01")
    (tmp_path / records[-3]["id"] / "status.json").write_text(
        json.dumps(dict(phase="done", result=100))
    )
    (tmp_path / records[-1]["id"] / "status.json").write_text(
        json.dumps(dict(phase="failed", orders=[{"id": "outstanding"}]))
    )
    put("runs", records)
    rt.migrate()
    rt.migrate()
    assert get("runs") is None
    ids = [r["id"] for r in records]
    page = client.get(path + "state").json()
    assert page["run_page"] == ids[:25]
    assert page["broker_heads"] == ids[-1:]
    assert page["runs"][-1]["orders"] == [{"id": "outstanding"}]
    assert not list(rt.watch())
    assert all("candles" not in row and "order_log" not in row for row in page["runs"])
    newer = seed_archive(tmp_path, 1)[0]
    rt.add_run(newer)
    second = client.get(path + "state", params={"before": page["before"]}).json()
    assert second["run_page"] == ids[25:50]
    final = client.get(path + "state", params={"before": second["before"]}).json()
    assert final["run_page"] == ids[50:] and not final["before"]
    assert client.get(path + "state?kind=Backtest").json()["run_page"] == [ids[-2]]
    assert client.get(path + "datasets").json()[0]["id"] == ids[-3]
    full = client.get(path + "state", params={"detail": ids[-4]}).json()
    item = next(r for r in full["runs"] if r["id"] == ids[-4])
    assert len(item["order_log"]) == 12 and len(item["candles"]) == 180
    assert client.get(path + "state?before=-1").status_code == 422


def test_controls_on_old_node(monkeypatch, tmp_path):
    import json
    import socket
    import subprocess
    import sys
    import time

    from footprint import seed as seed_archive

    from deck import runtime as rt

    monkeypatch.setattr(rt, "state", tmp_path)
    login()
    rows = seed_archive(tmp_path, 201)
    node = rows[-1]
    root = tmp_path / node["id"]
    (root / "status.json").write_text(
        json.dumps(
            dict(
                phase="running",
                updated=time.time(),
                orders=[dict(id="open")],
                order_log=[dict(closed=True)] * 14 + [dict(closed=False, id="open")],
            )
        )
    )
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as receiver:
        receiver.bind(str(root / "control"))
        receiver.settimeout(1)
        proc = subprocess.Popen(
            [sys.executable, "-c", "import time;time.sleep(20)"], cwd=root
        )
        try:
            node["pid"] = proc.pid
            put("runs", rows)
            rt.migrate()
            data = client.get(path + "state?kind=Backtest").json()
            assert data["runs"][0]["order_log"][-1]["id"] == "open"
            assert any(row["pid"] == proc.pid for row in data["processes"])
            assert [uid for uid, _ in rt.watch()] == [node["id"]]
            assert post("cancel", run=node["id"], order="open").status_code == 200
            assert json.loads(receiver.recv(4096))["op"] == "cancel"
        finally:
            proc.terminate()
            proc.wait(3)
    assert rt.lookup(node["id"])["phase"] == "unknown"
    assert not list(rt.watch())


def test_cgroup_budget(tmp_path):
    from deck.resources import headroom

    root = tmp_path / "cg"
    member = tmp_path / "membership"
    leaf = root / "slice" / "service"
    leaf.mkdir(parents=True)
    member.write_text("0::/slice/service\n")
    for d, cap, used in [
        (root, "max", 500),
        (root / "slice", 1500, 1100),
        (leaf, 1200, 300),
    ]:
        (d / "memory.max").write_text("max" if cap == "max" else str(cap * 2**20))
        (d / "memory.current").write_text(str(used * 2**20))
    assert headroom(4000, root, member) == 400
    assert headroom(250, root, member) == 250
    (leaf / "memory.current").write_text(str(1300 * 2**20))
    assert headroom(4000, root, member) == 0


@pytest.mark.parametrize("reason", ["manual", "reserve", "disk"])
def test_abort_only_owned_research(monkeypatch, tmp_path, reason):
    import signal
    import subprocess
    import sys

    from deck import runtime as rt

    monkeypatch.setattr(rt, "state", tmp_path)
    login()
    uid = str(uuid.uuid4())
    work = tmp_path / uid
    work.mkdir()
    # With no input this isolated launcher cannot construct a broker or execute a job.
    with subprocess.Popen(
        [sys.executable, "-I", rt.base / "deck/launch.py"],
        stdin=subprocess.PIPE,
        cwd=work,
    ) as proc:
        try:
            row = dict(
                id=uid,
                mode="Backtest",
                pid=proc.pid,
                account="",
                strategy=dict(symbol="SBER"),
            )
            for mode in ("Live", "Sandbox", "Paper", "Shadow", "Training"):
                with pytest.raises(api.HTTPException):
                    rt.abort_research(row | dict(mode=mode, phase="running"))
            with pytest.raises(api.HTTPException):
                rt.abort_research(row | dict(id="different", phase="starting"))
            assert proc.poll() is None
            rt.add_run(row)
            if reason == "manual":
                assert post("abort", run=uid).status_code == 200
            else:
                if reason == "disk":
                    monkeypatch.setattr(rt, "DISK_RESERVE_MIB", 2**40)
                else:
                    monkeypatch.setattr(rt, "RESERVE_MIB", 512)
                    monkeypatch.setattr(rt, "system", lambda: dict(headroom=100))
                rt.protect_research()
                assert proc.poll() is None
                rt.protect_research()
            assert proc.wait(4) == -signal.SIGTERM
            assert rt.lookup(uid)["phase"] == "stopped"
            assert post("abort", run=uid).status_code == 409
        finally:
            if proc.poll() is None:
                proc.terminate()


def test_compare_account_environment(monkeypatch, tmp_path):
    import json

    from deck import runtime

    monkeypatch.setattr(runtime, "state", tmp_path)

    async def overview(self, account):
        return dict(
            totalAmountPortfolio=dict(currency="rub", units=10),
            positions=[],
            brokerOrders=[],
        )

    monkeypatch.setattr(TBank, "overview", overview)
    put(
        "keys",
        [
            dict(
                name="Example",
                id=env,
                env=env,
                accounts=[dict(id="123")],
                secret=seal("test"),
            )
            for env in ["sandbox", "production"]
        ],
    )
    for uid, mode, account in [
        ("older", "Live", "123"),
        ("real", "Live", "123"),
        ("test", "Sandbox", "123"),
        ("other", "Live", "234"),
        ("paper", "Paper", "123"),
    ]:
        directory = tmp_path / uid
        directory.mkdir()
        (directory / "status.json").write_text(
            json.dumps(dict(phase="stopped", orders=[], order_log=[]))
        )
        runtime.add_run(
            dict(
                id=uid, account=account, pid=0, mode=mode, strategy=dict(symbol="SBER")
            )
        )
    login()
    for env, expected in [("production", "real"), ("sandbox", "test")]:
        res = client.get(path + "portfolio", params=dict(account="123", connection=env))
        assert res.status_code == 200
        assert res.json()["comparison"]["run"] == expected


def test_portfolio_rejects_bad_snapshots_before_history(monkeypatch):
    login()
    account = "984512"
    put(
        "keys",
        [
            dict(
                id="bank",
                name="Test",
                env="sandbox",
                accounts=[dict(id=account)],
                secret=seal("test"),
            )
        ],
    )
    history = f"balance:{account}:sandbox"
    put(history, [])

    async def overview(self, account):
        if isinstance(response, Exception):
            raise response
        return response

    monkeypatch.setattr(TBank, "overview", overview)
    params = dict(account=account, connection="bank")
    total = dict(currency="rub", units="0", nano=0)
    for response in [
        dict(accountId="other", totalAmountPortfolio=total),
        dict(totalAmountPortfolio=dict(currency="rub")),
        dict(totalAmountPortfolio=dict(currency="rub", units="NaN")),
        dict(totalAmountPortfolio=total, positions={}),
        TimeoutError(),
    ]:
        result = client.get(path + "portfolio", params=params)
        assert result.status_code == (
            504 if isinstance(response, TimeoutError) else 502
        )
        assert get(history) == []
    response = dict(accountId=account, totalAmountPortfolio=total, positions=[])
    result = client.get(path + "portfolio", params=params)
    assert result.status_code == 200
    assert get(history)[0][1] == "0"


def test_cache_command(monkeypatch, tmp_path):
    import json

    from deck import profiles

    monkeypatch.setattr(api.rt, "state", tmp_path)
    login()
    c = dict(
        id="demo-bank",
        name="Bank",
        env="sandbox",
        accounts=[dict(id="456", access="ACCOUNT_ACCESS_LEVEL_FULL_ACCESS")],
        secret=seal("test"),
    )
    put("keys", [c])
    payload = dict(
        connection=c["id"],
        account="456",
        confirm="456",
        mode="Sandbox",
        cache=dict(
            username="deck_user",
            database="deck_test",
            password="test-db-pass",
            port=5432,
            initialize=True,
        ),
    )
    assert post("cache", **payload).status_code == 403

    async def probe(config, mode, account, initialize, require_session):
        assert (
            config["password"] == "test-db-pass"
            and mode == "Sandbox"
            and account == "456"
            and initialize
        )
        return 160002

    monkeypatch.setattr(profiles, "verify", probe)

    def save(params):
        put("last", 0)
        return post("cache", **params, code=fresh_code())

    assert save(payload | dict(confirm="wrong")).status_code == 409
    assert save(payload | dict(mode="Live")).status_code == 409
    res = save(payload | dict(cache=payload["cache"] | dict(host="192.0.2.1")))
    assert res.status_code == 422 and "test-db-pass" not in res.text
    res = save(payload)
    assert res.status_code == 200, res.text
    public = client.get(path + "cache", params=dict(account="456", connection=c["id"]))
    assert public.json()["kind"] == "managed"
    assert (
        save(
            payload | dict(cache=payload["cache"] | dict(database="other"))
        ).status_code
        == 409
    )
    data = (
        json.dumps(get("cache:Sandbox:456"))
        + public.text
        + client.get(path + "state").text
    )
    for private in ["test-db-pass", "deck_user", "deck_test"]:
        assert private not in data


def test_backup_access(monkeypatch):
    url = path + "backup"
    data = dict(
        password="long password test", phrase="separate archive phrase", code="invalid"
    )
    assert client.post(url, json=data).status_code == 401
    assert login().status_code == 200
    with monkeypatch.context() as m:
        m.setattr(api.rt, "runs", lambda: [dict(phase="running")])
        assert client.post(url, json=data).status_code == 409
    assert (
        client.post(url, json=data | dict(phrase=data["password"])).status_code == 409
    )
    assert client.post(url, json=data).status_code == 403
    assert client.get(url).json() == {"phase": "idle"}
    with tempfile.TemporaryFile() as f:
        sid = client.cookies["deck"]
        monkeypatch.setattr(
            api,
            "backup_job",
            dict(file=f, phase="ready", expires=api.time.monotonic() + 300, sid=sid),
        )
        assert (
            client.get(
                url + "/download", headers={"sec-fetch-site": "cross-site"}
            ).status_code
            == 409
        )
        assert not f.closed
        client.post(path + "logout")
        api.clean_backup()
        assert f.closed and not api.backup_job


def test_stale_feed_does_not_consume_totp(monkeypatch):
    assert login().status_code == 200
    uid = str(uuid.uuid4())
    run = dict(id=uid, mode="Live", phase="running", feed=dict(state="stale"))
    monkeypatch.setattr(api.rt, "lookup", lambda _: run)
    for op in ("buy", "sell", "replace", "close"):
        result = post(op, run=uid, price="310.00", qty=10, code=fresh_code())
        assert result.status_code == 409 and "котировки" in result.json()["detail"]
        assert get("last") == 0
    sent = []
    monkeypatch.setattr(api.rt, "send", lambda q, r: sent.append(q.op))
    for op in ("cancel", "stop", "pause"):
        assert post(op, run=uid).status_code == 200
    assert sent == ["cancel", "stop", "pause"]


def test_changed_snapshot_refuses_new_runs(monkeypatch):
    login()
    monkeypatch.setattr(api.rt.pinned, "current", lambda: dict(status="changed"))
    monkeypatch.setattr(api.rt, "engines", lambda: {"russian": api.rt.python})
    response = post("start", engine="russian", mode="Training", strategy="0")
    assert response.status_code == 409 and "Копия движка" in response.json()["detail"]
    assert not api.rt.runs()


def test_recovery_resume_rechecks_broker_and_intervening_commands(monkeypatch):
    from deck.reconcile import recovery_state

    login()
    uid = str(uuid.uuid4())
    node = dict(
        id=uid,
        mode="Sandbox",
        account="123",
        connection="test",
        strategy=dict(symbol="SBER"),
        recovery=True,
        phase="paused",
        units="0",
        orders=[],
        order_log=[],
        lot_size=10,
        instrument_uid="uid",
    )
    node.update(cash="500", cash_locked="0", cash_total="500")
    token = node["recovery_state"] = recovery_state(uid, "0", [], ("500", "0", "500"))
    c = dict(
        env="sandbox",
        accounts=[dict(id="123", access="ACCOUNT_ACCESS_LEVEL_FULL_ACCESS")],
    )
    snapshot = dict(
        totalAmountPortfolio=dict(units="500", currency="rub"),
        cash=dict(money=[dict(currency="rub", units="500")], blocked=[]),
        positions=[],
        brokerOrders=[],
    )
    calls = []
    sent = []

    async def observe(account):
        assert account == "123"
        calls.append(account)
        if emergency:
            api.rt.commands.request(
                api.db, uid, dict(id=str(uuid.uuid4()), op="pause", at=1)
            )
        if timeout:
            raise TimeoutError()
        return snapshot

    emergency = timeout = False
    from types import SimpleNamespace

    monkeypatch.setattr(
        api.rt, "connection", lambda k: (c, SimpleNamespace(overview=observe))
    )
    monkeypatch.setattr(
        api.rt, "lookup", lambda run, full=False: node if run == uid else None
    )
    monkeypatch.setattr(api.rt, "send", lambda q, r: sent.append(q.op) or {})

    def resume(t=token):
        return post("resume", run=uid, recovery_state=t).status_code

    assert resume("") == 409 and resume("f" * 64) == 409 and not calls
    c["env"] = "production"
    assert resume() == 409 and not calls
    c["env"] = "sandbox"
    snapshot["brokerOrders"] = [dict(orderId="external", instrumentUid="uid")]
    assert resume() == 409
    snapshot["brokerOrders"] = []
    snapshot["positions"] = [dict(instrumentUid="uid", quantity=dict(units="10"))]
    assert resume() == 409
    snapshot["positions"] = []
    snapshot["cash"]["money"][0]["nano"] = 1
    assert resume() == 409
    snapshot["cash"]["money"][0]["nano"] = 0
    node["cash_total"] = "499"
    assert resume() == 409
    node["cash_total"] = "500"
    timeout = True
    assert resume() == 409
    timeout = False
    emergency = True
    assert resume() == 409 and not sent
    emergency = False
    assert resume() == 200 and sent == ["resume"]


@pytest.mark.parametrize(
    "event", ["normal", "order", "pause", "offline", "changed", "disabled"]
)
def test_startup_task(monkeypatch, tmp_path, event):
    import asyncio
    from types import SimpleNamespace

    from deck.reconcile import recovery_state
    from deck.supervision import Startup

    uid = str(uuid.uuid4())
    node = dict(
        id=uid,
        mode="Live" if event == "disabled" else "Sandbox",
        account="123",
        connection="test",
        strategy=dict(symbol="SBER"),
        phase="paused",
        units="0",
        prior_units="0",
        orders=[],
        order_log=[],
        lot_size=10,
        instrument_uid="uid",
        startup="checking",
        cash="500",
        cash_locked="0",
        cash_total="500",
        startup_state=recovery_state(uid, "0", [], ("500", "0", "500")),
        feed={"cash_available": True},
    )
    c = dict(
        env="production" if event == "disabled" else "sandbox",
        accounts=[dict(id="123", access="ACCOUNT_ACCESS_LEVEL_FULL_ACCESS")],
    )

    async def observe(account):
        assert account == "123"
        if event == "offline":
            raise TimeoutError()
        if event == "pause":
            api.rt.commands.request(
                api.db, uid, dict(id=str(uuid.uuid4()), op="pause", at=1)
            )
        if event == "changed":
            node["startup_state"] = "b" * 64
        return dict(
            positions=[],
            cash=dict(money=[dict(currency="rub", units="500")], blocked=[]),
            brokerOrders=[dict(instrumentUid="uid", orderId="outside")]
            if event == "order"
            else [],
        )

    monkeypatch.setattr(
        api.rt, "connection", lambda k: (c, SimpleNamespace(overview=observe))
    )
    monkeypatch.setattr(api.rt, "state", tmp_path)
    monkeypatch.setattr(
        api.rt, "lookup", lambda run: node.copy() if run == uid else None
    )
    (tmp_path / uid).mkdir()
    check = Startup(uid, tmp_path / uid)
    initial = node["startup_state"]
    assert check.poll(initial) == "checking"
    asyncio.run(api.check_startup(uid))
    expected = {
        "normal": "matched",
        "order": "orders",
        "pause": "interrupted",
        "offline": "unavailable",
        "changed": "changed",
        "disabled": "interrupted",
    }
    assert check.poll(initial) == expected[event]


@pytest.mark.parametrize(
    "verdict",
    ["matched", "orders", "cash", "interrupted", "scheduled", "cancel_schedule"],
)
def test_native_startup_via_command(monkeypatch, verdict):
    """Only the account data and the destination execution adapter are simulated."""
    import asyncio
    import json
    import subprocess
    import time
    from types import SimpleNamespace

    if "russian" not in api.rt.engines():
        pytest.skip("local fork interpreter unavailable")
    scheduled = verdict in ("scheduled", "cancel_schedule")
    if scheduled:
        from datetime import datetime, timedelta

        # Run the real wall-clock wait without rounding up to the next full minute.
        class Soon(datetime):
            @classmethod
            def strptime(cls, text, fmt):
                return datetime.now(api.rt.msk) + timedelta(seconds=6)

        monkeypatch.setattr(api.rt, "datetime", Soon)
    account = "startup-" + uuid.uuid4().hex
    directory = api.profiles.path(api.rt.state, "Sandbox", account)
    directory.mkdir(parents=True)
    (directory / "postgres.json").write_text("{}")

    async def share(symbol):
        return json.loads(Path("tests/paper.json").read_text())["share"]

    calls = []
    release = False
    external = False

    async def overview(requested):
        assert requested == account
        calls.append(requested)
        if scheduled:
            assert time.time() >= due
        while verdict == "interrupted" and not release:
            await asyncio.sleep(0.05)
        return dict(
            positions=[],
            cash=dict(
                money=[
                    dict(currency="rub", units="300000", nano=int(verdict == "cash"))
                ],
                blocked=[],
            ),
            brokerOrders=[dict(orderId="external", instrumentUid="sber")]
            if verdict == "orders" or external
            else [],
        )

    broker = SimpleNamespace(
        share=share, overview=overview, token="startup-fixture", sandbox=True
    )
    config = dict(
        env="sandbox",
        accounts=[dict(id=account, access="ACCOUNT_ACCESS_LEVEL_FULL_ACCESS")],
    )
    monkeypatch.setattr(api.rt, "connection", lambda _: (config, broker))
    add = api.rt.add_run
    monkeypatch.setattr(
        api.rt,
        "add_run",
        lambda rec: add(dict(rec, instrument_uid="sber", lot_size=10)),
    )

    def isolated(args, **kw):
        assert args[-1].name == "launch.py"
        return subprocess.Popen(
            [*args[:-1], Path("tests/startup_node.py").resolve()], **kw
        )

    monkeypatch.setattr(
        api.rt,
        "subprocess",
        SimpleNamespace(
            Popen=isolated, PIPE=subprocess.PIPE, DEVNULL=subprocess.DEVNULL
        ),
    )
    with client:
        assert login().status_code == 200
        res = post(
            "start",
            mode="Sandbox",
            account=account,
            connection="fixture",
            strategy="0",
            manual=True,
            begin="2030-01-01T10:00" if scheduled else "",
        )
        assert res.status_code == 200, res.text
        uid = res.json()["id"]
        proc = api.rt.processes[uid]
        try:
            if scheduled:
                due = res.json()["start_at"]
                for _ in range(90):
                    run = api.rt.lookup(uid)
                    if run.get("startup") == "scheduled":
                        break
                    time.sleep(0.05)
                assert run["startup"] == "scheduled" and run["phase"] == "paused"
                assert not calls and run["remaining_ms"] > 0
                assert post("resume", run=uid).status_code == 409
                if verdict == "cancel_schedule":
                    assert post("pause", run=uid).status_code == 200
                else:
                    external = True
            if verdict == "interrupted":
                for _ in range(100):
                    if calls:
                        break
                    time.sleep(0.05)
                assert calls == [account]
                assert post("resume", run=uid).status_code == 409
                assert post("pause", run=uid).status_code == 200
                release = True
            for _ in range(120):
                run = api.rt.lookup(uid)
                if (
                    run.get("startup") not in (None, "checking", "scheduled")
                    or proc.poll() is not None
                ):
                    break
                time.sleep(0.1)
            assert calls == ([] if verdict == "cancel_schedule" else [account]), run
            expected = {"scheduled": "orders", "cancel_schedule": "interrupted"}.get(
                verdict, verdict
            )
            assert run["startup"] == expected, run
            if verdict == "cancel_schedule":
                assert (
                    post(
                        "resume", run=uid, recovery_state=run["recovery_state"]
                    ).status_code
                    == 409
                )
                assert not calls
            extra = verdict != "matched"
            assert run["phase"] == ("paused" if extra else "running")
            assert run["recovery"] is extra and not run["orders"]
            if extra:
                assert post("resume", run=uid).status_code == 409
            assert post("stop", run=uid).status_code == 200
            assert proc.wait(8) == 0
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            api.rt.processes.pop(uid, None)


def test_comparison_rejects_missing_or_incomplete_runs(monkeypatch):
    url = path + "comparison?run=test"
    assert client.get(url).status_code == 401
    login()
    assert client.get(url).status_code == 409
    rec = dict(mode="Training", phase="done", id="test")
    monkeypatch.setattr(api.rt, "lookup", lambda run: rec)
    assert client.get(url).status_code == 409
    rec.update(mode="Backtest", phase="running")
    assert client.get(url).status_code == 409
    rec.update(phase="done")
    assert client.get(url).status_code == 409


def test_promote_snapshot_and_version_conflicts(monkeypatch, tmp_path):
    import hashlib

    login()
    uid = str(uuid.uuid4())
    window = ["2026-08-17", "2026-08-28"]
    plugin = tmp_path / "example.py"
    plugin.write_text("# original")
    monkeypatch.setattr(api.rt, "plugins", lambda: {"example": plugin})
    base = dict(api.rt.defaults[0], version=7, plugin="example")
    winner = dict(fast=5, slow=20)
    run = dict(
        mode="Backtest",
        phase="running",
        strategy=base,
        optimize=True,
        engine="russian",
        selection=dict(winner=winner, test=window),
        code=hashlib.sha256(plugin.read_bytes()).hexdigest(),
        result=dict(signal=base["signal"], window=window, **winner),
    )
    monkeypatch.setattr(api.rt, "lookup", lambda key: run if key == uid else None)
    args = dict(run=uid, name="From report")
    assert post("promote", **args).status_code == 409
    run["phase"] = "done"
    assert post("promote", config=base, **args).status_code == 409
    run["result"]["fast"] = 8
    assert post("promote", **args).status_code == 409
    run["result"]["fast"] = 5
    saved = post("promote", **args).json()
    assert saved["fast"] == 5 and saved["slow"] == 20 and saved["version"] == 1
    assert (
        saved["tested"]["source_version"] == 7 and saved["tested"]["window"] == window
    )
    assert saved["tested"]["synthetic"] and saved["id"] != base["id"]
    plugin.write_text("# edited")
    assert post("promote", **args).status_code == 409
    monkeypatch.setattr(api.rt, "engines", lambda: {"russian": "unused"})
    assert "Код модуля" in post("start", strategy=saved["id"]).text
    edited = post("strategy", config=dict(saved, fast=6)).json()
    assert "tested" not in edited and edited["version"] == 2
    assert post("strategy", config=saved).status_code == 409
    assert (
        "Версия стратегии"
        in post("start", strategy=saved["id"], strategy_version=1).text
    )


def test_limits_compare_and_set_and_live_review(monkeypatch):
    login()
    original = get("risk", api.rt.risk_defaults)
    changed = dict(original, gross=original["gross"] + 100)
    code = fresh_code()
    assert (
        post("risk", risk=changed, expected_risk=original, code=code).status_code == 200
    )
    assert client.get(path + "state").json()["risk"] == changed
    launched = []

    async def fake_start(q, require_session):
        launched.append(q.expected_risk.model_dump())
        return dict(mode="Live", recovery=True)

    monkeypatch.setattr(api.rt, "start", fake_start)

    def confirmed(op, **payload):
        put("last", 0)
        return post(op, code=fresh_code(), **payload)

    try:
        assert (
            confirmed("risk", risk=original, expected_risk=original).status_code == 409
        )
        assert confirmed("risk", risk=original).status_code == 409
        assert confirmed("start", mode="Live", strategy="0").status_code == 409
        for field in changed:
            stale = dict(changed)
            stale[field] += 1
            r = confirmed(
                "start", mode="Live", strategy="0", expected_risk=stale, risk=changed
            )
            assert r.status_code == 409 and "Лимиты изменились" in r.text
        assert not launched and get("risk") == changed
        assert (
            confirmed(
                "start", mode="Live", strategy="0", expected_risk=changed
            ).status_code
            == 200
        )
        assert launched == [changed]
    finally:
        put("risk", original)


def test_storage_api_and_configured_reserve(monkeypatch):
    assert client.get(path + "storage").status_code == 401
    login()
    scan = client.get(path + "storage").json()
    assert scan["groups"]["database"] > 0 and "deck.db" not in repr(scan)
    assert client.get(path + "storage").json() == scan
    monkeypatch.setattr(api.rt, "DISK_RESERVE_MIB", 2**40)
    assert client.get(path + "state").json()["system"]["storage"]["blocked"]
    for mode in ("Training", "Backtest", "Data", "Sandbox", "Paper"):
        result = post("start", strategy="0", mode=mode)
        assert result.status_code == 409 and "Дисковый резерв" in result.text
    assert not api.rt.page()["runs"]


def test_storage_monitor_retries_and_continues(monkeypatch, caplog):
    import asyncio
    import sqlite3
    from types import SimpleNamespace

    calls = []

    async def tick(_):
        if len(calls) >= 12:
            raise asyncio.CancelledError

    def supervise():
        calls.append("pulse")
        if len(calls) < 9:
            raise sqlite3.OperationalError("private path")

    monkeypatch.setattr(api, "asyncio", SimpleNamespace(sleep=tick))
    monkeypatch.setattr(api.rt, "supervise", supervise)
    monkeypatch.setattr(api.rt, "reap", lambda: calls.append("reap"))
    monkeypatch.setattr(api.rt, "protect_research", lambda: calls.append("protect"))
    monkeypatch.setattr(api, "clean_backup", lambda: calls.append("clean"))
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(api.monitor())
    assert calls == ["pulse", "reap", "protect", "clean"] * 3
    assert (
        "private path" not in caplog.text and caplog.text.count("OperationalError") == 1
    )


def test_brief_disk_pressure_invalidates_previous_live_permit(monkeypatch, tmp_path):
    from deck.supervision import Supervisor

    rt = api.rt
    monkeypatch.setattr(rt, "state", tmp_path)
    monkeypatch.setattr(rt, "epoch", "original")
    monkeypatch.setattr(rt, "disk_interrupted", False)
    monkeypatch.setattr(rt, "lookup", lambda uid: dict(phase="running"))
    monkeypatch.setenv("DECK_LIVE", "1")
    uid = str(uuid.uuid4())
    work = tmp_path / uid
    work.mkdir()
    rt.add_run(
        dict(id=uid, mode="Live", account="simulation", strategy=dict(symbol="SBER"))
    )
    watcher = Supervisor(rt.epoch, work)
    rt.supervise()
    assert watcher.check()
    monkeypatch.setattr(rt, "DISK_RESERVE_MIB", 2**40)
    rt.supervise()
    assert not (work / "permit").exists()
    monkeypatch.setattr(rt, "DISK_RESERVE_MIB", 0)
    rt.supervise()
    assert not watcher.check() and watcher.review and watcher.available


def test_replay_authenticated_pages(monkeypatch, tmp_path):
    import json

    from footprint import seed

    monkeypatch.setattr(api.rt, "state", tmp_path)
    monkeypatch.setattr(api, "state", tmp_path)
    rows = seed(tmp_path, 1)
    put("runs", rows)
    api.rt.migrate()
    uid = rows[0]["id"]
    url = path + "replay?run=" + uid
    assert client.get(url).status_code == 401
    login()
    assert client.get(path + "replay?run=absent").status_code == 409
    assert client.get(url).json()["records"] == []
    log = tmp_path / uid / "history.jsonl"
    log.write_text(
        "".join(
            json.dumps(
                dict(
                    time=i,
                    message="Evaluation",
                    evaluation=dict(reason="submitted" if i % 2 else "wait"),
                )
            )
            + "\n"
            for i in range(500)
        )
    )
    data = client.get(url + "&kind=orders").json()
    assert len(data["records"]) == 200 and data["records"][0]["time"] == 101
    older = (
        url + f"&kind=orders&before={data['before']}&generation={data['generation']}"
    )
    assert client.get(older).json()["records"][-1]["time"] == 99
    assert client.get(url + "&before=2").status_code == 409
    other = tmp_path / "fresh"
    other.write_bytes(log.read_bytes())
    other.replace(log)
    assert client.get(older).status_code == 409


def test_data_extension_cannot_claim_different_venue_source_or_execution(
    monkeypatch, tmp_path
):
    from deck import adapters

    monkeypatch.setenv("DECK_CSV_DIR", str(tmp_path))
    spec = adapters.registry("")["csv_moex"]
    monkeypatch.setitem(adapters.adapters, "csv_moex", spec)
    login()
    assert (
        post(
            "key",
            adapter="csv_moex",
            env="public",
            name="CSV",
            code=fresh_code(),
        ).status_code
        == 200
    )
    key = client.get(path + "state").json()["keys"][0]
    params = dict(
        mode="Data",
        source="csv_moex",
        strategy="0",
        connection=key["id"],
        revision=key["revision"],
    )
    for changes in (
        dict(mode="Paper"),
        dict(mode="Sandbox"),
        dict(mode="Shadow"),
        dict(source="MOEX"),
        dict(source="TBank"),
        dict(source="csv_xnas"),
        dict(venue="XNAS", engine="standard"),
    ):
        assert post("start", **(params | changes)).status_code == 409
    put("last", 0)
    assert (
        post(
            "start",
            **(
                params
                | dict(
                    mode="Live",
                    code=fresh_code(),
                    expected_risk=api.rt.risk_defaults,
                )
            ),
        ).status_code
        == 409
    )
    assert not api.rt.page()["runs"]


def test_external_paper_routing(monkeypatch, tmp_path):
    from deck import adapters

    endpoint = str(tmp_path / "private.sock")
    monkeypatch.setenv("DECK_PAPER_SOCKET", endpoint)
    local = adapters.registry("")["local_feed"]
    monkeypatch.setitem(adapters.adapters, "local_feed", local)
    login()
    assert (
        post(
            "key", adapter="local_feed", env="public", name="Paper", code=fresh_code()
        ).status_code
        == 200
    )
    snapshot = client.get(path + "state")
    assert endpoint not in snapshot.text
    connection = snapshot.json()["keys"][0]
    params = dict(
        strategy="0", connection=connection["id"], revision=connection["revision"]
    )
    for mode in ("Data", "Sandbox", "Shadow", "Paper"):
        assert post("start", mode=mode, **params).status_code == 409
    put("last", 0)
    monkeypatch.setenv("DECK_LIVE", "1")
    assert (
        post(
            "start",
            mode="Live",
            code=fresh_code(),
            expected_risk=get("risk", api.rt.risk_defaults),
            **params,
        ).status_code
        == 409
    )
    assert not api.rt.page()["runs"]
    run = dict(
        mode="Paper",
        id="sample",
        phase="running",
        stream={"connected": True},
        feed={"state": "fresh"},
        price_step="0.05",
        lot_size=10,
        ask="300.05",
        bid="300.00",
    )
    for price, qty, word in (("300.01", 10, "шагу"), ("300.00", 15, "лоту")):
        with pytest.raises(api.HTTPException) as err:
            api.rt.send(
                api.Command(id=str(uuid.uuid4()), op="buy", price=price, qty=qty), run
            )
        assert word in err.value.detail


def test_order_archive_filters():
    import json
    from datetime import date

    from deck.order_archive import midnight

    url = path + "order-archive"
    assert client.get(url).status_code == 401
    login()
    uid = str(uuid.uuid4())
    api.rt.add_run(
        dict(
            id=uid,
            mode="Paper",
            strategy=dict(id=uid, symbol="SBER", name="Bot", version=1),
        )
    )
    start = midnight(date(2026, 1, 1))
    assert start == 1767214800000000000
    for i, ns in enumerate(
        [
            start - 1,
            start,
            start + 86400 * 10**9 - 1,
            start + 86400 * 10**9,
            start,
            start,
        ]
    ):
        data = dict(
            id=str(i),
            created=str(ns),
            status="CANCELED" if i != 4 else "FILLED",
            side="BUY" if i != 5 else "SELL",
        )
        api.db.execute(
            """INSERT INTO order_archive(run,client,origin,observed,data,candles,filled)
                        VALUES(?,?,'robot',0,?,'[]',?)""",
            (uid, str(i), json.dumps(data), int(i != 2)),
        )
    filters = dict(
        run=uid,
        symbol="sber",
        start="2026-01-01",
        end="2026-01-01",
        status="CANCELED",
        side="BUY",
    )

    def ids(**kw):
        response = client.get(url, params=filters | kw)
        assert response.status_code == 200, response.text
        return [r["order_log"][0]["id"] for r in response.json()["rows"]]

    assert ids(run="", strategy=uid, strategy_version=1) == ["2", "1"]
    assert ids(strategy=uid, strategy_version=2) == []
    assert ids(strategy="another") == []
    assert client.get(url, params=dict(strategy_version=0)).status_code >= 400
    assert ids() == ["2", "1"]
    assert ids(executed=True) == ["1"]
    assert ids(symbol="GAZP") == []
    assert ids(status="FILLED") == ["4"]
    assert ids(side="SELL") == ["5"]
    assert client.get(url, params=filters | dict(end="2025-12-31")).status_code == 409
    assert client.get(url, params=dict(side="unknown")).status_code >= 400


def test_external_alerts_aggregate_nonbrowser_failures(monkeypatch, tmp_path):
    import json

    from deck import alerts

    monkeypatch.setenv("DECK_WATCH_DIR", str(tmp_path))
    uid = str(uuid.uuid4())
    api.rt.add_run(
        dict(
            id=uid,
            mode="Live",
            account="never-publish",
            pid=0,
            strategy=dict(symbol="SBER", name="Bot", version=1),
        )
    )
    directory = api.state / uid
    directory.mkdir()
    (directory / "status.json").write_text(
        json.dumps(dict(phase="failed", error="never-publish"))
    )
    api.rt.watch_health()
    assert "Live.failed" in alerts.current(tmp_path)
    assert "never-publish" not in (tmp_path / "health.json").read_text()
    api.rt.watch_health()
    assert "Live.failed" in alerts.current(tmp_path)
    alerts.write(tmp_path / "watch.json", pending=True, sent=1, url="never-publish")
    assert client.get(path + "state").status_code == 401
    login()
    info = client.get(path + "state").json()["system"]["alerts"]
    assert info["pending"] and info["online"] and "never-publish" not in repr(info)


def test_sandbox_observation_selection():
    url = path + "observation?strategy=0"
    assert client.get(url).status_code == 401
    login()
    assert client.get(url).json() == dict(run=None)
    for i, (mode, manual) in enumerate(
        [("Sandbox", False), ("Sandbox", False), ("Sandbox", True), ("Live", False)]
    ):
        uid = str(uuid.uuid4())
        if i == 1:
            wanted = uid
        api.rt.add_run(
            dict(
                id=uid,
                mode=mode,
                manual=manual,
                pid=0,
                account="222",
                strategy=api.rt.defaults[0],
                risk=api.rt.risk_defaults,
            )
        )
    data = client.get(url).json()
    assert data["run"] == wanted and data["stats"] is None
    assert data["same_strategy"] and data["same_risk"] and not data["same_engine"]
    assert client.get(url + "&run=" + uid).status_code == 409
    assert client.get(path + "observation?run=" + uid).json()["mode"] == "Live"


def sandbox_fixture():
    login()
    put(
        "keys",
        [
            dict(
                id="bank",
                revision="r1",
                name="Bank",
                env="sandbox",
                accounts=[],
                secret=seal("test-only"),
            )
        ],
    )
    return dict(connection="bank", mode="Sandbox", revision="r1")


def test_sandbox_account_lifecycle(monkeypatch):
    cfg = sandbox_fixture()
    calls = []

    async def call(self, method, **body):
        assert self.url.startswith("https://sandbox-invest-public-api.tbank.ru/")
        calls.append((method, body))
        if method == "SandboxService/OpenSandboxAccount":
            return {"accountId": "acct-1"}
        if method == "SandboxService/GetSandboxAccounts":
            return {
                "accounts": [
                    dict(
                        id="acct-1",
                        name="Demo",
                        status="ACCOUNT_STATUS_OPEN",
                        accessLevel="ACCOUNT_ACCESS_LEVEL_FULL_ACCESS",
                        secret="redact",
                    ),
                    dict(id="old", status="ACCOUNT_STATUS_CLOSED"),
                ]
            }
        if method == "SandboxService/SandboxPayIn":
            return dict(balance=dict(currency="rub", units="100000", nano=250000000))
        raise AssertionError(method)

    monkeypatch.setattr(TBank, "call", call)
    opening = dict(
        **cfg, op="sandbox_open", id=str(uuid.uuid4()), name="Demo", confirm="Demo"
    )
    assert post("sandbox_open", **cfg, name="Demo", confirm="Demo").status_code == 403
    assert not calls
    opening["code"] = fresh_code()
    answer = client.post(path + "command", json=opening)
    assert answer.status_code == 200, answer.text
    assert client.post(path + "command", json=opening).status_code == 409
    assert calls == [("SandboxService/OpenSandboxAccount", {"name": "Demo"})]
    assert post("sandbox_refresh", **cfg).json() == {"count": 1}
    data = client.get(path + "state").json()["keys"][0]
    assert "test-only" not in repr(data) and "redact" not in repr(data)
    assert data["accounts"] == [
        dict(id="acct-1", name="Demo", access="ACCOUNT_ACCESS_LEVEL_FULL_ACCESS")
    ]
    assert data["sandbox_result"] == answer.json()
    assert data["revision"] != "r1"
    payment = dict(
        **cfg, previous=opening["id"], account="acct-1", confirm="acct-1", rubles=100000
    )
    assert post("sandbox_fund", **payment, code=opening["code"]).status_code == 403
    monkeypatch.setattr(api, "verify", lambda _: api.fails.pop())
    assert post("sandbox_fund", **payment).status_code == 409
    payment["revision"] = data["revision"]
    paid = post("sandbox_fund", **payment)
    assert paid.status_code == 200, paid.text
    assert paid.json()["balance"] == "100000.25"
    assert calls[-1] == (
        "SandboxService/SandboxPayIn",
        dict(accountId="acct-1", amount=dict(currency="rub", units="100000", nano=0)),
    )
    assert post("sandbox_fund", **payment).status_code == 409
    assert len(calls) == 4


def test_sandbox_defenses(monkeypatch):
    cfg = sandbox_fixture()
    monkeypatch.setattr(api, "verify", lambda _: api.fails.pop())
    requests = []

    async def call(self, method, **body):
        requests.append(method)
        raise api.HTTPException(502, "secret broker detail")

    monkeypatch.setattr(TBank, "call", call)
    entry = get("keys")[0]
    payload = dict(cfg, name="New", confirm="New")
    for override in [
        dict(env="production"),
        dict(mode="Live"),
        dict(confirm="Other"),
        dict(token="override"),
        dict(adapter="moex"),
    ]:
        assert post("sandbox_open", **(payload | override)).status_code == 409
    put("keys", [dict(entry, env="production")])
    assert post("sandbox_open", **payload).status_code == 409
    assert post("sandbox_refresh", **cfg).status_code == 409
    put("keys", [entry])
    assert not requests
    lost = post("sandbox_open", **payload)
    assert lost.status_code == 502 and "secret broker detail" not in lost.text
    result = get("keys")[0]["sandbox_result"]
    assert result["status"] == "unknown"
    assert post("sandbox_open", **payload, previous=result["id"]).status_code == 409
    assert len(requests) == 1


def test_sandbox_funding_guard(monkeypatch):
    cfg = sandbox_fixture()
    monkeypatch.setattr(api, "verify", lambda _: api.fails.pop())
    account = dict(id="77", access="ACCOUNT_ACCESS_LEVEL_FULL_ACCESS", name="Name")
    put("keys", [dict(get("keys")[0], accounts=[account])])
    cfg.update(account="77", confirm="77", rubles=10)
    calls = []

    async def list_accounts(self):
        calls.append("read")
        return [dict(account, access="ACCOUNT_ACCESS_LEVEL_READ_ONLY")]

    monkeypatch.setattr(TBank, "accounts", list_accounts)

    async def blocked(*args, **kw):
        raise AssertionError("Unexpected broker mutation")

    monkeypatch.setattr(TBank, "call", blocked)
    for patch in [
        dict(confirm="88"),
        dict(account="88", confirm="88"),
        dict(rubles=0),
        dict(rubles=1.5),
        dict(rubles=True),
        dict(rubles=10**9 + 1),
    ]:
        assert post("sandbox_fund", **(cfg | patch)).status_code in (409, 422)
    monkeypatch.setattr(
        api.rt, "runs", lambda: [dict(mode="Sandbox", account="77", phase="paused")]
    )
    assert post("sandbox_fund", **cfg).status_code == 409
    assert not calls
    monkeypatch.setattr(api.rt, "runs", lambda: [])
    assert post("sandbox_fund", **cfg).status_code == 409
    assert calls == ["read"]


def test_sandbox_fund_wire_and_lost_response(monkeypatch):
    import httpx

    cfg = sandbox_fixture()
    monkeypatch.setattr(api, "verify", lambda _: api.fails.pop())
    put(
        "keys",
        [
            dict(
                get("keys")[0],
                accounts=[
                    dict(
                        id="77",
                        access="ACCOUNT_ACCESS_LEVEL_FULL_ACCESS",
                        name="Sandbox",
                    )
                ],
            )
        ],
    )
    cfg.update(account="77", confirm="77", rubles=900)
    sent = []

    async def transport(self, url, json, headers):
        prefix = "https://sandbox-invest-public-api.tbank.ru/rest/tinkoff.public.invest.api.contract.v1.SandboxService/"
        assert url.startswith(prefix) and headers == {
            "Authorization": "Bearer test-only"
        }
        if url == prefix + "GetSandboxAccounts":
            return httpx.Response(
                200,
                request=httpx.Request("POST", url),
                json=dict(
                    accounts=[
                        dict(
                            id="77",
                            accessLevel="ACCOUNT_ACCESS_LEVEL_FULL_ACCESS",
                            status="ACCOUNT_STATUS_OPEN",
                        )
                    ]
                ),
            )
        assert url == prefix + "SandboxPayIn"
        sent.append(json)
        raise httpx.ReadTimeout("fake disconnect")

    monkeypatch.setattr(httpx.AsyncClient, "post", transport)
    assert post("sandbox_fund", **cfg).status_code == 502
    state = client.get(path + "state").json()["keys"][0]
    receipt = state["sandbox_result"]
    assert receipt["status"] == "unknown" and receipt["account"] == "77"
    assert sent == [
        dict(accountId="77", amount=dict(units="900", nano=0, currency="rub"))
    ]
    assert post("sandbox_fund", **cfg, checked=True).status_code == 409
    assert post("sandbox_fund", **cfg, previous=receipt["id"]).status_code == 409
    assert (
        post(
            "sandbox_refresh", connection="bank", revision="r1", mode="Sandbox"
        ).status_code
        == 200
    )
    assert len(sent) == 1 and get("keys")[0]["sandbox_result"] == receipt


def test_sandbox_logout_before_payment(monkeypatch):
    cfg = sandbox_fixture()
    account = dict(id="77", access="ACCOUNT_ACCESS_LEVEL_FULL_ACCESS", name="Name")
    put("keys", [dict(get("keys")[0], accounts=[account])])

    async def accounts(self):
        api.sessions.clear()
        return [account]

    async def reject(*args, **kwargs):
        raise AssertionError("Session expired before payment")

    monkeypatch.setattr(TBank, "accounts", accounts)
    monkeypatch.setattr(TBank, "call", reject)
    result = post(
        "sandbox_fund", **cfg, account="77", confirm="77", rubles=10, code=fresh_code()
    )
    assert result.status_code == 401
    assert "sandbox_result" not in get("keys")[0]


@pytest.mark.parametrize(
    "env,mode,method",
    [
        ("sandbox", "Sandbox", "SandboxService/GetSandboxOrderState"),
        ("production", "Live", "OrdersService/GetOrderState"),
    ],
)
def test_broker_order_state(monkeypatch, env, mode, method):
    import json

    uid = str(uuid.uuid4())
    url = path + "order-state"
    params = dict(run=uid, client_id="C1", venue="V1")
    assert client.get(url, params=params).status_code == 401
    login()
    rec = dict(
        id=uid, mode=mode, connection="link", account="22", strategy=dict(symbol="SBER")
    )
    api.rt.add_run(rec)
    profile = dict(id="link", env=env, accounts=[dict(id="22")], secret=seal("test"))
    order = dict(
        id="C1",
        venue_id="V1",
        side="BUY",
        qty="100",
        filled="100",
        status="FILLED",
        price="250.00",
        events=[
            dict(
                kind="OrderFilled",
                venue_order_id="V1",
                trade_id="T1",
                last_qty="100",
                last_px="249.99",
                journal_fee=dict(state="final", amount="2.01 RUB"),
            )
        ],
    )
    directory = api.state / uid
    directory.mkdir()
    status = directory / "status.json"
    snapshot = dict(phase="stopped", lot_size=10, instrument_uid="uid", order_log=[])
    status.write_text(json.dumps(snapshot))
    api.db.execute(
        """INSERT INTO order_archive(run,client,venue,origin,observed,data,candles,filled)
    VALUES(?,'C1','V1','robot',1,?,'[]',1)""",
        (uid, json.dumps(order)),
    )
    calls = []
    answer = dict(
        orderId="V1",
        instrumentUid="uid",
        direction="ORDER_DIRECTION_BUY",
        lotsRequested="10",
        lotsExecuted="10",
        initialSecurityPrice=dict(currency="rub", units="250"),
        executionReportStatus="EXECUTION_REPORT_STATUS_FILL",
        extra="private",
        stages=[
            dict(
                tradeId="T1",
                quantity="10",
                price=dict(currency="rub", units="249", nano=990000000),
            )
        ],
        executedCommission=dict(currency="rub", units="2", nano=10000000),
    )

    async def reply(self, operation, **body):
        calls.append((operation, body))
        return answer

    monkeypatch.setattr(TBank, "call", reply)
    for wrong in [
        dict(accounts=[]),
        dict(env="production" if env == "sandbox" else "sandbox"),
    ]:
        put("keys", [profile | wrong])
        assert client.get(url, params=params).status_code == 409
    put("keys", [profile])
    for wrong in [dict(venue="other"), dict(client_id="other"), dict(run="missing")]:
        assert client.get(url, params=params | wrong).status_code == 409
    assert not calls
    response = client.get(url, params=params)
    assert response.status_code == 200, response.text
    assert response.json()["result"] == "same"
    executions = response.json()["executions"]
    assert executions["result"] == "same" and executions["fee"]["result"] == "same"
    assert executions["rows"][0]["broker"] == dict(qty="100", price="249.99")
    assert "private" not in response.text
    assert calls == [
        (
            method,
            dict(accountId="22", orderId="V1", orderIdType="ORDER_ID_TYPE_EXCHANGE"),
        )
    ]
    status.write_text(
        json.dumps(
            snapshot
            | dict(order_log=[order | dict(filled="40", status="PARTIALLY_FILLED")])
        )
    )
    result = client.get(url, params=params).json()
    assert result["executions"]["result"] == "unverified"
    assert result["differences"] == ["status", "filled"]
    assert result["broker"]["filled_shares"] == "100"
    answer["orderId"] = "wrong"
    assert client.get(url, params=params).status_code == 409
    answer["orderId"] = "V1"
    answer.pop("instrumentUid")
    assert client.get(url, params=params).json()["broker"]["filled_shares"] is None


@pytest.mark.parametrize("mode", ["Live", "Sandbox"])
def test_price_confirmation_before_totp(monkeypatch, mode):
    login()
    uid = str(uuid.uuid4())
    node = dict(
        id=uid,
        mode=mode,
        phase="running",
        bid="250",
        ask="251",
        feed=dict(state="fresh"),
        trade_state="a" * 64,
    )
    monkeypatch.setattr(api.rt, "lookup", lambda _: node)
    sent = []
    monkeypatch.setattr(api.rt, "send", lambda q, r: sent.append(q.op))
    code = fresh_code()
    for op in ["buy", "sell", "replace", "close"]:
        for stale in ["", "b" * 64]:
            result = post(
                op, run=uid, trade_state=stale, code=code, price="251", qty=10
            )
            assert result.status_code == 409 and "позиция" in result.json()["detail"]
            assert get("last") == 0 and not sent
    assert (
        post(
            "close",
            run=uid,
            trade_state=node["trade_state"],
            code=fresh_code(),
            price="250",
        ).status_code
        == 200
    )
    assert sent == ["close"]


def test_conditional_state(monkeypatch, tmp_path):
    from footprint import seed as seed_archive

    from deck import runtime as rt
    from deck import updates

    url = path + "state?compact=1"
    assert client.get(url).status_code == 401
    login()
    monkeypatch.setattr(rt, "state", tmp_path)
    records = seed_archive(tmp_path, 35)
    put("runs", records)
    rt.migrate()
    initial = client.get(url)
    assert initial.status_code == 200 and "x-deck-session-ms" in initial.headers
    first = initial.json()
    headers = {"X-Deck-State": first["_versions"]}
    delta = client.get(url, headers=headers)
    assert delta.headers["cache-control"] == "no-store"
    assert len(delta.content) < len(initial.content)
    assert "audit" not in delta.json() and "keys" in delta.json()
    assert all(r.get("_reuse") == "history" for r in delta.json()["runs"])
    plain = client.get(path + "state", headers=headers).json()
    assert "_versions" not in plain and plain["runs"] == first["runs"]
    assert plain["audit"] == first["audit"]
    page = client.get(url + "&before=" + str(first["before"]), headers=headers).json()
    assert len(page["runs"]) == 10 and all("strategy" in r for r in page["runs"])
    detail = client.get(url + "&detail=" + records[0]["id"], headers=headers).json()
    assert len(detail["runs"][0]["order_log"]) == 12
    api.audit("changed")
    changed = client.get(url, headers=headers).json()
    assert changed["audit"][0][2] == "changed"
    monkeypatch.setattr(updates, "_KEY", b"new-process")
    refreshed = client.get(url, headers=headers).json()
    assert refreshed["runs"] == first["runs"] and refreshed["audit"] == changed["audit"]
    api.sessions.clear()
    assert client.get(url, headers=headers).status_code == 401


def test_saved_strategy_history_and_restore(monkeypatch, tmp_path):
    previous = api.rt.strategies()
    name = str(uuid.uuid4())
    initial = dict(api.rt.defaults[0], id=name)
    put("strategies", [initial, *previous])
    params = dict(strategy=name)
    assert client.get(path + "strategy-versions", params=params).status_code == 401
    login()
    try:
        active = initial
        for fast in range(9, 22):
            response = post("strategy", config=dict(active, fast=fast))
            assert response.status_code == 200
            active = response.json()
        assert active["version"] == 14
        page = client.get(path + "strategy-versions", params=params).json()
        assert [row["version"] for row in page["rows"]] == list(range(14, 2, -1))
        older = client.get(
            path + "strategy-versions", params=dict(params, before=page["next"])
        ).json()
        assert older["next"] == 0 and older["rows"][-1] == initial
        assert older["rows"][0]["fast"] == 9
        args = dict(strategy=name, source_version=1, strategy_version=14)
        assert post("restore_strategy", config=initial, **args).status_code == 409
        assert (
            post("restore_strategy", **dict(args, source_version=14)).status_code == 409
        )
        assert (
            post("restore_strategy", **dict(args, strategy="unknown")).status_code
            == 409
        )
        saved = post("restore_strategy", **args).json()
        assert saved["version"] == 15 and saved["restored_from"] == 1
        assert saved["fast"] == 8 and saved["saved_at"] > 0
        assert get(f"version:{name}:14") == active
        assert get(f"version:{name}:1") == initial
        assert get("strategies")[0] == saved
        assert post("restore_strategy", **args).status_code == 409
        assert not api.rt.page()["runs"]
        module = tmp_path / "local.py"
        module.write_text("# approved")
        monkeypatch.setattr(api.rt, "plugins", lambda: {"local": module})
        linked = post("strategy", config=dict(saved, plugin="local")).json()
        assert linked["version"] == 16 and linked["module_hash"]
        module.write_text("# changed")
        with pytest.raises(api.HTTPException):
            api.rt.strategy_plugin(linked)
        again = post("strategy", config=dict(linked, plugin="")).json()
        restore = dict(
            strategy=name, source_version=16, strategy_version=again["version"]
        )
        assert post("restore_strategy", **restore).status_code == 409
        module.write_text("# approved")
        assert (
            post("restore_strategy", **restore).json()["module_hash"]
            == linked["module_hash"]
        )
    finally:
        put("strategies", previous)


def test_protocol_mismatch_rejected_before_command_dispatch(monkeypatch):
    login()
    assert client.get(path + "state").headers[api.protocol_header] == api.protocol

    def forbidden(*args):
        pytest.fail("stale command reached execute")

    monkeypatch.setattr(api, "execute", forbidden)
    for supplied in ([], ["0"], [api.protocol, "0"], [api.protocol, api.protocol]):
        uid = str(uuid.uuid4())
        request = client.build_request(
            "POST",
            path + "command",
            json=dict(id=uid, op="start", mode="Live", strategy="0"),
        )
        del request.headers[api.protocol_header]
        if supplied:
            request.headers.update([(api.protocol_header, v) for v in supplied])
        res = client.send(request)
        assert (
            res.status_code == 409 and res.headers[api.protocol_header] == api.protocol
        )
        assert not api.db.execute("SELECT 1 FROM audit WHERE id=?", (uid,)).fetchone()


def test_alert_test_owner_confirmation_and_throttle(tmp_path, monkeypatch):
    from deck import alerts, watch

    monkeypatch.setenv("DECK_WATCH_DIR", str(tmp_path))
    monkeypatch.setattr(alerts, "clock", lambda: 100)
    alerts.write(tmp_path / "health.json", codes=[])
    assert post("alert_test", checked=True).status_code == 401
    login()
    assert post("alert_test", checked=True).status_code == 409
    monitor = watch.Monitor(tmp_path, "en", lambda _: True)
    monitor.poll()
    assert post("alert_test").status_code == 409
    assert not (tmp_path / "test.json").exists()
    response = post("alert_test", checked=True, name="never-share")
    assert response.status_code == 200
    assert "never-share" not in (tmp_path / "test.json").read_text()
    assert post("alert_test", checked=True).status_code == 409
    monitor.poll()
    info = client.get(path + "state").json()["system"]["alerts"]
    assert info["test"]["phase"] == "accepted"
    assert info["test"]["reference"] == response.json()["reference"]
    assert "key" not in info["test"]
    monkeypatch.setattr(alerts, "clock", lambda: 160)
    assert post("alert_test", checked=True).status_code == 409
    alerts.write(tmp_path / "health.json", codes=[])
    monitor.poll()
    assert post("alert_test", checked=True).status_code == 200
    monkeypatch.setattr(api, "demo", True)
    assert post("alert_test", checked=True).status_code == 409


def test_long_state_path_preserves_emergency_commands(tmp_path, monkeypatch):
    import json
    import socket

    from deck import runtime

    home = tmp_path / ("стратегия-" * 8)
    run = dict(id=str(uuid.uuid4()), mode="Training", phase="stale")
    directory = home / run["id"]
    directory.mkdir(parents=True)
    monkeypatch.setattr(runtime, "state", home)
    assert len(os.fsencode(directory / "control")) > 107
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as receiver:
        # Worker binds from its own working directory.
        with monkeypatch.context() as worker:
            worker.chdir(directory)
            receiver.bind("control")
        receiver.settimeout(1)
        for op in ("pause", "cancel", "stop"):
            command = api.Command(id=str(uuid.uuid4()), op=op)
            assert runtime.send(command, run) == {"phase": "sent"}
            packet = json.loads(receiver.recv(4096))
            assert (packet["op"], packet["id"]) == (op, command.id)
    command = api.Command(id=str(uuid.uuid4()), op="stop")
    with pytest.raises(api.HTTPException) as exc:
        runtime.send(command, run)
    assert exc.value.status_code == 409
    assert (
        runtime.db.execute(
            "SELECT stage FROM dispatch WHERE id=?", (command.id,)
        ).fetchone()[0]
        == "unsent"
    )
