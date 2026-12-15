#!/usr/bin/env bash
# Quick real-data run on macOS / Linux (see docs/QUICKRUN.md). Run from the project folder:
#   ./scripts/quickrun.sh --reuse-bronze ../Delimitation_ap_prediction/data/bronze \
#                         --census-kit ../Delimitation_ap_prediction/data/bronze/census_kit/src \
#                         --results ../Delimitation_ap_prediction/data/bronze/results/Total_Results.xlsx
# Options: --skip-imports  --full (full ensemble, hours)  --port N (default 8502)  --no-dashboard
# --reuse-bronze links LGD parquet + census .rda files from another copy READ-ONLY (that copy is never written to).
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
REUSE="" ; KIT="" ; RESULTS="" ; BOUNDARIES="" ; SKIP=0 ; FULL=0 ; PORT=8502 ; DASH=1
while [ $# -gt 0 ]; do
  case "$1" in
    --reuse-bronze) REUSE="$2"; shift 2 ;;
    --census-kit)   KIT="$2"; shift 2 ;;
    --results)      RESULTS="$2"; shift 2 ;;
    --boundaries)   BOUNDARIES="$2"; shift 2 ;;
    --skip-imports) SKIP=1; shift ;;
    --full)         FULL=1; shift ;;
    --port)         PORT="$2"; shift 2 ;;
    --no-dashboard) DASH=0; shift ;;
    *) echo "unknown option $1"; exit 2 ;;
  esac
done
say() { printf '\n\033[36m=== %s\033[0m\n' "$*"; }

# ---------------------------------------------------------------- Python 3.11+ in .venv
if [ ! -x .venv/bin/python ]; then
  say "Creating .venv"
  if command -v uv >/dev/null; then uv venv -p 3.12 .venv
  else
    PY=""
    for c in python3.13 python3.12 python3.11 python3; do
      if command -v "$c" >/dev/null && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then PY="$c"; break; fi
    done
    [ -n "$PY" ] || { echo "Need Python 3.11+: brew install python@3.12  (or install uv: brew install uv)"; exit 1; }
    "$PY" -m venv .venv
  fi
fi
PYB="$ROOT/.venv/bin/python"
if ! "$PYB" -c "import networkx, pyreadr, openpyxl, xlrd, pyarrow, duckdb, streamlit, delimitation" 2>/dev/null; then
  say "Installing packages"
  if command -v uv >/dev/null; then uv pip install -p "$PYB" -r requirements.lock streamlit pydeck -e .
  else "$PYB" -m pip install -q -r requirements.lock streamlit pydeck -e .; fi
fi
step() { say "$1 : delim ${*:2}"; "$PYB" -m delimitation.pipeline "${@:2}"; }

# ---------------------------------------------------------------- reference files
if [ -n "$REUSE" ]; then
  say "Linking LGD + census reference files from $REUSE (read-only)"
  mkdir -p data/bronze/lgd data/bronze/census2011
  for f in "$REUSE"/lgd/*.parquet "$REUSE"/lgd/_source.json "$REUSE"/census2011/*.rda; do
    [ -e "$f" ] && ln -sf "$(cd "$(dirname "$f")" && pwd)/$(basename "$f")" "data/bronze/$(basename "$(dirname "$f")")/"
  done
fi
if [ -z "$BOUNDARIES" ]; then
  BOUNDARIES="$ROOT/data/bronze/boundaries_datta07/STATES/ANDHRA PRADESH"
  if [ ! -f "$BOUNDARIES/ANDHRA PRADESH_VILLAGES.geojson" ] && [ $SKIP -eq 0 ]; then
    say "Downloading boundaries (github.com/datta07/INDIAN-SHAPEFILES, Andhra Pradesh only)"
    rm -rf data/bronze/boundaries_datta07
    git clone -q --depth 1 --filter=blob:none --sparse https://github.com/datta07/INDIAN-SHAPEFILES.git data/bronze/boundaries_datta07
    git -C data/bronze/boundaries_datta07 sparse-checkout set "STATES/ANDHRA PRADESH"
  fi
fi

if [ $SKIP -eq 0 ]; then
  [ -d "$KIT" ] || { echo "Census kit folder not found: '$KIT' (use --census-kit)"; exit 1; }
  WB="$(dirname "$KIT")/raw/Cencus_for_projections_with_new_district.xlsx"
  [ -f "$WB" ] || { echo "Mandal workbook not found: $WB"; exit 1; }
  step "LGD + census reference" --ingest-reference
  step "Mandal workbook (T1.3)" --ingest-census-mandal "$WB"
  step "Census villages" --ingest-census-village "$KIT"
  step "Boundaries + graph" --ingest-boundaries "$BOUNDARIES"
fi
if [ $SKIP -eq 0 ] || [ ! -f data/silver/map_villages.parquet ]; then
  step "Map shapes" --map-shapes
fi
if [ -n "$RESULTS" ]; then
  [ -f "$RESULTS" ] || { echo "Results workbook not found: $RESULTS"; exit 1; }
  step "Poll results -> 2011 mandals" --ingest-results "$RESULTS"
fi
step "Seats per district" --stage allocation --scenario base
step "Seed maps" --stage seed_maps --scenario base
if [ $FULL -eq 1 ]; then step "Ensemble (full)" --stage ensemble --scenario base
else step "Ensemble (quick)" --stage ensemble --scenario base --quick; fi
step "Lok Sabha seats" --stage pc_grouping --scenario base
step "Reservation" --stage reservation --scenario base
step "Mandals + predicted seats" --stage mandals --scenario base
say "All steps done."
if [ $DASH -eq 1 ]; then
  echo "Opening the dashboard on http://localhost:$PORT  (Ctrl+C to stop)"
  # headless: no first-run e-mail prompt; open the browser ourselves once the server is up
  ( sleep 4; command -v open >/dev/null && open "http://localhost:$PORT" || true ) &
  "$PYB" -m streamlit run app/Home.py --server.port "$PORT" --server.headless true --server.address localhost \
    --browser.gatherUsageStats false --client.toolbarMode minimal
fi
