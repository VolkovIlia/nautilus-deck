#!/bin/sh
# NoCloud user-data for a disposable Debian guest, never run on the host.
set -eu
[ "$(cat /proc/1/comm)" = systemd ]
[ "$(systemd-detect-virt)" = qemu ]
[ "$(cat /sys/class/dmi/id/product_serial)" = deck-acceptance ]
[ ! -e /etc/nautilus-deck.env ]
case "$(uname -m)" in
    aarch64) exec >/dev/virtio-ports/deck-report 2>&1 ;;
    x86_64) exec >/dev/ttyS1 2>&1 ;;
    *) exit 2 ;;
esac
export SYSTEMD_PAGER=cat SYSTEMD_COLORS=0
set -x
finish() {
    if [ "$?" != 0 ]; then
        echo "FAIL Deck VM"
        journalctl -b --no-pager -u nautilus-deck -u deck-check -n 40
    fi
    systemctl poweroff
}
trap finish EXIT
echo "START Deck VM"
systemctl --version | head -1
echo "PASS Guest architecture $(uname -m)"
mount -L DECKOPT /opt
cd /opt/nautilus-deck
useradd --system --user-group deck
chown -R root:deck /opt
chmod -R g+rX,g-w,o-rwx /opt
install -d -o deck -g deck -m 700 /var/lib/deck /etc/nautilus-deck
sed 's/deck.example.org/deck.vm.test/' deploy/example.env >/etc/nautilus-deck.env
chmod 600 /etc/nautilus-deck.env
install -m 644 deploy/deck.service /etc/systemd/system/nautilus-deck.service
install -m 644 deploy/deck-check.service /etc/systemd/system/deck-check.service
systemctl daemon-reload
runuser -u deck -- env DECK_HOME=/var/lib/deck DECK_KEY=/etc/nautilus-deck/master .venv/bin/python -B - <<'PY'
from deck import store
import secrets
key = store.Fernet.generate_key()
store.key.write_bytes(key)
seed = store.pyotp.random_base32()
pwd, backup = secrets.token_urlsafe(24), secrets.token_hex(8)
store.put("owner", dict(password=store.PasswordHasher().hash(pwd), seed=store.seal(seed), codes=[store.digest(backup)]))
(store.state / "test-login").write_text(store.json.dumps([pwd,seed,backup]))
PY
chown root:deck /etc/nautilus-deck
chmod 750 /etc/nautilus-deck
systemctl start deck-check
journalctl -u deck-check --no-pager -b -o cat
systemctl enable --now nautilus-deck
.venv/bin/python -IB - <<'PY'
import http.client, json, time, subprocess, uuid, pwd
from pathlib import Path
from http.cookies import SimpleCookie
import pyotp

password, seed, backup = json.loads(Path("/var/lib/deck/test-login").read_text())
host = "deck.vm.test"
protocol = json.loads(Path("deck/protocol.json").read_text())["version"]
def request(path, data=None, cookie="", expected=200):
    conn = http.client.HTTPConnection("127.0.0.1",8787,timeout=60)
    conn.request("GET" if data is None else "POST", "/api/v1/"+path,
                 None if data is None else json.dumps(data),
                 {"Host":host,"Origin":"https://"+host,"X-Deck-Protocol":protocol,
                  "Content-Type":"application/json","Cookie":cookie})
    r = conn.getresponse()
    content = r.read()
    conn.close()
    assert r.status == expected, (path, r.status)
    if path == "login":
        return SimpleCookie(r.getheader("set-cookie"))["deck"].OutputString(attrs=[])
    if content:
        return json.loads(content)
def ready(cookie=""):
    for _ in range(120):
        try:
            request("state", cookie=cookie, expected=401)
            return
        except ConnectionRefusedError:
            time.sleep(1)
    raise TimeoutError("API")
ready()
def service_pid():
    return subprocess.check_output(["systemctl", "show", "nautilus-deck", "-p", "MainPID", "--value"],text=True).strip()
