"""Benchmark a reference delimitation plan against this model (F16, docs/FORMULAS.md).

A *reference plan* is one finished map drawn elsewhere (for example a single district-by-district plan with 266
Assembly and 38 Lok Sabha seats, built from 2011 mandal populations). It is ingested as data (bronze copy kept as
received, parsed tables in silver) and compared with this model's ensemble on the same rules:

* rule checks       - seat totals, reservation counts, population balance (state and district average), Lok Sabha
                      seats inside one district, Krishna crossings, split mandals; ours as mean / 5th / 95th
                      percentile across simulated maps, the reference as one number
* seat agreement    - for every reference Assembly seat: how often our simulator draws exactly the same mandal set
                      (maps weighted by the Commission's guidelines, as on the other pages), the closest set we
                      draw, and the seat on our shown map that shares most people with it
* people agreement  - share of people who sit in "the same seat" in both plans (reference seat matched to the
                      shown-map seat sharing most of its people)

Population is 2011 census population (golden rule 2). A reference split mandal is shared by the percentages the plan
gives; the exact villages of each piece are not known, so overlap inside a split mandal is an upper bound and set
comparisons ignore which part of a mandal is meant.
"""
from __future__ import annotations

import difflib
import re
from collections import defaultdict

import numpy as np
import pandas as pd

AC_RE = re.compile(r"AC\s+(\d+)\s+(.*?)\s*\((\d+(?:\.\d+)?)%\)")
PART_RE = re.compile(r"\(part \d+/\d+\)")


def norm(s) -> str:
    """Name key: lower case, letters and digits only ('Chilakaluripet\\n H/O.Purushoth*' -> 'chilakaluripethopurushoth')."""
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


def clean(s) -> str:
    """Display name: line breaks and stray asterisks removed, spaces collapsed."""
    return re.sub(r"\s+", " ", str(s).replace("*", "")).strip()


# --------------------------------------------------------------------------- parsing (ingest)
def parse_plan(d: dict, plan_id: str) -> dict[str, pd.DataFrame]:
    """mapdata.json of a reference plan -> plan_pc, plan_ac, plan_mandal_ac (one row per mandal and seat it touches).

    Expects d['pcs'] (no, name, res, pop, dev, sc, st, districts, acs[no, name, res, pop, dev, dist, m]) and
    d['feats'] (one per mandal: m, dist, pop, pc, ac, acs = 'AC 15 Palakonda (100%)' or 'AC 1 X (50%); AC 2 Y (50%)').
    """
    if not d.get("pcs") or not d.get("feats"):
        raise ValueError("Reference plan needs 'pcs' and 'feats' (mapdata.json format)")
    pcs, acs = [], []
    for p in d["pcs"]:
        pcs.append({"plan_id": plan_id, "pc_no": int(p["no"]), "pc_name": clean(p["name"]), "category": p.get("res", "GEN"),
                    "population": int(p["pop"]), "deviation_pct": float(p.get("dev", np.nan)),
                    "sc_pct": float(p.get("sc", np.nan)), "st_pct": float(p.get("st", np.nan)),
                    "districts": clean(p.get("districts", ""))})
        for a in p["acs"]:
            acs.append({"plan_id": plan_id, "ac_no": int(a["no"]), "ac_name": clean(a["name"]), "pc_no": int(p["no"]),
                        "category": a.get("res", "GEN"), "population": int(a["pop"]),
                        "deviation_pct": float(a.get("dev", np.nan)), "district_name": clean(a.get("dist", "")),
                        "mandals_text": clean(a.get("m", ""))})
    ac_pc = {r["ac_no"]: r["pc_no"] for r in acs}
    rows = []
    for f in d["feats"]:
        parts = [(int(n), float(s) / 100) for n, _, s in AC_RE.findall(str(f.get("acs", "")))]
        if not parts:
            parts = [(int(f["ac"]), 1.0)]
        tot = sum(s for _, s in parts) or 1.0
        for n, s in parts:
            rows.append({"plan_id": plan_id, "mandal_name": clean(f["m"]), "district_name": clean(f["dist"]),
                         "plan_mandal_population": int(f.get("pop", 0) or 0), "ac_no": n, "pc_no": ac_pc.get(n),
                         "share_of_mandal": s / tot})
    meta = {k: d[k] for k in ("ideal", "idealac") if k in d}
    shapes = [{"plan_id": plan_id, "kind": "mandal", "mandal_name": clean(f["m"]), "district_name": clean(f["dist"]),
               "ac_no": int(f.get("ac", 0) or 0), "pc_no": int(f.get("pc", 0) or 0), "path": f.get("d", "")}
              for f in d["feats"] if f.get("d")]
    shapes += [{"plan_id": plan_id, "kind": k, "mandal_name": None, "district_name": None, "ac_no": None, "pc_no": None,
                "path": d[k]} for k in ("acb", "pcb", "db") if d.get(k)]
    if d.get("W") and d.get("H"):
        shapes.append({"plan_id": plan_id, "kind": "frame", "mandal_name": None, "district_name": None, "ac_no": None,
                       "pc_no": None, "path": f"{d['W']} {d['H']}"})
    return {"plan_pc": pd.DataFrame(pcs), "plan_ac": pd.DataFrame(acs), "plan_mandal_ac": pd.DataFrame(rows),
            "plan_shapes": pd.DataFrame(shapes), "meta": meta}


