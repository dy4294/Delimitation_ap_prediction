"""Past results on every district set (analysis, not shown on the dashboard).

For every simulated map, each new Assembly seat gets the past Assembly votes of its mandals; a mandal split between
seats shares its votes by its adults (18+, Census 2011 estimate) in each seat - electors, not population (golden
rule 2). A seat is won by the side with more votes: party A against party B, where B may count its allies in the
years they fought together (config alliance_contested_together). Results are then summed per district SET (the same
sets as the Divisions tab, every set, not only the stored top 20): mean, min and max over the set's maps, because a
set fixes the mandal groups but not exactly how a split mandal is shared.

Neutral by construction: the same table gives both sides' seats. Past votes are a reference, not a forecast; the
Delimitation Commission does not use votes (project rule 8).
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from . import mandals as M

SIDE_B = ("TDP", "JSP", "BJP")


def seat_votes(assign: pd.DataFrame, nodes: pd.DataFrame, mvotes: pd.DataFrame,
               parties=("YSRCP", "TDP", "JSP", "BJP")) -> pd.DataFrame:
    """Votes per (map_no, district_code, ac_id, year, party), mandal votes shared by adults in each seat."""
    n = nodes[["node_id", "mandal_2011_code", "population_18plus_2011_est"]].copy()
    n["node_id"] = n["node_id"].astype(str)
    n["m"] = n["mandal_2011_code"].astype(str).str.split(".").str[0].str.zfill(5)
    n["ad"] = n["population_18plus_2011_est"].fillna(0.0).astype(float)
    a = assign[["map_no", "district_code", "node_id", "seat"]].copy()
    a["node_id"] = a["node_id"].astype(str)
    a["ac_id"] = M.seat_ids(a)
    a = a.merge(n[["node_id", "m", "ad"]], on="node_id", how="left")
    part = a.groupby(["map_no", "district_code", "ac_id", "m"], as_index=False)["ad"].sum()
    tot = part.groupby(["map_no", "m"])["ad"].transform("sum")
    part["w"] = np.where(tot > 0, part["ad"] / tot.where(tot > 0, 1.0), 0.0)
    v = mvotes[mvotes["election"] == "Assembly"].copy()
    v["m"] = v["mandal_code"].astype(str).str.split(".").str[0].str.zfill(5)
    v = v.melt(id_vars=["m", "year"], value_vars=[p for p in parties if p in v], var_name="party", value_name="votes")
    lost = set(v["m"]) - set(part["m"])
    if lost:                                     # votes of a mandal with no map units would vanish: say so
        import warnings
        warnings.warn(f"set_votes: {len(lost)} mandal(s) with votes but no map units: {sorted(lost)[:5]}")
    x = part.merge(v, on="m")
    x["votes"] = x["votes"].astype(float) * x["w"]
    return x.groupby(["map_no", "district_code", "ac_id", "year", "party"], as_index=False)["votes"].sum()


def seat_winners(sv: pd.DataFrame, ally_years, a: str = "YSRCP", b: str = "TDP") -> pd.DataFrame:
    """Per (map_no, district_code, ac_id, year): votes of side A, side B (B with its allies in ally_years), winner
    ('A', 'B', 'T' for an exact tie; None if neither side has votes there) and margin (A - B as a share of A + B)."""
    w = sv.pivot_table(index=["map_no", "district_code", "ac_id", "year"], columns="party", values="votes",
                       aggfunc="sum").reset_index()
    for p in SIDE_B + (a,):
        if p not in w:
            w[p] = 0.0
    w = w.fillna({p: 0.0 for p in SIDE_B + (a,)})
    ally = {int(y) for y in ally_years}
    w["va"] = w[a]
    w["vb"] = np.where(w["year"].astype(int).isin(ally), w[[q for q in SIDE_B]].sum(axis=1), w[b])
    ok = (w["va"] + w["vb"]) > 0
    w["winner"] = np.where(~ok, None, np.where(w["va"] > w["vb"], "A", np.where(w["va"] < w["vb"], "B", "T")))  # T = tie
    w["margin"] = np.where(ok, (w["va"] - w["vb"]) / (w["va"] + w["vb"]).where(ok, 1.0), np.nan)
    return w[["map_no", "district_code", "ac_id", "year", "va", "vb", "winner", "margin"]]


def rank_sets(am: pd.DataFrame, winners: pd.DataFrame, weights: pd.DataFrame | None, cat: pd.DataFrame | None,
              min_share: float = 0.10, close: float = 0.01, years=(2014, 2019, 2024)) -> pd.DataFrame:
    """Every district set with side A / side B seats per year (mean, min, max over the set's maps), close seats
    (|margin| < close; pass config vote_quality.close_margin), mean SC / ST seats, split mandals, the number of
    sets tied with it on side A's total (tie_band) and their combined p_sop, and rank_a: the set's rank in its district by side A's mean seats summed
    over the years (ties: latest year, then the set's chance p_sop). One row per set."""
    sets = M.district_sets(am, weights, min_share, top=10 ** 6, cat=cat, with_maps=True)
    win = winners.set_index(["map_no", "ac_id", "year"])
    rows = []
    for r in sets.itertuples(index=False):
        maps = json.loads(r.map_list)
        acs_by_map = json.loads(r.map_acs)
        d = {"district_code": r.district_code, "option": int(r.option), "p": float(r.p), "p_sop": float(r.p_sop),
             "maps": int(r.maps), "n_sets": int(r.n_sets), "seats": len(json.loads(r.seats)),
             "groups": "|".join(s["codes"] for s in json.loads(r.seats)), "example_map": int(r.example_map),
             "split_mandals": len({t.rstrip("*") for s in json.loads(r.seats) for t in s["codes"].split(";")
                                   if t.endswith("*")})}
        seats_js = json.loads(r.seats)
        yw = [[0.0] * len(years) for _ in seats_js]          # per seat: share of the set's maps won by side A, per year
        for yi, y in enumerate(years):
            A, B, C = [], [], []
            for mp, acs in zip(maps, acs_by_map):
                k = [(mp, ac, y) for ac in acs]
                got = win.reindex(k)
                won = got["winner"].eq("A").to_numpy()
                for i in range(min(len(won), len(yw))):
                    yw[i][yi] += won[i] / len(maps)
                A.append(int(won.sum()))
                B.append(int(got["winner"].eq("B").sum()))
                C.append(int((got["margin"].abs() < close).sum()))
            d[f"a_{y}"], d[f"a_{y}_min"], d[f"a_{y}_max"] = float(np.mean(A)), min(A), max(A)
            d[f"b_{y}"] = float(np.mean(B))
            d[f"close_{y}"] = float(np.mean(C))
        safe, back = [], []                                   # per map: A won all years / A won the middle, lost the last
        for mp, acs in zip(maps, acs_by_map):
            g = [win.reindex([(mp, ac, y) for ac in acs])["winner"].eq("A").to_numpy() for y in years]
            safe.append(int(np.logical_and.reduce(g).sum()))
            back.append(int((g[-2] & ~g[-1]).sum()) if len(years) >= 2 else 0)
        d["a_safe"], d["a_won_prev_lost_last"] = float(np.mean(safe)), float(np.mean(back))
        for i, st in enumerate(seats_js):
            st["yw"] = [round(v, 3) for v in yw[i]]
        d["seats_json"] = json.dumps(seats_js)
        if cat is not None and len(cat):
            c_ = cat[cat["map_no"].isin(maps) & cat["ac_id"].isin({a for acs in acs_by_map for a in acs})]
            per = c_.groupby("map_no")["category"].agg(lambda s: (int((s == "SC").sum()), int((s == "ST").sum())))
            d["sc"] = float(np.mean([v[0] for v in per])) if len(per) else np.nan
            d["st"] = float(np.mean([v[1] for v in per])) if len(per) else np.nan
        d["map_list"] = json.dumps([int(m) for m in maps])
        rows.append(d)
    out = pd.DataFrame(rows)
    if out.empty:
        return out
    out["a_total"] = out[[f"a_{y}" for y in years]].sum(axis=1)
    out["b_total"] = out[[f"b_{y}" for y in years]].sum(axis=1)
    out = out.sort_values(["district_code", "a_total", f"a_{years[-1]}", "p_sop"], ascending=[True, False, False, False])
    out["rank_a"] = out.groupby("district_code").cumcount() + 1
    key = out["a_total"].round(6)
    out["tie_band"] = out.groupby(["district_code", key])["option"].transform("count")
    out["tie_band_p_sop"] = out.groupby(["district_code", key])["p_sop"].transform("sum")
    return out.reset_index(drop=True)
