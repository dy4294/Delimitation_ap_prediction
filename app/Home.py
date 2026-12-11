"""AP Delimitation dashboard - home page (T6.1).

Run:  streamlit run app/Home.py
Data: reads data/delimitation.duckdb read-only (built by `delim --refresh-only` or any pipeline stage).
      Set DELIM_DATA_DIR to use another data folder. The dashboard never computes.
"""
from __future__ import annotations

import streamlit as st

st.set_page_config(page_title="AP Delimitation", page_icon="🗺️", layout="wide", initial_sidebar_state="collapsed")

import theme  # noqa: E402
from common import BADGE, config, data_or_stop, fmt, page_header, scenario_sidebar  # noqa: E402
from delimitation.dashboard import rule_status_table  # noqa: E402

theme.inject()
cfg = config()
D = data_or_stop()
scenario = scenario_sidebar(D, cfg)
latest = D.latest(scenario)
src = latest.get("allocation")
page_header(D, scenario, cfg, "Andhra Pradesh after delimitation",
            "Possible new seat lines under the 132nd Amendment: described and measured, never recommended.")

# ---------------------------------------------------------------- headline
h = D.headline(scenario)
red = h["districts_red"]
fstatus = cfg.rules["expansion_factor"].status if "expansion_factor" in cfg.rules else "ASSUMED"
TONE = {"CONFIRMED": "success", "PENDING": "warning", "ASSUMED": "light"}
theme.stats([
    {"label": "Assembly seats", "value": fmt(h["seats_ac"]), "icon": "seats", "note": "175 today",
     "tag": fstatus.title(), "tone": TONE.get(fstatus, "light")},
    {"label": "Lok Sabha seats", "value": fmt(h["seats_pc"]), "icon": "layers", "note": "25 today",
     "tag": fstatus.title(), "tone": TONE.get(fstatus, "light")},
    {"label": "Districts", "value": fmt(h["districts"]), "icon": "district",
     "tag": f"{red} can't meet tolerance" if red else "all can meet tolerance", "tone": "error" if red else "success"},
    {"label": "Simulated maps", "value": fmt(h["maps"]), "icon": "map", "note": "legal maps from the ensemble"},
])
st.caption(f"Seat counts rest on the expansion factor ({fstatus.lower()}: the Act is not yet notified) and on "
           f"rounding half up {BADGE.get(cfg.rules['rounding'].status, '') if 'rounding' in cfg.rules else ''}. "
           f"{src.label() if src else ''}")

st.markdown("#### Start here")
go = st.columns(3)
for col, page, title, text in (
        (go[0], "pages/1_Map.py", "Find my constituency",
         "Search a current constituency or new seat; see where its people go and past votes by mandal."),
        (go[1], "pages/2_Seats.py", "Seats in a district",
         "Every new seat of one district: mandals, reservation odds, population and past vote share."),
        (go[2], "pages/3_District.py", "How stable are the lines",
         "Which mandals stay whole, which share a seat, SC/ST seat ranges across all maps.")):
    with col.container(border=True, key=f"card_go_{page[6:8]}"):
        st.page_link(page, label=title, icon=":material/arrow_forward:")
        st.caption(text)

if h["reserved"]:
    st.markdown("#### Reserved seats: the same count on every map (which seats varies)")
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
    st.markdown("#### Seats per district")
    show = alloc[[c for c in ("district_name", "population", "seats_ac", "district_deviation", "feasibility")
                  if c in alloc.columns]].sort_values("seats_ac", ascending=False)
    show = show.assign(district_deviation=show["district_deviation"] * 100)      # display only, as %
    show["district_name"] = show["district_name"].replace({"Ntr": "NTR", "Y.s.r. Kadapa": "Y.S.R. Kadapa"})
    if "feasibility" in show:
        show["feasibility"] = show["feasibility"].map({"GREEN": "Meets ±10%", "AMBER": "Close to the limit",
                                                       "RED": "Cannot meet ±10%"}).fillna(show["feasibility"])
    st.dataframe(show, hide_index=True, width="stretch", column_config={
        "district_name": "District", "population": st.column_config.NumberColumn("Population", format="localized"),
        "seats_ac": "Assembly seats",
        "district_deviation": st.column_config.NumberColumn("Avg seat vs state average", format="%+.1f%%"),
        "feasibility": "Feasibility"})
    st.caption(f"Avg seat vs quota: how far the district's average seat is from the state quota. "
               f"{BADGE[cfg.rules['tolerance'].status]} tolerance ±{cfg.rule('tolerance'):.0%} · "
               f"{src.label() if src else ''}. Mandals, seats and maps per district: see the **District** page.")

# ---------------------------------------------------------------- pipeline + rules
with st.expander("Run and rules: what has been run, and every rule with its status"):
    left, right = st.columns([3, 2])
    with left:
        st.markdown("**What has been run**")
        ps = D.pipeline_status(scenario, cfg.version)
        ps["status"] = ps.apply(lambda r: ("done" + (" (older settings)" if r["stale"] else "")) if r["done"]
                                else "not yet", axis=1)
        st.dataframe(ps[["what", "status", "run_id", "command"]], hide_index=True, width="stretch",
                     column_config={"what": "Step", "status": "Status", "run_id": "Latest run", "command": "Command"})
    with right:
        st.markdown("**Rules and assumptions**")
        rs = rule_status_table(cfg)
        rs["status"] = rs["status"].str.title()
        rs["rule"] = rs["rule"].str.replace("_", " ").str.capitalize()
        rs["value"] = rs["value"].astype(str).str.replace("_", " ")
        st.dataframe(rs[["rule", "value", "status"]], hide_index=True, width="stretch", height=360)
        st.caption("Full sources in config/config.yaml. Pending = passed but not in force; Assumed = our working "
                   "assumption until the Act or Commission says otherwise.")
