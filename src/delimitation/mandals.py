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


def prepare_votes(mv: pd.DataFrame, parties: list[str], blocs: dict | None = None, together: dict | None = None,
                  mandal_adults: pd.Series | None = None, min_coverage: float = 0.0,
                  max_coverage: float | None = None) -> pd.DataFrame:
    """Make mandal votes safe to show (display/aggregation guards, see docs/FORMULAS.md "Past votes: guards"):
    1. A party with 0 votes in a mandal-year was not on the ballot there (alliance seat-sharing): NaN, not 0%.
    2. coverage = valid votes / estimated adults of the mandal; mandal-years below min_coverage are dropped
       (too few votes counted to describe the mandal). With max_coverage, mandal-years above it are dropped too
       (votes placed into the mandal by mistake); used by the combinations stage.
    3. Bloc columns (e.g. NDA = TDP + JSP + BJP): the members' sum, only in years the bloc fought together
       (`together[year]`), else NaN."""
    v = mv.copy()
    named = [p for p in parties if p in v.columns]
    for p in named:
        v[p] = v[p].astype("float64").where(~((v[p] == 0) & (v["valid_votes"] > 0)))
    if mandal_adults is not None:
        v["coverage"] = v["valid_votes"] / v["mandal_code"].map(mandal_adults)
        v = v[~(v["coverage"] < min_coverage)].copy()
        if max_coverage is not None:
            v = v[~(v["coverage"] > max_coverage)].copy()
    for b, members in (blocs or {}).items():
        mem = [m for m in members if m in v.columns]
        if not mem or b in v.columns:
            continue
        total = v[mem].sum(axis=1, min_count=1)
        ok = v["year"].map(lambda y: bool((together or {}).get(int(y), (together or {}).get(str(y), False))))
        v[b] = total.where(ok)
    return v


def seat_votes(am: pd.DataFrame, mv: pd.DataFrame, parties: list[str], min_seat_coverage: float = 0.0,
               min_contested: float = 0.0) -> pd.DataFrame:
    """Past votes per map and seat: each mandal's votes shared over its pieces by estimated adults (elector proxy).
    Returns map_no, ac_id, year, election, valid_votes, coverage, <parties>, share_<party>.
    coverage = share of the seat's adults living in mandals with usable votes that year; a party's share is over
    the votes where it was on the ballot, and is left empty when coverage < min_seat_coverage or the party stood
    for less than min_contested of the seat's votes."""
    cols = [p for p in parties if p in mv.columns] + ["OTHER_PARTIES", "valid_votes"]
    if "election" not in mv.columns:
        mv = mv.assign(election="Assembly")
    w = am[["map_no", "ac_id", "mandal_code", "adults"]].copy()
    w["w"] = w["adults"] / w.groupby(["map_no", "mandal_code"])["adults"].transform("sum").where(lambda s: s > 0)
    seat_adults = w.groupby(["map_no", "ac_id"])["adults"].sum()
    x = w.dropna(subset=["w"]).merge(mv[["year", "election", "mandal_code"] + cols], on="mandal_code")
    party_cols = cols[:-1]
    for c in cols:
        x[c] = x[c] * x["w"]
    for p in party_cols:
        x[f"cv_{p}"] = x["valid_votes"].where(x[p].notna(), 0.0)
    out = x.groupby(["map_no", "ac_id", "year", "election"])[
        cols + [f"cv_{p}" for p in party_cols] + ["adults"]].sum().reset_index()
    out["coverage"] = out["adults"] / pd.MultiIndex.from_frame(out[["map_no", "ac_id"]]).map(seat_adults)
    ok = out["coverage"] >= min_seat_coverage
    for p in party_cols:
        cv = out[f"cv_{p}"]
        share = out[p] / cv.where(cv > 0)
        share = share.where(ok & (cv >= min_contested * out["valid_votes"]))
        out[f"share_{p}"] = share
        out[p] = share * out["valid_votes"]                  # party_record reads votes / valid = the shown share
    return out.drop(columns=[f"cv_{p}" for p in party_cols] + ["adults"])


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


def seat_track(pred: pd.DataFrame, assign: pd.DataFrame, nodes: pd.DataFrame) -> pd.DataFrame:
    """Follow each seat of the shown map through all simulated maps by its CORE NODE (its most populous village or
    city ward on the shown map; unique per seat, unlike a big mandal or city that several seats share).
    Returns ac_id, core_node, map_no, seat_m (the seat holding the core node on that map)."""
    pop = nodes.drop_duplicates("node_id").set_index("node_id")["total_population"]
    a = assign[["map_no", "district_code", "node_id", "seat"]].copy()
    a["seat_m"] = seat_ids(a)
    shown = a.merge(pred[["ac_id", "map_no"]], left_on=["map_no", "seat_m"], right_on=["map_no", "ac_id"])
    shown["pop"] = shown["node_id"].map(pop).fillna(0)
    core = (shown.sort_values(["ac_id", "pop", "node_id"], ascending=[True, False, True])
            .drop_duplicates("ac_id")[["ac_id", "node_id"]].rename(columns={"node_id": "core_node"}))
    tr = a[a["node_id"].isin(core["core_node"])][["map_no", "node_id", "seat_m"]].rename(columns={"node_id": "core_node"})
    return core.merge(tr, on="core_node")[["ac_id", "core_node", "map_no", "seat_m"]]


