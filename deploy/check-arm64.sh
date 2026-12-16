#!/bin/sh
# Default to ELF inspection. Opt in to runtime checks with ARM64_PYTHON.
set -eu
umask 077
cd "$(dirname "$0")/.."
snapshot=
case "$#:${1:-}" in
    0:|1:*) ;;
    2:--snapshot)
        : "${ARM64_PYTHON:?Snapshot tests require ARM64_PYTHON}"
        snapshot=$(realpath "$2")
        shift ;;
    *) echo "Usage: $0 [FORK | --snapshot DIRECTORY]" >&2; exit 2 ;;
esac
work=$(mktemp -d)
work=$(realpath "$work")
trap 'rm -rf -- "$work"' EXIT
uv pip install --python-version 3.14 --python-platform aarch64-manylinux_2_36 \
  --only-binary=:all: --target "$work" -r requirements.lock nautilus_trader==2.0.0rc11
python3 -I deploy/check_native.py --arch aarch64 --engine "$work"
if [ "$#" -gt 0 ]; then
    python3 -I deploy/check_native.py --arch aarch64 --engine "$1/python/nautilus_trader"
fi
if [ -n "${ARM64_PYTHON:-}" ]; then
    test -s web/dist/index.html || {
        echo "Extract a release or build the web UI before the ARM64 runtime check." >&2
        exit 1
    }
    root=$PWD
    runtime=$(realpath "$ARM64_PYTHON")
    sysroot=$(realpath "${ARM64_SYSROOT:?Set ARM64_SYSROOT to the ARM64 Linux root}")
    qemu=$(command -v "${QEMU_AARCH64:-qemu-aarch64}")
    qemu=$(realpath "$qemu")
    tests="panel backtest"
    if [ -n "$snapshot" ]; then
        python3 -I -B - "$snapshot" "$work" <<'PYTHON'
import shutil
import sys
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
from deck.engine import inspect
source = Path(sys.argv[1])
target = Path(sys.argv[2]) / "candidate"
identity, files = inspect(source)
if identity["status"] != "verified":
    raise ValueError("A complete engine snapshot is required")
for name, *_ in files:
    dest = target / ".engine" / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source / name, dest)
if inspect(target / ".engine")[0] != identity:
    raise ValueError("Snapshot changed during transfer")
shutil.copytree("deck", target / "deck", ignore=shutil.ignore_patterns("__pycache__"))
print("Verified ARM64 snapshot", identity)
PYTHON
        tests="$tests russian paper"
    fi
    mkdir "$work/run"
    cd "$work/run"
    for test in $tests; do
        timeout 180 "$qemu" -cpu cortex-a72 -L "$sysroot" "$runtime" -IB \
            "$root/tests/arm64.py" "$work" "$test"
    done
fi
