"""Seat combinations (requirements #4 and #6, 2026-12-13): every mandal group that forms an Assembly seat on the
simulated maps, seen from each mandal, with its estimated past votes and the present constituencies it overlaps.

Plain words (docs/FORMULAS.md "Seat combinations"):
- A combination = the mandals that make up one seat on a map ('a;b*;c', '*' = only part of that mandal), the same
  membership rule as the Districts sets (a mandal counts if >= min_share of its people are in the seat, or it gives
  that share of the seat's people). The same combination on many maps is counted once per map.
- For each mandal: every combination it is in, on what share of the district's maps (plain and guideline-weighted),
  in how many different sets, and the combination's people (mean, min, max over those maps).
- Past votes of a combination: the seat votes of each map (mandals.seat_votes: each mandal's votes shared over its
  pieces by adults), summarised over the maps with that combination: mean, 5th and 95th percentile per party, who
  came first on the mean shares and by how much ('Others', all other candidates lumped, is never ranked). Estimates, not results: no election was ever held on these lines.
- Overlap with present constituencies (2008 delimitation): share of the combination's people in each, averaged over
  its seats. City wards with no constituency number are counted as 'city wards'.
Only combinations on at least `min_share` of a district's maps are kept (summaries, not raw draws: golden rule 3)."""
from __future__ import annotations

import numpy as np
import pandas as pd


def seat_groups(am: pd.DataFrame, min_share: float = 0.10) -> pd.DataFrame:
    """Per map and seat: its combination code ('a;b*;c', sorted, the token rule of mandals.district_sets) and people.
    am: ac_mandals (map_no, district_code, ac_id, mandal_code, population, share_of_mandal[, share_of_seat])."""
    x = am[am["population"] > 0].copy()
    if "share_of_seat" not in x:
        x["share_of_seat"] = x["population"] / x.groupby(["map_no", "ac_id"])["population"].transform("sum")
    x = x[(x["share_of_mandal"] >= min_share) | (x["share_of_seat"] >= min_share)]
    x["tok"] = x["mandal_code"].astype(str) + np.where(x["share_of_mandal"] < 0.999, "*", "")
    g = (x.groupby(["district_code", "map_no", "ac_id"])["tok"].apply(lambda t: ";".join(sorted(t))).rename("codes")
         .reset_index())
    pop = am.groupby(["map_no", "ac_id"])["population"].sum().rename("population").reset_index()
    return g.merge(pop, on=["map_no", "ac_id"], how="left")


def _weights(groups: pd.DataFrame, weights: pd.DataFrame | None) -> pd.Series:
    if weights is None or weights.empty:
        return pd.Series(1.0, index=groups.index)
    w = groups[["district_code", "map_no"]].merge(weights[["district_code", "map_no", "weight"]],
                                                  on=["district_code", "map_no"], how="left")["weight"]
    return pd.Series(w.fillna(0.0).to_numpy(), index=groups.index)


def keep_combos(groups: pd.DataFrame, min_share: float) -> pd.DataFrame:
    """The combinations on at least min_share of their district's maps: district_code, codes."""
    n = groups.groupby("district_code")["map_no"].nunique()
    c = groups.groupby(["district_code", "codes"])["map_no"].nunique().rename("maps").reset_index()
    return c[c["maps"] / c["district_code"].map(n) >= min_share - 1e-12][["district_code", "codes"]]


def mandal_combos(groups: pd.DataFrame, weights: pd.DataFrame | None = None, min_share: float = 0.0) -> pd.DataFrame:
    """One row per district x mandal x combination containing it: maps, p (share of the district's maps), p_sop
    (guideline-weighted), n_sets (different whole-district sets with this combination), population mean / min / max,
    part (the mandal is only partly in this combination). Sorted by mandal, most frequent first."""
    g = groups.copy()
    g["w"] = _weights(g, weights)
    part_key = (g.sort_values("codes").groupby(["district_code", "map_no"])["codes"]
                .agg(lambda c: "|".join(c)).rename("set_key"))
    g = g.merge(part_key.reset_index(), on=["district_code", "map_no"])
    keep = keep_combos(g, min_share)
    g = g.merge(keep, on=["district_code", "codes"])
    n_maps = groups.groupby("district_code")["map_no"].nunique()
    w_tot = (groups.assign(w=_weights(groups, weights)).drop_duplicates(["district_code", "map_no"])
             .groupby("district_code")["w"].sum())
    agg = g.groupby(["district_code", "codes"]).agg(
        maps=("map_no", "nunique"), n_sets=("set_key", "nunique"), population=("population", "mean"),
        pop_min=("population", "min"), pop_max=("population", "max")).reset_index()
    # a map's weight counts once per combination, even when a split mandal gives the same code to several seats
    w_one = g.drop_duplicates(["district_code", "codes", "map_no"]).groupby(["district_code", "codes"])["w"].sum()
    agg = agg.merge(w_one.rename("w").reset_index(), on=["district_code", "codes"], how="left")
    agg["p"] = agg["maps"] / agg["district_code"].map(n_maps)
    agg["p_sop"] = (agg["w"] / agg["district_code"].map(w_tot).where(lambda s: s > 0)).fillna(agg["p"])
    rows = []
    for r in agg.itertuples(index=False):
        toks = r.codes.split(";")
        for t in toks:
            rows.append({"district_code": r.district_code, "mandal_code": t.rstrip("*"), "codes": r.codes,
                         "part": t.endswith("*"), "n_mandals": len(toks), "maps": int(r.maps), "p": r.p,
                         "p_sop": r.p_sop, "n_sets": int(r.n_sets), "population": r.population,
                         "pop_min": r.pop_min, "pop_max": r.pop_max})
    out = pd.DataFrame(rows)
    if out.empty:
        return out
    return out.sort_values(["district_code", "mandal_code", "p_sop", "maps", "codes"],
                           ascending=[True, True, False, False, True]).reset_index(drop=True)


