"""Rules & runs: which pipeline steps have been run for the chosen scenario, and every rule with its status.

Moved off the Overview page on 2026-12-12 (it is the audit trail, not a first stop). Displays only.
"""
from __future__ import annotations

import streamlit as st

import theme
from common import config, data_or_stop, inr, page_header, scenario_basis, scenario_conf, scenario_sidebar
from delimitation.dashboard import rule_status_table

theme.inject()
cfg = config()
D = data_or_stop()
scenario = scenario_sidebar(D, cfg)
D = D.for_geo(scenario_conf(cfg, scenario).get("geo"))   # a scenario on another geography version (alt_13d: old districts)
page_header(D, scenario, cfg, "Rules & runs",
            "What has been run for this scenario, and every legal or modelling rule with its status.")

with st.container(border=True, key="card_scen"):
    st.markdown("**Scenarios**")
    rows = [{"Scenario": s["id"], "Assembly seats": "263 (+50% kept; not a multiple of 38, so it departs from the Act's s.8 proviso)"
             if s.get("ac_total_rule") == "as_is" else ("259 (37 Lok Sabha seats × 7)" if s.get("rounding") == "floor" else "266"),
             "Districts": s.get("district_map"), "Seat size limit": f"±{float(s.get('tolerance', 0.1)):.0%} of the "
             + ("district's own average seat" if s.get("tolerance_basis", scenario_basis(cfg, s["id"])) == "district"
                else "state average seat"),
             "Towns and map data": ("towns kept whole · today's urban bodies · corrected map data (only on "
                                    "Districts (today's towns))" if s.get("urban_basis") == "ulb" else
                                    "towns kept whole" if float(s.get("town_surcharge", 0) or 0) > 0 else
                                    "the 13 districts before 2022 · corrected map data" if s.get("geo") == "geo13" else "—"),
             "Run": "yes" if s["id"] in D.scenarios() else "not yet"}
            for s in cfg.model.get("mvp_ensemble_scenarios", [])]
    st.dataframe(rows, hide_index=True, width="stretch")
    st.caption("base is the main scenario. alt_dtol measures the ±10% against each district's own average, as the "
               "2008 Commission Guidelines word it. alt_263 keeps +50% exactly (263, not a multiple of 38). alt_37 "
               "rounds 37.5 Lok Sabha seats down to 37, giving 259 = 7 × 37 Assembly seats. alt_urban uses the base "
               "rules and keeps towns whole where population allows (town_surcharge). alt_urban_now is alt_urban on "
               "corrected map data, with urban and rural by today's municipalities (shown only on Districts "
               "(today's towns)). alt_13d uses the base rules on the 13 districts AP had before 2022 (corrected map "
               "data, 2014 Khammam mandals in East / West Godavari). Pick a scenario at the top right of any page.")

with st.container(border=True, key="card_runs"):
    st.markdown("**What has been run**")
    ps = D.pipeline_status(scenario, cfg.version)
    ps["status"] = ps.apply(lambda r: ("Done" + (" (older settings)" if r["stale"] else "")) if r["done"]
                            else "Not yet", axis=1)
    _tint = {"Done": "background-color:#ecfdf3;color:#027a48", "Not yet": "background-color:#f2f4f7;color:#475467"}
    st.dataframe(ps[["what", "status"]].style.map(
                     lambda v: _tint.get(v, "background-color:#fffaeb;color:#b54708" if str(v).startswith("Done") else ""),
                     subset=["status"]), hide_index=True, width="stretch", height=(len(ps) + 1) * 35 + 3,
                 column_config={"what": "Step", "status": "Status"})
    with st.expander("Technical details (run IDs and commands)"):
        st.dataframe(ps[["what", "run_id", "command"]], hide_index=True, width="stretch",
                     column_config={"what": "Step", "run_id": "Latest run", "command": "Command"})
