"""Tasks T1.1 + T1.2: import reference geography (LGD) and Census 2011 tables into silver.

Sources (raw files kept unchanged in data/bronze/):
  data/bronze/lgd/         Local Government Directory, daily Parquet mirror published at
                           github.com/ramSeraph/opendata (release lgd-parquet-latest), with the
                           publisher's sha256 checked and recorded in _source.json.
                           Use: districts, mandals, villages with 2011 census codes, and the
                           official village/ward -> assembly constituency mapping.
  data/bronze/census2011/  Census 2011 tables from the censusindia R package (github.com/saketlab/censusindia),
                           derived from Jolad & Singh (2026), Harvard Dataverse doi:10.7910/DVN/ON8CP8, CC BY 4.0.
                           Mandal (sub-district) population and district-level SC/ST.
                           NOT included: village-level population - needed later for maps (see DATA_SOURCES.md).

Silver outputs (Andhra Pradesh only):
  lgd_districts, lgd_mandals, lgd_villages, lgd_acs,
  lgd_village_ac (village -> AC), lgd_ward_ac (urban ward -> AC),
  census2011_mandals (undivided-AP mandal population, names only),
  census2011_districts (district PCA incl. SC/ST, 2011 district codes)

Plain-language rules:
- LGD's 'assembly_constituency_eci_code' uses united-AP numbers; current AC number = code - 119
  (same rule as the 2014 Form-20 file). Codes outside 120-294 are matched by name instead.
- Only AP rows (LGD state code 28 / census state code 28) are kept.
"""
from __future__ import annotations

import glob
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from .store import DEFAULT_DATA_DIR, ensure_layout, file_sha256

AP_STATE = "28"
ECI_OFFSET = 119
RESIDUAL_DISTRICTS_2011 = {542: "Srikakulam", 543: "Vizianagaram", 544: "Visakhapatnam", 545: "East Godavari",
                           546: "West Godavari", 547: "Krishna", 548: "Guntur", 549: "Prakasam",
                           550: "Sri Potti Sriramulu Nellore", 551: "Y.S.R.", 552: "Kurnool",
                           553: "Anantapur", 554: "Chittoor"}
KHAMMAM_2011 = 541   # 7 mandals moved to AP in 2014 (Polavaram ordinance)


def name_key(s: str) -> str:
    """Loose key for matching spellings: 'Bhimli' / 'Bhimili', 'Vijaywada' / 'Vijayawada'."""
    s = re.sub(r"\(.*?\)", "", str(s).lower())
    s = re.sub(r"[^a-z]", "", s)
    for a, b in [("aa", "a"), ("ee", "i"), ("ii", "i"), ("oo", "u"), ("th", "t"), ("dh", "d"), ("kh", "k"),
                 ("bh", "b"), ("ph", "p"), ("y", "i"), ("w", "v")]:
        s = s.replace(a, b)
    return s


def _lgd(bronze: Path, name: str) -> pd.DataFrame:
    files = sorted(glob.glob(str(bronze / "lgd" / f"{name}.*.parquet")))
    if not files:
        raise FileNotFoundError(f"LGD file '{name}.*.parquet' missing in {bronze/'lgd'}")
    return pd.read_parquet(files[-1])


def _ap(df: pd.DataFrame) -> pd.DataFrame:
    return df[df["state_code"].astype(str) == AP_STATE].copy()


def _code(s: pd.Series) -> pd.Series:
    """Census codes as nullable ints ('' / '0' / '00000' -> missing)."""
    x = pd.to_numeric(s.astype(str).str.strip(), errors="coerce")
    return x.where(x > 0).astype("Int64")