def seat_members(track: pd.DataFrame, am: pd.DataFrame, min_share: float = 0.10) -> pd.DataFrame:
    """Mandals in the tracked seat on every map: those with at least min_share of their people in it. part = the
    mandal is split (some of its people are in another seat). Returns ac_id, map_no, mandal_code, part."""
    cols = ["map_no", "ac_id", "mandal_code", "share_of_mandal"] + (["share_of_seat"] if "share_of_seat" in am else [])
    x = am[am["population"] > 0][cols].rename(columns={"ac_id": "seat_m"})
    j = track[["ac_id", "map_no", "seat_m"]].merge(x, on=["map_no", "seat_m"])
    keep = j["share_of_mandal"] >= min_share
    if "share_of_seat" in j:                 # a big city mandal can give half a seat yet be under 10% of the mandal
        keep |= j["share_of_seat"] >= min_share
    j = j[keep]
    j["part"] = j["share_of_mandal"] < 0.999
    return j[["ac_id", "map_no", "mandal_code", "part"]]


def _map_weights(track: pd.DataFrame, weights: pd.DataFrame | None) -> pd.DataFrame:
    t = track[["ac_id", "map_no"]].drop_duplicates().copy()
    t["w"] = _weights_for(t, weights)
    return t


def reservation_odds(track: pd.DataFrame, category: pd.DataFrame) -> pd.DataFrame:
    """Per seat of the shown map: on how many simulated maps the seat holding its core node is reserved SC or ST.
    Reservation follows the map, so a seat reserved on the shown map may be general on others."""
    a = track.merge(category[["map_no", "ac_id", "category"]].rename(columns={"ac_id": "seat_m"}),
                    on=["map_no", "seat_m"], how="left")
    return a.groupby("ac_id").agg(maps_total=("map_no", "nunique"),
                                  maps_sc=("category", lambda c: int((c == "SC").sum())),
                                  maps_st=("category", lambda c: int((c == "ST").sum()))).reset_index()


