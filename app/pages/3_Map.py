"""Map: which new seat each mandal joins, where today's constituencies go, and how a party did in each mandal
(2014 / 2019 / 2024), for the whole state or one district. Reads batch outputs only (`delim --map-shapes`, stage
`mandals`); the page only filters, labels and colours. Displays only.
"""
from __future__ import annotations

import json

import pandas as pd
import pydeck as pdk
import streamlit as st

st.set_page_config(page_title="Map · AP Delimitation", page_icon="🗺️", layout="wide")

from common import config, data_or_stop, data_warnings, scenario_sidebar  # noqa: E402
from delimitation.dashboard import (COUNT_WORDS, class_colour, class_labels, class_style, count_colour_pal,  # noqa: E402
                                    seat_colour, seat_labels, view_for)

STATE = "All of Andhra Pradesh"
MODES = ["New seats", "Vote share", "Times led", "Times over 50%"]
RES = {"SC": "Scheduled Castes (SC)", "ST": "Scheduled Tribes (ST)", "GEN": "General"}

cfg = config()
D = data_or_stop()
scenario = scenario_sidebar(D, cfg)
dash = cfg.raw.get("dashboard", {})
BREAKS = dash.get("share_breaks", [0.30, 0.40, 0.45, 0.50, 0.55, 0.60])
PAL = dash.get("share_palette", ["#ffffcc", "#d9f0a3", "#addd8e", "#78c679", "#41b6c4", "#2c7fb8", "#253494"])
CPAL = dash.get("count_palette", ["#efedf5", "#bcbddc", "#807dba", "#4a1486"])
NODATA = dash.get("no_data_colour", "#bdbdbd")
FADE = int(dash.get("faded_alpha", 90))
LOC_T = float(dash.get("located_threshold", 0.5))

dist = D.districts(scenario)
if dist.empty or "silver.map_villages" not in D.tables or not D.has("predicted_node_seat"):
    st.title("Map")
    st.info("The map needs map shapes and the predicted seats. Run:")
    st.code(f"delim --map-shapes\ndelim --stage mandals --scenario {scenario}", language="bash")
    st.stop()

names = dict(zip(dist["district_name"], dist["district_code"]))
dnames = {c: n for n, c in names.items()}
parties, elections = D.vote_options(scenario)
years = sorted({y for y, _ in elections})
all_seats = D.table("predicted_seats", scenario)
labels = seat_labels(all_seats, dnames)
ac_name = D.ac_names()

# ---------------------------------------------------------------- a click on the map (previous run) selects a seat
ev = st.session_state.get("map_sel")
try:
    clicked = (ev or {}).get("selection", {}).get("objects", {}).get("villages") or []
except AttributeError:
    clicked = []
if clicked:
    sid = clicked[0].get("seat_id")
    if sid and st.session_state.get("_last_click") != sid:
        st.session_state["_last_click"] = sid
        st.session_state["seat_pick"] = sid
        st.session_state["ac_2008_pick"] = "—"
        st.session_state["map_area"] = dnames.get(sid.rsplit("-", 1)[0], STATE)


def clear_selection():
    st.session_state["seat_pick"] = "—"
    st.session_state["ac_2008_pick"] = "—"


# ---------------------------------------------------------------- header + toolbar
st.markdown("## Map — which new seat each mandal joins, and how a party did there")
data_warnings(D, scenario, cfg, compact=True)
t1, t2 = st.columns([1.1, 3])
pick = t1.selectbox("Area", [STATE] + list(names), key="map_area")
code = None if pick == STATE else names[pick]
mode = t2.segmented_control("Colour mandals by", MODES if parties else MODES[:1], key="map_mode",
                            default="Vote share" if parties else "New seats") or "New seats"
