"""Map: which new seat each mandal joins, where today's constituencies go, and how a party did in each mandal
(2014 / 2019 / 2024), for the whole state or one district. Reads batch outputs only (`delim --map-shapes`, stage
`mandals`); the page only filters, labels and colours. Displays only.

Design rules on this page:
- Neutral: opens on the new seats with no party picked; one colour scale for every party.
- Honest: mandals whose votes are mostly the constituency average keep their colour but carry dots, and counts
  say how many are estimates. Map counts say "x of N maps" (N is small in a QUICK run).
- Fast: the whole state is drawn by mandal (≈700 shapes); villages only inside one district.
"""
from __future__ import annotations

import json

import pandas as pd
import pydeck as pdk
import streamlit as st

st.set_page_config(page_title="Map · AP Delimitation", page_icon="🗺️", layout="wide")

import theme  # noqa: E402
from common import config, data_or_stop, data_warnings, scenario_sidebar  # noqa: E402
from delimitation.dashboard import (FREQ_WORDS, class_colour, class_labels, class_style, count_colour_pal,  # noqa: E402
                                    freq_class, seat_colour_graph, seat_labels, view_for)

theme.inject()
STATE = "All of Andhra Pradesh"
MODES = ["New seats", "Vote share", "Times first", "Majorities"]
RES = {"SC": "Scheduled Castes (SC)", "ST": "Scheduled Tribes (ST)", "GEN": "General"}
RES_TONE = {"SC": "info", "ST": "success", "GEN": "light"}

cfg = config()
D = data_or_stop()
scenario = scenario_sidebar(D, cfg)
dash = cfg.raw.get("dashboard", {})
BREAKS = dash.get("share_breaks", [0.30, 0.40, 0.45, 0.50, 0.55, 0.60])
PAL = dash.get("share_palette", ["#ffffcc", "#d9f0a3", "#addd8e", "#78c679", "#41b6c4", "#2c7fb8", "#253494"])
CPAL = dash.get("count_palette", ["#cfd0e6", "#9e9ac8", "#6a51a3", "#3f007d"])
NODATA = dash.get("no_data_colour", "#bdbdbd")
DOT = dash.get("estimate_dot_colour", "#1d2939")
LOC_T = float(dash.get("located_threshold", 0.5))
GREY = list(bytes.fromhex(NODATA[1:]))
ALPHA, DIM = 225, 55

dist = D.districts(scenario)
if dist.empty or "silver.map_villages" not in D.tables or not D.has("predicted_node_seat"):
    theme.header("Map")
    theme.alert("The map needs map shapes and the predicted seats. Run the two steps below, then reload.", "warning")
    st.code(f"delim --map-shapes\ndelim --stage mandals --scenario {scenario}", language="bash")
    st.stop()

names = dict(zip(dist["district_name"], dist["district_code"]))
dnames = {c: n for n, c in names.items()}
n_maps = int(dist["maps"].max()) if "maps" in dist else 0
parties, elections = D.vote_options(scenario)
years_by_el = {e: sorted({y for y, x in elections if x == e}) for e in ("Assembly", "Lok Sabha")}
all_seats = D.table("predicted_seats", scenario)
seat_by_id = all_seats.set_index("ac_id")
labels = seat_labels(all_seats, dnames)
ac_name = D.ac_names()
all_lines = D.seat_lines(scenario, None)
seat_rgb = seat_colour_graph(list(all_seats["ac_id"]),
                             list(zip(all_lines["seat_a"], all_lines["seat_b"])) if len(all_lines) else [])


def ac_text(a) -> str:
    a = str(a)
    if a.isdigit():
        return f"{ac_name.get(int(a), '').replace(' (City)', '')} ({a})".strip()
    return a.replace("city wards: ", "").split(" (")[0] + " city wards"


