"""District probabilities: for one district, how its seats can be formed across all simulated legal maps.

1. Assembly seats - how many the district gets, and for each seat every possible SET of mandals, side by side
   (set 1, set 2, ...) with its chance, people and the mandals in it.
2. Lok Sabha seats - how many Lok Sabha seats the district's people are worth, and the possible ways its Assembly
   seats group into Lok Sabha seats (whole inside the district, or shared with a neighbour), with chances.

One self-contained interactive view (app/district_probs.html). Reads batch outputs only: stage mandals
(seat_combos, predicted_seats, district_overview, district_pc_patterns / partners / counts, pc_ac_odds) and map shapes.
Displays only; it describes possible maps and recommends none.
"""
from __future__ import annotations

import json
import math
from collections import Counter
from pathlib import Path

import pandas as pd
import streamlit as st

import theme  # noqa: E402
from common import html_frame, page_of, scenario_basis  # noqa: E402

from delimitation.dashboard import (pc_place_names, reserved_odds, seat_colour_graph, seat_labels,  # noqa: E402
                                    seat_place_names, RES_SCALE)

SHORT: dict = {}


def _short(n) -> str:
    n = str(n)
    return SHORT.get(n, n)


def _f(x, nd=4):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) else round(x, nd)


def _ur_block(D, scenario: str, path, mname: dict) -> dict | None:
    """TEST (urban / rural pieces, rule urban_rural_split_mandals): for the split mandals, the outlines of their urban
    part (dotted on the map) and rural part, and per Assembly seat of the shown map the urban / rural people they give.
    Urban = Census 2011 towns, or today's urban local bodies where the urban / rural sets were built that way."""
    if not D.has("district_sets_ur"):
        return None
    t = D.table("district_sets_ur", scenario)
    if not len(t) or "silver.census2011_village_pca" not in D.tables:
        return None
    from delimitation.urban_sets import node_urban
    split = [c for c in str(t["split_mandals"].iloc[0]).split(";") if c]
    basis = str(t["urban_basis"].iloc[0])
    ph = ",".join("?" * len(split))
    lp = "LPAD(CAST(v.mandal_2011_code AS VARCHAR), 5, '0')"
    now = basis == "today" and "silver.urban_now_unit" in D.tables
    units = D._q("SELECT v.unit_id, CAST(v.census_code AS VARCHAR) AS cc, v.rural_urban, v.unit_type, "
                 f"v.total_population, {lp} AS m" + (", u.urban_now" if now else "")
                 + " FROM silver.census2011_village_pca v" + (" LEFT JOIN silver.urban_now_unit u USING (unit_id)" if now else "")
                 + f" WHERE {lp} IN ({ph})", tuple(split))
    if not len(units):
        return None
    units["cc"] = units["cc"].str.split(".").str[0]
    units["urban"] = units["urban_now"].fillna(False).astype(bool) if now else units["rural_urban"].eq("Urban")
    parts = {m: {"n": mname.get(m, m), "u": int(g.loc[g["urban"], "total_population"].sum()),
                 "r": int(g.loc[~g["urban"], "total_population"].sum())} for m, g in units.groupby("m")}
    uv = {f"C{c}" for c in units.loc[units["urban"], "cc"]}          # villages and census towns with their own outline
    ut = set(units.loc[units["urban"] & units["unit_type"].eq("Town"), "cc"])
    nseat = {}
    seat = {}
    if D.has("predicted_node_seat") and "silver.graph_nodes" in D.tables and "silver.census_unit_node" in D.tables:
        nodes = D._q(f"SELECT node_id, total_population, mandal_2011_code FROM silver.graph_nodes v WHERE {lp} IN ({ph})",
                     tuple(split))
        un = D._q("SELECT unit_id, node_id, method FROM silver.census_unit_node WHERE unit_id IN (SELECT unit_id FROM "
                  f"silver.census2011_village_pca v WHERE {lp} IN ({ph}))", tuple(split))
        up = node_urban(nodes, units, un, "urban")
        ns = D.table("predicted_node_seat", scenario)
        ns = ns[ns["node_id"].astype(str).isin(set(nodes["node_id"].astype(str)))]
        nseat = dict(zip(ns["node_id"].astype(str), ns["predicted_seat"].astype(str)))
        x = ns.assign(node_id=ns["node_id"].astype(str)).merge(nodes.assign(node_id=nodes["node_id"].astype(str)), on="node_id")
        x["m"] = x["mandal_2011_code"].astype(str).str.split(".").str[0].str.zfill(5)
        x["u"] = x["node_id"].map(up).fillna(0.0)
        x["r"] = x["total_population"] - x["u"]
        for (ac, m), g in x.groupby(["predicted_seat", "m"]):
            if g["total_population"].sum() > 0:
                seat.setdefault(str(ac), {})[m] = [int(round(g["u"].sum())), int(round(g["r"].sum()))]
        nm = nodes.assign(m=nodes["mandal_2011_code"].astype(str).str.split(".").str[0].str.zfill(5),
                          u=nodes["node_id"].astype(str).map(up).fillna(0.0))
        for m, g in nm.groupby("m"):            # totals as the maps count them, so the seats add up to them
            if m in parts:
                parts[m]["u"] = int(round(g["u"].sum()))
                parts[m]["r"] = int(round(g["total_population"].sum() - g["u"].sum()))
    shapes = []                    # [d, mandal, "u" | "r", bb, seat of the block on the shown map (None for a town outline)]
    vil = D._q(f"SELECT node_id, name, ring, mandal_2011_code FROM silver.map_villages v WHERE {lp} IN ({ph})", tuple(split))
    for r in vil.itertuples():
        d, bb = path(json.loads(r.ring))
        if d:
            og = "(og)" in str(r.name or "").lower()          # outgrowth outline: no people (the town's ward blocks carry them)
            urb = str(r.node_id) in uv or og
            shapes.append([d, str(r.mandal_2011_code).zfill(5), "u" if urb else "r", bb,
                           None if og else nseat.get(str(r.node_id))])
    if ut:
        town = units.loc[units["unit_type"].eq("Town")].set_index("cc")["m"].to_dict()
        for r in D.silver_rows("map_villages", "district_code IS NULL").itertuples():
            cc = next((p for p in str(r.node_id).replace("C", "").replace(";", "_").split("_") if p in ut), None)
            if cc:
                d, bb = path(json.loads(r.ring))
                if d:
                    shapes.append([d, town[cc], "u", bb, None])
    return {"basis": basis, "split": parts, "shapes": shapes, "seat": seat}


