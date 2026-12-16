"""Fingerprint local Nautilus snapshots without importing the engine into the API."""

import hashlib
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / ".engine"
SQL = ("types.sql", "functions.sql", "partitions.sql", "tables.sql")


def inventory(root):
    paths = [root / "BASE"]
    license_file = root / "LICENSE"
    if license_file.is_symlink():
        raise ValueError("Unexpected license symlink")
    if license_file.is_file():
        paths.append(license_file)
    for folder in ("python/nautilus_trader", "examples/live/russian", "schema/sql"):
        for p in (root / folder).rglob("*"):
            if p.is_symlink():
                raise ValueError("Unexpected symlink")
            if p.suffix in (".py", ".so", ".sql") and p.is_file():
                paths.append(p)
    return sorted(p.relative_to(root).as_posix() for p in paths)


def signature(root, names):
    return tuple(
        (name, s.st_dev, s.st_ino, s.st_size, s.st_ctime_ns, s.st_mtime_ns)
        for name in names
        for s in [(root / name).stat()]
    )


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def manifest(root):
    return "".join(f"{digest(root / name)}  {name}\n" for name in inventory(root))


def inspect(root):
    if not os.path.lexists(root):
        return {"status": "external"}, ()
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Invalid snapshot directory")
    names = inventory(root)
    before = signature(root, names + ["SHA256SUMS"])
    revision = (root / "BASE").read_text().strip()
    if not re.fullmatch("[0-9a-f]{40,64}", revision):
        raise ValueError("Missing source revision")
    [binary] = (root / "python/nautilus_trader").glob("_libnautilus*.so")
    lock = (root / "SHA256SUMS").read_text()
    legacy = not (root / "schema").exists()
    if legacy:
        expected = [
            binary,
            *sorted((root / "examples/live/russian").glob("weekly*.py")),
        ]
        verified = {p.relative_to(root).as_posix(): digest(p) for p in expected}
        if lock != "".join(f"{value}  {name}\n" for name, value in verified.items()):
            raise ValueError("Legacy checksum mismatch")
    else:
        required = [
            "python/nautilus_trader/__init__.py",
            "examples/live/russian/weekly_strategy.py",
            *("schema/sql/" + s for s in SQL),
        ]
        if not set(required).issubset(names) or lock != manifest(root):
            raise ValueError("Incomplete or modified engine snapshot")
    if before != signature(root, inventory(root) + ["SHA256SUMS"]):
        raise ValueError("Snapshot changed")
    binary_hash = next(
        row.split()[0]
        for row in lock.splitlines()
        if row.endswith("  " + binary.relative_to(root).as_posix())
    )
    return dict(
        status="legacy" if legacy else "verified",
        revision=revision,
        binary=binary_hash,
        manifest=hashlib.sha256(lock.encode()).hexdigest(),
    ), before


class Engine:
    def __init__(self, root):
        self.root = root
        try:
            self.identity, self.signature = inspect(root)
        except (OSError, ValueError, StopIteration):
            self.identity, self.signature = {"status": "invalid"}, ()

    checked_at = None

    def report(self):
        now = time.monotonic()
        if self.checked_at is None or now - self.checked_at >= 15:
            self.latest = self.current()
            self.checked_at = now
        return self.latest.copy()

    def current(self):
        try:
            if self.signature:
                if self.root.is_symlink() or self.signature != signature(
                    self.root, inventory(self.root) + ["SHA256SUMS"]
                ):
                    return {"status": "changed"}
            elif self.identity["status"] == "external" and os.path.lexists(self.root):
                return {"status": "changed"}
        except (ValueError, OSError):
            return {"status": "changed"}
        return self.identity.copy()


def interpreter(fork, engine, fallback):
    external = fork / "python/.venv/bin/python"
    if not external.exists() and engine.identity["status"] == "verified":
        return Path(fallback)
    return external


def pack(root, output):
    """Include just the verified runtime. Never copy a checkout or virtualenv."""
    import tarfile

    identity, before = inspect(root)
    if identity["status"] != "verified":
        raise ValueError("A full snapshot including SQL is required")
    with output.open("xb") as stream:
        try:
            with tarfile.open(fileobj=stream, mode="w:gz", compresslevel=2) as archive:
                for name, *_ in before:
                    path = root / name
                    if (
                        path.is_symlink()
                        or not path.is_file()
                        or path.resolve().parent != path.parent.absolute()
                    ):
                        raise ValueError("Invalid snapshot path")
                    info = archive.gettarinfo(str(path), arcname=".engine/" + name)
                    info.uid = info.gid = 0
                    info.uname = info.gname = ""
                    info.mode = 0o640
                    with path.open("rb") as source:
                        archive.addfile(info, source)
            if before != signature(root, inventory(root) + ["SHA256SUMS"]):
                raise ValueError("Snapshot changed during export")
        except BaseException:
            output.unlink(missing_ok=True)
            raise
    print(digest(output), output)


if __name__ == "__main__":
    path = Path(sys.argv[1])
    if len(sys.argv) > 2 and sys.argv[2] == "--create":
        with (path / "SHA256SUMS").open("x") as file:
            file.write(manifest(path))
    if len(sys.argv) == 4 and sys.argv[2] == "--pack":
        pack(path.resolve() if not path.is_symlink() else path, Path(sys.argv[3]))
    else:
        print(inspect(path)[0])
else:
    pinned = Engine(ROOT)
