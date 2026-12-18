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

import math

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


# ---------------------------------------------------------------- F21 town integrity and city seats (2026-12-17)
def node_town(nodes: pd.DataFrame, unit_node: pd.DataFrame, units: pd.DataFrame, ward_node: pd.DataFrame,
              town_node_share: float) -> pd.Series:
    """node_id -> town key (census_code of a Census 2011 town) or None (rural block).

    A city ward block belongs to its town (the census_code of its parent unit, so the parts of one town in several
    mandals or districts are one town). Any other block belongs to the town holding at least `town_node_share` of
    its people. units: unit_id, unit_type ('Town' / 'Village'), census_code, total_population."""
    if not 0 < town_node_share <= 1:
        raise ValueError("town_node_share must be in (0, 1]")
    u = units[["unit_id", "unit_type", "census_code", "total_population"]]
    idx = nodes["node_id"].drop_duplicates()
    out = pd.Series([None] * len(idx), index=idx, dtype=object)
    w = ward_node.merge(u[["unit_id", "census_code"]], left_on="parent_unit_id", right_on="unit_id")
    on = out.index.isin(w["node_id"])
    out.loc[on] = w.drop_duplicates("node_id").set_index("node_id")["census_code"].reindex(out.index[on]).astype(str).values
    t = unit_node[unit_node["method"] != "SPLIT_TO_WARDS"] if "method" in unit_node else unit_node
    t = t.merge(u[u["unit_type"].astype(str).str.title() == "Town"], on="unit_id")
    if len(t):
        tp = t.groupby(["node_id", "census_code"])["total_population"].sum().reset_index()
        top = tp.sort_values("total_population", ascending=False).drop_duplicates("node_id").set_index("node_id")
        npop = nodes.drop_duplicates("node_id").set_index("node_id")["total_population"].astype(float)
        share = top["total_population"] / npop.reindex(top.index).where(lambda s: s > 0)
        keep = top.index[(share >= town_node_share).fillna(False).to_numpy()]
        keep = [k for k in keep if k in out.index and pd.isna(out.get(k))]
        out.loc[keep] = top.loc[keep, "census_code"].astype(str).values
    return out.where(out.notna(), None).rename("town")


