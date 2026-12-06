"""Task T1.3: Census 2011 mandal-level PCA with new-district mapping -> district populations.

Source: the user's workbook 'Cencus_for_projections_with_new_district.xlsx', sheet 'Sheet1'
(Census 2011 Primary Census Abstract by mandal / sub-district and Rural/Urban, 13 residual AP districts,
each row tagged with its NEW district). Raw copy: data/bronze/census2011/AP_2011_PCA_mandal_new_district.xlsx

Also needs (from `delim --ingest-reference`): silver lgd_districts, lgd_mandals, census2011_mandals.

Outputs (data/silver/):
  census2011_mandal_pca.parquet   one row per mandal x Rural/Urban; key PCA columns + new district (LGD code)
  district_population.parquet     population (+ SC / ST) per district for district_map 28 and 13,
                                  census_base 2011  -> read by the allocation stage
  _manifests/ingest_census_mandal.json

Rules:
- Totals must equal the official 13-district total 4,93,86,799 (checked).
- New-district names are matched to LGD district codes; every one of the 28 must match.
- Mandals moved from Khammam in 2014 are not in the workbook. The 5 WHOLE mandals (census codes 4731-4735)
  are added from census2011_mandals with population and households only (SC/ST unknown -> left empty,
  flagged). The partly transferred villages of Bhadrachalam / Burgampadu (~0.1% of AP) need village-level
  data and are not yet included.
- For the 13-district map, the 2014 transfer put Kunavaram, Chinturu, VR Puram in East Godavari and
  Velairpadu, Kukunoor in West Godavari.
"""
from __future__ import annotations

import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from .store import DEFAULT_DATA_DIR, ensure_layout, file_sha256

OFFICIAL_13_DISTRICT_TOTAL = 49_386_799
BRONZE_NAME = "AP_2011_PCA_mandal_new_district.xlsx"
KEEP = {"TOT_P": "population", "No_HH": "households", "TOT_M": "males", "TOT_F": "females", "P_06": "population_0_6",
        "P_SC": "sc", "P_ST": "st", "P_LIT": "literate", "TOT_WORK_P": "workers", "MAINWORK_P": "main_workers",
        "MAIN_CL_P": "cultivators", "MAIN_AL_P": "agri_labourers", "NON_WORK_P": "non_workers"}
# 2014 transfer from Khammam: census code -> (2011 mandal name in census2011_mandals, old AP district after 2014)
TRANSFERRED_WHOLE = {4731: ("Kunavaram", "East Godavari"), 4732: ("Chintur", "East Godavari"),
                     4733: ("Vararamachandrapuram", "East Godavari"), 4734: ("Velairpadu", "West Godavari"),
                     4735: ("Kukunoor", "West Godavari")}
OLD_DISTRICT_CODES = {"Srikakulam": 542, "Vizianagaram": 543, "Visakhapatnam": 544, "East Godavari": 545,
                      "West Godavari": 546, "Krishna": 547, "Guntur": 548, "Prakasam": 549,
                      "Sri Potti Sriramulu Nellore": 550, "Y.S.R.": 551, "Kurnool": 552, "Anantapur": 553,
                      "Chittoor": 554}


def district_key(name: str) -> str:
    s = str(name).lower().replace("dr. b.r.", "").replace("ambedkar", "").replace("y.s.r.", "ysr")
    return re.sub(r"[^a-z]", "", s)


def read_workbook(path: Path) -> pd.DataFrame:
    raw = pd.read_excel(path, sheet_name="Sheet1", dtype={"Sub District Code": str})
    missing = {"District Name", "New District Name", "Name", "Sub District Code", "TRU", *KEEP} - set(raw.columns)
    if missing:
        raise ValueError(f"{path.name}: missing columns {sorted(missing)}")
    df = pd.DataFrame({"old_district": raw["District Name"].str.strip(),
                       "new_district_name": raw["New District Name"].str.strip(),
                       "mandal_name": raw["Name"].str.strip(),
                       "mandal_census2011_code": raw["Sub District Code"].astype(int),
                       "tru": raw["TRU"].str.strip()})
    for src, dst in KEEP.items():
        df[dst] = pd.to_numeric(raw[src], errors="raise").astype("Int64")
    df["source"] = "workbook PCA"
    return df


def attach_lgd_districts(df: pd.DataFrame, lgd_districts: pd.DataFrame) -> pd.DataFrame:
    lookup = {district_key(n): (int(c), n) for c, n in zip(lgd_districts["district_code"], lgd_districts["district_name"])}
    keys = df["new_district_name"].map(district_key)
    unmatched = sorted(set(df.loc[~keys.isin(lookup), "new_district_name"]))
    if unmatched:
        raise ValueError(f"New district names not found in LGD: {unmatched}")
    df["district_code"] = keys.map(lambda k: lookup[k][0])
    df["district_name"] = keys.map(lambda k: lookup[k][1])
    return df


