#!/bin/sh
# Manual fallback: build and deploy the terminal image from this checkout.
# Normally the service deploys from GitHub on a push that touches
# packages/mt5-ea or packages/mt5-terminal (railway.json). The image fetches
# the MT5 files itself (fetch-mt5.sh), so nothing large is uploaded here.
set -eu

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
mkdir -p "$STAGE/packages"
cp -R "$ROOT/packages/mt5-ea" "$ROOT/packages/mt5-terminal" "$STAGE/packages/"
rm -rf "$STAGE/packages/mt5-terminal/vendor"

cd "$ROOT"
railway up "$STAGE" --path-as-root --service mt5-terminal --detach
