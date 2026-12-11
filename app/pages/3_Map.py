"""Map: the predicted new seats on a map of a district, where today's (2008) constituencies move, and each mandal's
party record (2014 / 2019 / 2024). Reads batch outputs only (`delim --map-shapes`, stage `mandals`). Displays only.
"""
from __future__ import annotations

import json

import pandas as pd
import pydeck as pdk
import streamlit as st

st.set_page_config(page_title="Map · AP Delimitation", page_icon="🗺️", layout="wide")

from common import config, data_or_stop, data_warnings, scenario_sidebar  # noqa: E402
from delimitation.dashboard import count_colour, seat_colour  # noqa: E402

cfg = config()
D = data_or_stop()
scenario = scenario_sidebar(D, cfg)
dash = cfg.raw.get("dashboard", {})
col = dash.get("vote_share_colours", {})
LOW, HIGH = col.get("low", "#f7fbff"), col.get("high", "#08306b")

st.title("Map — new seats, today's constituencies and party record by mandal")
st.caption("Village outlines coloured by the predicted new assembly seat (the most typical simulated legal map), "
           "with mandal boundaries. Pick today's constituency to see where its people move, or colour mandals by "
           "a party's record. Describes possible maps; it does not recommend any. Boundaries: Survey of India "
           "(via datta07/INDIAN-SHAPEFILES).")
data_warnings(D, scenario, cfg)

dist = D.districts(scenario)
if dist.empty or "silver.map_villages" not in D.tables or not D.has("predicted_node_seat"):
    st.info("The map needs map shapes and the predicted seats. Run:")
    st.code(f"delim --map-shapes\ndelim --stage mandals --scenario {scenario}", language="bash")
    st.stop()

names = dict(zip(dist["district_name"], dist["district_code"]))
parties, _ = D.vote_options(scenario)
with st.sidebar:
    pick = st.selectbox("District", list(names), key="district")
    code = names[pick]
    modes = ["Predicted new seats"]
    if parties:
        party = st.selectbox("Party", parties, index=parties.index(dash.get("default_party", parties[0]))
                             if dash.get("default_party") in parties else 0, key="party")
        election = st.radio("Elections", ["Assembly", "Lok Sabha"], horizontal=True, key="map_election")
        modes += [f"{party}: elections led in mandal", f"{party}: majorities (over 50%) in mandal"]
    else:
        party, election = None, "Assembly"
    mode = st.radio("Colour by", modes, key="map_mode")
    acs = D.current_acs(scenario, code)
    ac_opts = ["—"] + [f"{a} · {n}" for a, n in zip(acs["ac_2008"], acs["ac_2008_name"])]
    ac_pick = st.selectbox("Today's constituency (2008)", ac_opts, key="ac_2008_pick")
    seats = D.predicted_seats(scenario, code)
    seat_pick = st.selectbox("New seat", ["—"] + list(seats["ac_id"]), key="seat_pick")

v = D.map_villages(scenario, code)
if v.empty:
    st.warning("No village outlines for this district.")
    st.stop()
mand = D.district_mandals(scenario, code)
mnames = dict(zip(mand["mandal_code"], mand["mandal_name"]))
rec = D.mandal_record(scenario, code, party, election) if party else pd.DataFrame()
rec_by = rec.set_index("mandal_code") if len(rec) else None
v["mandal_code"] = v["mandal_2011_code"].astype(str).str.zfill(5)
v["mandal"] = v["mandal_code"].map(mnames).fillna(v["mandal_code"])
v["polygon"] = v["ring"].map(json.loads)

# ---------------------------------------------------------------- colours (display only)
sel_ac = ac_pick.split(" · ")[0] if ac_pick != "—" else None
moves, city = D.moves_of(scenario, sel_ac) if sel_ac else (pd.DataFrame(), None)
if mode == modes[0]:
    palette = seat_colour(list(seats["ac_id"]))
    v["fill"] = v["predicted_seat"].map(lambda s: palette.get(s, [200, 200, 200]))
    legend = [(s, palette[s]) for s in sorted(palette)]
else:
    key = "wins" if "led" in mode else "majorities"
    v[key] = v["mandal_code"].map(rec_by[key]) if rec_by is not None else None
    v["fill"] = v[key].map(lambda n: count_colour(n, 3, LOW, HIGH))
    legend = [(f"{n} of 3", count_colour(n, 3, LOW, HIGH)) for n in (0, 1, 2, 3)] + [("no data", [200, 200, 200])]
if seat_pick != "—":
    v["fill"] = [f + [235] if s == seat_pick else f + [60] for f, s in zip(v["fill"], v["predicted_seat"])]
elif sel_ac and sel_ac.isdigit():
    v["fill"] = [f + [235] if (a == a and str(int(a)) == sel_ac) else f + [70]
                 for f, a in zip(v["fill"], v["ac_2008_no"])]
else:
    v["fill"] = [f + [210] for f in v["fill"]]
if rec_by is not None:
    v["record"] = v["mandal_code"].map(lambda m: (f"led {int(rec_by.at[m, 'wins'])}/{int(rec_by.at[m, 'years'])} "
                                                  f"({rec_by.at[m, 'years_won'] or '—'}), majority "
                                                  f"{int(rec_by.at[m, 'majorities'])} ({rec_by.at[m, 'years_majority'] or '—'})")
                                       if m in rec_by.index else "no data")
else:
    v["record"] = ""
v["ac_2008"] = v["ac_2008_no"].map(lambda a: str(int(a)) if a == a else "city ward") if "ac_2008_no" in v else ""

layers = [pdk.Layer("PolygonLayer", data=v[["polygon", "fill", "name", "mandal", "predicted_seat", "ac_2008",
                                            "record"]],
                    get_polygon="polygon", get_fill_color="fill", get_line_color=[255, 255, 255, 90],
                    line_width_min_pixels=0.3, stroked=True, filled=True, pickable=True, id="villages")]
