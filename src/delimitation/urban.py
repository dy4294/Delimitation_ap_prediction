"""F20: urban / rural mix of the new seats (Census 2011 Rural/Urban flag).

Plain words (docs/FORMULAS.md, F20):
- A block's urban population = people in Census 2011 towns (statutory and census towns, TRU = "Urban").
  A town ward that became its own block (big cities) is all urban.
- A seat's urban share = urban people in its blocks / all people in its blocks (population, never electors).
- Seat type: Rural below `urban_rural_cut`, Urban at or above `urban_urban_cut`, Semi-urban in between
  (towns combined with villages). Cut-offs live in config, status ASSUMED.
- Every number is summarised across the simulated maps: mean and 5th / 95th percentile; raw draws are not stored.

Functions are pure (DataFrames in, DataFrames out); the `urban` stage in pipeline.py reads and writes the files.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

TYPES = ("Rural", "Semi-urban", "Urban")


def node_urban_population(nodes: pd.DataFrame, unit_node: pd.DataFrame, units: pd.DataFrame) -> pd.Series:
    """Urban people per graph node.

    nodes: node_id, kind, total_population.  unit_node: unit_id, node_id, method.  units: unit_id, rural_urban,
    total_population. Town units split into ward nodes (method SPLIT_TO_WARDS) are counted in their WARD nodes,
    which are all urban; the rest of the town's old node keeps only its unsplit units (as ingest_boundaries does).
    Returns node_id -> urban people, for every node (0 where none); never above the node's population."""
    u = units[["unit_id", "rural_urban", "total_population"]].merge(unit_node[["unit_id", "node_id", "method"]],
                                                                    on="unit_id")
    u = u[(u["rural_urban"].astype(str).str.strip().str.title() == "Urban") & (u["method"] != "SPLIT_TO_WARDS")]
    urb = u.groupby("node_id")["total_population"].sum()
    tot = nodes.drop_duplicates("node_id").set_index("node_id")["total_population"].astype(float)
    out = urb.reindex(tot.index).fillna(0.0).astype(float)
    is_ward = nodes["kind"].eq("WARD") if "kind" in nodes.columns else nodes["node_id"].astype(str).str.startswith("W")
    wards = set(nodes.loc[is_ward, "node_id"])
    out.loc[out.index.isin(wards)] = tot[tot.index.isin(wards)]
    if (out > tot + 0.5).any():
        bad = list(out[out > tot + 0.5].index[:5])
        raise AssertionError(f"Urban population above node population for {bad}")
    return out.rename("urban_population")


def seat_type(share, rural_cut: float, urban_cut: float):
    """Urban share -> 'Rural' / 'Semi-urban' / 'Urban' (works on a number or a Series)."""
    if not 0 < rural_cut < urban_cut <= 1:
        raise ValueError("Need 0 < urban_rural_cut < urban_urban_cut <= 1")
    if isinstance(share, pd.Series):
        return pd.Series(np.select([share < rural_cut, share < urban_cut], ["Rural", "Semi-urban"], "Urban"),
                         index=share.index)
    return "Rural" if share < rural_cut else ("Semi-urban" if share < urban_cut else "Urban")


def map_seat_urban(assign: pd.DataFrame, pop: pd.Series, urban: pd.Series) -> pd.DataFrame:
    """Per map and seat: population, urban population, urban share.
    assign: map_no, district_code, node_id, seat. Returns map_no, ac_id, district_code, population, urban_population,
    urban_share (ac_id as in pc_grouping / reservation: '<district_code>-<seat 2 digits>')."""
    a = assign[["map_no", "district_code", "node_id", "seat"]].copy()
    a["ac_id"] = a["district_code"].astype(str) + "-" + a["seat"].astype(int).map(lambda x: f"{x:02d}")
    a["population"] = a["node_id"].map(pop).fillna(0.0)
    a["urban_population"] = a["node_id"].map(urban).fillna(0.0)
    s = a.groupby(["map_no", "ac_id", "district_code"], as_index=False)[["population", "urban_population"]].sum()
    s["urban_share"] = np.where(s["population"] > 0, s["urban_population"] / s["population"].where(s["population"] > 0, 1), 0.0)
    return s


def _q(x: pd.Series, q: float) -> float:
    return float(np.quantile(x.to_numpy(dtype=float), q)) if len(x) else float("nan")


