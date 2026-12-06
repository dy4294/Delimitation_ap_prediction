"""Task T1.7: link every polling booth to a place - an LGD village, a town (urban local body) or a mandal.

Inputs (silver): booth_results, lgd_village_ac, lgd_villages, lgd_ward_ac, lgd_mandals
Output (silver): booth_place.parquet  - one row per booth with
    unit_type   VILLAGE | TOWN | MANDAL | UNMATCHED
    village_code / local_body_code / mandal_code
    method      which step matched it (see below), score (0-1 name similarity)

Booths only match places inside their OWN assembly constituency (LGD village/ward -> AC map), so a
same-named village elsewhere in AP can never be picked.

Steps, each applied only to booths still unmatched:
  1 exact      cleaned booth village name == village or town name in the AC
  2 hamlet     'X H/O Y' (hamlet X of revenue village Y) -> match Y
  3 town       name or 'Town Ward-12' style -> town (urban local body) in the AC
  4 fuzzy      closest village/town name in the AC with similarity >= 0.85 and a clear winner
  5 neighbour  booth numbers run in order; if the booths just before and after are in the same place, so is this one
  6 mandal     booth's mandal name matches a mandal of the AC -> MANDAL (coarser, still usable for crosswalks)
No personal data is used: only booth-level place names printed on Form 20.
"""
from __future__ import annotations

import difflib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from .ingest_reference import name_key
from .store import DEFAULT_DATA_DIR

FUZZY_CUTOFF = 0.85
FUZZY_MARGIN = 0.05            # best must beat the runner-up by this much
NOISE = re.compile(r"\b(ward|wd|no|part|north|south|east|west|centre|center|colony|ct|m|mpl|municipality|municipal|"
                   r"corporation|corp|mcorp|nagar panchayat|panchayat|city|urban|rural|town|gp|village|v|h|o|"
                   r"hamlet|road|street|st|area|nagar)\b")
TOWN_PREFIX_MIN = 5


def clean_name(s: str | None) -> str:
    if s is None or (isinstance(s, float) and np.isnan(s)):
        return ""
    s = str(s).lower()
    if s.strip() in {"not verified", "na", "nan", "-", ""}:
        return ""
    s = re.sub(r"\(.*?\)", " ", s)
    s = re.sub(r"[-_/,.]+", " ", s)
    s = re.sub(r"\d+", " ", s)
    s = NOISE.sub(" ", s)
    return name_key(re.sub(r"\s+", " ", s).strip())


def hamlet_parent(s: str | None) -> str:
    """'Mitttoor H/O Mogili' -> 'mogili' key; '' if not a hamlet name."""
    if not isinstance(s, str):
        return ""
    m = re.search(r"\bh\s*/\s*o\b\.?\s*(.+)$", s, flags=re.I)
    return clean_name(m.group(1)) if m else ""


def build_candidates(silver: Path) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    va = pd.read_parquet(silver / "lgd_village_ac.parquet")
    lv = pd.read_parquet(silver / "lgd_villages.parquet", columns=["village_code", "village_name", "mandal_code"])
    villages = (va.dropna(subset=["ac_no"]).merge(lv, on=["village_code", "mandal_code"], how="left")
                [["ac_no", "village_code", "village_name", "mandal_code"]].drop_duplicates("village_code"))
    villages["key"] = villages["village_name"].map(clean_name)
    wa = pd.read_parquet(silver / "lgd_ward_ac.parquet")
    towns = wa.dropna(subset=["ac_no"])[["ac_no", "local_body_code", "local_body_name"]].drop_duplicates()
    towns["key"] = towns["local_body_name"].map(clean_name)
    lm = pd.read_parquet(silver / "lgd_mandals.parquet", columns=["mandal_code", "mandal_name"])
    mandals = villages[["ac_no", "mandal_code"]].drop_duplicates().merge(lm, on="mandal_code")
    mandals["key"] = mandals["mandal_name"].map(clean_name)
    return villages, towns, mandals


