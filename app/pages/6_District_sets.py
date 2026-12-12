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
from common import (config, data_or_stop, page_header, remember_district, scenario_basis,  # noqa: E402
                    scenario_sidebar, shared_district)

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


dist_all = D.districts(scenario)
dnames = {SHORT.get(r.district_name, r.district_name): r.district_code for r in dist_all.sort_values("district_name").itertuples()}
opts = list(dnames)
shared_district("district_sets", opts)
default = next((i for i, n in enumerate(opts) if "alluri" in n.lower()), 0)
pick = st.selectbox("District", opts, index=default, key="district_sets",
                    help="Each district is shown on its own so its villages can be drawn and named.")
remember_district(pick, "district_sets")
dc = dnames[pick]


@st.cache_data(show_spinner="Preparing the district…", max_entries=8)
def build(scenario: str, token: str, dc: str, basis: str = "state") -> dict:  # noqa: C901
    ds = D.table("district_sets", scenario)
    ds = ds[ds["district_code"] == dc]
    dist_ = D.districts(scenario)
    seats_ = D.table("predicted_seats", scenario)
    mand = D.table("mandal_seats", scenario)
    mname = {c: str(n).split(" H/O")[0].split(" H/o")[0].title() for c, n in zip(mand["mandal_code"], mand["mandal_name"])}
    mpop = dict(zip(mand["mandal_code"], mand["population"]))
    kept = dict(zip(mand["mandal_code"], mand["p_kept_whole"])) if "p_kept_whole" in mand else {}
    here = set(mand.loc[mand["district_code"] == dc, "mandal_code"].astype(str))
    total = float(seats_["population"].sum()) if len(seats_) else float(mand["population"].sum())
    n_ac = len(seats_) if len(seats_) else int(dist_["seats"].sum())
    ideal = total / n_ac

    shapes = D.silver_rows("map_mandals")
    shapes["mandal_code"] = shapes["mandal_2011_code"].astype(str).str.zfill(5)
    shapes = shapes[shapes["mandal_code"].isin(here)]
    shapes["poly"] = shapes["ring"].map(json.loads)
    code_int = int(str(dc).replace("LGD-", ""))
    vil = D.silver_rows("map_villages", "district_code = ?", (code_int,))
    vil = vil[vil["mandal_2011_code"].astype(str).str.zfill(5).isin(here)] if len(vil) else vil
    pts = [p for r in shapes["poly"] for p in r]
    lo0, lo1 = min(p[0] for p in pts), max(p[0] for p in pts)
    la0, la1 = min(p[1] for p in pts), max(p[1] for p in pts)
    kx = math.cos(math.radians((la0 + la1) / 2))
    W = 1000.0
    k = W / max((lo1 - lo0) * kx, 1e-9)
    H = round((la1 - la0) * k, 1)

    def path(pts_):
        out, last, bb = [], None, [1e9, 1e9, -1e9, -1e9]
        for lon, lat in pts_:
            q = (round((lon - lo0) * kx * k, 1), round((la1 - lat) * k, 1))
            if q != last:
                out.append(f"{q[0]:g},{q[1]:g}")
                last = q
                bb = [min(bb[0], q[0]), min(bb[1], q[1]), max(bb[2], q[0]), max(bb[3], q[1])]
        return ("M" + "L".join(out) + "Z", bb) if len(out) > 1 else ("", bb)

    def add(store, key, d, bb, extra):
        m = store.setdefault(key, {**extra, "parts": [], "bb": [1e9, 1e9, -1e9, -1e9], "a": -1})
        m["parts"].append(d)
        area = (bb[2] - bb[0]) * (bb[3] - bb[1])
        if area > m["a"]:
            m["a"], m["cx"], m["cy"] = area, round((bb[0] + bb[2]) / 2, 1), round((bb[1] + bb[3]) / 2, 1)
        m["bb"] = [min(m["bb"][0], bb[0]), min(m["bb"][1], bb[1]), max(m["bb"][2], bb[2]), max(m["bb"][3], bb[3])]

    mandals: dict = {}
    for r in shapes.itertuples():
        d, bb = path(r.poly)
        if d:
            add(mandals, r.mandal_code, d, bb, {"n": mname.get(r.mandal_code, str(r.mandal_name).title()),
                                                 "pop": int(mpop.get(r.mandal_code, 0) or 0),
                                                 "kw": _f(kept.get(r.mandal_code), 3)})
    villages: dict = {}
    for r in vil.itertuples():
        d, bb = path(json.loads(r.ring))
        if d:
            add(villages, str(r.node_id), d, bb, {"n": str(r.name or "").title() or str(r.node_id),
                                                  "m": str(r.mandal_2011_code).zfill(5)})
    for store in (mandals, villages):
        for m in store.values():
            m.pop("a", None)
    for c in sorted(here - set(mandals)):         # e.g. transferred villages with no outline in the boundary data
        mandals[c] = {"n": mname.get(c, c), "pop": int(mpop.get(c, 0) or 0), "kw": _f(kept.get(c), 3), "parts": [],
                      "bb": None, "noshape": 1}
    order = sorted((c for c in mandals if "cy" in mandals[c]),
                   key=lambda c: (round(mandals[c]["cy"] / 60), mandals[c]["cx"]))
    order += sorted(c for c in mandals if "cy" not in mandals[c])
    for i, c in enumerate(order, start=1):
        mandals[c]["no"] = i

    sets = []
    maps_needed = sorted({int(x) for x in ds.get("example_map", pd.Series(dtype=int)).dropna()})
    asg = pd.DataFrame()
    if maps_needed and D.has("ensemble_assignment"):
        ph = ",".join("?" * len(maps_needed))
        asg = D._q(f"SELECT node_id, seat, map_no FROM gold.ensemble_assignment WHERE district_code = ? "
                   f"AND scenario_id = ? AND map_no IN ({ph})", (dc, scenario, *maps_needed))
    row = dist_[dist_["district_code"] == dc].iloc[0]
    dideal = float(row.population) / max(int(row.seats), 1)
    limit = dideal if basis == "district" else ideal          # what the +/-tolerance is measured against
    for r in ds.sort_values("option").itertuples():
        seats = json.loads(r.seats)
        for s_ in seats:
            s_["dev"] = _f(s_["pop"] / limit - 1)
            s_["devs"] = _f(s_["pop"] / ideal - 1)
        vseat = {}
        em = getattr(r, "example_map", None)
        if len(asg) and em is not None and not pd.isna(em):
            a_ = asg[asg["map_no"] == int(em)]
            ac_ix = {s_.get("ac"): i for i, s_ in enumerate(seats)}
            for node, seat in zip(a_["node_id"].astype(str), a_["seat"].astype(int)):
                ix = ac_ix.get(f"{dc}-{seat:02d}")
                if ix is not None and node in villages:
                    vseat[node] = ix
        sets.append({"o": int(r.option), "seats": seats, "p": _f(r.p_sop), "pr": _f(r.p), "maps": int(r.maps),
                     "n": int(r.n_sets), "v": vseat})
    dist = {"c": dc, "n": SHORT.get(row.district_name, row.district_name), "full": row.district_name,
            "seats": int(row.seats), "pop": int(row.population), "mandals": int(row.mandals),
            "maps": int(row.maps) if "maps" in dist_ else 0}
    return {"W": W, "H": H, "mandals": mandals, "villages": villages, "sets": sets, "dist": dist, "ideal": int(ideal),
            "dideal": int(round(dideal)), "basis": basis}


runs_ = "|".join(sorted(str(getattr(v, "run_id", v)) for v in D.latest(scenario).values()))
basis = scenario_basis(cfg, scenario)
data = build(scenario, f"{runs_}|{cfg.version}", dc, basis)
ui = {"quick": bool(D.maps_from_quick_run(scenario)),
      "basis": scenario_basis(cfg, scenario),
      "tol": float(cfg.rules["tolerance"].value) if "tolerance" in cfg.rules else 0.10,
      "share": float(cfg.rules["set_member_share"].value) if "set_member_share" in cfg.rules else 0.10}
TEMPLATE = (Path(__file__).resolve().parent.parent / "district_sets.html").read_text(encoding="utf-8")
safe = lambda o: json.dumps(o, separators=(",", ":")).replace("<", "\\u003c")  # noqa: E731
st.components.v1.html(TEMPLATE.replace("__DATA__", safe(data)).replace("__UI__", safe(ui)), height=2000, scrolling=False)