# --------------------------------------------------------------------------- matching to our mandals
def match_mandals(plan_mandals: pd.DataFrame, ours: pd.DataFrame, cutoff: float = 0.85,
                  aliases: dict | None = None) -> pd.DataFrame:
    """Give every reference mandal our 2011 mandal code.

    plan_mandals: mandal_name, district_name (unique pairs); ours: mandal_code, mandal_name, district_name.
    aliases: {'District/Plan mandal name': 'our 2011 mandal name'} for mandals created after 2011.
    Order: alias or exact name in the same district -> one name starts with the other (same district) -> close spelling
    (difflib ratio >= cutoff, same district) -> exact name anywhere in the state if unique. Each of our mandals is
    used at most once. Returns plan_mandals + mandal_code (None if unmatched) + match ('exact', 'prefix', 'spelling',
    'other_district', 'none')."""
    pool = defaultdict(dict)                      # district key -> name key -> code
    anywhere = defaultdict(list)
    for r in ours.itertuples(index=False):
        pool[norm(r.district_name)][norm(r.mandal_name)] = r.mandal_code
        anywhere[norm(r.mandal_name)].append(r.mandal_code)
    used, out = set(), []
    pm = plan_mandals[["mandal_name", "district_name"]].drop_duplicates().reset_index(drop=True)
    alias = {(norm(k.split("/", 1)[0]), norm(k.split("/", 1)[1])): norm(v) for k, v in (aliases or {}).items() if "/" in k}
    pending = []
    for i, r in pm.iterrows():                    # pass 1: exact (or a configured alias: newer mandal -> 2011 mandal)
        key = (norm(r.district_name), norm(r.mandal_name))
        c = pool[key[0]].get(alias.get(key, key[1]))
        if c is not None and c not in used:
            used.add(c)
            out.append((i, c, "alias" if key in alias else "exact"))
        else:
            pending.append(i)
    for i in pending:                              # pass 2: prefix, spelling, other district
        r = pm.loc[i]
        k, cand = norm(r.mandal_name), {n: c for n, c in pool[norm(r.district_name)].items() if c not in used}
        hit, how = None, "none"
        pre = [c for n, c in cand.items() if k and n and (n.startswith(k) or k.startswith(n))]
        if len(pre) == 1:
            hit, how = pre[0], "prefix"
        else:
            close = difflib.get_close_matches(k, list(cand), n=1, cutoff=cutoff)
            if close:
                hit, how = cand[close[0]], "spelling"
            else:
                elsewhere = [c for c in anywhere.get(k, []) if c not in used]
                if len(elsewhere) == 1:
                    hit, how = elsewhere[0], "other_district"
        if hit is not None:
            used.add(hit)
        out.append((i, hit, how))
    m = pd.DataFrame(out, columns=["i", "mandal_code", "match"]).set_index("i")
    return pm.join(m)


# --------------------------------------------------------------------------- set comparison
def member_sets(pieces: pd.DataFrame, unit: str, min_share: float = 0.10) -> pd.Series:
    """Mandal set of every seat, with the model's rule: a mandal belongs if >= min_share of its people are in the seat
    or it gives >= min_share of the seat's people. pieces: unit columns + mandal_code, people, share_of_mandal.
    Returns Series indexed by unit -> frozenset of mandal codes."""
    p = pieces[pieces["people"] > 0].copy()
    keys = [unit] if isinstance(unit, str) else list(unit)
    p["seat_people"] = p.groupby(keys)["people"].transform("sum")
    keep = (p["share_of_mandal"] >= min_share) | (p["people"] / p["seat_people"] >= min_share)
    return p[keep].groupby(keys)["mandal_code"].agg(frozenset)


def jaccard(a: frozenset, b: frozenset) -> float:
    return len(a & b) / len(a | b) if (a or b) else 1.0