# ---------------------------------------------------------------- selection: map click, search, clear
def _click_sig() -> str | None:
    ev = st.session_state.get("map_sel")
    try:
        objs = (ev or {}).get("selection", {}).get("objects", {}).get("areas") or []
    except AttributeError:
        objs = []
    return json.dumps({k: objs[0].get(k) for k in ("title", "sub", "seat_id")}, default=str) if objs else None


def _consume_click():
    st.session_state["_consumed_click"] = _click_sig()     # an old click must not come back after a reset


sig = _click_sig()
if sig and sig != st.session_state.get("_consumed_click"):
    st.session_state["_consumed_click"] = sig
    sid = json.loads(sig).get("seat_id")
    if sid:
        st.session_state["seat_pick"] = sid
        st.session_state["ac_2008_pick"] = "—"
        st.session_state["map_area"] = dnames.get(sid.rsplit("-", 1)[0], STATE)


def clear_selection():
    st.session_state["seat_pick"] = "—"
    st.session_state["ac_2008_pick"] = "—"
    _consume_click()


ctn = D.table("current_to_new", scenario)
find_opts = {}
if len(ctn):
    main_d = (ctn[ctn["ac_2008"].astype(str).str.isdigit()].sort_values("population", ascending=False)
              .drop_duplicates("ac_2008"))
    for a, dc in sorted(zip(main_d["ac_2008"].astype(str), main_d["district_code"]), key=lambda x: int(x[0])):
        find_opts[f"ac|{a}|{dc}"] = f"{ac_text(a)} · current constituency"
for sid in sorted(all_seats["ac_id"], key=lambda s: labels.get(s, s)):
    find_opts[f"seat|{sid}|{sid.rsplit('-', 1)[0]}"] = f"{labels.get(sid, sid)} · new seat"


def on_find():
    k = st.session_state.get("find")
    if not k:
        return
    kind, val, dcode = k.split("|")
    st.session_state["map_area"] = dnames.get(dcode, STATE)
    st.session_state["seat_pick"] = val if kind == "seat" else "—"
    st.session_state["ac_2008_pick"] = val if kind == "ac" else "—"
    st.session_state["find"] = None
    _consume_click()


# ---------------------------------------------------------------- header + toolbar
theme.header("Map of the new seats",
             "Which new seat each mandal joins, where today's constituencies go, and how any party did there in "
             "2014, 2019 and 2024. Describes possible maps; it does not recommend any.",
             eyebrow=f"AP delimitation · scenario {scenario}")
data_warnings(D, scenario, cfg, compact=True)

if st.session_state.get("map_mode") not in (MODES if parties else MODES[:1]) + [None]:
    st.session_state["map_mode"] = "New seats"
with st.container(border=True, key="card_toolbar"):
    r1 = st.columns([2.3, 1.4, 2.6])
    r1[0].selectbox("Find a constituency or new seat", list(find_opts), index=None, key="find",
                    format_func=lambda k: find_opts.get(k, k), on_change=on_find,
                    placeholder="Type a name, e.g. Gurazala or Palnadu 11…")
    pick = r1[1].selectbox("Area", [STATE] + list(names), key="map_area")
    code = None if pick == STATE else names[pick]
    mode = r1[2].segmented_control("Colour by", MODES if parties else MODES[:1], key="map_mode",
                                   default=dash.get("default_mode", "New seats")) or "New seats"
    party, election, year = None, dash.get("default_election", "Lok Sabha"), None
    if parties and mode != "New seats":
        r2 = st.columns([2.6, 1.4, 2.3])
        dp = dash.get("default_party")
        party = r2[0].pills("Party", parties, key="party", default=dp if dp in parties else None)
        election = r2[1].segmented_control("Election", ["Lok Sabha", "Assembly"], key="map_election",
                                           default=election) or election
        yrs = years_by_el.get(election) or sorted({y for y, _ in elections})
        if st.session_state.get("map_year") not in yrs + [None]:
            st.session_state["map_year"] = max(yrs)
        if mode == "Vote share":
            year = r2[2].segmented_control("Year", yrs, key="map_year", default=max(yrs)) or max(yrs)
            if year not in yrs:
                year = max(yrs)

