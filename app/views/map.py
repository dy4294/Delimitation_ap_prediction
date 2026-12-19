"""Map: which new seat each mandal joins on one illustrative simulated map, where today's constituencies go, and how
a party or the NDA bloc did in each mandal (2014 / 2019 / 2024). Reads batch outputs only (`delim --map-shapes`,
stage `mandals`); the page only filters, labels and colours. Displays only.

Design rules on this page (team review 2026-12-11):
- Neutral: every party uses the same colours and rules; opens on YSRCP majorities (owner's choice, internal tool).
- Story: one headline line above the map (what changes / past votes / how sure), panel in the same order.
- Honest: a party that was not on the ballot is shown as such (never as 0%); mandal-years with too few votes counted
  are left out; estimates are dotted; patterns need 2+ elections; reservation always carries 'x of N maps'; the map
  canvas carries its own label so screenshots keep it.
- Fits 1440x900: notices are a footnote under the legend, never boxes above the map.
"""
from __future__ import annotations

import json
import math
import re

import pandas as pd
import pydeck as pdk
from urllib.parse import quote
import streamlit as st


import theme  # noqa: E402
from common import (config, data_or_stop, indian, label_odds, page_header, pct_table, remember_district,  # noqa: E402
                    scenario_conf, scenario_sidebar, shared_district)
from delimitation.dashboard import (FREQ_WORDS, class_colour, class_labels, class_of, class_style,  # noqa: E402
                                    count_colour_pal, freq_class, party_label, reserved_odds, seat_colour_graph,
                                    RES_SCALE, res_shade,
                                    seat_labels, seat_place_names, view_for)

theme.inject()
STATE = "Whole state"
MODES = ["New seats", "Reserved seats", "Vote share", "Times first", "Majorities"]
SEAT_MODES = ("New seats", "Reserved seats")          # colour by the seats, no party needed
RES = {"SC": "Scheduled Castes (SC)", "ST": "Scheduled Tribes (ST)", "GEN": "General"}
RES_TONE = {"SC": "info", "ST": "success", "GEN": "light"}

cfg = config()
D = data_or_stop()
scenario = scenario_sidebar(D, cfg)
D = D.for_geo(scenario_conf(cfg, scenario).get("geo"))   # a scenario on another geography version (alt_13d: old districts)
dash = cfg.raw.get("dashboard", {})
BREAKS = dash.get("share_breaks", [0.30, 0.40, 0.45, 0.50, 0.55, 0.60])
PAL = dash.get("share_palette", ["#ffffcc", "#d9f0a3", "#addd8e", "#78c679", "#41b6c4", "#2c7fb8", "#253494"])
CPAL = dash.get("count_palette", ["#cfd0e6", "#9e9ac8", "#6a51a3", "#3f007d"])
NODATA = dash.get("no_data_colour", "#bdbdbd")
NOSTAND = dash.get("not_on_ballot_colour", "#e4e7ec")
DOT = dash.get("estimate_dot_colour", "#1d2939")
LOC_T = float(dash.get("located_threshold", 0.5))
MIN_YEARS = int(dash.get("min_years_for_pattern", 2))
PLAB = dash.get("party_labels", {})
SHORT = dash.get("short_names", {})
VQ = cfg.raw.get("vote_quality", {})
MAJ = {int(k): v for k, v in dash.get("majority_palette", {3: "#1f5fbf", 2: "#f28c28", 1: "#f2c94c",
                                                           0: "#d63a3a"}).items()}
MAJ_WORDS = {3: "All three", 2: "Two", 1: "One", 0: "None"}
OPAL = dash.get("odds_palette", ["#eff3ff", "#bdd7e7", "#6baed6", "#3182bd", "#08519c"])
ODDS_LABELS = ["under 20%", "20–40%", "40–60%", "60–80%", "80–100%"]
rgb = lambda h: list(bytes.fromhex(h[1:]))  # noqa: E731
ALPHA, DIM = 225, 55

dist = D.districts(scenario)
if dist.empty or "silver.map_villages" not in D.tables or not D.has("predicted_node_seat"):
    theme.header("Map")
    theme.alert("The map needs map shapes and the seats. Run the two steps below, then reload.", "warning")
    st.code(f"delim --map-shapes\ndelim --stage mandals --scenario {scenario}", language="bash")
    st.stop()

names = dict(zip(dist["district_name"], dist["district_code"]))
dnames = {c: n for n, c in names.items()}
n_maps = int(dist["maps"].max()) if "maps" in dist else 0
quick = D.maps_from_quick_run(scenario)
parties, elections = D.vote_options(scenario)
parties = sorted(parties, key=lambda p: (p in ("NDA", "OTHER_PARTIES"), p == "OTHER_PARTIES", p))
years_by_el = {e: sorted({y for y, x in elections if x == e}) for e in ("Assembly", "Lok Sabha")}
all_seats = D.table("predicted_seats", scenario)
seat_by_id = all_seats.set_index("ac_id")
labels = label_odds(seat_labels(all_seats, dnames), all_seats)


@st.cache_data(show_spinner=False, max_entries=4)
def _seat_places(scenario: str, token: str) -> dict:
    """The same place names as Seat explorer and Seat options ('Tenali North'); labels only."""
    seats_ = D.table("predicted_seats", scenario)
    nodes_ = D.silver_rows("graph_nodes")
    nseat_ = D.table("predicted_node_seat", scenario) if D.has("predicted_node_seat") else pd.DataFrame()
    if not (len(nodes_) and len(nseat_) and {"x", "y"} <= set(nodes_.columns) and "anchor" in seats_):
        return {}
    mand_ = D.table("mandal_seats", scenario)
    mn_ = {c: str(n).split(" H/O")[0].split(" H/o")[0].title() for c, n in zip(mand_["mandal_code"], mand_["mandal_name"])}
    return seat_place_names(seats_, nodes_, nseat_, mn_)


_runs = "|".join(sorted(str(getattr(v, "run_id", v)) for v in D.latest(scenario).values()))
_places = _seat_places(scenario, f"{_runs}|{cfg.version}|{len(all_seats)}|"
                                 f"{int(all_seats['map_no'].iloc[0]) if 'map_no' in all_seats else ''}")
if _places:     # "Tenali North · Guntur 5 (SC, 18/20 maps)": place name first, code kept, as in Seat explorer
    labels = {k: (f"{_places[k].replace(' (', ', ').rstrip(')')} · {v}" if _places.get(k) else v)
              for k, v in labels.items()}
ac_name = D.ac_names()
all_lines = D.seat_lines(scenario, None)
_touch = [(a, b) for a, b in zip(all_lines["seat_a"], all_lines["seat_b"]) if b] if len(all_lines) else []
FOUR = dash.get("four_colours") or []
LOOK_AFTER = len(FOUR) >= 4          # requirement #3: four seat colours and mandal dots
if LOOK_AFTER:          # touching seats never share a colour; four colours (muted blue, green, orange, yellow)
    from delimitation.dashboard import _hex, four_colour
    _ix = four_colour(list(all_seats["ac_id"]), _touch, FOUR)
    seat_rgb = {s_: list(_hex(FOUR[i % len(FOUR)])) for s_, i in _ix.items()}
else:
    seat_rgb = seat_colour_graph(list(all_seats["ac_id"]), _touch)


def ac_text(a) -> str:
    a = str(a)
    if a.isdigit():
        return f"{ac_name.get(int(a), '').replace(' (City)', '')} ({a})".strip()
    return a.replace("city wards: ", "").split(" (")[0] + " city wards"


def plab(p) -> str:
    return party_label(p, PLAB)


# ---------------------------------------------------------------- selection: map click, search, clear
def _click_sig() -> str | None:
    ev = st.session_state.get("map_sel")
    try:
        objs = (ev or {}).get("selection", {}).get("objects", {}).get("areas") or []
    except AttributeError:
        objs = []
    return json.dumps({k: objs[0].get(k) for k in ("title", "sub", "seat_id")}, default=str) if objs else None


def _consume_click():
    st.session_state["_consumed_click"] = _click_sig()      # an old click must not come back after a reset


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
        find_opts[f"ac|{a}|{dc}"] = f"{ac_text(a).split(' (')[0]} · current constituency (no. {a})"
    # constituencies made of city wards (e.g. Guntur East / West): one entry per city, findable by their names
    _cacs = D.silver_rows("ac_2008_city") if hasattr(D, "silver_rows") else pd.DataFrame()
    _wards = (ctn[~ctn["ac_2008"].astype(str).str.isdigit()].sort_values("population", ascending=False)
              .drop_duplicates("ac_2008"))
    for _a, _dc in zip(_wards["ac_2008"].astype(str), _wards["district_code"]):
        _city = _a.replace("city wards: ", "")
        _nm = (sorted(_cacs.loc[_cacs["city"] == _city, "ac_name"].astype(str).unique())
               if len(_cacs) and {"city", "ac_name"} <= set(_cacs.columns) else [])
        find_opts[f"ac|{_a}|{_dc}"] = (f"{' / '.join(_nm)} ({ac_text(_a)})" if _nm else ac_text(_a)) + \
            " · current constituency"
for sid in sorted(all_seats["ac_id"], key=lambda s: labels.get(s, s)):
    find_opts[f"seat|{sid}|{sid.rsplit('-', 1)[0]}"] = f"{labels.get(sid, sid).split(' (')[0]} · new seat"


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


# ---------------------------------------------------------------- header + one toolbar row
page_header(D, scenario, cfg, "Map & past votes",
            "Which new seat each mandal joins, where today's constituencies go, and how any party did there.")
shared_district("map_area", list(names))
if st.session_state.get("map_mode") not in (MODES if parties else MODES[:2]) + [None]:
    st.session_state["map_mode"] = "New seats"
if st.session_state.get("map_party") not in parties + [None]:
    st.session_state["map_party"] = None

