#!/bin/sh
set -eu
umask 077
cd "$(dirname "$0")/.."
if [ "${1:-}" = demo ]; then
    export DECK_DEMO=1 DECK_LIVE=0 DECK_ORIGIN=http://127.0.0.1:8787
else
    export DECK_DEMO=0
fi
exec .venv/bin/python -m uvicorn deck.api:app --workers 1 --host 127.0.0.1 --port 8787 --no-access-log --ws-max-size 16384
