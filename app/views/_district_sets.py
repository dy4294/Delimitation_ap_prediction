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


def _link_variants(sets: list, ur: dict) -> None:
    """Mandal sets <- urban / rural sets (a refinement: each urban / rural set lies inside one mandal set).
    Adds to every mandal set "urv": its urban / rural variants (o, p, maps, ur per seat of the mandal set) and to its
    seats "ur": the urban / rural people of the split mandals, averaged over the variants by weight. Adds to `ur`
    "sum": share of the maps on which each split mandal's urban / rural part reaches 1, 2, ... seats."""
    key = lambda seats: "|".join(sorted(str(x["codes"]) for x in seats))          # noqa: E731
    kids: dict = {}
    for u in ur["sets"]:
        kids.setdefault(key(u["seats"]), []).append(u)
    summ: dict = {}
    for s_ in sets:
        vs = []
        for u in kids.get(key(s_["seats"]), []):
            free = list(range(len(s_["seats"])))
            pos = []
            for us in u["seats"]:                       # parent seat with the same mandal list (first free one)
                j = next((j for j in free if s_["seats"][j]["codes"] == us["codes"]), None)
                if j is not None:
                    free.remove(j)
                pos.append(j)
            row = [None] * len(s_["seats"])
            for j, us in zip(pos, u["seats"]):
                if j is not None and us.get("ur"):
                    row[j] = us["ur"]
            vs.append({"o": u["o"], "p": u["p"], "maps": u["maps"], "ur": row})
            for m in ur["split"]:
                nu = sum(1 for x in row if x and x.get(m, [0, 0])[0] > 0)
                nr = sum(1 for x in row if x and x.get(m, [0, 0])[1] > 0)
                d = summ.setdefault(m, {"u": {}, "r": {}})
                d["u"][nu] = d["u"].get(nu, 0) + (u["p"] or 0)
                d["r"][nr] = d["r"].get(nr, 0) + (u["p"] or 0)
        vs.sort(key=lambda v: -(v["p"] or 0))
        if vs:
            s_["urv"] = vs
            tot = sum(v["p"] or 0 for v in vs) or 1.0
            for j, seat in enumerate(s_["seats"]):
                acc: dict = {}
                for v in vs:
                    for m, (u_, r_) in (v["ur"][j] or {}).items():
                        a = acc.setdefault(m, [0.0, 0.0])
                        a[0] += (v["p"] or 0) * u_
                        a[1] += (v["p"] or 0) * r_
                if acc:
                    seat["ur"] = {m: [round(a[0] / tot), round(a[1] / tot)] for m, a in acc.items()}
    ur["sum"] = {m: {k: {str(n): round(w, 4) for n, w in sorted(d[k].items())} for k in ("u", "r")}
                 for m, d in summ.items()}


def _link_pieces(sets: list, ur: dict, urv: pd.DataFrame) -> None:
    """Mandal sets <- placements of each split mandal's urban (U) and rural (R) parts (table district_sets_urv,
    urban_sets.piece_variants): one mandal at a time, so they do not multiply. Adds to every mandal set "urv":
    {mandal: [{p, maps, ur: per seat [u, r] or None}]}, to its seats "ur": {mandal: [u, r]} (weighted average) and
    to `ur` "sum": {mandal: {u: {seats: share}, r: {...}}}."""
    by_key = {}
    for r in urv.itertuples(index=False):
        if r.key:
            by_key.setdefault(r.key, {})[str(r.mandal_code)] = (json.loads(r.variants), json.loads(r.seat_ur))
        elif r.sum and str(r.mandal_code) in ur["split"]:
            ur.setdefault("sum", {})[str(r.mandal_code)] = json.loads(r.sum)
    tot: dict = {}                      # U / R totals as the maps count them (map units), so seats add up to them
    for got in by_key.values():
        for m, (_, su) in got.items():
            if m in ur["split"] and m not in tot:
                tot[m] = [sum(x[0] for x in su if x), sum(x[1] for x in su if x)]
    for m, (u_, r_) in tot.items():
        ur["split"][m]["u"], ur["split"][m]["r"] = int(u_), int(r_)
    for s_ in sets:
        got = by_key.get("|".join(x["codes"] for x in s_["seats"]))
        if not got:
            continue
        s_["urv"] = {}
        for m, (vl, su) in got.items():
            if m not in ur["split"]:
                continue
            s_["urv"][m] = vl
            for seat, x in zip(s_["seats"], su):
                if x:
                    seat.setdefault("ur", {})[m] = x


