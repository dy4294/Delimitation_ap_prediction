"""Map: predicted new seats, today's (2008) constituencies and party heat maps by mandal, for a district or the whole
state. Reads batch outputs only (`delim --map-shapes`, stage `mandals`). Displays only.
"""
from __future__ import annotations

import json

import pandas as pd
import pydeck as pdk
import streamlit as st

st.set_page_config(page_title="Map · AP Delimitation", page_icon="🗺️", layout="wide")

from common import config, data_or_stop, data_warnings, scenario_sidebar  # noqa: E402
from delimitation.dashboard import count_colour, seat_colour, seat_labels, share_colour, view_for  # noqa: E402

STATE = "All of Andhra Pradesh"
cfg = config()
D = data_or_stop()
scenario = scenario_sidebar(D, cfg)
dash = cfg.raw.get("dashboard", {})
col = dash.get("vote_share_colours", {})
LOW, HIGH, TOP = col.get("low", "#f7fbff"), col.get("high", "#08306b"), float(col.get("top_share", 0.7))

dist = D.districts(scenario)
if dist.empty or "silver.map_villages" not in D.tables or not D.has("predicted_node_seat"):
    st.title("Map")
    st.info("The map needs map shapes and the predicted seats. Run:")
    st.code(f"delim --map-shapes\ndelim --stage mandals --scenario {scenario}", language="bash")
    st.stop()

names = dict(zip(dist["district_name"], dist["district_code"]))
dnames = {c: n for n, c in names.items()}
parties, elections = D.vote_options(scenario)
years = sorted({y for y, _ in elections}, reverse=True)

# ---------------------------------------------------------------- controls
with st.sidebar:
    pick = st.selectbox("Area", [STATE] + list(names), key="map_area",
                        help="A district, or the whole state (slower to draw)")
    code = None if pick == STATE else names[pick]
    modes = ["Predicted new seats"]
    if parties:
        party = st.selectbox("Party", parties, index=parties.index(dash.get("default_party", parties[0]))
                             if dash.get("default_party") in parties else 0, key="party")
        election = st.radio("Election type", ["Assembly", "Lok Sabha"], horizontal=True, key="map_election")
        modes += [f"Heat map: {party} vote share", f"{party}: elections led (of 3)", f"{party}: majorities (of 3)"]
    else:
        party, election = None, "Assembly"
    mode = st.radio("Colour by", modes, index=1 if len(modes) > 1 else 0, key="map_mode")
    year = st.select_slider("Year", options=sorted(years), value=max(years), key="map_year") \
        if mode.startswith("Heat") and years else None
    seats = D.predicted_seats(scenario, code) if code else D.table("predicted_seats", scenario)
    labels = seat_labels(seats, dnames)
    ac_pick, seat_pick = "—", "—"
    if code:
        acs = D.current_acs(scenario, code)
        ac_pick = st.selectbox("Today's constituency (2008)",
                               ["—"] + [f"{a} · {n}" for a, n in zip(acs["ac_2008"], acs["ac_2008_name"])],
                               key="ac_2008_pick")
        seat_pick = st.selectbox("New seat", ["—"] + sorted(seats["ac_id"], key=lambda s: int(s.rsplit("-", 1)[1])),
                                 format_func=lambda s: labels.get(s, s), key="seat_pick")

# ---------------------------------------------------------------- data
v = D.map_villages(scenario, code)
if v.empty:
    st.warning("No village outlines for this area.")
    st.stop()
mand = D.district_mandals(scenario, code) if code else D.table("mandal_seats", scenario)
mnames = dict(zip(mand["mandal_code"], mand["mandal_name"]))
rec = D.mandal_record(scenario, code, party, election) if party else pd.DataFrame()
rec_by = rec.set_index("mandal_code") if len(rec) else None
v["mandal_code"] = v["mandal_2011_code"].astype(str).str.zfill(5)
v["mandal"] = v["mandal_code"].map(mnames).fillna(v["mandal_code"])
v["polygon"] = v["ring"].map(json.loads)
v["seat"] = v["predicted_seat"].map(lambda s: labels.get(s, s) if isinstance(s, str) else "—")
if "ac_2008_no" in v:
    v["ac_2008_no"] = pd.to_numeric(v["ac_2008_no"], errors="coerce").astype("float64")   # NA -> NaN
    v["ac_2008"] = v["ac_2008_no"].map(lambda a: "city ward" if pd.isna(a) else str(int(a)))
else:
    v["ac_2008_no"], v["ac_2008"] = float("nan"), "—"

sel_ac = ac_pick.split(" · ")[0] if ac_pick != "—" else None
moves, city = D.moves_of(scenario, sel_ac) if sel_ac else (pd.DataFrame(), None)


