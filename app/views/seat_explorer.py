"""Seat explorer: pick a Lok Sabha or an Assembly seat and see what it could be made of.

- Lok Sabha seat: every mandal that can fall in it across the simulated maps (with chances), its Assembly seats, and the
  other Assembly seats that can join it.
- Assembly seat: every possible SET of mandals, side by side as small maps coloured by a party's past results, and for
  the chosen set each mandal's people and vote share in 2014 / 2019 / 2024.

One self-contained interactive view (app/explorer.html, an HTML component) so hovering, clicking and zooming never
re-run the page. Reads batch outputs only (stages pc_grouping, reservation, mandals; `delim --map-shapes`). Displays
only: it describes possible maps and recommends none.
"""
from __future__ import annotations

import json
import math
from collections import Counter
from pathlib import Path

import pandas as pd
import streamlit as st


import theme  # noqa: E402
from common import config, data_or_stop, html_frame, page_header, scenario_basis, scenario_conf, scenario_sidebar  # noqa: E402
from delimitation.dashboard import (party_label, pc_place_names, reserved_odds, seat_colour_graph,  # noqa: E402
                                    seat_labels, seat_place_names, RES_SCALE)

theme.inject()
cfg = config()
D = data_or_stop()
scenario = scenario_sidebar(D, cfg)
D = D.for_geo(scenario_conf(cfg, scenario).get("geo"))   # a scenario on another geography version (alt_13d: old districts)
dash = cfg.raw.get("dashboard", {})
SHORT = dash.get("short_names", {})
PLAB = dash.get("party_labels", {})

page_header(D, scenario, cfg, "Seat explorer", compact=True)

seats = D.table("predicted_seats", scenario)
dist = D.districts(scenario)
need = [seats.empty, dist.empty, "silver.map_mandals" not in D.tables, not D.has("predicted_mandals"),
        "pc_no" not in seats]
if any(need):
    theme.alert("This page needs the Lok Sabha grouping, the reservation and the mandals steps, plus map shapes.",
                "warning")
    st.code(f"delim --stage pc_grouping --scenario {scenario}\ndelim --stage reservation --scenario {scenario}\n"
            f"delim --map-shapes\ndelim --stage mandals --scenario {scenario}", language="bash")
    st.stop()


def _short(n) -> str:
    n = str(n)
    return SHORT.get(n, n)


def _f(x, nd=4):
    """JSON-safe number (None when missing)."""
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) else round(x, nd)


