"""AP Delimitation dashboard - home page (T6.1).

Run:  streamlit run app/Home.py
Data: reads data/delimitation.duckdb read-only (built by `delim --refresh-only` or any pipeline stage).
      Set DELIM_DATA_DIR to use another data folder. The dashboard never computes.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))           # works without `pip install -e .` too

from delimitation.config import load_config                     # noqa: E402
from delimitation.dashboard import DashboardData, rule_status_table, status_counts  # noqa: E402
from delimitation.store import DB_FILENAME                      # noqa: E402

DATA_DIR = Path(os.environ.get("DELIM_DATA_DIR", ROOT / "data"))
BADGE = {"CONFIRMED": "🟢 CONFIRMED", "PENDING": "🟡 PENDING", "ASSUMED": "🟠 ASSUMED"}

st.set_page_config(page_title="AP Delimitation", page_icon="🗺️", layout="wide")


@st.cache_resource
def data(db: str, mtime: float) -> DashboardData:   # mtime: reopen after `delim --refresh-only`
    return DashboardData.from_duckdb(db)


@st.cache_data
def config(mtime: float):
    return load_config()


def fmt(x, pattern="{:,}") -> str:
    return "—" if x is None else pattern.format(x)


cfg = config((ROOT / "config" / "config.yaml").stat().st_mtime)
db_path = DATA_DIR / DB_FILENAME

st.title("Andhra Pradesh delimitation — what the new seats could look like")
st.caption("Describes and measures possible maps under the 132nd Amendment. It does not recommend boundaries. "
           "Every number shows its scenario, config version and run.")

if not db_path.exists():
    st.error(f"No data yet: `{db_path}` not found.")
    st.markdown("Run a stage first, for example:\n\n```bash\ndelim --stage allocation --scenario base --sample\n```")
    st.stop()

D = data(str(db_path), db_path.stat().st_mtime)
scenarios = D.scenarios()
if not scenarios:
    st.warning("The database has no successful runs yet. Run `delim --stage allocation --scenario base`.")
    st.stop()

# ---------------------------------------------------------------- sidebar
with st.sidebar:
    scenario = st.selectbox("Scenario", scenarios, index=0, help="Scenarios are defined in config/config.yaml")
    st.markdown(f"**Config version:** `{cfg.version}`")
    c = status_counts(cfg)
    st.markdown(f"**Rules:** {c['CONFIRMED']} confirmed · {c['PENDING']} pending · {c['ASSUMED']} assumed")
    st.caption(f"Data folder: `{DATA_DIR}`")

latest = D.latest(scenario)
src = latest.get("allocation")
if any(s.synthetic for s in latest.values()):
    st.warning("Some results below come from **SYNTHETIC sample data** (clearly labelled test data), not real census "
               "figures.", icon="⚠️")
stale = [s.stage for s in latest.values() if s.config_version != cfg.version]
if stale:
    st.info(f"Config is now v{cfg.version}, but these results were made with an older version: "
            f"{', '.join(stale)}. Re-run them to bring them up to date.")

# ---------------------------------------------------------------- headline
h = D.headline(scenario)
st.subheader("Headline")
k = st.columns(5)
k[0].metric("Assembly seats", fmt(h["seats_ac"]), help="175 today; F1 (expansion factor, rounding)")
k[1].metric("Lok Sabha seats", fmt(h["seats_pc"]), help="25 today; F1")
k[2].metric("Districts", fmt(h["districts"]))
k[3].metric("Districts that can't meet tolerance", fmt(h["districts_red"]),
            help="RED in the feasibility check; AMBER = within the margin")
k[4].metric("Simulated maps", fmt(h["maps"]), help="Legal maps from the ensemble (ReCom)")
if src:
    st.caption(src.label())

if h["reserved"]:
    st.subheader("Reserved seats (same count on every map)")
    r = h["reserved"]
    cols = st.columns(2)
    for col, lvl, title in ((cols[0], "AC", "Assembly"), (cols[1], "PC", "Lok Sabha")):
        rows = [{"Category": cat, "Seats": r[(lvl, cat)][0], "of which women's seats": r[(lvl, cat)][1]}
                for cat in ("SC", "ST", "GEN") if (lvl, cat) in r]
        col.markdown(f"**{title}**")
        col.dataframe(rows, hide_index=True, use_container_width=True)
    st.caption(f"Women's seats: the selection method is not yet known, so no seat is named. "
               f"{BADGE[cfg.rules['women_share'].status]} · "
               f"{latest['reservation'].label() if 'reservation' in latest else ''}")

# ---------------------------------------------------------------- districts
alloc = D.table("allocation", scenario)
if len(alloc):
    st.subheader("Seats per district")
    show = alloc[[c for c in ("district_name", "population", "seats_ac", "district_deviation", "feasibility")
                  if c in alloc.columns]].sort_values("seats_ac", ascending=False)
    show = show.assign(district_deviation=show["district_deviation"] * 100)      # display only, as %
    st.dataframe(show, hide_index=True, use_container_width=True, column_config={
        "district_name": "District", "population": st.column_config.NumberColumn("Population", format="%d"),
        "seats_ac": "Assembly seats",
        "district_deviation": st.column_config.NumberColumn("Avg seat vs quota", format="%.1f%%"),
        "feasibility": "Feasibility"})
    st.caption(f"Avg seat vs quota: how far the district's average seat is from the state quota. {BADGE[cfg.rules['tolerance'].status]} tolerance "
               f"±{cfg.rule('tolerance'):.0%} · {src.label() if src else ''}")

# ---------------------------------------------------------------- pipeline + rules
left, right = st.columns([3, 2])
with left:
    st.subheader("What has been run")
    ps = D.pipeline_status(scenario, cfg.version)
    ps["status"] = ps.apply(lambda r: "✅ done" + (" (older config)" if r["stale"] else "") if r["done"]
                            else "⏳ not yet", axis=1)
    st.dataframe(ps[["what", "status", "run_id", "command"]], hide_index=True, use_container_width=True,
                 column_config={"what": "Step", "status": "Status", "run_id": "Latest run", "command": "Command"})
with right:
    st.subheader("Rules and assumptions")
    rs = rule_status_table(cfg)
    rs["status"] = rs["status"].map(BADGE)
    st.dataframe(rs[["rule", "value", "status"]], hide_index=True, use_container_width=True, height=360)
    st.caption("Full sources in config/config.yaml. PENDING = passed but not in force; ASSUMED = our working "
               "assumption until the Act or Commission says otherwise.")
