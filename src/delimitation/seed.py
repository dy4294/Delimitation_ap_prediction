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
                         surcharge: float = 0.0, town: dict | None = None, town_surcharge: float = 0.0) -> nx.Graph:
    """Minimum spanning tree with random edge weights (fast; what GerryChain uses).

    Region-aware (mandal integrity): a link between blocks of different regions (2011 mandals) gets `surcharge`
    added to its random weight, so the tree links each mandal internally first and crosses mandal lines as
    rarely as possible. Cutting such a tree mostly cuts along mandal lines. surcharge 0 = plain random tree
    (GerryChain's `region_surcharge`).

    Town-aware (option, scenario alt_urban): a link between blocks of different Census 2011 towns (town-village,
    city ward-outside, town-town) also gets `town_surcharge`; rural-rural links get none. Off (town None or
    surcharge 0) = exactly the trees above: one random number per edge, in the same order."""
    H = nx.Graph()
    H.add_nodes_from(G.nodes)
    if town and town_surcharge:
        reg_on = bool(region and surcharge)

        def w(u, v):
            x = rng.random()                                    # one draw per edge, same order as without towns
            if reg_on and region.get(u) != region.get(v):
                x = x + surcharge
            if town.get(u) != town.get(v):
                x = x + town_surcharge
            return x
        H.add_weighted_edges_from((u, v, w(u, v)) for u, v in G.edges)
    elif region and surcharge:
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


def cut_cost(n, parent: dict, region: dict | None = None, surcharge: float = 0.0, town: dict | None = None,
             town_surcharge: float = 0.0) -> float:
    """What cutting the tree edge n-parent costs: `surcharge` if it splits a mandal (both ends in the same mandal),
    plus `town_surcharge` if it splits a town (both ends in the same town)."""
    p, c = parent[n], 0.0
    if region and surcharge and region.get(n) == region.get(p):
        c += surcharge
    if town and town_surcharge and town.get(n) is not None and town.get(n) == town.get(p):
        c += town_surcharge
    return c


def prefer_cuts(ok: list, parent: dict, region: dict | None = None, surcharge: float = 0.0,
                town: dict | None = None, town_surcharge: float = 0.0) -> tuple[list, float]:
    """(cheapest balanced cut points, their cost). Without the town rule this is prefer_region_cuts: cost 0 = on a
    mandal line; if none, every cut point (the same list object) at the mandal cost."""
    town_on = bool(town and town_surcharge)
    if not ok or not ((region and surcharge) or town_on):
        return ok, 0.0
    costs = [cut_cost(n, parent, region, surcharge, town, town_surcharge) for n in ok]
    m = min(costs)
    if m > 0 and not town_on:
        return ok, m
    return [n for n, c in zip(ok, costs) if c == m], m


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
                 trees: int, region: dict | None = None, surcharge: float = 0.0, town: dict | None = None,
                 town_surcharge: float = 0.0) -> set | None:
    """Find a connected set holding lo..hi people whose complement can be split into seats_left - 1 seats.
    A cut that splits no mandal (and no town, if the town rule is on) is taken at once; otherwise the cheapest
    cut seen over the trees (the first one on ties: without towns every fallback costs the same)."""
    total = sum(pop[n] for n in G.nodes)
    r_lo, r_hi = (seats_left - 1) * lo, (seats_left - 1) * hi
    fallback, fb_cost = None, None
    for _ in range(trees):
        T = random_spanning_tree(G, rng, region, surcharge, town, town_surcharge)
        root = rng.choice(list(G.nodes))
        below, parent = subtree_populations(T, pop, root)
        ok = [n for n in below if parent[n] is not None and lo <= below[n] <= hi and r_lo <= total - below[n] <= r_hi]
        best, cost = prefer_cuts(ok, parent, region, surcharge, town, town_surcharge)
        if best and cost == 0:
            return _cut(T, parent, rng.choice(best))
        if best and (fallback is None or cost < fb_cost):
            fallback, fb_cost = (T, parent, rng.choice(best)), cost
    return _cut(*fallback) if fallback else None     # split a mandal / town only if no tree avoided it


def _cut(T: nx.Graph, parent: dict, node) -> set:
    T.remove_edge(node, parent[node])
    return set(nx.node_connected_component(T, node))


def seed_district(G: nx.Graph, pop: dict, seats: int, quota: float, tolerance: float, rng: random.Random,
                  max_attempts: int = 300, trees_per_cut: int = 20, region: dict | None = None,
                  surcharge: float = 0.0, town: dict | None = None, town_surcharge: float = 0.0) -> dict:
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
        twn = town if attempt < max_attempts // 2 else None    # the town rule is dropped with the mandal rule
        rest, plan, failed = G.copy(), {}, False
        for s in range(1, seats):
            part = cut_one_seat(rest, pop, seats - s + 1, lo, hi, rng, trees_per_cut, reg, surcharge, twn,
                                town_surcharge)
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
