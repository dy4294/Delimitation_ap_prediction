"""District sets: for one district, the whole ways its mandals can be divided into its Assembly seats.

Seats are not named. Each district's mandals are numbered (north to south), and a set reads like
"Set 1 · Seat A: 2, 3, 4 · Seat B: 1, 5, 6 · Seat C: 7-11", with the share of simulated maps that divide the district
that way. Reads the mandals stage output district_sets and map shapes. Displays only.
"""
from __future__ import annotations

import json
import re
import math
from pathlib import Path

import pandas as pd
import streamlit as st

import theme  # noqa: E402
from common import html_frame, page_of, scenario_basis  # noqa: E402
from delimitation.dashboard import RES_SCALE, SEAT_PALETTE, majority_class, mandal_vote_shares  # noqa: E402


def _f(x, nd=4):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) else round(x, nd)


def _town_name(x) -> str:
    t = str(x or "").split(" (")[0]
    return t if t.isupper() else t.title()


def _towns(D, dc: str, code_int: int, here: set, path, add) -> tuple[dict, dict]:
    """Town outlines of the district and its wards (node -> [town, people]). The boundary data has each town as one
    outline with no district code and no ward lines; its wards (W<mandal>_<town>_<nr>) carry the seats. Display only."""
    towns, wards = {}, {}
    if "silver.graph_nodes" not in D.tables:
        return towns, wards
    nodes = D._q("SELECT node_id, mandal_2011_code, total_population FROM silver.graph_nodes WHERE kind = 'WARD' "
                 "AND CAST(district_code AS VARCHAR) IN (?, ?)", (str(code_int), dc))
    home: dict = {}
    for node, mc, pop in zip(nodes["node_id"].astype(str), nodes["mandal_2011_code"].astype(str), nodes["total_population"]):
        part, mc = node.split("_"), mc.split(".")[0].zfill(5)
        if len(part) >= 3 and mc in here:
            wards[node] = [part[1], int(pop or 0)]
            h = home.setdefault(part[1], {})
            h[mc] = h.get(mc, 0) + int(pop or 0)
    rows = D.silver_rows("map_villages", "district_code IS NULL")
    today = {}                     # page on today's towns (F22): the town's urban body today, when it is another name
    if "silver.urban_now_unit" in D.tables and home:
        ph = ",".join("?" * len(home))
        t = D._q("SELECT DISTINCT CAST(v.census_code AS VARCHAR) AS cc, u.ulb_name FROM silver.urban_now_unit u JOIN "
                 f"silver.census2011_village_pca v USING (unit_id) WHERE CAST(v.census_code AS VARCHAR) IN ({ph})",
                 tuple(home))
        today = dict(zip(t["cc"].astype(str), t["ulb_name"]))
    for r in rows.itertuples():
        town = next((p for p in str(r.node_id).replace("C", "").replace(";", "_").split("_") if p in home), None)
        d, bb = path(json.loads(r.ring)) if town else ("", None)
        if d:
            n = _town_name(r.name)
            now = re.sub(r"\s+municipal corporation$", "", str(today.get(town) or ""), flags=re.I)
            if now and now.lower() != n.lower():
                n = f"{n} (today: {now})"
            add(towns, town, d, bb, {"n": n, "m": max(home[town], key=home[town].get)})
    return towns, wards