with st.container(border=True, key="card_toolbar"):
    t = st.columns([1.3, 1.1, 4.6, 1.2, 1.3], vertical_alignment="bottom")
    t[0].selectbox("Find a seat", list(find_opts), index=None, key="find",
                   format_func=lambda k: find_opts.get(k, k), on_change=on_find,
                   placeholder="e.g. Gurazala", help="Today's constituency or a new seat")
    pick = t[1].selectbox("Area", [STATE] + list(names), key="map_area", format_func=lambda d: SHORT.get(d, d))
    remember_district(pick if pick != STATE else None, "map_area")
    code = None if pick == STATE else names[pick]
    mode = t[2].segmented_control("Colour by", MODES if parties else MODES[:2], key="map_mode",
                                  default=dash.get("default_mode", "New seats")) or "New seats"
    dp = dash.get("default_party")
    party = t[3].selectbox("Party", parties, index=parties.index(dp) if dp in parties else None, key="map_party",
                           format_func=plab, placeholder="Pick a party", disabled=mode in SEAT_MODES or not parties)
    election = st.session_state.get("map_election") or dash.get("default_election", "Lok Sabha")
    yrs = years_by_el.get(election) or sorted({y for y, _ in elections}) or [2024]
    if st.session_state.get("map_year") not in yrs:
        st.session_state["map_year"] = max(yrs)
    year = st.session_state["map_year"] if mode == "Vote share" else None
    short = {"Lok Sabha": "LS", "Assembly": "Assembly"}.get(election, election)
    t[4].markdown('<div style="font-size:14px;color:#1d2939;margin-bottom:6px">Election</div>', unsafe_allow_html=True)
    with t[4].popover(f"{short} · {year or '2014–24'}", width="stretch", disabled=mode in SEAT_MODES,
                      help="Election and year"):
        election = st.segmented_control("Election", ["Lok Sabha", "Assembly"], key="map_election",
                                        default=dash.get("default_election", "Lok Sabha")) or election
        yrs = years_by_el.get(election) or yrs
        if mode == "Vote share":
            year = st.segmented_control("Year", yrs, key="map_year", default=max(yrs)) or max(yrs)
        else:
            st.caption("Times first / Majorities count every election with usable data.")

notices = []
if mode not in SEAT_MODES and not party:
    notices.append(("Pick a <b>party</b> in the toolbar to colour mandals by its votes. Showing the new seats "
                    "until then.", "info"))
    mode = "New seats"
if mode not in SEAT_MODES and party == "NDA":
    notices.append(("NDA = TDP + JSP + BJP, counted only in years they fought together (2014, 2024).", "light"))

# ---------------------------------------------------------------- shapes for the area
seats = D.predicted_seats(scenario, code) if code else all_seats
mand = D.district_mandals(scenario, code) if code else D.table("mandal_seats", scenario)
mnames = {c: str(n).split(" H/O")[0].split(" H/o")[0] for c, n in zip(mand["mandal_code"], mand["mandal_name"])}
mpop = dict(zip(mand["mandal_code"], mand["population"]))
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

sel_ac, seat_pick = None, "—"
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
    acs = D.current_acs(scenario, code)
    ac_opts = sorted(acs["ac_2008"], key=lambda a: (not a.isdigit(), int(a) if a.isdigit() else 0, a))
    seat_ids = sorted(seats["ac_id"], key=lambda s: int(s.rsplit("-", 1)[1]))
    if st.session_state.get("ac_2008_pick") not in ["—"] + ac_opts:
        st.session_state["ac_2008_pick"] = "—"
    if st.session_state.get("seat_pick") not in ["—"] + seat_ids:
        st.session_state["seat_pick"] = "—"
    a = st.session_state.get("ac_2008_pick", "—")
    sel_ac = None if a in (None, "—") else a
    seat_pick = st.session_state.get("seat_pick", "—")
else:
    areas = ms.copy()
    ac_opts, seat_ids = [], []
areas["seat"] = areas["seat_id"].map(lambda s: labels.get(s, "—"))

# ---------------------------------------------------------------- party record (display only)
rec = D.mandal_record(scenario, code, party, election) if party else pd.DataFrame()
rec_by = rec.set_index("mandal_code") if len(rec) else None
share_cols = sorted(c for c in rec.columns if c.startswith("share_")) if len(rec) else []
loc_cols = sorted(c for c in rec.columns if c.startswith("located_")) if len(rec) else []


cov_all = D.mandal_coverage(scenario, code, election) if party and hasattr(D, "mandal_coverage") else pd.DataFrame()
cov_by = cov_all.set_index("mandal_code") if len(cov_all) else None
MAX_COV = float(VQ.get("max_mandal_coverage", 1.3))


def cov(m, yr):
    """Valid votes / adults for the mandal-year from ANY party's row (NaN = no usable votes that year)."""
    c = f"coverage_{yr}"
    if cov_by is not None and m in cov_by.index and c in cov_by.columns and not pd.isna(cov_by.at[m, c]):
        return float(cov_by.at[m, c])
    return rv(m, c)                       # older read layer: fall back to the chosen party's own row


def rv(m, col):
    if rec_by is None or m not in rec_by.index or col not in rec_by.columns:
        return float("nan")
    x = rec_by.at[m, col]
    return float("nan") if pd.isna(x) else x


def estimated(m, yr=None) -> bool:
    """True when most of the mandal's votes are its constituency's average (in that year, or on average), or when
    more votes were counted than the mandal has adults (votes placed into it by mistake)."""
    cols = [f"located_{yr}"] if yr else loc_cols
    vals = pd.to_numeric(pd.Series([rv(m, c) for c in cols], dtype="object"), errors="coerce")
    yrs = [yr] if yr else [c[-4:] for c in loc_cols]
    over = any(cov(m, y) > MAX_COV for y in yrs)
    return bool((vals.notna().any() and vals.mean() < LOC_T) or over)


def vote_state(m) -> str:
    """'ok', 'not_on_ballot' (votes usable, party not standing / bloc not allied) or 'no_data'."""
    if not pd.isna(rv(m, f"share_{year}")):
        return "ok"
    return "not_on_ballot" if not pd.isna(cov(m, year)) else "no_data"


count_key = "majorities" if mode == "Majorities" else "wins"
odds_d = D.rows("seat_mandal_odds", scenario, district_code=code) if code and D.has("seat_mandal_odds") \
    else pd.DataFrame()
sizes_d = D.rows("seat_size_odds", scenario, district_code=code) if code and D.has("seat_size_odds") \
    else pd.DataFrame()
combos_d = D.rows("seat_combos", scenario, district_code=code) if code and D.has("seat_combos") else pd.DataFrame()
p_in = {}
if seat_pick != "—" and len(odds_d):
    pcol = "p_sop" if "p_sop" in odds_d.columns else "p_in_seat"
    p_in = dict(zip(odds_d.loc[odds_d["ac_id"] == seat_pick, "mandal_code"],
                    odds_d.loc[odds_d["ac_id"] == seat_pick, pcol]))
wts = D.rows("map_sop_weights", scenario, district_code=code) if code and D.has("map_sop_weights") else pd.DataFrame()
eff_maps = float(1 / (wts["weight"] ** 2).sum()) if len(wts) else None
SOPW = cfg.raw.get("sop_weighting", {})
show_odds = mode == "New seats" and bool(p_in)
anchor_of = dict(zip(all_seats["ac_id"], all_seats["anchor"])) if "anchor" in all_seats else {}


core_of = dict(zip(all_seats["ac_id"], all_seats["core_node"])) if "core_node" in all_seats else {}
shared_anchor = {a for a, n in pd.Series(list(anchor_of.values())).value_counts().items() if n > 1}
node_name = dict(zip(v["node_id"], v["name"])) if code and "node_id" in v else {}


def mname(m: str) -> str:
    """Mandal name from a set code; '*' = only part of the mandal is in the seat."""
    base = m.rstrip("*")
    return mnames.get(base, base).title() + (" (part)" if m.endswith("*") else "")


def around(sid) -> str:
    """Seats are not fixed: name a seat by the place it always forms around (its largest mandal; for a city or big
    mandal shared by several seats, its most populous ward or village)."""
    a = anchor_of.get(sid)
    if a in shared_anchor and node_name.get(core_of.get(sid)):
        return f"seat around {str(node_name[core_of[sid]]).title()} ({mnames.get(a, a).title()})"
    return f"seat around {mnames.get(a, a).title()}" if a else labels.get(sid, sid)


my_combos = combos_d[combos_d["ac_id"] == seat_pick].sort_values("option") if len(combos_d) and seat_pick != "—" \
    else pd.DataFrame()
COMBO_KEY = f"combo_pick_{seat_pick}"
opt = st.session_state.get(COMBO_KEY)
combo_set = set()
shown_set_ = (seat_by_id.loc[seat_pick].get("shown_set") if seat_pick in seat_by_id.index and "shown_set" in seat_by_id
              else None)
shown_row = my_combos[my_combos["mandal_codes"] == shown_set_] if len(my_combos) else pd.DataFrame()
if len(my_combos):
    if opt not in list(my_combos["option"]):
        opt = int(shown_row["option"].iloc[0]) if len(shown_row) else int(my_combos["option"].iloc[0])
        st.session_state[COMBO_KEY] = opt
    codes_ = my_combos.loc[my_combos["option"] == opt, "mandal_codes"].iloc[0]
    if codes_ != shown_set_:                       # the map's own set is already outlined in blue
        combo_set = {m.rstrip("*") for m in codes_.split(";")}


def sure_text(sid) -> str:
    """One number for 'how often is this exact set of mandals a seat': the guideline-weighted chance of the set on the
    map (same figure as the option list), with the raw count beside it."""
    r = seat_by_id.loc[sid]
    seen_, w_ = r.get("maps_with_grouping"), r.get("p_grouping_sop")
    if sid == seat_pick and len(shown_row) and "p_sop" in shown_row:
        w_ = float(shown_row["p_sop"].iloc[0])
    if w_ is None or pd.isna(w_):
        return f"{int(seen_)} of {n_maps} maps" if not pd.isna(seen_) and n_maps else "—"
    return f"{w_:.0%} of maps (guideline-weighted)" + (f" · seen in {int(seen_)} of {n_maps}"
                                                        if not pd.isna(seen_) and n_maps else "")


def odds_class(p) -> int:
    return min(4, int(p * 5)) if p < 1 else 4
