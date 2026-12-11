"""Seats: the most typical simulated map, district by district, with its mandals coloured by past votes.

Reads predicted_seats / predicted_mandals / predicted_seat_votes (stage `mandals`) and silver.mandal_votes
(`delim --mandal-votes`). Displays only. Past votes describe where support came from in 2014 / 2019 / 2024 on
the new lines; they are not a forecast (seat projections with uncertainty are T4.5).
"""
from __future__ import annotations

import pandas as pd
import streamlit as st

st.set_page_config(page_title="Seats · AP Delimitation", page_icon="🗺️", layout="wide", initial_sidebar_state="collapsed")

import theme  # noqa: E402
from common import (BADGE, config, data_or_stop, label_odds, page_header, remember_district,  # noqa: E402
                    scenario_sidebar, shared_district)
from delimitation.dashboard import class_style, party_label, seat_labels  # noqa: E402

theme.inject()

cfg = config()
D = data_or_stop()
scenario = scenario_sidebar(D, cfg)
dash = cfg.raw.get("dashboard", {})
colours = dash.get("vote_share_colours", {})
BREAKS = dash.get("share_breaks", [0.30, 0.40, 0.45, 0.50, 0.55, 0.60])
PAL = dash.get("share_palette", ["#ffffcc", "#d9f0a3", "#addd8e", "#78c679", "#41b6c4", "#2c7fb8", "#253494"])

page_header(D, scenario, cfg, "Seats on the illustrative map",
            "The new assembly seats of one simulated legal map per district, with their mandals and past votes.")

dist = D.districts(scenario)
if dist.empty or not D.has("predicted_seats"):
    st.info("No predicted seats yet. Run the map steps, then the mandals step:")
    st.code("\n".join(f"delim --stage {s} --scenario {scenario}"
                      for s in ("seed_maps", "ensemble", "pc_grouping", "reservation", "mandals")), language="bash")
    st.stop()

names = dict(zip(dist["district_name"], dist["district_code"]))
parties, elections = D.vote_options(scenario)
PLAB = dash.get("party_labels", {})
VQ = cfg.raw.get("vote_quality", {})
shared_district("district", list(names))
with st.container(border=True, key="card_toolbar"):
    f = st.columns([1.6, 1.6, 1.4, 3], vertical_alignment="bottom")
    pick = f[0].selectbox("District", list(names), key="district")
    remember_district(pick, "district")
    party = year = election = None
    if parties:
        default = dash.get("default_party")
        party = f[1].selectbox("Party (optional)", parties, index=parties.index(default) if default in parties
                               else None, key="party_seats", placeholder="No party",
                               format_func=lambda p: party_label(p, PLAB))
        el = f[2].selectbox("Election", elections, format_func=lambda t: f"{t[1]} {t[0]}", key="vote_election",
                            disabled=party is None)
        if party:
            year, election = el
code = names[pick]
src = D.latest(scenario).get("mandals")

seats = D.predicted_seats(scenario, code)
if seats.empty:
    st.warning("No predicted seats for this district.")
    st.stop()
votes = D.seat_votes(scenario, code, party, year, election) if party else seats.iloc[:0]
label = f"{year} {election}" if party else ""
if party and election == "Assembly" and year == 2024:
    label = "2024 Assembly (constituency estimate)"
    import theme as _t
    _t.alert("2024 Assembly results exist only as constituency totals: each mandal and seat shows its "
             "constituency's result spread by adults, not booth counts.", "warning")
plab = party_label(party, PLAB) if party else ""

# ---------------------------------------------------------------- headline
n_maps = int(dist["maps"].max())
seen = seats["maps_with_grouping"].median() if "maps_with_grouping" in seats else None
n_res = int(seats["category"].isin(["SC", "ST"]).sum())
firm = int(sum(1 for r in seats.itertuples() if r.category in ("SC", "ST") and getattr(r, "maps_total", None)
               and (r.maps_sc if r.category == "SC" else r.maps_st) >= 0.8 * r.maps_total))
