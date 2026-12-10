"""Task T1.1 (+ closes the T1.3 gap): Census 2011 village / town / ward population for TODAY's Andhra Pradesh.

Sources, kept unchanged in data/bronze/census2011/ (see docs/DATA_SOURCES.md):
  pca_tv/   PCA TV - Primary Census Abstract at town, village and ward level, one file per 2011 district:
            13 residual districts (2811-2823) + Khammam (2810). Either the census originals
            'DDW_PCA28xx_2011_MDDS with UI.xlsx' or the extracts 'PCA_TV_28xx.csv' + 'PCA_TV_WARDS_28xx.csv'.
  DDW-2800C-13.xls             Census C-13 single-year age by district and residence (for the 18+ estimate).
  AP_2011_PCA_mandal_new_district.xlsx   the T1.3 workbook: 2011 mandal -> current district.
Also uses silver lgd_districts (required) and lgd_villages (optional, from `delim --ingest-reference`).

Silver outputs:
  census2011_village_pca.parquet   one row per village / town part in present-day AP (key unit_id)
  census2011_ward_pca.parquet      town wards (key ward_id), linked by parent_unit_id
  district_population.parquet      REPLACES the T1.3 table: now complete (transferred villages + SC/ST included)
  _manifests/ingest_census_village.json

Plain-language rules (values live in config.yaml):
- Today's AP = 13 residual districts + the parts of Khammam moved by Act 19 of 2014 (rule khammam_transfer_2014).
- A town can appear as 'X (M Corp. + OG)' and as its component 'X (M Corp.)' in the same mandal: keep the
  larger row (it includes the parts). Checked: towns then add up to each mandal's urban total.
- Current district: LGD village record when available (villages), otherwise the 2011 mandal's district from the
  T1.3 workbook; transferred Khammam areas per rule khammam_transfer_districts.
- 18+ is ESTIMATED (rule adult_18plus_method) and is not electors - never use it for boundaries or quotas.
"""
from __future__ import annotations

import io
import json
import re
import shutil
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import pandas as pd

from .config import DEFAULT_PATH as DEFAULT_CONFIG, load_config
from .ingest_census_mandal import BRONZE_NAME as MANDAL_WORKBOOK, OLD_DISTRICT_CODES, attach_lgd_districts, read_workbook
from .store import DEFAULT_DATA_DIR, ensure_layout, file_sha256

OFFICIAL_AP_2011 = 49_577_103          # Census 2011 population of present-day Andhra Pradesh
KHAMMAM = "541"
NUM = ["No_HH", "TOT_P", "TOT_M", "TOT_F", "P_06", "P_SC", "P_ST"]
TEXT = ["State", "District", "Subdistt", "Town/Village", "Ward", "EB", "Level", "Name", "TRU"]
C13 = "DDW-2800C-13.xls"