codes = list(areas["mandal_code"].unique())
est = {m: estimated(m, year if mode == "Vote share" else None) for m in codes} if rec_by is not None else {}

# ---------------------------------------------------------------- colours
if show_odds:
    def fill(r):
        p = p_in.get(r.mandal_code, 0.0)
        return rgb(OPAL[odds_class(p)]) if p > 0 else rgb("#f2f4f7")
elif mode == "New seats":
    def fill(r):
        return seat_rgb.get(r.seat_id, rgb(NODATA))
elif mode == "Reserved seats":
    def fill(r):
        if r.seat_id not in seat_by_id.index:
            return rgb(NODATA)
        row = seat_by_id.loc[r.seat_id]
        cat = row.get("category")
        if cat not in ("SC", "ST"):
            return rgb(RES_SCALE["GEN"])
        k, n = row.get("maps_sc" if cat == "SC" else "maps_st"), row.get("maps_total")
        f = float(k) / float(n) if k is not None and n and not pd.isna(k) and not pd.isna(n) else 1.0
        return rgb(res_shade(cat, f))
elif mode == "Vote share":
    def fill(r):
        st_ = vote_state(r.mandal_code)
        if st_ == "ok":
            return class_colour(rv(r.mandal_code, f"share_{year}"), BREAKS, PAL, NODATA)
        return rgb(NOSTAND) if st_ == "not_on_ballot" else rgb(NODATA)
elif mode == "Majorities":
    BLOC = party in VQ.get("show_blocs", {})          # a bloc (NDA) can only count the years it fought together

    def maj_class(m):
        n, y = rv(m, "majorities"), rv(m, "years")
        if pd.isna(n) or pd.isna(y) or int(y) < MIN_YEARS:     # e.g. a party that stood once: no pattern to show
            return None
        if BLOC:                                        # all its elections -> blue, one -> yellow, none -> red
            return 3 if int(n) >= int(y) and n > 0 else (1 if n > 0 else 0)
        return max(0, min(3, int(n)))

    def fill(r):
        k = maj_class(r.mandal_code)
        return rgb(NODATA) if k is None else rgb(MAJ[k])
else:
    def fill(r):
        return count_colour_pal(freq_class(rv(r.mandal_code, count_key), rv(r.mandal_code, "years"), MIN_YEARS),
                                CPAL, NODATA)

if seat_pick != "—":
    selected = areas["seat_id"] == seat_pick
elif sel_ac and sel_ac.isdigit():
    selected = areas["ac_2008_no"].map(lambda a: not pd.isna(a) and str(int(a)) == sel_ac)
else:
    selected = None
if selected is not None and not bool(selected.any()):
    selected = None                                       # e.g. a city-only constituency: nothing to highlight
keep = selected if (selected is not None and not show_odds) else pd.Series(True, index=areas.index)
areas["fill"] = [fill(r) + [ALPHA if k else DIM] for r, k in zip(areas.itertuples(), keep)]


def fmt_shares(m):
    out = []
    for c in share_cols:
        y = c[-4:]
        x = rv(m, c)
        if not pd.isna(x):
            out.append(f"{y}: {x:.0%}")
        elif not pd.isna(cov(m, y)):
            out.append(f"{y}: not on ballot")
    return " · ".join(out) or "no usable data"


def times_line(m):
    w, mj, y, c = rv(m, "wins"), rv(m, "majorities"), rv(m, "years"), rv(m, "close")
    if pd.isna(w):
        return ""
    few = " (too few to call a pattern)" if int(y) < MIN_YEARS else ""
    close = f" · {int(c)} close (<{VQ.get('close_margin', 0.01):.0%})" if not pd.isna(c) and c else ""
    return f"First in {int(w)} of {int(y)} · over 50% in {int(mj)} of {int(y)}{few}{close}"


if rec_by is not None and mode not in SEAT_MODES:
    areas["line1"] = areas["mandal_code"].map(lambda m: f"{plab(party)} ({election}) {fmt_shares(m)}")
    areas["line2"] = areas["mandal_code"].map(times_line)
    areas["quality"] = areas["mandal_code"].map(lambda m: "Dotted: mostly the constituency average, not mandal "
                                                          "counts" if est.get(m) else "")
else:
    areas["line1"] = areas["line2"] = areas["quality"] = ""


def centre(pts) -> list:
    return [sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)]


# ---------------------------------------------------------------- layers
# no font_family on TextLayers: any custom font makes Streamlit 1.68's deck.gl draw empty label boxes
# requirement #5: map layers the reader can switch on and off (state read here, the switches sit above the map)
LAYER_OPTS = ["New seat borders", "Today's constituencies", "Mandal borders", "Mandal names", "Mandal dots",
              "District borders", "Satellite", "Road & place names"]
LAYER_DEFAULT = ["New seat borders", "Mandal borders", "Mandal names", "Mandal dots", "District borders"]
LAY = set(st.session_state.get("map_layers", LAYER_DEFAULT) or [])
# Satellite: Esri World Imagery as the map's background tiles (sharp, like a map app's satellite view; the 10 m
# Sentinel-2 picture tried first was too coarse to see villages or rivers); the colours become see-through.
# "Road & place names": Esri's road and border/place-name overlays on top of the background.
SAT, NAMES = "Satellite" in LAY, "Road & place names" in LAY
_AG = "https://server.arcgisonline.com/ArcGIS/rest/services/"
SAT_TILES = _AG + "World_Imagery/MapServer/tile/{z}/{y}/{x}"
NAME_TILES = [_AG + "Reference/World_Transportation/MapServer/tile/{z}/{y}/{x}",
              _AG + "Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}"]
SAT_CREDIT = ("Seat lines are the model's predictions, not lines on the ground. Satellite picture: Esri World Imagery "
              "(Esri, Maxar, Earthstar Geographics and the GIS User Community); pictures are of different dates. "
              "If the picture stays blank, the picture service is not answering right now.")
NAME_CREDIT = "Road and place names: Esri."
# colours at 60% over the picture (35% when the road / place names are on: those tiles sit in the base map, under the
# colours); dimmed areas never fainter than alpha 60
SAT_ALPHA, SAT_DIM = (0.35 if NAMES else 0.6), 60
LINE = [255, 255, 255] if SAT else [16, 24, 40]          # borders: white over the picture, near-black otherwise


def _sat_fill(f_):
    return list(f_[:3]) + [max(SAT_DIM, int(f_[3] * SAT_ALPHA)) if f_[3] else 0]


if SAT or NAMES:
    areas["fill"] = [_sat_fill(f_) for f_ in areas["fill"]]
layers = []
if code and len(ms):                    # mandal fill underneath: covers places without a village outline
    base = ms.copy()
    base["fill"] = [fill(r) + [ALPHA if (selected is None or show_odds or r.seat_id == seat_pick) else DIM]
                    for r in base.itertuples()]
    if SAT or NAMES:
        base["fill"] = [_sat_fill(f_) for f_ in base["fill"]]
    layers.append(pdk.Layer("PolygonLayer", id="mandal_base", data=base[["polygon", "fill"]], get_polygon="polygon",
                            get_fill_color="fill", stroked=False, filled=True, pickable=False))
layers.append(pdk.Layer("PolygonLayer", id="areas",
                        data=areas[["polygon", "fill", "title", "sub", "seat", "seat_id", "line1", "line2", "quality"]],
                        get_polygon="polygon", get_fill_color="fill", get_line_color=[255, 255, 255, 70],
                        line_width_min_pixels=0.2, stroked=True, filled=True, pickable=True, auto_highlight=True,
                        highlight_color=[247, 144, 9, 120]))
if est and any(est.values()) and mode not in SEAT_MODES:
    dots = areas[areas["mandal_code"].map(lambda m: est.get(m, False))]
    dots = pd.DataFrame({"p": dots["polygon"].map(centre)})
    layers.append(pdk.Layer("ScatterplotLayer", id="estimate_dots", data=dots, get_position="p",
                            get_fill_color=rgb(DOT) + [170], get_radius=1,
                            radius_min_pixels=1.6 if code else 2.2, radius_max_pixels=3, pickable=False))
