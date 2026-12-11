"""Predicted seats: the most typical simulated map, district by district, with its mandals coloured by past votes.

Reads predicted_seats / predicted_mandals / predicted_seat_votes (stage `mandals`) and silver.mandal_votes
(`delim --mandal-votes`). Displays only. Past votes describe where support came from in 2014 / 2019 / 2024 on
the new lines; they are not a forecast (seat projections with uncertainty are T4.5).
"""
from __future__ import annotations

import pandas as pd
import streamlit as st

st.set_page_config(page_title="Predicted seats · AP Delimitation", page_icon="🗺️", layout="wide")

from common import BADGE, config, data_or_stop, data_warnings, scenario_sidebar  # noqa: E402
from delimitation.dashboard import seat_labels, share_style  # noqa: E402

cfg = config()
D = data_or_stop()
scenario = scenario_sidebar(D, cfg)
dash = cfg.raw.get("dashboard", {})
colours = dash.get("vote_share_colours", {})
LOW, HIGH, TOP = colours.get("low", "#f7fbff"), colours.get("high", "#08306b"), float(colours.get("top_share", 0.7))

st.title("Predicted seats — which mandals are likely to form each new seat")
st.caption("Built the way the Delimitation Commission works (2008 practice): seats inside one district, made of "
           "whole mandals where population allows, contiguous, within the population tolerance of the state "
           "quota; SC/ST seats where their share is highest; Lok Sabha seats from whole assembly seats. "
           "The **predicted map** is the simulated legal map that agrees most with all the others. It describes "
           "a likely shape; it does not recommend one.")
data_warnings(D, scenario, cfg, compact=True)

dist = D.districts(scenario)
if dist.empty or not D.has("predicted_seats"):
    st.info("No predicted seats yet. Run the map steps, then the mandals step:")
    st.code("\n".join(f"delim --stage {s} --scenario {scenario}"
                      for s in ("seed_maps", "ensemble", "pc_grouping", "reservation", "mandals")), language="bash")
    st.stop()

names = dict(zip(dist["district_name"], dist["district_code"]))
parties, elections = D.vote_options(scenario)
with st.sidebar:
    pick = st.selectbox("District", list(names), key="district")
    if parties:
        default = dash.get("default_party", parties[0])
        party = st.selectbox("Colour by party", parties, index=parties.index(default) if default in parties else 0,
                             key="party")
        el = st.selectbox("Election", elections, format_func=lambda t: f"{t[0]} {t[1]}", key="vote_election")
        year, election = el
        if election != "Assembly":
            st.caption("Lok Sabha votes counted by assembly segment (booths of the same polling stations).")
    else:
        party = year = election = None
code = names[pick]
src = D.latest(scenario).get("mandals")

seats = D.predicted_seats(scenario, code)
if seats.empty:
    st.warning("No predicted seats for this district.")
    st.stop()
votes = D.seat_votes(scenario, code, party, year, election) if party else seats.iloc[:0]
label = f"{year} {election}" if party else ""

# ---------------------------------------------------------------- headline
k = st.columns(5)
k[0].metric("Assembly seats", len(seats))
k[1].metric("Mandals kept whole", f"{int(seats['whole_mandals'].sum())}",
            help="Whole mandals in the predicted map; parts are mandals shared between seats")
k[2].metric("Mandal parts", int(seats["mandal_parts"].sum()))
k[3].metric("Typical grouping", f"{seats['p_grouping'].median():.0%}",
            help="Median share of all simulated maps in which a predicted seat's exact mandal grouping appears")
k[4].metric("Reserved (SC / ST)", f"{int((seats['category'] == 'SC').sum())} / {int((seats['category'] == 'ST').sum())}")
st.caption(f"Predicted map: the legal map most similar to all {int(dist['maps'].max())} simulated maps · "
           f"new-seat numbers are our labels, not official numbers")
labels = seat_labels(seats, {c: n for n, c in names.items()})

# ---------------------------------------------------------------- seats
st.subheader("Predicted seats")
t = seats[["ac_id", "category", "pc_no", "population", "deviation", "mandals", "p_grouping"]].copy()
t["deviation"] = t["deviation"] * 100
t["p_grouping"] = t["p_grouping"] * 100
t["seat_name"] = t["ac_id"].map(lambda x: labels.get(x, x))
share_col = None
if party and len(votes):
    v = votes.set_index("ac_id")
    share_col = f"{party} {label}"
    t[share_col] = t["ac_id"].map(v["share"]) * 100
    t["range (5–95%)"] = [f"{v.at[a, 'share_p05']:.0%}–{v.at[a, 'share_p95']:.0%}" if a in v.index else "—"
                          for a in t["ac_id"]]