need_party = mode != "New seats"
if need_party and not party:
    theme.alert("Pick a party to colour the mandals by its votes. The map shows the new seats until then.", "info")
    mode = "New seats"
if mode == "Vote share" and election == "Assembly" and year == 2024:
    theme.alert("2024 Assembly results exist only as constituency totals, so every mandal shows its "
                "constituency's result (dotted). For mandal detail in 2024, use <b>Lok Sabha</b>.", "warning")

# ---------------------------------------------------------------- sidebar: browse inside a district
seats = D.predicted_seats(scenario, code) if code else all_seats
sel_ac, seat_pick, ac_label = None, "—", {}
with st.sidebar:
    st.markdown("**Browse**")
    if code:
        acs = D.current_acs(scenario, code)
        ac_opts = sorted(acs["ac_2008"], key=lambda a: (not a.isdigit(), int(a) if a.isdigit() else 0, a))
        ac_label = {a: ac_text(a) for a in acs["ac_2008"]}
        if st.session_state.get("ac_2008_pick") not in ["—"] + ac_opts:
            st.session_state["ac_2008_pick"] = "—"
        st.selectbox("Current constituency (2008)", ["—"] + ac_opts, key="ac_2008_pick",
                     format_func=lambda a: "All" if a == "—" else ac_label.get(a, a))
        seat_ids = sorted(seats["ac_id"], key=lambda s: int(s.rsplit("-", 1)[1]))
        if st.session_state.get("seat_pick") not in ["—"] + seat_ids:
            st.session_state["seat_pick"] = "—"
        st.selectbox("New seat", ["—"] + seat_ids, key="seat_pick",
                     format_func=lambda s: "All" if s == "—" else labels.get(s, s))
        a = st.session_state.get("ac_2008_pick", "—")
        sel_ac = None if a in (None, "—") else a
        seat_pick = st.session_state.get("seat_pick", "—")
    else:
        st.caption("Pick a district under **Area**, search above, or click the map.")

# ---------------------------------------------------------------- shapes for the area
mand = D.district_mandals(scenario, code) if code else D.table("mandal_seats", scenario)
mnames = dict(zip(mand["mandal_code"], mand["mandal_name"]))
pm = (D.predicted_mandals(scenario, code) if code else D.table("predicted_mandals", scenario)).set_index("mandal_code")
ms = D.map_mandals(list(mand["mandal_code"]))
if len(ms):
    ms["mandal_code"] = ms["mandal_2011_code"].astype(str).str.zfill(5)
    ms["polygon"] = ms["ring"].map(json.loads)
    ms["seat_id"] = ms["mandal_code"].map(pm["predicted_seat"]).fillna("")
    ms["district"] = ms["seat_id"].map(lambda s: dnames.get(s.rsplit("-", 1)[0], "") if s else "")
    ms["title"] = ms["mandal_code"].map(mnames).fillna(ms["mandal_code"]) + " mandal"
    ms["sub"] = ms["district"] + " district"
    ms["ac_2008_no"] = float("nan")

if code:
    v = D.map_villages(scenario, code)
    if v.empty:
        theme.alert("No village outlines for this area.", "warning")
        st.stop()
    v["mandal_code"] = v["mandal_2011_code"].astype(str).str.zfill(5)
    v["polygon"] = v["ring"].map(json.loads)
    v["seat_id"] = v["predicted_seat"].fillna("") if "predicted_seat" in v else ""
    v["ac_2008_no"] = pd.to_numeric(v["ac_2008_no"], errors="coerce").astype("float64") if "ac_2008_no" in v \
        else float("nan")
    v["title"] = v["name"]
    v["sub"] = v["mandal_code"].map(mnames).fillna(v["mandal_code"]) + " mandal · now in " + v["ac_2008_no"].map(
        lambda a: "a city ward (no 2008 link)" if pd.isna(a) else ac_text(int(a)))
    areas = v
