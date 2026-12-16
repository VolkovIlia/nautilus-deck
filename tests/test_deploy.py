import os
import subprocess
from pathlib import Path

import pytest

from deploy.check_native import verify

ROOT = Path(__file__).resolve().parents[1]


def test_cross_architecture_check(tmp_path):
    library = tmp_path / "_libnautilus.so"
    library.write_bytes(b"\x7fELF\x02\x01" + bytes(12) + b"\xb7\x00")
    assert verify(tmp_path, "aarch64", True) == 1
    with pytest.raises(ValueError, match="x86_64"):
        verify(tmp_path, "x86_64", True)
    library.write_bytes(b"\x7fELF")
    with pytest.raises(ValueError, match="aarch64"):
        verify(tmp_path, "aarch64", True)
    library.rename(tmp_path / "other.so")
    with pytest.raises(ValueError, match="one _libnautilus"):
        verify(tmp_path, "aarch64", True)


@pytest.mark.parametrize("args", [[], ["--prebuilt"]])
def test_prebuilt_rejects_bad_assets_before_install(tmp_path, args):
    (tmp_path / "deploy").mkdir()
    script = tmp_path / "deploy/install.sh"
    script.write_bytes((ROOT / "deploy/install.sh").read_bytes())
    (tmp_path / "web/dist").mkdir(parents=True)
    (tmp_path / "web/dist/index.html").write_text("bad")
    (tmp_path / "RELEASE").write_text("test")
    (tmp_path / "WEB-SHA256SUMS").write_text("a" * 64 + "  web/dist/index.html\n")
    result = subprocess.run(
        ["sh", str(script), *args],
        capture_output=True,
        env=dict(os.environ, LC_ALL="C"),
    )
    assert result.returncode and b"FAILED" in result.stdout
    assert not (tmp_path / ".venv").exists()


def test_snapshot_execution_requires_arm_python(tmp_path):
    result = subprocess.run(
        ["sh", str(ROOT / "deploy/check-arm64.sh"), "--snapshot", str(tmp_path)],
        capture_output=True,
        env=dict(PATH=os.environ["PATH"], LC_ALL="C"),
    )
    assert result.returncode and b"ARM64_PYTHON" in result.stderr


def test_release_glibc_baseline(monkeypatch):
    from deploy.check_glibc import baseline, verify

    with pytest.raises(ValueError, match="No versioned"):
        baseline("")
    assert baseline("Name: GLIBC_2.9\nName: GLIBC_2.36\nName: GLIBCXX_3.4") == (2, 36)
    monkeypatch.setattr(subprocess, "check_output", lambda *a, **k: "Name: GLIBC_2.44")
    with pytest.raises(ValueError, match="Requires glibc 2.44"):
        verify("example.so")


def test_release_rejects_mixed_architectures():
    result = subprocess.run(
        ["sh", str(ROOT / "deploy/release.sh")],
        capture_output=True,
        env=dict(os.environ, DECK_ARM64_ENGINE="one", DECK_X86_64_ENGINE="two"),
    )
    assert result.returncode == 2 and b"only one engine" in result.stderr
