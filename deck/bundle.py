"""Offline-node export of Deck state and local PostgreSQL caches."""

import io
import json
import os
import re
import sqlite3
import subprocess
import tarfile
import tempfile
import time
from contextlib import closing
from pathlib import Path

from .archive import MAGIC, cryptor
from .store import unseal

PG_DUMP = "/usr/bin/pg_dump"
RECOVERY = ".deck-recovery"


class Sink:
    def __init__(self, output, password):
        salt, iv = os.urandom(16), os.urandom(12)
        self.file = output
        self.encrypt = cryptor(password, salt, iv)
        output.write(MAGIC + salt + iv)

    def write(self, chunk):
        return self.file.write(self.encrypt.update(chunk))

    def finish(self):
        self.file.write(self.encrypt.finalize() + self.encrypt.tag)
        self.file.flush()
        self.file.seek(0)


def databases(root, db):
    profiles = {}
    for name, value in db.execute("SELECT k,v FROM kv WHERE k GLOB 'cache:*'"):
        _, mode, account = name.split(":", 2)
        profiles[mode, account] = json.loads(unseal(json.loads(value)["secret"]))
    for path in (root / "profiles").glob("*/*/postgres.json"):
        key = path.parent.parent.name, path.parent.name
        if key in profiles or path.resolve() != path:
            raise ValueError("Duplicate or indirect database")
        profiles[key] = json.loads(path.read_text())
    for directory in (root / "profiles").glob("*/*"):
        if (
            (directory.parent.name, directory.name) not in profiles
            and directory.is_dir()
            and any(directory.iterdir())
        ):
            raise ValueError("Unconfigured profile")
    for mode, account in profiles:
        if mode not in ("Sandbox", "Live") or not re.fullmatch(
            r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,127}", account
        ):
            raise ValueError("Invalid profile")
    return profiles


def dump(config, output):
    # Only loopback caches and plain database identifiers, never libpq connection strings.
    host = config["host"]
    port = int(config["port"])
    user = config["username"]
    db = config["database"]
    if (
        host not in ("localhost", "127.0.0.1")
        or not 1 <= port <= 65535
        or not all(re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_-]{0,62}", v) for v in (user, db))
    ):
        raise ValueError("Unsupported database address")
    secret = config["password"]
    if not secret or any(c in secret for c in "\n\r\0"):
        raise ValueError("Invalid password")
    with tempfile.TemporaryFile() as credentials:
        escaped = secret.replace("\\", "\\\\").replace(":", "\\:")
        credentials.write(f"127.0.0.1:{port}:{db}:{user}:{escaped}\n".encode())
        credentials.flush()
        descriptor = credentials.fileno()
        subprocess.run(
            [
                PG_DUMP,
                "--no-password",
                "--format=custom",
                "--no-owner",
                "--no-acl",
                "--host=127.0.0.1",
                f"--port={port}",
                f"--username={user}",
                f"--dbname={db}",
            ],
            pass_fds=(descriptor,),
            env=dict(
                PATH="/usr/bin:/bin",
                PGPASSFILE=f"/proc/self/fd/{descriptor}",
                PGCONNECT_TIMEOUT="5",
            ),
            stdout=output,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            timeout=900,
            check=True,
        )
    output.seek(0)
    if output.read(5) != b"PGDMP":
        raise ValueError("Invalid PostgreSQL dump")
    output.seek(0)


def add(archive, name, stream, size):
    info = tarfile.TarInfo(name)
    info.size = size
    info.mode = 0o600
    info.mtime = int(time.time())
    archive.addfile(info, stream)


def export(root, key, output, password):
    root = root.resolve()
    if key.resolve().is_relative_to(root) or (root / RECOVERY).exists():
        raise ValueError("Separate master key and recovery files first")
    if (root / "deck.db").resolve() != root / "deck.db":
        raise ValueError("Unexpected SQLite link")
    with tempfile.TemporaryDirectory(dir=root, prefix=".export-") as work:
        sql = Path(work) / "snapshot"
        with (
            closing(
                sqlite3.connect((root / "deck.db").as_uri() + "?mode=ro", uri=True)
            ) as live,
            closing(sqlite3.connect(sql)) as copy,
        ):
            live.backup(copy, pages=256)
            if copy.execute("PRAGMA quick_check").fetchone() != ("ok",):
                raise ValueError("Invalid SQLite snapshot")
            profiles = databases(root, copy)
        sink = Sink(output, password)
        with tarfile.open(
            fileobj=sink, mode="w|gz", compresslevel=2, bufsize=65536
        ) as archive:
            archive.add(sql, arcname="deck.db")

            def include(info):
                if info.isfile() and (root / info.name).stat().st_nlink > 1:
                    raise ValueError("Unexpected hard link")
                if info.issym() or info.islnk() or not (info.isfile() or info.isdir()):
                    raise ValueError("Unexpected profile entry")
                return info

            for item in sorted(root.iterdir()):
                if item.name in (
                    "deck.db",
                    "deck.db-shm",
                    "deck.db-wal",
                    "deck.db-journal",
                    "demo",
                ) or item.name.startswith(".export-"):
                    continue
                archive.add(item, arcname=item.name, filter=include)
            inventory = []
            for (mode, account), config in sorted(profiles.items()):
                with tempfile.TemporaryFile(dir=work) as pg:
                    dump(config, pg)
                    size = os.fstat(pg.fileno()).st_size
                    name = f"{mode}-{account}.dump"
                    add(archive, RECOVERY + "/" + name, pg, size)
                    inventory.append(
                        dict(mode=mode, account=account, file=name, size=size)
                    )
            if inventory:
                raw = json.dumps(inventory, indent=2).encode()
                add(archive, RECOVERY + "/index.json", io.BytesIO(raw), len(raw))
        sink.finish()
        return len(profiles)