def chip(rgb, label, w=11):
    return (f"<span style='display:inline-block;width:{w}px;height:11px;background:rgb({rgb[0]},{rgb[1]},{rgb[2]});"
            f"border:1px solid #bbb;margin:0 3px 0 10px'></span>{label}")


# ---------------------------------------------------------------- colours (display only)
if mode == modes[0]:
    palette = seat_colour(list(seats["ac_id"]))
    v["fill"] = v["predicted_seat"].map(lambda s: palette.get(s, [200, 200, 200]))
    legend_html = " ".join(chip(c, labels.get(s, s)) for s, c in
                           sorted(palette.items(), key=lambda kv: int(kv[0].rsplit("-", 1)[1]))) if code else \
        "Each colour is one predicted new seat (263 in all). Pick a district to see seat names."
elif mode.startswith("Heat"):
    colname = f"share_{year}"
    v["share"] = pd.to_numeric(v["mandal_code"].map(rec_by[colname]), errors="coerce").astype("float64") \
        if rec_by is not None and colname in rec_by else float("nan")
    v["fill"] = v["share"].map(lambda x: share_colour(x, LOW, HIGH, TOP))
    legend_html = f"<b>{party} share of valid votes, {year} {election}:</b>" + "".join(
        chip(share_colour(x, LOW, HIGH, TOP), f"{x:.0%}", 22) for x in (0, 0.15, 0.3, 0.45, 0.6, TOP)) + \
        chip([200, 200, 200], "no data", 22)
else:
    key = "wins" if "led" in mode else "majorities"
    v[key] = pd.to_numeric(v["mandal_code"].map(rec_by[key]), errors="coerce").astype("float64") \
        if rec_by is not None else float("nan")
    v["fill"] = v[key].map(lambda n: count_colour(n, 3, LOW, HIGH))
    what = "led (most votes)" if key == "wins" else "won over 50%"
    legend_html = f"<b>Elections {party} {what} in the mandal, 2014-2024 {election}:</b>" + "".join(
        chip(count_colour(n, 3, LOW, HIGH), f"{n} of 3", 22) for n in (0, 1, 2, 3))

if seat_pick != "—":
    v["fill"] = [f + [240] if s == seat_pick else f + [45] for f, s in zip(v["fill"], v["predicted_seat"])]
elif sel_ac and sel_ac.isdigit():
    v["fill"] = [f + [240] if (not pd.isna(a) and str(int(a)) == sel_ac) else f + [55]
                 for f, a in zip(v["fill"], v["ac_2008_no"])]
else:
    v["fill"] = [f + [225] for f in v["fill"]]

if rec_by is not None:
    share_cols = sorted(c for c in rec_by.columns if c.startswith("share_"))

    def rec_text(m):
        if m not in rec_by.index:
            return f"{party}: no data"
        r = rec_by.loc[m]
        sh = " · ".join(f"{c[-4:]}: {r[c]:.0%}" for c in share_cols if not pd.isna(r[c]))
        return (f"{party} ({election}) {sh}<br/>led {int(r['wins'])} of {int(r['years'])}"
                f"{' (' + r['years_won'] + ')' if r['years_won'] else ''}, over 50% {int(r['majorities'])}")
    v["record"] = v["mandal_code"].map(rec_text)
else:
    v["record"] = ""

# ---------------------------------------------------------------- map first
title = pick if code else "Andhra Pradesh"
heading = f"{party} vote share {year} ({election})" if mode.startswith("Heat") else mode
st.markdown(f"### {title} — {heading}")
data_warnings(D, scenario, cfg, compact=True)
layers = [pdk.Layer("PolygonLayer", data=v[["polygon", "fill", "name", "mandal", "seat", "ac_2008", "record"]],
                    get_polygon="polygon", get_fill_color="fill", get_line_color=[255, 255, 255, 70],
                    line_width_min_pixels=0.2, stroked=bool(code), filled=True, pickable=True,
                    auto_highlight=True, highlight_color=[255, 200, 0, 160], id="villages")]
if code:
    mshape = D.map_mandals(list(mand["mandal_code"]))
    if len(mshape):
        mshape["path"] = mshape["ring"].map(json.loads)
        layers.append(pdk.Layer("PathLayer", data=mshape[["path", "mandal_name"]], get_path="path",
                                get_color=[30, 30, 30, 220], width_min_pixels=1.4, id="mandals"))
if sel_ac and sel_ac.isdigit():
    ashape = D.map_acs([int(sel_ac)])
    if len(ashape):
        ashape["path"] = ashape["ring"].map(json.loads)
        layers.append(pdk.Layer("PathLayer", data=ashape[["path", "ac_name"]], get_path="path",
                                get_color=[220, 20, 20, 255], width_min_pixels=3.5, id="ac2008"))