def map_city_metrics(assign: pd.DataFrame, pop: pd.Series, town: pd.Series, cities: set, quota_of: dict,
                     tolerance: float, city_seat_share: float,
                     possible_by: str = "average_seat") -> tuple[pd.DataFrame, pd.DataFrame]:
    """Per map (state): city_seats (seats with >= city_seat_share of their people in one town), mixed_city_seats
    (holding city people, but not a city seat), cities_split_beyond_min, excess_pieces, city_seats_possible (the most
    a city can hold: its people / the smallest legal seat, rounded down).
    And per map and city: pieces (seats holding any of its people), min_pieces = ceil(people / largest legal seat),
    own_seats (city seats of this city). assign: map_no, district_code, node_id, seat. cities: town keys of the
    ward-split towns (small towns are one block and never split)."""
    a = assign[["map_no", "district_code", "node_id", "seat"]].copy()
    a["ac"] = a["district_code"].astype(str) + "-" + a["seat"].astype(str)
    a["p"] = a["node_id"].map(pop).fillna(0.0).astype(float)
    a["t"] = a["node_id"].map(town)
    seat_pop = a.groupby(["map_no", "ac"])["p"].sum()
    tp = a[a["t"].notna()].groupby(["map_no", "ac", "t"])["p"].sum()
    top = tp.groupby(level=[0, 1]).max()
    top_t = tp.groupby(level=[0, 1]).idxmax().map(lambda k: k[2])
    top_share = (top / seat_pop).reindex(seat_pop.index).fillna(0.0)
    city_p = a[a["t"].isin(cities)].groupby(["map_no", "ac"])["p"].sum().reindex(seat_pop.index).fillna(0.0)
    city_seat = top_share >= city_seat_share
    if possible_by == "smallest_seat":                            # count city seats over the same cities as possible
        city_seat &= top_t.reindex(seat_pop.index).isin(cities)
    mixed = (city_p > 0) & ~city_seat
    c = a[a["t"].isin(cities) & (a["p"] > 0)]
    first = c[c["map_no"] == c["map_no"].min()]
    cpop = first.groupby("t")["p"].sum()
    cdist = first.groupby("t")["district_code"].agg(lambda s: s.mode().iat[0])
    min_pieces = {t: max(1, math.ceil(cpop[t] / (quota_of[cdist[t]] * (1 + tolerance)) - 1e-9)) for t in cpop.index}
    # city seats possible: 'average_seat' = people / average seat (scenarios up to alt_urban); 'smallest_seat' = the
    # most the +/-tolerance allows, people / (average seat x (1 - tolerance)) (alt_urban_now: merged cities are
    # larger, and a city of 3.85 average seats can hold 4 city seats)
    size = (1 - tolerance) if possible_by == "smallest_seat" else 1.0
    possible = int(sum(math.floor(cpop[t] / (quota_of[cdist[t]] * size) + 1e-9) for t in cpop.index))
    pieces = c.groupby(["map_no", "t"])["ac"].nunique()
    excess = pieces - pieces.index.get_level_values("t").map(min_pieces).to_numpy()
    maps = sorted(a["map_no"].unique())
    state = pd.DataFrame({
        "map_no": maps,
        "city_seats": city_seat.groupby(level=0).sum().reindex(maps, fill_value=0).to_numpy(),
        "mixed_city_seats": mixed.groupby(level=0).sum().reindex(maps, fill_value=0).to_numpy(),
        "cities_split_beyond_min": (excess > 0).groupby(level=0).sum().reindex(maps, fill_value=0).to_numpy(),
        "excess_pieces": excess.clip(lower=0).groupby(level=0).sum().reindex(maps, fill_value=0).to_numpy(),
        "city_seats_possible": possible})
    own = top_t[city_seat.reindex(top_t.index).fillna(False).to_numpy()]
    own = pd.DataFrame({"map_no": own.index.get_level_values(0), "town": own.values}) \
        .groupby(["map_no", "town"]).size().rename("own_seats").reset_index()
    city = pieces.rename("pieces").reset_index().rename(columns={"t": "town"}) \
        .merge(own, on=["map_no", "town"], how="left").fillna({"own_seats": 0})
    city["min_pieces"] = city["town"].map(min_pieces)
    city["population"] = city["town"].map(cpop)
    city["district_code"] = city["town"].map(cdist)
    city["quotas"] = city["population"] / city["district_code"].map(quota_of)
    return state, city


def summarise_city(state: pd.DataFrame, city: pd.DataFrame, names: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """mean / p05 / p95 across maps (golden rule 5): one row per state metric; one row per city."""
    rows = []
    for col in [c for c in state.columns if c != "map_no"]:
        x = state[col].to_numpy(dtype=float)
        rows.append({"metric": col, "mean": float(x.mean()), "p05": float(np.quantile(x, .05)),
                     "p95": float(np.quantile(x, .95)), "maps": len(x)})
    g = city.groupby("town")
    per = g.agg(population=("population", "first"), district_code=("district_code", "first"),
                quotas=("quotas", "first"), min_pieces=("min_pieces", "first"), maps=("map_no", "nunique"),
                pieces=("pieces", "mean"), own_seats=("own_seats", "mean")).reset_index()
    for col in ("pieces", "own_seats"):
        q = g[col].quantile([.05, .95]).unstack()
        per[f"{col}_p05"], per[f"{col}_p95"] = per["town"].map(q[0.05]), per["town"].map(q[0.95])
    per["split_beyond_min"] = per["town"].map(g.apply(lambda d: float((d["pieces"] > d["min_pieces"]).mean())))
    per["name"] = per["town"].map(names).fillna(per["town"])
    return pd.DataFrame(rows), per.sort_values("population", ascending=False).reset_index(drop=True)