if code:
    if len(ms) and "Mandal borders" in LAY:
        layers.append(pdk.Layer("PathLayer", id="mandals", data=ms[["polygon"]], get_path="polygon",
                                get_color=[255, 255, 255, 170] if SAT else [102, 112, 133, 150], width_min_pixels=0.7))
    lines = all_lines[((all_lines["district_code"] == code) | (all_lines["district_b"] == code)) &
                      (all_lines["seat_b"] != "")] if len(all_lines) else all_lines    # black lines: between seats
    if len(lines) and "New seat borders" in LAY:
        lines = lines.assign(p=lines["path"].map(json.loads))
        layers.append(pdk.Layer("PathLayer", id="seat_lines", data=lines[["p"]], get_path="p",
                                get_color=LINE + [230 if SAT else 210], width_min_pixels=2.4 if SAT else 2))

    def seat_tag(s):
        if s not in seat_by_id.index:
            return str(int(s.rsplit("-", 1)[1]))
        cat, k, tot = reserved_odds(seat_by_id.loc[s])
        n = str(int(s.rsplit("-", 1)[1]))
        if cat not in ("SC", "ST"):
            r = seat_by_id.loc[s]
            res = (r.get("maps_sc", 0) or 0) + (r.get("maps_st", 0) or 0)
            tot_ = r.get("maps_total", 0) or 0
            return n                                                 # general here (odds are in the panel)
        return f"{n} {cat}" + ("" if k is None or k >= 0.8 * tot else "?")
    sv = areas[areas["seat_id"] != ""].groupby("seat_id")["polygon"].apply(lambda s: centre([p for r in s for p in r]))
    # labels are placed in screen pixels at the zoom the map opens with (seat labels 14px bold, names 11px)
    fz = areas[selected] if selected is not None else areas
    fpts = [p for ring in fz["polygon"] for p in ring]
    z = view_for([p[0] for p in fpts], [p[1] for p in fpts], width_px=880, height_px=540 if not code else 530,
                 pad=1.7 if selected is not None else 1.12)["zoom"]
    kx = 512 * 2 ** z / 360
    ky = kx / math.cos(math.radians(sum(p[1] for p in fpts) / len(fpts)))
    boxes, offs = [], []
    dots_, own_ = [], {}             # district view: a seat number keeps off mandal dots while it stays in its own seat
    if code and len(ms) and ("Mandal names" in LAY or "Mandal dots" in LAY):
        big_ = ms.assign(n=ms["polygon"].map(len)).sort_values("n", ascending=False).drop_duplicates("mandal_code")
        dots_ = [(x * kx, -y * ky) for x, y in big_["polygon"].map(centre)]
        own_ = areas[areas["seat_id"] != ""].groupby("seat_id")["polygon"].apply(list).to_dict()

    def _inside(sid, px_, py_):
        lon, lat = px_ / kx, -py_ / ky
        for ring in own_.get(sid, []):
            hit = False
            for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
                if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
                    hit = not hit
            if hit:
                return True
        return False

    for sid, (a, b) in sorted(sv.items(), key=lambda kv: -kv[1][1]):       # north to south
        cx, cy, hw, hh = a * kx, -b * ky, len(seat_tag(sid)) * 8.6 / 2 + 6, 12
        dy = 0
        free = [step for step in (0, 26, -26, 52, -52, 78, -78)           # nudge a colliding label up or down
                if all(abs(cx - bx) > hw + bw or abs(cy + step - by) > hh + bh for bx, by, bw, bh in boxes)]
        clear = [step for step in (free + [18, -18] if dots_ else [])
                 if not any(abs(cx - p_) < hw + 4 and abs(cy + step - q_) < hh + 4 for p_, q_ in dots_)
                 and all(abs(cx - bx) > hw + bw or abs(cy + step - by) > hh + bh for bx, by, bw, bh in boxes)
                 and (step == 0 or _inside(sid, cx, cy + step))]
        if clear or free:
            dy = (clear or free)[0]
        boxes.append((cx, cy + dy, hw, hh))
        offs.append((sid, dy))
    off = dict(offs)
    if ("Mandal names" in LAY or "Mandal dots" in LAY) and len(ms):
        big = ms.assign(n=ms["polygon"].map(len)).sort_values("n", ascending=False).drop_duplicates("mandal_code")
        ml = pd.DataFrame({"p": big["polygon"].map(centre),
                           "t": big["mandal_code"].map(mnames).fillna(big["mandal_code"]).str.title()})
        # a name goes just below its dot; in a district, if that is taken, above or beside it, then in smaller type
        spots_, sizes_ = [], []
        for (x, y), t in zip(ml["p"], ml["t"]):
            found = (None, 11)
            for fs_ in ((11, 9) if code else (11,)):
                hw, hh = len(t) * fs_ * 0.6 / 2 + 3, 8 if fs_ == 11 else 6
                side, half = hw + 7, hw * 0.6
                tries = [(0, 14)] + ([(0, -14), (side, 0), (-side, 0), (half, 14), (-half, 14), (half, -14), (-half, -14),
                                      (side, 10), (-side, 10), (side, -10), (-side, -10), (0, 22), (0, -22)]
                                     if code else [])
                for dx, dy in tries:
                    cx, cy = x * kx + dx, -y * ky + dy
                    if (all(abs(cx - bx) > hw + bw or abs(cy - by) > hh + bh for bx, by, bw, bh in boxes)
                            and not any(abs(cx - a_) < hw + 4 and abs(cy - b_) < hh + 4 for a_, b_ in dots_
                                        if (a_, b_) != (x * kx, -y * ky))):
                        boxes.append((cx, cy, hw, hh))
                        found = ([dx, dy], fs_)
                        break
                if found[0] is not None:
                    break
            spots_.append(found[0])
            sizes_.append(found[1])
        ml = ml.assign(o=spots_, s=sizes_)
        ml = ml[ml["o"].notna()]
        if LOOK_AFTER and "Mandal dots" in LAY:      # a dot at every mandal's centre, its name just below
            layers.append(pdk.Layer("ScatterplotLayer", id="mandal_dots",
                                    data=pd.DataFrame({"p": big["polygon"].map(centre)}), get_position="p",
                                    get_fill_color=[10, 26, 64, 255], get_line_color=[255, 255, 255, 255], stroked=True,
                                    line_width_min_pixels=1.2, get_radius=1, radius_min_pixels=3.5, radius_max_pixels=5,
                                    pickable=False))
        if "Mandal names" in LAY:
            # thin white outline: the same text in white, shifted 1-1.5 px each way, under the dark text (no box)
            ring_ = [(1.5, 0), (-1.5, 0), (0, 1.5), (0, -1.5), (1, 1), (1, -1), (-1, 1), (-1, -1)]
            halo = pd.concat([ml.assign(o=[[x + dx, y + dy] for x, y in ml["o"]]) for dx, dy in ring_])
            layers.append(pdk.Layer("TextLayer", id="mandal_outline", data=halo, get_position="p", get_text="t",
                                    get_size="s", get_color=[255, 255, 255, 255], font_weight=600, get_pixel_offset="o"))
            layers.append(pdk.Layer("TextLayer", id="mandal_labels", data=ml, get_position="p", get_text="t",
                                    get_size="s", get_color=[16, 24, 40, 255], font_weight=600, get_pixel_offset="o"))
    lab = pd.DataFrame({"p": sv.values, "t": [seat_tag(s) for s in sv.index], "o": [[0, off.get(s, 0)] for s in sv.index]})
    layers.append(pdk.Layer("TextLayer", id="seat_labels", data=lab, get_position="p", get_text="t", get_size=14,
                            get_color=[16, 24, 40, 255], font_weight=700, background=True, get_pixel_offset="o",
                            get_background_color=[255, 255, 255, 235], background_padding=[4, 2, 4, 2]))
else:
    if len(all_lines) and "District borders" in LAY:
        borders = all_lines[all_lines["district_code"] != all_lines["district_b"]]
        borders = borders.assign(p=borders["path"].map(json.loads))
        layers.append(pdk.Layer("PathLayer", id="district_lines", data=borders[["p"]], get_path="p",
                                get_color=LINE + [230], width_min_pixels=1.8))
    if len(ms):
        dl = ms[ms["district"] != ""].groupby("district")["polygon"].apply(lambda s: centre([p for r in s for p in r]))
        # declutter: bigger districts first; drop a name that would sit on top of one already placed
        dpop = mand.assign(d=mand["mandal_code"].map(lambda m: dnames.get(str(pm["predicted_seat"].get(m, ""))
                                                                          .rsplit("-", 1)[0], ""))).groupby("d")[
            "population"].sum() if "population" in mand else pd.Series(dtype=float)
        apts = [p for ring in areas["polygon"] for p in ring]
        z0 = view_for([p[0] for p in apts], [p[1] for p in apts], width_px=880, height_px=540, pad=1.12)["zoom"]
        k0 = 512 * 2 ** z0 / 360
        ky0 = k0 / math.cos(math.radians(sum(p[1] for p in apts) / len(apts)))
        # every one of the districts gets a name: if its centre is taken, nudge it up/down/sideways (pixels)
        keep_lab, nudge = [], {}
        tries = [(0, 0), (0, -15), (0, 15), (0, -30), (0, 30), (-40, 0), (40, 0), (-40, -15), (40, 15),
                 (-40, 15), (40, -15), (0, -45), (0, 45)]
        for n in sorted(dl.index, key=lambda n: -float(dpop.get(n, 0))):
            x, y = dl[n]
            hw = len(SHORT.get(n, n)) * 6.0 / 2 + 4
            for dx, dy in tries:
                cx, cy = x * k0 + dx, -y * ky0 + dy
                if all(abs(cx - bx) > hw + bw or abs(cy - by) > 15 for _, bx, by, bw in keep_lab):
                    keep_lab.append((n, cx, cy, hw))
                    nudge[n] = [dx, dy]
                    break
        dl = dl[[k[0] for k in keep_lab]]
        layers.append(pdk.Layer("TextLayer", id="district_labels",
                                data=pd.DataFrame({"p": dl.values, "t": [SHORT.get(n, n) for n in dl.index],
                                                   "o": [nudge[n] for n in dl.index]}),
                                get_position="p", get_text="t", get_size=10, get_color=[29, 41, 57, 255],
                                font_weight=600, background=True, get_pixel_offset="o",
                                get_background_color=[255, 255, 255, 235], background_padding=[3, 1, 3, 1]))
if "Today's constituencies" in LAY:                 # all 2008 constituencies in view, thin purple outlines + names
    _cur = D.current_acs(scenario, code) if code else pd.DataFrame()
    _nos = (sorted({int(a) for a in _cur["ac_2008"].astype(str) if a.isdigit()}) if len(_cur) and "ac_2008" in _cur
            else list(range(1, 176)))
    _acs = D.map_acs(_nos)
    if len(_acs):
        _acs = _acs.assign(path=_acs["ring"].map(json.loads))
        layers.append(pdk.Layer("PathLayer", id="ac2008_all", data=_acs[["path"]], get_path="path",
                                get_color=[189, 180, 254, 230] if SAT else [105, 65, 198, 200],
                                width_min_pixels=2.2 if SAT else 1.6))
        if "ac_name" in _acs and code:            # names only in a district (175 names statewide would pile up)
            _lab = _acs.groupby("ac_2008_no").agg(path=("path", lambda s: [p for r in s for p in r]),
                                                  n=("ac_name", "first")).reset_index()
            _lab = pd.DataFrame({"p": _lab["path"].map(centre), "t": _lab["n"].astype(str).str.title()})
            layers.append(pdk.Layer("TextLayer", id="ac2008_names", data=_lab, get_position="p", get_text="t",
                                    get_size=10, get_color=[83, 56, 158, 255], font_weight=600, background=True,
                                    get_background_color=[255, 255, 255, 200], background_padding=[2, 1, 2, 1]))
if combo_set and len(ms):                          # another possible set: thin dark outline of its mandals
    cs = ms[ms["mandal_code"].isin(combo_set)]
    layers.append(pdk.Layer("PathLayer", id="combo_outline", data=cs[["polygon"]], get_path="polygon",
                            get_color=[253, 176, 34, 255] if SAT else LINE + [255], width_min_pixels=2.2))