party, election, year = None, "Assembly", None
if parties:
    t3, t4, t5 = st.columns([2.2, 1.3, 1.3])
    default_party = dash.get("default_party", parties[0])
    party = t3.pills("Party", parties, key="party", default=default_party if default_party in parties else parties[0]) \
        or default_party
    election = t4.segmented_control("Election", ["Assembly", "Lok Sabha"], key="map_election",
                                    default="Assembly") or "Assembly"
    year = t5.segmented_control("Year", years, key="map_year", default=max(years),
                                disabled=mode != "Vote share") or max(years)

# ---------------------------------------------------------------- sidebar: find
seats = D.predicted_seats(scenario, code) if code else all_seats
sel_ac, seat_pick, ac_label = None, "—", {}
with st.sidebar:
    st.markdown("**Find**")
    if code:
        acs = D.current_acs(scenario, code)
        ac_opts = sorted(acs["ac_2008"], key=lambda a: (not a.isdigit(), int(a) if a.isdigit() else 0, a))
        ac_label = {a: (f"{ac_name.get(int(a), n).replace(' (City)', '')} ({a})" if a.isdigit() else
                        a.replace("city wards: ", "").split(" (")[0] + " city wards")
                    for a, n in zip(acs["ac_2008"], acs["ac_2008_name"])}
        if st.session_state.get("ac_2008_pick") not in ["—"] + ac_opts:
            st.session_state["ac_2008_pick"] = "—"
        st.selectbox("Current constituency (2008 boundaries)", ["—"] + ac_opts, key="ac_2008_pick",
                     format_func=lambda a: "Type a constituency name…" if a == "—" else ac_label.get(a, a))
        seat_ids = sorted(seats["ac_id"], key=lambda s: int(s.rsplit("-", 1)[1]))
        if st.session_state.get("seat_pick") not in ["—"] + seat_ids:
            st.session_state["seat_pick"] = "—"
        st.selectbox("New seat", ["—"] + seat_ids, key="seat_pick",
                     format_func=lambda s: "Pick a new seat…" if s == "—" else labels.get(s, s))
        a = st.session_state.get("ac_2008_pick", "—")
        sel_ac = None if a in (None, "—") else a
        seat_pick = st.session_state.get("seat_pick", "—")
        st.button("Clear selection", on_click=clear_selection, width="stretch")
    else:
        st.caption("Pick a district under **Area**, or click a village on the map, to choose a constituency or seat.")

# ---------------------------------------------------------------- data for the area
v = D.map_villages(scenario, code)
if v.empty:
    st.warning("No village outlines for this area.")
    st.stop()
mand = D.district_mandals(scenario, code) if code else D.table("mandal_seats", scenario)
mnames = dict(zip(mand["mandal_code"], mand["mandal_name"]))
rec = D.mandal_record(scenario, code, party, election) if party else pd.DataFrame()
rec_by = rec.set_index("mandal_code") if len(rec) else None
share_cols = sorted(c for c in rec.columns if c.startswith("share_")) if len(rec) else []
loc_cols = sorted(c for c in rec.columns if c.startswith("located_")) if len(rec) else []

v["mandal_code"] = v["mandal_2011_code"].astype(str).str.zfill(5)
v["mandal"] = v["mandal_code"].map(mnames).fillna(v["mandal_code"])
v["polygon"] = v["ring"].map(json.loads)
v["seat_id"] = v["predicted_seat"].fillna("") if "predicted_seat" in v else ""
v["seat"] = v["seat_id"].map(lambda s: labels.get(s, "—"))
if "ac_2008_no" in v:
    v["ac_2008_no"] = pd.to_numeric(v["ac_2008_no"], errors="coerce").astype("float64")
else:
    v["ac_2008_no"] = float("nan")
v["ac"] = v["ac_2008_no"].map(lambda a: "City ward (not linked to a 2008 constituency)" if pd.isna(a)
                              else f"{ac_name.get(int(a), '')} ({int(a)})".strip())


def rec_value(m, col):
    if rec_by is None or m not in rec_by.index or col not in rec_by.columns:
        return float("nan")
    x = rec_by.at[m, col]
    return float("nan") if pd.isna(x) else x          # pandas NA (DuckDB nullable types) -> NaN