focus = v[v["predicted_seat"] == seat_pick] if seat_pick != "—" else v
pts = [p for ring in focus["polygon"] for p in ring]
view = pdk.ViewState(**view_for([p[0] for p in pts], [p[1] for p in pts]))
tooltip = {"html": "<b>{name}</b> · {mandal} mandal<br/>New seat: <b>{seat}</b><br/>"
                   "Today's constituency: {ac_2008}<br/>{record}",
           "style": {"fontSize": "12px", "backgroundColor": "#1f2a37", "color": "white"}}
st.pydeck_chart(pdk.Deck(layers=layers, initial_view_state=view, tooltip=tooltip,
                         map_style=pdk.map_styles.CARTO_LIGHT), height=680)
st.markdown(f"<div style='font-size:0.85rem;line-height:2'>{legend_html}</div>", unsafe_allow_html=True)
st.caption("Hover a village for its mandal, new seat, today's constituency and the party's record. Mandal borders in "
           "black; today's constituency, when picked, in red. Same colour scale for every party. Boundaries: Survey "
           "of India (via datta07/INDIAN-SHAPEFILES). Describes possible maps; it does not recommend any.")

# ---------------------------------------------------------------- today's constituency -> new seats
if sel_ac:
    st.subheader(f"Where {ac_pick.split(' · ', 1)[1]} moves")
    if city:
        st.info(f"This constituency lies entirely in **{city}**, which the map splits into census wards. The census "
                f"does not say which ward belongs to which 2008 constituency, so this is how the whole city is shared "
                f"among the new seats.")
    if len(moves):
        t = moves[["predicted_seat", "population", "share_of_2008_ac", "mandals"]].copy()
        t["predicted_seat"] = t["predicted_seat"].map(lambda s: labels.get(s, s))
        t["share_of_2008_ac"] = t["share_of_2008_ac"] * 100
        st.dataframe(t, hide_index=True, width="stretch", column_config={
            "predicted_seat": "New seat", "population": st.column_config.NumberColumn("People (2011)", format="%d"),
            "share_of_2008_ac": st.column_config.ProgressColumn("Share", format="%.0f%%", min_value=0,
                                                                max_value=100),
            "mandals": st.column_config.TextColumn("Mandals involved", width="large")})

# ---------------------------------------------------------------- selected new seat
if seat_pick != "—":
    s = seats.set_index("ac_id").loc[seat_pick]
    st.subheader(labels.get(seat_pick, seat_pick))
    st.markdown(f"**Reserved:** {s.get('category', '—')} · **Lok Sabha seat no.:** {s.get('pc_no', '—')} · "
                f"**Population:** {int(s['population']):,} · **Mandals:** {s['mandals']}")
    srec = D.seat_record(scenario, code, party, election) if party else pd.DataFrame()
    if len(srec) and seat_pick in set(srec["ac_id"]):
        r = srec.set_index("ac_id").loc[seat_pick]
        sh = " · ".join(f"{c[-4:]}: {r[c]:.0%}" for c in sorted(srec.columns)
                        if c.startswith("share_") and not pd.isna(r[c]))
        st.markdown(f"**{party}, {election}** on this seat's area: {sh}. Led in {int(r['wins'])} of "
                    f"{int(r['years'])} elections ({r['years_won'] or '—'}); over 50% in {int(r['majorities'])} "
                    f"({r['years_majority'] or '—'}).")

# ---------------------------------------------------------------- mandal record table
if len(rec):
    st.subheader(f"{party} by mandal — {title}, {election}")
    pm = (D.predicted_mandals(scenario, code) if code else D.table("predicted_mandals", scenario)) \
        .set_index("mandal_code")
    t = rec.copy()
    t["seat_id"] = t["mandal_code"].map(pm["predicted_seat"])
    t["new seat"] = t["seat_id"].map(lambda s: labels.get(s, s) if isinstance(s, str) else "—")
    shares = sorted(c for c in t.columns if c.startswith("share_"))
    for c in shares:
        t[c] = t[c] * 100
    boxes = st.columns(4)
    for box, n in zip(boxes, (3, 2, 1, 0)):
        box.metric(f"Mandals led in {n} of 3" if n else "Mandals never led", int((t["wins"] == n).sum()))
    if seat_pick != "—":
        t = t[t["seat_id"] == seat_pick]
    st.dataframe(t.sort_values(["wins", "majorities"], ascending=False)[
        ["mandal_name", "new seat", "wins", "years_won", "majorities", "years_majority"] + shares],
        hide_index=True, width="stretch", column_config={
            "mandal_name": "Mandal", "wins": "Led (of 3)", "years_won": "Years led",
            "majorities": "Over 50% (of 3)", "years_majority": "Years over 50%",
            **{c: st.column_config.ProgressColumn(f"Share {c[-4:]}", format="%.0f%%", min_value=0, max_value=100)
               for c in shares}})
