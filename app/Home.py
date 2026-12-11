"""AP Delimitation dashboard - home page (T6.1).

Run:  streamlit run app/Home.py
Data: reads data/delimitation.duckdb read-only (built by `delim --refresh-only` or any pipeline stage).
      Set DELIM_DATA_DIR to use another data folder. The dashboard never computes.
"""
from __future__ import annotations

import streamlit as st

st.set_page_config(page_title="AP Delimitation", page_icon="🗺️", layout="wide")

import theme  # noqa: E402
from common import BADGE, config, data_or_stop, data_warnings, fmt, scenario_sidebar  # noqa: E402
from delimitation.dashboard import rule_status_table  # noqa: E402

theme.inject()
cfg = config()
theme.header("Andhra Pradesh: 175 → 263 assembly seats, 25 → 38 Lok Sabha seats",
             "Describes and measures possible maps under the 132nd Amendment. It does not recommend boundaries. "
             "Every number shows its scenario, config version and run.", eyebrow="AP delimitation dashboard")
st.page_link("pages/1_Map.py", label="Open the map: new seats, today's constituencies and past votes by mandal",
             icon="🗺️")

D = data_or_stop()
scenario = scenario_sidebar(D, cfg)
latest = D.latest(scenario)
src = latest.get("allocation")
data_warnings(D, scenario, cfg)

# ---------------------------------------------------------------- headline
h = D.headline(scenario)
red = h["districts_red"]
theme.stats([
    {"label": "Assembly seats", "value": fmt(h["seats_ac"]), "icon": "seats", "note": "175 today"},
    {"label": "Lok Sabha seats", "value": fmt(h["seats_pc"]), "icon": "layers", "note": "25 today"},
    {"label": "Districts", "value": fmt(h["districts"]), "icon": "district",
     "tag": f"{red} can't meet tolerance" if red else "all can meet tolerance", "tone": "error" if red else "success"},
    {"label": "Simulated maps", "value": fmt(h["maps"]), "icon": "map", "note": "legal maps from the ensemble"},
])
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
        col.dataframe(rows, hide_index=True, width="stretch")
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
    st.dataframe(show, hide_index=True, width="stretch", column_config={
        "district_name": "District", "population": st.column_config.NumberColumn("Population", format="%d"),
        "seats_ac": "Assembly seats",
        "district_deviation": st.column_config.NumberColumn("Avg seat vs quota", format="%.1f%%"),
        "feasibility": "Feasibility"})
    st.caption(f"Avg seat vs quota: how far the district's average seat is from the state quota. "
               f"{BADGE[cfg.rules['tolerance'].status]} tolerance ±{cfg.rule('tolerance'):.0%} · "
               f"{src.label() if src else ''}. Mandals, seats and maps per district: see the **District** page.")

# ---------------------------------------------------------------- pipeline + rules
left, right = st.columns([3, 2])
with left:
    st.subheader("What has been run")
    ps = D.pipeline_status(scenario, cfg.version)
    ps["status"] = ps.apply(lambda r: "✅ done" + (" (older config)" if r["stale"] else "") if r["done"]
                            else "⏳ not yet", axis=1)
    st.dataframe(ps[["what", "status", "run_id", "command"]], hide_index=True, width="stretch",
                 column_config={"what": "Step", "status": "Status", "run_id": "Latest run", "command": "Command"})
with right:
    st.subheader("Rules and assumptions")
    rs = rule_status_table(cfg)
    rs["status"] = rs["status"].map(BADGE)
    st.dataframe(rs[["rule", "value", "status"]], hide_index=True, width="stretch", height=360)
    st.caption("Full sources in config/config.yaml. PENDING = passed but not in force; ASSUMED = our working "
               "assumption until the Act or Commission says otherwise.")
