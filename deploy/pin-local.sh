#!/bin/sh
# Copy only runtime sources. Never install an untested replacement over an active engine.
set -eu
umask 077
cd "$(dirname "$0")/.."
fork=${FORK:-"$(dirname "$PWD")/nautilus_trader-moex-tbank"}
case "${1:-}" in
    --stage) ;;
    "") test ! -e .engine && test ! -L .engine || { echo 'Existing .engine retained. Use --stage.' >&2; exit 1; } ;;
    *) echo 'Usage: deploy/pin-local.sh [--stage]' >&2; exit 2 ;;
esac
py="$fork/python/.venv/bin/python"
scratch=$(mktemp -d .engine-stage-XXXXXXXX)
git -C "$fork" rev-parse HEAD > "$scratch/BASE"
mkdir -p "$scratch"/examples/live/russian "$scratch"/python "$scratch"/schema/sql
if [ -f "$fork/LICENSE" ]; then cp "$fork/LICENSE" "$scratch/"; fi
cp -R --reflink=auto "$fork"/python/nautilus_trader "$scratch"/python/
cp "$fork"/examples/live/russian/*.py "$scratch"/examples/live/russian/
cp "$fork"/schema/sql/*.sql "$scratch"/schema/sql/
"$py" -I -B - "$scratch" <<'PY'
import pathlib,sys
root=pathlib.Path(sys.argv[1]).resolve()
for cache in (root/"python").rglob("*.pyc"):
    cache.unlink()
sys.path[:0]=[str(root/"python"),str(root/"examples/live/russian")]
from nautilus_trader import _libnautilus
from nautilus_trader.adapters.russian import TBankProductionExecutionClientConfig,TBankSandboxExecutionClientConfig
from nautilus_trader.infrastructure import PostgresCacheConfig
from weekly_strategy import WeeklyCash
if not pathlib.Path(_libnautilus.__file__).resolve().is_relative_to(root):
    raise RuntimeError("The candidate library did not load from the snapshot")
for cls in (TBankProductionExecutionClientConfig,TBankSandboxExecutionClientConfig):
    if not hasattr(cls,"retained_execution_facts"):
        raise RuntimeError("Missing execution facts API")
PY
"$py" -I deck/engine.py "$scratch" --create >&2
test "$(cat "$scratch/BASE")" = "$(git -C "$fork" rev-parse HEAD)"
grep -v "  BASE$" "$scratch/SHA256SUMS" | (cd "$fork" && sha256sum --quiet -c -)
if [ "${1:-}" = --stage ]; then
    echo "$scratch"
else
    mv -T "$scratch" .engine
fi
