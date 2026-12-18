"""Poll results workbook (`Total_Results.xlsx`): booth votes 2014 / 2019 Assembly + Lok Sabha, 2024 Lok Sabha, and
constituency party totals (incl. postal votes) for every election -> past votes by 2011 census mandal.

Workbook facts checked on import (they are asserted, not assumed):
  * Booth votes: Total votes = All other parties + TDP + YSRCP + INC + JnP on every row; BJP is INSIDE
    "All other parties", so OTHER_PARTIES = All other parties - BJP (otherwise BJP would be counted twice).
  * 2014 uses united-AP report numbers (120-294): current AC number = report number - 119; 2019 / 2024 already
    use current numbers (1-175) and are kept.
  * Lok Sabha booths carry their assembly segment, so they can be placed like assembly booths.

Quality check against the workbook's own constituency totals ("Party totals", incl. postal votes): per
constituency and election, booth-sum party shares vs official shares. If any party differs by more than rule
`results_qa_max_share_diff` (some constituencies have party columns swapped in the booth sheet), that
constituency's booths are NOT used. Assembly constituencies with no usable booths (flagged, missing from the booth
sheet, or 2024 Assembly, which has totals only) use the official totals instead, spread over the constituency's
mandals by adults (method `constituency_total`: every mandal then shows the constituency average).

Two more checks, the same for every party (rule `results_qa_contested_share`: a party "contested nearly everywhere"
if it has votes in at least that share of constituencies in that year and election):
  * an official total where such a party has 0 votes while "All other parties" hold more than rule
    `results_qa_other_share_for_missing_party` of the vote is a filing error (its votes sit under "All other
    parties") and is not used; a 0 with a small "other" share is a genuine non-contest and is kept;
  * a Lok Sabha assembly segment whose booth shares for such a party (contested nearly everywhere in BOTH that
    year's Assembly and Lok Sabha) differ from the same year's official Assembly result for that constituency by
    more than rule `results_qa_ls_segment_max_gap` is not used (catches swapped columns inside one segment).

Each booth is placed in ONE 2011 mandal, first rule that works (aggregates only, no personal data):
  reported_mandal  the mandal name in the workbook (any status except 'Not verified'), matched to a 2011 mandal of
                   the booth's 2008 AC, else of its district (exact key, then a clear fuzzy match)
  village_name     the village / locality / town name matched to a 2011 census village or town inside the AC
  ps_carryover     no usable name (most 2019 / 2024 rows): the mandal of the same polling-station number in the same
                   AC in the latest EARLIER year placed by name (validated on booths with known mandals: same mandal
                   for 96.9% of 2019 Assembly, 95.8% of 2019 Lok Sabha, 92.3% of 2024 Lok Sabha booths)
  ac_spread        shared over the 2011 mandals of the AC by estimated adults (elector proxy, golden rule 2)
  unplaced         AC not in the graph (counted, never guessed)
"""
from __future__ import annotations

import difflib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from .booth_geography import clean_name
from .mandal_votes import FUZZY_CUTOFF, census_mandals, mkey
from .store import DEFAULT_DATA_DIR, ensure_layout

PARTIES = ["TDP", "YSRCP", "JSP", "BJP", "INC"]
BRONZE_NAME = "Total_Results.xlsx"
AC_OFFSET = 119


UNITED_AP_NUMBERING_YEARS = {2014}


def to_current_ac(n: pd.Series, year: pd.Series) -> pd.Series:
    """2014 reports use united-AP numbers (120-294) -> current 1-175; later years already use current numbers."""
    united = year.isin(UNITED_AP_NUMBERING_YEARS)
    out = n.where(~united, n - AC_OFFSET)
    if ((out < 1) | (out > 175)).any():
        raise ValueError("assembly numbers outside 1-175 after conversion - check the numbering per year")
    return out


def _short(c) -> str:
    return str(c).split("\n")[0].strip()


