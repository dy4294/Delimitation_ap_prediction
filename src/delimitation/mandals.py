"""T6.2 support: how mandals fall into seats across the simulated maps (batch summaries for the district page).

Every graph node carries its 2011 mandal code (671 mandals in present-day AP, each inside one district).
For every map we add up each mandal's population per assembly seat (AC); from that:
  * ac_mandals         - per map, per AC, per mandal: population, share of the seat, share of the mandal
  * mandal_seats       - per mandal across maps: P(kept whole), seats it is split over (mean/p05/p95),
                         P(its main seat is SC / ST)
  * mandal_pairs       - per district, per pair of mandals: P(same main seat)
  * district_overview  - per district: seats, mandals, mandals per seat, mandals kept whole (mean/p05/p95),
                         SC / ST seats (mean/p05/p95)
  predicted_seats      - the most typical statewide map (the one that agrees most with how often each pair of
                         mandals shares a seat across all maps, summed over districts): its seats, mandals, how often that exact mandal
                         grouping appears as a seat, and (with mandal_votes) past vote shares with a 5-95% range
A mandal's "main seat" is the AC holding most of its people.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def p05(x) -> float:
    x = np.asarray(x, dtype=float)
    return float(np.nanpercentile(x, 5)) if np.isfinite(x).any() else float("nan")


def p95(x) -> float:
    x = np.asarray(x, dtype=float)
    return float(np.nanpercentile(x, 95)) if np.isfinite(x).any() else float("nan")


def seat_ids(assign: pd.DataFrame) -> pd.Series:
    """Same AC id as pc_grouping / reservation: '<district_code>-<seat 2 digits>'."""
    return assign["district_code"].astype(str) + "-" + assign["seat"].astype(int).map(lambda x: f"{x:02d}")


def ac_mandals(assign: pd.DataFrame, nodes: pd.DataFrame) -> pd.DataFrame:
    """assign: map_no, district_code, node_id, seat.  nodes: node_id, mandal_2011_code, total_population."""
    a = assign[["map_no", "district_code", "node_id", "seat"]].copy()
    a["ac_id"] = seat_ids(a)
    adults = "population_18plus_2011_est" if "population_18plus_2011_est" in nodes else "total_population"
    a = a.merge(nodes[["node_id", "mandal_2011_code", "total_population"]
                      + ([adults] if adults != "total_population" else [])], on="node_id", how="left")
    if a["mandal_2011_code"].isna().any():
        raise ValueError("Some map nodes are missing from graph_nodes (re-run ingest / ensemble)")
    a["adults"] = a[adults]
    am = (a.groupby(["map_no", "district_code", "ac_id", "mandal_2011_code"], as_index=False)[["total_population",
                                                                                               "adults"]].sum()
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


# ---------------------------------------------------------------------- predicted seats
def representative_maps(ms: pd.DataFrame, pairs: pd.DataFrame) -> pd.DataFrame:
    """The statewide map whose seats agree most with the ensemble: score = sum over mandal pairs sharing a main seat
    of (2p - 1), p = share of all maps where that pair shares a seat, summed over districts. Ties -> lowest map
    number. Returns one row per district (same map_no everywhere) with that district's score."""
    p = pairs.set_index(["district_code", "mandal_code_a", "mandal_code_b"])["p_same_seat"]
    x = ms[["map_no", "district_code", "ac_id", "mandal_code"]]
    j = x.merge(x, on=["map_no", "district_code", "ac_id"], suffixes=("_a", "_b"))
    j = j[j["mandal_code_a"] < j["mandal_code_b"]]
    j["score"] = 2 * p.reindex(pd.MultiIndex.from_frame(j[["district_code", "mandal_code_a", "mandal_code_b"]])
                                ).fillna(0).to_numpy() - 1
    sc = j.groupby(["district_code", "map_no"])["score"].sum()
    all_maps = ms[["district_code", "map_no"]].drop_duplicates().set_index(["district_code", "map_no"])
    sc = sc.reindex(all_maps.index, fill_value=0.0).reset_index()
    # ONE statewide map: reservation (statewide SC/ST counts) and Lok Sabha seats are decided per statewide map,
    # so districts must not be taken from different maps
    total = sc.groupby("map_no")["score"].sum().sort_index()
    best_map = int(total.idxmax())                   # idxmax on a sorted index: ties -> lowest map number
    return sc[sc["map_no"] == best_map][["district_code", "map_no", "score"]].reset_index(drop=True)


def seat_keys(am: pd.DataFrame, ms: pd.DataFrame) -> pd.DataFrame:
    """Per map and seat: the sorted mandals whose main seat it is (or '~<mandal>' for a seat made only of parts)."""
    core = ms.groupby(["map_no", "ac_id"])["mandal_code"].agg(lambda s: "+".join(sorted(s)))
    big = (am.sort_values("population", ascending=False).drop_duplicates(["map_no", "ac_id"])
           .set_index(["map_no", "ac_id"])["mandal_code"])
    k = big.rename("anchor").to_frame().join(core.rename("key"))
    k["key"] = k["key"].fillna("~" + k["anchor"])
    return k.reset_index()