if seat_pick != "—" and len(all_lines):               # the selected seat: blue with a white casing, drawn last
    own = all_lines[(all_lines["seat_a"] == seat_pick) | (all_lines["seat_b"] == seat_pick)]
    own = own.assign(p=own["path"].map(json.loads))
    layers.append(pdk.Layer("PathLayer", id="seat_casing", data=own[["p"]], get_path="p",
                            get_color=[255, 255, 255, 255], width_min_pixels=7))
    layers.append(pdk.Layer("PathLayer", id="seat_selected", data=own[["p"]], get_path="p",
                            get_color=[247, 144, 9, 255], width_min_pixels=4))
if sel_ac and sel_ac.isdigit():
    ashape = D.map_acs([int(sel_ac)])
    if len(ashape):
        ashape["path"] = ashape["ring"].map(json.loads)
        layers.append(pdk.Layer("PathLayer", id="ac2008", data=ashape[["path"]], get_path="path",
                                get_color=[105, 65, 198, 255], width_min_pixels=3.5))

focus = areas[selected] if selected is not None else areas
pts = [p for ring in focus["polygon"] for p in ring]
xs, ys = [p[0] for p in pts], [p[1] for p in pts]
view = pdk.ViewState(**view_for(xs, ys, width_px=880, height_px=540 if not code else 530,
                                pad=1.7 if selected is not None else 1.12))
mark = ("Simulated map" + (" - QUICK test run" if quick else "") +
        f" - scenario {scenario}")
st.markdown(f"<style>div.st-key-card_map {{--map-mark: \"{mark}\";}}</style>", unsafe_allow_html=True)
tooltip = {"html": "<b>{title}</b><br/>{sub}<br/>New seat: <b>{seat}</b><br/>{line1}<br/>{line2}<br/><i>{quality}</i>",
           "style": {"fontSize": "12px", "backgroundColor": "#1d2939", "color": "white", "borderRadius": "10px",
                     "padding": "8px 10px", "maxWidth": "280px"}}
# No street map: Andhra Pradesh only, on a plain light-blue background (an empty map style; Streamlit would otherwise
# draw its default street map of all of India). Zooming out stops a little past the whole state.
_style = {"version": 8, "sources": {},
          "layers": [{"id": "bg", "type": "background", "paint": {"background-color": "#eef4fb"}}]}
if SAT:                               # same Web-Mercator tiles as the map itself, so they line up exactly
    _style["sources"]["sat"] = {"type": "raster", "tiles": [SAT_TILES], "tileSize": 256, "maxzoom": 19,
                                "attribution": "Esri, Maxar, Earthstar Geographics, GIS User Community"}
    _style["layers"].append({"id": "sat", "type": "raster", "source": "sat"})
if NAMES:
    for i_, u_ in enumerate(NAME_TILES):
        _style["sources"][f"names{i_}"] = {"type": "raster", "tiles": [u_], "tileSize": 256, "maxzoom": 19,
                                            "attribution": "Esri"}
        _style["layers"].append({"id": f"names{i_}", "type": "raster", "source": f"names{i_}"})
basemap = "data:application/json;charset=utf-8," + quote(json.dumps(_style, separators=(",", ":")))
view.min_zoom = max(0.0, float(view.zoom) - 1.0)
# mouse wheel scrolls the page (it used to zoom the map away); zoom with the +/− buttons, double-click or pinch
deck = pdk.Deck(layers=layers, initial_view_state=view, tooltip=tooltip, map_style=basemap,
                views=[pdk.View(type="MapView", controller={"scrollZoom": False,
                                                            "doubleClickZoom": True, "touchZoom": True})])

# ---------------------------------------------------------------- legend
if mode == "Vote share":
    legend = (f"<b>{plab(party)} share of valid votes · {year} {election}</b>" +
              "".join(theme.chip(c, lab.replace("-", "–")) for c, lab in zip(PAL, class_labels(BREAKS))) +
              theme.chip(NOSTAND, "not on the ballot") + theme.chip(NODATA, "no usable data"))
elif show_odds:
    legend = (f"<b>Chance each mandal is in {labels.get(seat_pick, seat_pick).split(' (')[0]}</b> (share of the "
              f"{n_maps} simulated maps, weighted by the Commission's guidelines)" + "".join(theme.chip(c, lab) for c, lab in zip(OPAL[::-1], ODDS_LABELS[::-1]))
              + theme.chip("#f2f4f7", "never"))
elif mode == "Majorities" and party in VQ.get("show_blocs", {}):
    legend = (f"<b>{plab(party)} majority (over 50% of valid votes) in the mandal · {election} 2014 and 2024 (years "
              f"fought together)</b>" + theme.chip(MAJ[3], "both") + theme.chip(MAJ[1], "one") +
              theme.chip(MAJ[0], "none") + theme.chip(NODATA, "no usable data"))
elif mode == "Majorities":
    legend = (f"<b>{plab(party)} majority (over 50% of valid votes) in the mandal · {election} 2014, 2019, 2024</b>" +
              "".join(theme.chip(MAJ[n], MAJ_WORDS[n].lower() if n else "none") for n in (3, 2, 1, 0)) +
              theme.chip(NODATA, "no usable data"))
elif mode == "Times first":
    what = "came first"
    legend = (f"<b>How often {plab(party)} {what} · {election}</b>" +
              "".join(theme.chip(c, w) for c, w in zip(CPAL, FREQ_WORDS)) +
              theme.chip(NODATA, f"under {MIN_YEARS} elections / no data"))
elif mode == "Reserved seats":
    _R = RES_SCALE
    legend = ("<b>Reserved seats (SC / ST) on the shown map</b> (darker = this seat is reserved on more of the "
              f"{n_maps} simulated maps)" + "".join(
                  theme.chip(_R[c][i], f"{c} · {w}") for c in ("SC", "ST")
                  for i, w in ((2, "80%+ of maps"), (1, "50–80%"), (0, "under 50%"))) + theme.chip(_R["GEN"], "General"))
else:
    legend = "<b>New seats</b> (one colour per seat)"
if mode not in SEAT_MODES and not show_odds and any(est.get(m) for m in mand["mandal_code"]):
    legend += ("<span><span class='ta-chip' style='background:radial-gradient(#1d2939 30%,transparent 32%) 0 0/6px "
               "6px,#e4e7ec'></span>dots = estimate</span>")
if code:
    legend += "<span><b>12 SC</b> = seat reserved SC on this map · <b>?</b> = reserved on fewer than 80% of maps</span>"
legend += (theme.chip("transparent", "seat border" if code else "district border",
                      "border:0;border-top:3px solid #101828;height:0;border-radius:0") +
           (theme.chip("transparent", "selected seat (shown map)", "border:0;border-top:3px solid #f79009;height:0;"
                                                                   "border-radius:0") if seat_pick != "—" else "") +
           (theme.chip("transparent", "other possible set (dark outline)", "border:0;border-top:2px solid #101828;height:0;"
                                                               "border-radius:0") if combo_set else "") +
           (theme.chip("transparent", "current constituency", "border:0;border-top:3px solid #6941c6;height:0;"
                                                              "border-radius:0") if sel_ac else ""))

# ---------------------------------------------------------------- scope for the panel and tables
scope_rec = rec.copy()
if len(scope_rec):                       # every mandal of the area, also those without a record (counted as no data)
    missing = sorted(set(mand["mandal_code"]) - set(scope_rec["mandal_code"]))
    if missing:
        scope_rec = pd.concat([scope_rec, pd.DataFrame({"mandal_code": missing,
                                                        "mandal_name": [mnames.get(m, m) for m in missing]})],
                              ignore_index=True)
    scope_rec["seat_id"] = scope_rec["mandal_code"].map(pm["predicted_seat"])
scope_name = SHORT.get(pick, pick)
if seat_pick != "—" and len(scope_rec):
    members = ({m.rstrip("*") for m in str(shown_set_).split(";")} if shown_set_ and not pd.isna(shown_set_)
               else set(scope_rec.loc[scope_rec["seat_id"] == seat_pick, "mandal_code"]))
    scope_rec, scope_name = (scope_rec[scope_rec["mandal_code"].isin(members)],
                             labels.get(seat_pick, seat_pick).split(" (")[0])
elif sel_ac and len(scope_rec) and selected is not None:
    scope_rec, scope_name = (scope_rec[scope_rec["mandal_code"].isin(set(areas.loc[selected, "mandal_code"]))],
                             ac_text(sel_ac).split(" (")[0])

# ---------------------------------------------------------------- story strip: one line, three beats
CITY_ACS = D.silver_rows("ac_2008_city") if hasattr(D, "silver_rows") else pd.DataFrame()


def _today_by_district() -> dict:
    """Today's (2008) Assembly constituencies per current district: each constituency counted once, in the district
    holding most of its people; constituencies made only of city wards are placed with their city's wards."""
    if not len(ctn):
        return {}
    out = main_d["district_code"].value_counts().to_dict()
    if len(CITY_ACS) and "city" in CITY_ACS:
        wards = ctn[~ctn["ac_2008"].astype(str).str.isdigit()]
        for city, n in CITY_ACS.groupby("city")["ac_2008_no"].nunique().items():
            w = wards[wards["ac_2008"].astype(str).str.replace("city wards: ", "", regex=False) == city]
            if len(w):
                dc = w.groupby("district_code")["population"].sum().idxmax()
                out[dc] = out.get(dc, 0) + int(n)
    return out


TODAY_BY_D = _today_by_district()


def _today_seats(dcode) -> int:
    return int(TODAY_BY_D.get(dcode, 0))


def _plain(a) -> str:
    """'Sattenapalle (98)' -> 'Sattenapalle'; city wards -> '<town> town'."""
    a = str(a)
    if a.isdigit():
        return ac_name.get(int(a), a).replace(" (City)", "").split(" (")[0]
    return a.replace("city wards: ", "").split(" (")[0] + " town"


