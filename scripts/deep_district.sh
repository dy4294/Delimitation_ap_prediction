#!/bin/bash
# Deep (full-length) probability run for ONE district, then its report, for several scenarios.
#   scripts/deep_district.sh LGD-519                      # Srikakulam, 5 scenarios, 12 chains x 20,000 steps
#   scripts/deep_district.sh LGD-519 "base alt_urban_now" 12 20000
# Writes run folders deep_<scenario> and deep_report_<scenario> (tables deep_*; the dashboard's data is untouched)
# and a log in data/_exports/deep_<district>.log. Safe to stop with Control+C: finished scenarios stay saved.
set -u
cd "$(dirname "$0")/.."
D="${1:?district code, e.g. LGD-519}"
SCEN="${2:-base alt_urban_now alt_urban alt_dtol alt_37}"
CHAINS="${3:-12}"
STEPS="${4:-20000}"
PY=".venv/bin/python"; [ -x "$PY" ] || PY="python3"
mkdir -p data/_exports
LOG="data/_exports/deep_${D}.log"
echo "Deep run $D: scenarios [$SCEN], $CHAINS chains x $STEPS steps. Log: $LOG"
for s in $SCEN; do
  echo "=== $s run $(date +%H:%M:%S)" | tee -a "$LOG"
  "$PY" -m delimitation.pipeline --stage deep --scenario "$s" --district "$D" --chains "$CHAINS" --steps "$STEPS" \
      --no-refresh 2>&1 | grep -v Warning | tee -a "$LOG"
  echo "=== $s report $(date +%H:%M:%S)" | tee -a "$LOG"
  "$PY" -m delimitation.pipeline --stage deep_report --scenario "$s" --district "$D" --no-refresh 2>&1 \
      | grep -v -i warn | tee -a "$LOG"
done
echo "=== ALL DONE $(date +%H:%M:%S)" | tee -a "$LOG"
