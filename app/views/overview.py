"""Overview: the headline numbers, what they rest on, seats for all 28 districts, and where to go next.

Trimmed on 2026-12-12: the reserved-seat counts are folded into the headline cards, the "Start here" cards became three
links named like the top menu, and "Run and rules" moved to its own page. Displays only.
"""
from __future__ import annotations

import pandas as pd
import streamlit as st

import theme  # noqa: E402
from common import BADGE, config, data_or_stop, fmt, indian, inr, page_header, scenario_conf, scenario_sidebar  # noqa: E402
from delimitation.allocation import round_half_up  # noqa: E402

theme.inject()
cfg = config()
D = data_or_stop()
scenario = scenario_sidebar(D, cfg)
D = D.for_geo(scenario_conf(cfg, scenario).get("geo"))   # a scenario on another geography version (alt_13d: old districts)
latest = D.latest(scenario)
src = latest.get("allocation")
page_header(D, scenario, cfg, "Andhra Pradesh after delimitation",
            "Possible new seat lines under the Constitution (132nd Amendment) and the Delimitation Act 2026 "
            "(assented 12 Dec 2026, not yet in force): described and measured, never recommended. "
            "Internal modelling, not legal advice.")

# ---------------------------------------------------------------- headline
h = D.headline(scenario)
red = h["districts_red"]
fstatus = cfg.rules["expansion_factor"].status if "expansion_factor" in cfg.rules else "ASSUMED"
TONE = {"CONFIRMED": "success", "PENDING": "info", "ASSUMED": "warning"}
res = h.get("reserved") or {}


def res_note(lvl: str) -> str:
    """' · 45 SC · 15 ST reserved': the same count on every map (which seats varies)."""
    parts = [f"{res[(lvl, c)][0]} {c}" for c in ("SC", "ST") if (lvl, c) in res]
    women = sum(int(res[(lvl, c)][1] or 0) for c in ("SC", "ST", "GEN") if (lvl, c) in res)
    return ((" · " + " · ".join(parts) + " reserved") if parts else "") + (f" · {women} women" if women else "")
theme.stats([
    {"label": "Assembly seats", "value": fmt(h["seats_ac"]), "icon": "seats", "note": "175 today" + res_note("AC"),
     "tag": fstatus.title(), "tone": TONE.get(fstatus, "light")},
    {"label": "Lok Sabha seats", "value": fmt(h["seats_pc"]), "icon": "layers", "note": "25 today" + res_note("PC"),
     "tag": fstatus.title(), "tone": TONE.get(fstatus, "light")},
    {"label": "Districts", "value": fmt(h["districts"]), "icon": "district",
     "note": "average seat within ±10% of the state's" if not red else f"{red} with an average seat outside ±10% of the state's"},
    {"label": "Simulated maps", "value": fmt(h["maps"]), "icon": "map", "note": "legal maps from the ensemble"},
])
st.caption(f"Seat counts rest on the expansion factor ({fstatus.lower()}: the Delimitation Act 2026 has assent but "
           f"its start date is not yet notified) and on rounding "
           f"({BADGE.get(cfg.rules['rounding'].status, '') if 'rounding' in cfg.rules else ''}). "
           + (f"{fmt(h['seats_ac'])} Assembly seats: {fmt(h['seats_pc'])} Lok Sabha seats (25 × 1.5 = 37.5 rounded down, "
              f"+48%) × 7. Below +50%: kept as an alternative reading of the Act, not the main one (base: 266)."
              if h["seats_pc"] * 2 < 25 * 3 else
              f"{fmt(h['seats_ac'])} Assembly seats read the Act's s.10 (+50% as a floor) together with its s.8 "
              f"multiple-of-Lok-Sabha proviso. If s.10 sets the proviso aside: 263 (scenario alt_263); 37 Lok Sabha "
              f"seats would give 259 (scenario alt_37)."
              if h["seats_ac"] % max(1, h["seats_pc"]) == 0 else
              f"{fmt(h['seats_ac'])} Assembly seats: s.10's +50% kept (262.5 rounded half up), setting aside the s.8 "
              f"multiple-of-Lok-Sabha proviso; the main reading gives 266 (base)."))
if res:
    st.caption("Reserved seats: the same count on every map, which seats varies. Women's seats: the selection method "
               f"is not yet known and seats rotate between elections (s.8), so only the count (one-third) is shown. "
               f"{BADGE[cfg.rules['women_share'].status]}")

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