else:
    areas = ms.copy()
areas["seat"] = areas["seat_id"].map(lambda s: labels.get(s, "—"))

# ---------------------------------------------------------------- party record (display only)
rec = D.mandal_record(scenario, code, party, election) if party else pd.DataFrame()
rec_by = rec.set_index("mandal_code") if len(rec) else None
share_cols = sorted(c for c in rec.columns if c.startswith("share_")) if len(rec) else []
loc_cols = sorted(c for c in rec.columns if c.startswith("located_")) if len(rec) else []


def rv(m, col):
    if rec_by is None or m not in rec_by.index or col not in rec_by.columns:
        return float("nan")
    x = rec_by.at[m, col]
    return float("nan") if pd.isna(x) else x


def estimated(m, yr=None) -> bool:
    """True when most of the mandal's votes are its constituency's average (in that year, or on average)."""
    cols = [f"located_{yr}"] if yr else loc_cols
    vals = pd.to_numeric(pd.Series([rv(m, c) for c in cols], dtype="object"), errors="coerce")
    return bool(vals.notna().any() and vals.mean() < LOC_T)


count_key = "majorities" if mode == "Majorities" else "wins"
codes = pd.Series(areas["mandal_code"].unique())
est = {m: estimated(m, year if mode == "Vote share" else None) for m in codes} if rec_by is not None else {}

# ---------------------------------------------------------------- colours
if mode == "New seats":
    fill = lambda r: seat_rgb.get(r.seat_id, GREY)  # noqa: E731
elif mode == "Vote share":
    fill = lambda r: class_colour(rv(r.mandal_code, f"share_{year}"), BREAKS, PAL, NODATA)  # noqa: E731
else:
    fill = lambda r: count_colour_pal(freq_class(rv(r.mandal_code, count_key), rv(r.mandal_code, "years")),  # noqa: E731
                                      CPAL, NODATA)

if seat_pick != "—":
    selected = areas["seat_id"] == seat_pick
elif sel_ac and sel_ac.isdigit():
    selected = areas["ac_2008_no"].map(lambda a: not pd.isna(a) and str(int(a)) == sel_ac)
else:
    selected = None
if selected is not None and not bool(selected.any()):
    selected = None                                       # e.g. a city-only constituency: nothing to highlight
keep = selected if selected is not None else pd.Series(True, index=areas.index)
areas["fill"] = [fill(r) + [ALPHA if k else DIM] for r, k in zip(areas.itertuples(), keep)]


def fmt_shares(m):
    vals = [(c[-4:], rv(m, c)) for c in share_cols]
    return " · ".join(f"{y}: {x:.0%}" for y, x in vals if not pd.isna(x)) or "no data"


def times_line(m):
    w, mj, y = rv(m, "wins"), rv(m, "majorities"), rv(m, "years")
    if pd.isna(w):
        return ""
    return f"First in {int(w)} of {int(y)} elections · over 50% in {int(mj)} of {int(y)}"


if rec_by is not None:
    areas["line1"] = areas["mandal_code"].map(lambda m: f"{party} ({election}) {fmt_shares(m)}")
    areas["line2"] = areas["mandal_code"].map(times_line)
    areas["quality"] = areas["mandal_code"].map(lambda m: "Dotted: mostly the constituency average, not mandal "
                                                          "counts" if est.get(m) else "")
else:
    areas["line1"] = areas["line2"] = areas["quality"] = ""


def centre(rings) -> list:
    pts = [p for ring in rings for p in ring] if rings and isinstance(rings[0][0], (list, tuple)) else rings
    return [sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)]


# ---------------------------------------------------------------- layers
layers = []
if code and len(ms):                    # mandal fill underneath: covers places without a village outline
    base = ms.copy()
    base["fill"] = [fill(r) + [ALPHA if (selected is None or r.seat_id == seat_pick) else DIM]
                    for r in base.itertuples()]
    layers.append(pdk.Layer("PolygonLayer", id="mandal_base", data=base[["polygon", "fill"]], get_polygon="polygon",
                            get_fill_color="fill", stroked=False, filled=True, pickable=False))
