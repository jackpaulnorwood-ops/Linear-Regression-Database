#!/usr/bin/env bash
# Mirrors the scheduled-event branch of .github/workflows/paper-trader.yml.
set -euo pipefail

cd "$(dirname "$0")/../.."

# fd 9 stays open across exec, so the kernel releases the lock when the trader process exits.
exec 9>>/run/lock/paper-trader.lock
if ! flock -n 9; then
  echo "Another paper-trader instance is running; exiting without trading."
  exit 0
fi

test -f q_learning_model.json

submit_flags=(--require-market-open --duration-minutes 15 --decision-interval-seconds 300)
if [ "${PAPER_TRADING_ENABLED:-false}" = "true" ]; then
  submit_flags+=(--submit-paper-order --manage-existing-position --allow-unvalidated-paper-model)
fi

exec myenv/bin/python -u paper_trade.py \
  --model q_learning_model.json --notional 100 --max-exposure 100 --max-positions 10 \
  "${submit_flags[@]}"
