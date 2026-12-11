#!/usr/bin/env bash
# Start the dashboard on this computer only (http://localhost:PORT), read-only, internal use.
#   scripts/dashboard.sh            -> port 8502
#   scripts/dashboard.sh 8600       -> another port
# - --server.address localhost: other computers on the network cannot open it (config decisions.audience: internal)
# - --client.toolbarMode minimal: no Deploy button / developer menu
# - theme colours come from flags because .streamlit/config.toml made Streamlit 1.68 exit silently on macOS;
#   if Streamlit still stops within a few seconds, the script starts it again without the theme flags.
set -u
cd "$(dirname "$0")/.."
PORT="${1:-8502}"
PY=".venv/bin/python"
[ -x "$PY" ] || PY="python3"
BASE=(-m streamlit run app/Home.py --server.port "$PORT" --server.address localhost --server.headless true
      --browser.gatherUsageStats false --client.toolbarMode minimal)
THEME=(--theme.primaryColor "#465fff" --theme.backgroundColor "#f9fafb"
       --theme.secondaryBackgroundColor "#f2f4f7" --theme.textColor "#1d2939")

echo "Dashboard: http://localhost:$PORT   (stop with Control+C)"
( sleep 4; command -v open >/dev/null && open "http://localhost:$PORT" ) >/dev/null 2>&1 &
start=$(date +%s)
"$PY" "${BASE[@]}" "${THEME[@]}"
code=$?
if [ $(( $(date +%s) - start )) -lt 8 ] && [ "$code" -ne 130 ]; then
  echo "Streamlit stopped straight away (exit code $code). Starting again without the theme colours..."
  "$PY" "${BASE[@]}"
fi
