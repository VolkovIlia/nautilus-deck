from types import SimpleNamespace

from deck import resources


def test_capacity(monkeypatch, tmp_path):
    fs = SimpleNamespace(f_frsize=4096, f_blocks=1024**2, f_bavail=256)
    monkeypatch.setattr(resources.os, "statvfs", lambda root: fs)
    assert resources.storage(tmp_path, 1) == dict(
        free=2**20, total=2**32, reserve=1, warning=True, blocked=False
    )
    fs.f_bavail -= 1
    assert resources.storage(tmp_path, 1)["blocked"]
    assert not resources.storage(tmp_path, 0)["blocked"]

    def missing(root):
        raise OSError()

    monkeypatch.setattr(resources.os, "statvfs", missing)
    assert resources.storage(tmp_path, 1)["blocked"]
    assert resources.storage(tmp_path, 0)["free"] is None


def test_inventory(tmp_path):
    root = tmp_path / "root"
    uid = "1" * 36
    for name, size in [
        ("deck.db", 2),
        ("deck.db-wal", 7),
        ("profiles/Live/owner/execution.journal", 12),
        ("catalogs/asset", 13),
        (uid + "/status.json", 17),
        (uid + "/data/catalog/file", 11),
        ("other", 1),
    ]:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"0" * size)
    (tmp_path / "secret").write_bytes(b"X" * 10000)
    (root / "loop").symlink_to(tmp_path)
    (root / "link").symlink_to(tmp_path / "secret")
    scan = resources.inventory(root)
    assert scan["groups"] == dict(
        database=9, profiles=12, catalogs=24, runs=17, other=1
    )
    assert scan["files"] == 7 and scan["skipped"] == 2 and not scan["truncated"]
    assert "owner" not in repr(scan)
    assert resources.inventory(root, max_entries=2)["truncated"]
    assert resources.inventory(root, seconds=0)["truncated"]