def seat_votes(am: pd.DataFrame, mv: pd.DataFrame, parties: list[str]) -> pd.DataFrame:
    """Past votes per map and seat: each mandal's votes shared over its pieces by estimated adults (elector proxy).
    Returns map_no, ac_id, year, election, valid_votes, <parties>, share_<party>."""
    cols = [p for p in parties if p in mv.columns] + ["OTHER_PARTIES", "valid_votes"]
    if "election" not in mv.columns:
        mv = mv.assign(election="Assembly")
    w = am[["map_no", "ac_id", "mandal_code", "adults"]].copy()
    w["w"] = w["adults"] / w.groupby(["map_no", "mandal_code"])["adults"].transform("sum").where(lambda s: s > 0)
    x = w.dropna(subset=["w"]).merge(mv[["year", "election", "mandal_code"] + cols], on="mandal_code")
    for c in cols:
        x[c] = x[c] * x["w"]
    out = x.groupby(["map_no", "ac_id", "year", "election"])[cols].sum().reset_index()
    for p in cols[:-1]:
        out[f"share_{p}"] = out[p] / out["valid_votes"].where(out["valid_votes"] > 0)
    return out


def predicted_seats(am: pd.DataFrame, ms: pd.DataFrame, rep: pd.DataFrame, category: pd.DataFrame | None,
                    names: dict) -> pd.DataFrame:
    """Seats of each district's representative map, with mandals and how often the same grouping appears."""
    keys = seat_keys(am, ms)
    keys["district_code"] = keys["ac_id"].str.rsplit("-", n=1).str[0]
    n_maps = keys.groupby("district_code")["map_no"].nunique()
    freq = keys.groupby(["district_code", "key"])["map_no"].nunique().rename("maps_with_grouping").reset_index()
    sel = keys.merge(rep[["district_code", "map_no"]], on=["district_code", "map_no"]).merge(
        freq, on=["district_code", "key"])
    sel["p_grouping"] = sel["maps_with_grouping"] / sel["district_code"].map(n_maps)
    pieces = am.merge(rep[["district_code", "map_no"]], on=["district_code", "map_no"])
    pieces = pieces.sort_values(["ac_id", "population"], ascending=[True, False])
    pieces["piece"] = [names.get(m, m) + ("" if f > 0.999 else f" ({f:.0%})")
                       for m, f in zip(pieces["mandal_code"], pieces["share_of_mandal"])]
    txt = pieces.groupby("ac_id").agg(population=("population", "sum"), mandals=("piece", "; ".join),
                                      mandal_codes=("mandal_code", lambda s: ";".join(s)),
                                      whole_mandals=("share_of_mandal", lambda f: int((f > 0.999).sum())),
                                      mandal_parts=("share_of_mandal", lambda f: int((f <= 0.999).sum())))
    out = sel.merge(txt.reset_index(), on="ac_id")
    if category is not None and len(category):
        out = out.merge(category, on=["map_no", "ac_id"], how="left")
    return out.drop(columns=["key"])


def predicted_seat_votes(sv: pd.DataFrame, pred: pd.DataFrame, ms: pd.DataFrame, parties: list[str]) -> pd.DataFrame:
    """Long table: per predicted seat, year and party, the share on the predicted map plus a 5-95% range across all
    maps (share of the seat that holds the predicted seat's largest mandal on each map)."""
    shares = [c for c in sv.columns if c.startswith("share_")]
    on_rep = pred[["district_code", "map_no", "ac_id", "anchor"]].merge(sv, on=["map_no", "ac_id"])
    long = on_rep.melt(id_vars=["district_code", "ac_id", "anchor", "year", "election", "valid_votes"],
                       value_vars=shares, var_name="party", value_name="share")
    anchor_seat = ms[["map_no", "mandal_code", "ac_id"]].rename(columns={"mandal_code": "anchor", "ac_id": "seat_m"})
    across = (pred[["ac_id", "anchor"]].merge(anchor_seat, on="anchor")
              .merge(sv.rename(columns={"ac_id": "seat_m"}), on=["map_no", "seat_m"]))
    across = across.melt(id_vars=["ac_id", "year", "election"], value_vars=shares, var_name="party", value_name="s")
    rng = across.groupby(["ac_id", "year", "election", "party"])["s"].agg(share_p05=p05, share_p95=p95,
                                                                           share_mean="mean")
    out = long.merge(rng.reset_index(), on=["ac_id", "year", "election", "party"], how="left")
    out["party"] = out["party"].str.replace("share_", "", regex=False)
    return out.drop(columns=["anchor"])


