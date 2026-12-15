"""District-level Lok Sabha plans (F18, docs/FORMULAS.md): the exact count behind "how can AP's districts be grouped
into Lok Sabha seats?".

Every Lok Sabha seat (PC) is `size` whole Assembly seats (ACs) taken from at most `max_districts` (= 2) districts
that touch each other. A district with n ACs fills floor-many *whole* PCs on its own and gives its other ACs to
*shared* PCs with neighbours. A *plan* says, for every pair of neighbouring districts, how many shared PCs they form
and how many ACs each side gives to each. Plans are counted exactly by depth-first search:

* the fewest shared (two-district) PCs any plan can have,
* every plan with exactly that many (capped by `limit`),
* population balance per plan, using each district's average AC (a PC of a ACs from d1 and 7-a from d2 holds
  a x avg(d1) + (7-a) x avg(d2) people): the largest |deviation| from population / PCs,
* pairings found in every plan, and each district's options with the share of plans using them.

This is the same exercise as a hand-drawn "minimum two-district seats" plan, done exhaustively. It works at district
level (AC populations are averages); the simulated maps on the other pages then draw the actual seats.
"""
from __future__ import annotations

from collections import Counter, defaultdict

import pandas as pd


def district_adjacency(nodes: pd.DataFrame, edges: pd.DataFrame) -> dict[str, set[str]]:
    """Districts that touch: some graph edge joins a node of one to a node of the other (bridges included)."""
    dist = dict(zip(nodes["node_id"].astype(str), nodes["district_code"].astype(str)))
    a = edges["node_a"].astype(str).map(dist)
    b = edges["node_b"].astype(str).map(dist)
    adj: dict[str, set[str]] = defaultdict(set)
    for x, y in zip(a, b):
        if isinstance(x, str) and isinstance(y, str) and x != y:
            adj[x].add(y)
            adj[y].add(x)
    return adj