def read_booths(path: str | Path) -> pd.DataFrame:
    b = pd.read_excel(path, sheet_name="Booth votes")
    b.columns = [_short(c) for c in b.columns]
    need = {"Year", "Election", "Constituency (report no.)", "Assembly segment", "Polling station",
            "Village / locality / town", "Mandal (reported / reference)", "Mandal match status / reference date",
            "Total votes", "All other parties", "TDP", "YSRCP", "INC", "BJP", "JnP"}
    missing = need - set(b.columns)
    if missing:
        raise ValueError(f"'Booth votes' sheet is missing columns {sorted(missing)}")
    for c in ("Total votes", "All other parties", "TDP", "YSRCP", "INC", "BJP", "JnP"):
        b[c] = pd.to_numeric(b[c], errors="coerce").fillna(0)
    check = b["All other parties"] + b["TDP"] + b["YSRCP"] + b["INC"] + b["JnP"]
    if not (check == b["Total votes"]).all():
        bad = int((check != b["Total votes"]).sum())
        raise ValueError(f"{bad} booth rows where Total votes != All other + TDP + YSRCP + INC + JnP")
    if (b["BJP"] > b["All other parties"]).any():
        raise ValueError("BJP votes larger than 'All other parties' on some rows - BJP is expected inside it")
    seg = to_current_ac(b["Assembly segment"].astype(str).str.extract(r"^\s*(\d+)")[0].astype(int), b["Year"].astype(int))
    status = b["Mandal match status / reference date"].astype(str)
    out = pd.DataFrame({
        "year": b["Year"].astype(int), "election": b["Election"].astype(str).str.strip(),
        "constituency": b["Constituency (report no.)"].astype(str), "ac_no": seg,
        "ps": b["Polling station"].astype(str).str.strip(),
        "village": b["Village / locality / town"], "mandal_reported": b["Mandal (reported / reference)"],
        "mandal_status": status,
        "TDP": b["TDP"], "YSRCP": b["YSRCP"], "JSP": b["JnP"], "BJP": b["BJP"], "INC": b["INC"],
        "OTHER_PARTIES": b["All other parties"] - b["BJP"], "valid_votes": b["Total votes"],
        "value_source": b.get("Value source"), "review_issues": b.get("Review issues")})
    out["mandal_usable"] = ~status.str.startswith("Not verified") & ~out["mandal_reported"].astype(str).str.strip()\
        .str.lower().isin({"not verified", "nan", ""})
    out["booth_id"] = (out["year"].astype(str) + "-" + out["election"].str[0] + "-" + out["constituency"]
                       .str.extract(r"^\s*(\d+)")[0] + "-" + out["ac_no"].astype(str) + "-" + out["ps"]
                       + "-" + out.groupby(["year", "election", "constituency", "ac_no", "ps"]).cumcount().astype(str))
    return out


def read_totals(path: str | Path) -> pd.DataFrame:
    t = pd.read_excel(path, sheet_name="Party totals", header=2)
    t.columns = [_short(c) for c in t.columns]
    t = t.dropna(subset=["Year"])
    out = pd.DataFrame({"year": t["Year"].astype(int), "election": t["Election"].astype(str).str.strip(),
                        "constituency": t["Constituency"].astype(str),
                        "report_no": pd.to_numeric(t["Report constituency no."], errors="coerce").astype("Int64")})
    for src, dst in (("TDP", "TDP"), ("YSRCP", "YSRCP"), ("JnP", "JSP"), ("BJP", "BJP"), ("INC", "INC")):
        out[dst] = pd.to_numeric(t[src], errors="coerce").fillna(0)
    other = pd.to_numeric(t["All other parties"], errors="coerce").fillna(0)
    out["valid_votes"] = pd.to_numeric(t["Total votes"], errors="coerce")
    bjp_inside = (out["valid_votes"] == other + out[["TDP", "YSRCP", "INC", "JSP"]].sum(axis=1))
    out["OTHER_PARTIES"] = other - out["BJP"].where(bjp_inside, 0)
    asm = out["election"] == "Assembly"
    out["ac_no"] = pd.Series(pd.NA, index=out.index, dtype="Int64")
    out.loc[asm, "ac_no"] = to_current_ac(out.loc[asm, "report_no"], out.loc[asm, "year"])
    return out