@st.cache_data(show_spinner="Preparing the seat explorer…", max_entries=4)
def build(scenario: str, token: str) -> dict:  # noqa: C901   token: rebuild when the run changes
    seats_ = D.table("predicted_seats", scenario)
    dist_ = D.districts(scenario)
    dname = dict(zip(dist_["district_code"], dist_["district_name"]))
    dshort = {k: _short(v) for k, v in dname.items()}
    map_no = int(seats_["map_no"].iloc[0]) if "map_no" in seats_ else None
    n_maps = int(dist_["maps"].max()) if "maps" in dist_ else 0
    labels = seat_labels(seats_, dshort)
    total_pop = float(seats_["population"].sum())
    n_pc = int(seats_["pc_no"].nunique())
    ideal_pc, ideal_ac = total_pop / n_pc, total_pop / len(seats_)

    mand = D.table("mandal_seats", scenario)
    mname = {c: str(n).split(" H/O")[0].split(" H/o")[0].title() for c, n in zip(mand["mandal_code"], mand["mandal_name"])}
    mpop = dict(zip(mand["mandal_code"], mand["population"]))
    mdist = dict(zip(mand["mandal_code"], mand["district_code"]))
    pm = D.table("predicted_mandals", scenario).set_index("mandal_code")
    pc_of = dict(zip(seats_["ac_id"], seats_["pc_no"].astype(int)))
    nodes = D.silver_rows("graph_nodes")
    nseat = D.table("predicted_node_seat", scenario) if D.has("predicted_node_seat") else pd.DataFrame()
    place = {}
    if len(nodes) and len(nseat) and {"x", "y"} <= set(nodes.columns) and "anchor" in seats_:
        place = seat_place_names(seats_, nodes, nseat, mname)
    pc_2008 = D.silver_rows("pc_2008") if "silver.pc_2008" in D.tables else pd.DataFrame()
    if len(nodes) and len(nseat) and len(pc_2008) and {"pc_2008_source_no", "ac_2008_no"} <= set(nodes.columns):
        pc_new = pc_place_names(pc_of, nodes, nseat, pc_2008, D.ac_names())
    else:
        pc_new = {}
    if place:                                     # same place name in two districts (e.g. Atmakur): add the district
        cnt_ = Counter(place.values())
        place = {k: (f"{v} ({dshort.get(k.rsplit('-', 1)[0], '')})" if cnt_[v] > 1 else v) for k, v in place.items()}
    # villages of each split mandal that lie in each seat on the shown map (as the Delimitation Order lists them)
    vname = {}
    if "silver.map_villages" in D.tables:
        mv_ = D.silver_rows("map_villages")
        if "name" in mv_:
            vname = dict(zip(mv_["node_id"], mv_["name"]))
    split_v: dict = {}
    if len(nodes) and len(nseat):
        nn = nodes[["node_id", "mandal_2011_code", "kind", "total_population"]].merge(nseat[["node_id", "predicted_seat"]],
                                                                                     on="node_id")
        nn = nn[nn["total_population"] > 0]
        for (mc, seat_id), g in nn.groupby(["mandal_2011_code", "predicted_seat"]):
            tot = int((nn["mandal_2011_code"] == mc).sum())
            if len(g) < tot:
                names_ = sorted(str(vname.get(x) or ("ward " + str(x)[-3:] if k == "WARD" else x)).title()
                                for x, k in zip(g["node_id"], g["kind"]))
                split_v.setdefault(seat_id, {})[str(mc).zfill(5)] = [len(g), tot, int(g["total_population"].sum()),
                                                                     names_[:60]]

    # ---- names: Lok Sabha seat = today's constituency giving it most people (unique); Assembly = district + number
    ac_names = D.ac_names()
    ctn = D.table("current_to_new", scenario)
    pc_name: dict = {}
    if len(ctn):
        c = ctn[ctn["ac_2008"].astype(str).str.isdigit()].copy()
        c["pc"] = c["predicted_seat"].map(pc_of)
        top = c.groupby(["pc", "ac_2008"])["population"].sum().reset_index().sort_values("population", ascending=False)
        used: set = set()
        for pc, g in top.groupby("pc", sort=False):
            for a in g["ac_2008"]:
                nm = ac_names.get(int(a), str(a)).replace(" (City)", "").split(" (")[0]
                if nm not in used:
                    pc_name[int(pc)] = nm
                    used.add(nm)
                    break

    if pc_new:
        pc_name = {pc: pc_new.get(pc) or pc_name.get(pc) for pc in set(pc_of.values())}

    # ---- projection lon/lat -> SVG units (1000 wide)
    shapes = D.silver_rows("map_mandals")
    shapes["mandal_code"] = shapes["mandal_2011_code"].astype(str).str.zfill(5)
    shapes["poly"] = shapes["ring"].map(json.loads)
    lons = [p[0] for r in shapes["poly"] for p in r]
    lats = [p[1] for r in shapes["poly"] for p in r]
    lo0, lo1, la0, la1 = min(lons), max(lons), min(lats), max(lats)
    kx = math.cos(math.radians((la0 + la1) / 2))
    W = 1000.0
    s = W / ((lo1 - lo0) * kx)
    H = round((la1 - la0) * s, 1)

    def path(pts, close=True):
        out, last, bb = [], None, [1e9, 1e9, -1e9, -1e9]
        for lon, lat in pts:
            q = (round((lon - lo0) * kx * s, 1), round((la1 - lat) * s, 1))
            if q != last:
                out.append(f"{q[0]:g},{q[1]:g}")
                last = q
                bb = [min(bb[0], q[0]), min(bb[1], q[1]), max(bb[2], q[0]), max(bb[3], q[1])]
        if len(out) < 2:
            return "", bb
        return "M" + "L".join(out) + ("Z" if close else ""), bb

    # ---- votes per mandal: party -> election -> code -> [s14,s19,s24, majorities, years, est14,est19,est24, cov..]
    parties, elections = D.vote_options(scenario)
    years = [2014, 2019, 2024]
    loc_t = float(dash.get("located_threshold", 0.5))
    votes: dict = {}
    if D.has("mandal_record"):
        rec = D.table("mandal_record", scenario)
        for (party, el), g in rec.groupby(["party", "election"]):
            e = "A" if el == "Assembly" else "L"
            for r in g.itertuples():
                row = [_f(getattr(r, f"share_{y}", None)) for y in years]
                row += [_f(getattr(r, "majorities", None), 0), _f(getattr(r, "years", None), 0)]
                loc = [_f(getattr(r, f"located_{y}", None)) for y in years]
                row += [1 if (v is not None and v < loc_t) else 0 for v in loc]
                row += [_f(getattr(r, f"coverage_{y}", None), 3) for y in years]
                votes.setdefault(party, {}).setdefault(e, {})[str(r.mandal_code)] = row

    mandals: dict = {}
    for r in shapes.itertuples():
        d, bb = path(r.poly)
        if not d:
            continue
        m = mandals.setdefault(r.mandal_code, {"n": mname.get(r.mandal_code, str(r.mandal_name).title()),
                                               "d": dshort.get(mdist.get(r.mandal_code, ""), ""),
                                               "dc": mdist.get(r.mandal_code, ""),
                                               "pop": int(mpop.get(r.mandal_code, 0) or 0),
                                               "ac": str(pm["predicted_seat"].get(r.mandal_code, "")
                                                         if r.mandal_code in pm.index else ""),
                                               "parts": [], "bb": [1e9, 1e9, -1e9, -1e9], "a": -1})
        m["parts"].append(d)
        area = (bb[2] - bb[0]) * (bb[3] - bb[1])
        if area > m["a"]:
            m["a"], m["cx"], m["cy"] = area, round((bb[0] + bb[2]) / 2, 1), round((bb[1] + bb[3]) / 2, 1)
        m["bb"] = [min(m["bb"][0], bb[0]), min(m["bb"][1], bb[1]), max(m["bb"][2], bb[2]), max(m["bb"][3], bb[3])]
    for code, m in mandals.items():
        m["pc"] = pc_of.get(m["ac"], 0)
        m.pop("a", None)
        if "seats_touched" in pm and code in pm.index:
            m["split"] = int(pm["seats_touched"].get(code, 1) or 1) > 1
            sh = pm["share_in_predicted_seat"].get(code) if "share_in_predicted_seat" in pm else None
            m["share"] = _f(sh, 3)

    # ---- borders from the village-level seat borders
    lines = D.seat_lines(scenario, None)
    acb, pcb, db = [], [], []
    for r in lines.itertuples():
        d, _ = path(json.loads(r.path), close=False)
        if not d:
            continue
        a, b = r.seat_a, r.seat_b or ""
        if not b or pc_of.get(a) != pc_of.get(b):
            pcb.append(d)
        elif a != b:
            acb.append(d)
        if b and r.district_code != r.district_b:
            db.append(d)
    pairs_ac = [(a, b) for a, b in zip(lines["seat_a"], lines["seat_b"]) if b and a != b] if len(lines) else []
    by_pc = seats_.groupby("pc_no")["ac_id"].apply(list)       # seats of one Lok Sabha seat never share a colour
    pairs_ac += [(x, y) for ids in by_pc for i, x in enumerate(ids) for y in ids[i + 1:]]
    pairs_pc = list({(pc_of.get(a), pc_of.get(b)) for a, b in pairs_ac if pc_of.get(a) != pc_of.get(b)})
    pal = ["#8fa8f5", "#6fcdb2", "#f5b26b", "#eb9cc4", "#b2d47e", "#f4d46e", "#bfa8e3", "#8fd1ec", "#eeb48f"]
    hexc = lambda v: "#%02x%02x%02x" % tuple(v)  # noqa: E731
    ac_col = {k: hexc(v) for k, v in seat_colour_graph(list(seats_["ac_id"]), pairs_ac, pal).items()}
    pc_col = {int(k): hexc(v) for k, v in seat_colour_graph([int(x) for x in seats_["pc_no"].unique()],
                                                            pairs_pc, pal).items()}

    # ---- Assembly seats: possible mandals (odds) and possible SETS (combos)
    odds = D.table("seat_mandal_odds", scenario) if D.has("seat_mandal_odds") else pd.DataFrame()
    combos = D.table("seat_combos", scenario) if D.has("seat_combos") else pd.DataFrame()
    sv = D.table("predicted_seat_votes", scenario) if D.has("predicted_seat_votes") else pd.DataFrame()
    acs: dict = {}
    for r in seats_.itertuples():
        cat, k, tot = reserved_odds(r)
        res = cat if cat in ("SC", "ST") else "GEN"
        mt = getattr(r, "maps_total", None)
        kr = int((getattr(r, "maps_sc", 0) or 0) + (getattr(r, "maps_st", 0) or 0)) if _f(mt) else None
        a = getattr(r, "anchor", None)
        acs[r.ac_id] = {"n": place.get(r.ac_id) or labels.get(r.ac_id, r.ac_id).split(" (")[0],
                        "code": labels.get(r.ac_id, r.ac_id).split(" (")[0], "dc": r.district_code,
                        "split": split_v.get(r.ac_id, {}), "pc": int(r.pc_no), "res": res,
                        "k": k, "tot": tot if tot is not None else _f(mt, 0), "kr": kr,
                        "pop": int(r.population), "dev": _f(r.deviation),
                        "sc": _f(getattr(r, "sc_share", None)), "st": _f(getattr(r, "st_share", None)),
                        "around": mname.get(str(a), "") if a else "",
                        "set": str(getattr(r, "shown_set", "") or ""), "sure": _f(getattr(r, "p_grouping_sop", None)),
                        "seen": _f(getattr(r, "maps_with_grouping", None), 0), "col": ac_col.get(r.ac_id, "#cccccc"),
                        "odds": [], "sets": [], "votes": {}}
    if len(odds):
        for r in odds.sort_values("p_sop", ascending=False).itertuples():
            if r.ac_id in acs:
                acs[r.ac_id]["odds"].append([str(r.mandal_code), _f(r.p_sop, 3), _f(r.p_part, 3), int(r.maps)])
    if len(combos):
        for r in combos.sort_values(["ac_id", "option"]).itertuples():
            if r.ac_id in acs:
                ps = {}
                for x in str(getattr(r, "part_shares", "") or "").split(";"):
                    if ":" in x:
                        k_, v_ = x.split(":")
                        ps[k_] = float(v_)
                acs[r.ac_id]["sets"].append({"o": int(r.option), "codes": str(r.mandal_codes), "p": _f(r.p_sop, 3),
                                             "pr": _f(r.p, 3), "maps": int(r.maps),
                                             "pop": _f(getattr(r, "population", None), 0), "ps": ps,
                                             "sc": _f(getattr(r, "p_sc", None), 3), "st": _f(getattr(r, "p_st", None), 3)})
    if len(sv):
        for (aid, party, el), g in sv.groupby(["ac_id", "party", "election"]):
            if aid in acs:
                acs[aid]["votes"].setdefault(party, {})["A" if el == "Assembly" else "L"] = [
                    [int(x.year), _f(x.share), _f(getattr(x, "share_p05", None)), _f(getattr(x, "share_p95", None))]
                    for x in g.sort_values("year").itertuples()]

    # ---- Lok Sabha seats
    pcr = D.table("pc_reservation", scenario) if D.has("pc_reservation") else pd.DataFrame()
    pcr = pcr[pcr["map_no"] == map_no] if len(pcr) and map_no is not None else pd.DataFrame()
    pc_cat = dict(zip(pcr["pc_no"].astype(int), pcr["category"])) if len(pcr) else {}
    pmo = D.table("pc_mandal_odds", scenario) if D.has("pc_mandal_odds") else pd.DataFrame()
    pao = D.table("pc_ac_odds", scenario) if D.has("pc_ac_odds") else pd.DataFrame()
    pcs_all = D.table("pc_summary", scenario) if D.has("pc_summary") else pd.DataFrame()
    combo_maps, two_counts = {}, []
    if len(pcs_all) and "district_codes" in pcs_all:
        per_map = pcs_all.groupby("map_no")["district_codes"].apply(set)
        cnt = Counter(dc for st_ in per_map for dc in st_)
        combo_maps = {k: (v, len(per_map)) for k, v in cnt.items()}
        two_counts = [int((pcs_all[pcs_all["map_no"] == m]["districts"] > 1).sum()) for m in per_map.index]
    pcs = []
    for pc, g in seats_.groupby("pc_no"):
        pc = int(pc)
        pop = float(g["population"].sum())
        dcount = Counter(g["district_code"])
        dcodes = sorted(dcount)
        k_n = combo_maps.get(";".join(dcodes))
        mo = pmo[pmo["pc_no"] == pc] if len(pmo) else pmo
        ao = pao[pao["pc_no"] == pc] if len(pao) else pao
        pcs.append({"no": pc, "n": pc_name.get(pc, f"Lok Sabha {pc}"),
                    "res": pc_cat.get(pc) if pc_cat.get(pc) in ("SC", "ST") else "GEN",
                    "pop": int(pop), "dev": _f(pop / ideal_pc - 1),
                    "sc": _f((g["population"] * g["sc_share"]).sum() / pop) if "sc_share" in g else None,
                    "st": _f((g["population"] * g["st_share"]).sum() / pop) if "st_share" in g else None,
                    "dist": [[dshort.get(dc, dc), int(dcount[dc])] for dc in dcodes],
                    "same": list(k_n) if k_n else None, "acs": sorted(g["ac_id"]), "col": pc_col.get(pc, "#cccccc"),
                    "mo": [[str(r.mandal_code), _f(r.p_sop, 3), _f(r.p_part, 3), int(r.maps)] for r in mo.itertuples()],
                    "ao": [[str(r.ac_id), _f(r.p_sop, 3), int(r.maps)] for r in ao.itertuples()]})
    banks = cfg.rules["krishna_banks"].value if "krishna_banks" in cfg.rules else {"north": [], "south": []}
    nk = lambda x: "".join(ch for ch in str(x).lower() if ch.isalnum())  # noqa: E731
    north, south = {nk(x) for x in banks.get("north", [])}, {nk(x) for x in banks.get("south", [])}
    for p in pcs:                                   # flags analysts ask about first (descriptive, not judgements)
        full = {nk(dname.get(dc, dc)) for dc in Counter(seats_[seats_["pc_no"] == p["no"]]["district_code"])}
        p["flags"] = ([["krishna", "Crosses the Krishna"]] if full & north and full & south else []) + \
                     ([["d3", f"{len(full)} districts"]] if len(full) >= 3 else [])
    pcs.sort(key=lambda p: p["no"])
    for p in pcs:                                   # label position: people-weighted centre of its mandals
        ms_ = [m for m in mandals.values() if m["pc"] == p["no"] and "cx" in m]
        if ms_:
            wsum = sum(max(m["pop"], 1) for m in ms_)
            p["lx"] = round(sum(m["cx"] * max(m["pop"], 1) for m in ms_) / wsum, 1)
            p["ly"] = round(sum(m["cy"] * max(m["pop"], 1) for m in ms_) / wsum, 1)

    em = D.table("ensemble_maps", scenario) if D.has("ensemble_maps") else pd.DataFrame()
    dists = []
    for r in dist_.itertuples():
        dc = r.district_code
        sd = seats_[seats_["district_code"] == dc]
        pcs_here = Counter(sd["pc_no"].astype(int))
        inside = [pc for pc, k in pcs_here.items() if k == int((seats_["pc_no"] == pc).sum())]
        across = {}
        if len(em) and "pc_no" in em:
            e = em.assign(dcode=em["ac_id"].str.rsplit("-", n=1).str[0])
            ed = e[e["dcode"] == dc]
            per_pc = e.groupby(["map_no", "pc_no"])["ac_id"].count()
            here = ed.groupby(["map_no", "pc_no"])["ac_id"].count()
            touch = here.groupby("map_no").size()
            whole = (here == per_pc.reindex(here.index)).groupby("map_no").sum()
            across = {"touch": Counter(int(x) for x in touch), "whole": Counter(int(x) for x in whole),
                      "segs": Counter(int(x) for x in here)}
            across = {k: sorted([[a, b] for a, b in v.items()]) for k, v in across.items()}
        pop = float(sd["population"].sum())
        dists.append({"c": dc, "n": dshort.get(dc, dc), "full": dname.get(dc, dc), "acs": sorted(sd["ac_id"]),
                      "pop": int(pop), "worth": _f(pop / ideal_pc, 2), "ac_worth": _f(pop / ideal_ac, 2),
                      "pcs": [[pc, k] for pc, k in sorted(pcs_here.items())], "inside": sorted(inside),
                      "mps": _f(getattr(r, "mandals_per_seat", None), 2), "mandals": _f(getattr(r, "mandals", None), 0),
                      "kw": [_f(getattr(r, "kept_whole_mean", None), 1), _f(getattr(r, "kept_whole_p05", None), 0),
                             _f(getattr(r, "kept_whole_p95", None), 0)],
                      "across": across})
    dists.sort(key=lambda d: d["n"])
    ac_cat = Counter(a["res"] for a in acs.values())
    pc_catc = Counter(p["res"] for p in pcs)
    always = sorted(k for k, (v, n) in combo_maps.items() if n and v == n and ";" in k)
    dp = dash.get("default_party", "YSRCP")
    party_order = sorted(votes, key=lambda p: (p != dp, p in ("NDA", "OTHER_PARTIES"), p))
    return {"dists": dists, "W": W, "H": H, "mandals": mandals, "acb": acb, "pcb": pcb, "db": db, "acs": acs, "pcs": pcs,
            "votes": votes, "parties": [[p, party_label(p, PLAB)] for p in party_order],
            "els": sorted({e for _, e in elections}, key=lambda e: e != dash.get("default_election", "Assembly")),
            "years": years, "idealpc": int(ideal_pc), "idealac": int(ideal_ac), "nmaps": n_maps,
            "nac": len(seats_), "one_dist": sum(1 for p in pcs if len(p["dist"]) == 1),
            "pc_sc": pc_catc.get("SC", 0), "pc_st": pc_catc.get("ST", 0),
            "ac_sc": ac_cat.get("SC", 0), "ac_st": ac_cat.get("ST", 0),
            "two": [min(two_counts), max(two_counts), len(two_counts)] if two_counts else None,
            "always": [" + ".join(dshort.get(x, x) for x in k.split(";")) for k in always],
            "cur_ac": int(cfg.rules["seats_ac_current"].value) if "seats_ac_current" in cfg.rules else 175,
            "cur_pc": int(cfg.rules["seats_ls_current"].value) if "seats_ls_current" in cfg.rules else 25,
            "has_pc_odds": bool(len(pmo)), "has_set_pop": bool(len(combos)) and "population" in combos}


