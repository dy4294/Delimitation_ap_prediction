"""F22: urban / rural by TODAY's urban local bodies (LGD), instead of the Census 2011 town list.

Why: many places became towns after 2011 (45 new municipalities / nagar panchayats; villages merged into
corporations such as Mangalagiri-Tadepalli 2021, Guntur, Nellore, GVMC 2013). Census 2011 still calls them rural.
Scenario option `urban_basis: ulb` uses this table for the urban share (F20) and for which town a block belongs to
(F21 town rule), so a town is kept whole as it is governed today. Population figures stay Census 2011.

Sources (bronze, as downloaded; LGD daily mirror, see data/bronze/lgd/_source.json):
  urban_local_bodies             AP's urban local bodies (code, name, type, Census 2011 town code if it had one)
  constituencies_mapping_urban   wards of each body with their subdistrict (mandal): where each body lies
  villages                       every LGD village with `village_category`: Rural / Urban / Both / Unmapped
                                 (Unmapped and Urban = no longer a rural village: inside an urban body)

Plain-language rules (config `urban_now_rules`, ASSUMED):
1. A 2011 town whose census code is a body's code belongs to that body.
2. A 2011 town that is not a body itself: the new body of the same name in its mandal (a census town that became a
   nagar panchayat, e.g. Kanigiri); else, for a statutory town, the body covering its mandal (it was merged, e.g.
   Tadepalle -> Mangalagiri-Tadepalli, Anakapalle -> GVMC); else (a census town never made a body) it counts
   RURAL (rule ct_without_body).
3. A village LGD marks Unmapped / Urban (and Both, rule both_counts_urban) belongs to an urban body: the new body
   of the same name in its mandal, else the body covering its mandal, else the nearest such body (by block
   centre). A village that is the namesake of a new body counts urban even if LGD still calls it Rural.
4. Every other village is rural. A body's key is its LGD code ('ULB<code>'); 2011 towns merged into one body share
   the key, so the town rule keeps the merged town whole.
Pure functions; `build_urban_now` reads and writes files.
"""
from __future__ import annotations

import glob
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

AP = "28"


def _key(name) -> str:
    """Comparable name: lower case, no census status '(M + OG)', no punctuation, common spelling variants."""
    s = re.sub(r"\(.*?\)", " ", str(name or "")).lower()
    s = re.sub(r"\b(m|np|ct|og|m corp|municipal corporation|municipality|nagar panchayat|part)\b", " ", s)
    s = re.sub(r"[^a-z]", "", s)
    for a, b in (("pally", "palli"), ("aa", "a"), ("ee", "i"), ("oo", "u"), ("th", "t"), ("dh", "d"), ("y", "i"),
                 ("w", "v"), ("ll", "l")):
        s = s.replace(a, b)
    return s


def _code(x) -> str:
    """'05027' / 5027 / 5027.0 -> '5027'; missing or 0 -> '' (LGD writes 0 for 'no Census 2011 code')."""
    try:
        v = int(float(x))
    except (TypeError, ValueError):
        return ""
    return str(v) if v else ""


def body_tables(ulb: pd.DataFrame, wards: pd.DataFrame) -> pd.DataFrame:
    """One row per AP urban body: ulb_code, ulb_name, type, census_code ('' if none), subdistricts (set of LGD
    subdistrict codes its wards lie in)."""
    u = ulb[ulb["state_code"].astype(str).map(_code) == AP].copy()
    w = wards[wards["state_code"].astype(str).map(_code) == AP].copy()
    w["sd"] = w["subdistrict_code"].map(_code)
    subs = w.groupby(w["local_body_code"].map(_code))["sd"].agg(lambda s: set(x for x in s if x))
    dist = w.groupby(w["local_body_code"].map(_code))["district_code"].agg(lambda s: _code(s.mode().iat[0]))
    out = pd.DataFrame({"ulb_code": u["local_body_code"].map(_code), "ulb_name": u["local_body_name"].astype(str),
                        "ulb_type": u["local_body_type_code"].astype(str),
                        "census_code": u["local_body_census_2011_code"].map(_code)})
    out["subdistricts"] = out["ulb_code"].map(subs).apply(lambda v: v if isinstance(v, set) else set())
    out["lgd_district"] = out["ulb_code"].map(dist).fillna("")
    return out.drop_duplicates("ulb_code").reset_index(drop=True)