def comes_from(sid, top=3) -> list[tuple[str, float]]:
    """Today's constituencies whose people make up the new seat, largest first: [(name, share of the seat)]. A town's
    wards are folded into the constituency of the same name when that constituency is also in the seat."""
    if not len(ctn) or sid not in seat_by_id.index:
        return []
    c = ctn[ctn["predicted_seat"] == sid].groupby("ac_2008")["population"].sum()
    named = {_plain(a): a for a in c.index if str(a).isdigit()}
    merged: dict = {}
    for a, v in c.items():
        key = a
        if not str(a).isdigit():
            stem = _plain(a)[:-5]
            key = named.get(stem, a)
        merged[key] = merged.get(key, 0.0) + float(v)
    tot = sum(merged.values()) or 1.0
    srt = sorted(merged.items(), key=lambda kv: -kv[1])[:top]
    return [(_plain(a), v / tot) for a, v in srt]


def goes_to(ac) -> list[tuple[str, float]]:
    """Where a 2008 constituency's people go: [(new seat, share of the constituency)], largest first."""
    mv_, _city = D.moves_of(scenario, ac)
    if not len(mv_):
        return []
    g = mv_.groupby("predicted_seat")["population"].sum().sort_values(ascending=False)
    tot = float(g.sum()) or 1.0
    return [(labels.get(k, k).split(" (")[0], float(v) / tot) for k, v in g.items()]


def story_line() -> str:
    illu = f"shown map: 1 of {n_maps} simulated" if n_maps else "shown map"
    if seat_pick != "—" and seat_pick in seat_by_id.index:
        s_ = seat_by_id.loc[seat_pick]
        src = comes_from(seat_pick, 2)
        frm = " and ".join(f"<b>{n}</b> ({sh:.0%})" for n, sh in src)
        sure = f"This set of mandals forms the seat in <b>{sure_text(seat_pick)}</b>."
        return (f"<b>{labels.get(seat_pick, seat_pick).split(' (')[0]}</b> · {int(s_['population']) / 1000:,.0f}k "
                f"people" + (f", mostly from today's {frm}" if frm else "") + f". {sure}")
    if sel_ac:
        gt_all = goes_to(sel_ac)
        gt = [(n, sh) for n, sh in gt_all if sh >= 0.005]           # display: slivers under 1% counted apart
        tiny = len(gt_all) - len(gt)
        if gt:
            parts_ = " · ".join(f"<b>{n}</b> {sh:.0%}" for n, sh in gt[:3])
            more = f" and {len(gt) - 3} more" if len(gt) > 3 else ""
            return (f"Today's <b>{ac_text(sel_ac).split(' (')[0]}</b> {'is' if str(sel_ac).isdigit() else 'are'} split "
                    f"across <b>{len(gt)}</b> new "
                    f"seat{'s' if len(gt) != 1 else ''}" + (f" (+{tiny} under 1%)" if tiny else "") +
                    f": {parts_}{more}.")
    if code:
        today = _today_seats(code)
        dr = dist[dist["district_code"] == code]
        sc_ = st_ = None
        if len(dr):
            sc_, st_ = dr.iloc[0].get("sc_seats_mean"), dr.iloc[0].get("st_seats_mean")
        res_ = (f" · reserved on average {sc_:.1f} SC, {st_:.1f} ST across maps"
                if sc_ is not None and not pd.isna(sc_) else "")
        return (f"<b>{SHORT.get(pick, pick)}</b>: <b>{len(seats)}</b> new Assembly seats" +
                (f" (about {today} today)" if today else "") + res_ + f" · {illu}. Click a seat for its story.")
    cur = cfg.rules.get("seats_ac_current")
    ls_cur = cfg.rules.get("seats_ls_current")
    hd = D.headline(scenario)
    return (f"<b>Andhra Pradesh</b>: {cur.value if cur else '175'} → <b>{len(all_seats)}</b> Assembly seats" +
            (f" · {ls_cur.value if ls_cur else 25} → <b>{hd['seats_pc']}</b> Lok Sabha" if hd.get("seats_pc") else "")
            + f" · {len(names)} districts · {illu}. Pick a district or search a constituency.")


foot = " ".join(t_ for t_, _ in notices)
if SAT or NAMES:
    foot = (foot + " " if foot else "") + " ".join(t_ for t_, on_ in ((SAT_CREDIT, SAT), (NAME_CREDIT, NAMES)) if on_)
st.markdown(f"<div class='ta-story'>{story_line()}</div>", unsafe_allow_html=True)

if st.session_state.get("_last_sel") != (seat_pick, sel_ac, code):
    st.session_state["_last_sel"] = (seat_pick, sel_ac, code)
    js = """
        const d = window.parent.document;
        d.querySelectorAll('.st-key-card_panel, .st-key-card_panel *').forEach(e => { if (e.scrollTop) e.scrollTop = 0; });
        const m = d.querySelector('[data-testid="stMain"]') || d.querySelector('section.main');
        if (m && m.scrollTop > 0 && %s) m.scrollTo({top: 0, behavior: 'smooth'});
        """ % ("true" if seat_pick == "—" and not sel_ac else "false")
    if hasattr(st, "iframe"):                         # scroll the panel back to the top after a new selection
        st.iframe(f"<script>{js}</script>", height=1)
    else:                                             # pragma: no cover - older Streamlit / test stubs
        try:
            import streamlit.components.v1 as components
            components.html(f"<script>{js}</script>", height=0)
        except ImportError:
            pass

# ---------------------------------------------------------------- map + side panel
main = st.container(key="mainrow")
left, right = main.columns([3.2, 1.1], gap="small")
with left:
    with st.container(border=True, key="card_map"):
        st.pills("Layers", LAYER_OPTS, selection_mode="multi", default=LAYER_DEFAULT, key="map_layers",
                 help="Switch map layers on or off. Satellite = a satellite picture (Esri World Imagery); Road & place names = Esri's labels on top under the map. Rivers and hills need a map file not loaded yet.")
        st.markdown(f"<div class='ta-legend'>{legend}</div>", unsafe_allow_html=True)
        if foot:
            st.markdown(f"<div class='ta-note' style='margin:2px 0 4px'>{foot}</div>", unsafe_allow_html=True)
        try:
            st.pydeck_chart(deck, height=540 if not code else 530, on_select="rerun", selection_mode="single-object", key="map_sel")
        except TypeError:                                    # older Streamlit without map selection
            st.pydeck_chart(deck, height=540 if not code else 530)

