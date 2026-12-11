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


def _weighted_tree(G: nx.Graph, rng: random.Random, district: dict | None, d_sur: float,
                   old: dict | None, o_sur: float) -> nx.Graph:
    """Random spanning tree; a link across a district line costs d_sur extra, across a 2008 Lok Sabha seat o_sur."""
    H = nx.Graph()
    H.add_nodes_from(G.nodes)
    H.add_weighted_edges_from(
        (u, v, rng.random() + (d_sur if district and district.get(u) != district.get(v) else 0.0)
         + (o_sur if old and old.get(u) != old.get(v) else 0.0)) for u, v in G.edges)
    return nx.minimum_spanning_tree(H)


def group_pcs(A: nx.Graph, ac_pop: dict, sizes: dict, pc_quota: float, tolerance: float, rng: random.Random,
              max_attempts: int = 300, trees_per_cut: int = 50, district: dict | None = None,
              district_surcharge: float = 0.0, old_pc: dict | None = None, old_pc_surcharge: float = 0.0) -> dict:
    """Return {AC: PC number 1..n}. sizes = F6 composition, e.g. {7: 35, 6: 3}.
    district (AC -> district) with district_surcharge > 0 follows the 2008 practice of keeping a PC inside one district
    where practicable: spanning trees link a district's ACs first (links across a district line cost the surcharge),
    and among the legal cuts, those whose PC lies in the fewest districts are taken.
    old_pc (AC -> the 2008 Lok Sabha seat holding most of its people) with old_pc_surcharge > 0 adds continuity: links
    across a 2008 Lok Sabha line cost extra, and ties are broken by the fewest 2008 seats mixed. Because no 2008 AP
    Lok Sabha seat crossed the Krishna, this also keeps new seats from joining the two banks without a reason.
    With either preference on, legal cuts are collected from all trees_per_cut trees before the best is taken."""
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
            prefer = bool((district and district_surcharge) or (old_pc and old_pc_surcharge))
            cands = []                                    # (score, tiebreak, part, size)
            for _t in range(trees_per_cut):
                if prefer:
                    T = _weighted_tree(rest, rng, district, district_surcharge, old_pc, old_pc_surcharge)
                else:
                    T = random_spanning_tree(rest, rng)
                root = rng.choice(list(rest.nodes))
                pop, cnt, parent = _below(T, root, ac_pop)
                ok = [n for n in pop if parent[n] is not None and left.get(cnt[n], 0) > 0
                      and lo <= pop[n] <= hi and r_lo <= total - pop[n] <= r_hi]
                if not ok:
                    continue
                if not prefer:
                    c = rng.choice(ok)
                    T.remove_edge(c, parent[c])
                    cands = [((0, 0), 0, nx.node_connected_component(T, c), cnt[c])]
                    break
                kids: dict = {}
                for n_, p_ in parent.items():
                    if p_ is not None:
                        kids.setdefault(p_, []).append(n_)
                for c in ok:
                    comp, stack = set(), [c]              # the branch below c = the piece cut off
                    while stack:
                        x = stack.pop()
                        comp.add(x)
                        stack.extend(kids.get(x, ()))
                    nd = len({district.get(a) for a in comp}) if district and district_surcharge else 0
                    no = len({old_pc.get(a) for a in comp}) if old_pc and old_pc_surcharge else 0
                    cands.append(((nd, no), rng.random(), comp, cnt[c]))
            if cands:
                best = min(cands, key=lambda x: (x[0], x[1]))
                part = best[2]
                left[best[3]] -= 1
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