mshape = D.map_mandals(list(mand["mandal_code"]))
if len(mshape):
    mshape["path"] = mshape["ring"].map(json.loads)
    layers.append(pdk.Layer("PathLayer", data=mshape[["path", "mandal_name"]], get_path="path",
                            get_color=[40, 40, 40, 200], width_min_pixels=1.2, id="mandals"))
if sel_ac and sel_ac.isdigit():
    ashape = D.map_acs([int(sel_ac)])
    if len(ashape):
        ashape["path"] = ashape["ring"].map(json.loads)
        layers.append(pdk.Layer("PathLayer", data=ashape[["path", "ac_name"]], get_path="path",
                                get_color=[200, 30, 30, 255], width_min_pixels=3, id="ac2008"))
pts = [p for ring in v["polygon"] for p in ring]
xs, ys = [p[0] for p in pts], [p[1] for p in pts]
span = max(max(xs) - min(xs), max(ys) - min(ys), 0.05)
zoom = max(6.0, min(12.0, 8.9 - __import__("math").log2(span / 0.6)))
view = pdk.ViewState(longitude=(min(xs) + max(xs)) / 2, latitude=(min(ys) + max(ys)) / 2, zoom=zoom)
tooltip = {"html": "<b>{name}</b><br/>Mandal: {mandal}<br/>New seat: {predicted_seat}<br/>"
                   "Today's constituency: {ac_2008}<br/>{record}",
           "style": {"fontSize": "12px"}}
st.pydeck_chart(pdk.Deck(layers=layers, initial_view_state=view, tooltip=tooltip,
                         map_style=pdk.map_styles.CARTO_LIGHT), use_container_width=True, height=620)
st.markdown(" ".join(f"<span style='display:inline-block;width:12px;height:12px;background:rgb({c[0]},{c[1]},{c[2]});"
                     f"border:1px solid #999;margin:0 4px 0 10px'></span>{label}" for label, c in legend),
            unsafe_allow_html=True)
if mode != modes[0]:
    st.caption(f"{party}, {election} elections 2014 / 2019 / 2024 (mandals moved to Andhra Pradesh in 2014 have "
               f"2019 and 2024 only). **Led** = most votes among the named parties in the mandal; **majority** = "
               f"over half of valid votes. Mandals placed from constituency totals show their constituency's "
               f"average (see Predicted seats: 'Located in mandal'). The same scale is used for every party.")

# ---------------------------------------------------------------- today's constituency -> new seats
if sel_ac:
    st.subheader(f"Where {ac_pick.split(' · ', 1)[1]} moves")
    if city:
        st.info(f"This constituency is entirely inside **{city}**, which the map splits into census wards. The census "
                f"does not say which ward belongs to which 2008 constituency, so below is how the city's wards as a "
                f"whole are shared among the new seats.")
    if len(moves):
        t = moves[["predicted_seat", "population", "share_of_2008_ac", "mandals"]].copy()
        t["share_of_2008_ac"] = t["share_of_2008_ac"] * 100
        st.dataframe(t, hide_index=True, use_container_width=True, column_config={
            "predicted_seat": "New seat", "population": st.column_config.NumberColumn("People (2011)", format="%d"),
            "share_of_2008_ac": st.column_config.NumberColumn("Share", format="%.0f%%"),
            "mandals": st.column_config.TextColumn("Mandals involved", width="large")})

# ---------------------------------------------------------------- selected new seat
if seat_pick != "—":
    s = seats.set_index("ac_id").loc[seat_pick]
    st.subheader(f"New seat {seat_pick}")
    st.markdown(f"**Reserved:** {s.get('category', '—')} · **Lok Sabha seat no.:** {s.get('pc_no', '—')} · "
                f"**Population:** {int(s['population']):,} · **Mandals:** {s['mandals']}")
    srec = D.seat_record(scenario, code, party, election) if party else pd.DataFrame()
    if len(srec) and seat_pick in set(srec["ac_id"]):
        r = srec.set_index("ac_id").loc[seat_pick]
        st.markdown(f"**{party}, {election}:** led this area in {int(r['wins'])} of {int(r['years'])} elections "
                    f"({r['years_won'] or '—'}); over 50% in {int(r['majorities'])} ({r['years_majority'] or '—'}).")

# ---------------------------------------------------------------- mandal record table
if len(rec):
    st.subheader(f"{party} record by mandal — {pick}, {election}")
    pm = D.predicted_mandals(scenario, code).set_index("mandal_code")
    t = rec.copy()
    t["new seat"] = t["mandal_code"].map(pm["predicted_seat"])
    shares = sorted(c for c in t.columns if c.startswith("share_"))
    for c in shares:
        t[c] = t[c] * 100
    c1, c2, c3, c4 = st.columns(4)
    for box, n in zip((c1, c2, c3, c4), (3, 2, 1, 0)):
        box.metric(f"Led in {n} of 3" if n else "Never led", int((t["wins"] == n).sum()),
                   help="Mandals where the party had the most votes in that many of the elections")
    if seat_pick != "—":
        t = t[t["new seat"] == seat_pick]
    st.dataframe(t.sort_values(["wins", "majorities"], ascending=False)[
        ["mandal_name", "new seat", "wins", "years_won", "majorities", "years_majority"] + shares],
        hide_index=True, use_container_width=True, column_config={
            "mandal_name": "Mandal", "wins": "Led (of 3)", "years_won": "Years led",
            "majorities": "Over 50% (of 3)", "years_majority": "Years over 50%",
            **{c: st.column_config.NumberColumn(f"Share {c[-4:]}", format="%.1f%%") for c in shares}})