layers.append(pdk.Layer("PolygonLayer", id="areas",
                        data=areas[["polygon", "fill", "title", "sub", "seat", "seat_id", "line1", "line2", "quality"]],
                        get_polygon="polygon", get_fill_color="fill", get_line_color=[255, 255, 255, 70],
                        line_width_min_pixels=0.2, stroked=True, filled=True, pickable=True, auto_highlight=True,
                        highlight_color=[70, 95, 255, 120]))
if est and any(est.values()):
    dots = areas[areas["mandal_code"].map(lambda m: est.get(m, False))]
    dots = pd.DataFrame({"p": dots["polygon"].map(centre)})
    layers.append(pdk.Layer("ScatterplotLayer", id="estimate_dots", data=dots, get_position="p",
                            get_fill_color=list(bytes.fromhex(DOT[1:])) + [170], get_radius=1,
                            radius_min_pixels=1.6 if code else 2.4, radius_max_pixels=3, pickable=False))
if code:
    if len(ms):
        layers.append(pdk.Layer("PathLayer", id="mandals", data=ms[["polygon"]], get_path="polygon",
                                get_color=[102, 112, 133, 150], width_min_pixels=0.7))
    lines = all_lines[(all_lines["district_code"] == code) | (all_lines["district_b"] == code)] \
        if len(all_lines) else all_lines
    if len(lines):
        lines = lines.assign(p=lines["path"].map(json.loads))
        layers.append(pdk.Layer("PathLayer", id="seat_lines", data=lines[["p"]], get_path="p",
                                get_color=[16, 24, 40, 210], width_min_pixels=2))
    sv = areas[areas["seat_id"] != ""].groupby("seat_id")["polygon"].apply(lambda s: centre([p for r in s for p in r]))
    lab = pd.DataFrame({"p": sv.values, "t": [str(int(s.rsplit("-", 1)[1])) + (
        f" {seat_by_id.at[s, 'category']}" if s in seat_by_id.index and seat_by_id.at[s, "category"] in ("SC", "ST")
        else "") for s in sv.index]})
    layers.append(pdk.Layer("TextLayer", id="seat_labels", data=lab, get_position="p", get_text="t", get_size=14,
                            get_color=[16, 24, 40, 255], font_weight=700, background=True,
                            get_background_color=[255, 255, 255, 215], background_padding=[4, 2, 4, 2],
                            get_alignment_baseline="'center'"))
else:
    if len(all_lines):
        borders = all_lines[all_lines["district_code"] != all_lines["district_b"]]
        borders = borders.assign(p=borders["path"].map(json.loads))
        layers.append(pdk.Layer("PathLayer", id="district_lines", data=borders[["p"]], get_path="p",
                                get_color=[52, 64, 84, 200], width_min_pixels=1.2))
    if len(ms):
        dl = ms[ms["district"] != ""].groupby("district")["polygon"].apply(
            lambda s: centre([p for r in s for p in r]))
        layers.append(pdk.Layer("TextLayer", id="district_labels",
                                data=pd.DataFrame({"p": dl.values, "t": dl.index}), get_position="p", get_text="t",
                                get_size=11, get_color=[52, 64, 84, 230], font_weight=600, background=True,
                                get_background_color=[255, 255, 255, 170], background_padding=[3, 1, 3, 1]))
if seat_pick != "—" and len(all_lines):
    own = all_lines[(all_lines["seat_a"] == seat_pick) | (all_lines["seat_b"] == seat_pick)]
    own = own.assign(p=own["path"].map(json.loads))
    layers.append(pdk.Layer("PathLayer", id="seat_selected", data=own[["p"]], get_path="p",
                            get_color=[70, 95, 255, 255], width_min_pixels=4))
