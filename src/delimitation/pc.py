"""Task T3.3: group one map's assembly seats (ACs) into parliamentary seats (PCs).

Plain words: two ACs touch if any of their building blocks share a border (also across district lines).
On that AC map, draw a random spanning tree and cut off a branch that holds the right number of ACs (F6: 7, or 6
for a few PCs) and a PC's worth of people (state PC quota +/- pc_tolerance), as long as what is left can still
be shared into the remaining PCs. Repeat until every AC is in a PC. Each PC is a connected group of whole ACs.
"""
from __future__ import annotations

import random
from collections import Counter

import networkx as nx

from .seed import random_spanning_tree


def ac_graph(G: nx.Graph, plan: dict, pop: dict) -> tuple[nx.Graph, dict]:
    """AC-level graph from the building-block graph and a node -> seat plan. Returns (graph, AC populations)."""
    A = nx.Graph()
    ac_pop = Counter()
    for n, s in plan.items():
        ac_pop[s] += pop[n]
    A.add_nodes_from(ac_pop)
    for u, v in G.edges:
        a, b = plan.get(u), plan.get(v)
        if a is not None and b is not None and a != b:
            A.add_edge(a, b)
    return A, dict(ac_pop)


def _below(T: nx.Graph, root, weight: dict) -> tuple[dict, dict, dict]:
    parent, order, stack = {root: None}, [], [root]
    while stack:
        n = stack.pop()
        order.append(n)
        for m in T.neighbors(n):
            if m not in parent:
                parent[m] = n
                stack.append(m)
    pop = {n: weight[n] for n in order}
    cnt = {n: 1 for n in order}
    for n in reversed(order):
        p = parent[n]
        if p is not None:
            pop[p] += pop[n]
            cnt[p] += cnt[n]
    return pop, cnt, parent


def group_pcs(A: nx.Graph, ac_pop: dict, sizes: dict, pc_quota: float, tolerance: float, rng: random.Random,
              max_attempts: int = 300, trees_per_cut: int = 50, district: dict | None = None,
              district_surcharge: float = 0.0) -> dict:
    """Return {AC: PC number 1..n}. sizes = F6 composition, e.g. {7: 35, 6: 3}.
    district (AC -> district) with district_surcharge > 0 follows the 2008 practice of keeping a PC inside one district
    where practicable: spanning trees link a district's ACs first (links across a district line cost the surcharge),
    and among the legal cuts, those whose PC lies in the fewest districts are taken."""
    lo, hi = pc_quota * (1 - tolerance), pc_quota * (1 + tolerance)
    n_pc = sum(sizes.values())
    if sum(k * v for k, v in sizes.items()) != A.number_of_nodes():
        raise ValueError(f"{A.number_of_nodes()} ACs do not match PC sizes {sizes}")
    if not nx.is_connected(A):
        raise ValueError("AC graph is not connected")
    for _ in range(max_attempts):
        rest, left, plan, pc = A.copy(), dict(sizes), {}, 0
        while sum(left.values()) > 1:
            total = sum(ac_pop[a] for a in rest)
            k_left = sum(left.values())
            r_lo, r_hi = (k_left - 1) * lo, (k_left - 1) * hi
            part = None
            for _t in range(trees_per_cut):
                T = random_spanning_tree(rest, rng, district, district_surcharge)
                root = rng.choice(list(rest.nodes))
                pop, cnt, parent = _below(T, root, ac_pop)
                ok = [n for n in pop if parent[n] is not None and left.get(cnt[n], 0) > 0
                      and lo <= pop[n] <= hi and r_lo <= total - pop[n] <= r_hi]
                if ok and district and district_surcharge:
                    def n_dist(c):
                        T2 = T.copy()
                        T2.remove_edge(c, parent[c])
                        return len({district.get(a) for a in nx.node_connected_component(T2, c)})
                    nd = {c: n_dist(c) for c in ok}
                    best = min(nd.values())
                    ok = [c for c in ok if nd[c] == best]
                if ok:
                    c = rng.choice(ok)
                    T.remove_edge(c, parent[c])
                    part = nx.node_connected_component(T, c)
                    left[cnt[c]] -= 1
                    break
            if part is None:
                break
            pc += 1
            plan.update({a: pc for a in part})
            rest.remove_nodes_from(part)
        else:
            last = [k for k, v in left.items() if v == 1]
            total = sum(ac_pop[a] for a in rest)
            if last and rest.number_of_nodes() == last[0] and lo <= total <= hi and nx.is_connected(rest):
                pc += 1
                plan.update({a: pc for a in rest})
                if pc == n_pc:
                    return plan
    raise RuntimeError(f"no legal PC grouping after {max_attempts} attempts")


def check_pcs(A: nx.Graph, ac_pop: dict, plan: dict, pc_quota: float, tolerance: float, sizes: dict) -> list[dict]:
    rows = []
    for p in sorted(set(plan.values())):
        acs = [a for a, v in plan.items() if v == p]
        pp = sum(ac_pop[a] for a in acs)
        dev = (pp - pc_quota) / pc_quota
        rows.append({"pc": p, "acs": len(acs), "population": pp, "deviation": dev,
                     "contiguous": nx.is_connected(A.subgraph(acs)), "legal": abs(dev) <= tolerance + 1e-12})
    got = Counter(r["acs"] for r in rows)
    if dict(got) != {k: v for k, v in sizes.items() if v}:
        raise AssertionError(f"PC sizes {dict(got)} differ from {sizes}")
    return rows