# ---------------------------------------------------------------- LGD (T1.2)
def build_lgd(bronze: Path, ac_names: pd.DataFrame | None = None) -> dict[str, pd.DataFrame]:
    districts = _ap(_lgd(bronze, "districts"))
    districts = pd.DataFrame({"district_code": districts["district_code"].astype(int),
                              "district_name": districts["district_name"],
                              "district_census2011_code": _code(districts["district_census_2011_code"])})
    mandals = _ap(_lgd(bronze, "subdistricts"))
    mandals = pd.DataFrame({"mandal_code": mandals["subdistrict_code"].astype(int),
                            "mandal_name": mandals["subdistrict_name"],
                            "district_code": mandals["district_code"].astype(int),
                            "district_name": mandals["district_name"],
                            "mandal_census2011_code": _code(mandals["subdistrict_census_2011_code"])})
    villages = _ap(_lgd(bronze, "villages"))
    villages = pd.DataFrame({"village_code": villages["village_code"].astype(int),
                             "village_name": villages["village_name"],
                             "village_status": villages["village_status"],
                             "mandal_code": villages["subdistrict_code"].astype(int),
                             "mandal_name": villages["subdistrict_name"],
                             "district_code": villages["district_code"].astype(int),
                             "district_name": villages["district_name"],
                             "village_census2011_code": _code(villages["village_census_2011_code"])})

    pri = _ap(_lgd(bronze, "constituencies_mapping_pri"))
    urb = _ap(_lgd(bronze, "constituencies_mapping_urban"))
    acs = _ap(_lgd(bronze, "assembly_constituencies"))

    # current AC number from the ECI code (united-AP numbering), name fallback
    eci = pd.concat([pri[["assembly_constituency_code", "assembly_constituency_eci_code"]],
                     urb[["assembly_constituency_code", "assembly_constituency_eci_code"]]])
    eci["e"] = pd.to_numeric(eci["assembly_constituency_eci_code"], errors="coerce")
    eci["k"] = eci["assembly_constituency_code"].astype(int)
    eci = eci[eci["e"].between(120, 294)].groupby("k")["e"].agg(lambda s: int(s.mode().iloc[0]))
    acs = pd.DataFrame({"lgd_ac_code": acs["assembly_constituency_code"].astype(int),
                        "ac_name_lgd": acs["assembly_constituency_name"],
                        "lgd_pc_code": acs["parliament_constituency_code"].astype(int),
                        "pc_name": acs["parliament_constituency_name"]})
    acs["ac_no"] = acs["lgd_ac_code"].map(eci).sub(ECI_OFFSET).astype("Int64")
    acs["ac_no_source"] = acs["ac_no"].notna().map({True: "ECI code - 119", False: None})
    if ac_names is not None:                                  # name fallback for missing / bad codes
        keys = ac_names["ac_name"].map(name_key)
        unique_names = keys[~keys.duplicated(keep=False)]     # never match on a name used by two ACs
        by_name = dict(zip(unique_names, ac_names.loc[unique_names.index, "ac_no"]))
        taken = set(acs["ac_no"].dropna())
        miss = acs["ac_no"].isna()
        guess = acs.loc[miss, "ac_name_lgd"].map(name_key).map(by_name)
        guess = guess.where(~guess.isin(taken))
        acs.loc[miss, "ac_no"] = guess.astype("Int64")
        acs.loc[miss & acs["ac_no"].notna(), "ac_no_source"] = "name match"
        acs = acs.merge(ac_names[["ac_no", "ac_name", "reserved"]], on="ac_no", how="left")

    v_ac = pd.DataFrame({"village_code": pri["village_code"].astype(int),
                         "village_census2011_code": _code(pri["village_census_2011_code"]),
                         "mandal_code": pri["subdistrict_code"].astype(int),
                         "district_code": pri["district_code"].astype(int),
                         "lgd_ac_code": pri["assembly_constituency_code"].astype(int)})
    v_ac = v_ac.merge(acs[["lgd_ac_code", "ac_no"]], on="lgd_ac_code", how="left").drop_duplicates()
    w_ac = pd.DataFrame({"ward_code": urb["ward_code"].astype(str), "ward_name": urb["ward_name"],
                         "local_body_code": urb["local_body_code"].astype(int),
                         "local_body_name": urb["local_body_name"],
                         "local_body_type": urb["local_body_type_name"],
                         "district_code": urb["district_code"].astype(int),
                         "lgd_ac_code": urb["assembly_constituency_code"].astype(int)})
    w_ac = w_ac.merge(acs[["lgd_ac_code", "ac_no"]], on="lgd_ac_code", how="left").drop_duplicates()
    return {"lgd_districts": districts, "lgd_mandals": mandals, "lgd_villages": villages, "lgd_acs": acs,
            "lgd_village_ac": v_ac, "lgd_ward_ac": w_ac}