if sel_ac and sel_ac.isdigit():
    ashape = D.map_acs([int(sel_ac)])
    if len(ashape):
        ashape["path"] = ashape["ring"].map(json.loads)
        layers.append(pdk.Layer("PathLayer", id="ac2008", data=ashape[["path"]], get_path="path",
                                get_color=[217, 45, 32, 255], width_min_pixels=3.5))

focus = areas[selected] if selected is not None else areas
pts = [p for ring in focus["polygon"] for p in ring]
view = pdk.ViewState(**view_for([p[0] for p in pts], [p[1] for p in pts], width_px=860, height_px=560))
tooltip = {"html": "<b>{title}</b><br/>{sub}<br/>New seat: <b>{seat}</b><br/>{line1}<br/>{line2}<br/><i>{quality}</i>",
           "style": {"fontSize": "12px", "fontFamily": "Outfit, sans-serif", "backgroundColor": "#1d2939",
                     "color": "white", "borderRadius": "10px", "padding": "8px 10px", "maxWidth": "360px"}}
basemap = getattr(pdk.map_styles, "CARTO_LIGHT_NO_LABELS", None) or pdk.map_styles.CARTO_LIGHT
deck = pdk.Deck(layers=layers, initial_view_state=view, tooltip=tooltip, map_style=basemap)

# ---------------------------------------------------------------- legend
if mode == "Vote share":
    legend = (f"<b>{party} share of valid votes · {year} {election}</b>" +
              "".join(theme.chip(c, lab) for c, lab in zip(PAL, class_labels(BREAKS))) + theme.chip(NODATA, "no data"))
elif mode in ("Times first", "Majorities"):
    what = "came first" if mode == "Times first" else "won over 50% of votes"
    legend = (f"<b>How often {party} {what} · {election} 2014–2024</b>" +
              "".join(theme.chip(c, w) for c, w in zip(CPAL, FREQ_WORDS)) + theme.chip(NODATA, "no data"))
else:
    legend = "<b>Each colour is one new seat</b> (touching seats never share a colour)"
if mode != "New seats":
    legend += ("<span><span class='ta-chip' style='background:radial-gradient(#1d2939 30%,transparent 32%) 0 0/6px "
               "6px,#e4e7ec'></span>dots = estimate (constituency average)</span>")
legend += (theme.chip("transparent", "seat border" if code else "district border",
                      "border:0;border-top:3px solid #101828;height:0;border-radius:0") +
           (theme.chip("transparent", "selected seat", "border:0;border-top:3px solid #465fff;height:0;"
                                                       "border-radius:0") if seat_pick != "—" else "") +
           (theme.chip("transparent", "current constituency", "border:0;border-top:3px solid #d92d20;height:0;"
                                                              "border-radius:0") if sel_ac else ""))

# ---------------------------------------------------------------- map + side panel
scope_rec = rec.copy()
if len(scope_rec):
    scope_rec["seat_id"] = scope_rec["mandal_code"].map(pm["predicted_seat"])
scope_name = pick
if seat_pick != "—" and len(scope_rec):
    scope_rec, scope_name = scope_rec[scope_rec["seat_id"] == seat_pick], labels.get(seat_pick, seat_pick)
elif sel_ac and len(scope_rec) and selected is not None:
    scope_rec, scope_name = (scope_rec[scope_rec["mandal_code"].isin(set(areas.loc[selected, "mandal_code"]))],
                             ac_label.get(sel_ac, sel_ac))

left, right = st.columns([3, 1.3], gap="medium")
with left:
    with st.container(border=True, key="card_map"):
        st.markdown(f"<div class='ta-legend'>{legend}</div>", unsafe_allow_html=True)
        try:
            st.pydeck_chart(deck, height=560, on_select="rerun", selection_mode="single-object", key="map_sel")
        except TypeError:                                    # older Streamlit without map selection
            st.pydeck_chart(deck, height=560)
        st.caption("Click an area to select its new seat · hover for details · boundaries: Survey of India via "
                   "datta07/INDIAN-SHAPEFILES · seat numbers are our labels, not official numbers.")