with right:
    with st.container(border=True, key="card_panel", height=640):
        if seat_pick != "—" and seat_pick in seat_by_id.index:
            s = seat_by_id.loc[seat_pick]
            cat, k, tot = reserved_odds(s)
            _bg, _fg = RES_SCALE["pill"].get(cat, RES_SCALE["pill"]["GEN"])
            badge = (f'<span class="ta-badge" style="background:{_bg};color:{_fg}">'
                     f'{RES.get(cat, cat)}</span>')
            odds = f"{k} of {tot} maps" if k is not None else "—"
            st.markdown(f"<div class='ta-eyebrow'>New seat</div><div class='ta-card-title'>"
                        f"{labels.get(seat_pick, seat_pick).split(' (')[0]}</div>{badge}", unsafe_allow_html=True)
            seen = s.get("maps_with_grouping")
            rows = [("Lok Sabha seat (simulated)", f"No. {int(s['pc_no'])}" if not pd.isna(s.get("pc_no")) else "—"),
                    ("People (2011)", f"{int(s['population']):,}"),
                    ("vs average seat", f"{s['deviation']:+.1%}" if not pd.isna(s.get("deviation")) else "—"),
                    ("This mandal set forms the seat in", sure_text(seat_pick))]
            if cat in ("SC", "ST"):
                rows.insert(1, (f"Area reserved {cat} in", odds))
            elif s.get("maps_total"):
                kr = int((s.get("maps_sc") or 0) + (s.get("maps_st") or 0))
                rows.insert(1, ("Area reserved (SC/ST) in", f"{kr} of {int(s['maps_total'])} maps"))
            if D.has("urban_seats"):                      # F20 urban / rural mix
                _u = D.rows("urban_seats", scenario, ac_id=seat_pick)
                if len(_u):
                    _u = _u.iloc[0]
                    _ur = ("" if quick or pd.isna(_u.get("urban_share_p05")) else
                           f" <span style='color:#667085'>({_u['urban_share_p05']:.0%}–{_u['urban_share_p95']:.0%} "
                           "across maps)</span>")
                    rows.append(("Urban people (Census 2011 towns)", f"<b>{_u['urban_share']:.0%}</b> · "
                                 f"{_u['seat_type']}{_ur}"))
            src = comes_from(seat_pick)
            if src:
                st.markdown("<div class='ta-label' style='margin-top:6px'>1 · Where its people live today</div>" +
                            "".join(theme.bar_html(n, round(100 * sh), 100, "#1d4ed8", "%") for n, sh in src),
                            unsafe_allow_html=True)
            st.markdown("<div class='ta-label' style='margin-top:10px'>Key facts</div>" + theme.kv_html(rows),
                        unsafe_allow_html=True)
            if party and mode not in SEAT_MODES and D.has("predicted_seat_votes"):
                allv = D.rows("predicted_seat_votes", scenario, ac_id=seat_pick, party=party, election=election)
                if len(allv):
                    have = set(allv["year"].astype(int))
                    gaps = [y_ for y_ in years_by_el.get(election, []) if y_ not in have]
                    if gaps:
                        allv = pd.concat([allv, pd.DataFrame({"year": gaps, "share": [float("nan")] * len(gaps)})],
                                         ignore_index=True)
                    vrows = []
                    for r in allv.sort_values("year").itertuples():
                        if not pd.isna(r.share):
                            rng = (f" <span style='color:#667085'>({min(r.share_p05, r.share):.0%}–"
                                   f"{max(r.share_p95, r.share):.0%})</span>"
                                   if not quick and not pd.isna(r.share_p05) else "")
                            vrows.append((str(int(r.year)), f"<b>{r.share:.0%}</b>{rng}"))
                        else:
                            cov_ = getattr(r, "coverage", None)
                            why = ("too few votes" if cov_ is not None and not pd.isna(cov_)
                                   and cov_ < float(VQ.get("min_seat_coverage", 0.8))
                                   else "not on the ballot" if cov_ is not None and not pd.isna(cov_)
                                   else "no usable data")
                            vrows.append((str(int(r.year)), f"<span style='color:#667085'>{why}</span>"))
                    st.markdown(f"<div class='ta-label' style='margin-top:10px'>2 · Past votes on this area: "
                                f"{plab(party)} share, {election}</div>" + theme.kv_html(vrows),
                                unsafe_allow_html=True)
                    if not quick:
                        st.caption("Range: the same area across all simulated maps; boundary variation only, not "
                                   "vote uncertainty.")
            if len(my_combos) or p_in:
                mem_ = ({m.rstrip("*") for m in str(shown_set_).split(";")} if shown_set_ and not pd.isna(shown_set_)
                        else set(p_in))
                core = sum(1 for m in mem_ if p_in.get(m, 0) >= 0.9) if p_in else 0
                st.markdown("<div class='ta-label' style='margin-top:12px'>3 · How sure are we</div>"
                            f"<div class='ta-note'>{core} mandal{'s are' if core != 1 else ' is'} in this seat on 9 "
                            f"in 10 maps" + ("." if mem_ and core == len(mem_) else "; the rest change from map to map.") +
                            "</div>", unsafe_allow_html=True)
            opts_box = st.expander("Other possible mandal sets and chances",
                                   expanded=bool(len(shown_row)) and opt != int(shown_row["option"].iloc[0])) \
                if (len(my_combos) or p_in) else st.container()
            if len(my_combos):
                opts_box.markdown(f"<div class='ta-label'>Possible sets of mandals for the "
                                  f"{around(seat_pick)} · chance under the Commission's guidelines</div>",
                                  unsafe_allow_html=True)
                shown_set = seat_by_id.loc[seat_pick].get("shown_set") if "shown_set" in seat_by_id else None
                pct_ = lambda x: "<1%" if 0 < x < 0.005 else f"{x:.0%}"  # noqa: E731
                optlab = {int(r.option): f"{pct_(getattr(r, 'p_sop', r.p))} · " + " + ".join(
                    mname(m) for m in r.mandal_codes.split(";")) + ("  ◀ on the map" if r.mandal_codes == shown_set
                                                                     else "")
                          for r in my_combos.itertuples()}
                opts_box.radio("Option", list(optlab), key=COMBO_KEY, format_func=lambda k: optlab[k],
                         label_visibility="collapsed")
                rest = 1 - float(my_combos["p_sop" if "p_sop" in my_combos else "p"].sum())
                opts_box.caption(("Dark outline on the map = the chosen set. " if combo_set else "") + "Chances weight each simulated map by how "
                           "well it follows the guidelines (whole mandals, compact, balanced); see the tab." +
                           (f" Other, rarer sets: {rest:.0%} of maps." if rest > 0.005 else ""))
            if p_in:
                srt_ = sorted(p_in.items(), key=lambda kv: -kv[1])
                bars = "".join(theme.bar_html(mnames.get(m, m).title(), round(100 * p), 100, OPAL[odds_class(p)],
                                              "%") for m, p in srt_[:12])
                sz = sizes_d[sizes_d["ac_id"] == seat_pick].sort_values("n_mandals") if len(sizes_d) else sizes_d
                sz_txt = " · ".join(f"{int(r.n_mandals)} mandal{'' if int(r.n_mandals) == 1 else 's'}: {getattr(r, 'p_sop', r.p):.0%}" for r in sz.itertuples())
                opts_box.markdown(f"<div class='ta-label' style='margin-top:12px'>Chance of each mandal being in it</div>"
                            f"{bars}" +
                            (f"<div class='ta-note'>How many mandals: {sz_txt}</div>" if sz_txt else ""),
                            unsafe_allow_html=True)
                if mode not in SEAT_MODES:
                    opts_box.caption("Switch **Colour by** to *New seats* to see these chances on the map.")
            shown_txt = re.sub(r" H/[Oo][^;(]*", "", str(s["mandals"]))
            st.caption(f"On the shown map: {shown_txt}" + (" (share of a mandal when split)" if "%" in shown_txt else ""))
            st.button("Clear selection", on_click=clear_selection, key="clear_seat", width="stretch")
        elif sel_ac:
            st.markdown(f"<div class='ta-eyebrow'>Today's constituency (2008)</div><div class='ta-card-title'>"
                        f"{ac_text(sel_ac).split(' (')[0]}</div>", unsafe_allow_html=True)
            gt = goes_to(sel_ac)
            if gt:
                st.markdown("<div class='ta-label' style='margin-top:6px'>Where its people go (new seats)</div>" +
                            "".join(theme.bar_html(n, round(100 * sh), 100, "#6941c6", "%",
                                                  value=None if sh >= 0.005 else "<b>&lt;1</b>") for n, sh in gt[:8]),
                            unsafe_allow_html=True)
            st.caption("Purple outline on the map. Full table: tab *Today → new seats*.")
            st.button("Clear selection", on_click=clear_selection, key="clear_ac", width="stretch")
        else:
            st.markdown(f"<div class='ta-eyebrow'>{'District' if code else 'State'}</div>"
                        f"<div class='ta-card-title'>{pick}</div>", unsafe_allow_html=True)
            st.markdown(theme.kv_html([("New assembly seats", f"{len(seats)}")] + (
                [("Reserved on the shown map", f"{int((seats['category'] == 'SC').sum())} SC · "
                  f"{int((seats['category'] == 'ST').sum())} ST")] if "category" in seats else [])
                + [("Mandals", f"{len(mand)}")]),
                        unsafe_allow_html=True)
            if not code and len(ctn):
                gain = sorted(((SHORT.get(n, n), int((all_seats["ac_id"].str.rsplit("-", n=1).str[0] == c).sum()),
                                _today_seats(c)) for n, c in names.items()), key=lambda x: (-(x[1] - x[2]), x[0]))
                top = max(g[1] for g in gain) or 1
                st.markdown("<div class='ta-label' style='margin-top:10px'>Seats per district: about today → new "
                            "(most gain first)</div>" +
                            "".join(theme.bar_html(n, k, top, "#1d4ed8", "", value=f"{t} → <b>{k}</b>") for n, k, t in gain),
                            unsafe_allow_html=True)
            st.caption("Click the map or search to select a seat.")
            if code and len(seats):
                with st.expander(f"All {len(seats)} seats on the shown map", expanded=False):
                  rows_ = []
                  for r in seats.sort_values("ac_id").itertuples():
                      cat = r.category if getattr(r, "category", None) in ("SC", "ST") else "GEN"
                      if cat in ("SC", "ST"):
                          _c, kk, tt = reserved_odds(seat_by_id.loc[r.ac_id])
                          cat += f" ({kk}/{tt})" if kk is not None else ""
                      elif getattr(r, "maps_total", 0):
                          kr = int((getattr(r, "maps_sc", 0) or 0) + (getattr(r, "maps_st", 0) or 0))
                          cat += f" ({kr}/{int(r.maps_total)} res.)" if kr else ""
                      rows_.append((labels.get(r.ac_id, r.ac_id).split(" (")[0],
                                    f"{cat} · {int(r.population) / 1000:.0f}k"))
                  st.markdown("<div class='ta-label' style='margin-top:10px'>Seats on the shown map (reservation · "
                              "people; 'res.' = maps where a general seat's area is reserved)</div>" +
                              theme.kv_html(rows_), unsafe_allow_html=True)
        # distribution of the scope, matching the colour mode, weighted by people
        if len(scope_rec) and mode not in SEAT_MODES:
            pop = scope_rec["mandal_code"].map(mpop).fillna(0)
            if mode == "Vote share":
                cls = [class_of(rv(m, f"share_{year}"), BREAKS) if vote_state(m) == "ok" else vote_state(m)
                       for m in scope_rec["mandal_code"]]
                lab = class_labels(BREAKS)
                parts = [(lab[i], PAL[i], float(pop[[c == i for c in cls]].sum())) for i in range(len(PAL))]
                parts += [("not on the ballot", NOSTAND, float(pop[[c == "not_on_ballot" for c in cls]].sum())),
                          ("no usable data", NODATA, float(pop[[c == "no_data" for c in cls]].sum()))]
                head = f"People in {scope_name} by {plab(party)} share · {year} {election}"
            elif mode == "Majorities":
                ns = [maj_class(m) for m in scope_rec["mandal_code"]]
                parts = [(f"{MAJ_WORDS[n]} · {sum(c == n for c in ns)} mandal" +
                          ("" if sum(c == n for c in ns) == 1 else "s"), MAJ[n],
                          float(pop[[c == n for c in ns]].sum())) for n in (3, 2, 1, 0)]
                parts.append((f"no data · {sum(c is None for c in ns)}", NODATA,
                              float(pop[[c is None for c in ns]].sum())))
                few = int((scope_rec["years"] < MIN_YEARS).sum())
                head = (f"Mandals in {scope_name} by {plab(party)} majorities ({election} 2014–24); bar = share of "
                        f"people" + (f"; {few} mandal{'s have' if few != 1 else ' has'} fewer than {MIN_YEARS} elections with data (grey)"
                                     if few else ""))
            else:
                cls = [freq_class(w, y, MIN_YEARS) for w, y in zip(scope_rec[count_key], scope_rec["years"])]
                parts = [(FREQ_WORDS[n], CPAL[n], float(pop[[c == n for c in cls]].sum())) for n in (3, 2, 1, 0)]
                parts.append((f"under {MIN_YEARS} elections", NODATA, float(pop[[c is None for c in cls]].sum())))
                what = "came first" if count_key == "wins" else "won over 50%"
                head = f"People in {scope_name} by how often {plab(party)} {what} · {election}"
            n_est = sum(est.get(m, False) for m in scope_rec["mandal_code"])
            st.markdown(f"<div class='ta-label' style='margin-top:12px'>{head}</div>" +
                        theme.stack_html([p for p in parts if p[2] > 0],
                                         f"Share of 2011 population. {n_est} of {len(scope_rec)} mandals are "
                                         f"estimates (dotted)."), unsafe_allow_html=True)