def seat_mandal_odds(track: pd.DataFrame, am: pd.DataFrame,
                     weights: pd.DataFrame | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Which mandals can be in each seat of the shown map, and how many, across all simulated maps (geography +
    population). The seat is followed by its core node (seat_track). p = share of maps; p_sop = share with maps
    weighted by how closely they follow the Commission's guidelines (sop_map_weights).
    Returns (odds: ac_id, mandal_code, maps, p_in_seat, p_sop, p_part) and (sizes: ac_id, n_mandals, maps, p, p_sop)."""
    mw = _map_weights(track, weights)
    n_maps = mw.groupby("ac_id")["map_no"].nunique()
    wsum = mw.groupby("ac_id")["w"].sum().where(lambda x: x > 0)
    j = seat_members(track, am).merge(mw, on=["ac_id", "map_no"])
    odds = j.groupby(["ac_id", "mandal_code"]).agg(maps=("map_no", "nunique"), w=("w", "sum"),
                                                   parts=("part", "sum")).reset_index()
    odds["p_in_seat"] = odds["maps"] / odds["ac_id"].map(n_maps)
    odds["p_sop"] = (odds["w"] / odds["ac_id"].map(wsum)).fillna(odds["p_in_seat"])
    odds["p_part"] = odds["parts"] / odds["maps"]
    size = j.groupby(["ac_id", "map_no"]).agg(n_mandals=("mandal_code", "nunique"), w=("w", "first")).reset_index()
    sizes = size.groupby(["ac_id", "n_mandals"]).agg(maps=("map_no", "nunique"), w=("w", "sum")).reset_index()
    sizes["p"] = sizes["maps"] / sizes["ac_id"].map(n_maps)
    sizes["p_sop"] = (sizes["w"] / sizes["ac_id"].map(wsum)).fillna(sizes["p"])
    return (odds.drop(columns=["w", "parts"]).sort_values(["ac_id", "p_sop"], ascending=[True, False])
            .reset_index(drop=True), sizes.drop(columns="w").sort_values(["ac_id", "n_mandals"]).reset_index(drop=True))


def pc_mandal_odds(pred: pd.DataFrame, track: pd.DataFrame, am: pd.DataFrame, cat: pd.DataFrame,
                   weights: pd.DataFrame | None = None, min_share: float = 0.10, assign: pd.DataFrame | None = None,
                   nodes: pd.DataFrame | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Which mandals, and which Assembly seats of the shown map, can be in each Lok Sabha seat of the shown map, across
    all simulated maps. A Lok Sabha seat is followed by its largest Assembly seat (itself followed by its core node,
    seat_track): on map m it is the Lok Sabha seat holding that Assembly seat.
      mandals: pc_no, mandal_code, maps, p, p_sop, p_part (a mandal counts when >= min_share of its people are in it)
      acs:     pc_no, ac_id, maps, p, p_sop (an Assembly seat of the shown map counts when its core node is in it)
    cat: map_no, ac_id, pc_no for every simulated map. p_sop weights maps by the anchor seat's district SOP weight."""
    anchors = (pred.sort_values(["pc_no", "population"], ascending=[True, False])
               .drop_duplicates("pc_no")[["pc_no", "ac_id"]])
    pcmap = cat[["map_no", "ac_id", "pc_no"]].rename(columns={"pc_no": "pc_m"})
    t = track.merge(anchors, on="ac_id")[["pc_no", "ac_id", "map_no", "seat_m"]]
    t = t.merge(pcmap.rename(columns={"ac_id": "seat_m"}), on=["map_no", "seat_m"])
    if assign is not None and nodes is not None and len(assign):
        # better: on map m, the Lok Sabha seat that holds MOST of this seat's people (not just its largest AC's core)
        pop = nodes.drop_duplicates("node_id").set_index("node_id")["total_population"]
        a = assign[["map_no", "district_code", "node_id", "seat"]].copy()
        a["ac_id"] = seat_ids(a)
        a["pop"] = a["node_id"].map(pop).fillna(0)
        shown_map = pred[["ac_id", "map_no", "pc_no"]]
        home = a.merge(shown_map, on=["map_no", "ac_id"])[["node_id", "pc_no", "pop"]]
        ov = (a.merge(pcmap, on=["map_no", "ac_id"])[["map_no", "node_id", "pc_m"]]
              .merge(home[["node_id", "pc_no", "pop"]], on="node_id")
              .groupby(["pc_no", "map_no", "pc_m"])["pop"].sum().reset_index()
              .sort_values("pop", ascending=False).drop_duplicates(["pc_no", "map_no"]))
        t = t.drop(columns=["pc_m"]).merge(ov[["pc_no", "map_no", "pc_m"]], on=["pc_no", "map_no"])
    w = _map_weights(t[["ac_id", "map_no"]], weights).rename(columns={"ac_id": "anchor"})
    t = t.rename(columns={"ac_id": "anchor"}).merge(w, on=["anchor", "map_no"], how="left")
    t["w"] = t["w"].fillna(0.0)
    n_maps = t.groupby("pc_no")["map_no"].nunique()
    wsum = t.groupby("pc_no")["w"].sum().where(lambda x: x > 0)
    base = t[["pc_no", "map_no", "pc_m", "w"]]
    # mandals: all Assembly seats of that map's Lok Sabha seat, their mandal pieces summed
    members = base.merge(pcmap, on=["map_no", "pc_m"])
    cols = ["map_no", "ac_id", "mandal_code", "share_of_mandal"] + (["share_of_seat"] if "share_of_seat" in am else [])
    x = am[am["population"] > 0][cols]
    agg = {"share": ("share_of_mandal", "sum"), "w": ("w", "first")}
    if "share_of_seat" in x:
        agg["seat_share"] = ("share_of_seat", "max")
    j = members.merge(x, on=["map_no", "ac_id"]).groupby(["pc_no", "map_no", "mandal_code"]).agg(**agg).reset_index()
    j = j[(j["share"] >= min_share) | ((j["seat_share"] >= min_share) if "seat_share" in j else False)]
    j["part"] = j["share"] < 0.999
    mo = j.groupby(["pc_no", "mandal_code"]).agg(maps=("map_no", "nunique"), w=("w", "sum"),
                                                 parts=("part", "sum")).reset_index()
    mo["p"] = mo["maps"] / mo["pc_no"].map(n_maps)
    mo["p_sop"] = (mo["w"] / mo["pc_no"].map(wsum)).fillna(mo["p"])
    mo["p_part"] = mo["parts"] / mo["maps"]
    # Assembly seats of the shown map: is the seat holding their core node inside the followed Lok Sabha seat?
    tr = track[["ac_id", "map_no", "seat_m"]].merge(pcmap.rename(columns={"ac_id": "seat_m"}), on=["map_no", "seat_m"])
    k = base.merge(tr, on=["map_no", "pc_m"])
    ao = k.groupby(["pc_no", "ac_id"]).agg(maps=("map_no", "nunique"), w=("w", "sum")).reset_index()
    ao["p"] = ao["maps"] / ao["pc_no"].map(n_maps)
    ao["p_sop"] = (ao["w"] / ao["pc_no"].map(wsum)).fillna(ao["p"])
    mo = mo[(mo["p_sop"] >= 0.0005) | (mo["p"] >= 0.5)]          # maps with ~zero guideline weight add nothing
    ao = ao[(ao["p_sop"] >= 0.0005) | (ao["p"] >= 0.5)]
    return (mo.drop(columns=["w", "parts"]).sort_values(["pc_no", "p_sop"], ascending=[True, False])
            .reset_index(drop=True),
            ao.drop(columns="w").sort_values(["pc_no", "p_sop"], ascending=[True, False]).reset_index(drop=True))


def sop_map_weights(assign: pd.DataFrame, nodes: pd.DataFrame, edges: pd.DataFrame, seats: pd.DataFrame,
                    tolerance: float, halve: dict) -> pd.DataFrame:
    """How closely each simulated map follows the Delimitation Commission's guidelines (2008 Guidelines and
    Methodology; Delimitation Act 2026 s.9(1)(a), same wording as the repealed 2002 Act), turned into a weight per district and map:
      - administrative units kept whole: AVOIDABLE mandal splits (pieces beyond what population forces);
      - geographically compact: links between neighbouring villages cut by seat lines, vs the district's most
        compact map;
      - equal population: mean |deviation| from the district average, vs the district's best map.
    weight = 0.5 ** (splits / halve.mandal_split + extra_cut / halve.cut_share + extra_dev / halve.deviation),
    so each config 'halve' amount of a shortfall halves a map's weight. Contiguity, district lines and the ±10% limit
    are already met by every simulated map. Returns district_code, map_no, avoidable_splits, cut_edges, extra_cut,
    mean_abs_dev, weight (sums to 1 per district)."""
    a = assign[["district_code", "map_no", "node_id", "seat"]].copy()
    nd = nodes.drop_duplicates("node_id").set_index("node_id")
    a["mandal"] = a["node_id"].map(nd["mandal_2011_code"]).astype(str)
    a["pop"] = a["node_id"].map(nd["total_population"]).fillna(0)
    # avoidable mandal splits
    pieces = a[a["pop"] > 0].groupby(["district_code", "map_no", "mandal"])["seat"].nunique().rename("pieces")
    pieces = pieces.reset_index()
    mpop = a.drop_duplicates(["district_code", "node_id"]).groupby(["district_code", "mandal"])["pop"].sum()
    dpop = a.drop_duplicates(["district_code", "node_id"]).groupby("district_code")["pop"].sum()
    nseat = a.groupby(["district_code", "map_no"])["seat"].nunique().groupby("district_code").max()
    cap = (dpop / nseat) * (1 + tolerance)
    need = np.ceil(mpop / mpop.index.get_level_values(0).map(cap).to_numpy()).rename("need").reset_index()
    pieces = pieces.merge(need, on=["district_code", "mandal"], how="left")
    pieces["avoidable"] = (pieces["pieces"] - pieces["need"].clip(lower=1)).clip(lower=0)
    out = pieces.groupby(["district_code", "map_no"])["avoidable"].sum().rename("avoidable_splits").reset_index()
    # compactness: cut links inside the district (vectorised: one array pass per map)
    node_ids = pd.Index(a["node_id"].unique())
    e = edges[["node_a", "node_b"]]
    ia, ib = node_ids.get_indexer(e["node_a"]), node_ids.get_indexer(e["node_b"])
    keep = (ia >= 0) & (ib >= 0)
    dist_codes = pd.Index(sorted(a["district_code"].astype(str).unique()))
    node_d = np.full(len(node_ids), -1)
    first = a.drop_duplicates("node_id")
    node_d[node_ids.get_indexer(first["node_id"])] = dist_codes.get_indexer(first["district_code"].astype(str))
    ia, ib = ia[keep], ib[keep]
    same = node_d[ia] == node_d[ib]
    ia, ib = ia[same], ib[same]
    ed = node_d[ia]
    cuts = []
    for m, g in a.groupby("map_no"):
        seat = np.full(len(node_ids), -1)
        seat[node_ids.get_indexer(g["node_id"])] = g["seat"].to_numpy()
        sa, sb = seat[ia], seat[ib]
        ok = (sa >= 0) & (sb >= 0)
        cut = np.bincount(ed[ok & (sa != sb)], minlength=len(dist_codes))
        present = np.unique(node_d[node_ids.get_indexer(g["node_id"])])
        cuts += [(dist_codes[k], m, int(cut[k])) for k in present if k >= 0]
    out = out.merge(pd.DataFrame(cuts, columns=["district_code", "map_no", "cut_edges"]), on=["district_code", "map_no"])
    best_cut = out.groupby("district_code")["cut_edges"].transform("min").clip(lower=1)
    out["extra_cut"] = out["cut_edges"] / best_cut - 1
    # population balance
    dev = seats.assign(absdev=seats["deviation"].abs()).groupby(["district_code", "map_no"])["absdev"].mean()
    out = out.merge(dev.rename("mean_abs_dev").reset_index(), on=["district_code", "map_no"], how="left")
    out["mean_abs_dev"] = out["mean_abs_dev"].fillna(0)
    extra_dev = out["mean_abs_dev"] - out.groupby("district_code")["mean_abs_dev"].transform("min")
    expo = (out["avoidable_splits"] / float(halve.get("mandal_split", 1.0)) +
            out["extra_cut"] / float(halve.get("cut_share", 0.10)) +
            extra_dev / float(halve.get("deviation", 0.05)))
    w = np.power(0.5, expo.to_numpy(dtype="float64"))
    out["weight"] = w / out.assign(w=w).groupby("district_code")["w"].transform("sum").to_numpy()
    return out


def _weights_for(a: pd.DataFrame, weights: pd.DataFrame | None) -> pd.Series:
    """Per row of a (ac_id, map_no): the SOP weight of that map in the seat's district (1 when no weights)."""
    if weights is None or weights.empty:
        return pd.Series(1.0, index=a.index)
    d = a["ac_id"].str.rsplit("-", n=1).str[0]
    w = weights.set_index(["district_code", "map_no"])["weight"]
    return pd.Series(pd.MultiIndex.from_arrays([d, a["map_no"]]).map(w), index=a.index).fillna(0.0)


def set_key(g: pd.DataFrame) -> str:
    """';'-joined sorted mandal codes; '*' marks a mandal only partly in the seat."""
    return ";".join(sorted(m + ("*" if p else "") for m, p in zip(g["mandal_code"], g["part"])))


def seat_combos(track: pd.DataFrame, am: pd.DataFrame, top: int = 10,
                weights: pd.DataFrame | None = None, min_share: float = 0.10,
                cat: pd.DataFrame | None = None) -> pd.DataFrame:
    """The possible SETS of mandals that form each seat of the shown map (followed by its core node), with how often
    each set appears across all simulated maps (p) and with maps weighted by the Commission's guidelines (p_sop).
    Returns ac_id, option (1 = highest p_sop), mandal_codes (';'-joined, '*' = part of the mandal), n_mandals, maps,
    p, p_sop, population (the seat's mean people on the maps with this set; pop_min / pop_max), part_shares
    ('code:share;…' mean share of each split mandal inside the seat) (top options only); with cat (map_no, ac_id,
    category) also p_sc / p_st: the guideline-weighted share of the maps with this set on which the seat is SC / ST."""
    mw = _map_weights(track, weights)
    n_maps = mw.groupby("ac_id")["map_no"].nunique()
    wsum = mw.groupby("ac_id")["w"].sum().where(lambda x: x > 0)
    mem = seat_members(track, am, min_share)
    sets = (mem.groupby(["ac_id", "map_no"])[["mandal_code", "part"]].apply(set_key).rename("mandal_codes")
            .reset_index().merge(mw, on=["ac_id", "map_no"]))
    # the seat's people on each map (all its pieces), and the share of each split mandal that is inside it
    seat_pop = am.groupby(["map_no", "ac_id"])["population"].sum().rename("seat_pop").reset_index()
    sets = sets.merge(track[["ac_id", "map_no", "seat_m"]], on=["ac_id", "map_no"], how="left").merge(
        seat_pop.rename(columns={"ac_id": "seat_m"}), on=["map_no", "seat_m"], how="left")
    sh = am[["map_no", "ac_id", "mandal_code", "share_of_mandal"]].rename(columns={"ac_id": "seat_m"})
    partsh = (mem[mem["part"]].merge(track[["ac_id", "map_no", "seat_m"]], on=["ac_id", "map_no"])
              .merge(sh, on=["map_no", "seat_m", "mandal_code"]).merge(sets[["ac_id", "map_no", "mandal_codes"]],
                                                                        on=["ac_id", "map_no"]))
    psh = (partsh.groupby(["ac_id", "mandal_codes", "mandal_code"])["share_of_mandal"].mean().reset_index()
           .groupby(["ac_id", "mandal_codes"]).apply(
               lambda g: ";".join(f"{m}:{v:.3f}" for m, v in zip(g["mandal_code"], g["share_of_mandal"])),
               include_groups=False).rename("part_shares"))
    has_cat = cat is not None and len(cat) and "category" in cat
    if has_cat:
        sets = sets.merge(cat[["map_no", "ac_id", "category"]].rename(columns={"ac_id": "seat_m"}),
                          on=["map_no", "seat_m"], how="left")
        sets["w_sc"] = sets["w"] * (sets["category"] == "SC")
        sets["w_st"] = sets["w"] * (sets["category"] == "ST")
        sets["n_sc"] = (sets["category"] == "SC").astype(float)
        sets["n_st"] = (sets["category"] == "ST").astype(float)
    c = sets.groupby(["ac_id", "mandal_codes"]).agg(maps=("map_no", "nunique"), w=("w", "sum"),
                                                    population=("seat_pop", "mean"), pop_min=("seat_pop", "min"),
                                                    pop_max=("seat_pop", "max")).reset_index()
    c = c.merge(psh.reset_index(), on=["ac_id", "mandal_codes"], how="left") if len(psh) else c.assign(part_shares="")
    c["part_shares"] = c["part_shares"].fillna("")
    c["p"] = c["maps"] / c["ac_id"].map(n_maps)
    c["p_sop"] = (c["w"] / c["ac_id"].map(wsum)).fillna(c["p"])
    c["n_mandals"] = c["mandal_codes"].str.count(";") + 1
    cols_res = []
    if has_cat:
        r = sets.groupby(["ac_id", "mandal_codes"])[["w_sc", "w_st", "n_sc", "n_st", "w"]].sum().reset_index()
        r["n"] = sets.groupby(["ac_id", "mandal_codes"]).size().values
        for k in ("sc", "st"):
            r[f"p_{k}"] = (r[f"w_{k}"] / r["w"].where(r["w"] > 0)).fillna(r[f"n_{k}"] / r["n"])
        c = c.merge(r[["ac_id", "mandal_codes", "p_sc", "p_st"]], on=["ac_id", "mandal_codes"], how="left")
        cols_res = ["p_sc", "p_st"]
    c = c.sort_values(["ac_id", "p_sop", "maps", "mandal_codes"], ascending=[True, False, False, True])
    c["option"] = c.groupby("ac_id").cumcount() + 1
    c["n_sets"] = c.groupby("ac_id")["option"].transform("max")          # all sets seen, before the top-N cap
    return c[c["option"] <= top][["ac_id", "option", "mandal_codes", "n_mandals", "maps", "p", "p_sop", "population",
                                  "pop_min", "pop_max", "part_shares", "n_sets"] + cols_res].reset_index(drop=True)


def likely_map(am: pd.DataFrame, weights: pd.DataFrame | None, min_share: float = 0.10) -> pd.DataFrame:
    """ONE statewide map to show (reservation and Lok Sabha seats are decided per statewide map): the map whose seats'
    mandal sets are, on average, the most common under the guideline weights. Per district: f(set) = weighted share
    of maps with a seat of exactly that set; map score = mean f over its seats; statewide score = sum over districts.
    Ties -> lowest map number. Returns district_code, map_no, score (one row per district, same map everywhere)."""
    x = am[am["population"] > 0][["map_no", "district_code", "ac_id", "mandal_code", "share_of_mandal"]]
    keep = x["share_of_mandal"] >= min_share
    if "share_of_seat" in am:
        keep |= am.loc[x.index, "share_of_seat"] >= min_share
    x = x[keep].assign(part=lambda d: d["share_of_mandal"] < 0.999)
    keys = x.groupby(["district_code", "map_no", "ac_id"])[["mandal_code", "part"]].apply(set_key).rename("key")
    keys = keys.reset_index()
    if weights is not None and len(weights):
        keys = keys.merge(weights[["district_code", "map_no", "weight"]], on=["district_code", "map_no"], how="left")
        keys["weight"] = keys["weight"].fillna(0.0)
    else:
        keys["weight"] = 1.0
    per_map = keys.drop_duplicates(["district_code", "map_no"])
    tot = per_map.groupby("district_code")["weight"].sum().where(lambda s: s > 0)
    f = keys.drop_duplicates(["district_code", "map_no", "key"]).groupby(["district_code", "key"])["weight"].sum()
    keys["f"] = pd.MultiIndex.from_frame(keys[["district_code", "key"]]).map(f) / keys["district_code"].map(tot)
    sc = keys.groupby(["district_code", "map_no"])["f"].mean().rename("score").reset_index()
    total = sc.groupby("map_no")["score"].sum().sort_index()
    best = int(total.idxmax())
    return sc[sc["map_no"] == best][["district_code", "map_no", "score"]].reset_index(drop=True)


def predicted_seat_votes(sv: pd.DataFrame, pred: pd.DataFrame, ms: pd.DataFrame, parties: list[str],
                         track: pd.DataFrame | None = None) -> pd.DataFrame:
    """Long table: per predicted seat, year and party, the share on the predicted map plus a 5-95% range across all
    maps (share of the seat that holds the predicted seat's largest mandal on each map)."""
    shares = [c for c in sv.columns if c.startswith("share_")]
    on_rep = pred[["district_code", "map_no", "ac_id", "anchor"]].merge(sv, on=["map_no", "ac_id"])
    ids = ["district_code", "ac_id", "anchor", "year", "election", "valid_votes"] + \
        (["coverage"] if "coverage" in on_rep.columns else [])
    long = on_rep.melt(id_vars=ids,
                       value_vars=shares, var_name="party", value_name="share")
    if track is not None:                    # the seat holding the shown seat's core node on every map
        across = track[["ac_id", "map_no", "seat_m"]].merge(sv.rename(columns={"ac_id": "seat_m"}),
                                                             on=["map_no", "seat_m"])
    else:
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
def party_record(votes: pd.DataFrame, key: list[str], parties: list[str], blocs: dict | None = None,
                 close_margin: float = 0.01) -> pd.DataFrame:
    """Per key (e.g. mandal_code) x election type x party (or bloc): in how many years with data the party stood,
    came FIRST, had a MAJORITY (over half of valid votes), was in a CLOSE race (top two within close_margin), which
    years, and its share each year. A party's NaN votes = not on the ballot / no usable data (not counted).
    First = most votes among the named parties AND more than all other parties combined (else nobody is credited).
    A bloc (e.g. NDA) is first when its members together beat every non-member and the other parties combined.
    `votes` has key columns, year, election, valid_votes, <party> columns, optional OTHER_PARTIES and bloc columns."""
    v = votes.copy()
    if "election" not in v.columns:
        v["election"] = "Assembly"
    named = [p for p in parties if p in v.columns]
    bl = {b: [m for m in mem if m in named] for b, mem in (blocs or {}).items() if b in v.columns}
    v = v[v["valid_votes"] > 0].copy()
    other = v["OTHER_PARTIES"].fillna(0) if "OTHER_PARTIES" in v.columns else pd.Series(0.0, index=v.index)
    top = v[named].max(axis=1)
    v["winner"] = v[named].fillna(-1.0).idxmax(axis=1).where(top.notna() & (top > other))  # pandas 3.1: no all-NaN idxmax
    ranked = np.sort(v[named].fillna(0.0).to_numpy(dtype="float64"), axis=1)
    srt = pd.DataFrame({0: ranked[:, -1], 1: ranked[:, -2] if len(named) > 1 else 0.0}, index=v.index)
    rows = []
    for p in named + list(bl):
        x = v[key + ["year", "election", "winner", "valid_votes", p]].copy()
        x = x[x[p].notna()]
        if p in bl:
            rivals = [q for q in named if q not in bl[p]]
            best = pd.concat([v.loc[x.index, rivals].fillna(0).max(axis=1), other.loc[x.index]], axis=1).max(axis=1)
            x["won"] = x[p] > best
            x["close"] = (x[p] - v.loc[x.index, rivals].fillna(0).max(axis=1)).abs() / x["valid_votes"] < close_margin
        else:
            x["won"] = x["winner"] == p
            first, second = srt.loc[x.index, 0], srt.loc[x.index, 1]
            x["close"] = (x[p] >= second) & ((first - second) / x["valid_votes"] < close_margin) & (second > 0)
        x["majority"] = x[p] / x["valid_votes"] > 0.5
        x["share"] = x[p] / x["valid_votes"]
        if x.empty:
            continue
        g = x.groupby(key + ["election"])
        r = g.agg(years=("year", "nunique"), wins=("won", "sum"), majorities=("majority", "sum"),
                  close=("close", "sum")).reset_index()
        for col, flag in (("years_won", "won"), ("years_majority", "majority"), ("years_close", "close")):
            r[col] = g.apply(lambda d, f=flag: ", ".join(str(y) for y in sorted(d.loc[d[f], "year"])),
                             include_groups=False).to_numpy()
        wide = x.pivot_table(index=key + ["election"], columns="year", values="share", aggfunc="first")
        wide.columns = [f"share_{c}" for c in wide.columns]
        r = r.merge(wide.reset_index(), on=key + ["election"], how="left")
        r.insert(len(key), "party", p)
        rows.append(r)
    if not rows:                                   # no usable votes at all (e.g. every mandal-year below coverage)
        return pd.DataFrame(columns=key + ["party", "election", "years", "wins", "majorities", "close",
                                           "years_won", "years_majority", "years_close"])
    out = pd.concat(rows, ignore_index=True)
    for c in ("wins", "majorities", "close"):
        out[c] = out[c].astype(int)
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
    """Borders between two different predicted seats: district_code (of node_a's seat), seat_a, seat_b, path.
    seat_b = '' (district_b = '') marks an outside edge of seat_a."""
    seat = ns.set_index("node_id")["predicted_seat"]
    x = borders.assign(seat_a=borders["node_a"].map(seat), seat_b=borders["node_b"].map(seat))
    x.loc[borders["node_b"].fillna("") == "", "seat_b"] = ""       # outside edge (state boundary, coast, holes)
    x = x[x["seat_a"].notna() & x["seat_b"].notna() & (x["seat_a"] != x["seat_b"])].copy()
    x["district_code"] = x["seat_a"].str.rsplit("-", n=1).str[0]
    x["district_b"] = x["seat_b"].str.rsplit("-", n=1).str[0].where(x["seat_b"] != "", "")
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


def district_sets(am: pd.DataFrame, weights: pd.DataFrame | None = None, min_share: float = 0.10,
                  top: int = 20, cat: pd.DataFrame | None = None, with_maps: bool = False) -> pd.DataFrame:
    """Whole-district SETS (F19): on each simulated map a district's mandals are divided among its Assembly seats; the
    same division on several maps is one set. Seats are not named: a set lists its seats as mandal groups.

    am: ac_mandals (map_no, district_code, ac_id, mandal_code, population, share_of_mandal, share_of_seat).
    A mandal belongs to a seat's group with the usual rule (>= min_share of its people, or >= min_share of the seat);
    '*' marks a mandal only partly in that seat. Returns district_code, option (1 = highest p_sop), seats (JSON list
    of {"codes": "a;b*;c", "pop": mean people, "ac": seat id on example_map}, ordered by first code), maps, p, p_sop,
    n_sets (all sets seen), example_map (the highest-weighted map with this set: its villages show the split mandals).
    With cat (map_no, ac_id, category) each seat also carries "sc" / "st": the guideline-weighted share of the maps
    with this set on which that seat is reserved SC / ST (reservation is decided per statewide map, so it varies).
    with_maps=True adds map_list (JSON list of the set's maps) and map_acs (per map, its seat ids in the set's seat
    order), for tables built on the sets (urban_sets)."""
    import json

    x = am[am["population"] > 0].copy()
    if "share_of_seat" not in x:
        x["share_of_seat"] = x["population"] / x.groupby(["map_no", "ac_id"])["population"].transform("sum")
    x = x[(x["share_of_mandal"] >= min_share) | (x["share_of_seat"] >= min_share)]
    x["tok"] = x["mandal_code"].astype(str) + np.where(x["share_of_mandal"] < 0.999, "*", "")
    seat = (x.groupby(["district_code", "map_no", "ac_id"])["tok"].apply(lambda t: ";".join(sorted(t))).rename("codes")
            .reset_index())
    pop = am.groupby(["map_no", "ac_id"])["population"].sum().rename("pop").reset_index()
    seat = seat.merge(pop, on=["map_no", "ac_id"], how="left")
    seat = seat.sort_values(["district_code", "map_no", "codes"])
    part = seat.groupby(["district_code", "map_no"]).agg(key=("codes", lambda c: "|".join(c)),
                                                          pops=("pop", list), acs=("ac_id", list)).reset_index()
    if weights is not None and not weights.empty:
        part = part.merge(weights[["district_code", "map_no", "weight"]], on=["district_code", "map_no"], how="left")
        part["weight"] = part["weight"].fillna(0.0)
    else:
        part["weight"] = 1.0
    n_maps = part.groupby("district_code")["map_no"].nunique()
    wsum = part.groupby("district_code")["weight"].sum().where(lambda s: s > 0)
    part = part.sort_values(["district_code", "weight", "map_no"], ascending=[True, False, True])
    g = part.groupby(["district_code", "key"], sort=False).agg(
        maps=("map_no", "nunique"), w=("weight", "sum"), example_map=("map_no", "first"), acs=("acs", "first"),
        pops=("pops", lambda p: list(np.mean(np.array(list(p)), axis=0))),
        map_list=("map_no", lambda m: json.dumps([int(v) for v in m])),
        map_acs=("acs", lambda a: json.dumps([list(v) for v in a])))
    g = g.reset_index()
    g["p"] = g["maps"] / g["district_code"].map(n_maps)
    g["p_sop"] = (g["w"] / g["district_code"].map(wsum)).fillna(g["p"])
    g = g.sort_values(["district_code", "p_sop", "maps", "key"], ascending=[True, False, False, True])
    g["option"] = g.groupby("district_code").cumcount() + 1
    g["n_sets"] = g.groupby("district_code")["option"].transform("max")
    res: dict = {}
    if cat is not None and len(cat) and "category" in cat:
        cmap = dict(zip(zip(cat["map_no"], cat["ac_id"]), cat["category"]))
        for r in part.itertuples(index=False):
            k = (r.district_code, r.key)
            acc = res.setdefault(k, [[0.0, 0.0] for _ in r.acs] + [[0.0, 0]])     # per seat [sc, st]; last: [w, n]
            w = float(r.weight) if r.weight > 0 else 0.0
            for i, a in enumerate(r.acs):
                c_ = cmap.get((r.map_no, a))
                acc[i][0] += (w if w else 1e-9) * (c_ == "SC")
                acc[i][1] += (w if w else 1e-9) * (c_ == "ST")
            acc[-1][0] += w if w else 1e-9
            acc[-1][1] += 1

    def seat_json(dc, k, ps, ac):
        out, acc = [], res.get((dc, k))
        for i, (c, p_, a_) in enumerate(zip(k.split("|"), ps, ac)):
            d = {"codes": c, "pop": round(float(p_)), "ac": a_}
            if acc:
                d["sc"], d["st"] = round(acc[i][0] / acc[-1][0], 3), round(acc[i][1] / acc[-1][0], 3)
            out.append(d)
        return json.dumps(out)
    g["seats"] = [seat_json(dc, k, ps, ac) for dc, k, ps, ac in zip(g["district_code"], g["key"], g["pops"], g["acs"])]
    cols = ["district_code", "option", "seats", "maps", "p", "p_sop", "n_sets", "example_map"]
    return g[g["option"] <= top][cols + (["map_list", "map_acs"] if with_maps else [])].reset_index(drop=True)