def report_no(constituency: pd.Series) -> pd.Series:
    return constituency.astype(str).str.extract(r"^\s*(\d+)")[0].astype(int)


def qa_table(booths: pd.DataFrame, totals: pd.DataFrame, max_diff: float) -> pd.DataFrame:
    """Per (year, election, report_no): booth coverage of official valid votes, largest party-share gap, flagged."""
    cols = PARTIES + ["OTHER_PARTIES"]
    b = booths.assign(report_no=report_no(booths["constituency"]))
    bs = b.groupby(["year", "election", "report_no"])[cols + ["valid_votes"]].sum()
    ts = totals.dropna(subset=["report_no"]).astype({"report_no": int}).set_index(
        ["year", "election", "report_no"])[cols + ["valid_votes"]]
    j = bs.join(ts, lsuffix="_b", rsuffix="_t", how="left")
    gap = pd.concat([(j[f"{p}_b"] / j["valid_votes_b"] - j[f"{p}_t"] / j["valid_votes_t"]).abs().rename(p)
                     for p in cols], axis=1)
    out = pd.DataFrame({"booth_valid_votes": j["valid_votes_b"], "official_valid_votes": j["valid_votes_t"],
                        "coverage": j["valid_votes_b"] / j["valid_votes_t"], "max_share_gap": gap.max(axis=1),
                        "party_with_max_gap": gap.fillna(-1).idxmax(axis=1).where(gap.notna().any(axis=1))})
    out["flagged"] = out["max_share_gap"] > max_diff          # no official total -> not flagged (kept as is)
    return out.reset_index()


def contested(totals: pd.DataFrame, min_share: float) -> dict:
    """(year, election) -> parties with votes in at least `min_share` of its constituencies."""
    out = {}
    for (y, e), g in totals.groupby(["year", "election"]):
        out[(int(y), e)] = [p for p in PARTIES if (g[p] > 0).mean() >= min_share]
    return out


def bad_totals(totals: pd.DataFrame, min_share: float, other_share: float) -> pd.Series:
    """True for official totals that look like a filing error: a party contesting nearly everywhere has 0 votes AND
    'other parties' hold an unusually large share (its votes were filed under 'All other parties'). A 0 with a
    small 'other' share is a genuine non-contest (e.g. INC or BJP not standing) and is kept."""
    c = contested(totals, min_share)
    oth = totals["OTHER_PARTIES"] / totals["valid_votes"]
    return pd.Series([any(r[p] == 0 for p in c.get((int(r["year"]), r["election"]), [])) and o > other_share
                      for (_, r), o in zip(totals.iterrows(), oth)], index=totals.index)


def ls_segment_qa(booths: pd.DataFrame, totals: pd.DataFrame, min_share: float, max_gap: float,
                  other_share: float) -> pd.DataFrame:
    """Lok Sabha booths by assembly segment vs the same year's official Assembly result of that constituency."""
    c = contested(totals, min_share)
    ls = booths[booths["election"] == "Lok Sabha"]
    if ls.empty:
        return pd.DataFrame(columns=["year", "ac_no", "max_share_gap", "party_with_max_gap", "flagged"])
    seg = ls.groupby(["year", "ac_no"])[PARTIES + ["valid_votes"]].sum()
    ae = totals[(totals["election"] == "Assembly") & totals["ac_no"].notna()
                & ~bad_totals(totals, min_share, other_share)]
    ae = ae.astype({"ac_no": int}).set_index(["year", "ac_no"])[PARTIES + ["valid_votes"]]
    rows = []
    for (y, ac), r in seg.iterrows():
        parties = [p for p in c.get((int(y), "Assembly"), []) if p in c.get((int(y), "Lok Sabha"), [])]
        if (y, ac) not in ae.index or not parties or not r["valid_votes"]:
            rows.append((y, ac, float("nan"), None, False))
            continue
        t = ae.loc[(y, ac)]
        gaps = {p: abs(r[p] / r["valid_votes"] - t[p] / t["valid_votes"]) for p in parties}
        worst = max(gaps, key=gaps.get)
        rows.append((y, ac, gaps[worst], worst, gaps[worst] > max_gap))
    return pd.DataFrame(rows, columns=["year", "ac_no", "max_share_gap", "party_with_max_gap", "flagged"])