def combo_votes(groups: pd.DataFrame, sv: pd.DataFrame, parties: list[str], keep: pd.DataFrame | None = None,
                blocs: dict | list | tuple = ()) -> pd.DataFrame:
    """Estimated past votes per combination, summarised over the maps that have it (long format): district_code,
    codes, year, election, party, share (mean), share_p05, share_p95, maps (with a usable share), valid_votes (mean),
    coverage (mean), rank (1 = most votes on the mean shares) and margin (first minus second).
    Contestants: an alliance (bloc, e.g. NDA = TDP + JSP + BJP) has a share only in years it fought together; then it
    is ranked as ONE contestant and its members are not ranked (they split the seats, so each alone may not have
    stood across the whole combination). Otherwise the single parties are ranked. `blocs`: {bloc: [members]}."""
    j = groups[["district_code", "map_no", "ac_id", "codes"]].merge(sv, on=["map_no", "ac_id"])
    if keep is not None:
        j = j.merge(keep, on=["district_code", "codes"])
    rows = []
    key = ["district_code", "codes", "year", "election"]
    for p in parties:
        c = f"share_{p}"
        if c not in j:
            continue
        j[c] = pd.to_numeric(j[c], errors="coerce")
        s = j.dropna(subset=[c]).groupby(key)[c]
        nm = j.dropna(subset=[c]).groupby(key)["map_no"].nunique()
        part = pd.DataFrame({"share": s.mean(), "share_p05": s.quantile(0.05), "share_p95": s.quantile(0.95),
                             "maps": nm}).reset_index()
        part["party"] = p
        rows.append(part)
    if not rows:
        return pd.DataFrame(columns=key + ["party", "share", "share_p05", "share_p95", "maps", "valid_votes",
                                           "coverage", "rank", "margin"])
    out = pd.concat(rows, ignore_index=True)
    base = j.groupby(key).agg(valid_votes=("valid_votes", "mean"), coverage=("coverage", "mean")).reset_index()
    out = out.merge(base, on=key, how="left")
    bl = blocs if isinstance(blocs, dict) else {b: [] for b in blocs}
    present = out[out["party"].isin(list(bl)) & out["share"].notna()][key + ["party"]]
    members = present.assign(m=present["party"].map(bl)).explode("m").dropna(subset=["m"])[key + ["m"]]
    members = members.rename(columns={"m": "party"}).assign(_member=True)
    out = out.merge(members, on=key + ["party"], how="left")
    # OTHER_PARTIES lumps every other candidate together: shown, never ranked as one contestant
    contest = (~out["party"].isin(list(bl) + ["OTHER_PARTIES"]) & out["_member"].isna()) | \
              (out["party"].isin(list(bl)) & out["share"].notna() & out["party"].map(lambda b: bool(bl.get(b))))
    out = out.drop(columns="_member")
    out["rank"] = np.nan
    out.loc[contest, "rank"] = out[contest].groupby(key)["share"].rank(ascending=False, method="first")
    top = out[contest].sort_values("share", ascending=False).groupby(key)["share"].agg(
        lambda s: float(s.iloc[0] - s.iloc[1]) if len(s) > 1 else float(s.iloc[0])).rename("margin")
    out = out.merge(top.reset_index(), on=key, how="left")
    return out.sort_values(key + ["rank"]).reset_index(drop=True)


def combo_ac_overlap(groups: pd.DataFrame, assign: pd.DataFrame, nodes: pd.DataFrame,
                     keep: pd.DataFrame | None = None, min_part: float = 0.01) -> pd.DataFrame:
    """Share of each combination's people in each present (2008) Assembly constituency, mean over its maps:
    district_code, codes, ac_2008_no (-1 = city wards with no constituency number), share, people (mean)."""
    a = assign[["map_no", "district_code", "node_id", "seat"]].copy()
    a["ac_id"] = a["district_code"].astype(str) + "-" + a["seat"].astype(int).map(lambda x: f"{x:02d}")
    nd = nodes.drop_duplicates("node_id").set_index("node_id")
    a["people"] = a["node_id"].map(nd["total_population"]).fillna(0.0)
    acn = nd["ac_2008_no"] if "ac_2008_no" in nd else pd.Series(np.nan, index=nd.index)
    a["ac_2008_no"] = a["node_id"].map(acn).fillna(-1).astype(int)
    per = a.groupby(["map_no", "ac_id", "ac_2008_no"])["people"].sum().reset_index()
    per["share"] = per["people"] / per.groupby(["map_no", "ac_id"])["people"].transform("sum").where(lambda s: s > 0)
    j = groups[["district_code", "map_no", "ac_id", "codes"]]
    if keep is not None:
        j = j.merge(keep, on=["district_code", "codes"])
    j = j.merge(per, on=["map_no", "ac_id"])
    # per seat, not per map: one mandal split into several seats can give the same combination twice on one map
    n = j.drop_duplicates(["district_code", "codes", "map_no", "ac_id"]).groupby(["district_code", "codes"]).size()
    n = n.rename("n")
    s = j.groupby(["district_code", "codes", "ac_2008_no"]).agg(share=("share", "sum"), people=("people", "sum"))
    s = s.reset_index().merge(n.reset_index(), on=["district_code", "codes"])
    s["share"] = s["share"] / s["n"]                  # seats without this constituency count as 0
    s["people"] = s["people"] / s["n"]
    s = s[s["share"] >= min_part].drop(columns="n")
    return s.sort_values(["district_code", "codes", "share"], ascending=[True, True, False]).reset_index(drop=True)
