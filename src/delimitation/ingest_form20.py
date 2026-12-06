"""Task T1.6: import booth-level Assembly results (Form 20) into the silver layer.

Source: the user's consolidated workbooks AP_<year>_Assembly_*.xlsx, sheet "Booth votes <year> Assembly"
(2014, 2019, 2024). Raw files are copied unchanged to data/bronze/form20/.

Outputs (data/silver/, rebuilt on every import - silver is derived, bronze is the source of truth):
  booth_results.parquet      one row per booth per year: totals, unallocated votes, QA flag
  booth_party_votes.parquet  long table: year, booth_id, party, votes (votes > 0 only)
  ac_official.parquet        official winner / runner-up AC totals from the workbook's check sheet
  booth_qa_by_ac.parquet     per year x AC: booths, coverage of official totals, status
  booth_votes_5party.parquet one row per booth: TDP, YSRCP, JSP, BJP, INC, OTHER_PARTIES + totals + match check
  ac_votes_5party.parquet    the same summed per year x AC
  _manifests/ingest_form20.json   input checksums and summary counts

Plain-language rules baked in:
- Constituency numbers use the CURRENT (2008 delimitation, residual AP) numbering 1-175.
  2014 files print united-AP numbers 120-294; we subtract 119 (checked for all 175 ACs).
- "Total valid" EXCLUDES NOTA. Total votes = valid + rejected + NOTA.
- Party columns can fall slightly short of "Total valid" (e.g. minor candidates not captured);
  the gap is kept as `unallocated_votes`, never thrown away.
- Booth data has NO postal ballots, so booth sums sit slightly below official AC totals.
- Derived columns in the source (2014 "NDA (TDP+BJP)") are dropped to avoid double counting.
- Party codes are kept exactly as printed. Bloc mapping (NDA etc.) is a separate, later step (T0.7).
"""
from __future__ import annotations

import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from .store import DEFAULT_DATA_DIR, ensure_layout, file_sha256

AC_OFFSET = {2014: 119, 2019: 0, 2024: 0}

SPECS = {
    2014: dict(ac="Constituency (report no.)", ps="Polling station", village="Village (final)",
               mandal="Mandal (final)", valid="Total valid votes", rejected="Rejected votes", nota="NOTA",
               total="Total votes", row_source="Row status", valid_source="Total valid source",
               non_party=["Year", "Election", "Assembly segment", "Village source", "PS building (final)",
                          "Mandal source", "NDA (TDP+BJP)"],
               official_sheet="Check vs Wikipedia (AC)"),
    2019: dict(ac="Constituency", ps="Polling station", village="Village", mandal="Mandal",
               valid="Total valid", rejected="Rejected", nota="NOTA", total="Total votes",
               row_source="Source", valid_source="Total valid source",
               non_party=["Mandal source", "Form 20 page"], official_sheet="Check vs Wikipedia"),
}
SPECS[2024] = dict(SPECS[2019])

# Coverage = booth votes / official AC votes (official includes postal ballots).
COVERAGE_OK = (0.95, 1.005)
MAJOR_PARTIES = ["TDP", "YSRCP", "JSP", "BJP", "INC"]


# ---------------------------------------------------------------- helpers
def detect_year(path: str | Path) -> int:
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True)
    for name in wb.sheetnames:
        m = re.fullmatch(r"Booth votes (\d{4}) Assembly", name.strip())
        if m:
            return int(m.group(1))
    raise ValueError(f"{Path(path).name}: no sheet named 'Booth votes <year> Assembly'")