def mean_located(m):
    vals = pd.Series([rec_value(m, c) for c in loc_cols], dtype="float64")
    return vals.mean() if vals.notna().any() else 1.0


# ---------------------------------------------------------------- colours (display only)
ALPHA = 230
if mode == "New seats":
    palette = seat_colour(list(seats["ac_id"]))
    grey = list(bytes.fromhex(NODATA[1:]))
    v["fill"] = v["seat_id"].map(lambda s: palette.get(s, grey))
    v["faded"] = False
elif mode == "Vote share":
    v["val"] = pd.to_numeric(v["mandal_code"].map(lambda m: rec_value(m, f"share_{year}")), errors="coerce")
    v["fill"] = v["val"].map(lambda x: class_colour(x, BREAKS, PAL, NODATA))
    loc = pd.to_numeric(v["mandal_code"].map(lambda m: rec_value(m, f"located_{year}")), errors="coerce")
    v["faded"] = loc.fillna(1.0) < LOC_T
else:
    key = "wins" if mode == "Times led" else "majorities"
    v["val"] = pd.to_numeric(v["mandal_code"].map(lambda m: rec_value(m, key)), errors="coerce")
    v["fill"] = v["val"].map(lambda n: count_colour_pal(n, CPAL, NODATA))
    v["faded"] = pd.to_numeric(v["mandal_code"].map(mean_located), errors="coerce").fillna(1.0) < LOC_T

if seat_pick != "—":
    selected = v["seat_id"] == seat_pick
elif sel_ac and sel_ac.isdigit():
    selected = v["ac_2008_no"].map(lambda a: not pd.isna(a) and str(int(a)) == sel_ac)
else:
    selected = None
if selected is not None and not bool(selected.any()):
    selected = None                                     # e.g. a city-only constituency: nothing to highlight
v["fill"] = [f + [(FADE if fd else ALPHA) if (selected is None or s) else 70]
             for f, fd, s in zip(v["fill"], v["faded"], selected if selected is not None else [True] * len(v))]


def fmt_shares(m):
    vals = [(c[-4:], rec_value(m, c)) for c in share_cols]
    return " · ".join(f"{y}: {x:.0%}" for y, x in vals if not pd.isna(x)) or "no data"


def count_line(m):
    w, mj, y = rec_value(m, "wins"), rec_value(m, "majorities"), rec_value(m, "years")
    if pd.isna(w):
        return ""
    return f"Most votes: {COUNT_WORDS[int(w)].lower()} · over 50%: {COUNT_WORDS[int(mj)].lower()} (of {int(y)})"


if rec_by is not None:
    v["line1"] = v["mandal_code"].map(lambda m: f"{party} ({election}) {fmt_shares(m)}")
    v["line2"] = v["mandal_code"].map(count_line)
    v["quality"] = v["faded"].map(lambda f: "≈ mostly the constituency average, not mandal data" if f else "")
else:
    v["line1"] = v["line2"] = v["quality"] = ""

# ---------------------------------------------------------------- layers
layers = [pdk.Layer("PolygonLayer", id="villages",
                    data=v[["polygon", "fill", "name", "mandal", "seat", "seat_id", "ac", "line1", "line2",
                            "quality"]],
                    get_polygon="polygon", get_fill_color="fill", get_line_color=[255, 255, 255, 60],
                    line_width_min_pixels=0.15, stroked=bool(code), filled=True, pickable=True,
                    auto_highlight=True, highlight_color=[255, 170, 0, 150])]
if code:
    mshape = D.map_mandals(list(mand["mandal_code"]))
    if len(mshape):
        mshape["path"] = mshape["ring"].map(json.loads)
        layers.append(pdk.Layer("PathLayer", id="mandals", data=mshape[["path"]], get_path="path",
                                get_color=[90, 90, 90, 170], width_min_pixels=0.8))