def total_booths(booths: pd.DataFrame, totals: pd.DataFrame, qa: pd.DataFrame,
                 min_share: float | None = None, other_share: float | None = None) -> pd.DataFrame:
    """Pseudo-booths from official Assembly totals for constituencies without usable booths (data-error totals,
    see bad_totals, are skipped)."""
    ok = ~bad_totals(totals, min_share, other_share) if min_share is not None else True
    t = totals[(totals["election"] == "Assembly") & totals["ac_no"].notna() & ok].copy()
    usable = qa[~qa["flagged"] & (qa["election"] == "Assembly")]
    have = set(zip(usable["year"], usable["report_no"]))
    t = t[[(y, int(r)) not in have for y, r in zip(t["year"], t["report_no"])]]
    return pd.DataFrame({"year": t["year"].astype(int), "election": "Assembly", "constituency": t["constituency"],
                         "ac_no": t["ac_no"].astype(int), "ps": "TOTAL", "village": None, "mandal_reported": None,
                         "mandal_status": "official constituency total", "mandal_usable": False,
                         **{c: t[c] for c in PARTIES + ["OTHER_PARTIES", "valid_votes"]},
                         "value_source": "Party totals", "review_issues": 0,
                         "booth_id": t["year"].astype(str) + "-A-TOTAL-" + t["ac_no"].astype(int).astype(str)})


def city_ac_parts(nodes: pd.DataFrame, ward_node: pd.DataFrame, urban_now: pd.DataFrame,
                  lgd_wards: pd.DataFrame, ac_xy: dict | None = None, max_km: float | None = None) -> pd.DataFrame:
    """City ward blocks have no 2008 constituency of their own (there are no 2011 ward outlines), so a city
    constituency's votes had nowhere to go. Official LGD ward lists say which constituency each of a city body's
    wards is in: constituency share = its wards / the body's wards. Each constituency then gets that share of the
    city's adults, in the 2011 mandals where the city's ward blocks are. Returns ac_no, district_code,
    mandal_2011_code, adults (rows to add to the constituency's own blocks)."""
    import math
    w = ward_node.merge(urban_now[["unit_id", "ulb_code"]].dropna(), left_on="parent_unit_id", right_on="unit_id")
    w = w.merge(nodes[["node_id", "district_code", "mandal_2011_code", "population_18plus_2011_est"]
                      + [c for c in ("x", "y") if c in nodes.columns]], on="node_id")
    if w.empty:
        return pd.DataFrame(columns=["ac_no", "district_code", "mandal_2011_code", "adults"])
    w["mandal_2011_code"] = w["mandal_2011_code"].astype(str).str.zfill(5)
    city = w.groupby(["ulb_code", "district_code", "mandal_2011_code"], as_index=False)["population_18plus_2011_est"].sum()
    lw = lgd_wards[lgd_wards["state_code"].astype(str).str.lstrip("0") == "28"].copy()
    lw["ulb_code"] = pd.to_numeric(lw["local_body_code"], errors="coerce").astype("Int64").astype(str)
    lw["ac_no"] = pd.to_numeric(lw["assembly_constituency_eci_code"], errors="coerce")
    lw = lw.dropna(subset=["ac_no"])
    # LGD numbers AP's constituencies in the united-AP series (120-294), like the 2014 results: current = n - 119
    lw["ac_no"] = lw["ac_no"].where(lw["ac_no"] < 120, lw["ac_no"] - 119)
    if not lw["ac_no"].between(1, 175).all():
        raise ValueError("LGD ward table has constituency numbers outside AP's 1-175 after renumbering")
    lw["ac_no"] = lw["ac_no"].astype(int)
    if ac_xy and max_km:           # LGD rows that put a city's wards in a far-away constituency are dropped
        w2 = w.dropna(subset=["x"]) if "x" in w.columns else w.iloc[0:0]
        cxy = w2.groupby(w2["ulb_code"].astype(str))[["x", "y"]].mean()
        def near(u, a):
            if u not in cxy.index or a not in ac_xy:
                return True
            (x, y), (p, q) = cxy.loc[u].tolist(), ac_xy[a]
            return math.hypot((x - p) * 111.32 * math.cos(math.radians((y + q) / 2)), (y - q) * 110.57) <= max_km
        lw = lw[[near(u, a) for u, a in zip(lw["ulb_code"], lw["ac_no"])]]
    share = (lw.groupby(["ulb_code", "ac_no"]).size() / lw.groupby("ulb_code").size()).rename("share").reset_index()
    city["ulb_code"] = city["ulb_code"].astype(str)
    out = city.merge(share, on="ulb_code")
    out["adults"] = out["population_18plus_2011_est"] * out["share"]
    out["ac_no"] = out["ac_no"].astype(int)
    return out[["ac_no", "district_code", "mandal_2011_code", "adults"]]


