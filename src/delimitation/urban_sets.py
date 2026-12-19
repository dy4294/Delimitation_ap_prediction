"""Urban / rural sets (TEST, 2026-12-18): district sets in which chosen mandals count as two pieces, their urban part
and their rural part, so a set also says which seat takes a mandal's town and which takes its villages.

Same method as the district sets (F19, mandals.district_sets): on every simulated map the district's units are
divided among its seats; maps with the same division form one set; a set's chance is the guideline-weighted share
of the maps (map_sop_weights). The only change: where a seat lists a chosen mandal (usual 10% rule on the whole
mandal), it also says which pieces it holds, "u" (urban part), "r" (rural part) or "ur" (both), a piece counting with
>= 10% of its own people. So the urban / rural sets are a refinement of the mandal sets. Every seat also carries "ur": for each chosen mandal, the average urban and rural people it holds on the maps
with that set (all people, also pieces under 10%).

Urban follows the scenario: Census 2011 towns (rural_urban = Urban), or today's urban local bodies for a scenario
with urban_basis: ulb (urban_now_unit.urban_now, F22). Population figures stay Census 2011 (golden rule 2).
Config: rule urban_rural_split_mandals (list of 2011 mandal codes; ASSUMED, test). No new simulation.
"""
from __future__ import annotations

import json

import pandas as pd

from . import mandals as M


def node_urban(nodes: pd.DataFrame, units: pd.DataFrame, unit_node: pd.DataFrame, urban_col: str) -> pd.Series:
    """Urban people per graph node. units: unit_id, total_population, <urban_col> (bool). unit_node: unit_id, node_id,
    method. A town split into ward blocks (method SPLIT_TO_WARDS) passes its flag to its blocks W<unit_id>_<ward>;
    any other node takes the urban share of the units mapped to it."""
    u = units[["unit_id", "total_population", urban_col]].copy()
    u["urb"] = u[urban_col].fillna(False).astype(bool)
    un = unit_node.merge(u, on="unit_id", how="inner")
    direct = un[un["method"] != "SPLIT_TO_WARDS"]
    tot = direct.groupby("node_id")["total_population"].sum()
    urb = direct[direct["urb"]].groupby("node_id")["total_population"].sum().reindex(tot.index, fill_value=0)
    frac = (urb / tot.where(tot > 0)).fillna(0.0)
    out = pd.Series(0.0, index=nodes["node_id"].astype(str))
    out.loc[out.index.intersection(frac.index)] = frac
    split = un[un["method"] == "SPLIT_TO_WARDS"]
    flag = dict(zip("W" + split["unit_id"].astype(str) + "_", split["urb"]))
    ids = pd.Series(out.index, index=out.index)
    for pre, f in flag.items():
        hit = ids.str.startswith(pre)
        if hit.any():
            out[hit.values] = 1.0 if f else 0.0
    pop = nodes.set_index(nodes["node_id"].astype(str))["total_population"].astype(float)
    return (out * pop.reindex(out.index).fillna(0)).rename("urban_population")


def piece_table(assign: pd.DataFrame, nodes: pd.DataFrame, urban_pop: pd.Series, split: list[str]) -> pd.DataFrame:
    """ac_mandals-style table (map_no, district_code, ac_id, mandal_code, population, share_of_mandal, share_of_seat)
    in which each mandal in `split` appears as two pieces, '<code>u' and '<code>r'."""
    n = nodes[["node_id", "mandal_2011_code", "total_population"]].copy()
    n["node_id"] = n["node_id"].astype(str)
    n["mandal_2011_code"] = n["mandal_2011_code"].astype(str).str.split(".").str[0].str.zfill(5)
    n["u"] = n["node_id"].map(urban_pop).fillna(0.0)
    a = assign[["map_no", "district_code", "node_id", "seat"]].copy()
    a["node_id"] = a["node_id"].astype(str)
    a["ac_id"] = M.seat_ids(a)
    a = a.merge(n, on="node_id", how="left")
    if a["mandal_2011_code"].isna().any():
        raise ValueError("Some map nodes are missing from graph_nodes")
    sp = a["mandal_2011_code"].isin(split)
    rest = a[~sp].assign(code=a.loc[~sp, "mandal_2011_code"], population=a.loc[~sp, "total_population"])
    urb = a[sp].assign(code=a.loc[sp, "mandal_2011_code"] + "u", population=a.loc[sp, "u"])
    rur = a[sp].assign(code=a.loc[sp, "mandal_2011_code"] + "r", population=a.loc[sp, "total_population"] - a.loc[sp, "u"])
    x = pd.concat([rest, urb, rur], ignore_index=True)
    am = (x.groupby(["map_no", "district_code", "ac_id", "code"], as_index=False)["population"].sum()
          .rename(columns={"code": "mandal_code"}))
    am["share_of_seat"] = am["population"] / am.groupby(["map_no", "ac_id"])["population"].transform("sum")
    am["share_of_mandal"] = (am["population"] / am.groupby(["map_no", "mandal_code"])["population"].transform("sum")
                             ).fillna(0.0)
    return am