@st.cache_data(show_spinner="Preparing the district…", max_entries=8)
def build(_D, scenario: str, token: str, dc: str, basis: str = "state", short: tuple = ()) -> dict:  # noqa: C901
    D, SHORT = _D, dict(short)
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
    towns, wards = _towns(D, dc, code_int, here, path, add)
    for store in (mandals, villages, towns):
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
    ed_ = pd.DataFrame()
    if len(asg) and "silver.graph_edges" in D.tables and "silver.graph_nodes" in D.tables:
        ed_ = D._q("SELECT e.node_a, e.node_b FROM silver.graph_edges e JOIN silver.graph_nodes n ON e.node_a = n.node_id "
                   "WHERE CAST(n.district_code AS VARCHAR) IN (?, ?) "
                   "AND e.kind NOT IN ('CITY', 'CITY_EXT')", (str(code_int), dc))   # city links are not real borders
        ed_ = ed_.astype(str)
    adults = {}                                    # block -> (mandal, estimated 18+): how a split mandal's votes are shared
    if len(asg) and "silver.graph_nodes" in D.tables:
        an_ = D._q("SELECT node_id, mandal_2011_code, population_18plus_2011_est AS a FROM silver.graph_nodes "
                   "WHERE CAST(district_code AS VARCHAR) IN (?, ?)", (str(code_int), dc))
        adults = {str(n_): (str(m_).split(".")[0].zfill(5), float(a_ or 0))
                  for n_, m_, a_ in zip(an_["node_id"], an_["mandal_2011_code"], an_["a"].fillna(0))}
    mad: dict = {}
    for m_, a_ in adults.values():
        mad[m_] = mad.get(m_, 0.0) + a_
    row = dist_[dist_["district_code"] == dc].iloc[0]
    dideal = float(row.population) / max(int(row.seats), 1)
    limit = dideal if basis == "district" else ideal          # what the +/-tolerance is measured against
    for r in ds.sort_values("option").itertuples():
        seats = json.loads(r.seats)
        for s_ in seats:
            s_["dev"] = _f(s_["pop"] / limit - 1)
            s_["devs"] = _f(s_["pop"] / ideal - 1)
        vseat, adj, tseat = {}, set(), {}
        em = getattr(r, "example_map", None)
        if len(asg) and em is not None and not pd.isna(em):
            a_ = asg[asg["map_no"] == int(em)]
            ac_ix = {s_.get("ac"): i for i, s_ in enumerate(seats)}
            node_ix = {}
            for node, seat in zip(a_["node_id"].astype(str), a_["seat"].astype(int)):
                ix = ac_ix.get(f"{dc}-{seat:02d}")
                if ix is not None:
                    node_ix[node] = ix
                    if node in villages:
                        vseat[node] = ix
                    if node in wards:              # a town's wards: which seats share the town, by people
                        t_, w_ = wards[node]
                        tseat.setdefault(t_, {})[ix] = tseat.get(t_, {}).get(ix, 0) + w_
            part_: dict = {}
            for node, ix in node_ix.items():
                m_, a__ = adults.get(node, (None, 0.0))
                part_[(ix, m_)] = part_.get((ix, m_), 0.0) + a__
            for ix, s_ in enumerate(seats):        # share of each split mandal that lies in the seat ("*" = part of)
                s_["sh"] = {c_[:-1]: _f(part_.get((ix, c_[:-1]), 0.0) / mad[c_[:-1]], 4)
                            for c_ in str(s_["codes"]).split(";") if c_.endswith("*") and mad.get(c_[:-1])}
            for na, nb_ in zip(ed_.get("node_a", []), ed_.get("node_b", [])):   # seats whose blocks touch
                i_, j_ = node_ix.get(na), node_ix.get(nb_)
                if i_ is not None and j_ is not None and i_ != j_:
                    adj.add((min(i_, j_), max(i_, j_)))
        sets.append({"o": int(r.option), "seats": seats, "p": _f(r.p_sop), "pr": _f(r.p), "maps": int(r.maps),
                     "n": int(r.n_sets), "v": vseat, "adj": [list(p) for p in sorted(adj)],
                     "t": {t_: sorted(([i_, w_] for i_, w_ in x.items()), key=lambda q: -q[1]) for t_, x in tseat.items()}})
    madj = []                                      # mandals that touch (for colouring touching seats differently)
    if "silver.graph_edges" in D.tables and "silver.graph_nodes" in D.tables:
        e_ = D._q("SELECT DISTINCT CAST(na.mandal_2011_code AS VARCHAR) AS a, CAST(nb.mandal_2011_code AS VARCHAR) AS b "
                  "FROM silver.graph_edges e JOIN silver.graph_nodes na ON e.node_a = na.node_id "
                  "JOIN silver.graph_nodes nb ON e.node_b = nb.node_id "
                  "WHERE CAST(na.district_code AS VARCHAR) IN (?, ?) AND na.mandal_2011_code <> nb.mandal_2011_code",
                  (str(code_int), dc))
        madj = sorted({tuple(sorted((a.split(".")[0].zfill(5), b.split(".")[0].zfill(5))))
                       for a, b in zip(e_["a"], e_["b"])
                       if a.split(".")[0].zfill(5) in here and b.split(".")[0].zfill(5) in here})
    dist = {"c": dc, "n": SHORT.get(row.district_name, row.district_name), "full": row.district_name,
            "seats": int(row.seats), "pop": int(row.population), "mandals": int(row.mandals),
            "maps": int(row.maps) if "maps" in dist_ else 0}
    cmb = combos_for(D, scenario, dc)
    return {"W": W, "H": H, "mandals": mandals, "villages": villages, "towns": towns, "sets": sets, "dist": dist, "ideal": int(ideal),
            "madj": [list(p) for p in madj], "cmb": cmb,
            "dideal": int(round(dideal)), "basis": basis}