def assign_units(units: pd.DataFrame, bodies: pd.DataFrame, lgd_villages: pd.DataFrame, xy: dict,
                 both_counts_urban: bool = True, max_km: float = 20.0, min_namesake: int = 5000,
                 overrides: dict | None = None, ct_without_body: str = "rural") -> pd.DataFrame:
    """units: unit_id, census_code, unit_type, village_town_name, rural_urban, total_population, lgd_mandal_code
    (LGD subdistrict), mandal_2011_code. xy: unit_id -> (x, y) block centre (for nearest body).
    Returns one row per unit: unit_id, urban_now (bool), ulb_code, ulb_name, basis."""
    U = units.copy()
    U["cc"], U["sd"] = U["census_code"].map(_code), U["lgd_mandal_code"].map(_code)
    U["sd11"] = U["mandal_2011_code"].map(_code)       # LGD subdistrict codes = 2011 mandal codes for unsplit mandals
    U.loc[U["sd"] == "", "sd"] = U["sd11"]
    U["k"] = U["village_town_name"].map(_key)
    U["dist"] = U["lgd_district"].map(_code) if "lgd_district" in U.columns else ""
    U["town"] = U["unit_type"].astype(str).str.title() == "Town"
    statutory = U["village_town_name"].astype(str).str.contains(r"\((?:M|NP|M Corp|M Corp\.)\b", regex=True)
    v = lgd_villages[lgd_villages["state_code"].astype(str).map(_code) == AP]
    cat = dict(zip(v["village_census_2011_code"].map(_code), v["village_category"].astype(str)))
    vdist = dict(zip(v["village_census_2011_code"].map(_code), v["district_code"].map(_code)))
    U["dist"] = [d or vdist.get(c, "") for d, c in zip(U["dist"] if isinstance(U["dist"], pd.Series) else [""] * len(U),
                                                        U["cc"])]
    by_cc = dict(zip(bodies["census_code"], bodies["ulb_code"]))
    name = dict(zip(bodies["ulb_code"], bodies["ulb_name"]))
    new = bodies[bodies["census_code"] == ""]
    new_by = {(sd, _key(r.ulb_name)): r.ulb_code for r in new.itertuples() for sd in r.subdistricts}
    sds = lambda r: [x for x in dict.fromkeys((r.sd, r.sd11)) if x]  # noqa: E731  today's mandal, then 2011 mandal
    # a new body with no ward mapping: its namesake anywhere in AP, if exactly one sizeable place has that name
    big = U[U["total_population"] >= min_namesake]
    for r in new[new["subdistricts"].map(len) == 0].itertuples():
        hit = big[big["k"] == _key(r.ulb_name)]
        if len(hit) == 1:
            new_by[(hit["sd"].iat[0], hit["k"].iat[0])] = r.ulb_code
    cover0 = {}
    for r in bodies.itertuples():
        for sd in r.subdistricts:
            cover0.setdefault(sd, []).append(r.ulb_code)


    # where each body is: its own 2011 town(s) or namesake unit, else None
    first = {}
    for r in U.itertuples():
        b = by_cc.get(r.cc) if r.town else None
        b = b or next((new_by[(x, r.k)] for x in sds(r) if (x, r.k) in new_by), None)
        if b and r.unit_id in xy:
            first.setdefault(b, []).append(xy[r.unit_id])
    centre = {b: (sum(p[0] for p in ps) / len(ps), sum(p[1] for p in ps) / len(ps)) for b, ps in first.items()}

    bdist = dict(zip(bodies["ulb_code"], bodies["lgd_district"]))

    def km(a, b):
        return math.hypot((a[0] - b[0]) * 111.32 * math.cos(math.radians((a[1] + b[1]) / 2)), (a[1] - b[1]) * 110.57)

    def near_any(uid, dist_code):
        """Nearest body in the same LGD district within max_km of the block (no body covers its mandal)."""
        p = xy.get(uid)
        if p is None:
            return None, None
        c = [(km(centre[b], p), b) for b in centre if not dist_code or bdist.get(b) == dist_code]
        c = [t for t in c if t[0] <= max_km]
        return (min(c)[1], f"nearest body in district, {min(c)[0]:.0f} km") if c else (None, None)

    def nearest(uid, cands):
        if len(cands) == 1:
            return cands[0], "covering body"
        p = xy.get(uid)
        known = [c for c in cands if c in centre]
        if p is None or not known:
            return (sorted(cands)[0], "covering body (first; no location)") if cands else (None, None)
        d = lambda c: math.hypot(centre[c][0] - p[0], centre[c][1] - p[1])  # noqa: E731
        return min(known, key=d), "nearest covering body"

    # bodies whose namesake is a 2011 town: a same-named rural village beside it ('Kanigiri (R)') joins only if LGD
    # lists it as urban
    town_named = {(new_by[(x, r.k)], r.sd) for r in U[U["town"]].itertuples() for x in sds(r) if (x, r.k) in new_by}
    ov = {_code(k): _code((v or {}).get("ulb") if isinstance(v, dict) else v) for k, v in (overrides or {}).items()}
    unknown = sorted(set(ov.values()) - set(name))
    if unknown:
        raise ValueError(f"urban_now overrides name urban bodies that are not in LGD: {unknown}")
    rows = []
    for r in U.itertuples():
        ulb, basis = None, None
        lgd = cat.get(r.cc, "")
        namesake = next((new_by[(x, r.k)] for x in sds(r) if (x, r.k) in new_by), None)
        cov = list(dict.fromkeys(b for x in sds(r) for b in cover0.get(x, [])))
        if r.cc in ov:                     # config override: a statutory merger LGD has not recorded
            ulb, basis = ov[r.cc], "override: merger not in LGD (config urban_now_rules.overrides)"
        elif r.town:
            if r.cc in by_cc:
                ulb, basis = by_cc[r.cc], "town is a body"
            elif namesake:
                ulb, basis = namesake, "town became a new body"
            elif bool(statutory.loc[r.Index]) and cov:
                ulb, basis = nearest(r.unit_id, cov)
                basis = f"statutory town merged ({basis})"
            elif lgd in ("Unmapped", "Urban") or (lgd == "Both" and both_counts_urban):
                if cov:           # a census town LGD lists as inside a body (e.g. Kanuru -> YSR Tadigadapa)
                    ulb, basis = nearest(r.unit_id, cov)
                    basis = f"census town, LGD {lgd} ({basis})"
                else:
                    ulb, basis = near_any(r.unit_id, r.dist)
                    basis = f"census town, LGD {lgd} ({basis})" if ulb else "census town with no body: rural"
            else:
                basis = "census town with no body: rural"
            if ulb is None and ct_without_body == "urban":       # rule ct_without_body: keep census towns urban
                ulb, basis = f"CT{r.cc}", "census town with no body: kept urban (rule ct_without_body)"
        else:
            if namesake and ((namesake, r.sd) not in town_named or lgd in ("Unmapped", "Urban", "Both")):
                ulb, basis = namesake, "village became a new body"
            elif lgd in ("Unmapped", "Urban") or (lgd == "Both" and both_counts_urban):
                if cov:
                    ulb, basis = nearest(r.unit_id, cov)
                    basis = f"LGD {lgd} village ({basis})"
                else:
                    ulb, basis = near_any(r.unit_id, r.dist)
                    basis = f"LGD {lgd} village ({basis})" if ulb else \
                        f"LGD {lgd} village, no urban body within {max_km:.0f} km in its district: rural"
            else:
                basis = "rural village"
        rows.append({"unit_id": r.unit_id, "urban_now": ulb is not None, "ulb_code": ulb,
                     "ulb_name": name.get(ulb, r.village_town_name if ulb else None), "basis": basis, "lgd_category": lgd or None,
                     "census_2011": "Urban" if str(r.rural_urban).strip().title() == "Urban" else "Rural"})
    return pd.DataFrame(rows)


