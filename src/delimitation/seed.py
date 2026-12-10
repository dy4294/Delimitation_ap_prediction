"""Task T3.1: a starting legal map for one district (the ensemble's seed).

Plain words: draw a random tree that links every building block of the district (each block to a neighbour).
Cutting one branch of a tree leaves two connected pieces, so if a branch holds a seat's worth of people
(within the tolerance) and what is left can still be shared into the remaining seats, cut it off as a seat.
Repeat until the district has its number of seats. This is the same recursive spanning-tree method GerryChain
uses to start its chains; every seat is contiguous by construction.

Population, never electors (golden rule 2). Seat limits come from the STATE quota: q x (1 - tol) .. q x (1 + tol).
"""
from __future__ import annotations

import random

import networkx as nx


def random_spanning_tree(G: nx.Graph, rng: random.Random, region: dict | None = None,
                         surcharge: float = 0.0) -> nx.Graph:
    """Minimum spanning tree with random edge weights (fast; what GerryChain uses).

    Region-aware (mandal integrity): a link between blocks of different regions (2011 mandals) gets `surcharge`
    added to its random weight, so the tree links each mandal internally first and crosses mandal lines as
    rarely as possible. Cutting such a tree mostly cuts along mandal lines. surcharge 0 = plain random tree
    (GerryChain's `region_surcharge`)."""
    H = nx.Graph()
    H.add_nodes_from(G.nodes)
    if region and surcharge:
        H.add_weighted_edges_from((u, v, rng.random() + (surcharge if region.get(u) != region.get(v) else 0.0))
                                  for u, v in G.edges)
    else:
        H.add_weighted_edges_from((u, v, rng.random()) for u, v in G.edges)
    return nx.minimum_spanning_tree(H)


def prefer_region_cuts(ok: list, parent: dict, region: dict | None, surcharge: float) -> list:
    """Mandal integrity, step 2: of the balanced cut points, keep those on a mandal line (the cut tree edge joins
    blocks of different mandals) if there are any; otherwise all of them (a mandal is split only when the
    population limits leave no other choice)."""
    if not (region and surcharge) or not ok:
        return ok
    on_line = [n for n in ok if region.get(n) != region.get(parent[n])]
    return on_line or ok          # callers test `result is not ok` to know a mandal-line cut was found


def subtree_populations(T: nx.Graph, pop: dict, root) -> tuple[dict, dict]:
    """Population below each node when the tree hangs from `root`; and each node's parent."""
    parent, order, stack = {root: None}, [], [root]
    while stack:
        n = stack.pop()
        order.append(n)
        for m in T.neighbors(n):
            if m not in parent:
                parent[m] = n
                stack.append(m)
    below = {n: pop[n] for n in order}
    for n in reversed(order):
        if parent[n] is not None:
            below[parent[n]] += below[n]
    return below, parent


def cut_one_seat(G: nx.Graph, pop: dict, seats_left: int, lo: float, hi: float, rng: random.Random,
                 trees: int, region: dict | None = None, surcharge: float = 0.0) -> set | None:
    """Find a connected set holding lo..hi people whose complement can be split into seats_left - 1 seats."""
    total = sum(pop[n] for n in G.nodes)
    r_lo, r_hi = (seats_left - 1) * lo, (seats_left - 1) * hi
    fallback = None
    for _ in range(trees):
        T = random_spanning_tree(G, rng, region, surcharge)
        root = rng.choice(list(G.nodes))
        below, parent = subtree_populations(T, pop, root)
        ok = [n for n in below if parent[n] is not None and lo <= below[n] <= hi and r_lo <= total - below[n] <= r_hi]
        best = prefer_region_cuts(ok, parent, region, surcharge)
        if best and (best is not ok or not (region and surcharge)):   # a cut on a mandal line (or rule off)
            return _cut(T, parent, rng.choice(best))
        if ok and fallback is None:
            fallback = (T, parent, rng.choice(ok))
    return _cut(*fallback) if fallback else None     # split a mandal only if no tree offered a mandal-line cut


def _cut(T: nx.Graph, parent: dict, node) -> set:
    T.remove_edge(node, parent[node])
    return set(nx.node_connected_component(T, node))


def seed_district(G: nx.Graph, pop: dict, seats: int, quota: float, tolerance: float, rng: random.Random,
                  max_attempts: int = 300, trees_per_cut: int = 20, region: dict | None = None,
                  surcharge: float = 0.0) -> dict:
    """Return {node: seat number 1..seats}. Raises if no legal plan is found."""
    lo, hi = quota * (1 - tolerance), quota * (1 + tolerance)
    total = sum(pop[n] for n in G.nodes)
    if not seats * lo <= total <= seats * hi:
        raise ValueError(f"{total:,.0f} people cannot make {seats} seats of {lo:,.0f}-{hi:,.0f}")
    if not nx.is_connected(G):
        raise ValueError("district graph is not connected")
    for attempt in range(max_attempts):
        # mandal preference for the first half of the attempts; if those all fail, drop it so a legal seed is
        # still found (ReCom then moves towards whole mandals on its own)
        reg = region if attempt < max_attempts // 2 else None
        rest, plan, failed = G.copy(), {}, False
        for s in range(1, seats):
            part = cut_one_seat(rest, pop, seats - s + 1, lo, hi, rng, trees_per_cut, reg, surcharge)
            if part is None:
                failed = True
                break
            plan.update({n: s for n in part})
            rest.remove_nodes_from(part)
        if not failed:
            plan.update({n: seats for n in rest.nodes})
            return plan
    raise RuntimeError(f"no legal seed plan after {max_attempts} attempts")


def check_plan(G: nx.Graph, pop: dict, plan: dict, quota: float, tolerance: float) -> list[dict]:
    """One row per seat: population, deviation from the state quota, contiguity, legal?"""
    rows = []
    for s in sorted(set(plan.values())):
        nodes = [n for n, v in plan.items() if v == s]
        p = sum(pop[n] for n in nodes)
        dev = (p - quota) / quota
        rows.append({"seat": s, "population": p, "deviation": dev, "nodes": len(nodes),
                     "contiguous": nx.is_connected(G.subgraph(nodes)), "legal": abs(dev) <= tolerance + 1e-12})
    return rows
