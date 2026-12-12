"""District sets: for one district, the whole ways its mandals can be divided into its Assembly seats.

Seats are not named. Each district's mandals are numbered (north to south), and a set reads like
"Set 1 · Seat A: 2, 3, 4 · Seat B: 1, 5, 6 · Seat C: 7-11", with the share of simulated maps that divide the district
that way. Reads the mandals stage output district_sets and map shapes. Displays only.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import pandas as pd
import streamlit as st

st.set_page_config(page_title="District sets · AP Delimitation", page_icon="🗺️", layout="wide",
                   initial_sidebar_state="collapsed")

import theme  # noqa: E402
from common import config, data_or_stop, page_header, scenario_sidebar  # noqa: E402

theme.inject()
cfg = config()
D = data_or_stop()
scenario = scenario_sidebar(D, cfg)
SHORT = cfg.raw.get("dashboard", {}).get("short_names", {})

page_header(D, scenario, cfg, "District sets",
            "Every way a district's mandals can be divided into its Assembly seats: Set 1, Set 2, Set 3…")

if not D.has("district_sets") or "silver.map_mandals" not in D.tables:
    theme.alert("This page needs the latest mandals step (it now also writes whole-district sets) and map shapes.",
                "warning")
    st.code(f"delim --map-shapes\ndelim --stage mandals --scenario {scenario}", language="bash")
    st.stop()


def _f(x, nd=4):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) else round(x, nd)


@st.cache_data(show_spinner="Preparing district sets…", max_entries=4)
def build(scenario: str, token: str) -> dict:
    ds = D.table("district_sets", scenario)
    dist_ = D.districts(scenario)
    seats_ = D.table("predicted_seats", scenario)
    mand = D.table("mandal_seats", scenario)
    mname = {c: str(n).split(" H/O")[0].split(" H/o")[0].title() for c, n in zip(mand["mandal_code"], mand["mandal_name"])}
    mpop = dict(zip(mand["mandal_code"], mand["population"]))
    mdist = dict(zip(mand["mandal_code"], mand["district_code"]))
    kept = dict(zip(mand["mandal_code"], mand["p_kept_whole"])) if "p_kept_whole" in mand else {}
    total = float(seats_["population"].sum()) if len(seats_) else float(mand["population"].sum())
    n_ac = len(seats_) if len(seats_) else int(dist_["seats"].sum())
    ideal = total / n_ac

    shapes = D.silver_rows("map_mandals")
    shapes["mandal_code"] = shapes["mandal_2011_code"].astype(str).str.zfill(5)
    shapes["poly"] = shapes["ring"].map(json.loads)
    lons = [p[0] for r in shapes["poly"] for p in r]
    lats = [p[1] for r in shapes["poly"] for p in r]
    lo0, lo1, la0, la1 = min(lons), max(lons), min(lats), max(lats)
    kx = math.cos(math.radians((la0 + la1) / 2))
    W = 1000.0
    k = W / ((lo1 - lo0) * kx)
    H = round((la1 - la0) * k, 1)

    def path(pts):
        out, last, bb = [], None, [1e9, 1e9, -1e9, -1e9]
        for lon, lat in pts:
            q = (round((lon - lo0) * kx * k, 1), round((la1 - lat) * k, 1))
            if q != last:
                out.append(f"{q[0]:g},{q[1]:g}")
                last = q
                bb = [min(bb[0], q[0]), min(bb[1], q[1]), max(bb[2], q[0]), max(bb[3], q[1])]
        return ("M" + "L".join(out) + "Z", bb) if len(out) > 1 else ("", bb)

    mandals: dict = {}
    for r in shapes.itertuples():
        d, bb = path(r.poly)
        if not d:
            continue
        m = mandals.setdefault(r.mandal_code, {"n": mname.get(r.mandal_code, str(r.mandal_name).title()),
                                               "dc": mdist.get(r.mandal_code, ""), "pop": int(mpop.get(r.mandal_code, 0) or 0),
                                               "kw": _f(kept.get(r.mandal_code), 3), "parts": [],
                                               "bb": [1e9, 1e9, -1e9, -1e9], "a": -1})
        m["parts"].append(d)
        area = (bb[2] - bb[0]) * (bb[3] - bb[1])
        if area > m["a"]:
            m["a"], m["cx"], m["cy"] = area, round((bb[0] + bb[2]) / 2, 1), round((bb[1] + bb[3]) / 2, 1)
        m["bb"] = [min(m["bb"][0], bb[0]), min(m["bb"][1], bb[1]), max(m["bb"][2], bb[2]), max(m["bb"][3], bb[3])]
    # number each district's mandals north to south (rows of ~25 SVG units), west to east within a row
    by_d: dict = {}
    for c, m in mandals.items():
        m.pop("a", None)
        by_d.setdefault(m["dc"], []).append(c)
    for dc, codes in by_d.items():
        codes.sort(key=lambda c: (round(mandals[c].get("cy", 0) / 25), mandals[c].get("cx", 0)))
        for i, c in enumerate(codes, start=1):
            mandals[c]["no"] = i

    sets: dict = {}
    for r in ds.sort_values(["district_code", "option"]).itertuples():
        seats = json.loads(r.seats)
        for s in seats:
            s["dev"] = _f(s["pop"] / ideal - 1)
        sets.setdefault(r.district_code, []).append({"o": int(r.option), "seats": seats, "p": _f(r.p_sop),
                                                     "pr": _f(r.p), "maps": int(r.maps), "n": int(r.n_sets)})
    dists = [{"c": r.district_code, "n": SHORT.get(r.district_name, r.district_name), "full": r.district_name,
              "seats": int(r.seats), "pop": int(r.population), "mandals": int(r.mandals),
              "maps": int(r.maps) if "maps" in dist_ else 0} for r in dist_.itertuples()]
    dists.sort(key=lambda d: d["n"])
    return {"W": W, "H": H, "mandals": mandals, "sets": sets, "dists": dists, "ideal": int(ideal)}


runs_ = "|".join(sorted(str(getattr(v, "run_id", v)) for v in D.latest(scenario).values()))
data = build(scenario, f"{runs_}|{cfg.version}")
ui = {"quick": bool(D.maps_from_quick_run(scenario)),
      "tol": float(cfg.rules["tolerance"].value) if "tolerance" in cfg.rules else 0.10,
      "share": float(cfg.rules["set_member_share"].value) if "set_member_share" in cfg.rules else 0.10,
      "district": st.session_state.get("sel_district") or ""}
TEMPLATE = (Path(__file__).resolve().parent.parent / "district_sets.html").read_text(encoding="utf-8")
safe = lambda o: json.dumps(o, separators=(",", ":")).replace("<", "\\u003c")  # noqa: E731
st.components.v1.html(TEMPLATE.replace("__DATA__", safe(data)).replace("__UI__", safe(ui)), height=2000, scrolling=False)