def _index(df: pd.DataFrame, code_col: str) -> dict:
    """(ac_no, key) -> set of codes."""
    out: dict = {}
    for ac, key, code in zip(df["ac_no"], df["key"], df[code_col]):
        if key:
            out.setdefault((int(ac), key), set()).add(code)
    return out


def match_booths(booths: pd.DataFrame, villages: pd.DataFrame, towns: pd.DataFrame,
                 mandals: pd.DataFrame) -> pd.DataFrame:
    b = booths[["year", "booth_id", "ac_no", "ps_num", "village", "mandal"]].copy()
    b["key"] = b["village"].map(clean_name)
    b["parent_key"] = b["village"].map(hamlet_parent)
    for c in ("unit_type", "method"):
        b[c] = None
    b["village_code"] = pd.array([pd.NA] * len(b), dtype="Int64")
    b["local_body_code"] = pd.array([pd.NA] * len(b), dtype="Int64")
    b["mandal_code"] = pd.array([pd.NA] * len(b), dtype="Int64")
    b["score"] = np.nan

    v_idx, t_idx, m_idx = _index(villages, "village_code"), _index(towns, "local_body_code"), _index(mandals, "mandal_code")
    v_by_ac = {ac: g for ac, g in villages.groupby("ac_no")}
    t_by_ac = {ac: g for ac, g in towns.groupby("ac_no")}

    def assign(i, unit, code, method, score=1.0):
        col = {"VILLAGE": "village_code", "TOWN": "local_body_code", "MANDAL": "mandal_code"}[unit]
        b.at[i, col] = int(code)
        b.at[i, "unit_type"], b.at[i, "method"], b.at[i, "score"] = unit, method, score

    for i, ac, key, parent in zip(b.index, b["ac_no"].astype(int), b["key"], b["parent_key"]):
        if not key:
            continue
        hit = v_idx.get((ac, key), set())
        if len(hit) == 1:
            assign(i, "VILLAGE", next(iter(hit)), "exact"); continue
        if parent:
            hit = v_idx.get((ac, parent), set())
            if len(hit) == 1:
                assign(i, "VILLAGE", next(iter(hit)), "hamlet"); continue
        hit = t_idx.get((ac, key), set())
        if len(hit) == 1:
            assign(i, "TOWN", next(iter(hit)), "town"); continue
        # town whose name starts the booth name, or the other way round ('Mangalagiri' ~ 'Mangalagiri Tadepalli')
        if ac in t_by_ac:
            tg = t_by_ac[ac]
            pref = {c for c, k in zip(tg["local_body_code"], tg["key"])
                    if len(k) >= TOWN_PREFIX_MIN and len(key) >= TOWN_PREFIX_MIN and (key.startswith(k) or k.startswith(key))}
            if len(pref) == 1:
                assign(i, "TOWN", next(iter(pref)), "town"); continue
        # fuzzy among villages + towns of this AC
        pool = []
        if ac in v_by_ac:
            pool += [("VILLAGE", c, k) for c, k in zip(v_by_ac[ac]["village_code"], v_by_ac[ac]["key"]) if k]
        if ac in t_by_ac:
            pool += [("TOWN", c, k) for c, k in zip(t_by_ac[ac]["local_body_code"], t_by_ac[ac]["key"]) if k]
        if pool:
            scored = sorted(((difflib.SequenceMatcher(None, key, k).ratio(), u, c) for u, c, k in pool), reverse=True)
            best = scored[0]
            runner = scored[1][0] if len(scored) > 1 else 0.0
            if best[0] >= FUZZY_CUTOFF and best[0] - runner >= FUZZY_MARGIN:
                assign(i, best[1], best[2], "fuzzy", round(best[0], 3)); continue

    # neighbour fill within year x AC, by booth number
    b = b.sort_values(["year", "ac_no", "ps_num", "booth_id"]).reset_index(drop=True)
    unit_code = np.where(b["unit_type"] == "VILLAGE", "V" + b["village_code"].astype(str),
                         np.where(b["unit_type"] == "TOWN", "T" + b["local_body_code"].astype(str), ""))
    grp = (b["year"].astype(str) + "-" + b["ac_no"].astype(str)).to_numpy()
    for i in range(1, len(b) - 1):
        if unit_code[i] == "" and grp[i - 1] == grp[i] == grp[i + 1] and unit_code[i - 1] and unit_code[i - 1] == unit_code[i + 1]:
            if unit_code[i - 1][0] == "V":
                b.at[i, "village_code"] = b.at[i - 1, "village_code"]; b.at[i, "unit_type"] = "VILLAGE"
            else:
                b.at[i, "local_body_code"] = b.at[i - 1, "local_body_code"]; b.at[i, "unit_type"] = "TOWN"
            b.at[i, "method"], b.at[i, "score"] = "neighbour", np.nan

    # town via the booth's mandal name ('Vijayawada Urban', 'Nellore') when the AC has exactly one such town
    for i in b.index[b["unit_type"].isna()]:
        mk = clean_name(b.at[i, "mandal"])
        ac = int(b.at[i, "ac_no"])
        if mk and len(mk) >= TOWN_PREFIX_MIN and ac in t_by_ac:
            tg = t_by_ac[ac]
            pref = {c for c, k in zip(tg["local_body_code"], tg["key"])
                    if len(k) >= TOWN_PREFIX_MIN and (mk.startswith(k) or k.startswith(mk))}
            if len(pref) == 1:
                b.at[i, "local_body_code"] = next(iter(pref))
                b.at[i, "unit_type"], b.at[i, "method"] = "TOWN", "town_by_mandal"

    # mandal fallback
    for i in b.index[b["unit_type"].isna()]:
        mk = clean_name(b.at[i, "mandal"])
        hit = m_idx.get((int(b.at[i, "ac_no"]), mk), set()) if mk else set()
        if len(hit) == 1:
            b.at[i, "mandal_code"] = next(iter(hit))
            b.at[i, "unit_type"], b.at[i, "method"] = "MANDAL", "mandal"
    b["unit_type"] = b["unit_type"].fillna("UNMATCHED")
    # mandal for every village match too (handy for roll-ups)
    vm = dict(zip(villages["village_code"], villages["mandal_code"]))
    has_v = b["village_code"].notna()
    b.loc[has_v, "mandal_code"] = b.loc[has_v, "village_code"].map(vm).astype("Int64")
    return b.drop(columns=["key", "parent_key"])


