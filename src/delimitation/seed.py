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


def random_spanning_tree(G: nx.Graph, rng: random.Random) -> nx.Graph:
    """Minimum spanning tree with random edge weights (fast; what GerryChain uses)."""
    H = nx.Graph()
    H.add_nodes_from(G.nodes)
    H.add_weighted_edges_from((u, v, rng.random()) for u, v in G.edges)
    return nx.minimum_spanning_tree(H)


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
                 trees: int) -> set | None:
    """Find a connected set holding lo..hi people whose complement can be split into seats_left - 1 seats."""
    total = sum(pop[n] for n in G.nodes)
    r_lo, r_hi = (seats_left - 1) * lo, (seats_left - 1) * hi
    for _ in range(trees):
        T = random_spanning_tree(G, rng)
        root = rng.choice(list(G.nodes))
        below, parent = subtree_populations(T, pop, root)
        ok = [n for n in below if parent[n] is not None and lo <= below[n] <= hi and r_lo <= total - below[n] <= r_hi]
        if ok:
            cut = rng.choice(ok)
            T.remove_edge(cut, parent[cut])
            return set(nx.node_connected_component(T, cut))
    return None


def seed_district(G: nx.Graph, pop: dict, seats: int, quota: float, tolerance: float, rng: random.Random,
                  max_attempts: int = 300, trees_per_cut: int = 20) -> dict:
    """Return {node: seat number 1..seats}. Raises if no legal plan is found."""
    lo, hi = quota * (1 - tolerance), quota * (1 + tolerance)
    total = sum(pop[n] for n in G.nodes)
    if not seats * lo <= total <= seats * hi:
        raise ValueError(f"{total:,.0f} people cannot make {seats} seats of {lo:,.0f}-{hi:,.0f}")
    if not nx.is_connected(G):
        raise ValueError("district graph is not connected")
    for _ in range(max_attempts):
        rest, plan, failed = G.copy(), {}, False
        for s in range(1, seats):
            part = cut_one_seat(rest, pop, seats - s + 1, lo, hi, rng, trees_per_cut)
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