def combos_for(D, scenario: str, dc: str) -> dict:
    """Seat combinations of one district (combos stage), compact for the page: each combination's frequency and
    people, each mandal's combinations (most frequent first), estimated Assembly votes per combination, the present
    constituencies it overlaps and their actual results (silver.results_totals). Display only; {} if not run."""
    if not D.has("mandal_combos"):
        return {}
    mc = D.rows("mandal_combos", scenario, district_code=dc)
    if mc.empty:
        return {}
    c_info, m_list = {}, {}
    for r in mc.itertuples(index=False):
        c_info.setdefault(r.codes, {"p": _f(r.p, 4), "ps": _f(r.p_sop, 4), "n": int(r.n_sets), "maps": int(r.maps),
                                    "pop": _f(r.population, 0), "lo": _f(r.pop_min, 0), "hi": _f(r.pop_max, 0)})
        m_list.setdefault(str(r.mandal_code).zfill(5), []).append(r.codes)
    votes: dict = {}
    if D.has("combo_votes"):
        cv = D.rows("combo_votes", scenario, district_code=dc, election="Assembly")
        for r in cv.itertuples(index=False):
            v = votes.setdefault(r.codes, {}).setdefault(str(int(r.year)), {"m": _f(r.margin, 4), "s": []})
            v["s"].append([r.party, _f(r.share, 4), _f(r.share_p05, 4), _f(r.share_p95, 4),
                           None if pd.isna(r.rank) else int(r.rank)])
    over, acs = {}, {}
    if D.has("combo_ac_overlap"):
        ov = D.rows("combo_ac_overlap", scenario, district_code=dc)
        for r in ov.itertuples(index=False):
            over.setdefault(r.codes, []).append([int(r.ac_2008_no), _f(r.share, 3)])
        nos = sorted({int(x) for x in ov["ac_2008_no"] if int(x) > 0})
        if nos and "silver.results_totals" in D.tables:
            ph = ",".join("?" * len(nos))
            rt = D._q(f"SELECT * FROM silver.results_totals WHERE election = 'Assembly' AND ac_no IN ({ph})", tuple(nos))
            # OTHER_PARTIES (every other candidate together) is kept so a seat won by an independent or a small
            # party does not show a listed party as the winner (e.g. Chirala 2014)
            parties = [c for c in ("YSRCP", "TDP", "JSP", "BJP", "INC", "OTHER_PARTIES") if c in rt.columns]
            for r in rt.itertuples(index=False):
                vv = float(r.valid_votes or 0)
                if vv <= 0:
                    continue
                sh = {p: round(float(getattr(r, p) or 0) / vv, 4) for p in parties if (getattr(r, p) or 0) > 0}
                order = sorted(((k, v) for k, v in sh.items() if k != "OTHER_PARTIES"), key=lambda kv: -kv[1])
                oth = sh.get("OTHER_PARTIES", 0.0)
                if order and oth > order[0][1]:          # others (lumped) above every listed party: not a listed win
                    order = [("OTHER_PARTIES", oth), order[0]]
                a_ = acs.setdefault(str(int(r.ac_no)), {"n": str(r.constituency).split(" ", 1)[-1]
                                                        if str(r.constituency)[:1].isdigit() else str(r.constituency), "r": {}})
                a_["r"][str(int(r.year))] = {"v": int(vv), "s": sh, "w": order[0][0] if order else None,
                                             "m": round(order[0][1] - (order[1][1] if len(order) > 1 else 0), 4) if order else None}
    return {"c": c_info, "m": m_list, "v": votes, "o": over, "a": acs}