def build_booth_place(data_dir: Path = DEFAULT_DATA_DIR) -> dict:
    silver = data_dir / "silver"
    booths = pd.read_parquet(silver / "booth_results.parquet",
                             columns=["year", "booth_id", "ac_no", "ps_num", "village", "mandal", "valid_votes"])
    villages, towns, mandals = build_candidates(silver)
    out = match_booths(booths, villages, towns, mandals)
    out = out.merge(booths[["booth_id", "valid_votes"]], on="booth_id", how="left")
    out.to_parquet(silver / "booth_place.parquet", index=False)

    summary = {}
    for y, g in out.groupby("year"):
        votes = g["valid_votes"].fillna(0)
        summary[int(y)] = {
            "booths": int(len(g)),
            "by_unit_pct_booths": (g["unit_type"].value_counts(normalize=True) * 100).round(1).to_dict(),
            "by_unit_pct_votes": (votes.groupby(g["unit_type"]).sum() / votes.sum() * 100).round(1).to_dict(),
            "by_method_booths": g["method"].fillna("none").value_counts().to_dict(),
            "villages_with_booths": int(g["village_code"].nunique()),
        }
    manifest = {"step": "booth_place", "finished_at": datetime.now(timezone.utc).isoformat(), "summary": summary}
    (silver / "_manifests").mkdir(exist_ok=True)
    (silver / "_manifests" / "booth_place.json").write_text(json.dumps(manifest, indent=2, default=str))
    return manifest
