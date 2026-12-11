"""Past votes by 2011 census mandal (2014 / 2019 / 2024 Form-20 booth results) - for colouring mandals and the
predicted seats built from them. Aggregates only: booth totals, no personal data (golden rule 7).

Each booth is placed in ONE 2011 mandal, first rule that works:
  village        booth matched to an LGD village (T1.7) -> the village's 2011 census code -> its 2011 mandal
  lgd_mandal     booth matched to an LGD mandal (or its village has no census code) -> the mandal's 2011 code
  lgd_villages   LGD mandal created after 2011 (no census code) -> the 2011 mandal most of its villages came from
  printed_name   the mandal name printed on Form 20 (towns, unmatched booths) -> 2011 mandal of the same name in
                 the booth's district (exact, then a clear fuzzy match)
  ac_spread      none of the above: the booth's votes are shared over the 2011 mandals of its 2008 AC by estimated
                 adults (18+), the closest thing to electors the census has (golden rule 2)
Booths that still cannot be placed are counted in the coverage report, never guessed.
"""
from __future__ import annotations

import difflib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from .store import DEFAULT_DATA_DIR

FUZZY_CUTOFF = 0.85


def mkey(name) -> str:
    """Mandal name key: lower case, letters only, '(urban)' style suffixes kept as words."""
    if not isinstance(name, str):
        return ""
    s = re.sub(r"[^a-z]+", " ", name.lower())
    s = re.sub(r"\b(mandal|mandalam|m)\b", " ", s)
    return re.sub(r"\s+", "", s)


def census_mandals(census_v: pd.DataFrame) -> pd.DataFrame:
    """One row per 2011 mandal: code, name, current district, estimated adults."""
    c = census_v.assign(mandal_2011_code=census_v["mandal_2011_code"].astype(str).str.zfill(5))
    return (c.groupby("mandal_2011_code")
            .agg(mandal_name=("mandal_2011", "first"), district_code=("district_code", lambda s: s.mode().iat[0]),
                 adults=("population_18plus_2011_est", "sum"))
            .reset_index())