def round_half_up(x: float) -> int:
    return int(Decimal(str(x)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


# ---------------------------------------------------------------- read
def _clean(df: pd.DataFrame, src: str) -> pd.DataFrame:
    df = df[[c for c in TEXT + NUM if c in df.columns]].copy()
    for c in TEXT:
        df[c] = df[c].astype(str).str.replace(r"\s+", " ", regex=True).str.strip()
    for c in NUM:
        df[c] = pd.to_numeric(df[c], errors="raise").astype(int)
    df["src_file"] = src
    return df


def read_pca_tv(folder: Path) -> pd.DataFrame:
    """All levels (DISTRICT, SUB-DISTRICT, TOWN, VILLAGE, WARD) of the 14 PCA TV files."""
    frames = []
    originals = sorted(folder.glob("DDW_PCA28*_2011_MDDS*.xlsx"))
    if originals:
        for f in originals:
            frames.append(_clean(pd.read_excel(f, dtype=str), f.name))
    else:
        for f in sorted(folder.glob("PCA_TV_28*.csv")) + sorted(folder.glob("PCA_TV_WARDS_28*.csv")):
            txt = re.sub(r"\n(?!28,|#|$)", " ", f.read_text(encoding="utf-8"))   # names with line breaks
            frames.append(_clean(pd.read_csv(io.StringIO(txt), dtype=str, comment="#"), f.name))
    if not frames:
        raise FileNotFoundError(f"No PCA TV files in {folder}")
    tv = pd.concat(frames, ignore_index=True)
    bad = ~tv["Level"].isin(["DISTRICT", "SUB-DISTRICT", "TOWN", "VILLAGE", "WARD"])
    if bad.any():
        raise ValueError(f"{int(bad.sum())} rows with an unknown Level (shifted columns?)")
    return tv


def adult_shares(c13_path: Path) -> pd.DataFrame:
    """18+ / 7+ (and 0-6 share) per 2011 district x Rural/Urban from Census C-13. 'Age not stated' left out."""
    x = pd.read_excel(c13_path, header=None, skiprows=7)
    x.columns = ["tab", "st", "dt", "area", "age", "T_P", "T_M", "T_F", "R_P", "R_M", "R_F", "U_P", "U_M", "U_F"]
    x = x.dropna(subset=["area"])
    x = x[x["dt"].between(541, 554)]
    x = x[~x["age"].astype(str).isin(["All ages", "Age not stated"])]
    x["age_n"] = x["age"].astype(str).str.replace("+", "", regex=False).astype(int)
    rows = []
    for dt, g in x.groupby("dt"):
        for tru, col in (("Rural", "R_P"), ("Urban", "U_P")):
            p06, p7, p18 = (g.loc[g.age_n <= 6, col].sum(), g.loc[g.age_n >= 7, col].sum(), g.loc[g.age_n >= 18, col].sum())
            if p7 > 0:
                rows.append({"District": f"{int(dt):03d}", "TRU": tru, "c13_0_6": int(p06), "c13_7plus": int(p7),
                             "c13_18plus": int(p18), "share": p18 / p7, "c06": p06 / (p06 + p7)})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- transform
def select_units(tv: pd.DataFrame) -> pd.DataFrame:
    """Villages + one row per (mandal, town code): the largest, i.e. 'M Corp. + OG' over its component."""
    v = tv[tv.Level == "VILLAGE"]
    t = (tv[tv.Level == "TOWN"].sort_values("TOT_P", ascending=False)
         .drop_duplicates(["Subdistt", "Town/Village"]))
    return pd.concat([v, t]).sort_index()


def present_day_ap(units: pd.DataFrame, rule: dict) -> pd.DataFrame:
    """Drop Khammam areas that stayed in Telangana (rule khammam_transfer_2014)."""
    kh = units["District"] == KHAMMAM
    keep = ~kh | units["Subdistt"].isin(rule["whole_mandals"])
    for code, spec in rule["partial_mandals"].items():
        keep |= kh & (units["Subdistt"] == code) & ~units["Town/Village"].isin(spec["stays_in_telangana"])
    return units[keep].copy()


def estimate_adults(units: pd.DataFrame, shares: pd.DataFrame) -> pd.DataFrame:
    """est = (TOT_P - P_06) x share; low/high = est vs a slope-adjusted version raked to the same cell totals."""
    s = shares.set_index(["District", "TRU"])
    key = list(zip(units["District"], units["TRU"]))
    missing = sorted(set(key) - set(s.index))
    if missing:
        raise ValueError(f"No C-13 share for {missing}")
    u = units.copy()
    u["share_18plus_of_7plus"] = [s.at[k, "share"] for k in key]
    p7 = u["TOT_P"] - u["P_06"]
    u["est"] = [round_half_up(p * r) for p, r in zip(p7, u["share_18plus_of_7plus"])]
    b = float(shares["share"].cov(shares["c06"]) / shares["c06"].var()) if len(shares) > 2 else 0.0
    c06 = pd.Series([s.at[k, "c06"] for k in key], index=u.index)
    own06 = (u["P_06"] / u["TOT_P"]).where(u["TOT_P"] >= 50)
    adj_share = (u["share_18plus_of_7plus"] + b * (own06 - c06)).fillna(u["share_18plus_of_7plus"]).clip(0.40, 0.95)
    adj = p7 * adj_share
    grp = [u["District"], u["TRU"]]
    total = adj.groupby(grp).transform("sum")
    adj = (adj * u["est"].groupby(grp).transform("sum") / total.where(total > 0)).fillna(0)
    adj = adj.clip(upper=p7).round().astype(int)
    u["low"] = pd.concat([u["est"], adj], axis=1).min(axis=1)
    u["high"] = pd.concat([u["est"], adj], axis=1).max(axis=1)
    return u


def anomaly_flags(u: pd.DataFrame) -> pd.Series:
    pop, hh = u["TOT_P"], u["No_HH"]
    sr = u["TOT_F"] / u["TOT_M"].where(u["TOT_M"] > 0) * 1000
    hs = pop / hh.where(hh > 0)
    f = pd.DataFrame({
        "SEX_RATIO_EXTREME": (pop >= 200) & ((sr > 2000) | (sr < 500) | u["TOT_M"].eq(0)),
        "HH_SIZE_OUTSIDE_2_8": (hs < 2) | (hs > 8),
        "CHILD_SHARE_OVER_25PCT": (pop >= 200) & (u["P_06"] / pop > 0.25)}, index=u.index)
    return f.apply(lambda r: ";".join(c for c in f.columns if r[c]), axis=1)


def assign_districts(u: pd.DataFrame, mandal_district: dict, transfer_district: dict,
                     lgd_districts: pd.DataFrame, lgd_villages: pd.DataFrame | None) -> pd.DataFrame:
    """Current district (LGD code + name) per unit. LGD village record wins for villages when present."""
    u = u.copy()
    u["new_district_name"] = u["Subdistt"].map(mandal_district)
    tr = u["Subdistt"].isin(transfer_district)
    u.loc[tr, "new_district_name"] = u.loc[tr, "Subdistt"].map(transfer_district)
    if u["new_district_name"].isna().any():
        raise ValueError(f"No district for mandals {sorted(u.loc[u.new_district_name.isna(), 'Subdistt'].unique())}")
    u = attach_lgd_districts(u, lgd_districts)
    u["mapping_basis"] = "2011 mandal -> district (T1.3 workbook)"
    u.loc[tr, "mapping_basis"] = "Khammam transfer 2014 (config khammam_transfer_districts)"
    u["lgd_village_code"] = pd.array([pd.NA] * len(u), dtype="Int64")
    u["lgd_mandal_code"] = pd.array([pd.NA] * len(u), dtype="Int64")
    u["lgd_mandal_name"] = pd.NA
    u["district_disagrees_with_lgd"] = False
    if lgd_villages is not None and len(lgd_villages):
        lv = lgd_villages.dropna(subset=["village_census2011_code"]).copy()
        lv["code6"] = lv["village_census2011_code"].astype(int).map(lambda c: f"{c:06d}")
        lv = lv.drop_duplicates("code6").set_index("code6")
        hit = (u["Level"] == "VILLAGE") & u["Town/Village"].isin(lv.index)
        rec = lv.reindex(u.loc[hit, "Town/Village"])
        u.loc[hit, "lgd_village_code"] = rec["village_code"].astype("Int64").to_numpy()
        u.loc[hit, "lgd_mandal_code"] = rec["mandal_code"].astype("Int64").to_numpy()
        u.loc[hit, "lgd_mandal_name"] = rec["mandal_name"].to_numpy()
        lgd_d = rec["district_code"].astype(int).to_numpy()
        u.loc[hit, "district_disagrees_with_lgd"] = u.loc[hit, "district_code"].to_numpy() != lgd_d
        names = dict(zip(lgd_districts["district_code"].astype(int), lgd_districts["district_name"]))
        u.loc[hit, "district_code"] = lgd_d
        u.loc[hit, "district_name"] = [names.get(c, n) for c, n in zip(lgd_d, rec["district_name"])]
        u.loc[hit, "mapping_basis"] = "LGD village record"
    return u


def district_population(v: pd.DataFrame, transfer_old: dict) -> pd.DataFrame:
    """Same schema as T1.3's table (feeds the allocation stage), now built from villages and towns.
    28-district map: current LGD district. 13-district map: 2011 district, with the Khammam transfer placed in
    East / West Godavari (rule khammam_transfer_old_districts)."""
    agg = dict(population=("total_population", "sum"), sc=("sc_population", "sum"), st=("st_population", "sum"),
               mandals=("mandal_2011_code", "nunique"))
    d28 = v.groupby(["district_code", "district_current"]).agg(**agg).reset_index()
    d28["district_code"] = "LGD-" + d28["district_code"].astype(str)
    d28 = d28.rename(columns={"district_current": "district_name"})
    d28["district_map"] = 28
    kh = v["district_2011_code"] == KHAMMAM
    old = v["district_2011"].where(~kh, v["mandal_2011_code"].map(transfer_old))
    unknown = sorted(set(old.dropna()) - set(OLD_DISTRICT_CODES)) + (["<none>"] if old.isna().any() else [])
    if unknown:
        raise ValueError(f"No 2011 district code for {unknown}")
    d13 = v.assign(district_name=old).groupby("district_name").agg(**agg).reset_index()
    d13["district_code"] = "C11-" + d13["district_name"].map(OLD_DISTRICT_CODES).astype(str)
    d13["district_map"] = 13
    out = pd.concat([d28, d13], ignore_index=True)
    out["census_base"] = 2011
    out["population_without_scst"] = 0          # SC/ST now known everywhere (T1.3 left transferred mandals blank)
    cols = ["district_code", "district_name", "district_map", "census_base", "population", "sc", "st",
            "population_without_scst", "mandals"]
    return out[cols].sort_values(["district_map", "district_code"]).reset_index(drop=True)


def build(tv: pd.DataFrame, shares: pd.DataFrame, cfg, mandal_district: dict, lgd_districts: pd.DataFrame,
          lgd_villages: pd.DataFrame | None = None) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    units = present_day_ap(select_units(tv), cfg.rule("khammam_transfer_2014"))
    units = estimate_adults(units, shares)
    units["anomaly_flag"] = anomaly_flags(units)
    units = assign_districts(units, mandal_district, cfg.rule("khammam_transfer_districts"), lgd_districts, lgd_villages)
    sd_name = tv[(tv.Level == "SUB-DISTRICT") & (tv.TRU == "Total")].drop_duplicates("Subdistt").set_index("Subdistt")["Name"]
    dname = tv[(tv.Level == "DISTRICT") & (tv.TRU == "Total")].drop_duplicates("District").set_index("District")["Name"]
    split = units[units.Level == "TOWN"].groupby("Town/Village")["Subdistt"].transform("nunique").gt(1)
    v = pd.DataFrame({
        "unit_id": units["Subdistt"] + "_" + units["Town/Village"],
        "district_code": units["district_code"].astype(int), "district_current": units["district_name"],
        "district_2011_code": units["District"], "district_2011": units["District"].map(dname),
        "mandal_2011_code": units["Subdistt"], "mandal_2011": units["Subdistt"].map(sd_name),
        "lgd_mandal_code": units["lgd_mandal_code"], "lgd_mandal_name": units["lgd_mandal_name"],
        "unit_type": units["Level"].str.title(), "census_code": units["Town/Village"],
        "lgd_village_code": units["lgd_village_code"], "village_town_name": units["Name"],
        "rural_urban": units["TRU"], "households": units["No_HH"], "total_population": units["TOT_P"],
        "male": units["TOT_M"], "female": units["TOT_F"], "population_0_6": units["P_06"],
        "sc_population": units["P_SC"], "st_population": units["P_ST"],
        "population_18plus_2011_est": units["est"], "population_18plus_2011_low": units["low"],
        "population_18plus_2011_high": units["high"], "share_18plus_of_7plus": units["share_18plus_of_7plus"].round(6),
        "town_split_across_mandals": split.reindex(units.index).fillna(False).astype(bool),
        "uninhabited": units["TOT_P"].eq(0), "anomaly_flag": units["anomaly_flag"],
        "mapping_basis": units["mapping_basis"], "district_disagrees_with_lgd": units["district_disagrees_with_lgd"],
    }).reset_index(drop=True)

    # wards of the towns kept
    w = tv[tv.Level == "WARD"].copy()
    w["parent_unit_id"] = w["Subdistt"] + "_" + w["Town/Village"]
    towns = v[v.unit_type == "Town"].set_index("unit_id")
    w = w[w.parent_unit_id.isin(towns.index)]
    t = towns.reindex(w.parent_unit_id)
    ratio = lambda col: (t[col] / t["population_18plus_2011_est"].where(t["population_18plus_2011_est"] > 0)).fillna(1).to_numpy()  # noqa: E731
    est = [round_half_up((p - c) * s) for p, c, s in zip(w["TOT_P"], w["P_06"], t["share_18plus_of_7plus"])]
    og = w["Name"].str.extract(r"MDDS CODE:\s*(\d+)")[0]
    wards = pd.DataFrame({
        "ward_id": (w["parent_unit_id"] + "_" + w["Ward"]).to_numpy(), "parent_unit_id": w["parent_unit_id"].to_numpy(),
        "district_code": t["district_code"].to_numpy(), "district_current": t["district_current"].to_numpy(),
        "mandal_2011_code": w["Subdistt"].to_numpy(), "town_code": w["Town/Village"].to_numpy(),
        "town_name": t["village_town_name"].to_numpy(), "ward_no": w["Ward"].to_numpy(), "ward_name": w["Name"].to_numpy(),
        "households": w["No_HH"].to_numpy(), "total_population": w["TOT_P"].to_numpy(), "male": w["TOT_M"].to_numpy(),
        "female": w["TOT_F"].to_numpy(), "population_0_6": w["P_06"].to_numpy(), "sc_population": w["P_SC"].to_numpy(),
        "st_population": w["P_ST"].to_numpy(), "population_18plus_2011_est": est,
        "is_outgrowth": og.notna().to_numpy(), "og_village_code": og.fillna("").to_numpy(),
        "og_partial": (og.notna() & w["Name"].str.contains(r"\(Part\)", regex=True)).to_numpy()})
    wards["population_18plus_2011_low"] = (wards["population_18plus_2011_est"] * ratio("population_18plus_2011_low")).round().astype(int)
    wards["population_18plus_2011_high"] = (wards["population_18plus_2011_est"] * ratio("population_18plus_2011_high")).round().astype(int)
    v["has_urban_outgrowth_part"] = (v.unit_type == "Village") & v.census_code.isin(set(wards.loc[wards.og_partial, "og_village_code"]))
    return v, wards, check(v, wards, tv)


def check(v: pd.DataFrame, wards: pd.DataFrame, tv: pd.DataFrame) -> dict:
    """Hard checks raise; the rest go to the manifest."""
    d = tv[(tv.Level == "DISTRICT") & (tv.District != KHAMMAM)]
    for tru in ("Total", "Rural", "Urban"):
        want = d[d.TRU == tru].set_index("District")["TOT_P"]
        sub = v[v.district_2011_code != KHAMMAM]
        if tru != "Total":
            sub = sub[sub.rural_urban == tru]
        got = sub.groupby("district_2011_code")["total_population"].sum().reindex(want.index)
        if not got.equals(want.astype(got.dtype)):
            raise ValueError(f"2011 district {tru} totals do not reconcile: {(got - want)[got != want].to_dict()}")
    for col, src in (("sc_population", "P_SC"), ("st_population", "P_ST")):
        want = d[d.TRU == "Total"].set_index("District")[src]
        got = v[v.district_2011_code != KHAMMAM].groupby("district_2011_code")[col].sum().reindex(want.index)
        if not got.equals(want.astype(got.dtype)):
            raise ValueError(f"{col} district totals do not reconcile")
    tw = v[v.unit_type == "Town"].set_index("unit_id")["total_population"]
    ws = wards.groupby("parent_unit_id")["total_population"].sum().reindex(tw.index)
    if not ws.equals(tw.astype(ws.dtype)):
        raise ValueError("Town rows do not equal the sum of their wards")
    if v["unit_id"].duplicated().any() or wards["ward_id"].duplicated().any():
        raise ValueError("Duplicate unit_id / ward_id")
    lgd_matched = v["lgd_village_code"].notna()
    villages = v.unit_type == "Village"
    return {
        "rows": len(v), "villages": int(villages.sum()), "town_rows": int((~villages).sum()), "wards": len(wards),
        "total_population": int(v.total_population.sum()),
        "matches_official_ap_2011": bool(v.total_population.sum() == OFFICIAL_AP_2011),
        "khammam_transferred_population": int(v.loc[v.district_2011_code == KHAMMAM, "total_population"].sum()),
        "districts_current": int(v.district_code.nunique()),
        "population_18plus_2011_est": int(v.population_18plus_2011_est.sum()),
        "population_18plus_2011_range": [int(v.population_18plus_2011_low.sum()), int(v.population_18plus_2011_high.sum())],
        "lgd_village_match_pct_of_villages": round(float(lgd_matched[villages].mean() * 100), 2),
        "lgd_village_match_pct_of_rural_population":
            round(float(v.loc[villages & lgd_matched, "total_population"].sum() / max(v.loc[villages, "total_population"].sum(), 1) * 100), 2),
        "villages_where_lgd_district_differs_from_mandal_mapping": int(v.district_disagrees_with_lgd.sum()),
        "anomaly_flagged_rows": int((v.anomaly_flag != "").sum()), "uninhabited_villages": int(v.uninhabited.sum()),
        "outgrowth_wards": int(wards.is_outgrowth.sum()),
        "largest_unit_after_wards": int(max(wards.total_population.max() if len(wards) else 0,
                                            v.loc[villages, "total_population"].max())),
    }


# ---------------------------------------------------------------- run
def ingest_census_village(src: str | Path | None = None, data_dir: Path = DEFAULT_DATA_DIR,
                          config_path: Path = DEFAULT_CONFIG) -> dict:
    """Copy census files from `src` (optional) into bronze, build silver tables, write the manifest."""
    ensure_layout(data_dir)
    bronze = data_dir / "bronze" / "census2011"
    (bronze / "pca_tv").mkdir(parents=True, exist_ok=True)
    if src:
        for f in Path(src).iterdir():
            if re.match(r"(DDW_PCA28\d\d_2011_MDDS.*\.xlsx|PCA_TV_(WARDS_)?28\d\d\.csv|pca_tv_source_files\.json)$", f.name):
                shutil.copy2(f, bronze / "pca_tv" / f.name)
            elif f.name == C13:
                shutil.copy2(f, bronze / C13)
    cfg = load_config(config_path)
    silver = data_dir / "silver"
    tv = read_pca_tv(bronze / "pca_tv")
    shares = adult_shares(bronze / C13)
    lgd_d = pd.read_parquet(silver / "lgd_districts.parquet")
    lgd_v_path = silver / "lgd_villages.parquet"
    lgd_v = pd.read_parquet(lgd_v_path) if lgd_v_path.exists() else None
    wb = read_workbook(bronze / MANDAL_WORKBOOK)
    mandal_district = dict(zip(wb["mandal_census2011_code"].map(lambda c: f"{c:05d}"), wb["new_district_name"]))

    v, wards, checks = build(tv, shares, cfg, mandal_district, lgd_d, lgd_v)
    v.to_parquet(silver / "census2011_village_pca.parquet", index=False)
    wards.to_parquet(silver / "census2011_ward_pca.parquet", index=False)
    dp = district_population(v, cfg.rule("khammam_transfer_old_districts"))
    dp.to_parquet(silver / "district_population.parquet", index=False)

    inputs = sorted((bronze / "pca_tv").iterdir()) + [bronze / C13, bronze / MANDAL_WORKBOOK]
    if lgd_v is not None:
        inputs.append(lgd_v_path)
    manifest = {"step": "ingest_census_village", "finished_at": datetime.now(timezone.utc).isoformat(),
                "config_version": cfg.version,
                "inputs": [{"file": str(p.relative_to(data_dir)), "sha256": file_sha256(p)} for p in inputs],
                "checks": checks,
                "outputs": ["census2011_village_pca", "census2011_ward_pca", "district_population"]}
    (silver / "_manifests").mkdir(exist_ok=True)
    (silver / "_manifests" / "ingest_census_village.json").write_text(json.dumps(manifest, indent=2, default=str))
    return manifest