def candidates(census_v: pd.DataFrame, unit_node: pd.DataFrame, nodes: pd.DataFrame,
               extra_parts: pd.DataFrame | None = None):
    """Per 2008 AC: its census units (name key -> 2011 mandals), its mandals with adults, and its district."""
    n = nodes[["node_id", "ac_2008_no", "district_code", "mandal_2011_code", "population_18plus_2011_est"]].copy()
    n["mandal_2011_code"] = n["mandal_2011_code"].astype(str).str.zfill(5)
    u = (census_v[["unit_id", "village_town_name", "mandal_2011_code"]]
         .assign(mandal_2011_code=lambda d: d["mandal_2011_code"].astype(str).str.zfill(5))
         .merge(unit_node[["unit_id", "node_id"]], on="unit_id")
         .merge(n[["node_id", "ac_2008_no"]], on="node_id"))
    u = u.dropna(subset=["ac_2008_no"])
    u["key"] = u["village_town_name"].map(clean_name)
    names = {}
    for (ac, k), g in u.groupby([u["ac_2008_no"].astype(int), "key"]):
        if k:
            names[(ac, k)] = set(g["mandal_2011_code"])
    parts = (n.dropna(subset=["ac_2008_no"]).assign(ac_no=lambda d: d["ac_2008_no"].astype(int))
             .groupby(["ac_no", "district_code", "mandal_2011_code"], as_index=False)["population_18plus_2011_est"]
             .sum().rename(columns={"population_18plus_2011_est": "adults"}))
    if extra_parts is not None and len(extra_parts):
        parts = (pd.concat([parts, extra_parts[parts.columns]], ignore_index=True)
                 .groupby(["ac_no", "district_code", "mandal_2011_code"], as_index=False)["adults"].sum())
    return names, parts