runs_ = "|".join(sorted(str(getattr(v, "run_id", v)) for v in D.latest(scenario).values()))
token = (f"{runs_}|{cfg.version}|{len(seats)}|{int(seats['map_no'].iloc[0]) if 'map_no' in seats else ''}|"
         f"{int(seats['population'].sum())}|{seats['pc_no'].astype(str).str.cat()[:300]}|"
         f"{D.has('pc_mandal_odds')}|{D.has('seat_combos')}")
data = build(scenario, token)

tol = cfg.rules.get("tolerance")
pc_tol = cfg.rules.get("pc_tolerance")
acs_per = cfg.rules.get("ac_per_pc_allowed")
ui = {
      "basis": scenario_basis(cfg, scenario),
    "tol": float(tol.value) if tol else 0.10, "pctol": float(pc_tol.value) if pc_tol else 0.10,
    "acper": "–".join(str(x) for x in acs_per.value) if acs_per and isinstance(acs_per.value, (list, tuple)) else "6–7",
    "quick": bool(D.maps_from_quick_run(scenario)), "scenario": scenario,
    "maj": {int(k): v for k, v in dash.get("majority_palette", {3: "#1f5fbf", 2: "#f28c28", 1: "#f2c94c",
                                                                 0: "#d63a3a"}).items()},
    "breaks": dash.get("share_breaks", [0.30, 0.40, 0.45, 0.50, 0.55, 0.60]),
    "share": dash.get("share_palette", ["#ffffcc", "#d9f0a3", "#addd8e", "#78c679", "#41b6c4", "#2c7fb8", "#253494"]),
    "odds": dash.get("odds_palette", ["#eff3ff", "#bdd7e7", "#6baed6", "#3182bd", "#08519c"]),
    "nodata": dash.get("no_data_colour", "#bdbdbd"), "nostand": dash.get("not_on_ballot_colour", "#e4e7ec"),
    "minyears": int(dash.get("min_years_for_pattern", 2)), "party": dash.get("default_party", "YSRCP"),
    "mode": "maj" if dash.get("default_mode", "Majorities") == "Majorities" else "seat",
    "res": RES_SCALE,
}

TEMPLATE = (Path(__file__).resolve().parent.parent / "explorer.html").read_text(encoding="utf-8")
safe = lambda o: json.dumps(o, separators=(",", ":")).replace("<", "\\u003c")  # noqa: E731  no '</script>' in data
html = TEMPLATE.replace("__DATA__", safe(data)).replace("__UI__", safe(ui))
html_frame(html, 2400)
