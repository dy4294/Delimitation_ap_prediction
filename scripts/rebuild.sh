#!/usr/bin/env bash
# Rebuild every model stage for one scenario, then start the dashboard. One command, no pasting.
#   scripts/rebuild.sh            -> base scenario, quick ensemble (a few minutes)
#   scripts/rebuild.sh base full  -> full ensemble (much longer)
# Stops at the first stage that fails and says which one. Do not press Control+C while it runs.
set -euo pipefail
cd "$(dirname "$0")/.."
SC="${1:-base}"
MODE="${2:-quick}"
PY=".venv/bin/python"
[ -x "$PY" ] || PY="python3"
Q=(); [ "$MODE" = "quick" ] && Q=(--quick)

step() {   # step <number> <label> <args...>
  local n="$1" label="$2"; shift 2
  echo ""
  echo "[$n/6] $label ... (started $(date +%H:%M:%S))"
  if ! "$PY" -m delimitation.pipeline "$@"; then
    echo ""
    echo "STOPPED at step $n ($label). Copy the lines above and send them to Claude."
    exit 1
  fi
}

echo "Rebuilding scenario '$SC' ($MODE ensemble). Leave this window alone until the dashboard opens."
step 1 "Seat totals"                 --stage allocation  --scenario "$SC"
step 2 "Starting maps"               --stage seed_maps   --scenario "$SC"
step 3 "Map ensemble (slowest step)" --stage ensemble    --scenario "$SC" "${Q[@]}"
step 4 "Lok Sabha grouping"          --stage pc_grouping --scenario "$SC"
step 5 "Reservation"                 --stage reservation --scenario "$SC"
step 6 "Mandal sets and votes"       --stage mandals     --scenario "$SC"
if [ -f data/silver/reference_plans.parquet ]; then
  echo ""
  echo "[+] Benchmark against the loaded reference plan(s) ... (started $(date +%H:%M:%S))"
  "$PY" -m delimitation.pipeline --stage benchmark --scenario "$SC" || echo "Benchmark step failed (the dashboard still opens). Send the lines above to Claude."
fi
echo ""
echo "All steps done at $(date +%H:%M:%S). Starting the dashboard..."
exec scripts/dashboard.sh