def place(booths: pd.DataFrame, census_v: pd.DataFrame, unit_node: pd.DataFrame, nodes: pd.DataFrame,
          carryover: bool = True, extra_parts: pd.DataFrame | None = None) -> pd.DataFrame:
    """booth_id, year, election, mandal_2011_code, weight, method (weights sum to 1 per booth)."""
    cm = census_mandals(census_v)
    key_to_code = {}
    for r in cm.itertuples(index=False):
        key_to_code.setdefault(mkey(r.mandal_name), set()).add(r.mandal_2011_code)
    by_district = {d: g for d, g in cm.groupby("district_code")}
    village_names, parts = candidates(census_v, unit_node, nodes, extra_parts)
    ac_mandals = parts.groupby("ac_no")["mandal_2011_code"].agg(set).to_dict()
    ac_district = parts.groupby("ac_no")["district_code"].agg(lambda s: s.mode().iat[0]).to_dict()

    def by_name(name, ac):
        k = mkey(name)
        if not k:
            return None
        pools = [ac_mandals.get(ac, set())]
        d = ac_district.get(ac)
        if d in by_district:
            pools.append(set(by_district[d]["mandal_2011_code"]))
        for pool in pools:
            hits = key_to_code.get(k, set()) & pool
            if len(hits) == 1:
                return next(iter(hits))
            if not hits and pool:
                keys = {mkey(n): c for c, n in zip(cm["mandal_2011_code"], cm["mandal_name"]) if c in pool}
                best = difflib.get_close_matches(k, list(keys), n=2, cutoff=FUZZY_CUTOFF)
                if len(best) == 1 or (len(best) == 2 and difflib.SequenceMatcher(None, k, best[0]).ratio()
                                      - difflib.SequenceMatcher(None, k, best[1]).ratio() >= 0.05):
                    return keys[best[0]]
        hits = key_to_code.get(k, set())
        return next(iter(hits)) if len(hits) == 1 and d is None else None   # AC unknown: unique statewide name

    rows, spread = [], []
    cache: dict = {}
    for r in booths[["booth_id", "year", "election", "ac_no", "village", "mandal_reported", "mandal_usable"]
                    ].itertuples(index=False):
        m = method = None
        if r.mandal_usable:
            ck = ("m", r.mandal_reported, r.ac_no)
            m = cache[ck] if ck in cache else cache.setdefault(ck, by_name(r.mandal_reported, r.ac_no))
            method = "reported_mandal" if m else None
        if m is None:
            hits = village_names.get((r.ac_no, clean_name(r.village)), set())
            if len(hits) == 1:
                m, method = next(iter(hits)), "village_name"
        if m is not None:
            rows.append((r.booth_id, r.year, r.election, m, 1.0, method))
        else:
            spread.append((r.booth_id, r.year, r.election, r.ac_no))
    out = pd.DataFrame(rows, columns=["booth_id", "year", "election", "mandal_2011_code", "weight", "method"])

    # polling-station carry-over from an earlier year (by-name placements only, latest earlier year first)
    if spread and carryover:
        named = out.merge(booths[["booth_id", "ac_no", "ps"]], on="booth_id")
        ref = (named.groupby(["year", "ac_no", "ps"])["mandal_2011_code"].agg(lambda s_: s_.mode().iat[0])
               .reset_index())
        sp = pd.DataFrame(spread, columns=["booth_id", "year", "election", "ac_no"]).merge(
            booths[["booth_id", "ps"]], on="booth_id")
        sp["mandal_2011_code"] = None
        for py in sorted(ref["year"].unique(), reverse=True):          # latest earlier year wins
            r_ = ref[ref["year"] == py].drop(columns="year").rename(columns={"mandal_2011_code": "m_prev"})
            todo = sp["mandal_2011_code"].isna() & (sp["year"] > py)
            hit = sp.loc[todo, ["ac_no", "ps"]].merge(r_, on=["ac_no", "ps"], how="left")["m_prev"].to_numpy()
            sp.loc[todo, "mandal_2011_code"] = hit
        got = sp[sp["mandal_2011_code"].notna()]
        if len(got):
            out = pd.concat([out, got.assign(weight=1.0, method="ps_carryover")[out.columns]], ignore_index=True)
        spread = list(sp.loc[sp["mandal_2011_code"].isna(), ["booth_id", "year", "election", "ac_no"]]
                      .itertuples(index=False, name=None))
    if spread:
        s = pd.DataFrame(spread, columns=["booth_id", "year", "election", "ac_no"]).merge(
            parts[["ac_no", "mandal_2011_code", "adults"]], on="ac_no", how="left")
        ok = s.dropna(subset=["mandal_2011_code"]).copy()
        ok["weight"] = ok["adults"] / ok.groupby("booth_id")["adults"].transform("sum")
        ok = ok[ok["weight"] > 0].assign(method="ac_spread")
        lost = s[s["mandal_2011_code"].isna()][["booth_id", "year", "election"]].drop_duplicates()
        out = pd.concat([out, ok[out.columns], lost.assign(mandal_2011_code=None, weight=1.0, method="unplaced")],
                        ignore_index=True)
    return out