def place_booths(booths: pd.DataFrame, place: pd.DataFrame, lgd_villages: pd.DataFrame, lgd_mandals: pd.DataFrame,
                 census_v: pd.DataFrame, ac_parts: pd.DataFrame) -> pd.DataFrame:
    """booths: year, booth_id, ac_no, mandal (printed).  place: booth_id, unit_type, village_code, mandal_code (LGD).
    ac_parts: ac_no, district_code, mandal_2011_code, adults (2008 AC x 2011 mandal pieces from the graph).
    Returns booth_id, year, mandal_2011_code, weight, method (weights sum to 1 per placed booth)."""
    cm = census_mandals(census_v)
    known = set(cm["mandal_2011_code"])
    cv = census_v[census_v["unit_type"].astype(str).str.lower() == "village"]
    code_to_mandal = dict(zip(pd.to_numeric(cv["census_code"], errors="coerce"),
                              cv["mandal_2011_code"].astype(str).str.zfill(5)))
    v_census = dict(zip(lgd_villages["village_code"], pd.to_numeric(lgd_villages["village_census2011_code"],
                                                                    errors="coerce")))
    m_census = {k: (f"{int(v):05d}" if pd.notna(v) else None)
                for k, v in zip(lgd_mandals["mandal_code"], pd.to_numeric(lgd_mandals["mandal_census2011_code"],
                                                                          errors="coerce"))}
    lv = lgd_villages.assign(m11=lgd_villages["village_code"].map(v_census).map(code_to_mandal)).dropna(subset=["m11"])
    m_by_villages = lv.groupby("mandal_code")["m11"].agg(lambda s: s.mode().iat[0]).to_dict()
    ac_district = ac_parts.groupby("ac_no")["district_code"].agg(lambda s: s.mode().iat[0]).to_dict()
    names_by_d = {d: dict(zip(g["mandal_name"].map(mkey), g["mandal_2011_code"]))
                  for d, g in cm.groupby("district_code")}
    for d, g in cm.groupby("district_code"):                  # drop keys shared by two mandals of a district
        dup = g["mandal_name"].map(mkey).duplicated(keep=False)
        for k in g.loc[dup, "mandal_name"].map(mkey):
            names_by_d[d].pop(k, None)

    b = booths[["year", "booth_id", "ac_no", "mandal"]].merge(
        place[["booth_id", "unit_type", "village_code", "mandal_code"]], on="booth_id", how="left")
    rows, spread = [], []
    for r in b.itertuples(index=False):
        m, method = None, None
        if pd.notna(r.village_code):
            m = code_to_mandal.get(v_census.get(r.village_code))
            method = "village" if m else None
        if m is None and pd.notna(r.mandal_code):
            m = m_census.get(r.mandal_code)
            method = "lgd_mandal" if m in known else None
            if method is None:
                m = m_by_villages.get(r.mandal_code)
                method = "lgd_villages" if m else None
        if m is None:
            d = ac_district.get(r.ac_no)
            names = names_by_d.get(d, {})
            k = mkey(r.mandal)
            if k and k in names:
                m, method = names[k], "printed_name"
            elif k and names:
                best = difflib.get_close_matches(k, list(names), n=2, cutoff=FUZZY_CUTOFF)
                if len(best) == 1 or (len(best) == 2 and difflib.SequenceMatcher(None, k, best[0]).ratio()
                                      - difflib.SequenceMatcher(None, k, best[1]).ratio() >= 0.05):
                    m, method = names[best[0]], "printed_name"
        if m is not None and m in known:
            rows.append((r.booth_id, r.year, m, 1.0, method))
        else:
            spread.append((r.booth_id, r.year, r.ac_no))
    out = pd.DataFrame(rows, columns=["booth_id", "year", "mandal_2011_code", "weight", "method"])
    if spread:
        s = pd.DataFrame(spread, columns=["booth_id", "year", "ac_no"]).merge(
            ac_parts[["ac_no", "mandal_2011_code", "adults"]], on="ac_no", how="left")
        placed = s.dropna(subset=["mandal_2011_code"]).copy()
        placed["weight"] = placed["adults"] / placed.groupby("booth_id")["adults"].transform("sum")
        placed = placed[placed["weight"] > 0].assign(method="ac_spread")
        out = pd.concat([out, placed[["booth_id", "year", "mandal_2011_code", "weight", "method"]]],
                        ignore_index=True)
        lost = s[s["mandal_2011_code"].isna()][["booth_id", "year"]].drop_duplicates()
        out = pd.concat([out, lost.assign(mandal_2011_code=None, weight=1.0, method="unplaced")], ignore_index=True)
    return out


def mandal_votes(booth_votes: pd.DataFrame, booth_mandal: pd.DataFrame, parties: list[str],
                 cm: pd.DataFrame) -> pd.DataFrame:
    """booth_votes: year, booth_id, <parties>, OTHER_PARTIES, valid_votes. Wide table per (year, 2011 mandal),
    with share_<party> = party votes / valid votes."""
    cols = [p for p in parties if p in booth_votes.columns] + ["OTHER_PARTIES", "valid_votes"]
    x = booth_mandal.dropna(subset=["mandal_2011_code"]).merge(booth_votes[["booth_id", "year"] + cols],
                                                               on=["booth_id", "year"])
    for c in cols:
        x[c] = x[c].fillna(0) * x["weight"]
    out = x.groupby(["year", "mandal_2011_code"])[cols].sum()
    out["booths"] = x.groupby(["year", "mandal_2011_code"])["weight"].sum()
    out = out.reset_index().rename(columns={"mandal_2011_code": "mandal_code"})
    out.insert(1, "election", "Assembly")                  # Form-20 workbooks are assembly results
    for p in cols[:-1]:
        out[f"share_{p}"] = out[p] / out["valid_votes"].where(out["valid_votes"] > 0)
    return out.merge(cm.rename(columns={"mandal_2011_code": "mandal_code"})[["mandal_code", "mandal_name",
                                                                             "district_code"]],
                     on="mandal_code", how="left")


