#!/bin/sh
set -eu
base=$(pwd)
export FORK=$(realpath "${FORK:-../nautilus_trader-moex-tbank}")
"$FORK/python/.venv/bin/python" -I "$base/tests/iss_native.py"
"$FORK/python/.venv/bin/python" -I "$base/tests/native_fees.py"
cd "$(mktemp -d)"
echo "$PWD"
"$FORK/python/.venv/bin/python" -I "$base/deck/launch.py" < "$base/tests/sample.json"
python -c 'import json; d=json.load(open("status.json")); print(d["result"],len(d["fills"])); assert d["phase"]=="done" and d["fills"]'
"$FORK/python/.venv/bin/python" -I "$base/deck/launch.py" < "$base/tests/paper.json" > paper.log
python -c 'import json; assert json.load(open("status.json"))["phase"]=="built"'
cd "$(mktemp -d)"
"$FORK/python/.venv/bin/python" -I "$base/deck/launch.py" < "$base/tests/grid.json"
python -c 'import json; d=json.load(open("status.json")); assert d["selection"]["training"][1]<d["selection"]["test"][0] and d["result"]["fast"]==d["selection"]["winner"]["fast"]'