@st.cache_data(show_spinner="Preparing district probabilities…", max_entries=4)
def build(_D, _cfg, scenario: str, token: str) -> dict:  # noqa: C901
    D, cfg = _D, _cfg
    seats_ = D.table("predicted_seats", scenario)
    dist_ = D.districts(scenario)
    dname = dict(zip(dist_["district_code"], dist_["district_name"]))
    dshort = {k: _short(v) for k, v in dname.items()}
    labels = seat_labels(seats_, dshort)
    total_pop = float(seats_["population"].sum())
    n_pc = int(seats_["pc_no"].nunique())
    ideal_ac, ideal_pc = total_pop / len(seats_), total_pop / n_pc
    mand = D.table("mandal_seats", scenario)
    mname = {c: str(n).split(" H/O")[0].split(" H/o")[0].title() for c, n in zip(mand["mandal_code"], mand["mandal_name"])}
    mpop = dict(zip(mand["mandal_code"], mand["population"]))
    mdist = dict(zip(mand["mandal_code"], mand["district_code"]))
    kept = dict(zip(mand["mandal_code"], mand["p_kept_whole"])) if "p_kept_whole" in mand else {}
    pm = D.table("predicted_mandals", scenario).set_index("mandal_code")
    pc_of = dict(zip(seats_["ac_id"], seats_["pc_no"].astype(int)))
    nodes = D.silver_rows("graph_nodes")
    nseat = D.table("predicted_node_seat", scenario) if D.has("predicted_node_seat") else pd.DataFrame()
    place, pc_new = {}, {}
    if len(nodes) and len(nseat) and {"x", "y"} <= set(nodes.columns) and "anchor" in seats_:
        place = seat_place_names(seats_, nodes, nseat, mname)
        cnt = Counter(place.values())
        place = {k: (f"{v} ({dshort.get(k.rsplit('-', 1)[0], '')})" if cnt[v] > 1 else v) for k, v in place.items()}
    pc_2008 = D.silver_rows("pc_2008") if "silver.pc_2008" in D.tables else pd.DataFrame()
    if len(nodes) and len(nseat) and len(pc_2008) and {"pc_2008_source_no", "ac_2008_no"} <= set(nodes.columns):
        pc_new = pc_place_names(pc_of, nodes, nseat, pc_2008, D.ac_names())

    # ---- shapes (same projection as the Seat explorer)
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

    def path(pts, close=True):
        out, last, bb = [], None, [1e9, 1e9, -1e9, -1e9]
        for lon, lat in pts:
            q = (round((lon - lo0) * kx * k, 1), round((la1 - lat) * k, 1))
            if q != last:
                out.append(f"{q[0]:g},{q[1]:g}")
                last = q
                bb = [min(bb[0], q[0]), min(bb[1], q[1]), max(bb[2], q[0]), max(bb[3], q[1])]
        return ("M" + "L".join(out) + ("Z" if close else ""), bb) if len(out) > 1 else ("", bb)

    mandals: dict = {}
    for r in shapes.itertuples():
        d, bb = path(r.poly)
        if not d:
            continue
        m = mandals.setdefault(r.mandal_code, {"n": mname.get(r.mandal_code, str(r.mandal_name).title()),
                                               "dc": mdist.get(r.mandal_code, ""), "pop": int(mpop.get(r.mandal_code, 0) or 0),
                                               "ac": str(pm["predicted_seat"].get(r.mandal_code, "")) if r.mandal_code in pm.index else "",
                                               "kw": _f(kept.get(r.mandal_code), 3),
                                               "parts": [], "bb": [1e9, 1e9, -1e9, -1e9], "a": -1})
        m["parts"].append(d)
        area = (bb[2] - bb[0]) * (bb[3] - bb[1])
        if area > m["a"]:
            m["a"], m["cx"], m["cy"] = area, round((bb[0] + bb[2]) / 2, 1), round((bb[1] + bb[3]) / 2, 1)
        m["bb"] = [min(m["bb"][0], bb[0]), min(m["bb"][1], bb[1]), max(m["bb"][2], bb[2]), max(m["bb"][3], bb[3])]
    for m in mandals.values():
        m.pop("a", None)
        m["pc"] = pc_of.get(m["ac"], 0)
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
    by_pc = seats_.groupby("pc_no")["ac_id"].apply(list)
    pairs_ac += [(x, y) for ids in by_pc for i, x in enumerate(ids) for y in ids[i + 1:]]
    pairs_pc = list({(pc_of.get(a), pc_of.get(b)) for a, b in pairs_ac if pc_of.get(a) != pc_of.get(b)})
    pal = ["#8fa8f5", "#6fcdb2", "#f5b26b", "#eb9cc4", "#b2d47e", "#f4d46e", "#bfa8e3", "#8fd1ec", "#eeb48f"]
    hexc = lambda v: "#%02x%02x%02x" % tuple(v)  # noqa: E731
    ac_col = {k_: hexc(v) for k_, v in seat_colour_graph(list(seats_["ac_id"]), pairs_ac, pal).items()}
    pc_col = {int(k_): hexc(v) for k_, v in seat_colour_graph([int(x) for x in seats_["pc_no"].unique()], pairs_pc, pal).items()}

    # ---- Assembly seats and their possible sets
    combos = D.table("seat_combos", scenario)
    acs: dict = {}
    for r in seats_.itertuples():
        cat, k_, tot = reserved_odds(r)
        acs[r.ac_id] = {"n": place.get(r.ac_id) or labels.get(r.ac_id, r.ac_id).split(" (")[0],
                        "code": labels.get(r.ac_id, r.ac_id).split(" (")[0], "dc": r.district_code, "pc": int(r.pc_no),
                        "res": cat if cat in ("SC", "ST") else "GEN", "rk": k_, "rt": tot,
                        "pop": int(r.population), "dev": _f(r.deviation), "col": ac_col.get(r.ac_id, "#ccc"),
                        "set": str(getattr(r, "shown_set", "") or ""), "sets": [], "ns": 0}
    for r in combos.sort_values(["ac_id", "option"]).itertuples():
        if r.ac_id not in acs:
            continue
        ps = {}
        for x in str(getattr(r, "part_shares", "") or "").split(";"):
            if ":" in x:
                a_, b_ = x.split(":")
                ps[a_] = _f(b_, 3)
        pop_ = _f(getattr(r, "population", None), 0)
        acs[r.ac_id]["ns"] = max(acs[r.ac_id]["ns"], int(getattr(r, "n_sets", 0) or 0), int(r.option))
        acs[r.ac_id]["sets"].append({"o": int(r.option), "codes": str(r.mandal_codes), "p": _f(r.p_sop, 4), "pr": _f(r.p, 4),
                                     "maps": int(r.maps), "pop": pop_, "lo": _f(getattr(r, "pop_min", None), 0),
                                     "sc": _f(getattr(r, "p_sc", None), 3), "st": _f(getattr(r, "p_st", None), 3),
                                     "hi": _f(getattr(r, "pop_max", None), 0), "ps": ps,
                                     "dev": _f(pop_ / ideal_ac - 1) if pop_ else None})

    # ---- Lok Sabha seats of the shown map, and the district groupings across all maps
    pao = D.table("pc_ac_odds", scenario) if D.has("pc_ac_odds") else pd.DataFrame()
    pcr = D.table("pc_reservation", scenario) if D.has("pc_reservation") else pd.DataFrame()
    map_no = int(seats_["map_no"].mode().iloc[0]) if "map_no" in seats_ else None
    pc_cat = dict(zip(pcr[pcr["map_no"] == map_no]["pc_no"].astype(int), pcr[pcr["map_no"] == map_no]["category"])) \
        if len(pcr) and map_no is not None else {}
    pcs: dict = {}
    for pc, g in seats_.groupby("pc_no"):
        pc = int(pc)
        pop = float(g["population"].sum())
        dcount = Counter(g["district_code"])
        ao = pao[pao["pc_no"] == pc] if len(pao) else pao
        pcs[pc] = {"n": pc_new.get(pc) or f"Lok Sabha {pc}", "acs": sorted(g["ac_id"]), "pop": int(pop),
                   "dev": _f(pop / ideal_pc - 1), "res": pc_cat.get(pc) if pc_cat.get(pc) in ("SC", "ST") else "GEN",
                   "dist": [[dc, int(n)] for dc, n in sorted(dcount.items())], "col": pc_col.get(pc, "#ccc"),
                   "ao": [[str(x.ac_id), _f(x.p_sop, 3), int(x.maps)] for x in ao.sort_values("p_sop", ascending=False).itertuples()]}
    wts = D.table("map_sop_weights", scenario) if D.has("map_sop_weights") else pd.DataFrame()
    ess = (1 / wts.groupby("district_code")["weight"].apply(lambda w: float((w ** 2).sum()))).to_dict() \
        if len(wts) and "weight" in wts else {}
    banks = cfg.rules["krishna_banks"].value if "krishna_banks" in cfg.rules else {"north": [], "south": []}
    nk = lambda x: "".join(ch for ch in str(x).lower() if ch.isalnum())  # noqa: E731
    north, south = {nk(x) for x in banks.get("north", [])}, {nk(x) for x in banks.get("south", [])}
    for pc, p in pcs.items():
        full = {nk(dname.get(dc, dc)) for dc, _ in p["dist"]}
        p["flags"] = (["Crosses the Krishna"] if full & north and full & south else []) + \
                     ([f"{len(full)} districts"] if len(full) >= 3 else [])
    pat = D.table("district_pc_patterns", scenario)
    par = D.table("district_pc_partners", scenario) if D.has("district_pc_partners") else pd.DataFrame()
    cnt_ = D.table("district_pc_counts", scenario) if D.has("district_pc_counts") else pd.DataFrame()
    dists = []
    for r in dist_.itertuples():
        dc = r.district_code
        pop = float(r.population)
        p_ = pat[pat["district_code"] == dc].sort_values("option")
        q_ = par[par["district_code"] == dc] if len(par) else par
        c_ = cnt_[cnt_["district_code"] == dc] if len(cnt_) else cnt_
        dists.append({"c": dc, "n": dshort.get(dc, dc), "full": dname.get(dc, dc), "pop": int(pop), "seats": int(r.seats),
                      "wac": _f(pop / ideal_ac, 3), "ess": _f(ess.get(dc), 1), "wpc": _f(pop / ideal_pc, 2), "mandals": int(r.mandals),
                      "kw": [_f(r.kept_whole_mean, 1), _f(r.kept_whole_p05, 0), _f(r.kept_whole_p95, 0)],
                      "sc": [_f(r.sc_seats_mean, 1), _f(r.sc_seats_p05, 0), _f(r.sc_seats_p95, 0)],
                      "st": [_f(r.st_seats_mean, 1), _f(r.st_seats_p05, 0), _f(r.st_seats_p95, 0)],
                      "acs": sorted(seats_[seats_["district_code"] == dc]["ac_id"]),
                      "pat": [[x.label, _f(x.p, 4), int(x.maps), (None if pd.isna(x.whole) else int(x.whole)),
                               (None if pd.isna(x.shared) else int(x.shared))] for x in p_.itertuples()],
                      "par": [[x.partner_code, _f(x.p, 4), int(x.maps), _f(x.acs_here_mean, 2), _f(x.acs_partner_mean, 2)]
                              for x in q_.sort_values("p", ascending=False).itertuples()],
                      "cw": [[int(x.k), _f(x.p, 4)] for x in c_[c_["kind"] == "whole"].sort_values("k").itertuples()],
                      "ct": [[int(x.k), _f(x.p, 4)] for x in c_[c_["kind"] == "touching"].sort_values("k").itertuples()]})
    dists.sort(key=lambda d: d["n"])
    n_maps = int(dist_["maps"].max()) if "maps" in dist_ else 0
    # ---- F18 exact district-level Lok Sabha plans (fewest two-district seats)
    plans = {}
    if D.has("pc_plans_summary"):
        ps_ = D.table("pc_plans_summary", scenario)
        if len(ps_) and pd.isna(ps_.iloc[0].get("fewest_shared")) and "reason" in ps_:
            plans["why"] = str(ps_.iloc[0].get("reason") or "")
        if len(ps_) and pd.notna(ps_.iloc[0].get("fewest_shared")):
            r0 = ps_.iloc[0]
            g = lambda k, nd=4: _f(r0.get(k), nd)  # noqa: E731
            plans["s"] = {k: g(k) for k in ("fewest_shared", "plans", "pcs", "one_district_pcs", "plans_within_tol",
                                             "plans_within_tight", "best_max_dev", "tol", "tight", "ens_shared_mean",
                                             "ens_shared_p05", "ens_shared_p95", "ens_maps", "ens_maps_max2", "ens_three_mean",
                                             "district_pairs_in_every_plan", "size")}
            plans["s"]["capped"] = bool(r0.get("capped", False))
            dp_ = D.table("pc_plans_district_pairs", scenario) if D.has("pc_plans_district_pairs") else pd.DataFrame()
            plans["dp"] = [[x.d1, x.d2, _f(x.p, 4), int(x.plans)] for x in dp_.itertuples()]
            pp_ = D.table("pc_plans_pairs", scenario) if D.has("pc_plans_pairs") else pd.DataFrame()
            plans["pp"] = [[x.d1, int(x.a1), x.d2, int(x.a2), _f(x.p, 4)] for x in pp_.itertuples()]
            do_ = D.table("pc_plans_district", scenario) if D.has("pc_plans_district") else pd.DataFrame()
            plans["do"] = {}
            for x in do_.sort_values("p", ascending=False).itertuples():
                sh = [[int(t.split(":", 1)[0]), t.split(":", 1)[1]] for t in str(x.shared or "").split(";") if ":" in t]
                plans["do"].setdefault(x.district_code, []).append([int(x.whole), sh, _f(x.p, 4), int(x.plans)])
            bp_ = D.table("pc_plans_best", scenario) if D.has("pc_plans_best") else pd.DataFrame()
            plans["best"] = [[int(x.pc), x.d1, int(x.a1), (x.d2 if isinstance(x.d2, str) else None), int(x.a2),
                              _f(x.population, 0), _f(x.deviation, 4)] for x in bp_.itertuples()]
    return {"W": W, "H": H, "mandals": mandals, "acb": acb, "pcb": pcb, "db": db, "acs": acs, "pcs": pcs,
            "dists": dists, "dn": dshort, "idealac": int(ideal_ac), "idealpc": int(ideal_pc), "nac": len(seats_),
            "npc": n_pc, "nmaps": n_maps, "plans": plans, "ur": _ur_block(D, scenario, path, mname),
            "past": _past_block(D, cfg, scenario)}