with right:
    with st.container(border=True, key="card_panel"):
        if seat_pick != "—" and seat_pick in seat_by_id.index:
            s = seat_by_id.loc[seat_pick]
            cat = s.get("category")
            st.markdown(f"<div class='ta-eyebrow'>New seat</div><div class='ta-card-title'>"
                        f"{labels.get(seat_pick, seat_pick)}</div>{theme.badge(RES.get(cat, cat), RES_TONE.get(cat))}",
                        unsafe_allow_html=True)
            seen = s.get("maps_with_grouping")
            seen_txt = (f"{int(seen)} of {n_maps} maps" if not pd.isna(seen) and n_maps
                        else f"{s['p_grouping']:.0%} of maps")
            rows = [("Lok Sabha seat", f"No. {int(s['pc_no'])}" if not pd.isna(s.get("pc_no")) else "—"),
                    ("People (2011)", f"{int(s['population']):,}"),
                    ("vs average seat", f"{s['deviation']:+.1%}" if not pd.isna(s.get("deviation")) else "—"),
                    ("Same seat appears in", seen_txt)]
            st.markdown(theme.kv_html(rows), unsafe_allow_html=True)
            st.caption(f"Mandals: {s['mandals']}")
            if party and D.has("predicted_seat_votes"):
                allv = D.rows("predicted_seat_votes", scenario, ac_id=seat_pick, party=party, election=election)
                if len(allv):
                    vrows = [(str(int(r.year)), f"<b>{r.share:.0%}</b> <span style='color:#667085'>"
                                                 f"({r.share_p05:.0%}–{r.share_p95:.0%})</span>")
                             for r in allv.sort_values("year").itertuples() if not pd.isna(r.share)]
                    st.markdown(f"<div class='ta-label' style='margin-top:10px'>{party} · {election} vote share on "
                                f"this seat's area</div>" + theme.kv_html(vrows), unsafe_allow_html=True)
                    st.caption("Range: the same area across all simulated maps (5th–95th percentile).")
            st.button("Clear selection", on_click=clear_selection, key="clear_seat", width="stretch")
        elif sel_ac:
            st.markdown(f"<div class='ta-eyebrow'>Current constituency (2008)</div><div class='ta-card-title'>"
                        f"{ac_label.get(sel_ac, sel_ac)}</div>", unsafe_allow_html=True)
            st.caption("Red outline on the map. Where its people go: tab *Current constituency → new seats*.")
            st.button("Clear selection", on_click=clear_selection, key="clear_ac", width="stretch")
        else:
            st.markdown(f"<div class='ta-eyebrow'>{'District' if code else 'State'}</div>"
                        f"<div class='ta-card-title'>{pick}</div>", unsafe_allow_html=True)
            st.caption("Click an area or search above to select a seat.")
            st.markdown(theme.kv_html([("New assembly seats", f"{len(seats)}"),
                                       ("Mandals", f"{len(mand)}")]), unsafe_allow_html=True)
        if len(scope_rec) and mode != "New seats":
            what = "came first" if count_key == "wins" else "won over 50%"
            st.markdown(f"<div class='ta-label' style='margin-top:14px'>How often {party} {what} · {election} · "
                        f"mandals in {scope_name}</div>", unsafe_allow_html=True)
            cls = [freq_class(w, y) for w, y in zip(scope_rec[count_key], scope_rec["years"])]
            ests = [est.get(m, False) for m in scope_rec["mandal_code"]]
            total = sum(c is not None for c in cls)
            bars = ""
            for n in (3, 2, 1, 0):
                k = sum(c == n for c in cls)
                ke = sum(c == n and e for c, e in zip(cls, ests))
                note = f" <span style='color:#667085'>({ke} est.)</span>" if ke else ""
                bars += theme.bar_html(FREQ_WORDS[n], k, total, CPAL[n], note)
            st.markdown(bars, unsafe_allow_html=True)
            st.caption("est. = mostly the constituency average, not counted in the mandal.")