# ---------------------------------------------------------------- Census 2011 (T1.1)
def build_census(bronze: Path) -> dict[str, pd.DataFrame]:
    import pyreadr

    sub = pyreadr.read_r(str(bronze / "census2011" / "census_subdistricts_2011.rda"))["census_subdistricts_2011"]
    sub = sub[sub["state_code"] == int(AP_STATE)]
    pca = pyreadr.read_r(str(bronze / "census2011" / "census_2011_pca.rda"))["census_2011_pca"]
    pca = pca[pca["state_code"] == int(AP_STATE)].copy()

    pca["district_code"] = pca["district_code"].astype(int)
    pca["residual_ap"] = pca["district_code"].isin(RESIDUAL_DISTRICTS_2011)
    districts = pca[["district_code", "district", "residual_ap", "households", "population", "males", "females",
                     "population_0_6", "sc_population", "st_population", "literate", "workers"]].copy()
    for c in districts.columns[3:]:
        districts[c] = districts[c].astype("int64")

    code_by_name = dict(zip(districts["district"], districts["district_code"]))
    mandals = pd.DataFrame({"district_2011": sub["district"], "district_census2011_code": sub["district"].map(code_by_name),
                            "mandal_name_2011": sub["subdistrict"],
                            "population": sub["population"].astype("int64"), "males": sub["males"],
                            "females": sub["females"], "households": sub["households"]})
    mandals["residual_ap_district"] = mandals["district_census2011_code"].isin(RESIDUAL_DISTRICTS_2011)
    mandals["khammam"] = mandals["district_census2011_code"].eq(KHAMMAM_2011)
    return {"census2011_districts": districts, "census2011_mandals": mandals}


# ---------------------------------------------------------------- runner
def ingest_reference(data_dir: Path = DEFAULT_DATA_DIR) -> dict:
    ensure_layout(data_dir)
    bronze, silver = data_dir / "bronze", data_dir / "silver"
    ac_names = None
    br = silver / "booth_results.parquet"
    if br.exists():                                            # canonical AC names from the Form-20 import
        ac_names = pd.read_parquet(br, columns=["ac_no", "ac_name", "reserved"]).drop_duplicates("ac_no")

    tables = {**build_lgd(bronze, ac_names), **build_census(bronze)}
    for name, df in tables.items():
        df.to_parquet(silver / f"{name}.parquet", index=False)

    acs, d = tables["lgd_acs"], tables["census2011_districts"]
    checks = {
        "lgd_districts": len(tables["lgd_districts"]),
        "lgd_mandals": len(tables["lgd_mandals"]),
        "lgd_mandals_with_census_code": int(tables["lgd_mandals"]["mandal_census2011_code"].notna().sum()),
        "lgd_villages": len(tables["lgd_villages"]),
        "lgd_acs": len(acs), "lgd_acs_with_ac_no": int(acs["ac_no"].notna().sum()),
        "lgd_acs_by_name_match": acs.loc[acs["ac_no_source"] == "name match", "ac_name_lgd"].tolist(),
        "lgd_ac_numbers_unique": bool(acs["ac_no"].dropna().is_unique),
        "villages_mapped_to_ac": int(tables["lgd_village_ac"]["village_code"].nunique()),
        "villages_mapped_to_more_than_one_ac": int((tables["lgd_village_ac"].groupby("village_code")["ac_no"].nunique() > 1).sum()),
        "urban_wards_mapped_to_ac": int(tables["lgd_ward_ac"]["ward_code"].nunique()),
        "census_residual_13_district_population": int(d.loc[d["residual_ap"], "population"].sum()),
        "census_residual_13_district_sc": int(d.loc[d["residual_ap"], "sc_population"].sum()),
        "census_residual_13_district_st": int(d.loc[d["residual_ap"], "st_population"].sum()),
        "census_mandals_undivided_ap": len(tables["census2011_mandals"]),
    }
    inputs = [{"file": str(p.relative_to(bronze)), "sha256": file_sha256(p)}
              for p in sorted(list((bronze / "lgd").glob("*.parquet")) + list((bronze / "census2011").glob("*.rda")))]
    manifest = {"step": "ingest_reference", "finished_at": datetime.now(timezone.utc).isoformat(),
                "inputs": inputs, "checks": checks, "outputs": sorted(tables)}
    (silver / "_manifests").mkdir(exist_ok=True)
    (silver / "_manifests" / "ingest_reference.json").write_text(json.dumps(manifest, indent=2, default=str))
    return manifest