theme.stats([
    {"label": "Assembly seats", "value": len(seats), "icon": "seats", "note": pick},
    {"label": "Reserved on this map", "value": f"{int((seats['category'] == 'SC').sum())} SC · "
                                              f"{int((seats['category'] == 'ST').sum())} ST", "icon": "shield",
     "note": f"{firm} of {n_res} reserved on at least 80% of maps" if n_res else "no reserved seats"},
    {"label": "Mandals kept whole", "value": int(seats["whole_mandals"].sum()), "icon": "district",
     "note": f"{int(seats['mandal_parts'].sum())} mandal parts shared between seats"},
    {"label": "Typical seat appears in", "value": f"{seen:.0f} of {n_maps} maps" if seen is not None
     else f"{seats['p_grouping'].median():.0%}", "icon": "map",
     "note": "Median over seats: how often the exact mandal grouping recurs"},
])
labels = label_odds(seat_labels(seats, {c: n for n, c in names.items()}), seats)

# ---------------------------------------------------------------- seats
st.subheader("Seats")
t = seats[["ac_id", "category", "pc_no", "population", "deviation", "mandals", "p_grouping"]].copy()
t["deviation"] = t["deviation"] * 100
t["p_grouping"] = [f"{int(k)} of {n_maps} maps" if "maps_with_grouping" in seats and not pd.isna(k)
                   else f"{p:.0%}" for k, p in zip(seats.get("maps_with_grouping", seats["p_grouping"]),
                                                    seats["p_grouping"] * 100)]
t["seat_name"] = t["ac_id"].map(lambda x: labels.get(x, x))
share_col = None
if party and len(votes):
    v = votes.set_index("ac_id")
    share_col = f"{plab} {label}"
    t[share_col] = t["ac_id"].map(v["share"]) * 100
    if not D.maps_from_quick_run(scenario):
        t["range (5–95%)"] = [f"{min(v.at[a, 'share_p05'], v.at[a, 'share']):.0%}–"
                              f"{max(v.at[a, 'share_p95'], v.at[a, 'share']):.0%}"
                              if a in v.index and not pd.isna(v.at[a, "share_p05"]) else "—" for a in t["ac_id"]]
    if "coverage" in v.columns:
        t["votes usable"] = t["ac_id"].map(v["coverage"]) * 100
order = ["seat_name"] + ([share_col, "range (5–95%)", "votes usable"] if share_col else []) + \
    ["pc_no", "population", "deviation", "p_grouping", "mandals"]
t = t[[c for c in order if c in t.columns]]
cfg_cols = {"seat_name": st.column_config.TextColumn("Seat (reservation: maps where the area is reserved)",
                                                    pinned=True),
            "votes usable": st.column_config.Column("People with usable votes"),
            "pc_no": "Lok Sabha seat (simulated)",
            "population": st.column_config.NumberColumn("People (2011)", format="localized"),
            "deviation": st.column_config.NumberColumn("vs average seat", format="%+.1f%%"),
            "mandals": st.column_config.TextColumn("Mandals (share of a mandal if split)", width="medium"),
            "p_grouping": st.column_config.TextColumn("This mandal set forms a seat in")}
if share_col:
    cfg_cols[share_col] = st.column_config.Column(f"{plab} vote share {label}")
    styled = (t.style.map(lambda x: class_style(None if pd.isna(x) else x / 100, BREAKS, PAL), subset=[share_col])
              .format(lambda v: f"{v:.0f}%", na_rep="—", subset=[c for c in (share_col, "votes usable")
                                                                  if c in t.columns]))
    st.dataframe(styled, hide_index=True, width="stretch", column_config=cfg_cols)
    st.caption(f"{plab} share of valid votes, {label}, re-counted on the seat from its mandals; empty where under "
               f"{float(VQ.get('min_seat_coverage', 0.8)):.0%} of the seat's people have usable votes or the party "
               f"was not on the ballot for most of it. Split mandals are shared by estimated adults "
               f"(split mandals shared by estimated adults {BADGE[cfg.rules['seat_vote_weights'].status]}). "
               f"Range (full runs only): the same seat area across all simulated maps, boundary variation only. Past votes, "
               f"not a forecast.")