with st.container(border=True, key="card_rules"):
    st.markdown("**Rules and assumptions**")
    rs = rule_status_table(cfg)
    rs["status"] = rs["status"].str.title()
    nice = {"rounding": "Seat rounding", "census_base": "Census base", "district_map": "Districts",
            "tolerance": "Assembly seat size limit", "ac_per_pc_allowed": "Assembly seats per Lok Sabha seat",
            "mandal_surcharge": "Penalty for splitting a mandal", "booth_to_mandal": "Booth → mandal matching",
            "results_qa_max_share_diff": "Results QA: max share difference",
            "results_qa_contested_share": "Results QA: contested share",
            "results_qa_other_share_for_missing_party": "Results QA: 'other' share for a missing party",
            "results_qa_ls_segment_max_gap": "Results QA: Lok Sabha segment gap",
            "seat_vote_weights": "Vote weights on new seats", "pc_tolerance": "Lok Sabha seat size limit",
            "min_seats_per_district": "Min. seats per district", "reservation_order": "Reservation order (Assembly)",
            "sc_district_spread": "Spread SC seats across districts", "pc_reservation_order":
            "Reservation order (Lok Sabha)", "pc_sc_district_spread": "Spread SC Lok Sabha seats across districts",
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
            "khammam_transfer_2014": "Khammam transfer 2014", "town_surcharge": "Keep towns whole (map simulator)",
            "boundary_corrections": "Map-data corrections", "urban_now_rules": "Urban by today's urban bodies",
            "town_node_share": "Block belongs to a town from", "city_seat_share": "City seat: people in one town", "khammam_transfer_old_districts":
            "Khammam transfer: old districts"}
    vals = {"half_up": "Half up", "floor": "Round down (37.5 → 37)", "nearest_multiple_of_ls": "Nearest multiple of the Lok Sabha seats (262.5 → 266 = 7 × 38)",
            "total_then_categories": "One-third of the total; SC / ST women inside SC / ST seats", "ST_first": "ST first, then SC", "True": "Yes", "False": "No",
            "adults_18plus_est": "Estimated adults (18+)", "census_graph_nodes": "Census villages / towns",
            "district_share_of_7plus": "District share of 7+ population",
            "state": "State average seat", "district": "District average seat"}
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
            return s.split("(", 1)[1].rstrip(")")
        if s.startswith("{") and ":" in s:                      # a small mapping, e.g. {'A': 'B'} -> A → B
            return "; ".join(" → ".join(x.strip(" '\"") for x in kv.split(":", 1))
                             for kv in s.strip("{}").split(",") if ":" in kv)
        if s in vals:
            return vals[s]
        try:
            f = float(s)
        except ValueError:
            t = s.replace("_", " ")
            return t[:1].upper() + t[1:]
        if f == 1.0 and "." in s:
            return "On"
        if 0 < f < 1:
            return f"{f:.0%}"
        if f.is_integer() and abs(f) >= 10000:              # counts, not years (2011)
            return inr(int(f))
        return s
    rs["value"] = [nice_value(r, v) for r, v in zip(rs["rule"], rs["value"])]
    _plain = {"boundary_corrections": "Corrected map data for Districts (today's towns): 5 mis-coded outlines and "
                                      "4 smaller fixes; other pages use the original data",
              "urban_now_rules": "Districts (today's towns): urban = inside today's municipal corporations, "
                                 "municipalities or nagar panchayats (LGD)"}
    for _r, _v in _plain.items():
        rs.loc[rs["rule"] == _r, "value"] = _v
    _sc = next((s for s in cfg.model.get("mvp_ensemble_scenarios", []) if s.get("id") == scenario), {})
    for _r in ("rounding", "ac_total_rule", "tolerance_basis", "town_surcharge"):   # this scenario's own value, when it differs
        if _r in _sc and _r in cfg.rules and str(_sc[_r]) != str(cfg.rules[_r].value):
            rs.loc[rs["rule"] == _r, "value"] = rs.loc[rs["rule"] == _r, "value"].map(
                lambda v, x=_sc[_r], r=_r: f"{v} (this scenario: {nice_value(r, x)})")
    _tech = rs["rule"].str.startswith(("results_qa_", "plan_", "pc_continuity", "pc_district_preference")) | \
        rs["rule"].isin(["set_member_share", "mandal_name_aliases", "mandal_surcharge", "seat_vote_weights",
                         "booth_to_mandal"]) | rs["value"].astype(str).str.fullmatch(r"\d+ items")
    rs_tech, rs = rs[_tech].copy(), rs[~_tech].copy()
    rs["rule"] = rs["rule"].map(lambda r: nice.get(r, r.replace("_", " ").capitalize()))
    _order = {"Confirmed": 0, "Pending": 1, "Assumed": 2}
    rs = rs.sort_values("status", key=lambda c: c.map(_order).fillna(3), kind="stable")
    _cnt = rs["status"].value_counts()
    st.markdown(" · ".join(f":{c}-badge[{_cnt.get(k, 0)} {k.lower()}]" for k, c in
                           (("Confirmed", "green"), ("Pending", "blue"), ("Assumed", "orange"))))
    _rt = {"CONFIRMED": "background-color:#ecfdf3;color:#027a48", "PENDING": "background-color:#eff6ff;color:#1d4ed8",
           "ASSUMED": "background-color:#fffaeb;color:#b54708"}
    st.dataframe(rs[["rule", "value", "status"]].style.map(lambda v: _rt.get(str(v).upper(), ""), subset=["status"])
                 .format({"status": lambda v: str(v).title()}), hide_index=True, width="stretch", height=(len(rs) + 1) * 35 + 3,
                 column_config={"rule": "Rule", "value": "Value", "status": "Status"})
    st.caption("Pending = enacted but not yet in force (awaiting commencement or a Commission order); Assumed = our working assumption until the Act or Commission "
               "says otherwise.")
    with st.expander(f"Model tuning and data lists (technical, {len(rs_tech)} settings)"):
        rs_tech["rule"] = rs_tech["rule"].map(lambda r: nice.get(r, r.replace("_", " ").capitalize()))
        st.dataframe(rs_tech[["rule", "value", "status"]], hide_index=True, width="stretch",
                     height=(len(rs_tech) + 1) * 35 + 3,
                     column_config={"rule": "Setting", "value": "Value", "status": "Status"})
        st.caption("Sources and notes for every setting: config/config.yaml.")