def _variants_by_mandal(sets: list, ur: dict) -> None:
    """Older runs (no district_sets_urv): regroup the combined variants of _link_variants per mandal."""
    for s_ in sets:
        vs = s_.get("urv")
        if not isinstance(vs, list):
            continue
        per: dict = {}
        for m in ur["split"]:
            acc: dict = {}
            for v in vs:
                row = [(x or {}).get(m) for x in v["ur"]]
                k = (tuple(i for i, x in enumerate(row) if x and x[0] > 0), tuple(i for i, x in enumerate(row) if x and x[1] > 0))
                a = acc.setdefault(k, {"p": 0.0, "maps": 0, "ur": row})
                a["p"] += v["p"] or 0
                a["maps"] += v["maps"]
            if acc:
                per[m] = sorted(acc.values(), key=lambda a: -a["p"])
        s_["urv"] = per


DEEP_OFFSET = 10_000_000                 # deep-run map numbers, kept apart from the quick run's


def _deep_block(D, scenario: str, dc: str, make_sets, asg_add) -> dict:
    """The full (deep) run of this district, when there is one (`scripts/deep_district.sh`; stages deep,
    deep_report): its 20 most likely sets as cards, with how many of the chains found each set, the spread of its
    share across chains, its near-duplicate family, whether the quick run saw it, past results, and coverage."""
    if not (D.has("deep_sets") and D.has("deep_coverage")):
        return {}
    dsx = D.table("deep_sets", scenario)
    dsx = dsx[dsx["district_code"] == dc] if len(dsx) else dsx
    cv = D.table("deep_coverage", scenario)
    cv = cv[cv["district_code"] == dc] if len(cv) else cv
    if not len(dsx) or not len(cv):
        return {}
    top = dsx.nsmallest(20, "option").copy()          # 20 = store.DEEP_EXAMPLE_SETS: the export keeps these maps
    if D.has("deep_assignment"):
        ems = sorted({int(x) for x in top["example_map"].dropna()})
        ph = ",".join("?" * len(ems))
        more = D._q(f"SELECT CAST(node_id AS VARCHAR) AS node_id, seat, map_no + {DEEP_OFFSET} AS map_no "
                    f"FROM gold.deep_assignment WHERE CAST(district_code AS VARCHAR) = ? AND scenario_id = ? "
                    f"AND map_no IN ({ph})", (dc, scenario, *ems))
        asg_add(more)
    top["example_map"] = top["example_map"] + DEEP_OFFSET
    sets = make_sets(top)
    by = {int(r.option): r for r in top.itertuples(index=False)}
    sv = D.table("deep_set_votes", scenario) if D.has("deep_set_votes") else pd.DataFrame()
    sv = sv[sv["district_code"] == dc] if len(sv) else sv
    yv = {int(r.option): r for r in sv.itertuples(index=False)} if len(sv) else {}
    best = float(sv["a_total"].max()) if len(sv) else 0.0
    for s_ in sets:
        r = by[s_["o"]]
        g_ = lambda k_: _f(getattr(r, k_), 4) if hasattr(r, k_) and pd.notna(getattr(r, k_)) else None  # noqa: E731
        s_["dp"] = {"fam": int(r.family), "famp": _f(r.family_p_sop, 3), "fams": int(r.family_size),
                    "ch": int(r.chains_seen), "lo": _f(r.chain_share_min, 4), "hi": _f(r.chain_share_max, 4),
                    "plo": g_("p_lo"), "phi": g_("p_hi"), "top": g_("top_share"),
                    "flo": g_("family_p_lo"), "fhi": g_("family_p_hi"),
                    "quick": (bool(r.in_quick_run) if "in_quick_run" in top.columns and pd.notna(r.in_quick_run)
                              else None)}
        v = yv.get(s_["o"])
        if v is not None:
            s_["y"] = {"r": int(v.rank_a), "n": len(sv), "tie": int(v.tie_band), "tiep": _f(v.tie_band_p_sop),
                       "best": bool(abs(float(v.a_total) - best) < 1e-6),
                       "a": [_f(getattr(v, f"a_{y}"), 2) for y in (2014, 2019, 2024)],
                       "b": [_f(getattr(v, f"b_{y}"), 2) for y in (2014, 2019, 2024)],
                       "rg": [[int(getattr(v, f"a_{y}_min")), int(getattr(v, f"a_{y}_max"))] for y in (2014, 2019, 2024)],
                       "close": [_f(getattr(v, f"close_{y}"), 1) for y in (2014, 2019, 2024)],
                       "safe": _f(v.a_safe, 1), "back": _f(v.a_won_prev_lost_last, 1), "split": int(v.split_mandals)}
    c = cv.iloc[0]
    rh = json.loads(c["rhat"]) if isinstance(c.get("rhat"), str) else {}
    return {"sets": sets, "cov": {"maps": int(c["maps"]), "sets": int(c["sets"]), "f1": int(c["f1"]),
                                  "cov": _f(c["coverage"], 3), "chao1": int(round(float(c["chao1"]))),
                                  "chains": int(c["chains"]), "tv": _f(c["tv_max"], 3), "tvm": _f(c["tv_mean"], 3),
                                  "common": int(c["sets_in_every_chain"]), "need": _f(c["maps_needed_for_95"], 0),
                                  "fams": int(c["families"]), "quick": _f(c["quick_run_sets_cover_p_sop"], 3),
                                  "rhat": {k: _f(v, 3) for k, v in rh.items()}, "rmax": _f(c["rhat_max"], 3),
                                  "edge": _f(c["seats_within_1pt_of_limit"], 3), "dvs": _f(c["district_avg_vs_state"], 3),
                                  "shownp": _f(top["p_sop"].sum(), 3),
                                  **{k_: (_f(c[col], 3) if col in c and pd.notna(c[col]) else None) for k_, col in (
                                      ("covr", "coverage_runs"), ("fcov", "family_coverage"),
                                      ("fcovr", "family_coverage_runs"), ("tvn", "tv_null"),
                                      ("ftv", "family_tv_max"), ("ftvn", "family_tv_null"),
                                      ("rfam", "rhat_family_max"), ("rstat", "rhat_stats_max"),
                                      ("needr", "needed_runs_for_95"), ("fneedr", "family_needed_runs_for_95"),
                                      ("chao1r", "chao1_runs"))},
                                  "qrun": (str(c["quick_run"]) if "quick_run" in c and pd.notna(c["quick_run"]) else None)}}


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

    ur_ds = D.table("district_sets_ur", scenario) if D.has("district_sets_ur") else pd.DataFrame()
    ur_ds = ur_ds[ur_ds["district_code"] == dc] if len(ur_ds) else ur_ds
    sv_ = D.table("district_sets_votes", scenario) if D.has("district_sets_votes") else pd.DataFrame()
    sv_ = sv_[sv_["district_code"] == dc] if len(sv_) else sv_
    y_top = sv_.sort_values("rank_a").head(20) if len(sv_) else sv_          # YSRCP view: the 20 best sets for YSRCP
    sets = []
    maps_needed = sorted({int(x) for x in pd.concat([ds.get("example_map", pd.Series(dtype=int)),
                                                     ur_ds.get("example_map", pd.Series(dtype=int)),
                                                     y_top.get("example_map", pd.Series(dtype=int))]).dropna()})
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
    def asg_add(more: pd.DataFrame) -> None:      # example maps of another run family (deep) for one_set
        nonlocal asg
        asg = pd.concat([asg, more], ignore_index=True)

    def make_sets(frame: pd.DataFrame) -> list:
        out_ = []
        for r in frame.sort_values("option").itertuples():
            out_.append(one_set(r))
        return out_

    def one_set(r) -> dict:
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
        return {"o": int(r.option), "seats": seats, "p": _f(r.p_sop), "pr": _f(r.p), "maps": int(r.maps),
                "n": int(r.n_sets), "v": vseat, "adj": [list(p) for p in sorted(adj)],
                "t": {t_: sorted(([i_, w_] for i_, w_ in x.items()), key=lambda q: -q[1]) for t_, x in tseat.items()}}
    sets = make_sets(ds)
    ysets = []
    if len(sv_):                         # past results per set (stage set_votes): on every set card, and the YSRCP view
        yv = {int(r.option): r for r in sv_.itertuples(index=False)}
        best = float(sv_["a_total"].max())

        def yblock(r) -> dict:
            return {"r": int(r.rank_a), "n": len(sv_), "tie": int(r.tie_band), "tiep": _f(r.tie_band_p_sop),
                    "best": bool(abs(float(r.a_total) - best) < 1e-6),
                    "a": [_f(getattr(r, f"a_{y}"), 2) for y in (2014, 2019, 2024)],
                    "b": [_f(getattr(r, f"b_{y}"), 2) for y in (2014, 2019, 2024)],
                    "rg": [[int(getattr(r, f"a_{y}_min")), int(getattr(r, f"a_{y}_max"))] for y in (2014, 2019, 2024)],
                    "close": [_f(getattr(r, f"close_{y}"), 1) for y in (2014, 2019, 2024)],
                    "safe": _f(r.a_safe, 1), "back": _f(r.a_won_prev_lost_last, 1), "split": int(r.split_mandals)}

        def add_votes(lst: list) -> None:
            for s_ in lst:
                r = yv.get(s_["o"])
                if r is None:
                    continue
                s_["y"] = yblock(r)
                for seat, vs in zip(s_["seats"], json.loads(r.seats)):
                    if seat["codes"] == vs["codes"]:
                        seat["yw"] = vs.get("yw")
        add_votes(sets)
        ysets = make_sets(y_top)
        ysets.sort(key=lambda x: yv[x["o"]].rank_a)
        add_votes(ysets)
    deep = _deep_block(D, scenario, dc, make_sets, lambda more: asg_add(more))
    ur = None
    if len(ur_ds):                      # TEST: urban / rural sets (urban_sets.py) for the mandals in urban_rural_split_mandals
        split = [c for c in str(ur_ds["split_mandals"].iloc[0]).split(";") if c in here]
        basis_ur = str(ur_ds["urban_basis"].iloc[0])
        uv, ut, parts_ = [], [], {}
        if split and "silver.census2011_village_pca" in D.tables:
            ph = ",".join("?" * len(split))
            join_now = "silver.urban_now_unit" in D.tables and basis_ur == "today"
            q = ("SELECT CAST(v.census_code AS VARCHAR) AS cc, v.rural_urban, v.unit_type, v.total_population AS pop, "
                 "LPAD(CAST(v.mandal_2011_code AS VARCHAR), 5, '0') AS m"
                 + (", u.urban_now" if join_now else "") + " FROM silver.census2011_village_pca v"
                 + (" LEFT JOIN silver.urban_now_unit u USING (unit_id)" if join_now else "")
                 + f" WHERE LPAD(CAST(v.mandal_2011_code AS VARCHAR), 5, '0') IN ({ph})")
            uu = D._q(q, tuple(split))
            uu["cc"] = uu["cc"].str.split(".").str[0]
            uu["urb"] = uu["urban_now"].fillna(False).astype(bool) if join_now else uu["rural_urban"].eq("Urban")
            for x in uu.itertuples():
                if x.urb:
                    uv.append(f"C{x.cc}")        # village or census town drawn as its own outline
                    if x.unit_type == "Town":
                        ut.append(x.cc)              # statutory town outline
                pp = parts_.setdefault(x.m, [0, 0])
                pp[0 if x.urb else 1] += int(x.pop or 0)
        for vid, v_ in villages.items():         # outgrowth outlines ("(Og)", no people of their own: the town's ward
            if v_.get("m") in split and "(og)" in str(v_.get("n", "")).lower():   # blocks carry them) are urban parts
                uv.append(vid)
        ur = {"sets": make_sets(ur_ds), "basis": basis_ur, "uv": sorted(set(uv) & set(villages)),
              "ut": sorted(set(ut) & set(towns)),
              "split": {m: {"n": mname.get(m, m), "u": parts_.get(m, [0, 0])[0], "r": parts_.get(m, [0, 0])[1]}
                        for m in split}}
        urv = D.table("district_sets_urv", scenario) if D.has("district_sets_urv") else pd.DataFrame()
        urv = urv[urv["district_code"] == dc] if len(urv) else urv
        if len(urv):
            _link_pieces(sets, ur, urv)
            _link_pieces(ysets, ur, urv)          # YSRCP view: the same placements where the set is a stored one
        else:
            _link_variants(sets, ur)
            _variants_by_mandal(sets, ur)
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
    cov = {}                            # how well the maps cover the district's sets (stage set_votes; red team 2026-12-19)
    if D.has("district_sets_coverage"):
        cv = D.table("district_sets_coverage", scenario)
        cv = cv[cv["district_code"] == dc] if len(cv) else cv
        if len(cv):
            r = cv.iloc[0]
            cov = {"maps": int(r["maps"]), "sets": int(r["sets"]), "f1": int(r["f1"]), "cov": _f(r["coverage"], 3),
                   "chao1": int(round(float(r["chao1"]))), "chains": int(r["chains"]), "tv": _f(r["tv_max"], 3),
                   "common": int(r["sets_in_every_chain"]), "need": _f(r["maps_needed_for_95"], 0),
                   "shownp": _f(r["stored_sets_p_sop"], 3)}
    return {"W": W, "H": H, "geo": {"lo0": lo0, "la1": la1, "kx": kx, "k": k}, "mandals": mandals, "villages": villages, "towns": towns, "sets": sets, "ysets": ysets,
            "cov": cov, "deep": deep,
            "dist": dist, "ideal": int(ideal),
            "madj": [list(p) for p in madj], "cmb": cmb, "ur": ur,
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