# ---------------------------------------------------------------- details below the map
tab_m, tab_ac, tab_about = st.tabs(["Mandals", "Current constituency → new seats", "About this map"])
with tab_m:
    if len(scope_rec):
        t = scope_rec.copy()
        t["new seat"] = t["seat_id"].map(lambda s: labels.get(s, "—") if isinstance(s, str) else "—")
        t["data"] = t["mandal_code"].map(lambda m: "estimate" if est.get(m) else "mandal counts")
        t["First"] = [f"{int(w)} of {int(y)}" if not pd.isna(w) else "—" for w, y in zip(t["wins"], t["years"])]
        t["Over 50%"] = [f"{int(w)} of {int(y)}" if not pd.isna(w) else "—" for w, y in zip(t["majorities"], t["years"])]
        show = t.sort_values(["wins", "majorities"], ascending=False)[
            ["mandal_name", "new seat", "First", "Over 50%"] + share_cols + ["data"]].rename(
            columns={"mandal_name": "Mandal", "data": "Data", **{c: c[-4:] for c in share_cols}})
        yrs = [c[-4:] for c in share_cols]
        st.dataframe(show.style.map(lambda x: class_style(x, BREAKS, PAL), subset=yrs)
                     .format({y: "{:.0%}" for y in yrs}, na_rep="—"), hide_index=True, width="stretch")
        st.caption(f"{party} share of valid votes per year ({election}), coloured like the map. 'estimate': most of "
                   f"the mandal's figure is its constituency's average.")
    elif not party:
        st.info("Pick **Vote share**, **Times first** or **Majorities** and a party to list mandal results.")
    else:
        st.info("No mandal results for this selection.")

with tab_ac:
    if not code:
        st.info("Search a current constituency above, or pick a district under **Area**.")
    elif not sel_ac:
        st.info("Pick a current constituency (2008 boundaries) in the sidebar or search above to see which new "
                "seats its people move to.")
    else:
        moves, city = D.moves_of(scenario, sel_ac)
        st.markdown(f"#### {ac_label.get(sel_ac, sel_ac)} today → new seats on the most typical map")
        if city:
            theme.alert(f"{city.split(' (')[0]} is mapped by census ward, and the census does not say which ward is in "
                        f"which 2008 constituency. This shows how the whole city is shared among new seats.", "info")
        if len(moves):
            t = moves[["predicted_seat", "population", "share_of_2008_ac", "mandals"]].copy()
            pcols = []
            srec = D.seat_record(scenario, code, party, election) if party else pd.DataFrame()
            if len(srec):
                sr = srec.set_index("ac_id")
                for c in sorted(c for c in srec.columns if c.startswith("share_")):
                    t[f"{party} {c[-4:]}"] = t["predicted_seat"].map(sr[c]) * 100
                    pcols.append(f"{party} {c[-4:]}")
            t["Reserved"] = t["predicted_seat"].map(seat_by_id["category"]).map(lambda c: RES.get(c, c))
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
- **The map shown** is the *most typical* of the {n_maps or 'simulated'} legal maps per district: the one that \
agrees most with all the others. Seats stay inside a district, use whole mandals where population allows, and are \
within ±10% of the average seat. It is not a forecast of the Commission's map.
- **Vote share**: each 2014 / 2019 / 2024 polling booth is placed in its 2011 mandal (reported mandal, village \
name, same polling station in an earlier year); otherwise the constituency's votes are shared out. **Dots** mark \
mandals where less than {LOC_T:.0%} of the votes could be placed in the mandal itself. 2024 Assembly comes from \
constituency totals only.
- **Times first / Majorities**: in how many of the elections with data the party had the most votes among the named \
parties, or more than half of valid votes, in the mandal: every time / most / some / never.
- **City wards** have no link to 2008 constituencies in the census.
- No party is pre-selected, and every party uses the same colours. The tool describes possible maps; it does not \
recommend any.""")