def parse_ac(series: pd.Series, year: int) -> pd.DataFrame:
    """'120 Ichchapuram' -> ac_no_source=120, ac_no=1, name='Ichchapuram', reserved from '(SC)'/'(ST)'."""
    parts = series.astype(str).str.strip().str.extract(r"^(\d+)\s+(.*)$")
    if parts[0].isna().any():
        bad = series[parts[0].isna()].unique()[:5]
        raise ValueError(f"{year}: cannot read constituency number from {list(bad)}")
    src_no = parts[0].astype(int)
    raw_name = parts[1].str.strip()
    reserved = raw_name.str.extract(r"\((SC|ST)\)\s*$")[0]
    name = raw_name.str.replace(r"\s*\((SC|ST)\)\s*$", "", regex=True).str.strip()
    out = pd.DataFrame({"ac_no_source": src_no, "ac_no": src_no - AC_OFFSET[year],
                        "ac_name_source": raw_name, "reserved_from_name": reserved})
    out["ac_name_clean"] = name
    if not out["ac_no"].between(1, 175).all():
        raise ValueError(f"{year}: constituency numbers outside 1-175 after offset")
    return out


def _num(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s, errors="coerce")


def party_columns(df: pd.DataFrame, spec: dict) -> list[str]:
    known = {spec[k] for k in ("ac", "ps", "village", "mandal", "valid", "rejected", "nota", "total",
                               "row_source", "valid_source")} | set(spec["non_party"])
    return [c for c in df.columns if c not in known]


