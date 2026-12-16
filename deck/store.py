import hashlib
import json
import os
import secrets
import sqlite3
import time
from pathlib import Path

import pyotp
from argon2 import PasswordHasher
from cryptography.fernet import Fernet

os.umask(0o077)
base = Path(__file__).resolve().parents[1]
state = Path(os.getenv("DECK_HOME", base / "state")).resolve()
state.mkdir(mode=0o700, parents=True, exist_ok=True)
if (state / ".deck-recovery").exists():
    raise RuntimeError(
        "Restore PostgreSQL and move .deck-recovery outside DECK_HOME before startup"
    )
key = Path(os.getenv("DECK_KEY", state.parent / ".deck-key"))
fork = Path(os.getenv("FORK", base.parent / "nautilus_trader-moex-tbank")).resolve()
origin = os.getenv("DECK_ORIGIN", "http://127.0.0.1:8787").rstrip("/")
demo = os.getenv("DECK_DEMO") == "1"
if demo:
    if origin != "http://127.0.0.1:8787":
        raise RuntimeError("Demo is loopback-only")
    state = state / "demo"
    state.mkdir(exist_ok=True)
elif not origin.startswith("https://") and origin != "http://127.0.0.1:8787":
    raise RuntimeError("HTTPS required")
db = sqlite3.connect(state / "deck.db", check_same_thread=False, isolation_level=None)
db.executescript("""pragma journal_mode=WAL;
create table if not exists kv(k text primary key,v text);
create table if not exists audit(seq integer primary key,at integer,id text unique,op text,detail text);
""")


def get(k, default=None):
    row = db.execute("select v from kv where k=?", (k,)).fetchone()
    return json.loads(row[0]) if row else default


def put(k, v):
    db.execute("insert or replace into kv values(?,?)", (k, json.dumps(v)))


def audit(op, detail="", id=None):
    db.execute(
        "insert into audit(at,id,op,detail) values(?,?,?,?)",
        (int(time.time()), id, op, detail),
    )


def vault():
    return Fernet(key.read_bytes().strip())


def seal(s):
    return vault().encrypt(s.encode()).decode()


def unseal(s):
    return vault().decrypt(s).decode()


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def setup():
    import getpass

    import qrcode

    if demo or get("owner"):
        raise SystemExit("Already configured or demo")
    password = getpass.getpass("Пароль (от 14 символов): ")
    if not 14 <= len(password) <= 256 or password != getpass.getpass(
        "Повторите пароль: "
    ):
        raise SystemExit("Пароль не подходит")
    if not key.exists():
        with key.open("xb") as f:
            f.write(Fernet.generate_key())
    seed = pyotp.random_base32()
    totp = pyotp.TOTP(seed)
    qr = qrcode.QRCode()
    qr.add_data(totp.provisioning_uri("owner", issuer_name="Nautilus Deck"))
    qr.print_ascii(invert=True)
    print(seed)
    code = input("Код TOTP: ").strip()
    now = int(time.time())
    if not totp.verify(code, for_time=now):
        raise SystemExit("Неверный код")
    codes = [secrets.token_hex(8) for _ in range(8)]
    put("last", now // 30)
    put(
        "owner",
        dict(
            password=PasswordHasher().hash(password),
            seed=seal(seed),
            codes=list(map(digest, codes)),
        ),
    )
    print("Сохраните одноразовые коды восстановления", *codes, sep="\n")


if __name__ == "__main__":
    setup()