# ---------------------------------------------------------------- details below the map
tab_m, tab_odds, tab_ac, tab_about = st.tabs(["Mandal results", "Seat options", "Today → new seats",
                                               "About"])
with tab_odds:
    if not code or combos_d.empty:
        st.info("Pick a district under **Area** to see, for each new seat, the possible sets of mandals and how "
                "often each appears." + ("" if D.has("seat_combos") else " (Run the mandals step to build them.)"))
    else:
        rows = []
        ids_ = [seat_pick] if seat_pick != "—" and seat_pick in set(combos_d["ac_id"]) else combos_d["ac_id"].unique()
        if seat_pick != "—":
            st.caption("Showing the selected seat. Clear the selection to list every seat in the district.")
        for sid in sorted(ids_, key=lambda x: int(x.rsplit("-", 1)[1])):
            for r in combos_d[combos_d["ac_id"] == sid].sort_values("option").itertuples():
                rows.append({"Seat": f"{labels.get(sid, sid).split(' (')[0]} · {around(sid)}", "Option": int(r.option),
                             "Chance": getattr(r, "p_sop", r.p) * 100, "All maps": r.p * 100,
                             "Mandals": int(r.n_mandals),
                             "On the map": "yes" if r.mandal_codes == seat_by_id.loc[sid].get("shown_set") else "",
                             "Set of mandals": " + ".join(mname(m) for m in r.mandal_codes.split(";"))})
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", column_config={
            "Chance": st.column_config.ProgressColumn("Chance (guideline-weighted)", format="%.0f%%", min_value=0,
                                                      max_value=100),
            "All maps": st.column_config.NumberColumn("Share of all maps", format="%.0f%%"),
            "Set of mandals": st.column_config.TextColumn(width="large")})
        st.caption(f"Each new seat is not fixed: across {n_maps} simulated legal maps it forms around the same core "
                   f"place but takes different sets of neighbours (up to 10 sets per seat; a mandal is in a set when "
                   f"at least 10% of its people are in the seat, '(part)' when it is split).")
        with st.expander("How the chances follow the Delimitation Commission's guidelines (SOP)", expanded=False):
            st.markdown(f"""
| Guideline (Delimitation Act 2026 s.9(1)(a); 2008 Guidelines and Methodology) | In this model |
|---|---|
| Seats inside one district, as far as practicable | every simulated map |
| Contiguous, no enclaves | every simulated map |
| Lowest administrative unit (village / ward) never broken | every simulated map (villages and wards are the building blocks) |
| Population within ±10% of the average | every simulated map |
| Sub-divisions and tehsils (mandals) kept intact where practicable | simulator prefers whole mandals; **weight halves per avoidable split** (beyond what population forces) |
| Geographically compact | **weight halves per {float(SOPW.get('cut_share', 0.2)):.0%} more village links cut** than the district's most compact map |
| Equal population (as close as practicable) | **weight halves per {float(SOPW.get('deviation', 0.05)) * 100:.0f} points worse** mean deviation than the district's best map |
| SC / ST seats where their share is highest | applied on every map (reservation odds shown per seat) |
| Physical features (rivers, hills, forests), communication, public convenience; revenue divisions; north-to-south drawing order | **not modelled yet** (needs river / road / revenue-division layers) |

Chance = share of maps with each map weighted as above (config: SOP weighting, status ASSUMED).""" +
                        (f" In this district the weighting is equivalent to **{eff_maps:.0f} of {n_maps}** maps "
                         f"(the rest count little because they break more mandals or are less compact)."
                         if eff_maps else "") + (" QUICK run: chances are rough." if quick else ""))

with tab_m:
    if len(scope_rec):
        t = scope_rec.copy()
        t["mandal_name"] = t["mandal_code"].map(lambda m: mnames.get(m, m)).astype(str).str.title()
        t["new seat"] = t["seat_id"].map(lambda s: labels.get(s, "—").split(" (")[0] if isinstance(s, str) else "—")
        t["data"] = t["mandal_code"].map(lambda m: "estimate" if est.get(m) else "mandal counts")
        t["First"] = [f"{int(w)} of {int(y)}" if not pd.isna(w) else "—" for w, y in zip(t["wins"], t["years"])]
        t["Over 50%"] = [f"{int(w)} of {int(y)}" if not pd.isna(w) else "—" for w, y in zip(t["majorities"], t["years"])]
        t["Close"] = t["years_close"].replace("", "—").fillna("—") if "years_close" in t else "—"
        show = t.sort_values(["wins", "majorities"], ascending=False)[
            ["mandal_name", "new seat", "First", "Over 50%", "Close"] + share_cols + ["data"]].rename(
            columns={"mandal_name": "Mandal", "new seat": "New seat", "data": "Data",
                     "Close": f"Close (<{VQ.get('close_margin', 0.01):.0%})", **{c: c[-4:] for c in share_cols}})
        yrs_c = [c for c in show.columns if c[:4].isdigit()]
        st.dataframe(pct_table(show, yrs_c, 100, lambda x: class_style(x, BREAKS, PAL)), hide_index=True,
                     width="stretch")
        st.caption(f"{plab(party)} share of valid votes per year ({election}), coloured like the Vote share map; — = not on the "
                   f"ballot or too few votes counted. First / Over 50% count only elections with usable data where "
                   f"the party stood. 'estimate': most of the mandal's figure is its constituency's average.")
    elif not party:
        st.info("Pick **Vote share**, **Times first** or **Majorities** and a party to list mandal results.")
    else:
        st.info("No mandal results for this selection.")

with tab_ac:
    if not code:
        st.info("Search a current constituency above, or pick a district under **Area**.")
    elif not sel_ac and seat_pick != "—":
        src_all = comes_from(seat_pick, top=20)
        st.markdown(f"#### {labels.get(seat_pick, seat_pick).split(' (')[0]}: where its people live today")
        st.dataframe(pd.DataFrame({"Today's constituency": [n for n, _ in src_all],
                                   "Share of the new seat": [100 * sh for _, sh in src_all]}),
                     hide_index=True, width="stretch", column_config={
                         "Share of the new seat": st.column_config.ProgressColumn(format="%.0f%%", min_value=0,
                                                                                  max_value=100)})
        st.caption("Search a current constituency above (e.g. Gurazala) to see the other direction: where its "
                   "people move to.")
    elif not sel_ac:
        st.info("Search a current constituency above (e.g. Gurazala) to see which new seats its people move to.")
    else:
        moves, city = D.moves_of(scenario, sel_ac)
        st.markdown(f"#### {ac_text(sel_ac)} today → new seats on the shown map")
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
                    t[f"{plab(party)} {c[-4:]}"] = t["predicted_seat"].map(sr[c]) * 100
                    pcols.append(f"{plab(party)} {c[-4:]}")
            t["predicted_seat"] = t["predicted_seat"].map(lambda s: labels.get(s, s))
            t["share_of_2008_ac"] = t["share_of_2008_ac"] * 100
            for c in pcols:
                t[c] = t[c].map(lambda v: "—" if pd.isna(v) else f"{v:.0f}%")
            st.dataframe(indian(t), hide_index=True, width="stretch", column_config={
                "predicted_seat": "New seat",
                "population": st.column_config.NumberColumn("People (2011)"),
                "share_of_2008_ac": st.column_config.ProgressColumn("Share of today's constituency", format="%.0f%%",
                                                                    min_value=0, max_value=100),
                "mandals": st.column_config.TextColumn("Mandals involved", width="medium"),
                **{c: st.column_config.TextColumn(c) for c in pcols}})
            if pcols:
                st.caption(f"{plab(party)} columns: share of valid votes on each new seat's area ({election}); empty "
                           f"where under {float(VQ.get('min_seat_coverage', 0.8)):.0%} of the seat has usable votes.")

with tab_about:
    st.markdown(f"""
- **The map shown** is one simulated legal map for the whole state: of the {n_maps or 'simulated'} \
maps, the one whose seats' mandal sets are the most common under the Commission's guidelines (one statewide map, \
because reservation and Lok Sabha seats are decided per statewide map). Seats stay inside a district, use whole mandals where population allows, and are \
within ±10% of the average seat. It is not the Delimitation Commission's map and not a forecast of it. Seat numbers \
are our labels.
- **Reservation** depends on the map: "SC, 35/50 maps" means the area of this seat is reserved SC on 35 of the \
simulated maps. On the map, "7 SC?" marks a seat reserved on fewer than 80% of maps; a general seat's odds of \
being reserved are in its panel.
- **Vote share**: each 2014 / 2019 / 2024 polling booth is placed in its 2011 mandal (reported mandal, village name, \
same polling station in an earlier year); otherwise the constituency's votes are shared out. **Dots** mark mandals \
where less than {LOC_T:.0%} of votes could be placed in the mandal itself. Mandal-years where valid votes are under \
{float(VQ.get('min_mandal_coverage', 0.3)):.0%} of estimated adults are left out. A party with no votes in a mandal \
was **not on the ballot** there (alliance seat-sharing), shown in light grey, never as 0%.
- **Majorities**: in how many of the elections 2014, 2019 and 2024 the party had \
more than half of valid votes in the mandal: all three blue, two orange, one yellow, none red. Mandals with fewer \
than three elections of usable data are counted over those (the tooltip says "of 2").
- **Chance per mandal**: select a seat (with *New seats*) to colour each mandal by its chance of being in that seat across \
the simulated maps; the tab *Seat options* lists, per seat, the mandals always in it and the possible ones.
- **Times first**: among elections with usable data where the party stood (at least {MIN_YEARS}): \
every time / most / some / never. "First" = most votes among the named parties and more than all other parties \
combined. **NDA** = TDP + JSP + BJP in years they fought together (2014, 2024).
- **Boundaries**: Survey of India via datta07/INDIAN-SHAPEFILES. Andhra Pradesh only, with no street map \
underneath.
- The map opens on YSRCP's Assembly majorities (owner's choice for this internal tool). Every party, and the NDA \
bloc, uses the same colours and the same rules. The tool describes possible maps; it does not recommend any.""")