def coverage(booth_votes: pd.DataFrame, booth_mandal: pd.DataFrame) -> dict:
    """% of valid votes placed by each method, per year."""
    v = booth_mandal.merge(booth_votes[["booth_id", "year", "valid_votes"]], on=["booth_id", "year"])
    v["w"] = v["valid_votes"].fillna(0) * v["weight"]
    out = {}
    for y, g in v.groupby("year"):
        tot = g["w"].sum()
        out[int(y)] = {k: round(float(x / tot * 100), 2) for k, x in g.groupby("method")["w"].sum().items()}
    return out


def build_mandal_votes(data_dir: Path = DEFAULT_DATA_DIR, parties: list[str] | None = None) -> dict:
    """Read silver tables, write silver booth_mandal + mandal_votes and a manifest. Returns {'coverage': ...}."""
    from .config import load_config

    silver = data_dir / "silver"
    need = ["booth_votes_5party", "booth_place", "lgd_villages", "lgd_mandals", "census2011_village_pca",
            "graph_nodes"]
    missing = [n for n in need if not (silver / f"{n}.parquet").exists()]
    if missing:
        raise FileNotFoundError(f"Missing silver tables {missing}: run --ingest-form20, --booth-places, "
                                f"--ingest-reference, --ingest-census-village and --ingest-boundaries first")
    parties = parties or load_config().raw.get("party_columns", ["TDP", "YSRCP", "JSP", "BJP", "INC"])
    bv = pd.read_parquet(silver / "booth_votes_5party.parquet")
    place = pd.read_parquet(silver / "booth_place.parquet")
    lv = pd.read_parquet(silver / "lgd_villages.parquet", columns=["village_code", "village_census2011_code",
                                                                    "mandal_code"])
    lm = pd.read_parquet(silver / "lgd_mandals.parquet", columns=["mandal_code", "mandal_census2011_code"])
    cv = pd.read_parquet(silver / "census2011_village_pca.parquet",
                         columns=["census_code", "unit_type", "mandal_2011_code", "mandal_2011", "district_code",
                                  "population_18plus_2011_est"])
    nodes = pd.read_parquet(silver / "graph_nodes.parquet",
                            columns=["ac_2008_no", "district_code", "mandal_2011_code", "population_18plus_2011_est"])
    ac_parts = (nodes.dropna(subset=["ac_2008_no"])
                .assign(ac_no=lambda d: d["ac_2008_no"].astype(int),
                        mandal_2011_code=lambda d: d["mandal_2011_code"].astype(str).str.zfill(5))
                .groupby(["ac_no", "district_code", "mandal_2011_code"], as_index=False)["population_18plus_2011_est"]
                .sum().rename(columns={"population_18plus_2011_est": "adults"}))
    bm = place_booths(bv, place, lv, lm, cv, ac_parts)
    mv = mandal_votes(bv, bm, parties, census_mandals(cv))
    bm.to_parquet(silver / "booth_mandal.parquet", index=False)
    mv.to_parquet(silver / "mandal_votes.parquet", index=False)
    cov = coverage(bv, bm)
    (silver / "_manifests").mkdir(exist_ok=True)
    (silver / "_manifests" / "mandal_votes.json").write_text(json.dumps(
        {"step": "mandal_votes", "finished_at": datetime.now(timezone.utc).isoformat(), "coverage_pct_of_valid_votes":
         cov, "mandals": int(mv["mandal_code"].nunique()), "years": sorted(int(y) for y in mv["year"].unique())},
        indent=2))
    return {"coverage": cov, "mandals": int(mv["mandal_code"].nunique())}