else:
    st.dataframe(t, hide_index=True, width="stretch", column_config=cfg_cols)
    if not parties:
        st.info("Colouring by party needs past votes by mandal: run `delim --ingest-results`, then "
                "`delim --stage mandals --scenario " + scenario + "`.")
    else:
        st.caption("Pick a party in the sidebar to add its past vote share on each seat.")

# ---------------------------------------------------------------- mandals
st.subheader("Mandals")
m = D.district_mandals(scenario, code)
pm = D.predicted_mandals(scenario, code).set_index("mandal_code")
mt = m[["mandal_code", "mandal_name", "population", "p_kept_whole"]].copy()
mt["new seat"] = mt["mandal_code"].map(pm["predicted_seat"]).map(lambda x: labels.get(x, x))
mt["share in it"] = mt["mandal_code"].map(pm["share_in_predicted_seat"]) * 100
mt["p_kept_whole"] = mt["p_kept_whole"] * 100
mcols = {"mandal_name": "Mandal", "population": st.column_config.NumberColumn("Population", format="localized"),
         "p_kept_whole": st.column_config.NumberColumn("Kept whole", format="%.0f%% of maps"),
         "share in it": st.column_config.NumberColumn("Share of the mandal in that seat", format="%.0f%%")}
mv = D.mandal_votes(code, year, election) if party else None
rec = D.mandal_record(scenario, code, party, election) if party else pd.DataFrame()
if mv is not None and len(mv) and len(rec) and f"share_{year}" in rec.columns:
    mv = mv.assign(mandal_code=mv["mandal_code"].astype(str).str.zfill(5)).set_index("mandal_code")
    rec = rec.set_index("mandal_code")
    col = f"{plab} {label}"
    mt[col] = mt["mandal_code"].map(rec[f"share_{year}"]) * 100          # guarded: not on ballot / thin data = empty
    mt["valid votes"] = mt["mandal_code"].map(mv["valid_votes"])
    mcols[col] = st.column_config.Column(f"{plab} vote share {label}")
    mcols["valid votes"] = st.column_config.NumberColumn("Valid votes (placed + shared out)", format="localized")
    if "share_placed_by_name" in mv.columns:
        mt["located"] = mt["mandal_code"].map(mv["share_placed_by_name"]) * 100
        mcols["located"] = st.column_config.NumberColumn(
            "Located in mandal", format="%.0f%%",
            help="Share of these votes from booths placed in this mandal by name or polling-station number; the "
                 "rest is the constituency's votes shared out by adults, so it shows the constituency average")
    mt = mt.sort_values(["new seat", "population"], ascending=[True, False])
    styled = mt.drop(columns=["mandal_code"]).style.map(
        lambda x: class_style(None if pd.isna(x) else x / 100, BREAKS, PAL), subset=[col]).format(
        lambda v: f"{v:.0f}%", na_rep="—", subset=[col])
    st.dataframe(styled, hide_index=True, width="stretch", column_config=mcols)
    st.caption(f"Each polling booth is placed in its 2011 mandal: reported mandal, then village name, then the same "
               f"polling-station number in an earlier year, else shared over its constituency by adults (see "
               f"`docs/FORMULAS.md`). Colours as on the Map page (green below 50%, blue from 50%), the same for "
               f"every party.")
else:
    st.dataframe(mt.drop(columns=["mandal_code"]).sort_values(["new seat", "population"],
                                                              ascending=[True, False]),
                 hide_index=True, width="stretch", column_config=mcols)
