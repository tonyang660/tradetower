#!/usr/bin/env bash
# Run from TradeTower repo root after extracting to a SEPARATE folder.
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(git rev-parse --show-toplevel)"
BUNDLE="$(cd "$DIR/../.." && pwd)"
DST="$ROOT/services/backtest-engine/app/strategies/tradetower_portfolio_v2"
SRC="$BUNDLE/services/backtest-engine/app/strategies/tradetower_portfolio_v2"
[[ ! -e "$DST" && ! -L "$DST" ]] || { echo "STOP: V2 already exists; inspect local state"; exit 1; }
(cd "$BUNDLE" && sha256sum -c maintenance/phase19e/SHA256SUMS)
(cd "$ROOT" && sha256sum -c "$DIR/base_sha256.txt" && git apply --check "$DIR/integration.patch")
mkdir "$DST"
for n in __init__.py core.py settings.py strategy.py config.json regimes.json version.json; do cp "$SRC/$n" "$DST/$n"; done
(cd "$ROOT" && git apply "$DIR/integration.patch")
echo "V2 backtest-only strategy installed. Review git diff; rebuild only backtest-engine when idle."
