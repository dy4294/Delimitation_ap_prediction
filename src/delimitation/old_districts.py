"""The 13 districts AP had before April 2022 (Census 2011 districts), as a geography version for scenario alt_13d.

The model's building blocks, outlines and votes are the same as in the source version (default geo2, the corrected
map data); only their district changes: each 2011 mandal belongs to its Census 2011 district, and the mandals
transferred from Khammam in 2014 belong to East / West Godavari (config `khammam_transfer_old_districts`, CONFIRMED).
The 13 districts get codes 'LGD-<Census 2011 district code>' (542-554), which no present-day LGD district uses, so
every stage and page works on them unchanged. Mandals never cross a 2011 district line, so no block is split.

Writes data/silver/<out>/ (default geo13): every table of the source version (district columns remapped), the
census table with its district columns remapped, and district_population with the 13 districts under those codes.
Population totals per district must equal the Census 2011 district totals (checked).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

PREFIX = "LGD-"


def mandal_old_district(units: pd.DataFrame, khammam: dict) -> tuple[pd.Series, dict]:
    """2011 mandal code (5 digits) -> Census 2011 district code (int), and code -> name. Units of Khammam (2014
    transfer) go to the district config names for their mandal."""
    u = units[["mandal_2011_code", "district_2011_code", "district_2011"]].copy()
    u["m"] = u["mandal_2011_code"].astype(str).str.zfill(5)
    names = (u[u["district_2011"] != "Khammam"].drop_duplicates("district_2011_code")
             .set_index("district_2011")["district_2011_code"].astype(int).to_dict())
    m = u.groupby("m")["district_2011_code"].agg(lambda s: int(s.mode().iat[0]))
    nm = u.groupby("m")["district_2011"].agg(lambda s: s.mode().iat[0])
    for code, dist in khammam.items():
        c = str(code).zfill(5)
        if c in m.index:
            m[c] = names[dist]
    left = sorted(nm[nm.eq("Khammam") & ~nm.index.isin([str(k).zfill(5) for k in khammam])].index)
    if left:
        raise ValueError(f"Khammam mandals with no old district in config khammam_transfer_old_districts: {left}")
    return m, {v: k for k, v in names.items()}


def build_old_districts(data_dir: Path, khammam: dict, src: str | None = "geo2", out: str = "geo13") -> dict:
    data_dir = Path(data_dir)
    silver = data_dir / "silver"
    srcdir = silver / src if src else silver
    dest = silver / out
    dest.mkdir(parents=True, exist_ok=True)
    units = pd.read_parquet(silver / "census2011_village_pca.parquet")
    m2d, dname = mandal_old_district(units, khammam)

    def code_of(mandal: pd.Series) -> pd.Series:
        return mandal.astype(str).str.split(".").str[0].str.zfill(5).map(m2d)

    done = []
    for p in sorted(srcdir.glob("*.parquet")):
        df = pd.read_parquet(p)
        if p.stem == "graph_nodes":
            df["district_code"] = code_of(df["mandal_2011_code"]).astype(int)
            df["district_current"] = df["district_code"].map(dname)
        elif p.stem == "map_villages" and "district_code" in df.columns:
            dc = code_of(df["mandal_2011_code"])
            df["district_code"] = dc.where(df["district_code"].notna()).astype("Int64")   # towns keep no district
        elif p.stem == "map_mandals" and "district_lgd" in df.columns:
            df["district_lgd"] = code_of(df["mandal_2011_code"]).astype("Int64")
        elif p.stem == "mandal_votes" and "district_code" in df.columns:
            df["district_code"] = code_of(df["mandal_code"]).astype("Int64")
        df.to_parquet(dest / p.name, index=False)
        done.append(p.stem)
    u = units.copy()
    u["district_code"] = code_of(u["mandal_2011_code"]).astype(int)
    u["district_current"] = u["district_code"].map(dname)
    u.to_parquet(dest / "census2011_village_pca.parquet", index=False)
    dp = pd.read_parquet(silver / "district_population.parquet")
    d13 = dp[dp["district_map"] == 13].copy()
    d13["district_code"] = PREFIX + d13["district_code"].astype(str).str.split("-").str[-1]
    dp = pd.concat([dp[dp["district_map"] != 13], d13], ignore_index=True)
    dp.to_parquet(dest / "district_population.parquet", index=False)
    # checks: graph population per old district = Census 2011 district totals; every mandal in one district
    nodes = pd.read_parquet(dest / "graph_nodes.parquet")
    g = nodes.groupby("district_code")["total_population"].sum()
    want = d13.assign(c=d13["district_code"].str.replace(PREFIX, "").astype(int)).set_index("c")["population"]
    bad = {int(c): (int(g.get(c, 0)), int(p)) for c, p in want.items() if int(g.get(c, 0)) != int(p)}
    if bad:
        raise AssertionError(f"Old-district populations differ from Census 2011: {bad}")
    if nodes.groupby("mandal_2011_code")["district_code"].nunique().gt(1).any():
        raise AssertionError("A 2011 mandal falls in two old districts")
    checks = {"districts": int(len(g)), "population": int(g.sum()), "tables": done + ["census2011_village_pca",
                                                                                     "district_population"],
              "source_version": src or "original"}
    (silver / "_manifests").mkdir(exist_ok=True)
    (silver / "_manifests" / f"old_districts_{out}.json").write_text(json.dumps(
        {"step": "old_districts", "finished_at": datetime.now(timezone.utc).isoformat(), "checks": checks}, indent=2))
    return checks