# ---------------------------------------------------------------------- map page: records and moves
def party_record(votes: pd.DataFrame, key: list[str], parties: list[str]) -> pd.DataFrame:
    """Per key (e.g. mandal_code) x election type x party: in how many years the party WON (most votes among the
    named parties) and had a MAJORITY (over half of valid votes), which years, and its share each year.
    `votes` has key columns, year, election, valid_votes and <party> vote columns."""
    v = votes.copy()
    if "election" not in v.columns:
        v["election"] = "Assembly"
    named = [p for p in parties if p in v.columns]
    v = v[v["valid_votes"] > 0]
    v["winner"] = v[named].idxmax(axis=1).where(v[named].max(axis=1) > 0)
    rows = []
    for p in named:
        x = v[key + ["year", "election", "winner", "valid_votes", p]].copy()
        x["won"] = x["winner"] == p
        x["majority"] = x[p] / x["valid_votes"] > 0.5
        x["share"] = x[p] / x["valid_votes"]
        g = x.groupby(key + ["election"])
        r = g.agg(years=("year", "nunique"), wins=("won", "sum"), majorities=("majority", "sum")).reset_index()
        r["years_won"] = g.apply(lambda d: ", ".join(str(y) for y in sorted(d.loc[d["won"], "year"])),
                                 include_groups=False).to_numpy()
        r["years_majority"] = g.apply(lambda d: ", ".join(str(y) for y in sorted(d.loc[d["majority"], "year"])),
                                      include_groups=False).to_numpy()
        wide = x.pivot_table(index=key + ["election"], columns="year", values="share", aggfunc="first")
        wide.columns = [f"share_{c}" for c in wide.columns]
        r = r.merge(wide.reset_index(), on=key + ["election"], how="left")
        r.insert(len(key), "party", p)
        rows.append(r)
    out = pd.concat(rows, ignore_index=True)
    out["wins"] = out["wins"].astype(int)
    out["majorities"] = out["majorities"].astype(int)
    return out


def node_seats(assign: pd.DataFrame, rep: pd.DataFrame) -> pd.DataFrame:
    """node_id -> seat of the predicted (statewide representative) map."""
    a = assign.merge(rep[["district_code", "map_no"]], on=["district_code", "map_no"])
    return a.assign(predicted_seat=seat_ids(a))[["node_id", "district_code", "predicted_seat"]]


def current_to_new(ns: pd.DataFrame, nodes: pd.DataFrame, names: dict, ac_names: dict,
                   city_of: dict | None = None) -> pd.DataFrame:
    """Per 2008 assembly constituency: which predicted seats its people move to (population, share, mandals).
    City ward blocks have no 2008 constituency in the census (no ward -> constituency link); they are listed per city
    as 'city wards: <town>' (city_of: node_id -> town name)."""
    city_of = city_of or {}
    n = nodes[["node_id", "ac_2008_no", "mandal_2011_code", "total_population"]].merge(ns, on="node_id")
    n["mandal_code"] = n["mandal_2011_code"].astype(str).str.zfill(5)
    n["ac_2008"] = [f"{int(a)}" if pd.notna(a) else f"city wards: {city_of.get(nid, 'unknown')}"
                    for a, nid in zip(n["ac_2008_no"], n["node_id"])]
    g = n.groupby(["ac_2008", "district_code", "predicted_seat"])
    out = g.agg(population=("total_population", "sum"), blocks=("node_id", "size"),
                mandal_codes=("mandal_code", lambda s: ";".join(sorted(set(s))))).reset_index()
    out["mandals"] = out["mandal_codes"].map(lambda s: ", ".join(names.get(m, m) for m in s.split(";")))
    out["share_of_2008_ac"] = out["population"] / out.groupby("ac_2008")["population"].transform("sum")
    out["ac_2008_name"] = out["ac_2008"].map(lambda a: ac_names.get(int(a), a) if a.isdigit() else a)
    return out.sort_values(["ac_2008", "population"], ascending=[True, False]).reset_index(drop=True)


def seat_lines(borders: pd.DataFrame, ns: pd.DataFrame) -> pd.DataFrame:
    """Borders between two different predicted seats: district_code (of node_a's seat), seat_a, seat_b, path."""
    seat = ns.set_index("node_id")["predicted_seat"]
    x = borders.assign(seat_a=borders["node_a"].map(seat), seat_b=borders["node_b"].map(seat))
    x = x[x["seat_a"].notna() & x["seat_b"].notna() & (x["seat_a"] != x["seat_b"])].copy()
    x["district_code"] = x["seat_a"].str.rsplit("-", n=1).str[0]
    x["district_b"] = x["seat_b"].str.rsplit("-", n=1).str[0]
    return x[["district_code", "district_b", "seat_a", "seat_b", "path"]].reset_index(drop=True)


def located_by_year(mv: pd.DataFrame) -> pd.DataFrame:
    """Per mandal and election: share of its votes placed in the mandal by name / booth (not constituency average),
    one column per year (located_2014 ...)."""
    if "share_placed_by_name" not in mv.columns:
        return pd.DataFrame(columns=["mandal_code", "election"])
    m = mv.assign(election=mv["election"] if "election" in mv.columns else "Assembly")
    w = m.pivot_table(index=["mandal_code", "election"], columns="year", values="share_placed_by_name",
                      aggfunc="first")
    w.columns = [f"located_{c}" for c in w.columns]
    return w.reset_index()