def enumerate_plans(acs: dict[str, int], adj: dict[str, set[str]], size: int = 7,
                    limit: int = 200_000, extra: bool = True) -> tuple[int | None, list[tuple], bool]:
    """All plans with the fewest shared PCs.

    acs: district -> number of ACs; adj: district -> neighbours. extra: a district may give its leftover plus any
    number of whole PCs' worth to shared seats (exhaustive); False: only what is left over after the ACs it already
    received (faster, can miss plans). Returns (fewest shared PCs, plans, capped) where a plan is
    a sorted tuple of shared PCs (d1, a1, d2, a2) with d1 < d2 and a1 + a2 = size; whole PCs follow from acs.
    (None, [], False) when no plan exists.

    Exact dynamic programme over districts in breadth-first order: the state is the ACs already promised by earlier
    districts to the ones still to come, so equal states are solved once (memo), then every optimal plan is listed."""
    import sys

    order = _order(acs, adj)
    pos = {d: i for i, d in enumerate(order)}
    later = {d: sorted((e for e in adj.get(d, ()) if e in acs and pos[e] > pos[d]), key=pos.get) for d in order}
    sys.setrecursionlimit(max(10_000, sys.getrecursionlimit()))

    def options(d: str, rest: int) -> list[list[tuple[str, int]]]:
        """New shared PCs district d can open with later neighbours: lists of (neighbour, ACs from d) whose total
        leaves a multiple of `size` (leftover, or leftover + size when `extra`)."""
        # leftover only, or (extra) leftover + any number of whole seats' worth that the district still has
        targets = {rest % size + k * size for k in range(rest // size + 1)} if extra else {rest % size}
        top = max(targets)
        nb = later[d]
        out: list[list[tuple[str, int]]] = []

        def rec(k: int, total: int, last: int, chosen: list):
            if total in targets:
                out.append(list(chosen))
            if k >= len(nb):
                return
            rec(k + 1, total, 1, chosen)                 # done with neighbour k
            for a in range(last, size):                   # another shared PC with neighbour k (sizes non-decreasing)
                if total + a > top:
                    break
                chosen.append((nb[k], a))
                rec(k, total + a, a, chosen)
                chosen.pop()

        rec(0, 0, 1, [])
        uniq = {tuple(o) for o in out}
        return sorted((list(o) for o in uniq), key=lambda o: (len(o), o))

    memo: dict = {}

    def key(i: int, given: dict) -> tuple:
        return i, tuple(sorted((d, g) for d, g in given.items() if g))

    def solve(i: int, given: dict) -> tuple[float, int]:
        """(fewest further shared PCs, number of ways) from district i with `given` ACs promised."""
        if i == len(order):
            return (0, 1)
        k = key(i, given)
        if k in memo:
            return memo[k]
        d = order[i]
        rest = acs[d] - given.get(d, 0)
        best, ways = float("inf"), 0
        if rest >= 0:
            for opt in options(d, rest):
                g2 = {e: v for e, v in given.items() if e != d}
                ok = True
                for e, a in opt:
                    g2[e] = g2.get(e, 0) + (size - a)
                    if g2[e] > acs[e]:
                        ok = False
                        break
                if not ok:
                    continue
                b, w = solve(i + 1, g2)
                if b + len(opt) < best:
                    best, ways = b + len(opt), w
                elif b + len(opt) == best:
                    ways += w
        memo[k] = (best, ways)
        return memo[k]

    best, ways = solve(0, {})
    if best == float("inf"):
        return None, [], False
    plans: list[tuple] = []

    def walk(i: int, given: dict, shared: list):
        if len(plans) >= limit:
            return
        if i == len(order):
            plans.append(tuple(sorted(shared)))
            return
        d = order[i]
        rest = acs[d] - given.get(d, 0)
        target = memo[key(i, given)][0]
        for opt in options(d, rest):
            g2 = {e: v for e, v in given.items() if e != d}
            ok = True
            for e, a in opt:
                g2[e] = g2.get(e, 0) + (size - a)
                if g2[e] > acs[e]:
                    ok = False
                    break
            if not ok or solve(i + 1, g2)[0] + len(opt) != target:
                continue
            add = [(d, a, e, size - a) if d < e else (e, size - a, d, a) for e, a in opt]
            walk(i + 1, g2, shared + add)

    walk(0, {}, [])
    return int(best), plans, ways > len(plans)


def _order(acs: dict[str, int], adj: dict[str, set[str]]) -> list[str]:
    """Breadth-first order from the district with the fewest neighbours, so shared PCs are decided early."""
    left = set(acs)
    order: list[str] = []
    while left:
        start = min(left, key=lambda d: (len(adj.get(d, set()) & left), d))
        queue = [start]
        left.discard(start)
        while queue:
            d = queue.pop(0)
            order.append(d)
            for e in sorted(adj.get(d, set()) & left):
                left.discard(e)
                queue.append(e)
    return order


def plan_balance(plan: tuple, acs: dict[str, int], pop: dict[str, float], size: int = 7) -> float:
    """Largest |deviation| of any PC in the plan from population / PCs, with district-average ACs."""
    n_pc = sum(acs.values()) // size
    ideal = sum(pop.values()) / n_pc
    avg = {d: pop[d] / acs[d] for d in acs if acs[d]}
    devs = []
    used = Counter()
    for d1, a1, d2, a2 in plan:
        devs.append(abs((a1 * avg[d1] + a2 * avg[d2]) / ideal - 1))
        used[d1] += a1
        used[d2] += a2
    for d in acs:
        if acs[d] - used[d] >= size:
            devs.append(abs(size * avg[d] / ideal - 1))
    return max(devs) if devs else 0.0


def summarise(acs: dict[str, int], pop: dict[str, float], adj: dict[str, set[str]], size: int = 7,
              limit: int = 200_000, tol: float = 0.10, tight: float = 0.05, extra: bool = True) -> dict[str, pd.DataFrame]:
    """Everything the page shows. Returns
      summary:  one row - fewest_shared, plans, capped, plans_within_tol, plans_within_tight, pcs, one_district_pcs
      pairs:    d1, d2, a1, a2 (ACs from each), plans (with this shared PC at least once), p, in_every_plan
      district_pairs: d1, d2, plans (sharing at least one PC, any sizes), p, in_every_plan
      district: district_code, pattern ("1 whole · 5 with Kadapa"), plans, p
      best:     the best-balanced plan, one row per PC: pc, d1, a1, d2, a2, population, deviation
    """
    fewest, plans, capped = enumerate_plans(acs, adj, size, limit, extra)
    if fewest is None:
        empty = pd.DataFrame()
        return {"summary": pd.DataFrame([{"fewest_shared": None, "plans": 0, "capped": False}]),
                "pairs": empty, "district_pairs": empty, "district": empty, "best": empty}
    n = len(plans)
    bal = [plan_balance(p, acs, pop, size) for p in plans]
    pc_count = sum(acs.values()) // size
    summary = pd.DataFrame([{"fewest_shared": fewest, "plans": n, "capped": capped, "pcs": pc_count,
                             "one_district_pcs": pc_count - fewest,
                             "plans_within_tol": sum(b <= tol + 1e-12 for b in bal),
                             "plans_within_tight": sum(b <= tight + 1e-12 for b in bal),
                             "best_max_dev": min(bal), "tol": tol, "tight": tight}])
    pair_plans, dist_pat = Counter(), defaultdict(Counter)
    for p in plans:
        for key in set(p):
            pair_plans[key] += 1
        per = defaultdict(list)
        for d1, a1, d2, a2 in p:
            per[d1].append((a1, d2))
            per[d2].append((a2, d1))
        for d in acs:
            sh = sorted(per.get(d, []), key=lambda x: (-x[0], x[1]))
            whole = (acs[d] - sum(a for a, _ in sh)) // size
            dist_pat[d][(whole, tuple(sh))] += 1
    pairs = pd.DataFrame([{"d1": k[0], "a1": k[1], "d2": k[2], "a2": k[3], "plans": v, "p": v / n,
                           "in_every_plan": v == n} for k, v in pair_plans.items()])
    dpair = Counter()
    for p in plans:
        for key in {(d1, d2) for d1, _, d2, _ in p}:
            dpair[key] += 1
    district_pairs = pd.DataFrame([{"d1": a, "d2": b, "plans": v, "p": v / n, "in_every_plan": v == n}
                                   for (a, b), v in dpair.items()]).sort_values(["p", "d1"], ascending=[False, True])
    pairs = pairs.sort_values(["p", "d1", "d2"], ascending=[False, True, True]).reset_index(drop=True)
    drow = []
    for d, cnt in dist_pat.items():
        for (whole, sh), v in cnt.most_common():
            drow.append({"district_code": d, "whole": whole, "shared": ";".join(f"{a}:{e}" for a, e in sh),
                         "plans": v, "p": v / n})
    best_plan = plans[min(range(n), key=lambda i: (bal[i], i))]
    ideal = sum(pop.values()) / pc_count
    avg = {d: pop[d] / acs[d] for d in acs if acs[d]}
    rows, used = [], Counter()
    for d1, a1, d2, a2 in best_plan:
        pp = a1 * avg[d1] + a2 * avg[d2]
        rows.append({"d1": d1, "a1": a1, "d2": d2, "a2": a2, "population": pp, "deviation": pp / ideal - 1})
        used[d1] += a1
        used[d2] += a2
    for d in sorted(acs):
        for _ in range((acs[d] - used[d]) // size):
            pp = size * avg[d]
            rows.append({"d1": d, "a1": size, "d2": None, "a2": 0, "population": pp, "deviation": pp / ideal - 1})
    best = pd.DataFrame(rows)
    best.insert(0, "pc", range(1, len(best) + 1))
    summary["district_pairs_in_every_plan"] = int(district_pairs["in_every_plan"].sum())
    return {"summary": summary, "pairs": pairs, "district_pairs": district_pairs.reset_index(drop=True),
            "district": pd.DataFrame(drow), "best": best}