# ---------------------------------------------------------------- districts
alloc = D.table("allocation", scenario)
_dist = D.districts(scenario)
if len(_dist) and D.has("district_sets"):
    from delimitation.dashboard import district_abstract
    _cov = float(cfg.raw.get("dashboard", {}).get("set_coverage", 0.9))
    ab = district_abstract(_dist, D.table("district_sets", scenario), D.table("predicted_seats", scenario), _cov)
    _short = cfg.raw.get("dashboard", {}).get("short_names", {})
    _al = alloc.set_index("district_code") if len(alloc) and "district_code" in alloc else pd.DataFrame()
    ab["district_name"] = ab["district_name"].replace({"Ntr": "NTR", "Y.s.r. Kadapa": "Y.S.R. Kadapa"}).map(lambda n: _short.get(n, n))

    def _r(lo, hi) -> str:
        if lo is None or pd.isna(lo):
            return ""
        lo_, hi_ = int(round_half_up(lo)), int(round_half_up(hi))
        return "" if lo_ == hi_ else f"{lo_}–{hi_}"
    ab["res_range"] = [" · ".join(x for x in (("SC " + _r(a_, b_)) if _r(a_, b_) else "", ("ST " + _r(c_, d_)) if _r(c_, d_) else "") if x)
                       for a_, b_, c_, d_ in zip(ab["sc_lo"], ab["sc_hi"], ab["st_lo"], ab["st_hi"])]
    ab["dev"] = ab["district_code"].map(_al["district_deviation"]) * 100 if "district_deviation" in _al else None
    ab["feas"] = ab["district_code"].map(_al["feasibility"]).map(
        {"GREEN": "✓", "AMBER": "Near the limit", "RED": "Outside the limit"}) if "feasibility" in _al else None
    ab["sets_txt"] = [("" if n is None or pd.isna(n) else f"{int(n)}+" if cap else str(int(n)))
                      for n, cap in zip(ab["sets_core"], ab["sets_core_capped"])]
    tot = {"district_name": "Andhra Pradesh", "seats": int(ab["seats"].sum()), "population": int(ab["population"].sum()),
           "avg_population": int(round_half_up(ab["population"].sum() / ab["seats"].sum())),
           "sc_seats": ab["sc_seats"].sum(), "st_seats": ab["st_seats"].sum(),
           "combinations": int(ab["combinations"].fillna(0).sum()), "sets_txt": "", "res_range": "", "feas": ""}
    show = ab.sort_values(["seats", "population"], ascending=False).reset_index(drop=True)
    cols = ["district_name", "seats", "sets_txt", "sets_all", "combinations", "population", "avg_population", "dev",
            "sc_seats", "st_seats", "res_range", "feas"]
    show = show[cols]
    st.markdown("#### District abstract")
    st.markdown(f'<div class="ta-summary"><span><b>Andhra Pradesh</b></span><span><b>{tot["seats"]}</b> Assembly seats</span>'
                f'<span><b>{inr(tot["population"])}</b> people (2011)</span><span>average seat <b>{inr(tot["avg_population"])}</b></span>'
                f'<span><b>{tot["combinations"]}</b> combinations in the core sets</span>'
                f'<span>Reserved on the shown map: <b>{int(tot["sc_seats"])} SC · {int(tot["st_seats"])} ST</b></span></div>',
                unsafe_allow_html=True)
    _int = lambda v: "" if v is None or pd.isna(v) else f"{int(v)}"            # noqa: E731
    _sty = show.style.format(
        {"population": inr, "avg_population": inr, "sets_all": _int, "combinations": _int, "sc_seats": _int, "st_seats": _int,
         "dev": lambda v: "" if v is None or pd.isna(v) else f"{v:+.1f}%".replace("-", "−")})
    st.dataframe(_sty, hide_index=True, width="stretch",
                 height=(len(show) + 1) * 35 + 3, column_config={
        "district_name": st.column_config.TextColumn("District", pinned=True, width="medium"),
        "seats": st.column_config.NumberColumn("Seats", width="small", help="Assembly seats"),
        "sets_txt": st.column_config.TextColumn("Core sets", width="small",
                                                help=f"The fewest ways of dividing the district that together cover "
                                                     f"{_cov:.0%} of the simulated maps (weighted by the guidelines). "
                                                     "'+' = more than the stored list."),
        "sets_all": st.column_config.NumberColumn("All sets", width="small", format="%d",
                                                  help="Every distinct division seen on any simulated map, however rare"),
        "combinations": st.column_config.NumberColumn("Combinations", format="%d",
                                                      help="Distinct seat mandal groups inside those sets"),
        "population": st.column_config.NumberColumn("Population (2011)"),
        "avg_population": st.column_config.NumberColumn("Avg per seat"),
        "dev": st.column_config.NumberColumn("vs state avg", format="%+.1f%%",
                                             help="The district's average seat against the state average seat"),
        "sc_seats": st.column_config.NumberColumn("SC seats", width="small", format="%d"),
        "st_seats": st.column_config.NumberColumn("ST seats", width="small", format="%d"),
        "res_range": st.column_config.TextColumn("Reserved, range", help="5th–95th percentile across the simulated "
                                                 "maps; empty = the same on every map"),
        "feas": st.column_config.TextColumn("Feasibility", help="Average seat within ±10% of the state average (✓), "
                                            "within 2 points of the limit, or outside it")})
    st.download_button("Download the abstract (CSV)", show.rename(columns={
        "district_name": "District", "seats": "Assembly seats", "sets_txt": f"Sets ({_cov:.0%} of maps)",
        "sets_all": "All sets seen", "combinations": "Combinations", "population": "Population 2011",
        "avg_population": "Avg population per seat", "dev": "Avg seat vs state %", "sc_seats": "SC seats",
        "st_seats": "ST seats", "res_range": "Reserved range", "feas": "Feasibility"}).to_csv(index=False).encode(),
        "district_abstract.csv", "text/csv")
    st.caption(f"SC / ST seats: on the shown map (same as the Map page); the range shows where other maps differ. "
               f"Avg seat vs state: the district's average seat against the state average, "
               f"{BADGE[cfg.rules['tolerance'].status]} tolerance ±{cfg.rule('tolerance'):.0%}. "
               "Sets and combinations for one district: **Districts**.")