def mandal_votes(booths: pd.DataFrame, placed: pd.DataFrame, cm: pd.DataFrame) -> pd.DataFrame:
    cols = PARTIES + ["OTHER_PARTIES", "valid_votes"]
    x = placed.dropna(subset=["mandal_2011_code"]).merge(booths[["booth_id"] + cols], on="booth_id")
    for c in cols:
        x[c] = x[c] * x["weight"]
    g = x.groupby(["year", "election", "mandal_2011_code"])
    out = g[cols].sum()
    out["booths"] = g["weight"].sum()
    out["share_placed_by_name"] = (x.assign(v=x["valid_votes"].where(~x["method"].isin(["ac_spread", "constituency_total"]), 0))
                                   .groupby(["year", "election", "mandal_2011_code"])["v"].sum() / out["valid_votes"])
    out = out.reset_index().rename(columns={"mandal_2011_code": "mandal_code"})
    for p in PARTIES + ["OTHER_PARTIES"]:
        out[f"share_{p}"] = out[p] / out["valid_votes"].where(out["valid_votes"] > 0)
    return out.merge(cm.rename(columns={"mandal_2011_code": "mandal_code"})[["mandal_code", "mandal_name",
                                                                             "district_code"]],
                     on="mandal_code", how="left")


def coverage(booths: pd.DataFrame, placed: pd.DataFrame, totals: pd.DataFrame) -> dict:
    v = placed.merge(booths[["booth_id", "valid_votes"]], on="booth_id")
    v["w"] = v["valid_votes"] * v["weight"]
    out = {}
    for (y, e), g in v.groupby(["year", "election"]):
        tot = g["w"].sum()
        allv = totals[(totals.year == y) & (totals.election == e)]["valid_votes"].sum()
        out[f"{y} {e}"] = {"booth_votes_vs_constituency_totals_pct": round(float(tot / allv * 100), 1) if allv else None,
                           **{k: round(float(x / tot * 100), 1) for k, x in g.groupby("method")["w"].sum().items()}}
    return out