lines = D.seat_lines(scenario, code)
if len(lines):
    lines["p"] = lines["path"].map(json.loads)
    layers.append(pdk.Layer("PathLayer", id="seat_lines", data=lines[["p"]], get_path="p",
                            get_color=[20, 20, 20, 230], width_min_pixels=2.2 if code else 0.8))
    if seat_pick != "—":
        own = lines[(lines["seat_a"] == seat_pick) | (lines["seat_b"] == seat_pick)]
        layers.append(pdk.Layer("PathLayer", id="seat_selected", data=own[["p"]], get_path="p",
                                get_color=[255, 140, 0, 255], width_min_pixels=4.5))
if sel_ac and sel_ac.isdigit():
    ashape = D.map_acs([int(sel_ac)])
    if len(ashape):
        ashape["path"] = ashape["ring"].map(json.loads)
        layers.append(pdk.Layer("PathLayer", id="ac2008", data=ashape[["path"]], get_path="path",
                                get_color=[200, 20, 20, 255], width_min_pixels=3.5))

focus = v[selected] if selected is not None and bool(selected.any()) else v
pts = [p for ring in focus["polygon"] for p in ring]
view = pdk.ViewState(**view_for([p[0] for p in pts], [p[1] for p in pts], width_px=820, height_px=580))
tooltip = {"html": "<b>{name}</b> · {mandal} mandal<br/>New seat: <b>{seat}</b><br/>Current constituency: {ac}"
                   "<br/>{line1}<br/>{line2}<br/><i>{quality}</i>",
           "style": {"fontSize": "12px", "backgroundColor": "#1f2a37", "color": "white", "maxWidth": "360px"}}
basemap = getattr(pdk.map_styles, "CARTO_LIGHT_NO_LABELS", None) or pdk.map_styles.CARTO_LIGHT
deck = pdk.Deck(layers=layers, initial_view_state=view, tooltip=tooltip, map_style=basemap)

# ---------------------------------------------------------------- map + side panel
left, right = st.columns([3, 1.25])
with left:
    try:
        st.pydeck_chart(deck, height=580, on_select="rerun", selection_mode="single-object", key="map_sel")
    except TypeError:                                    # older Streamlit without map selection
        st.pydeck_chart(deck, height=580)


def chip(hexcol, label, w=18, extra=""):
    return (f"<span style='display:inline-block;width:{w}px;height:12px;background:{hexcol};border:1px solid #999;"
            f"vertical-align:middle;margin:0 4px 0 12px;{extra}'></span>{label}")


if mode == "Vote share":
    legend = f"<b>{party} share of valid votes, {year} {election}</b>" + "".join(
        chip(c, lab) for c, lab in zip(PAL, class_labels(BREAKS))) + chip(NODATA, "no data")
elif mode in ("Times led", "Times over 50%"):
    what = "had the most votes" if mode == "Times led" else "won over 50%"
    legend = f"<b>In how many of the {election} elections 2014 / 2019 / 2024 {party} {what} in the mandal</b>" + \
        "".join(chip(c, w) for c, w in zip(CPAL, COUNT_WORDS)) + chip(NODATA, "no data")
else:
    legend = "<b>Each colour is one predicted new seat</b> (colours repeat; thick lines are seat borders)."
if mode != "New seats":
    legend += chip("#999999", "pale = ≈ constituency average, not mandal data", extra="opacity:0.35")
legend += chip("transparent", "seat border", extra="border:0;border-top:3px solid #141414;height:0") + \
    chip("transparent", "current constituency", extra="border:0;border-top:3px solid #c81414;height:0")
with left:
    st.markdown(f"<div style='font-size:0.85rem;line-height:2.1'>{legend}</div>", unsafe_allow_html=True)
    st.caption("Click a village to select its new seat · hover for details · thin grey lines = mandals · "
               "same colours for every party · boundaries: Survey of India (via datta07/INDIAN-SHAPEFILES). "
               "Describes possible maps; it does not recommend any.")

scope_rec = rec.copy()
if len(scope_rec):
    pm_all = (D.predicted_mandals(scenario, code) if code else D.table("predicted_mandals", scenario)) \
        .set_index("mandal_code")
    scope_rec["seat_id"] = scope_rec["mandal_code"].map(pm_all["predicted_seat"])