elif len(alloc):
    st.markdown("#### Seats per district")
    show = alloc[[c for c in ("district_name", "seats_ac", "feasibility", "district_deviation", "population")
                  if c in alloc.columns]].sort_values("seats_ac", ascending=False)
    show = show.assign(district_deviation=show["district_deviation"] * 100)      # display only, as %
    show["district_name"] = show["district_name"].replace({"Ntr": "NTR", "Y.s.r. Kadapa": "Y.S.R. Kadapa"})
    _short = cfg.raw.get("dashboard", {}).get("short_names", {})        # same district names as the other pages
    show["district_name"] = show["district_name"].map(lambda n: _short.get(n, n))
    if "feasibility" in show:
        show["feasibility"] = show["feasibility"].map({"GREEN": "✓", "AMBER": "Close to the limit",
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


# ---------------------------------------------------------------- urban / rural mix (F20)
st.markdown("#### Urban and rural seats")
mix = D.table("urban_mix", scenario)
if mix.empty:
    st.caption("Urban–rural figures are not in this build yet.")
else:
    _rc, _uc = cfg.rule("urban_rural_cut"), cfg.rule("urban_urban_cut")
    stt = mix[mix["scope"] == "state"].set_index("seat_type").reindex(["Rural", "Semi-urban", "Urban"])
    n_maps = int(stt["maps"].max())

    def _rng(r) -> str:
        lo, hi = int(round_half_up(r.seats_p05)), int(round_half_up(r.seats_p95))
        return f"{lo}" if lo == hi else f"{lo}–{hi}"
    tbl = pd.DataFrame({
        "Type": [f"{t} ({'under ' + format(_rc, '.0%') if t == 'Rural' else (format(_rc, '.0%') + '–' + format(_uc, '.0%') if t == 'Semi-urban' else format(_uc, '.0%') + '+')} urban)"
                 for t in stt.index],
        "Seats (shown map)": [int(x) if pd.notna(x) else None for x in stt["seats_shown"]],
        "Range across maps": [_rng(r) for r in stt.itertuples()],
        "Avg people per seat": [int(round_half_up(x)) if pd.notna(x) else None for x in stt["avg_population"]],
        "vs state average": [x * 100 if pd.notna(x) else None for x in stt["avg_deviation"]],
        "SC seats (avg)": stt["sc_mean"].round(1).tolist(),
        "ST seats (avg)": stt["st_mean"].round(1).tolist()})
    st.dataframe(indian(tbl, cols=("Avg people per seat",)), hide_index=True, width="stretch", column_config={
        "vs state average": st.column_config.NumberColumn(format="%+.1f%%",
                                                          help="Average seat of this type vs the state average seat: "
                                                               "above zero = bigger seats, so each vote counts a little less"),
        "Range across maps": st.column_config.TextColumn(help=f"5th–95th percentile across {n_maps} simulated maps")})
    st.caption(f"Urban = people in Census 2011 towns (statutory and census towns). {stt['urban_share'].iloc[0]:.1%} of the "
               f"state's people are urban. Seat type by the share of its people who are urban; cut-offs "
               f"{BADGE[cfg.rules['urban_urban_cut'].status]} (Rules & runs). Semi-urban seats combine towns with villages. "
               "Each seat's own share: **Map & past votes** (pick a new seat).")
    dist = mix[mix["scope"] != "state"]
    if len(dist):
        with st.expander("By district"):
            _dd = D.districts(scenario)
            names_ = dict(zip(_dd["district_code"], _dd["district_name"])) if len(_dd) else {}
            _short = cfg.raw.get("dashboard", {}).get("short_names", {})
            pv = dist.pivot_table(index="scope", columns="seat_type", values="seats_shown", aggfunc="first") \
                .reindex(columns=["Rural", "Semi-urban", "Urban"]).fillna(0).astype(int)
            pv["Urban people"] = dist.groupby("scope")["urban_share"].first() * 100
            pv.index = [_short.get(names_.get(c, c), names_.get(c, c)) for c in pv.index]
            pv = pv.sort_values("Urban people", ascending=False).reset_index(names="District")
            st.dataframe(pv, hide_index=True, width="stretch", height=(len(pv) + 1) * 35 + 3, column_config={
                "District": st.column_config.TextColumn(pinned=True),
                "Urban people": st.column_config.ProgressColumn("Urban people", format="%.0f%%", min_value=0, max_value=100)})
            st.caption("Seats of each type on the shown map. Ranges across maps: the state table above.")

# ---------------------------------------------------------------- cities kept together (F21)
uc = D.table("urban_cities", scenario)
if not uc.empty:
    st.markdown("#### Cities and towns kept together")
    m = uc.set_index("metric")

    def _r(k: str) -> str:
        lo, mean, hi = (int(round_half_up(m.loc[k, c])) for c in ("p05", "mean", "p95"))
        return f"{mean}" if lo == hi else f"{mean} ({lo}–{hi})"
    _alt = "alt_urban"
    other = D.table("urban_cities", _alt if scenario != _alt else "base")
    lab = {"city_seats": "City seats (90%+ of people in one town)",
           "mixed_city_seats": "Seats mixing city wards with villages / other towns",
           "excess_pieces": "Extra pieces cities are cut into (beyond the fewest possible)",
           "cities_split_beyond_min": "Cities cut into more seats than needed",
           "city_seats_possible": "Whole city seats the population allows"}
    rows_ = [{"Measure": lab[k], "This scenario": _r(k)} for k in lab if k in m.index]
    if not other.empty:
        o = other.set_index("metric")
        for r_ in rows_:
            k = next(k for k, v in lab.items() if v == r_["Measure"])
            if k in o.index:
                r_[f"{'alt_urban (towns kept whole)' if scenario != _alt else 'base'}"] = \
                    f"{int(round_half_up(o.loc[k, 'mean']))} ({int(round_half_up(o.loc[k, 'p05']))}–{int(round_half_up(o.loc[k, 'p95']))})"
    st.dataframe(pd.DataFrame(rows_), hide_index=True, width="stretch")
    tsur = next((s_.get("town_surcharge") for s_ in cfg.model.get("mvp_ensemble_scenarios", []) if s_.get("id") == scenario), None)
    st.caption("Average across the simulated maps, 5th–95th percentile in brackets. Big towns (over half an average "
               "seat) are split into their Census 2011 wards; smaller towns are one block and never split. No law asks "
               "for urban or rural seats or an urban quota, and in 2008 towns were often joined with villages; the 2008 "
               "Commission did keep every town smaller than a seat whole and formed big-city seats from ward blocks. "
               + ("This scenario adds that practice to the map simulator (towns kept whole where population allows). "
                  if tsur else "Scenario **alt_urban** adds that practice to the map simulator. ")
               + f"{BADGE[cfg.rules['town_surcharge'].status]}")
    ud = D.table("urban_city_detail", scenario)
    if len(ud):
        with st.expander("By city"):
            od = D.table("urban_city_detail", _alt if scenario != _alt else "base")
            t = pd.DataFrame({"City": ud["name"].str.replace(r"\s*\(.*$", "", regex=True), "People": ud["population"].astype(int),
                              "Seats' worth": ud["quotas"].round(2), "Fewest seats possible": ud["min_pieces"].astype(int),
                              "Seats it is cut into (avg)": ud["pieces"].round(1),
                              "Its own city seats (avg)": ud["own_seats"].round(1),
                              "Maps cut more than needed": ud["split_beyond_min"] * 100})
            if len(od):
                oo = od.set_index("town")
                t["Cut into, other scenario"] = ud["town"].map(oo["pieces"]).round(1).values
                t = t.rename(columns={"Cut into, other scenario":
                                      f"Cut into ({'alt_urban' if scenario != _alt else 'base'})"})
            st.dataframe(indian(t, cols=("People",)), hide_index=True, width="stretch", column_config={
                "City": st.column_config.TextColumn(pinned=True),
                "Maps cut more than needed": st.column_config.ProgressColumn(format="%.0f%%", min_value=0, max_value=100)})
            st.caption("Cities = towns of more than half an average seat (split into Census 2011 wards). Fewest seats "
                       "possible = the city's people ÷ the largest legal seat, rounded up. Wards have no outlines, so "
                       "seats inside a city have the right population but not a real shape.")
