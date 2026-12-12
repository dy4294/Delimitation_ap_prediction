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
            "Possible new seat lines under the Constitution (132nd Amendment) and Delimitation (Second) Bills 2026 "
            "(not yet in force): described and measured, never recommended. Internal modelling, not legal advice.")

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
     "tag": f"{red} outside ±10% (state average test)" if red else "all within ±10%", "tone": "error" if red else "success"},
    {"label": "Simulated maps", "value": fmt(h["maps"]), "icon": "map", "note": "legal maps from the ensemble"},
])
st.caption(f"Seat counts rest on the expansion factor ({fstatus.lower()}: the Act is not yet notified) and on "
           f"rounding half up {BADGE.get(cfg.rules['rounding'].status, '') if 'rounding' in cfg.rules else ''}. "
           f"{fmt(h['seats_ac'])} Assembly seats assume the Bill's s.8 multiple-of-Lok-Sabha proviso prevails; read with "
           f"s.10's +50% alone it could be 262 or 263 (scenario alt_263). {src.label() if src else ''}")

st.markdown("#### Start here")
go = st.columns(3) + st.columns(3)
for col, page, title, text in (
        (go[0], "pages/4_Seat_explorer.py", "Seat explorer",
         "Pick a Lok Sabha or Assembly seat: what it could be made of, side by side, with past votes by mandal."),
        (go[1], "pages/5_District_probabilities.py", "District probabilities",
         "One district: why it gets its seats, every possible mandal set per seat, and how its Lok Sabha seats form."),
        (go[5], "pages/6_District_sets.py", "District sets",
         "One district divided whole: Set 1, Set 2, Set 3… with numbered mandals per seat and the share of maps."),
        (go[2], "pages/1_Map.py", "Find my constituency",
         "Search a current constituency or new seat; see where its people go and past votes by mandal."),
        (go[3], "pages/2_Seats.py", "Seats in a district",
         "Every new seat of one district: mandals, reservation odds, population and past vote share."),
        (go[4], "pages/3_District.py", "How stable are the lines",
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
                                                       "RED": "Outside ±10% of the state average"}).fillna(show["feasibility"])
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
        nice = {"rounding": "Seat rounding", "census_base": "Census base", "district_map": "Districts",
                "tolerance": "Seat size tolerance", "ac_per_pc_allowed": "ACs per PC allowed",
                "mandal_surcharge": "Penalty for splitting a mandal", "booth_to_mandal": "Booth → mandal matching",
                "results_qa_max_share_diff": "Results QA: max share difference",
                "results_qa_contested_share": "Results QA: contested share",
                "results_qa_other_share_for_missing_party": "Results QA: 'other' share for a missing party",
                "results_qa_ls_segment_max_gap": "Results QA: Lok Sabha segment gap",
                "seat_vote_weights": "Vote weights on new seats", "pc_tolerance": "PC size tolerance",
                "min_seats_per_district": "Min. seats per district", "reservation_order": "Reservation order (ACs)",
                "sc_district_spread": "Spread SC seats across districts", "pc_reservation_order":
                "Reservation order (PCs)", "pc_sc_district_spread": "Spread SC PCs across districts",
                "reservation_population_base": "Reservation population base",
                "khammam_transfer_districts": "Khammam transfer: districts", "adult_18plus_method":
                "18+ population method", "boundary_source": "Boundary sources", "boundary_rules": "Boundary rules",
                "expansion_factor": "Seat expansion factor", "ac_total_rule": "Assembly total rule",
                "pc_continuity_2008": "Keep 2008 Lok Sabha cores", "pc_district_preference": "Lok Sabha seats inside a district",
                "krishna_banks": "Krishna banks (benchmark check)", "district_allocation": "Seats per district method", "plan_tight": "District plans: tight balance",
                "plan_extra": "District plans: extra seats shared", "plan_limit": "District plans: list cap",
                "plan_max_districts": "District plans: districts per Lok Sabha seat",
                "ac_within_district": "Assembly seat inside one district", "lowest_unit": "Smallest unit never split", "set_member_share": "Mandal-set membership share",
                "mandal_name_aliases": "Newer mandal names → 2011 mandals", "women_share": "Women's reservation share",
                "seats_ls_current": "Lok Sabha seats now", "seats_ac_current": "Assembly seats now",
                "khammam_transfer_2014": "Khammam transfer 2014", "khammam_transfer_old_districts":
                "Khammam transfer: old districts"}
        vals = {"half_up": "Half up", "nearest_multiple_of_ls": "Nearest multiple of 38 (262.5 → 266)", "ST_first": "ST first, then SC", "True": "Yes", "False": "No",
                "adults_18plus_est": "Estimated adults (18+)", "census_graph_nodes": "Census villages / towns",
                "district_share_of_7plus": "District share of 7+ population"}
        pct_rules = {"tolerance", "pc_tolerance"}
        share_rules = {"women_share", "results_qa_max_share_diff", "results_qa_contested_share",
                       "results_qa_other_share_for_missing_party", "results_qa_ls_segment_max_gap"}

        def nice_value(rule, v):
            if rule in pct_rules:
                return f"±{float(v):.0%}"
            if rule in share_rules:
                return f"{float(v):.0%}" if rule != "women_share" else "One third (33%)"
            if rule == "ac_per_pc_allowed":  # arrives as text, e.g. "[6, 7]"
                nums = [x for x in str(v).replace("[", " ").replace("]", " ").replace(",", " ").split() if x.isdigit()]
                return "–".join(nums) if len(nums) == 2 else ", ".join(nums)
            if rule == "expansion_factor":
                return f"×{float(v):g}"
            s = str(v)
            if s.startswith(("dict (", "list (")):
                return s.split("(", 1)[1].rstrip(")") + " (see config)"
            return vals.get(s, s.replace("_", " "))
        rs["value"] = [nice_value(r, v) for r, v in zip(rs["rule"], rs["value"])]
        rs["rule"] = rs["rule"].map(lambda r: nice.get(r, r.replace("_", " ").capitalize()))
        st.dataframe(rs[["rule", "value", "status"]], hide_index=True, width="stretch", height=360,
                     column_config={"rule": "Rule", "value": "Value", "status": "Status"})
        st.caption("Full sources in config/config.yaml. Pending = passed but not in force; Assumed = our working "
                   "assumption until the Act or Commission says otherwise.")
