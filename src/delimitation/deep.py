"""Deep (full-length) ensemble for ONE district, and how well its sets are covered.

The quick run (2 chains x 400 steps, 50 maps) sees only part of a district's likely divisions ("sets"); red-team
review 2026-12-19: in Srikakulam 24 of 31 sets were seen once, the two chains shared no set, coverage ~52%.
A deep run runs many independent ReCom chains (different seeds and starting maps) for longer and keeps every
post-burn-in state, then measures:

- convergence: Gelman-Rubin R-hat per plan statistic, and between-chain agreement of SET frequencies (total variation);
- coverage: Good-Turing sample coverage 1 - f1/n (share of the map mass in sets already seen), Chao1 lower bound on
  the number of sets, and the curve of sets seen against maps drawn;
- set stability: each set's share overall and per chain.

Tables carry their own names (deep_*), never ensemble_* / district_sets*, so the dashboard's data is untouched.
"""
from __future__ import annotations

import json
import math
from collections import Counter

import numpy as np
import pandas as pd


def deep_jobs(base_job: dict, chains: int, steps: int, seed0: int) -> list[dict]:
    """One job per chain (so chains run in parallel): same district, its own seed and random starting map."""
    jobs = []
    for c in range(chains):
        j = dict(base_job)
        j.update({"chains": 1, "steps": int(steps), "keep": 10 ** 9, "seed": int(seed0) + 1000 * c})
        j["chain_id"] = c
        jobs.append(j)
    return jobs


def good_turing(counts) -> dict:
    """counts: maps per set. Returns n, sets, f1, f2, coverage (1 - f1/n), chao1 (lower bound on the number of sets)."""
    c = [int(x) for x in counts if x > 0]
    n, s = sum(c), len(c)
    f = Counter(c)
    f1, f2 = f.get(1, 0), f.get(2, 0)
    cov = 1 - f1 / n if n else float("nan")
    if not n:
        chao1 = float("nan")
    elif f2 > 0:                                  # classic Chao1 (Chao 1987), as iNEXT / EstimateS when f2 > 0
        chao1 = s + (n - 1) / n * f1 * f1 / (2 * f2)
    else:                                         # bias-corrected form when no set was seen exactly twice
        chao1 = s + (n - 1) / n * f1 * (f1 - 1) / 2
    return {"maps": n, "sets": s, "f1": f1, "f2": f2, "coverage": cov, "chao1": chao1}


def set_keys(am: pd.DataFrame, min_share: float = 0.10) -> pd.Series:
    """Set key per map (the mandal-group division, same rule as mandals.district_sets): map_no -> key."""
    a = am[(am["share_of_mandal"] >= min_share) | (am["share_of_seat"] >= min_share)].copy()
    a["tok"] = a["mandal_code"].astype(str) + np.where(a["share_of_mandal"] < 0.999, "*", "")
    seat = a.groupby(["map_no", "ac_id"])["tok"].apply(lambda t: ";".join(sorted(t)))
    return seat.groupby(level="map_no").apply(lambda g: "|".join(sorted(g)))


def coverage_report(keys: pd.Series, chain_of: pd.Series, weights: pd.Series | None = None,
                    order: pd.Series | None = None) -> dict:
    """keys: map_no -> set key; chain_of: map_no -> chain. Overall and per-chain Good-Turing, between-chain total
    variation of set shares (max over chain pairs and mean), share of the top set per chain, and with weights the
    SOP-weighted share of map mass in sets seen once."""
    k = keys.rename("key").to_frame().join(chain_of.rename("chain"))
    out = good_turing(k["key"].value_counts().tolist())
    per = {}
    shares = {}
    for c, g in k.groupby("chain"):
        per[int(c)] = good_turing(g["key"].value_counts().tolist())
        shares[int(c)] = g["key"].value_counts(normalize=True)
    tv = []
    cs = sorted(shares)
    for i in range(len(cs)):
        for j in range(i + 1, len(cs)):
            a, b = shares[cs[i]], shares[cs[j]]
            idx = a.index.union(b.index)
            tv.append(0.5 * float((a.reindex(idx, fill_value=0) - b.reindex(idx, fill_value=0)).abs().sum()))
    out.update({"chains": len(cs), "tv_max": max(tv) if tv else float("nan"),
                "tv_mean": float(np.mean(tv)) if tv else float("nan"),
                "sets_in_every_chain": int(sum(all(key in shares[c].index for c in cs) for key in k["key"].unique())),
                "per_chain": json.dumps({c: {kk: (round(v, 4) if isinstance(v, float) else v) for kk, v in d.items()}
                                         for c, d in per.items()})})
    if order is not None:                         # independent-draw checks corrected for repeats within a chain
        rc = run_counts(k["key"], k["chain"], order)
        gr = good_turing(rc)
        out.update({"coverage_runs": gr["coverage"], "chao1_runs": gr["chao1"], "runs": gr["maps"],
                    "needed_runs_for_95": chao1_needed_maps(rc)})
        if len(cs) > 1:
            out["tv_null"] = null_tv(k["key"], k["chain"])
    if weights is not None:
        w = weights.reindex(k.index).fillna(0.0)
        once = k["key"].map(k["key"].value_counts()) == 1
        out["sop_mass_seen_once"] = float(w[once].sum() / w.sum()) if w.sum() > 0 else float("nan")
    return out