order = ["seat_name", "category"] + ([share_col, "range (5–95%)"] if share_col else []) + \
    ["pc_no", "population", "deviation", "p_grouping", "mandals"]
t = t[[c for c in order if c in t.columns]]
cfg_cols = {"seat_name": st.column_config.TextColumn("Seat", pinned=True), "category": "Reserved",
            "pc_no": "Lok Sabha seat no.",
            "population": st.column_config.NumberColumn("People (2011)", format="localized"),
            "deviation": st.column_config.NumberColumn("vs average seat", format="%+.1f%%"),
            "mandals": st.column_config.TextColumn("Mandals (share of a mandal if split)", width="medium"),
            "p_grouping": st.column_config.NumberColumn("Same grouping in", format="%.0f%% of maps")}
if share_col:
    cfg_cols[share_col] = st.column_config.NumberColumn(f"{party} vote share {label}", format="%.1f%%")
    styled = t.style.map(lambda x: share_style(None if pd.isna(x) else x / 100, LOW, HIGH, TOP), subset=[share_col])
    st.dataframe(styled, hide_index=True, width="stretch", column_config=cfg_cols)
    st.caption(f"{party} share of valid votes, {label}, re-counted on the predicted seat from its mandals "
               f"(split mandals shared by estimated adults {BADGE[cfg.rules['seat_vote_weights'].status]}). "
               f"Range: the same seat area across all simulated maps. Past votes, not a forecast.")
else:
    st.dataframe(t, hide_index=True, width="stretch", column_config=cfg_cols)
    st.info("Colouring by party needs past votes by mandal: run `delim --mandal-votes`, then "
            "`delim --stage mandals --scenario " + scenario + "`.")

# ---------------------------------------------------------------- mandals
st.subheader("Mandals")
m = D.district_mandals(scenario, code)
pm = D.predicted_mandals(scenario, code).set_index("mandal_code")
mt = m[["mandal_code", "mandal_name", "population", "p_kept_whole"]].copy()
mt["predicted seat"] = mt["mandal_code"].map(pm["predicted_seat"]).map(lambda x: labels.get(x, x))
mt["share in it"] = mt["mandal_code"].map(pm["share_in_predicted_seat"]) * 100
mt["p_kept_whole"] = mt["p_kept_whole"] * 100
mcols = {"mandal_name": "Mandal", "population": st.column_config.NumberColumn("Population", format="%d"),
         "p_kept_whole": st.column_config.NumberColumn("Kept whole", format="%.0f%% of maps"),
         "share in it": st.column_config.NumberColumn("Share in predicted seat", format="%.0f%%")}
mv = D.mandal_votes(code, year, election) if party else None
if mv is not None and len(mv) and f"share_{party}" in mv.columns:
    mv = mv.assign(mandal_code=mv["mandal_code"].astype(str).str.zfill(5)).set_index("mandal_code")
    col = f"{party} {label}"
    mt[col] = mt["mandal_code"].map(mv[f"share_{party}"]) * 100
    mt["valid votes"] = mt["mandal_code"].map(mv["valid_votes"])
    mcols[col] = st.column_config.NumberColumn(f"{party} vote share {label}", format="%.1f%%")
    mcols["valid votes"] = st.column_config.NumberColumn("Booth votes counted", format="%d")
    if "share_placed_by_name" in mv.columns:
        mt["located"] = mt["mandal_code"].map(mv["share_placed_by_name"]) * 100
        mcols["located"] = st.column_config.NumberColumn(
            "Located in mandal", format="%.0f%%",
            help="Share of these votes from booths placed in this mandal by name or polling-station number; the "
                 "rest is the constituency's votes shared out by adults, so it shows the constituency average")
    mt = mt.sort_values(["predicted seat", "population"], ascending=[True, False])
    styled = mt.drop(columns=["mandal_code"]).style.map(
        lambda x: share_style(None if pd.isna(x) else x / 100, LOW, HIGH, TOP), subset=[col])
    st.dataframe(styled, hide_index=True, width="stretch", column_config=mcols)
    st.caption(f"Each polling booth is placed in its 2011 mandal: reported mandal, then village name, then the same "
               f"polling-station number in an earlier year, else shared over its constituency by adults (see "
               f"`docs/FORMULAS.md`). Booth data cover about two-thirds of votes. Colour scale: white 0% → dark "
               f"{TOP:.0%}+, the same for every party.")
else:
    st.dataframe(mt.drop(columns=["mandal_code"]).sort_values(["predicted seat", "population"],
                                                              ascending=[True, False]),
                 hide_index=True, width="stretch", column_config=mcols)