def apply_urban_basis(units: pd.DataFrame, urban_now: pd.DataFrame) -> pd.DataFrame:
    """Units as the F20 / F21 functions read them, but with today's urban status: rural_urban = Urban / Rural by
    urban body, unit_type Town for units inside a body and census_code = 'ULB<code>' (one town per body)."""
    u = units.merge(urban_now[["unit_id", "urban_now", "ulb_code"]], on="unit_id", how="left")
    on = u["urban_now"].fillna(False).astype(bool)
    u["rural_urban"] = on.map({True: "Urban", False: "Rural"})
    if "unit_type" in u.columns:
        u["unit_type"] = on.map({True: "Town", False: "Village"})
    if "census_code" in u.columns:
        u["census_code"] = u["census_code"].astype(str).where(~on, "ULB" + u["ulb_code"].astype(str))
    return u.drop(columns=["urban_now", "ulb_code"])


def build_urban_now(data_dir: Path, lgd_dir: Path | None = None, geo: str | None = None,
                    both_counts_urban: bool = True, max_km: float = 20.0, overrides: dict | None = None,
                    min_namesake: int = 5000, ct_without_body: str = "rural") -> dict:
    from .geoversion import SilverDir
    data_dir = Path(data_dir)
    lgd_dir = Path(lgd_dir or data_dir / "bronze" / "lgd")
    pick = lambda stem: sorted(glob.glob(str(lgd_dir / f"{stem}.*.parquet")))[-1]  # noqa: E731
    files = {k: pick(k) for k in ("urban_local_bodies", "constituencies_mapping_urban", "villages")}
    sv = SilverDir(data_dir / "silver", geo)
    units = pd.read_parquet(sv / "census2011_village_pca.parquet",
                            columns=["unit_id", "census_code", "unit_type", "village_town_name", "rural_urban",
                                     "total_population", "lgd_mandal_code", "mandal_2011_code"])
    un = pd.read_parquet(sv / "census_unit_node.parquet")
    nodes = pd.read_parquet(sv / "graph_nodes.parquet", columns=["node_id", "x", "y"])
    p = un.merge(nodes, on="node_id")
    xy = {r.unit_id: (r.x, r.y) for r in p.itertuples() if pd.notna(r.x)}
    wn = sv / "census_ward_node.parquet"            # towns split into ward blocks: their wards' point
    if Path(wn).exists():
        w = pd.read_parquet(wn).merge(nodes, on="node_id").dropna(subset=["x"])
        for uid, g in w.groupby("parent_unit_id"):
            xy.setdefault(uid, (float(g["x"].mean()), float(g["y"].mean())))
    bodies = body_tables(pd.read_parquet(files["urban_local_bodies"]), pd.read_parquet(files["constituencies_mapping_urban"]))
    out = assign_units(units, bodies, pd.read_parquet(files["villages"]), xy, both_counts_urban, max_km,
                       min_namesake=min_namesake, overrides=overrides, ct_without_body=ct_without_body)
    out = out.merge(units[["unit_id", "total_population"]], on="unit_id")
    out.to_parquet(sv.out("urban_now_unit.parquet"), index=False)
    used = set(out["ulb_code"].dropna())
    checks = {
        "bodies": len(bodies), "bodies_with_people": len(used),
        "bodies_without_people": sorted(bodies.loc[~bodies["ulb_code"].isin(used), "ulb_name"].tolist()),
        "urban_people_2011": int(out.loc[out["census_2011"] == "Urban", "total_population"].sum()),
        "urban_people_now": int(out.loc[out["urban_now"], "total_population"].sum()),
        "by_basis": out.groupby("basis")["total_population"].agg(["count", "sum"]).astype(int).to_dict("index"),
    }
    manifest = {"step": "urban_now", "finished_at": datetime.now(timezone.utc).isoformat(), "geo": geo,
                "inputs": files, "checks": checks}
    (data_dir / "silver" / "_manifests").mkdir(parents=True, exist_ok=True)
    (data_dir / "silver" / "_manifests" / f"urban_now{'_' + geo if geo else ''}.json").write_text(
        json.dumps(manifest, indent=2, default=str))
    return manifest