def seat_urban(track: pd.DataFrame, per_map: pd.DataFrame, shown: pd.DataFrame,
               rural_cut: float, urban_cut: float) -> pd.DataFrame:
    """Per seat of the shown map: urban share there, and across every map that holds its core block.

    track: ac_id, map_no, seat_m (mandals.seat_track).  per_map: map_seat_urban output.  shown: ac_id, map_no (the
    shown map of each seat). Returns ac_id, district_code, urban_share, urban_population, seat_type (shown map),
    urban_share_mean / _p05 / _p95, p_rural, p_semi_urban, p_urban (shares of the maps), maps."""
    pm = per_map.rename(columns={"ac_id": "seat_m"})
    j = track[["ac_id", "map_no", "seat_m"]].merge(pm[["map_no", "seat_m", "urban_share"]], on=["map_no", "seat_m"])
    j["type"] = seat_type(j["urban_share"], rural_cut, urban_cut)
    g = j.groupby("ac_id")
    out = pd.DataFrame({"urban_share_mean": g["urban_share"].mean(),
                        "urban_share_p05": g["urban_share"].apply(lambda x: _q(x, .05)),
                        "urban_share_p95": g["urban_share"].apply(lambda x: _q(x, .95)),
                        "maps": g.size()})
    for t, col in zip(TYPES, ("p_rural", "p_semi_urban", "p_urban")):
        out[col] = j.assign(h=j["type"].eq(t)).groupby("ac_id")["h"].mean()
    sh = shown[["ac_id", "map_no"]].merge(per_map, on=["ac_id", "map_no"])[
        ["ac_id", "district_code", "population", "urban_population", "urban_share"]]
    sh["seat_type"] = seat_type(sh["urban_share"], rural_cut, urban_cut)
    return sh.merge(out.reset_index(), on="ac_id", how="left")


def urban_mix(per_map: pd.DataFrame, cats: pd.DataFrame | None, rural_cut: float, urban_cut: float,
              shown_map: dict | None = None) -> pd.DataFrame:
    """Seats by type, per scope (state and every district), summarised across maps.

    per_map: map_seat_urban output. cats: map_no, ac_id, category (SC / ST / GEN) and deviation (optional).
    shown_map: district_code -> map_no of the shown map (its counts are reported as seats_shown).
    One row per scope x type: scope ('state' or district code), seat_type, seats_mean / _p05 / _p95, seats_shown,
    avg_population (mean seat population of that type, averaged over maps), avg_deviation (vs the state average
    seat, same averaging), sc_mean, st_mean (reserved seats of that type), plus the scope's urban_share
    (urban people / people, the same on every map) and maps."""
    d = per_map.copy()
    d["seat_type"] = seat_type(d["urban_share"], rural_cut, urban_cut)
    ideal = d.groupby("map_no")["population"].sum().mean() / d.groupby("map_no").size().mean()
    d["deviation"] = d["population"] / ideal - 1
    if cats is not None and len(cats):
        d = d.merge(cats[["map_no", "ac_id", "category"]], on=["map_no", "ac_id"], how="left")
    else:
        d["category"] = None
    rows = []
    for scope, part in [("state", d)] + [(c, p) for c, p in d.groupby("district_code")]:
        maps = sorted(part["map_no"].unique())
        share = float(part[part["map_no"] == maps[0]]["urban_population"].sum()
                      / max(part[part["map_no"] == maps[0]]["population"].sum(), 1))
        for t in TYPES:
            x = part[part["seat_type"] == t]
            cnt = x.groupby("map_no").size().reindex(maps, fill_value=0)
            sc = x[x["category"] == "SC"].groupby("map_no").size().reindex(maps, fill_value=0)
            st = x[x["category"] == "ST"].groupby("map_no").size().reindex(maps, fill_value=0)
            pop = x.groupby("map_no")["population"].mean()
            dev = x.groupby("map_no")["deviation"].mean()
            if scope == "state":
                shown_n = (sum(int(((x["district_code"] == dc) & (x["map_no"] == m)).sum())
                               for dc, m in shown_map.items()) if shown_map else None)
            else:
                m = (shown_map or {}).get(scope)
                shown_n = int((x["map_no"] == m).sum()) if m is not None else None
            rows.append({"scope": scope, "seat_type": t, "seats_mean": float(cnt.mean()),
                         "seats_p05": _q(cnt, .05), "seats_p95": _q(cnt, .95), "seats_shown": shown_n,
                         "avg_population": float(pop.mean()) if len(pop) else None,
                         "avg_deviation": float(dev.mean()) if len(dev) else None,
                         "sc_mean": float(sc.mean()), "st_mean": float(st.mean()),
                         "urban_share": share, "maps": len(maps)})
    return pd.DataFrame(rows)