def set_agreement(ref_sets: pd.Series, our_sets: pd.Series, map_weight: dict | None = None,
                  close: float = 0.8, ref_district: dict | None = None) -> pd.DataFrame:
    """For every reference seat: how often our simulator draws the same mandal set.

    ref_sets: index ref unit -> frozenset; our_sets: MultiIndex (map_no, ac_id) -> frozenset, from all maps.
    map_weight: {(district_code, map_no): weight} (guideline weights, summing to 1 per district) or None (equal).
    A map's weight is taken from the reference seat's own district (ref_district: unit -> district_code), else from
    the district of the best-matching seat (the part of ac_id before the last '-'); 1 / maps when unknown.
    Returns ref unit, maps, maps_exact, p_exact, p_close (best Jaccard >= close), best_jaccard (weighted mean of the
    best Jaccard per map), best_set (the most common best-matching set, ';'-joined)."""
    by_map = defaultdict(list)                    # map_no -> [(district, set)]
    for (m, ac), s in our_sets.items():
        by_map[m].append((str(ac).rsplit("-", 1)[0], s))
    maps = sorted(by_map)
    code_seats = {m: defaultdict(list) for m in maps}     # map -> mandal code -> indexes into by_map[m]
    for m in maps:
        for j, (_, s) in enumerate(by_map[m]):
            for c in s:
                code_seats[m][c].append(j)
    rows = []
    for unit, rs in ref_sets.items():
        tot = ex = cl = jsum = 0.0
        n_ex, best_count = 0, defaultdict(float)
        for m in maps:
            cands = {j for c in rs for j in code_seats[m].get(c, [])}
            best, bset, bdist = 0.0, frozenset(), None
            for j in cands:
                dist, s = by_map[m][j]
                jj = jaccard(rs, s)
                if jj > best:
                    best, bset, bdist = jj, s, dist
            dkey = (ref_district or {}).get(unit) or bdist
            w = 1.0 / len(maps) if map_weight is None else float(map_weight.get((dkey, m), 1.0 / len(maps)))
            tot += w
            jsum += w * best
            if best >= 0.999:
                ex += w
                n_ex += 1
            if best >= close:
                cl += w
            if bset:
                best_count[bset] += w
        top = max(best_count, key=best_count.get) if best_count else frozenset()
        rows.append({"ref_unit": unit, "maps": len(maps), "maps_exact": n_ex,
                     "p_exact": ex / tot if tot else np.nan, "p_close": cl / tot if tot else np.nan,
                     "best_jaccard": jsum / tot if tot else np.nan, "best_set": ";".join(sorted(top))})
    return pd.DataFrame(rows)


def best_overlap(ref_people: pd.DataFrame, our_people: pd.DataFrame, ref_unit: str, our_unit: str,
                 mandal_pop: pd.Series | None = None) -> pd.DataFrame:
    """Match reference seats to seats of ours one to one (each of our seats used once), by people shared.

    Both frames: mandal_code, <unit>, people. Inside a mandal split by either plan the villages of each piece are
    unknown, so two estimates are kept: shared_max = min(ref piece, our piece) (upper bound) and shared = ref piece x our
    piece / mandal people (pieces spread evenly; the central estimate). mandal_pop defaults to the sum of the
    reference pieces. Greedy matching on `shared`, largest first; a reference seat left without a free partner gets
    none. Returns ref_unit, our_unit, shared, shared_max, ref_people, our_people, overlap_ref, overlap_ref_max,
    overlap_union."""
    j = ref_people.merge(our_people, on="mandal_code", suffixes=("_ref", "_our"))
    mp = mandal_pop if mandal_pop is not None else ref_people.groupby("mandal_code")["people"].sum()
    tot = j["mandal_code"].map(mp).astype(float)
    j["shared"] = (j["people_ref"] * j["people_our"] / tot.where(tot > 0)).fillna(0.0)
    j["shared"] = np.minimum(j["shared"], np.minimum(j["people_ref"], j["people_our"]))
    j["shared_max"] = np.minimum(j["people_ref"], j["people_our"])
    s = j.groupby([ref_unit, our_unit])[["shared", "shared_max"]].sum().reset_index()
    s = s.sort_values(["shared", "shared_max"], ascending=False)
    used_r, used_o, keep = set(), set(), []
    for i, r in zip(s.index, s.itertuples(index=False)):
        a, b = getattr(r, ref_unit), getattr(r, our_unit)
        if a not in used_r and b not in used_o:
            used_r.add(a)
            used_o.add(b)
            keep.append(i)
    s = s.loc[keep]
    rt = ref_people.groupby(ref_unit)["people"].sum()
    ot = our_people.groupby(our_unit)["people"].sum()
    s = s.set_index(ref_unit).reindex(rt.index).rename_axis(ref_unit).reset_index()
    s["shared"] = s["shared"].fillna(0.0)
    s["shared_max"] = s["shared_max"].fillna(0.0)
    s["ref_people"] = s[ref_unit].map(rt)
    s["our_people"] = s[our_unit].map(ot)
    s["overlap_ref"] = s["shared"] / s["ref_people"]
    s["overlap_ref_max"] = s["shared_max"] / s["ref_people"]
    s["overlap_union"] = s["shared"] / (s["ref_people"] + s["our_people"].fillna(0) - s["shared"])
    return s.reset_index(drop=True)


