#!/bin/sh
# Exercise a copy of the proposed engine in an isolated Deck tree.
set -eu
umask 077
cd "$(dirname "$0")/.."
base=$PWD
candidate=${1:-.engine}
fork=$(realpath "${FORK:-../nautilus_trader-moex-tbank}")
test -d "$candidate" && test ! -L "$candidate" || exit 2
"$base/.venv/bin/python" -I deck/engine.py "$candidate"
work=$(mktemp -d /tmp/deck-check-XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
mkdir "$work/deck-test"
cp -R --reflink=auto "$candidate" "$work/deck-test/.engine"
cp -R deck tests strategies "$work/deck-test/"
ln -s "$fork" "$work/nautilus_trader-moex-tbank"
ln -s "$base/.upstream" "$work/deck-test/.upstream"
export FORK="$fork" TMPDIR="$work" DECK_HOME="$work/state" DECK_KEY="$work/key"
export DECK_LIVE=0 DECK_DEMO=0 DECK_ADAPTERS="" DECK_ORIGIN=https://local.test
cd "$work/deck-test"
"$base/.venv/bin/python" -I deck/engine.py .engine
sh tests/native.sh
if [ -x "${DECK_NAUTILUS_PYTHON:-.upstream/bin/python}" ]; then
    "$base/.venv/bin/python" tests/parity.py
    "$base/.venv/bin/python" tests/history_reader.py
fi
"$base/.venv/bin/python" tests/paper_feed.py
"$base/.venv/bin/python" tests/local_feed.py
"$base/.venv/bin/python" tests/postgres.py
echo "PASS isolated native, Paper and PostgreSQL checks"
