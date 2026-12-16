#!/bin/sh
set -eu
umask 077
cd "$(dirname "$0")/.."
# Never rebuild a packaged UI over its verified manifest.
if [ "$#" = 0 ] && { [ -e RELEASE ] || [ -e WEB-SHA256SUMS ]; }; then
    set -- --prebuilt
fi
case "${1:-}" in
    --prebuilt)
        test -s RELEASE && test -s WEB-SHA256SUMS && test -s web/dist/index.html || {
            echo 'Missing release assets. Use deploy/release.sh on the build host.' >&2
            exit 1
        }
        sha256sum -c --quiet WEB-SHA256SUMS
        tools=uv ;;
    "") tools="uv npm node" ;;
    *) echo 'Usage: deploy/install.sh [--prebuilt]' >&2; exit 2 ;;
esac
if [ -f ARM64-ENGINE ]; then
    test "$(uname -m)" = aarch64 || { echo "ARM64 release requires Linux aarch64" >&2; exit 1; }
    sha256sum -c --quiet ARM64-ENGINE
fi
if [ -f X86_64-ENGINE ]; then
    test "$(uname -m)" = x86_64 || { echo "x86_64 release requires Linux x86_64" >&2; exit 1; }
    sha256sum -c --quiet X86_64-ENGINE
fi
for tool in $tools; do
    command -v "$tool" >/dev/null || { echo "Install $tool"; exit 1; }
done
if [ ! -x .venv/bin/python ]; then uv venv --python 3.14; fi
if [ "${1:-}" = --prebuilt ]; then
    uv pip install --python .venv/bin/python --only-binary=:all: -r requirements.lock
    .venv/bin/python -I deploy/check_native.py .venv/lib
    .venv/bin/python -I -c 'import argon2, cryptography.fernet, fastapi, httpx, psycopg, pyotp, qrcode, uvicorn, uvloop'
    .venv/bin/python -IB deck/web_assets.py
else
    echo 'Installing Python dependencies...'
    uv pip install --python .venv/bin/python -r requirements.lock
    echo 'Installing web build dependencies...'
    npm --prefix web ci --omit=dev --prefer-offline --no-audit --no-fund \
        --no-progress --loglevel=http --fetch-retries=1 --fetch-timeout=60000
    echo 'Building the web UI...'
    npm --prefix web run build
fi
fork=${FORK:-"$(dirname "$PWD")/nautilus_trader-moex-tbank"}
engine_python="$fork/python/.venv/bin/python"
if [ -d .engine ]; then
    .venv/bin/python -I deploy/check_native.py --engine .engine/python
    .venv/bin/python -I deck/engine.py .engine
    if [ ! -x "$engine_python" ]; then
        test -f .engine/schema/sql/tables.sql || { echo 'Full engine snapshot required' >&2; exit 1; }
        engine_python=.venv/bin/python
    fi
    "$engine_python" -I -B - <<'PYTHON'
import pathlib,sys
root=pathlib.Path(".engine").resolve()
sys.path[:0]=[str(root/"python"),str(root/"examples/live/russian")]
from nautilus_trader import _libnautilus
from nautilus_trader.adapters.russian import TBankProductionExecutionClientConfig,TBankSandboxExecutionClientConfig
from nautilus_trader.infrastructure import PostgresCacheConfig
import weekly_backtest,weekly_catalog,weekly_live,weekly_strategy
if not pathlib.Path(_libnautilus.__file__).resolve().is_relative_to(root):
    raise RuntimeError("Engine loaded outside the snapshot")
print("PASS MOEX/T-Bank snapshot import",sys.executable)
PYTHON
elif [ -x "$engine_python" ]; then
    "$fork/python/.venv/bin/python" -I -c 'from nautilus_trader.adapters.russian import TBankProductionExecutionClientConfig; from nautilus_trader.infrastructure import PostgresCacheConfig'
else
    echo "Russian adapter unavailable. Using official NautilusTrader for backtests."
    if [ -z "${DECK_NAUTILUS_PYTHON:-}" ]; then ./deploy/standard.sh; fi
fi
echo 'Demo: ./deploy/start.sh demo'
echo 'Owner setup: .venv/bin/python -m deck.store'