# --------------------------------------------------------------------------- rule checks
def crosses(groups: pd.DataFrame, unit: str, north: set[str], south: set[str]) -> pd.Series:
    """True per unit when it has districts on both banks (district keys normalised with norm())."""
    g = groups.groupby(unit)["district_key"].agg(set)
    return g.map(lambda s: bool(s & north) and bool(s & south))


def plan_checks(ac: pd.DataFrame, pcs: pd.DataFrame, mandal_ac: pd.DataFrame, total: float, n_ac: int, n_pc: int,
                tol: float, north: set[str], south: set[str]) -> dict:
    """Rule checks for one plan. ac: ac_no, pc_no, district_key, population, category; pcs: pc_no, category;
    mandal_ac: mandal_code, ac_no, share_of_mandal. total = state population used for the averages."""
    q_ac, q_pc = total / n_ac, total / n_pc
    a = ac.copy()
    a["dev_state"] = a["population"] / q_ac - 1
    d_avg = a.groupby("district_key")["population"].transform("sum") / a.groupby("district_key")["population"].transform("size")
    a["dev_district"] = a["population"] / d_avg - 1
    p = a.groupby("pc_no").agg(population=("population", "sum"), districts=("district_key", "nunique"))
    split = mandal_ac.loc[mandal_ac["share_of_mandal"] < 0.999, "mandal_code"].nunique()
    cr = crosses(a, "pc_no", north, south)
    cat = lambda t, c: int((t["category"] == c).sum())
    return {"ac_total": len(a), "pc_total": len(pcs), "ac_sc": cat(a, "SC"), "ac_st": cat(a, "ST"),
            "pc_sc": cat(pcs, "SC"), "pc_st": cat(pcs, "ST"),
            "pc_max_abs_dev_pct": float((p["population"] / q_pc - 1).abs().max() * 100),
            "ac_beyond_tol_state": int((a["dev_state"].abs() > tol + 1e-9).sum()),
            "ac_beyond_tol_district": int((a["dev_district"].abs() > tol + 1e-9).sum()),
            "pc_one_district": int((p["districts"] == 1).sum()), "pc_three_plus_districts": int((p["districts"] >= 3).sum()),
            "pc_krishna_crossing": int(cr.sum()), "split_mandals": int(split)}


def ensemble_checks(maps: pd.DataFrame, pcr: pd.DataFrame, am: pd.DataFrame, total: float, n_ac: int, n_pc: int,
                    tol: float, north: set[str], south: set[str]) -> pd.DataFrame:
    """The same checks on every simulated map. maps: ensemble_maps (map_no, ac_id, district_key, pc_no, population,
    category); pcr: pc_reservation (map_no, pc_no, category); am: ac_mandals (map_no, mandal_code, share_of_mandal).
    Returns one row per map."""
    split = am[am["share_of_mandal"] < 0.999].groupby("map_no")["mandal_code"].nunique()
    rows = []
    for m, mm in maps.groupby("map_no"):
        ac = mm.rename(columns={"ac_id": "ac_no"})
        pc = pcr[pcr["map_no"] == m]
        r = plan_checks(ac, pc, pd.DataFrame({"mandal_code": [], "share_of_mandal": []}), total, n_ac, n_pc, tol,
                        north, south)
        r["split_mandals"] = int(split.get(m, 0))
        r["map_no"] = int(m)
        rows.append(r)
    return pd.DataFrame(rows)


CHECKS = [  # key, label, unit, better ('low' / 'high' / 'target'), rule text
    ("ac_total", "Assembly seats", "seats", "target", "Delimitation Act 2026 s.8 first proviso: a multiple of the Lok Sabha seats (base: 266 = 38 × 7)"),
    ("pc_total", "Lok Sabha seats", "seats", "target", "Delimitation Act 2026 s.10: 25 × 1.5 = 37.5, rounded (base: 38)"),
    ("ac_sc", "SC Assembly seats", "seats", "target", "Art 332: in proportion to the SC population"),
    ("ac_st", "ST Assembly seats", "seats", "target", "Art 332: in proportion to the ST population"),
    ("pc_sc", "SC Lok Sabha seats", "seats", "target", "Art 330: in proportion to the SC population"),
    ("pc_st", "ST Lok Sabha seats", "seats", "target", "Art 330: in proportion to the ST population"),
    ("pc_max_abs_dev_pct", "Largest Lok Sabha deviation", "%", "low", "Within ±10% of the state average"),
    ("ac_beyond_tol_state", "Assembly seats beyond ±10% (state average)", "seats", "low", "Our model's own test: within ±10% of the state average"),
    ("ac_beyond_tol_district", "Assembly seats beyond ±10% (district average)", "seats", "low", "2008 Commission guideline: within ±10% of the district average"),
    ("pc_one_district", "Lok Sabha seats inside one district", "seats", "high", "2008 practice: a seat inside one district where practicable"),
    ("pc_three_plus_districts", "Lok Sabha seats over 3+ districts", "seats", "low", "2008 practice"),
    ("pc_krishna_crossing", "Lok Sabha seats across the Krishna", "seats", "low", "No 2008 AP Lok Sabha seat crossed the Krishna"),
    ("split_mandals", "Mandals split between Assembly seats", "mandals", "low", "2008 practice: whole mandals where practicable"),
]