def discovery_curve(keys: pd.Series, order: pd.Series, points: int = 60) -> pd.DataFrame:
    """Sets seen against maps drawn, maps taken in `order` (e.g. interleaving chains by step)."""
    ks = keys.reindex(order.sort_values().index).tolist()
    n = len(ks)
    marks = sorted({max(1, int(round(n * i / points))) for i in range(1, points + 1)})
    seen, rows, j = set(), [], 0
    for i, key in enumerate(ks, 1):
        seen.add(key)
        if j < len(marks) and i == marks[j]:
            rows.append({"maps": i, "sets_seen": len(seen)})
            j += 1
    return pd.DataFrame(rows)


def chao1_needed_maps(counts, target: float = 0.95) -> float:
    """Chao-Jost extrapolation (iid): extra maps needed for sample coverage >= target. inf if f2 = 0 and f1 > 0."""
    c = [int(x) for x in counts if x > 0]
    n = sum(c)
    f = Counter(c)
    f1, f2 = f.get(1, 0), f.get(2, 0)
    if n == 0:
        return float("nan")
    if f1 == 0:
        return 0.0
    if 1 - f1 / n >= target:
        return 0.0
    if f2 == 0:
        f2 = 1                                   # Chao's bias-corrected form when no doubletons are seen
    f0 = (n - 1) / n * f1 * (f1 - 1) / (2 * f2) if f1 > 1 else 0.0
    if f0 <= 0:
        return 0.0
    # coverage after m more: 1 - f1/n * ((n*f0)/(n*f0+f1))^(m+1)  (Chao & Jost 2012)
    a = n * f0 / (n * f0 + f1)
    need = (1 - target) * n / f1
    return max(0.0, math.log(need) / math.log(a) - 1) if 0 < a < 1 and need < 1 else 0.0


def run_chain(job: dict) -> dict:
    """Worker for one deep chain: ensemble.run_district with one chain, its maps returned compactly
    (node order + one seat vector per kept state) so a long chain fits in memory and pickles quickly."""
    from .ensemble import run_district

    r = run_district(job)
    order = sorted(job["nodes"], key=str)
    pos = {n: i for i, n in enumerate(order)}
    by_map: dict = {}
    for _, m, _, step, n_, s_ in r["maps"]:
        v = by_map.get(m)
        if v is None:
            v = by_map[m] = [step, np.zeros(len(order), dtype=np.int16)]
        v[1][pos[n_]] = s_
    r["maps"] = None
    r["order"] = order
    r["states"] = [(m, v[0], v[1]) for m, v in sorted(by_map.items())]
    for row in r["stats"]:
        row["chain"] = job.get("chain_id", 0)
    for row in r["diagnostics"]:
        row["chain"] = job.get("chain_id", 0)
    return r


def families(sets: pd.DataFrame) -> pd.Series:
    """Near-duplicate sets: a set whose seat groups match a MORE likely set's in all but two seats (one boundary
    moved between two neighbouring seats) joins that set's family. sets: option (1 = most likely), seats (JSON).
    Returns option -> family head option (the most likely set of the family)."""
    groups = {int(r.option): [s["codes"] for s in json.loads(r.seats)] for r in sets.itertuples(index=False)}
    head = {}
    bucket: dict = {}
    for o in sorted(groups):
        g = sorted(groups[o])
        k = len(g)
        found = None
        for i in range(k):
            for j in range(i + 1, k):
                key = tuple(x for t, x in enumerate(g) if t not in (i, j))
                h = bucket.get(key)
                if h is not None and (found is None or h < found):
                    found = h
        head[o] = found if found is not None else o
        if head[o] == o:                          # only family heads are compared against (no chaining: red team
            for i in range(k):                    # 2026-12-19 found members up to 9 seats from their head)
                for j in range(i + 1, k):
                    key = tuple(x for t, x in enumerate(g) if t not in (i, j))
                    bucket.setdefault(key, o)
    return pd.Series(head, name="family")


