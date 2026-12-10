"""T6.2 support: how mandals fall into seats across the simulated maps (batch summaries for the district page).

Every graph node carries its 2011 mandal code (671 mandals in present-day AP, each inside one district).
For every map we add up each mandal's population per assembly seat (AC); from that:
  * ac_mandals         - per map, per AC, per mandal: population, share of the seat, share of the mandal
  * mandal_seats       - per mandal across maps: P(kept whole), seats it is split over (mean/p05/p95),
                         P(its main seat is SC / ST)
  * mandal_pairs       - per district, per pair of mandals: P(same main seat)
  * district_overview  - per district: seats, mandals, mandals per seat, mandals kept whole (mean/p05/p95),
                         SC / ST seats (mean/p05/p95)
A mandal's "main seat" is the AC holding most of its people.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def p05(x) -> float:
    return float(np.percentile(x, 5))


def p95(x) -> float:
    return float(np.percentile(x, 95))


def seat_ids(assign: pd.DataFrame) -> pd.Series:
    """Same AC id as pc_grouping / reservation: '<district_code>-<seat 2 digits>'."""
    return assign["district_code"].astype(str) + "-" + assign["seat"].astype(int).map(lambda x: f"{x:02d}")


def ac_mandals(assign: pd.DataFrame, nodes: pd.DataFrame) -> pd.DataFrame:
    """assign: map_no, district_code, node_id, seat.  nodes: node_id, mandal_2011_code, total_population."""
    a = assign[["map_no", "district_code", "node_id", "seat"]].copy()
    a["ac_id"] = seat_ids(a)
    a = a.merge(nodes[["node_id", "mandal_2011_code", "total_population"]], on="node_id", how="left")
    if a["mandal_2011_code"].isna().any():
        raise ValueError("Some map nodes are missing from graph_nodes (re-run ingest / ensemble)")
    am = (a.groupby(["map_no", "district_code", "ac_id", "mandal_2011_code"], as_index=False)["total_population"].sum()
          .rename(columns={"mandal_2011_code": "mandal_code", "total_population": "population"}))
    am["share_of_seat"] = am["population"] / am.groupby(["map_no", "ac_id"])["population"].transform("sum")
    am["share_of_mandal"] = am["population"] / am.groupby(["map_no", "mandal_code"])["population"].transform("sum")
    return am


def main_seats(am: pd.DataFrame) -> pd.DataFrame:
    """Per map and mandal: the AC with most of its people, and how many ACs it touches (populated pieces only)."""
    live = am[am["population"] > 0]
    idx = live.sort_values(["map_no", "mandal_code", "population", "ac_id"],
                           ascending=[True, True, False, True]).drop_duplicates(["map_no", "mandal_code"])
    pieces = live.groupby(["map_no", "mandal_code"]).size().rename("seats").reset_index()
    return idx[["map_no", "district_code", "mandal_code", "ac_id"]].merge(pieces, on=["map_no", "mandal_code"])


def mandal_seats(ms: pd.DataFrame, category: pd.DataFrame | None, info: pd.DataFrame) -> pd.DataFrame:
    """ms from main_seats; category: map_no, ac_id, category; info: mandal_code, mandal_name, population, sc, st."""
    if category is not None and len(category):
        ms = ms.merge(category[["map_no", "ac_id", "category"]], on=["map_no", "ac_id"], how="left")
    else:
        ms = ms.assign(category=None)
    g = ms.groupby(["district_code", "mandal_code"])
    out = g.agg(p_kept_whole=("seats", lambda s: float((s == 1).mean())), seats_mean=("seats", "mean"),
                seats_p05=("seats", p05), seats_p95=("seats", p95),
                p_main_seat_sc=("category", lambda c: float((c == "SC").mean())),
                p_main_seat_st=("category", lambda c: float((c == "ST").mean()))).reset_index()
    out = out.merge(info, on="mandal_code", how="left")
    out["sc_share"] = out["sc"] / out["population"].where(out["population"] > 0)
    out["st_share"] = out["st"] / out["population"].where(out["population"] > 0)
    return out.drop(columns=["sc", "st"])


def mandal_pairs(ms: pd.DataFrame, min_p: float = 0.0) -> pd.DataFrame:
    """P(two mandals of the same district share a main seat), over all maps. Pairs never together are omitted."""
    n_maps = ms["map_no"].nunique()
    x = ms[["map_no", "district_code", "ac_id", "mandal_code"]]
    j = x.merge(x, on=["map_no", "district_code", "ac_id"], suffixes=("_a", "_b"))
    j = j[j["mandal_code_a"] < j["mandal_code_b"]]
    p = (j.groupby(["district_code", "mandal_code_a", "mandal_code_b"]).size() / n_maps).rename("p_same_seat")
    p = p.reset_index()
    return p[p["p_same_seat"] > min_p].reset_index(drop=True)


def district_overview(am: pd.DataFrame, ms: pd.DataFrame, category: pd.DataFrame | None) -> pd.DataFrame:
    per = ms.groupby(["map_no", "district_code"]).agg(mandals=("mandal_code", "nunique"),
                                                      kept_whole=("seats", lambda s: int((s == 1).sum())))
    per["seats"] = am.groupby(["map_no", "district_code"])["ac_id"].nunique()
    if category is not None and len(category):
        c = category.copy()
        c["district_code"] = c["ac_id"].str.rsplit("-", n=1).str[0]
        cc = c.groupby(["map_no", "district_code", "category"]).size().unstack(fill_value=0)
        per = per.join(cc.reindex(columns=["SC", "ST"], fill_value=0)).fillna(0)
    else:
        per["SC"], per["ST"] = np.nan, np.nan
    per = per.reset_index()
    g = per.groupby("district_code")
    out = g.agg(maps=("map_no", "nunique"), seats=("seats", "max"), mandals=("mandals", "max"),
                kept_whole_mean=("kept_whole", "mean"), kept_whole_p05=("kept_whole", p05),
                kept_whole_p95=("kept_whole", p95), sc_seats_mean=("SC", "mean"), sc_seats_p05=("SC", p05),
                sc_seats_p95=("SC", p95), st_seats_mean=("ST", "mean"), st_seats_p05=("ST", p05),
                st_seats_p95=("ST", p95)).reset_index()
    out["mandals_per_seat"] = out["mandals"] / out["seats"]
    return out