def transferred_rows(census_mandals: pd.DataFrame, lgd_mandals: pd.DataFrame, lgd_districts: pd.DataFrame) -> pd.DataFrame:
    kh = census_mandals[census_mandals["khammam"]]
    rows = []
    for code, (name2011, old_district) in TRANSFERRED_WHOLE.items():
        hit = kh[kh["mandal_name_2011"].str.lower() == name2011.lower()]
        if len(hit) != 1:
            raise ValueError(f"Transferred mandal {name2011} not found once in census2011_mandals")
        lgd = lgd_mandals[lgd_mandals["mandal_census2011_code"] == code]
        if lgd.empty:
            raise ValueError(f"Census code {code} not in LGD mandals")
        r = hit.iloc[0]
        rows.append({"old_district": old_district, "new_district_name": lgd.iloc[0]["district_name"],
                     "mandal_name": lgd.iloc[0]["mandal_name"], "mandal_census2011_code": code, "tru": "Total",
                     "population": int(r["population"]),
                     "households": int(r["households"]) if pd.notna(r["households"]) else pd.NA,
                     "males": int(r["males"]) if pd.notna(r["males"]) else pd.NA,
                     "females": int(r["females"]) if pd.notna(r["females"]) else pd.NA,
                     "source": "transferred from Khammam 2014 (population only)"})
    out = pd.DataFrame(rows)
    for c in KEEP.values():
        if c not in out:
            out[c] = pd.NA
        out[c] = out[c].astype("Int64")
    return attach_lgd_districts(out, lgd_districts)


def district_population(m: pd.DataFrame) -> pd.DataFrame:
    """Population per district for both maps (feeds the allocation stage)."""
    agg = dict(population=("population", "sum"), sc=("sc", "sum"), st=("st", "sum"),
               mandals=("mandal_census2011_code", "nunique"),
               population_without_scst=("sc", lambda s: int(m.loc[s.index][s.isna()]["population"].sum())))
    d28 = m.groupby(["district_code", "district_name"]).agg(**agg).reset_index()
    d28 = d28.rename(columns={"district_code": "district_code_num"})
    d28["district_code"] = "LGD-" + d28["district_code_num"].astype(str)
    d28["district_map"] = 28
    d13 = m.groupby("old_district").agg(**agg).reset_index().rename(columns={"old_district": "district_name"})
    d13["district_code"] = "C11-" + d13["district_name"].map(OLD_DISTRICT_CODES).astype(str)
    d13["district_map"] = 13
    out = pd.concat([d28, d13], ignore_index=True)
    out["census_base"] = 2011
    cols = ["district_code", "district_name", "district_map", "census_base", "population", "sc", "st",
            "population_without_scst", "mandals"]
    return out[cols].sort_values(["district_map", "district_code"]).reset_index(drop=True)


def ingest_census_mandal(path: str | Path | None = None, data_dir: Path = DEFAULT_DATA_DIR) -> dict:
    ensure_layout(data_dir)
    bronze = data_dir / "bronze" / "census2011"
    bronze.mkdir(parents=True, exist_ok=True)
    target = bronze / BRONZE_NAME
    if path is not None and Path(path).resolve() != target.resolve():
        shutil.copy2(path, target)
    if not target.exists():
        raise FileNotFoundError(f"{target} missing - pass the workbook path")
    silver = data_dir / "silver"
    lgd_d = pd.read_parquet(silver / "lgd_districts.parquet")
    lgd_m = pd.read_parquet(silver / "lgd_mandals.parquet")
    cen_m = pd.read_parquet(silver / "census2011_mandals.parquet")

    wb = attach_lgd_districts(read_workbook(target), lgd_d)
    total = int(wb["population"].sum())
    if total != OFFICIAL_13_DISTRICT_TOTAL:
        raise ValueError(f"Workbook total {total:,} != official 13-district total {OFFICIAL_13_DISTRICT_TOTAL:,}")
    tr = transferred_rows(cen_m, lgd_m, lgd_d)
    mandals = pd.concat([wb, tr], ignore_index=True)
    mandals.to_parquet(silver / "census2011_mandal_pca.parquet", index=False)
    dp = district_population(mandals)
    dp.to_parquet(silver / "district_population.parquet", index=False)

    lgd_codes = set(lgd_m["mandal_census2011_code"].dropna().astype(int))
    checks = {
        "workbook_rows": len(wb), "workbook_population": total,
        "workbook_sc": int(wb["sc"].sum()), "workbook_st": int(wb["st"].sum()),
        "new_districts": int(wb["district_code"].nunique()),
        "mandal_codes_in_lgd_pct_population": round(float(wb.loc[wb["mandal_census2011_code"].isin(lgd_codes), "population"].sum() / total * 100), 2),
        "transferred_mandals_added": tr["mandal_name"].tolist(),
        "transferred_population_added": int(tr["population"].sum()),
        "total_population_used": int(mandals["population"].sum()),
        "not_included": "villages of Bhadrachalam / Burgampadu transferred in 2014 (~0.1% of AP) - need village data",
    }
    manifest = {"step": "ingest_census_mandal", "finished_at": datetime.now(timezone.utc).isoformat(),
                "inputs": [{"file": target.name, "sha256": file_sha256(target)}], "checks": checks,
                "outputs": ["census2011_mandal_pca", "district_population"]}
    (silver / "_manifests").mkdir(exist_ok=True)
    (silver / "_manifests" / "ingest_census_mandal.json").write_text(json.dumps(manifest, indent=2, default=str))
    return manifest