def _past_block(D, cfg, scenario: str) -> dict:
    """Assembly elections 2014, 2019 and 2024 won in each seat of the shown map, votes moved onto the seat (F9; table
    predicted_seat_votes). The same rule as the Divisions tab's past-results colours (team decision, 17 Dec 2026): YSRCP
    against TDP, counting TDP with its allies (NDA) in the years they fought together (config
    alliance_contested_together: 2014, 2024), so a seat the alliance gave to JSP or BJP is not read as a YSRCP win.
    Colours: all three blue, two green, one orange, none red. A seat without votes for one of the years gets none.
    Display only."""
    if not D.has("predicted_seat_votes"):
        return {}
    v = D.table("predicted_seat_votes", scenario)
    v = v[(v["election"] == "Assembly") & v["party"].isin(["YSRCP", "TDP", "NDA"])] if "election" in v else v.iloc[0:0]
    years = [2014, 2019, 2024]
    if v.empty:
        return {}
    ally = {int(y) for y, t in (cfg.raw.get("alliance_contested_together", {}) or {}).items() if t}
    w = v.pivot_table(index=["ac_id", "year"], columns="party", values="share", aggfunc="first")
    seat: dict = {"YSRCP": {}, "TDP": {}}
    for ac in w.index.get_level_values(0).unique():
        won = {"YSRCP": [], "TDP": []}
        ok = True
        for y in years:
            r = w.loc[(ac, y)] if (ac, y) in w.index else None
            a = r.get("YSRCP") if r is not None else None
            b = (r.get("NDA") if y in ally else None) if r is not None else None
            if b is None or b != b:
                b = r.get("TDP") if r is not None else None
            if a is None or b is None or a != a or b != b:
                ok = False
                break
            won["YSRCP" if a > b else "TDP"].append(str(y))
        if ok:
            for p_ in won:
                seat[p_][ac] = [len(won[p_]), ", ".join(won[p_])]
    dash = cfg.raw.get("dashboard", {})
    four = list(dash.get("four_colours", ["#8fb3d9", "#9fd0a8", "#f2b47e"]))[:3]
    together = " and ".join(str(y) for y in years if y in ally)
    return {"years": years, "parties": ["YSRCP", "TDP"], "seat": seat,
            "names": {"YSRCP": "YSRCP", "TDP": f"TDP (with its allies in {together})" if together else "TDP"},
            "col": {3: four[0], 2: four[1], 1: four[2], 0: "#dc6a66"}, "none": "#d0d5dd"}


