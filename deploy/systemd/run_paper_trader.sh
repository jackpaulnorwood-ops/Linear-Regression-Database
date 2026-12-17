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

model="runs/run_20261204_195451/fold_1_seed_21.json"
test -f "$model"
echo "Paper trader model: $model"

if grep -Eq '^[[:space:]]*(export[[:space:]]+)?PAPER_TRADING_ENABLED[[:space:]]*=' .env; then
  echo "Remove PAPER_TRADING_ENABLED from .env; configure it in the service."
  exit 1
else
  status=$?
  if [ "$status" -ne 1 ]; then
    echo "Cannot verify the environment file; paper trader halted."
    exit 1
  fi
fi

submit_flags=(--require-market-open --duration-minutes 15 --decision-interval-seconds 300)
if [ "${PAPER_TRADING_ENABLED:-false}" = "true" ]; then
  echo "Trading mode: PAPER ORDERS; unvalidated model override enabled."
  submit_flags+=(--submit-paper-order --manage-existing-position --allow-unvalidated-paper-model)
else
  echo "Trading mode: DRY RUN."
fi

exec myenv/bin/python -u paper_trade.py \
  --model "$model" --notional 100 --max-exposure 100 --max-positions 10 \
  "${submit_flags[@]}"
