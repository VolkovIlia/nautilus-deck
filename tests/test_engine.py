import pytest

from deck.engine import Engine, manifest


@pytest.fixture
def snapshot(tmp_path):
    entries = [
        "python/nautilus_trader/_libnautilus.test.so",
        "python/nautilus_trader/__init__.py",
        "examples/live/russian/weekly_strategy.py",
        *(
            "schema/sql/" + name + ".sql"
            for name in ("types", "functions", "partitions", "tables")
        ),
    ]
    for entry in entries:
        path = tmp_path / entry
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(entry)
    (tmp_path / "BASE").write_text("1" * 40)
    (tmp_path / "SHA256SUMS").write_text(manifest(tmp_path))
    return tmp_path


@pytest.mark.parametrize(
    "file",
    [
        "BASE",
        "python/nautilus_trader/_libnautilus.test.so",
        "python/nautilus_trader/extra.py",
        "schema/sql/tables.sql",
        "examples/live/russian/weekly_strategy.py",
        "SHA256SUMS",
    ],
)
def test_verify_changed_snapshot(snapshot, file):
    engine = Engine(snapshot)
    first = engine.current()
    assert first["status"] == "verified" and len(first["binary"]) == 64
    (snapshot / file).write_text("unexpected")
    assert engine.current()["status"] == "changed"
    assert Engine(snapshot).current()["status"] == "invalid"
    assert first["status"] == "verified"


def test_external_engine(tmp_path):
    target = tmp_path / "future"
    engine = Engine(target)
    assert engine.current() == {"status": "external"}
    target.mkdir()
    assert engine.current() == {"status": "changed"}


def test_missing_sql(snapshot):
    (snapshot / "schema/sql/types.sql").unlink()
    (snapshot / "SHA256SUMS").write_text(manifest(snapshot))
    assert Engine(snapshot).current() == {"status": "invalid"}


def test_pack_snapshot_and_standalone_interpreter(snapshot):
    import tarfile

    from deck.engine import interpreter, pack

    (snapshot / "private.env").write_text("excluded")
    (snapshot / "LICENSE").write_text("example license")
    (snapshot / "SHA256SUMS").write_text(manifest(snapshot))
    output = snapshot / "runtime.tar.gz"
    pack(snapshot, output)
    with pytest.raises(FileExistsError):
        pack(snapshot, output)
    with tarfile.open(output) as archive:
        assert ".engine/private.env" not in archive.getnames()
        assert archive.extractfile(".engine/LICENSE").read() == b"example license"
        archive.extractall(snapshot / "target", filter="data")
    restored = Engine(snapshot / "target/.engine")
    assert restored.current() == Engine(snapshot).current()
    external = snapshot / "fork"
    fallback = snapshot / "python3"
    assert interpreter(external, restored, fallback) == fallback
    binary = external / "python/.venv/bin/python"
    assert interpreter(external, Engine(external), fallback) == binary
    binary.parent.mkdir(parents=True)
    binary.touch()
    assert interpreter(external, restored, fallback) == binary
    (snapshot / "BASE").write_text("bad")
    with pytest.raises(ValueError):
        pack(snapshot, snapshot / "invalid.tar.gz")


def test_license_cannot_reference_external_file(snapshot):
    (snapshot / "LICENSE").symlink_to(snapshot / "BASE")
    assert Engine(snapshot).current() == {"status": "invalid"}


def test_bundle_engine_checks_architecture_and_manifest(snapshot):
    from deck.engine import pack
    from deploy.include_engine import include

    library = snapshot / "python/nautilus_trader/_libnautilus.test.so"
    for arch in (62, 183):
        library.write_bytes(b"\x7fELF\x02\x01" + bytes(12) + arch.to_bytes(2, "little"))
        (snapshot / "SHA256SUMS").write_text(manifest(snapshot))
        source = snapshot / f"{arch}.tar.gz"
        pack(snapshot, source)
        release = snapshot / f"release-{arch}"
        release.mkdir()
        if arch == 62:
            with pytest.raises(ValueError, match="aarch64"):
                include(source, release)
            assert not (release / "ARM64-ENGINE").exists()
            target = snapshot / "release-x86_64"
            target.mkdir()
            include(source, target, "x86_64")
            assert (target / "X86_64-ENGINE").read_text() == (
                Engine(snapshot).current()["manifest"] + "  .engine/SHA256SUMS\n"
            )
        else:
            include(source, release)
            identity = Engine(release / ".engine").current()
            assert identity == Engine(snapshot).current()
            assert (release / "ARM64-ENGINE").read_text() == (
                identity["manifest"] + "  .engine/SHA256SUMS\n"
            )


def test_bundle_rejects_extra_path(tmp_path):
    import tarfile

    from deploy.include_engine import include

    source = tmp_path / "engine.tar.gz"
    with tarfile.open(source, "w:gz") as archive:
        archive.addfile(tarfile.TarInfo(".engine/../unrelated"))
    with pytest.raises(ValueError, match="Unexpected member"):
        include(source, tmp_path)
    assert not (tmp_path / "unrelated").exists()