def ingest_results(path: str | Path | None = None, data_dir: Path = DEFAULT_DATA_DIR, geo: str | None = None,
                   lgd_dir: Path | None = None) -> dict:
    """geo: a corrected geography version: reads its graph, spreads city constituencies over the city's ward blocks
    (city_ac_parts; needs silver <geo>/urban_now_unit and the LGD ward table) and writes to data/silver/<geo>/."""
    import glob
    from .geoversion import SilverDir
    ensure_layout(data_dir)
    bronze, silver = data_dir / "bronze" / "results", SilverDir(data_dir / "silver", geo)
    bronze.mkdir(parents=True, exist_ok=True)
    target = bronze / BRONZE_NAME
    if path and Path(path).resolve() != target.resolve():
        shutil.copy2(path, target)                         # raw file kept unchanged (golden rule 9)
    if not target.exists():
        raise FileNotFoundError(f"{target} missing - pass the results workbook path")
    need = ["census2011_village_pca", "census_unit_node", "graph_nodes"]
    missing = [n for n in need if not (silver / f"{n}.parquet").exists()]
    if missing:
        raise FileNotFoundError(f"Missing silver tables {missing}: run --ingest-census-village and --ingest-boundaries")
    from .config import load_config
    cfg = load_config()
    max_diff = float(cfg.rule("results_qa_max_share_diff"))
    min_share = float(cfg.rule("results_qa_contested_share"))
    seg_gap = float(cfg.rule("results_qa_ls_segment_max_gap"))
    other = float(cfg.rule("results_qa_other_share_for_missing_party"))
    raw, totals = read_booths(target), read_totals(target)
    qa = qa_table(raw, totals, max_diff)
    seg_qa = ls_segment_qa(raw, totals, min_share, seg_gap, other)
    flagged = set(zip(qa.loc[qa["flagged"], "year"], qa.loc[qa["flagged"], "election"],
                      qa.loc[qa["flagged"], "report_no"]))
    bad_seg = set(zip(seg_qa.loc[seg_qa["flagged"], "year"], seg_qa.loc[seg_qa["flagged"], "ac_no"]))
    rn = report_no(raw["constituency"])
    keep = [(y, e, r) not in flagged and not (e == "Lok Sabha" and (y, a) in bad_seg)
            for y, e, r, a in zip(raw["year"], raw["election"], rn, raw["ac_no"])]
    booths = pd.concat([raw[keep], total_booths(raw, totals, qa, min_share, other)], ignore_index=True)
    cv = pd.read_parquet(silver / "census2011_village_pca.parquet")
    un = pd.read_parquet(silver / "census_unit_node.parquet")
    nodes = pd.read_parquet(silver / "graph_nodes.parquet")
    extra = None
    if geo:
        lgd = Path(lgd_dir or data_dir / "bronze" / "lgd")
        wfile = sorted(glob.glob(str(lgd / "constituencies_mapping_urban.*.parquet")))[-1]
        ac_xy = {}
        if (silver / "map_acs_2008.parquet").exists():               # constituency centres (outline points)
            for no, g in pd.read_parquet(silver / "map_acs_2008.parquet").groupby("ac_2008_no"):
                pts = [p for r in g["ring"] for p in json.loads(r)]
                ac_xy[int(no)] = (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
        rules = cfg.rule("urban_now_rules") if "urban_now_rules" in cfg.rules else {}
        extra = city_ac_parts(nodes, pd.read_parquet(silver / "census_ward_node.parquet"),
                              pd.read_parquet(silver / "urban_now_unit.parquet"), pd.read_parquet(wfile),
                              ac_xy, float(rules["city_ac_max_km"]) if "city_ac_max_km" in rules else None)
    placed = place(booths, cv, un, nodes, extra_parts=extra)
    is_total = placed["booth_id"].str.contains("-TOTAL-", regex=False)
    placed.loc[is_total & (placed["method"] == "ac_spread"), "method"] = "constituency_total"
    if not placed[placed.method != "unplaced"].groupby("booth_id")["weight"].sum().round(9).eq(1).all():
        raise AssertionError("booth weights do not sum to 1")                    # golden rule 6
    mv = mandal_votes(booths, placed, census_mandals(cv))
    raw.to_parquet(silver.out("results_booths.parquet"), index=False)
    qa.to_parquet(silver.out("results_qa.parquet"), index=False)
    seg_qa.to_parquet(silver.out("results_qa_ls_segments.parquet"), index=False)
    totals.to_parquet(silver.out("results_totals.parquet"), index=False)
    placed.to_parquet(silver.out("booth_mandal.parquet"), index=False)
    mv.to_parquet(silver.out("mandal_votes.parquet"), index=False)
    cov = coverage(booths, placed, totals)
    man = data_dir / "silver" / "_manifests"
    man.mkdir(exist_ok=True)
    (man / f"ingest_results{'_' + geo if geo else ''}.json").write_text(json.dumps(
        {"step": "ingest_results", "finished_at": datetime.now(timezone.utc).isoformat(), "source": str(target),
         "booth_rows": int(len(raw)), "max_share_gap": max_diff, "coverage": cov,
         "constituencies_flagged": qa[qa["flagged"]][["year", "election", "report_no", "max_share_gap",
                                                      "party_with_max_gap"]].to_dict("records"),
         "ls_segments_flagged": seg_qa[seg_qa["flagged"]].to_dict("records"),
         "totals_not_used": totals[bad_totals(totals, min_share, other)][["year", "election", "constituency"]]
         .to_dict("records")},
        indent=2, default=str))
    excl = qa[qa["flagged"]].groupby(["year", "election"]).size()
    segs = seg_qa[seg_qa["flagged"]].groupby("year").size()
    return {"booth_rows": int(len(raw)), "mandals": int(mv["mandal_code"].nunique()), "coverage": cov,
            "flagged": {**{f"{y} {e}": int(n) for (y, e), n in excl.items()},
                        **{f"{y} Lok Sabha segments": int(n) for y, n in segs.items()},
                        "official totals with a data error": int(bad_totals(totals, min_share, other).sum())}}
