#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
test "$#" = 1 || { echo 'Usage: upgrade.sh <local-tag-or-commit>'; exit 1; }
git diff --quiet && git diff --cached --quiet || { echo 'Commit local edits first'; exit 1; }
previous=$(git rev-parse HEAD)
target=$(git rev-parse --verify --end-of-options "$1^{commit}")
echo "Rollback commit: $previous"
git switch --detach "$target"
if ! ./deploy/install.sh; then
    git switch --detach "$previous"
    ./deploy/install.sh
    exit 1
fi