def urban_rural_sets(assign: pd.DataFrame, nodes: pd.DataFrame, urban_pop: pd.Series, split: list[str],
                     weights: pd.DataFrame | None, min_share: float = 0.10, top: int = 20,
                     cat: pd.DataFrame | None = None) -> pd.DataFrame:
    """District sets of the districts holding a mandal in `split`, with that mandal's urban and rural pieces named.

    A REFINEMENT of the mandal sets (review 2026-12-18): which mandals a seat lists is decided exactly as for the
    mandal sets (10% rule on the whole mandal); a listed split mandal then says which of its pieces the seat holds
    ('u' urban, 'r' rural, 'ur' both; a piece counts with >= min_share of that piece's people). So every urban / rural
    set lies inside one mandal set, and adding up the urban / rural sets of a mandal set gives its percentage.
    Returns the district_sets columns (seats JSON in the same form) plus per seat "codes_ur" (e.g. "05054;05055u*")
    and "ur": {mandal: [urban people, rural people]} (average over the set's maps, all people, also small pieces);
    "codes" stays the mandal-level list, so every view can show it."""
    split = [str(c).zfill(5) for c in split]
    n = nodes.copy()
    n["mandal_2011_code"] = n["mandal_2011_code"].astype(str).str.split(".").str[0].str.zfill(5)
    dcs = {str(d).replace("LGD-", "") for d in n.loc[n["mandal_2011_code"].isin(split), "district_code"]}
    a = assign[assign["district_code"].astype(str).str.replace("LGD-", "").isin(dcs)]
    if a.empty:
        return pd.DataFrame(columns=["district_code", "option", "seats", "maps", "p", "p_sop", "n_sets", "example_map"])
    pieces = piece_table(a, n, urban_pop, split)
    sp = pieces[pieces["mandal_code"].str[:5].isin(split) & pieces["mandal_code"].str[5:].isin(["u", "r"])].copy()
    sp["m"], sp["k"] = sp["mandal_code"].str[:5], sp["mandal_code"].str[5:]
    am = piece_table(a, n, urban_pop, [])                       # mandal level, shares as in the mandal sets
    on = sp[sp["share_of_mandal"] >= min_share]
    tag = on.groupby(["map_no", "ac_id", "m"])["k"].apply(lambda k: "".join(sorted(set(k), key="ur".index)))
    key = list(zip(am["map_no"], am["ac_id"], am["mandal_code"]))
    am["mandal_code"] = [c + tag.get(k_, "") if c in split else c for c, k_ in zip(am["mandal_code"], key)]
    sets = M.district_sets(am, weights, min_share, top=top, cat=cat, with_maps=True)
    ur = sp.pivot_table(index=["map_no", "ac_id", "m"], columns="k", values="population", aggfunc="sum").fillna(0.0)
    ur = {(mp, ac, m): (float(r.get("u", 0.0)), float(r.get("r", 0.0))) for (mp, ac, m), r in ur.iterrows()}
    out = []
    for r in sets.itertuples(index=False):
        seats = json.loads(r.seats)
        maps, acs_by_map = json.loads(r.map_list), json.loads(r.map_acs)
        for i, s in enumerate(seats):
            s["codes_ur"] = s["codes"]
            plain = []
            for t in s["codes"].split(";"):
                star = t.endswith("*")
                base = t.rstrip("*")
                plain.append((base[:5] if base[:5] in split else base) + ("*" if star else ""))
            s["codes"] = ";".join(sorted(plain))
            acc: dict = {}
            for mp, acs in zip(maps, acs_by_map):
                for m in split:
                    u_, r_ = ur.get((mp, acs[i], m), (0.0, 0.0))
                    a_ = acc.setdefault(m, [0.0, 0.0])
                    a_[0] += u_
                    a_[1] += r_
            s["ur"] = {m: [round(v[0] / max(len(maps), 1)), round(v[1] / max(len(maps), 1))] for m, v in acc.items()
                       if v[0] + v[1] > 0}
        out.append(json.dumps(seats))
    return sets.assign(seats=out).drop(columns=["map_list", "map_acs"])