BALANCE = ("pc_max_abs_dev_pct", "ac_beyond_tol_state", "ac_beyond_tol_district")


def summary_table(ref: dict, ens: pd.DataFrame, shown: dict | None = None, targets: dict | None = None,
                  approx_balance: bool = False) -> pd.DataFrame:
    """One row per check: reference value, ours mean / p05 / p95 across maps (and on the shown map if given), and the
    verdict ('better'):
      target rules (seat counts): 'same' (both meet the legal target), 'reference' / 'ours' (only that plan meets it),
        'differs' (neither); target = targets[k] (from the Act and the population shares), else our range
      other rules: 'same' (reference inside our 5th-95th percentile range), 'reference' / 'ours' (closer to the rule)
      'approx': balance rules when the reference splits mandals in equal parts (its figures are not village-based)
      'n/a': this model has no value for the rule in this run."""
    rows = []
    for k, label, unit, better, rule in CHECKS:
        v = ens[k].astype(float).dropna() if k in ens else pd.Series(dtype=float)
        mean = float(v.mean()) if len(v) else np.nan
        lo, hi = (float(np.percentile(v, 5)), float(np.percentile(v, 95))) if len(v) else (np.nan, np.nan)
        r = ref.get(k, np.nan)
        t = (targets or {}).get(k)
        if pd.isna(r) or pd.isna(mean):
            verdict = "n/a"
        elif better == "target":
            if t is None:
                verdict = "same" if lo <= r <= hi else "differs"
            else:
                ref_ok, our_ok = r == t, lo == t and hi == t
                verdict = {(True, True): "same", (True, False): "reference", (False, True): "ours",
                           (False, False): "differs"}[(ref_ok, our_ok)]
        elif approx_balance and k in BALANCE:
            verdict = "approx"
        elif better == "low":
            verdict = "same" if lo <= r <= hi else ("reference" if r < lo else "ours")
        else:
            verdict = "same" if lo <= r <= hi else ("reference" if r > hi else "ours")
        rows.append({"check": k, "label": label, "unit": unit, "rule": rule, "reference": r, "target": t,
                     "ours_mean": mean, "ours_p05": lo, "ours_p95": hi,
                     "ours_shown": (shown or {}).get(k, np.nan), "better": verdict})
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------- ingest (bronze copy + silver tables)
SILVER_TABLES = ("reference_plans", "reference_plan_pc", "reference_plan_ac", "reference_plan_mandal_ac")
SHAPES_TABLE = "reference_plan_shapes"          # the plan's own drawing (display only; optional)


def plan_slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(text).lower()).strip("_")[:40] or "reference"


def ingest_plan(path, data_dir, plan_id: str | None = None, name: str | None = None) -> dict:
    """Copy a reference plan's mapdata.json to data/bronze/reference_plans/<plan_id>/ (as received) and write the
    parsed tables to data/silver/reference_plan_*.parquet, replacing earlier rows of the same plan_id only."""
    import json
    import shutil
    from datetime import datetime, timezone
    from pathlib import Path

    from .store import file_sha256

    path, data_dir = Path(path), Path(data_dir)
    if not path.exists():
        raise FileNotFoundError(path)
    d = json.loads(path.read_text(encoding="utf-8"))
    name = name or d.get("title") or path.parent.name or path.stem
    plan_id = plan_slug(plan_id or name)
    bronze = data_dir / "bronze" / "reference_plans" / plan_id
    bronze.mkdir(parents=True, exist_ok=True)
    dest = bronze / path.name
    if dest.exists() and file_sha256(dest) != file_sha256(path):     # bronze is never overwritten (golden rule 9)
        dest = bronze / f"{file_sha256(path)[:8]}_{path.name}"
    if not dest.exists():
        shutil.copy2(path, dest)
    t = parse_plan(d, plan_id)
    meta = pd.DataFrame([{"plan_id": plan_id, "plan_name": name, "source_file": str(dest), "sha256": file_sha256(dest),
                          "ingested_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                          "pcs": len(t["plan_pc"]), "acs": len(t["plan_ac"]),
                          "mandals": t["plan_mandal_ac"][["mandal_name", "district_name"]].drop_duplicates().shape[0],
                          "population": int(t["plan_ac"]["population"].sum()),
                          "ideal_pc": t["meta"].get("ideal"), "ideal_ac": t["meta"].get("idealac")}])
    silver = data_dir / "silver"
    silver.mkdir(parents=True, exist_ok=True)
    frames = dict(zip(SILVER_TABLES, (meta, t["plan_pc"], t["plan_ac"], t["plan_mandal_ac"])))
    if len(t["plan_shapes"]):
        frames[SHAPES_TABLE] = t["plan_shapes"]
    for tbl, df in frames.items():
        f = silver / f"{tbl}.parquet"
        if f.exists():
            old = pd.read_parquet(f)
            df = pd.concat([old[old["plan_id"] != plan_id], df], ignore_index=True)
        df.to_parquet(f, index=False)
    return {"plan_id": plan_id, "plan_name": name, **{k: int(meta.iloc[0][k]) for k in ("pcs", "acs", "mandals", "population")}}