# ---------------------------------------------------------------- normalise one year
def normalise(df: pd.DataFrame, year: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    spec = SPECS[year]
    parties = party_columns(df, spec)
    ac = parse_ac(df[spec["ac"]], year)
    ps = df[spec["ps"]].astype(str).str.strip()

    votes = df[parties].apply(_num)
    if (votes < 0).any().any():
        raise ValueError(f"{year}: negative party votes found")
    party_sum = votes.fillna(0).sum(axis=1)

    res = pd.DataFrame({
        "year": year,
        "booth_id": [f"{year}-{a:03d}-{p}" for a, p in zip(ac["ac_no"], ps)],
        "ac_no": ac["ac_no"], "ac_no_source": ac["ac_no_source"],
        "ac_name_source": ac["ac_name_source"], "ac_name_clean": ac["ac_name_clean"],
        "reserved_from_name": ac["reserved_from_name"],
        "ps_no": ps,
        "ps_num": _num(ps.str.extract(r"^(\d+)")[0]).astype("Int64"),
        "village": df[spec["village"]], "mandal": df[spec["mandal"]],
        "valid_votes": _num(df[spec["valid"]]),
        "rejected_votes": _num(df[spec["rejected"]]),
        "nota_votes": _num(df[spec["nota"]]),
        "total_votes": _num(df[spec["total"]]),
        "party_votes_sum": party_sum,
        "row_source": df[spec["row_source"]], "valid_source": df[spec["valid_source"]],
    })
    if res["booth_id"].duplicated().any():
        dups = res.loc[res["booth_id"].duplicated(), "booth_id"].head(5).tolist()
        raise ValueError(f"{year}: duplicate booths {dups}")

    res["unallocated_votes"] = res["valid_votes"] - res["party_votes_sum"]
    gap = res["unallocated_votes"]
    small = gap.abs().le(5) | (gap.abs() / res["valid_votes"].replace(0, np.nan)).le(0.01)
    # OK: exact. SMALL_DIFF: within 5 votes or 1% either way (reading noise).
    # GAP: party columns well short of valid (votes not captured). OVER: party columns well above valid.
    res["qa_flag"] = np.select(
        [res["valid_votes"].isna(), res["valid_votes"].eq(0), gap.eq(0), small, gap.lt(0)],
        ["NO_VALID_TOTAL", "ZERO_VOTES", "OK", "SMALL_DIFF", "OVER"], default="GAP")
    tot_ok = res["total_votes"].eq(res["valid_votes"] + res["rejected_votes"].fillna(0) + res["nota_votes"].fillna(0))
    res["totals_consistent"] = np.where(res["total_votes"].isna(), None, tot_ok)

    long = votes.assign(booth_id=res["booth_id"].values).melt(id_vars="booth_id", var_name="party",
                                                             value_name="votes")
    long = long[long["votes"].fillna(0) > 0].copy()
    long["votes"] = long["votes"].astype("int64")
    long.insert(0, "year", year)
    long = long.merge(res[["booth_id", "ac_no"]], on="booth_id", how="left")
    return res, long[["year", "booth_id", "ac_no", "party", "votes"]]


def read_official(path: str | Path, year: int) -> pd.DataFrame:
    """Official winner / runner-up totals per AC from the workbook's 'Check vs Wikipedia' sheet."""
    sheet = SPECS[year]["official_sheet"]
    try:
        o = pd.read_excel(path, sheet_name=sheet, dtype=str)
    except ValueError:
        return pd.DataFrame(columns=["year", "ac_no", "role", "party", "official_votes"])
    o = o.rename(columns={"Wikipedia": "official_votes", "Role": "role", "Party": "party", "AC": "ac_src"})
    o["ac_no"] = _num(o["ac_src"]).astype("Int64") - AC_OFFSET[year]
    o["official_votes"] = _num(o["official_votes"])
    o["role"] = o["role"].str.lower().str.replace("-", "_").str.strip()
    o.insert(0, "year", year)
    return o.dropna(subset=["ac_no", "official_votes"])[["year", "ac_no", "role", "party", "official_votes"]]


def qa_by_ac(results: pd.DataFrame, long: pd.DataFrame, official: pd.DataFrame) -> pd.DataFrame:
    """Per year x AC: booth counts, vote totals, and coverage of official winner / runner-up totals."""
    base = (results.groupby(["year", "ac_no"])
            .agg(ac_name=("ac_name", "first"), booths=("booth_id", "count"),
                 valid_votes=("valid_votes", "sum"), unallocated_votes=("unallocated_votes", "sum"),
                 booths_gap=("qa_flag", lambda s: int((s == "GAP").sum())))
            .reset_index())
    base["unallocated_pct"] = base["unallocated_votes"] / base["valid_votes"].replace(0, np.nan)

    party_ac = long.groupby(["year", "ac_no", "party"], as_index=False)["votes"].sum()
    cov = official.merge(party_ac, on=["year", "ac_no", "party"], how="left").fillna({"votes": 0})
    cov["coverage"] = cov["votes"] / cov["official_votes"]
    wide = cov.pivot_table(index=["year", "ac_no"], columns="role", values="coverage", aggfunc="first")
    wide.columns = [f"coverage_{c}" for c in wide.columns]
    out = base.merge(wide.reset_index(), on=["year", "ac_no"], how="outer")

    lo, hi = COVERAGE_OK
    cov_cols = [c for c in out.columns if c.startswith("coverage_")]
    within = out[cov_cols].apply(lambda c: c.between(lo, hi)).all(axis=1) if cov_cols else True
    out["status"] = np.where(out["booths"].fillna(0).eq(0), "NO_BOOTH_DATA",
                             np.where(within, "OK", "CHECK"))
    out["likely_cause"] = out.apply(_likely_cause, axis=1, cov_cols=cov_cols)
    return out.sort_values(["year", "ac_no"]).reset_index(drop=True)


def _likely_cause(row, cov_cols) -> str | None:
    """Plain-language guess for a CHECK row, to guide manual review."""
    if row.get("status") != "CHECK":
        return None
    c = [row[k] for k in cov_cols if pd.notna(row.get(k))]
    if any(x < 0.3 or x > 1.5 for x in c):
        return "PARTY_LABEL_MISMATCH: one party's votes sit under another column name"
    if any(x > COVERAGE_OK[1] for x in c):
        return "ABOVE_OFFICIAL: booth votes exceed official total (duplicate booth or misread)"
    if c and max(c) - min(c) <= 0.05:
        return "MISSING_BOOTHS: all parties short by a similar share (missing booths or pages)"
    return "UNEVEN_SHORTFALL: parties short by different amounts (misread cells or missing booths)"


def add_canonical_ac(results: pd.DataFrame) -> pd.DataFrame:
    """One AC name and reservation per ac_no across years (prefer the latest year that prints (SC)/(ST))."""
    ref = (results.sort_values("year", ascending=False)
           .groupby("ac_no").agg(ac_name=("ac_name_clean", "first"),
                                 reserved=("reserved_from_name", lambda s: s.dropna().iloc[0] if s.notna().any() else "GEN"))
           .reset_index())
    return results.drop(columns=["ac_name_clean"]).merge(ref, on="ac_no", how="left")


# ---------------------------------------------------------------- five parties + OTHER_PARTIES
def consolidate_parties(results: pd.DataFrame, long: pd.DataFrame, parties: list[str]) -> pd.DataFrame:
    """Keep the chosen party columns; everything else becomes OTHER_PARTIES, so each booth adds up.

    OTHER_PARTIES = total valid - sum(kept parties)
           = (votes of all other listed parties) + (unallocated votes)
    Checks per booth:
      kept parties + OTHER_PARTIES == total valid             (true by construction unless the kept
                                                        parties alone exceed total valid)
      total valid + NOTA + rejected == total votes     (where the booth prints those figures)
    """
    kept = (long[long["party"].isin(parties)]
            .pivot_table(index="booth_id", columns="party", values="votes", aggfunc="sum", fill_value=0))
    for p in parties:
        if p not in kept.columns:
            kept[p] = 0
    others_listed = long[~long["party"].isin(parties)].groupby("booth_id")["votes"].sum()

    cols = ["year", "booth_id", "ac_no", "ac_name", "reserved", "ps_no", "ps_num", "village", "mandal",
            "valid_votes", "nota_votes", "rejected_votes", "total_votes"]
    out = results[cols].set_index("booth_id").join(kept[parties]).join(others_listed.rename("others_listed"))
    out[parties] = out[parties].fillna(0).astype("int64")
    out["others_listed"] = out["others_listed"].fillna(0).astype("int64")

    kept_sum = out[parties].sum(axis=1)
    raw_others = out["valid_votes"] - kept_sum
    out["OTHER_PARTIES"] = raw_others.clip(lower=0).astype("int64")
    out["others_adjustment"] = out["OTHER_PARTIES"] - out["others_listed"]     # + unallocated added, - excess removed

    valid_ok = (kept_sum + out["OTHER_PARTIES"]) == out["valid_votes"]
    has_totals = out[["nota_votes", "rejected_votes", "total_votes"]].notna().all(axis=1)
    total_ok = out["total_votes"] == out["valid_votes"] + out["nota_votes"] + out["rejected_votes"]
    out["match_status"] = np.select(
        [~valid_ok, has_totals & total_ok, has_totals & ~total_ok],
        ["KEPT_PARTIES_EXCEED_VALID", "MATCHED", "TOTAL_VOTES_MISMATCH"],
        default="MATCHED_VALID_ONLY")       # total / NOTA / rejected not printed for this booth
    order = (["year", "booth_id", "ac_no", "ac_name", "reserved", "ps_no", "ps_num", "village", "mandal"]
             + parties + ["OTHER_PARTIES", "valid_votes", "nota_votes", "rejected_votes", "total_votes",
                          "others_listed", "others_adjustment", "match_status"])
    return out.reset_index()[order]


def ac_totals(booths: pd.DataFrame, parties: list[str]) -> pd.DataFrame:
    num = parties + ["OTHER_PARTIES", "valid_votes", "nota_votes", "rejected_votes", "total_votes", "others_listed"]
    g = booths.groupby(["year", "ac_no"])
    out = g[num].sum(min_count=1)
    out["ac_name"] = g["ac_name"].first()
    out["reserved"] = g["reserved"].first()
    out["booths"] = g.size()
    out["booths_not_matched"] = g["match_status"].apply(lambda s: int((s == "KEPT_PARTIES_EXCEED_VALID").sum()))
    return out.reset_index()[["year", "ac_no", "ac_name", "reserved", "booths"] + num + ["booths_not_matched"]]


# ---------------------------------------------------------------- main entry
def ingest(paths: list[str | Path], data_dir: Path = DEFAULT_DATA_DIR, copy_to_bronze: bool = True,
           parties: list[str] | None = None) -> dict:
    """Import one or more Form-20 workbooks. Rebuilds the silver tables from ALL workbooks in bronze."""
    if parties is None:
        from .config import load_config
        parties = load_config().raw.get("party_columns", ["TDP", "YSRCP", "JSP", "BJP", "INC"])
    ensure_layout(data_dir)
    bronze = data_dir / "bronze" / "form20"
    bronze.mkdir(parents=True, exist_ok=True)
    for p in map(Path, paths):
        year = detect_year(p)
        target = bronze / f"AP_{year}_Assembly_booths.xlsx"
        if copy_to_bronze and p.resolve() != target.resolve():
            shutil.copy2(p, target)

    workbooks = sorted(bronze.glob("AP_*_Assembly_booths.xlsx"))
    if not workbooks:
        raise FileNotFoundError(f"No workbooks in {bronze}")
    all_res, all_long, all_off, inputs = [], [], [], []
    for wb in workbooks:
        year = detect_year(wb)
        raw = pd.read_excel(wb, sheet_name=f"Booth votes {year} Assembly", dtype=str)
        res, long = normalise(raw, year)
        all_res.append(res); all_long.append(long); all_off.append(read_official(wb, year))
        inputs.append({"file": wb.name, "year": year, "sha256": file_sha256(wb), "rows": len(raw)})

    results = add_canonical_ac(pd.concat(all_res, ignore_index=True))
    long = pd.concat(all_long, ignore_index=True)
    official = pd.concat(all_off, ignore_index=True)
    qa = qa_by_ac(results, long, official)
    # ACs with no booth rows at all for a year (e.g. 2014 Kaikalur)
    expected = pd.MultiIndex.from_product([sorted(results["year"].unique()), range(1, 176)], names=["year", "ac_no"])
    missing = expected.difference(pd.MultiIndex.from_frame(qa[qa["booths"].fillna(0) > 0][["year", "ac_no"]]))
    if len(missing):
        names = results.groupby("ac_no")["ac_name"].first()
        extra = pd.DataFrame(list(missing), columns=["year", "ac_no"])
        extra["ac_name"] = extra["ac_no"].map(names)
        extra["booths"] = 0
        extra["status"] = "NO_BOOTH_DATA"
        qa = (pd.concat([qa[~qa.set_index(["year", "ac_no"]).index.isin(missing)], extra], ignore_index=True)
              .sort_values(["year", "ac_no"]).reset_index(drop=True))

    silver = data_dir / "silver"
    results.to_parquet(silver / "booth_results.parquet", index=False)
    long.to_parquet(silver / "booth_party_votes.parquet", index=False)
    official.to_parquet(silver / "ac_official.parquet", index=False)
    qa.to_parquet(silver / "booth_qa_by_ac.parquet", index=False)
    five = consolidate_parties(results, long, parties)
    five.to_parquet(silver / "booth_votes_5party.parquet", index=False)
    ac_totals(five, parties).to_parquet(silver / "ac_votes_5party.parquet", index=False)

    summary = {}
    for y, g in qa.groupby("year"):
        r = results[results["year"] == y]
        summary[int(y)] = {
            "booths": int(len(r)), "acs_with_booths": int((g["booths"] > 0).sum()),
            "acs_ok": int((g["status"] == "OK").sum()), "acs_check": int((g["status"] == "CHECK").sum()),
            "acs_no_booth_data": g.loc[g["status"] == "NO_BOOTH_DATA", "ac_name"].tolist(),
            "valid_votes": int(r["valid_votes"].sum()),
            "unallocated_pct": round(float(r["unallocated_votes"].sum() / r["valid_votes"].sum()) * 100, 3),
            "booth_flags": r["qa_flag"].value_counts().to_dict(),
            "match_status": five.loc[five["year"] == y, "match_status"].value_counts().to_dict(),
        }
    manifest = {"step": "ingest_form20", "finished_at": datetime.now(timezone.utc).isoformat(),
                "inputs": inputs, "summary": summary,
                "parties_kept": parties,
                "outputs": ["booth_results", "booth_party_votes", "ac_official", "booth_qa_by_ac",
                            "booth_votes_5party", "ac_votes_5party"]}
    (silver / "_manifests").mkdir(exist_ok=True)
    (silver / "_manifests" / "ingest_form20.json").write_text(json.dumps(manifest, indent=2, default=str))
    return manifest