scope_name = pick
if seat_pick != "—" and len(scope_rec):
    scope_rec, scope_name = scope_rec[scope_rec["seat_id"] == seat_pick], labels.get(seat_pick, seat_pick)
elif sel_ac and len(scope_rec):
    mcodes = set(v.loc[selected, "mandal_code"]) if selected is not None else set()
    scope_rec, scope_name = scope_rec[scope_rec["mandal_code"].isin(mcodes)], ac_label.get(sel_ac, sel_ac)

with right:
    if seat_pick != "—":
        s = all_seats.set_index("ac_id").loc[seat_pick]
        st.markdown(f"#### {labels.get(seat_pick, seat_pick)}")
        st.metric("Reservation", RES.get(s.get("category"), s.get("category", "—")))
        c1, c2 = st.columns(2)
        c1.metric("Lok Sabha seat", int(s["pc_no"]) if not pd.isna(s.get("pc_no")) else "—")
        c2.metric("People (2011)", f"{int(s['population']):,}",
                  f"{s['deviation']:+.1%} vs average seat" if not pd.isna(s.get("deviation")) else None,
                  delta_color="off")
        st.metric("Same mandal grouping", f"{s['p_grouping']:.0%} of maps",
                  help="How often this exact group of mandals forms a seat across the simulated maps")
        st.caption(f"Mandals: {s['mandals']}")
        if party and D.has("predicted_seat_votes"):
            allv = D.rows("predicted_seat_votes", scenario, ac_id=seat_pick, party=party, election=election)
            if len(allv):
                rows = [f"{int(r.year)}: **{r.share:.0%}** ({r.share_p05:.0%}–{r.share_p95:.0%})"
                        for r in allv.sort_values("year").itertuples() if not pd.isna(r.share)]
                st.markdown(f"**{party}, {election}** on this seat's area  \n" + "  \n".join(rows))
                st.caption("Range: the same area across all simulated maps (5th–95th percentile).")
        st.button("Clear selection", on_click=clear_selection, key="clear2")
    elif sel_ac:
        st.markdown(f"#### {ac_label.get(sel_ac, sel_ac)}")
        st.caption("Current constituency (2008 boundaries). Where its people go: tab *Current constituency → new "
                   "seats* below.")
        st.button("Clear selection", on_click=clear_selection, key="clear3")
    else:
        st.markdown(f"#### {pick}")
        st.caption("Click a village on the map to select its new seat.")
    if len(scope_rec):
        st.markdown(f"**{party} in {scope_name}**: mandals by number of {election} elections (2014 / 2019 / 2024) "
                    f"with the most votes", unsafe_allow_html=True)
        for n in (3, 2, 1, 0):
            st.markdown(f"{chip(CPAL[n], '', 14)} {COUNT_WORDS[n]}: **{int((scope_rec['wins'] == n).sum())}**",
                        unsafe_allow_html=True)

# ---------------------------------------------------------------- details below the map
tab_m, tab_ac, tab_about = st.tabs(["Mandals", "Current constituency → new seats", "About this map"])
with tab_m:
    if len(scope_rec):
        t = scope_rec.copy()
        t["new seat"] = t["seat_id"].map(lambda s: labels.get(s, "—") if isinstance(s, str) else "—")
        if loc_cols:
            t["data"] = t["mandal_code"].map(lambda m: "≈ constituency avg" if mean_located(m) < LOC_T
                                             else "mandal level")
        t["Most votes"] = t["wins"].map(lambda n: COUNT_WORDS[int(n)])
        t["Over 50%"] = t["majorities"].map(lambda n: COUNT_WORDS[int(n)])
        show = t.sort_values(["wins", "majorities"], ascending=False)[
            ["mandal_name", "new seat", "Most votes", "years_won", "Over 50%", "years_majority"] + share_cols +
            (["data"] if loc_cols else [])].rename(columns={"mandal_name": "Mandal", "years_won": "Years most votes",
                                                           "years_majority": "Years over 50%", "data": "Data",
                                                           **{c: c[-4:] for c in share_cols}})
        yrs = [c[-4:] for c in share_cols]
        st.dataframe(show.style.map(lambda x: class_style(x, BREAKS, PAL), subset=yrs)
                     .format({y: "{:.0%}" for y in yrs}, na_rep="—"), hide_index=True, width="stretch")
        st.caption(f"{party} share of valid votes per year, coloured like the map. 'Most votes' / 'Over 50%' count "
                   f"the {election} elections 2014, 2019, 2024 (mandals moved to Andhra Pradesh in 2014: 2019 and "
                   f"2024 only). '≈ constituency avg': most of the mandal's figure is its constituency's average.")
    else:
        st.info("No mandal results for this selection.")