# --------------------------------------------------------------------------- full comparison (stage benchmark)
def compare_plan(plan_id: str, plan_ac: pd.DataFrame, plan_pc: pd.DataFrame, plan_mandal_ac: pd.DataFrame,
                 ours_mandals: pd.DataFrame, ensemble_maps: pd.DataFrame, pc_reservation: pd.DataFrame,
                 ac_mandals: pd.DataFrame, predicted_seats: pd.DataFrame, weights: pd.DataFrame | None,
                 district_names: dict, n_ac: int, n_pc: int, total: float, tol: float,
                 north: set[str], south: set[str], min_share: float = 0.10,
                 aliases: dict | None = None, targets: dict | None = None) -> dict[str, pd.DataFrame]:
    """Everything the Benchmark page shows for one reference plan (all inputs already loaded).

    ours_mandals: mandal_code, mandal_name, district_name, population (our 2011 people per mandal);
    ensemble_maps / pc_reservation / ac_mandals: all simulated maps; predicted_seats: the shown map (ac_id, map_no,
    district_code, pc_no, population, category); weights: map_sop_weights (district_code, map_no, weight).
    targets: legal seat counts for this population ({ac_total, pc_total, ac_sc, ac_st, pc_sc, pc_st}).
    Returns benchmark_summary, benchmark_ac, benchmark_pc, benchmark_mandal, benchmark_district, benchmark_match."""
    pa, pp, pma = plan_ac.copy(), plan_pc.copy(), plan_mandal_ac.copy()
    # 1. our mandal codes for the plan's mandals
    match = match_mandals(pma, ours_mandals, aliases=aliases)
    pma = pma.merge(match, on=["mandal_name", "district_name"], how="left")
    our_pop = ours_mandals.set_index("mandal_code")["population"]
    pma["people"] = pma["share_of_mandal"] * pma["mandal_code"].map(our_pop).fillna(0)
    ok = pma[pma["mandal_code"].notna()]
    # does the plan split mandals in equal parts (1/2, 1/3 ...) rather than by village populations?
    sp = pma[pma["share_of_mandal"] < 0.999]
    n_parts = sp.groupby(["mandal_name", "district_name"])["ac_no"].transform("size")
    equal_splits = bool(len(sp)) and float(((sp["share_of_mandal"] - 1 / n_parts).abs() < 0.005).mean()) >= 0.9

    # 2. rule checks: the plan on its own population figures, ours on every map and on the shown map
    pa["district_key"] = pa["district_name"].map(norm)
    ref = plan_checks(pa, pp, ok, float(pa["population"].sum()), len(pa), len(pp), tol, north, south)  # its own counts
    em = ensemble_maps.copy()
    em["district_key"] = em["district_code"].map(lambda c: norm(district_names.get(c, c)))
    ens = ensemble_checks(em, pc_reservation, ac_mandals, total, n_ac, n_pc, tol, north, south)
    ps = predicted_seats.copy()
    ps["district_key"] = ps["district_code"].map(lambda c: norm(district_names.get(c, c)))
    shown_am = ac_mandals.merge(ps[["map_no", "ac_id"]], on=["map_no", "ac_id"])
    shown_split = shown_am.groupby("mandal_code").agg(n=("ac_id", "nunique"), s=("share_of_mandal", "max"))
    shown = plan_checks(ps.rename(columns={"ac_id": "ac_no"}), pd.DataFrame({"category": []}),
                        pd.DataFrame({"mandal_code": [], "share_of_mandal": []}), total, n_ac, n_pc, tol, north, south)
    shown["split_mandals"] = int(((shown_split["n"] > 1) | (shown_split["s"] < 0.999)).sum())
    shown["pc_total"] = float(ps["pc_no"].nunique())
    shown_map = int(ps["map_no"].mode().iloc[0]) if "map_no" in ps and len(ps) else None
    pcr_s = pc_reservation[pc_reservation["map_no"] == shown_map] if shown_map is not None else pc_reservation.iloc[:0]
    for k, c in (("pc_sc", "SC"), ("pc_st", "ST")):
        shown[k] = float((pcr_s["category"] == c).sum()) if len(pcr_s) else np.nan
    summary = summary_table(ref, ens, shown, targets, approx_balance=equal_splits)

    # 3. Assembly seats: same mandal set across maps, and the shown-map seat sharing most people
    ref_sets = member_sets(ok.rename(columns={"ac_no": "unit"}), "unit", min_share)
    am = ac_mandals.rename(columns={"population": "people"})
    our_sets = member_sets(am, ["map_no", "ac_id"], min_share)
    mw = None if weights is None or weights.empty else {(r.district_code, int(r.map_no)): float(r.weight)
                                                        for r in weights.itertuples(index=False)}
    code_of = {norm(v): k for k, v in district_names.items()}
    ref_dist = dict(zip(pa["ac_no"], pa["district_key"].map(code_of)))
    agree = set_agreement(ref_sets, our_sets, mw, ref_district=ref_dist).rename(columns={"ref_unit": "ac_no"})
    our_people = shown_am.rename(columns={"population": "people"})[["mandal_code", "ac_id", "people"]]
    ov = best_overlap(ok[["mandal_code", "ac_no", "people"]], our_people, "ac_no", "ac_id", our_pop)
    bac = pa.drop(columns=["district_key"]).merge(agree, on="ac_no", how="left").merge(
        ov[["ac_no", "ac_id", "shared", "shared_max", "ref_people", "overlap_ref", "overlap_ref_max", "overlap_union"]],
        on="ac_no", how="left")
    shown_sets = member_sets(shown_am.rename(columns={"population": "people"}), "ac_id", min_share)
    bac["ref_set"] = bac["ac_no"].map(lambda n: ";".join(sorted(ref_sets.get(n, frozenset()))))
    bac["our_set"] = bac["ac_id"].map(lambda a: ";".join(sorted(shown_sets.get(a, frozenset()))) if isinstance(a, str) else "")
    bac["n_mandals"] = bac["ac_no"].map(lambda n: len(ref_sets.get(n, ())))
    # one measure (our maps): the same mandals / close / partly / different; a seat inside one city mandal has a
    # trivial one-mandal set, so it is labelled apart and left out of the set headline
    bac["agreement"] = np.select([bac["n_mandals"] <= 1, bac["p_exact"] >= 0.5, bac["p_close"] >= 0.5,
                                  bac["best_jaccard"] >= 0.5],
                                 ["Inside one mandal", "Same mandals", "Close", "Partly"], "Different")

    # 4. Lok Sabha seats: people overlap with the shown map, and mandal sets across maps
    ref_pc = ok.groupby(["mandal_code", "pc_no"], as_index=False).agg(people=("people", "sum"),
                                                                      share_of_mandal=("share_of_mandal", "sum"))
    our_pc_shown = our_people.merge(ps[["ac_id", "pc_no"]], on="ac_id").groupby(
        ["mandal_code", "pc_no"], as_index=False)["people"].sum().rename(columns={"pc_no": "our_pc"})
    ovp = best_overlap(ref_pc[["mandal_code", "pc_no", "people"]], our_pc_shown, "pc_no", "our_pc", our_pop)
    pcs_all = ac_mandals.merge(ensemble_maps[["map_no", "ac_id", "pc_no"]], on=["map_no", "ac_id"])
    pcs_all = pcs_all.groupby(["map_no", "pc_no", "mandal_code"], as_index=False).agg(
        people=("population", "sum"), share_of_mandal=("share_of_mandal", "sum"))
    pcs_all["pc_id"] = "PC-" + pcs_all["pc_no"].astype(int).astype(str)
    agree_pc = set_agreement(member_sets(ref_pc.rename(columns={"pc_no": "unit"}), "unit", min_share),
                             member_sets(pcs_all, ["map_no", "pc_id"], min_share), None, close=0.8)
    bpc = pp.merge(agree_pc.rename(columns={"ref_unit": "pc_no"})[["pc_no", "p_exact", "p_close", "best_jaccard"]],
                   on="pc_no", how="left").merge(
        ovp[["pc_no", "our_pc", "overlap_ref", "overlap_ref_max", "overlap_union"]], on="pc_no", how="left")
    acd = pa.groupby("pc_no")["district_key"].agg(set)
    bpc["crosses_krishna"] = bpc["pc_no"].map(lambda n: bool(acd.get(n, set()) & north) and bool(acd.get(n, set()) & south))
    bpc["n_districts"] = bpc["pc_no"].map(lambda n: len(acd.get(n, ())))

    # 5. mandals: main seat in each plan, and whether the two agree
    main_ref = ok.sort_values("share_of_mandal", ascending=False).drop_duplicates("mandal_code")[
        ["mandal_code", "mandal_name", "district_name", "ac_no", "pc_no", "share_of_mandal"]]
    main_our = shown_am.sort_values("share_of_mandal", ascending=False).drop_duplicates("mandal_code")[
        ["mandal_code", "ac_id"]].merge(ps[["ac_id", "pc_no"]].rename(columns={"pc_no": "our_pc"}), on="ac_id", how="left")
    bm = main_ref.rename(columns={"share_of_mandal": "ref_share"}).merge(main_our, on="mandal_code", how="left")
    acmap = dict(zip(ov["ac_no"], ov["ac_id"]))
    pcmap = dict(zip(ovp["pc_no"], ovp["our_pc"]))
    bm["same_ac"] = bm["ac_no"].map(acmap).eq(bm["ac_id"])
    bm["same_pc"] = bm["pc_no"].map(pcmap).eq(bm["our_pc"])
    bm["ref_split"] = bm["mandal_code"].isin(ok.loc[ok["share_of_mandal"] < 0.999, "mandal_code"])
    bm["population"] = bm["mandal_code"].map(our_pop)

    # 6. districts
    pa["district_code"] = pa["district_key"].map(code_of)
    dist = pd.DataFrame({"district_code": sorted(set(ps["district_code"]))})
    dist["district_name"] = dist["district_code"].map(district_names)
    dist["ours_ac"] = dist["district_code"].map(ps.groupby("district_code").size())
    dist["ref_ac"] = dist["district_code"].map(pa.groupby("district_code").size()).fillna(0).astype(int)
    dist["ref_population"] = dist["district_code"].map(pa.groupby("district_code")["population"].sum())
    d_avg = pa.groupby("district_code")["population"].transform("mean")
    pa["beyond_district_tol"] = (pa["population"] / d_avg - 1).abs() > tol + 1e-9
    dist["ref_beyond_tol"] = dist["district_code"].map(pa.groupby("district_code")["beyond_district_tol"].sum()).fillna(0).astype(int)
    bac_d = bac.assign(district_code=bac["district_name"].map(norm).map(code_of))
    dist["ref_same_set_pct"] = dist["district_code"].map(bac_d.groupby("district_code")["p_exact"].mean() * 100)
    dist["people_same_seat_pct"] = dist["district_code"].map(
        bac_d.groupby("district_code").apply(lambda g: g["shared"].sum() / g["ref_people"].sum() * 100, include_groups=False))
    bmd = bm.assign(district_code=bm["mandal_code"].map(ours_mandals.set_index("mandal_code")["district_code"])
                    if "district_code" in ours_mandals else None)
    if "district_code" in bmd:
        dist["ref_split_mandals"] = dist["district_code"].map(bmd.groupby("district_code")["ref_split"].sum()).fillna(0).astype(int)
    ref_pc_d = pa.groupby("pc_no")["district_code"].agg(set)
    dist["ref_pc_inside"] = dist["district_code"].map(
        lambda c: int(sum(1 for s in ref_pc_d if s == {c})))
    dist["ref_pc_touching"] = dist["district_code"].map(lambda c: int(sum(1 for s in ref_pc_d if c in s)))

    # 7. headline agreement rows
    multi = bac[bac["n_mandals"] > 1]
    rp = bac["ref_people"].sum()
    pp_ = ovp["ref_people"].sum()
    extra = [("people_same_ac_pct", "People in the same Assembly seat (central estimate)", "%", bac["shared"].sum() / rp * 100),
             ("people_same_ac_max_pct", "People in the same Assembly seat (upper bound)", "%",
              bac["shared_max"].sum() / rp * 100),
             ("people_same_pc_pct", "People in the same Lok Sabha seat (central estimate)", "%",
              ovp["shared"].sum() / pp_ * 100),
             ("people_same_pc_max_pct", "People in the same Lok Sabha seat (upper bound)", "%",
              ovp["shared_max"].sum() / pp_ * 100),
             ("ref_ac_multi", "Reference Assembly seats made of 2+ mandals", "seats", int(len(multi))),
             ("ref_ac_sets_drawn", "…of which our model draws the exact mandal set at least once", "seats",
              int((multi["maps_exact"] > 0).sum())),
             ("ref_ac_same_set_mean_pct", "Average share of our maps drawing the reference mandal set", "%",
              multi["p_exact"].mean() * 100 if len(multi) else np.nan),
             ("ref_equal_splits", "Reference splits mandals in equal parts (not by village)", "flag", float(equal_splits)),
             ("mandals_matched", "Reference mandals matched to ours by name", "mandals", int(match["mandal_code"].notna().sum()))]
    summary = pd.concat([summary, pd.DataFrame([{"check": k, "label": l, "unit": u, "rule": "Agreement", "reference": v,
                                                 "better": "n/a"} for k, l, u, v in extra])], ignore_index=True)
    out = {"benchmark_summary": summary, "benchmark_ac": bac, "benchmark_pc": bpc, "benchmark_mandal": bm,
           "benchmark_district": dist, "benchmark_match": match}
    return {k: v.assign(plan_id=plan_id) for k, v in out.items()}
