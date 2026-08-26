#!/bin/sh
# One-time hook activation for this clone. Points git at the tracked .githooks
# directory so the surface-drift pre-commit gate runs. Idempotent; reversible
# with `git config --unset core.hooksPath`.
set -e
cd "$(dirname "$0")/.."
git config core.hooksPath .githooks
echo "Hooks activated: core.hooksPath -> .githooks (pre-commit runs preflight.py)"