with tab_ac:
    if not code:
        st.info("Pick a district under **Area**, then a current constituency in the sidebar.")
    elif not sel_ac:
        st.info("Pick a current constituency (2008 boundaries) in the sidebar to see which new seats its people "
                "move to.")
    else:
        moves, city = D.moves_of(scenario, sel_ac)
        st.markdown(f"#### {ac_label.get(sel_ac, sel_ac)} today → new seats on the predicted map")
        if city:
            st.info(f"{city.split(' (')[0]} is mapped by census ward, and the census does not say which ward is in "
                    f"which 2008 constituency. So this shows how the whole city is shared among new seats, not this "
                    f"constituency alone.")
        if len(moves):
            t = moves[["predicted_seat", "population", "share_of_2008_ac", "mandals"]].copy()
            pcols = []
            srec = D.seat_record(scenario, code, party, election) if party else pd.DataFrame()
            if len(srec):
                sr = srec.set_index("ac_id")
                for c in sorted(c for c in srec.columns if c.startswith("share_")):
                    t[f"{party} {c[-4:]}"] = t["predicted_seat"].map(sr[c]) * 100
                    pcols.append(f"{party} {c[-4:]}")
                t["Most votes"] = t["predicted_seat"].map(sr["wins"]).map(
                    lambda n: COUNT_WORDS[int(n)] if not pd.isna(n) else "—")
            t["Reserved"] = t["predicted_seat"].map(all_seats.set_index("ac_id")["category"]).map(
                lambda c: RES.get(c, c))
            t["predicted_seat"] = t["predicted_seat"].map(lambda s: labels.get(s, s))
            t["share_of_2008_ac"] = t["share_of_2008_ac"] * 100
            st.dataframe(t, hide_index=True, width="stretch", column_config={
                "predicted_seat": "New seat",
                "population": st.column_config.NumberColumn("People (2011)", format="localized"),
                "share_of_2008_ac": st.column_config.ProgressColumn("Share of today's constituency", format="%.0f%%",
                                                                    min_value=0, max_value=100),
                "mandals": st.column_config.TextColumn("Mandals involved", width="medium"),
                **{c: st.column_config.NumberColumn(c, format="%.0f%%") for c in pcols}})
            if pcols:
                st.caption(f"{party} columns: share of valid votes on each new seat's whole area ({election}).")

with tab_about:
    st.markdown(f"""
- **Predicted map**: of all simulated legal maps, the one most similar to the others. Seats stay inside a district, \
use whole mandals where population allows, and are within ±10% of the average seat. New-seat numbers are our \
labels, not official numbers.
- **Vote share**: each 2014 / 2019 / 2024 polling booth is placed in its 2011 mandal (reported mandal, village \
name, same polling station in an earlier year), else the constituency's votes are shared out. Pale mandals: less \
than {LOC_T:.0%} of the votes could be placed in the mandal itself, so the figure is mostly the constituency \
average. 2024 Assembly comes from constituency totals only.
- **Most votes / Over 50%**: in how many of the three elections the party had the most votes among the named \
parties, or more than half of valid votes, in the mandal.
- **City wards** have no link to 2008 constituencies in the census.
- One colour scale for every party. The tool describes possible maps; it does not recommend any.""")