def render(D, cfg, scenario: str, district_name: str) -> None:
    """Seat options per Assembly seat, Lok Sabha groupings and State plans (F17, F18) for one district."""
    SHORT.clear()
    SHORT.update(cfg.raw.get("dashboard", {}).get("short_names", {}))
    seats = D.table("predicted_seats", scenario)
    need = [seats.empty, "silver.map_mandals" not in D.tables, not D.has("seat_combos"),
            not D.has("district_pc_patterns"), "pc_no" not in seats]
    if any(need):
        theme.alert("This view needs the latest mandals step (it writes the Lok Sabha groupings) and map shapes.",
                    "warning")
        st.code(f"delim --map-shapes\ndelim --stage mandals --scenario {scenario}", language="bash")
        return
    runs_ = "|".join(sorted(str(getattr(v, "run_id", v)) for v in D.latest(scenario).values()))
    token = (f"{runs_}|{cfg.version}|{len(seats)}|{int(seats['map_no'].iloc[0]) if 'map_no' in seats else ''}|"
             f"{int(seats['population'].sum())}|{seats['pc_no'].astype(str).str.cat()[:300]}|"
             f"{D.has('district_pc_patterns')}")
    data = build(D, cfg, scenario, token)
    ui = {"quick": bool(D.maps_from_quick_run(scenario)), "scenario": scenario,
          "basis": scenario_basis(cfg, scenario), "lockdist": True, "compact": True, "res": RES_SCALE,
          "tol": float(cfg.rules["tolerance"].value) if "tolerance" in cfg.rules else 0.10,
          "pctol": float(cfg.rules["pc_tolerance"].value) if "pc_tolerance" in cfg.rules else 0.10,
          "share": float(cfg.rules["set_member_share"].value) if "set_member_share" in cfg.rules else 0.10,
          "acper": list(cfg.rules["ac_per_pc_allowed"].value) if "ac_per_pc_allowed" in cfg.rules else [7],
          "district": district_name}
    if page_of(cfg, scenario):
        ui["tag"] = "Today's towns · corrected map data"
    template = (Path(__file__).resolve().parent.parent / "district_probs.html").read_text(encoding="utf-8")
    safe = lambda o: json.dumps(o, separators=(",", ":")).replace("<", "\\u003c")  # noqa: E731  no '</script>'
    html_frame(template.replace("__DATA__", safe(data)).replace("__UI__", safe(ui)), 2400)
