#!/bin/sh
# Build from Git and optionally bundle a verified ARM64 or x86_64 engine snapshot.
set -eu
umask 077
cd "$(dirname "$0")/.."
suffix=
if [ -n "${DECK_ARM64_ENGINE:-}" ]; then
    test -z "${DECK_X86_64_ENGINE:-}" || { echo "Select only one engine architecture" >&2; exit 2; }
    arch=aarch64
    engine=$(realpath "$DECK_ARM64_ENGINE")
    suffix=-linux-arm64
elif [ -n "${DECK_X86_64_ENGINE:-}" ]; then
    arch=x86_64
    engine=$(realpath "$DECK_X86_64_ENGINE")
    suffix=-linux-x86_64
fi
rev=$(git rev-parse --verify HEAD)
output=${1:-"$PWD/dist/nautilus-deck-$rev$suffix.tar.gz"}
case "$output" in /*) ;; *) output="$PWD/$output" ;; esac
mkdir -p "$(dirname "$output")"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
git archive --prefix=nautilus-deck/ --format=tar "$rev" > "$work/source.tar"
tar -xf "$work/source.tar" -C "$work"
cd "$work/nautilus-deck"
printf '%s\n' "$rev" > RELEASE
if [ -n "$suffix" ]; then
    python3 -IB deploy/include_engine.py "$engine" "$arch"
    python3 -IB deploy/check_glibc.py .engine/python/nautilus_trader/_libnautilus*.so
fi
npm --prefix web ci --include=dev --no-audit --no-fund
npm --prefix web run build
test -s web/dist/index.html
find web/dist -type f -print0 | LC_ALL=C sort -z > "$work/assets"
xargs -0 sha256sum < "$work/assets" > WEB-SHA256SUMS
cd "$work"
tar --sort=name --mtime="@$(stat -c %Y nautilus-deck/README.md)" --owner=0 --group=0 --numeric-owner \
    --exclude='nautilus-deck/web/node_modules' -czf release.tar.gz nautilus-deck
# Do not replace an earlier release.
( set -C; cat release.tar.gz > "$output" )
sha256sum "$output"
