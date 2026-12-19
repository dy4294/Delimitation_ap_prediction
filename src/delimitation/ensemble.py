"""Map simulator (ensemble): ReCom, in plain Python (`recom_chain`), plus the optional GerryChain wrapper.

`recom_chain` (T3.2) needs only networkx and reuses the spanning-tree tools of T3.1 (`seed.py`); it follows
GerryChain's ReCom proposal (pick a random cut edge, merge its two seats, draw a random spanning tree, cut a
balanced edge). `run_recom_district` (GerryChain) is kept for cross-checks on a machine where gerrychain is
installed.

Plain words: start from a legal map, repeatedly merge two neighbouring seats and
re-split them randomly but legally, and save thousands of the resulting maps.

Run ONE district at a time (seats never cross district lines), then group ACs into PCs.
Requires: pip install -r requirements-geo.txt
"""
from __future__ import annotations

from functools import partial
from typing import Iterator

import networkx as nx
import pandas as pd


def run_recom_district(
    graph,                      # gerrychain.Graph of villages/wards in ONE district
    seed_assignment: dict,      # node -> starting seat id (must already be legal)
    pop_col: str = "population",
    tolerance: float = 0.10,
    steps: int = 50_000,
    thin: int = 50,
    seed: int = 42,
) -> Iterator[dict]:
    """Yield node->seat assignments for every `thin`-th step of a ReCom chain."""
    import random

    from gerrychain import MarkovChain, Partition, updaters
    from gerrychain.accept import always_accept
    from gerrychain.constraints import contiguous, within_percent_of_ideal_population
    from gerrychain.proposals import recom

    random.seed(seed)
    initial = Partition(graph, assignment=seed_assignment,
                        updaters={"population": updaters.Tally(pop_col, alias="population")})
    ideal = sum(initial["population"].values()) / len(initial)
    proposal = partial(recom, pop_col=pop_col, pop_target=ideal, epsilon=tolerance, node_repeats=2)
    chain = MarkovChain(
        proposal=proposal,
        constraints=[contiguous, within_percent_of_ideal_population(initial, tolerance)],
        accept=always_accept,
        initial_state=initial,
        total_steps=steps,
    )
    for i, part in enumerate(chain):
        if i % thin == 0:
            yield dict(part.assignment)


def recom_chain(G, pop: dict, plan: dict, quota: float, tolerance: float, steps: int, thin: int, rng,
                trees_per_step: int = 10, stats=None, region: dict | None = None, surcharge: float = 0.0,
                mandal_cut_search: str = "all_trees", town: dict | None = None, town_surcharge: float = 0.0):
    """ReCom Markov chain on one district. Yields (step, plan copy, info) every `thin` steps (step 0 included).

    Each step: pick a random edge whose ends are in different seats; merge those two seats; draw random spanning
    trees of the merged area until one has an edge whose removal leaves two pieces each within the population
    limits (state quota +/- tolerance); re-label. If no such tree is found, the chain stays put (the step counts).
    Seats stay contiguous and legal at every step. `region` / `surcharge`: mandal-aware trees (see
    seed.random_spanning_tree), so re-splits prefer mandal lines. mandal_cut_search 'all_trees' tries every tree of
    the step for a cut on a mandal line before splitting a mandal (stricter, slower); 'first_tree' takes the first
    tree with any legal cut, preferring mandal-line cuts within it. `town` / `town_surcharge` (scenario alt_urban):
    towns are kept whole the same way; off = the chain above, draw for draw.
    """
    from .seed import prefer_cuts, random_spanning_tree, subtree_populations

    lo, hi = quota * (1 - tolerance), quota * (1 + tolerance)
    plan = dict(plan)
    edges = list(G.edges)
    accepted = 0
    for step in range(steps + 1):
        if step % thin == 0:
            yield step, dict(plan), {"accepted": accepted}
        if step == steps:
            break
        cut = [(u, v) for u, v in edges if plan[u] != plan[v]]
        if not cut:
            continue
        u, v = cut[rng.randrange(len(cut))]
        a, b = plan[u], plan[v]
        merged = [n for n, s in plan.items() if s in (a, b)]
        H = G.subgraph(merged)
        chosen = fallback = None
        fb_cost = None
        for _ in range(trees_per_step):
            T = random_spanning_tree(H, rng, region, surcharge, town, town_surcharge)
            root = merged[rng.randrange(len(merged))]
            below, parent = subtree_populations(T, pop, root)
            total = below[root]
            ok = [n for n in below if parent[n] is not None and lo <= below[n] <= hi and lo <= total - below[n] <= hi]
            best, cost = prefer_cuts(ok, parent, region, surcharge, town, town_surcharge)
            if best and cost == 0:                                # splits no mandal (nor town): take it
                chosen = (T, parent, best[rng.randrange(len(best))])
                break
            if best and (fallback is None or cost < fb_cost):     # remember the cheapest legal cut
                fallback, fb_cost = (T, parent, best[rng.randrange(len(best))]), cost
                if mandal_cut_search == "first_tree":
                    break
        chosen = chosen or fallback                               # split a mandal only if no tree avoided it
        if chosen:
            T, parent, c = chosen
            T.remove_edge(c, parent[c])
            side = nx.node_connected_component(T, c)
            for n in merged:
                plan[n] = a if n in side else b
            accepted += 1