pid = service_pid()
proc = Path("/proc") / pid
info = dict(line.split(":",1) for line in (proc/"status").read_text().splitlines() if ":" in line)
assert int(info["Uid"].split()[1]) == pwd.getpwnam("deck").pw_uid
assert info["NoNewPrivs"].strip() == "1"
mounts = {row[4]: row[5].split(",") for row in (line.split() for line in (proc/"mountinfo").read_text().splitlines())}
assert "ro" in mounts["/opt"] and "rw" in mounts["/var/lib/deck"]
print("PASS Deck user, NoNewPrivileges, read-only code and writable state",flush=True)
if time.time()%30>22:
    time.sleep(8)
cookie = request("login",dict(password=password,code=pyotp.TOTP(seed).now()))
assert request("state",cookie=cookie)["live"] is False
print("PASS Deck systemd owner TOTP with Live off",flush=True)
saved = request("command",dict(op="strategy", id=str(uuid.uuid4()),
    config=dict(name="SystemdCheck", symbol="SBER",signal="trend",fast=2,slow=4,ticks=2)),cookie)
def command(op, **fields):
    return request("command",dict(op=op,id=str(uuid.uuid4()),**fields),cookie)
uid = command("start",strategy=saved["id"],strategy_version=saved["version"],
              mode="Training",engine="russian")["id"]
def wait_node(predicate):
    until = time.monotonic() + 120
    while time.monotonic() < until:
        runs = request("state", cookie=cookie)["runs"]
        run = next(r for r in runs if r["id"] == uid)
        assert run["phase"] not in ("failed", "unknown"), run.get("error")
        if predicate(run):
            return run
        time.sleep(0.5)
    raise TimeoutError("Training node")
def robot_fills(run):
    return [o for o in run.get("order_log", []) if o["origin"]=="robot" and int(o["filled"])>0]
running = wait_node(robot_fills)
order = robot_fills(running)[0]
assert order["decision"]["kind"] == "entry" and order["side"] == "BUY"
command("pause",run=uid)
paused = wait_node(lambda n:n["phase"] == "paused")
worker = Path("/proc")/str(paused["pid"])/"stat"
birth = worker.read_text().rsplit(")",1)[1].split()[19]
print("PASS Deck Training robot fill and pause before restart",flush=True)
subprocess.run(["systemctl","restart","nautilus-deck"],check=True)
ready(cookie)
assert service_pid() != pid
second = request("login",dict(password=password,code=backup))
assert saved["id"] in json.dumps(request("state",cookie=second))
print("PASS Deck restart invalidated session, strategy persisted",flush=True)
cookie = second
restored = wait_node(lambda n:n["phase"] == "paused")
assert restored["pid"] == paused["pid"]
assert worker.read_text().rsplit(")",1)[1].split()[19] == birth
assert any(o["id"] == order["id"] for o in robot_fills(restored))
ops = ["pause"]
if restored.get("orders"):
    command("cancel",run=uid)
    wait_node(lambda n:not n.get("orders"))
    ops.append("cancel")
command("stop",run=uid)
wait_node(lambda n:n["phase"] == "stopped")
ops.append("stop")
receipts=request("commands?run="+uid,cookie=cookie)["rows"]
assert [r["op"] for r in reversed(receipts)] == ops
assert all(r["stage"]=="processed" for r in receipts)
from urllib.parse import urlencode
query=urlencode(dict(run=uid,origin="robot",client_id=order["id"],executed="true"))
[archive] = request("order-archive?"+query,cookie=cookie)["rows"]
[record] = archive["order_log"]
assert record["id"] == order["id"] and record["closed"]
assert int(record["filled"]) >= int(order["filled"])
assert any(e["kind"] == "OrderFilled" for e in record["events"])
print("PASS Deck same worker, archived execution and receipts",",".join(ops),flush=True)
PY
systemctl stop nautilus-deck
echo "PASS Deck VM"
