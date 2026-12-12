"""Overview: the headline numbers, what they rest on, seats for all 28 districts, and where to go next.

Trimmed on 2026-12-12: the reserved-seat counts are folded into the headline cards, the "Start here" cards became three
links named like the top menu, and "Run and rules" moved to its own page. Displays only.
"""
from __future__ import annotations

import streamlit as st

import theme  # noqa: E402
from common import BADGE, config, data_or_stop, fmt, indian, page_header, scenario_sidebar  # noqa: E402

theme.inject()
cfg = config()
D = data_or_stop()
scenario = scenario_sidebar(D, cfg)
latest = D.latest(scenario)
src = latest.get("allocation")
page_header(D, scenario, cfg, "Andhra Pradesh after delimitation",
            "Possible new seat lines under the Constitution (132nd Amendment) and Delimitation (Second) Bills 2026 "
            "(not yet in force): described and measured, never recommended. Internal modelling, not legal advice.")

# ---------------------------------------------------------------- headline
h = D.headline(scenario)
red = h["districts_red"]
fstatus = cfg.rules["expansion_factor"].status if "expansion_factor" in cfg.rules else "ASSUMED"
TONE = {"CONFIRMED": "success", "PENDING": "info", "ASSUMED": "warning"}
res = h.get("reserved") or {}


def res_note(lvl: str) -> str:
    """' · 45 SC · 15 ST reserved': the same count on every map (which seats varies)."""
    parts = [f"{res[(lvl, c)][0]} {c}" for c in ("SC", "ST") if (lvl, c) in res]
    return (" · " + " · ".join(parts) + " reserved") if parts else ""
theme.stats([
    {"label": "Assembly seats", "value": fmt(h["seats_ac"]), "icon": "seats", "note": "175 today" + res_note("AC"),
     "tag": fstatus.title(), "tone": TONE.get(fstatus, "light")},
    {"label": "Lok Sabha seats", "value": fmt(h["seats_pc"]), "icon": "layers", "note": "25 today" + res_note("PC"),
     "tag": fstatus.title(), "tone": TONE.get(fstatus, "light")},
    {"label": "Districts", "value": fmt(h["districts"]), "icon": "district",
     "note": "average seat within ±10% of the state's" if not red else f"{red} with an average seat outside ±10% of the state's"},
    {"label": "Simulated maps", "value": fmt(h["maps"]), "icon": "map", "note": "legal maps from the ensemble"},
])
st.caption(f"Seat counts rest on the expansion factor ({fstatus.lower()}: the Act is not yet notified) and on "
           f"rounding half up ({BADGE.get(cfg.rules['rounding'].status, '') if 'rounding' in cfg.rules else ''}). "
           f"{fmt(h['seats_ac'])} Assembly seats assume the Bill's s.8 multiple-of-Lok-Sabha proviso prevails; read with "
           f"s.10's +50% alone it could be 262 or 263 (scenario alt_263).")

st.markdown("#### Explore")
go = st.columns(3)
for col, page, title, text in (
        (go[0], "views/seat_explorer.py", "Seat explorer",
         "Pick a Lok Sabha or Assembly seat: what it could be made of, side by side, with past votes by mandal."),
        (go[1], "views/districts.py", "Districts",
         "One district: the whole ways to divide it into seats, each seat's options, its Lok Sabha seats, stability. "
         "Statewide Lok Sabha plans: tab Seat options → Whole state."),
        (go[2], "views/map.py", "Map & past votes",
         "Find today's constituency or a new seat on the map; past votes by mandal for 2014, 2019 and 2024.")):
    with col.container(border=True, key=f"card_go_{title[:4].lower()}"):
        st.page_link(page, label=title, icon=":material/arrow_forward:")
        st.caption(text)
if res:
    st.caption("Reserved seats: the same count on every map, which seats varies. Women's seats: the selection method "
               f"is not yet known, so no seat is named. {BADGE[cfg.rules['women_share'].status]}")

# ---------------------------------------------------------------- districts
alloc = D.table("allocation", scenario)
if len(alloc):
    st.markdown("#### Seats per district")
    show = alloc[[c for c in ("district_name", "seats_ac", "feasibility", "district_deviation", "population")
                  if c in alloc.columns]].sort_values("seats_ac", ascending=False)
    show = show.assign(district_deviation=show["district_deviation"] * 100)      # display only, as %
    show["district_name"] = show["district_name"].replace({"Ntr": "NTR", "Y.s.r. Kadapa": "Y.S.R. Kadapa"})
    _short = cfg.raw.get("dashboard", {}).get("short_names", {})        # same district names as the other pages
    show["district_name"] = show["district_name"].map(lambda n: _short.get(n, n))
    if "feasibility" in show:
        show["feasibility"] = show["feasibility"].map({"GREEN": "Meets ±10%", "AMBER": "Close to the limit",
                                                       "RED": "Outside ±10% of the state average"}).fillna(show["feasibility"])
    st.dataframe(indian(show), hide_index=True, width="stretch", height=(len(show) + 1) * 35 + 3, column_config={
        "district_name": st.column_config.TextColumn("District", pinned=True, width="medium"),
        "population": st.column_config.NumberColumn("Population", width="small"),
        "seats_ac": st.column_config.NumberColumn("Assembly seats", width="small"),
        "district_deviation": st.column_config.NumberColumn("Avg seat vs state average", format="%+.1f%%"),
        "feasibility": "Feasibility"})
    st.caption(f"Avg seat vs state average: how far the district's average seat is from the state average seat. "
               f"{BADGE[cfg.rules['tolerance'].status]} tolerance ±{cfg.rule('tolerance'):.0%} · "
               f"One district in detail: **Districts**. Rules and what has been run: **Rules & runs**.")