def plan_stats(G, pop: dict, plan: dict, quota: float, extra: dict | None = None, region: dict | None = None,
               town: dict | None = None) -> dict:
    """Summary numbers of one plan (for diagnostics, T3.4): cut edges, population spread, optional sorted shares,
    and (with `region`) how many regions (mandals) are split over more than one seat."""
    seats = sorted(set(plan.values()))
    p = {s: 0 for s in seats}
    for n, s in plan.items():
        p[s] += pop[n]
    out = {"cut_edges": sum(1 for u, v in G.edges if plan[u] != plan[v]),
           "max_abs_deviation": max(abs(x - quota) / quota for x in p.values())}
    if region:
        seats_of: dict = {}
        for n, s in plan.items():
            if pop.get(n, 0) > 0:
                seats_of.setdefault(region.get(n), set()).add(s)
        out["split_mandals"] = sum(1 for v in seats_of.values() if len(v) > 1)
    if town:                                             # only with the town rule: base columns stay as they were
        seats_t: dict = {}
        for n, s in plan.items():
            if town.get(n) is not None and pop.get(n, 0) > 0:
                seats_t.setdefault(town[n], set()).add(s)
        out["split_towns"] = sum(1 for v in seats_t.values() if len(v) > 1)
    for name, vals in (extra or {}).items():          # e.g. SC population per node -> highest seat SC share
        share = {s: 0 for s in seats}
        for n, s in plan.items():
            share[s] += vals.get(n, 0)
        out[f"max_{name}_share"] = max(share[s] / p[s] for s in seats if p[s] > 0)
    return out


def gelman_rubin(chains: list[list[float]]) -> float:
    """R-hat for one summary statistic across chains. < 1.05 = chains agree (explored enough)."""
    import numpy as np

    x = np.asarray(chains, dtype=float)       # (m chains, n draws)
    m, n = x.shape
    chain_means = x.mean(axis=1)
    b = n * chain_means.var(ddof=1)
    w = x.var(axis=1, ddof=1).mean()
    if w == 0:                                 # every chain constant: agree only if they sit at the same value
        return 1.0 if b == 0 else float("inf")
    var_hat = (n - 1) / n * w + b / n
    return float(np.sqrt(var_hat / w))


# ---------------------------------------------------------------- T3.2 district runner (picklable for multiprocessing)
def run_district(job: dict) -> dict:
    """Run `chains` ReCom chains for one district. job: district, nodes, edges, pop, extra (name -> {node: value}),
    seats, quota, tolerance, steps, thin, burn_in, keep, trees_per_step, seed, seed_plan."""
    import random
    import time

    from .seed import check_plan, seed_district

    t0 = time.time()
    G = nx.Graph()
    G.add_nodes_from(job["nodes"])
    G.add_edges_from(job["edges"])
    pop, q, tol = job["pop"], job["quota"], job["tolerance"]
    burn = int(job["steps"] * job["burn_in"])
    kept, stats, accept = [], [], []
    for c in range(job["chains"]):
        rng = random.Random(job["seed"] + 1000 * c + int(str(job["district"]).replace("LGD-", "")))
        region, surcharge = job.get("region"), float(job.get("surcharge", 0.0))
        town, tsur = job.get("town"), float(job.get("town_surcharge", 0.0))
        start = seed_district(G, pop, job["seats"], q, tol, rng, **job.get("seed_plan", {}), region=region,
                              surcharge=surcharge, town=town, town_surcharge=tsur)
        last = None
        for step, plan, info in recom_chain(G, pop, start, q, tol, job["steps"], job["thin"], rng,
                                            job["trees_per_step"], region=region, surcharge=surcharge,
                                            mandal_cut_search=job.get("mandal_cut_search", "all_trees"),
                                            town=town, town_surcharge=tsur):
            if step >= burn:
                stats.append({"district_code": job["district"], "chain": c, "step": step,
                              **plan_stats(G, pop, plan, q, job.get("extra"), region, town if tsur else None)})
                kept.append((c, step, plan))
            last = info
        accept.append(last["accepted"] / max(job["steps"], 1))
    # keep evenly spaced maps across all chains
    keep = min(job["keep"], len(kept))
    idx = [round(i * (len(kept) - 1) / max(keep - 1, 1)) for i in range(keep)] if keep else []
    maps = []
    for m, i in enumerate(idx):
        c, step, plan = kept[i]
        for n_, s_ in plan.items():
            maps.append((job["district"], m, c, step, n_, s_))
        if m == 0:
            for r in check_plan(G, pop, plan, q, tol):
                if not (r["legal"] and r["contiguous"]):
                    raise AssertionError(f"District {job['district']}: kept map not legal {r}")
    diag = []
    st = pd.DataFrame(stats)
    for col in [c for c in st.columns if c not in ("district_code", "chain", "step")]:
        chains = [g[col].tolist() for _, g in st.groupby("chain")]
        n_min = min(len(x) for x in chains)
        rhat = gelman_rubin([x[:n_min] for x in chains]) if len(chains) > 1 and n_min > 1 else float("nan")
        diag.append({"district_code": job["district"], "statistic": col, "rhat": rhat})
    return {"district": job["district"], "chain_id": job.get("chain_id", 0), "maps": maps, "stats": stats, "diagnostics": diag,
            "acceptance": sum(accept) / len(accept), "seconds": time.time() - t0, "nodes": len(G),
            "steps_per_second": job["chains"] * job["steps"] / max(time.time() - t0, 1e-9)}