def past_results(D, cfg, scenario: str, dc: str) -> dict:
    """Per party and mandal: majority class in the Assembly elections (3 = majority in all three, 2, 1, 0 = none;
    missing = too few elections with usable data), the same rule as the Map page's Majorities view. Display only."""
    if not D.has("mandal_record"):
        return {}
    dash = cfg.raw.get("dashboard", {})
    rec = D.rows("mandal_record", scenario, district_code=dc, election="Assembly")
    if rec.empty or not {"party", "majorities", "years", "mandal_code"} <= set(rec.columns):
        return {}
    min_years = int(dash.get("min_years_for_pattern", 2))
    blocs = set((cfg.raw.get("vote_quality", {}) or {}).get("show_blocs", {}) or {})
    out: dict = {}
    years, shares = mandal_vote_shares(rec)     # mandal -> party -> [share per year] (None = not on the ballot / no data)
    for r in rec.itertuples(index=False):
        k = majority_class(r.majorities, r.years, r.party in blocs, min_years)
        if k is not None:
            out.setdefault(r.party, {})[str(r.mandal_code).split(".")[0].zfill(5)] = [k, int(r.majorities), int(r.years)]
    parties = sorted(out, key=lambda p: (p in ("NDA", "OTHER_PARTIES"), p == "OTHER_PARTIES", p))
    pal = {int(k): v for k, v in dash.get("majority_palette", {3: "#1f5fbf", 2: "#f28c28", 1: "#f2c94c",
                                                              0: "#d63a3a"}).items()}
    labels = dash.get("party_labels", {})
    est = []                            # years with no booth results: the mandal shows its constituency's total
    if "silver.results_booths" in D.tables:
        have = set(D._q("SELECT DISTINCT year FROM silver.results_booths WHERE election = 'Assembly'")["year"].astype(int))
        est = [y for y in years if y not in have]
    count: dict = {}                     # mandal -> party -> [votes per year], for the seat table
    thin: dict = {}                      # mandal -> years where most votes are an estimate
    if "silver.mandal_votes" in D.tables:
        mv = D._q("SELECT * FROM silver.mandal_votes WHERE election = 'Assembly'")
        low = float(dash.get("located_threshold", 0.5))
        for r in mv.to_dict("records"):
            c, y = str(r["mandal_code"]).split(".")[0].zfill(5), int(r["year"])
            if y not in years:
                continue
            for p in ("YSRCP", "TDP", "JSP", "BJP"):
                v = r.get(p)
                count.setdefault(c, {}).setdefault(p, [None] * len(years))[years.index(y)] = None if v is None or v != v else round(v)
            if not (r.get("share_placed_by_name") or 0) >= low:
                thin.setdefault(c, []).append(y)
        mine = set(D.table("mandal_seats", scenario).query("district_code == @dc")["mandal_code"].astype(str))
        count, thin = {c: v for c, v in count.items() if c in mine}, {c: v for c, v in thin.items() if c in mine}
    ally = [y for y, together in (cfg.raw.get("alliance_contested_together", {}) or {}).items() if together]
    return {"count": count, "thin": thin, "ally": [int(y) for y in ally], "parties": parties, "names": {p: labels.get(p, p) for p in parties}, "k": out, "years": years, "est": est,
            "shares": shares, "order": [p for p in ("YSRCP", "TDP", "JSP", "BJP", "INC", "NDA", "OTHER_PARTIES")],
            "default": dash.get("default_party", parties[0] if parties else None), "pal": pal,
            "nodata": dash.get("no_data_colour", "#d0d5dd"), "blocs": sorted(blocs)}


def render(D, cfg, scenario: str, dc: str) -> None:
    """Whole-district divisions (F19) for one district, as the 'Divisions' tab of the Districts page."""
    if not D.has("district_sets") or "silver.map_mandals" not in D.tables:
        theme.alert("This view needs the latest mandals step (it writes whole-district sets) and map shapes.", "warning")
        st.code(f"delim --map-shapes\ndelim --stage mandals --scenario {scenario}", language="bash")
        return
    short = tuple(sorted(cfg.raw.get("dashboard", {}).get("short_names", {}).items()))
    runs_ = "|".join(sorted(str(getattr(v, "run_id", v)) for v in D.latest(scenario).values()))
    basis = scenario_basis(cfg, scenario)
    data = build(D, scenario, f"{runs_}|{cfg.version}", dc, basis, short)
    four = cfg.raw.get("dashboard", {}).get("four_colours") or []
    ui = {"quick": bool(D.maps_from_quick_run(scenario)), "basis": basis, "pal": SEAT_PALETTE, "res": RES_SCALE, "compact": True,
          "look": "after" if len(four) >= 4 else "before", "four": four,     # requirement #3: four colours
          "tol": float(cfg.rules["tolerance"].value) if "tolerance" in cfg.rules else 0.10,
          "share": float(cfg.rules["set_member_share"].value) if "set_member_share" in cfg.rules else 0.10}
    ui["votes"] = past_results(D, cfg, scenario, dc)
    if page_of(cfg, scenario):                       # a page-only scenario (Districts · today's towns): say so in the view
        ui["tag"] = "Today's towns · corrected map data"
    template = (Path(__file__).resolve().parent.parent / "district_sets.html").read_text(encoding="utf-8")
    safe = lambda o: json.dumps(o, separators=(",", ":")).replace("<", "\\u003c")  # noqa: E731
    html_frame(template.replace("__DATA__", safe(data)).replace("__UI__", safe(ui)), 2000)