def splittable(assign: pd.DataFrame, nodes: pd.DataFrame, urban_pop: pd.Series, min_share: float = 0.10) -> list[str]:
    """Mandals with both urban and rural people whose two parts are placed differently on at least one map: some
    seat holds one part (>= min_share of its people) but not the other. These are the mandals for which an urban /
    rural view says more than the mandal itself (rule urban_rural_split_mandals: auto)."""
    n = nodes[["node_id", "mandal_2011_code", "total_population"]].copy()
    n["node_id"] = n["node_id"].astype(str)
    n["m"] = n["mandal_2011_code"].astype(str).str.split(".").str[0].str.zfill(5)
    n["u"] = n["node_id"].map(urban_pop).fillna(0.0)
    n["r"] = n["total_population"] - n["u"]
    tot = n.groupby("m")[["u", "r"]].sum()
    mixed = tot[(tot["u"] > 0) & (tot["r"] > 0)].index
    a = assign[["map_no", "district_code", "node_id", "seat"]].copy()
    a["node_id"] = a["node_id"].astype(str)
    a["ac_id"] = M.seat_ids(a)
    a = a.merge(n[n["m"].isin(mixed)], on="node_id")
    g = a.groupby(["map_no", "m", "ac_id"])[["u", "r"]].sum()
    g = g / g.groupby(level=["map_no", "m"]).transform("sum")
    on_u, on_r = g["u"] >= min_share, g["r"] >= min_share
    odd = g[on_u != on_r].index.get_level_values("m").unique()
    return sorted(str(m) for m in odd)