def run_counts(labels: pd.Series, chain_of: pd.Series, order: pd.Series) -> list[int]:
    """Counts per label where consecutive maps of one chain with the same label count once: Good-Turing and Chao1
    assume independent draws, and thinned ReCom maps often repeat the previous set or family."""
    k = pd.DataFrame({"l": labels, "c": chain_of.reindex(labels.index), "o": order.reindex(labels.index)})
    k = k.sort_values(["c", "o"])
    new = (k["l"] != k["l"].shift()) | (k["c"] != k["c"].shift())
    return k.loc[new, "l"].value_counts().tolist()


def chain_tv(labels: pd.Series, chain_of: pd.Series) -> float:
    """Largest total variation between two chains' label shares."""
    sh = pd.crosstab(labels, chain_of.reindex(labels.index))
    sh = (sh / sh.sum()).to_numpy()
    m = sh.shape[1]
    return max((0.5 * float(np.abs(sh[:, i] - sh[:, j]).sum()) for i in range(m) for j in range(i + 1, m)),
               default=float("nan"))


def null_tv(labels: pd.Series, chain_of: pd.Series, shuffles: int = 20, seed: int = 0) -> float:
    """The largest between-chain total variation expected by chance alone at these chain sizes: chain labels
    shuffled across maps (as if every map were an independent draw). Agreement is judged against this."""
    rng = np.random.default_rng(seed)
    c = chain_of.reindex(labels.index).to_numpy()
    return float(np.mean([chain_tv(labels, pd.Series(rng.permutation(c), index=labels.index))
                          for _ in range(shuffles)]))


def split_rhat(x: np.ndarray, chain: np.ndarray) -> float:
    """Split R-hat (Gelman et al. 2013): each chain cut in two halves; between- vs within-half variance."""
    halves = []
    for c in np.unique(chain):
        v = x[chain == c]
        h = len(v) // 2
        if h >= 2:
            halves += [v[:h], v[h:2 * h]]
    if len(halves) < 2:
        return float("nan")
    n = min(len(h) for h in halves)
    a = np.array([h[:n] for h in halves], dtype=float)
    w = a.var(axis=1, ddof=1).mean()
    b = n * a.mean(axis=1).var(ddof=1)
    if w <= 0:
        return 1.0 if b <= 0 else float("inf")
    return float(np.sqrt(((n - 1) / n * w + b / n) / w))


def indicator_rhat(labels: pd.Series, chain_of: pd.Series, order: pd.Series, top: list) -> dict:
    """Split R-hat of the indicator 'this map has label L' for each label in `top` (e.g. the most likely
    families): catches chains stuck in different modes, which summary statistics can miss."""
    k = pd.DataFrame({"l": labels, "c": chain_of.reindex(labels.index), "o": order.reindex(labels.index)})
    k = k.sort_values(["c", "o"])
    return {lab: split_rhat((k["l"] == lab).to_numpy(), k["c"].to_numpy()) for lab in top}


def chain_bootstrap(labels: pd.Series, chain_of: pd.Series, weights: pd.Series | None = None,
                    keep: list | None = None, b: int = 2000, seed: int = 0, q=(0.05, 0.95)) -> pd.DataFrame:
    """Each label's (weighted) share with a 90% interval from resampling whole chains with replacement (chains are
    the independent units). Returns label -> lo, hi, top_share (how often it is the most likely label)."""
    w = (weights.reindex(labels.index).fillna(0.0) if weights is not None
         else pd.Series(1.0, index=labels.index))
    tab = pd.crosstab(labels, chain_of.reindex(labels.index), values=w, aggfunc="sum").fillna(0.0)
    if keep is not None:
        rest = tab.drop(index=[x for x in keep if x in tab.index]).sum()
        tab = tab.reindex([x for x in keep if x in tab.index])
    else:
        rest = pd.Series(0.0, index=tab.columns)
    tot = tab.sum() + rest
    rng = np.random.default_rng(seed)
    m = tab.shape[1]
    pick = rng.integers(0, m, size=(b, m))
    cnt = np.stack([np.bincount(r, minlength=m) for r in pick])          # b x chains
    num = cnt @ tab.to_numpy().T                                         # b x labels
    den = cnt @ tot.to_numpy()
    sh = num / np.where(den > 0, den, 1)[:, None]
    lo, hi = np.quantile(sh, q[0], axis=0), np.quantile(sh, q[1], axis=0)
    top = np.bincount(sh.argmax(axis=1), minlength=len(tab)) / b
    return pd.DataFrame({"lo": lo, "hi": hi, "top_share": top}, index=tab.index)
