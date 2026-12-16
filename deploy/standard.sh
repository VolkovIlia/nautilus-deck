#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
if [ ! -x .upstream/bin/python ]; then uv venv --python 3.14 .upstream; fi
uv pip install --python .upstream/bin/python --only-binary=:all: nautilus_trader==2.0.0rc11
.upstream/bin/python -I -c 'from nautilus_trader.backtest import BacktestNode'