def piece_variants(assign: pd.DataFrame, nodes: pd.DataFrame, urban_pop: pd.Series, split: list[str],
                   weights: pd.DataFrame | None, min_share: float = 0.10, top: int = 20) -> pd.DataFrame:
    """Per mandal set (the same sets as the mandals stage) and per split mandal in its district: the ways the
    mandal's urban (U) and rural (R) parts are placed on the set's seats, each with its weighted share of the
    district's maps (comparable to the set's p_sop) and map count, and the average U / R people per seat. One mandal
    at a time, so placements of other split mandals do not multiply the list. Rows with key "" hold, per mandal,
    the weighted share of all the district's maps on which U (R) reaches 1, 2, ... seats.
    Columns: district_code, key (the set's seat groups as in district_sets), mandal_code, variants (JSON list of
    {p, maps, u: seats holding >= min_share of U, r: the same for R, ur: per seat [u, r] or null, averaged over the
    variant's maps}), seat_ur (JSON per seat [u, r] or null), sum (JSON {u: {n: w}, r: {...}})."""
    split = [str(c).zfill(5) for c in split]
    cols = ["district_code", "key", "mandal_code", "variants", "seat_ur", "sum"]
    n = nodes.copy()
    n["mandal_2011_code"] = n["mandal_2011_code"].astype(str).str.split(".").str[0].str.zfill(5)
    dcs = {str(d).replace("LGD-", "") for d in n.loc[n["mandal_2011_code"].isin(split), "district_code"]}
    a = assign[assign["district_code"].astype(str).str.replace("LGD-", "").isin(dcs)]
    if a.empty:
        return pd.DataFrame(columns=cols)
    pieces = piece_table(a, n, urban_pop, split)
    sp = pieces[pieces["mandal_code"].str[:5].isin(split) & pieces["mandal_code"].str[5:].isin(["u", "r"])].copy()
    sp["m"], sp["k"] = sp["mandal_code"].str[:5], sp["mandal_code"].str[5:]
    sp["share"] = sp["population"] / sp.groupby(["map_no", "m", "k"])["population"].transform("sum")
    sp = sp.fillna({"share": 0.0})
    people = {(r.map_no, r.ac_id, r.m, r.k): (float(r.population), float(r.share)) for r in sp.itertuples(index=False)}
    in_d = sp.groupby("district_code")["m"].unique()
    am = piece_table(a, n, urban_pop, [])
    sets = M.district_sets(am, weights, min_share, top=top, with_maps=True)
    w_of: dict = {}
    if weights is not None and len(weights):
        w_of = {(str(d), int(mp)): float(w) for d, mp, w in zip(weights["district_code"], weights["map_no"],
                                                                 weights["weight"])}
    allmaps = am.groupby("district_code")["map_no"].unique()
    wsum = {d: (sum(w_of.get((d, int(mp)), 0.0) for mp in mps) if w_of else float(len(mps))) for d, mps in
            allmaps.items()}
    wt = lambda d, mp: (w_of.get((d, int(mp)), 0.0) if w_of else 1.0)          # noqa: E731
    out = []
    for r in sets.itertuples(index=False):
        seats = json.loads(r.seats)
        key = "|".join(s["codes"] for s in seats)
        maps, acs_by_map = json.loads(r.map_list), json.loads(r.map_acs)
        ws = wsum.get(r.district_code) or 1.0
        for m in in_d.get(r.district_code, []):
            var: dict = {}
            tot = [[0.0, 0.0] for _ in seats]
            wt_all = 0.0
            for mp, acs in zip(maps, acs_by_map):
                w = wt(r.district_code, mp)
                row = [people.get((mp, ac, m, "u"), (0.0, 0.0)) + people.get((mp, ac, m, "r"), (0.0, 0.0))
                       for ac in acs]
                k_ = (tuple(i for i, x in enumerate(row) if x[1] >= min_share),
                      tuple(i for i, x in enumerate(row) if x[3] >= min_share))
                v = var.setdefault(k_, {"w": 0.0, "maps": 0, "ur": [[0.0, 0.0] for _ in seats], "wn": 0.0, "k": k_})
                v["w"] += w
                v["maps"] += 1
                v["wn"] += w if w_of else 1.0
                for i, x in enumerate(row):
                    v["ur"][i][0] += (w if w_of else 1.0) * x[0]
                    v["ur"][i][1] += (w if w_of else 1.0) * x[2]
                    tot[i][0] += (w if w_of else 1.0) * x[0]
                    tot[i][1] += (w if w_of else 1.0) * x[2]
                wt_all += w if w_of else 1.0
            if not var or sum(t[0] + t[1] for t in tot) <= 0:
                continue
            vl = []
            for v in sorted(var.values(), key=lambda v: (-v["w"], -v["maps"])):
                d_ = max(v["wn"], 1e-12)
                vl.append({"p": round(v["w"] / ws, 4), "maps": v["maps"], "u": list(v["k"][0]), "r": list(v["k"][1]),
                           "ur": [[round(x[0] / d_), round(x[1] / d_)] if x[0] + x[1] > 0 else None for x in v["ur"]]})
            su = [[round(x[0] / max(wt_all, 1e-12)), round(x[1] / max(wt_all, 1e-12))] if x[0] + x[1] > 0 else None
                  for x in tot]
            out.append({"district_code": r.district_code, "key": key, "mandal_code": m, "variants": json.dumps(vl),
                        "seat_ur": json.dumps(su), "sum": ""})
    # per mandal: on how much of the district's maps does U (R) reach 1, 2, ... seats
    cnt = sp[sp["share"] >= min_share].groupby(["district_code", "map_no", "m", "k"])["ac_id"].nunique()
    for (d, m), x in cnt.groupby(level=["district_code", "m"]):
        ws = wsum.get(d) or 1.0
        res = {"u": {}, "r": {}}
        for (_, mp, _, k), nseat in x.items():
            res[k][str(int(nseat))] = res[k].get(str(int(nseat)), 0.0) + wt(d, mp) / ws
        out.append({"district_code": d, "key": "", "mandal_code": m, "variants": "", "seat_ur": "",
                    "sum": json.dumps({k: {n_: round(v, 4) for n_, v in sorted(o.items())} for k, o in res.items()})})
    return pd.DataFrame(out, columns=cols)
