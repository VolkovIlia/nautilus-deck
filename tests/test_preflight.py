import json
import sqlite3
from configparser import ConfigParser
from contextlib import closing
from pathlib import Path

import pyotp
import pytest
from argon2 import PasswordHasher
from cryptography.fernet import Fernet

from deploy import preflight


@pytest.fixture
def installation(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    key = tmp_path / "master"
    key.write_bytes(Fernet.generate_key())
    key.chmod(0o600)
    seed = pyotp.random_base32()
    entry = dict(
        password=PasswordHasher(memory_cost=1024).hash("dummy"),
        seed=Fernet(key.read_bytes()).encrypt(seed.encode()).decode(),
    )
    db = home / "deck.db"
    with closing(sqlite3.connect(db)) as conn:
        conn.execute("CREATE TABLE kv(k text primary key,v text)")
        conn.execute("INSERT INTO kv VALUES('owner', ?)", (json.dumps(entry),))
        conn.commit()
    db.chmod(0o600)
    monkeypatch.setenv("DECK_HOME", str(home))
    monkeypatch.setenv("DECK_KEY", str(key))
    monkeypatch.setenv("DECK_ORIGIN", "https://panel.example.net:9443")
    monkeypatch.setenv("DECK_LIVE", "0")
    return home, key, seed


def test_private_owner(installation, monkeypatch, capsys):
    home, key, seed = installation
    db = home / "deck.db"
    initial = db.read_bytes()
    monkeypatch.setattr(preflight, "web", lambda: None)
    monkeypatch.setattr(preflight, "engine", lambda: None)
    assert preflight.main() == 0
    key.chmod(0o644)
    assert preflight.main() == 1
    key.chmod(0o600)
    key.write_bytes(Fernet.generate_key())
    assert preflight.main() == 1
    captured = capsys.readouterr()
    for value in (str(key), seed, key.read_text()):
        assert value not in captured.out + captured.err
    assert db.read_bytes() == initial


def test_missing_or_unrestored_database(installation):
    home, _, _ = installation
    (home / ".deck-recovery").touch()
    with pytest.raises(ValueError):
        preflight.owner()
    (home / "deck.db").rename(home / "old.db")
    (home / ".deck-recovery").rename(home / "old.marker")
    with pytest.raises(FileNotFoundError):
        preflight.owner()
    assert not (home / "deck.db").exists()


@pytest.mark.parametrize(
    "origin",
    [
        "https://deck.example.org",
        "https://user:secret@deck.test",
        "https://deck.test/path",
        "https://deck.test:443",
        "http://127.0.0.1:8787",
        "https://a..b",
        "https://-bad.test",
        "https://a.test?q=secret",
    ],
)
def test_bad_public_origin(monkeypatch, origin):
    monkeypatch.setenv("DECK_ORIGIN", origin)
    monkeypatch.setenv("DECK_LIVE", "0")
    with pytest.raises(ValueError):
        preflight.configuration()


def test_no_live(monkeypatch):
    monkeypatch.setenv("DECK_ORIGIN", "https://owner.example.net")
    monkeypatch.setenv("DECK_LIVE", "1")
    with pytest.raises(ValueError):
        preflight.configuration()


def test_same_systemd_permissions():
    def service(name):
        config = ConfigParser()
        config.read(Path(__file__).resolve().parents[1] / "deploy" / name)
        return config["Service"]

    main = service("deck.service")
    check = service("deck-check.service")
    for option in (
        "User",
        "EnvironmentFile",
        "WorkingDirectory",
        "ProtectHome",
        "ProtectSystem",
        "ReadWritePaths",
        "UMask",
        "NoNewPrivileges",
        "PrivateTmp",
        "LimitCORE",
    ):
        assert check[option] == main[option]
    assert check["PrivateNetwork"] == "true"
    assert check["Type"] == "oneshot"


def test_web_bundle_corruption(tmp_path, monkeypatch):
    import hashlib
    import subprocess

    monkeypatch.setattr(preflight, "ROOT", tmp_path)
    for name in (
        "deploy/start.sh",
        "deck/api.py",
        "deck/worker.py",
        "web/dist/index.html",
        "RELEASE",
    ):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("test")
    (tmp_path / "deploy/start.sh").chmod(0o700)
    (tmp_path / "WEB-SHA256SUMS").write_text(
        hashlib.sha256(b"test").hexdigest() + "  web/dist/index.html\n"
    )
    preflight.web()
    (tmp_path / "web/dist/index.html").write_text("different")
    with pytest.raises(subprocess.CalledProcessError):
        preflight.web()
