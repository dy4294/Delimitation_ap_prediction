"""T3.2 tests: pure-Python ReCom on SYNTHETIC grid graphs."""
import random

import networkx as nx

from delimitation.ensemble import gelman_rubin, plan_stats, recom_chain, run_district
from delimitation.seed import check_plan, seed_district


def grid(w, h, people=100):
    G = nx.convert_node_labels_to_integers(nx.grid_2d_graph(w, h))
    return G, {n: people for n in G.nodes}


def test_recom_keeps_every_map_legal_and_moves():
    G, pop = grid(10, 10)
    q = 10_000 / 4
    rng = random.Random(5)
    start = seed_district(G, pop, 4, q, 0.10, rng)
    seen = []
    for step, plan, info in recom_chain(G, pop, start, q, 0.10, steps=200, thin=20, rng=rng):
        rows = check_plan(G, pop, plan, q, 0.10)
        assert len(rows) == 4 and all(r["legal"] and r["contiguous"] for r in rows)
        seen.append(plan_stats(G, pop, plan, q)["cut_edges"])
    assert step == 200 and info["accepted"] > 100 and len(set(seen)) > 1


def test_recom_is_reproducible():
    G, pop = grid(8, 8)
    runs = []
    for _ in range(2):
        rng = random.Random(9)
        start = seed_district(G, pop, 4, 1600, 0.10, rng)
        runs.append([p for _, p, _ in recom_chain(G, pop, start, 1600, 0.10, 50, 10, rng)])
    assert runs[0] == runs[1]


def test_plan_stats_shares():
    G, pop = grid(2, 1)
    s = plan_stats(G, pop, {0: 1, 1: 2}, 100, {"sc": {0: 50, 1: 10}})
    assert s["cut_edges"] == 1 and s["max_abs_deviation"] == 0 and s["max_sc_share"] == 0.5


def test_run_district_outputs():
    G, pop = grid(8, 8)
    job = {"district": "LGD-1", "nodes": list(G.nodes), "edges": list(G.edges), "pop": pop, "seats": 4,
           "quota": 1600, "tolerance": 0.10, "steps": 100, "thin": 10, "burn_in": 0.2, "keep": 5, "chains": 2,
           "trees_per_step": 10, "seed": 1, "extra": {"sc": {n: n % 7 for n in G.nodes}}}
    r = run_district(job)
    maps = {}
    for d, m, c, step, n, s in r["maps"]:
        maps.setdefault(m, {})[n] = s
    assert len(maps) == 5 and all(len(p) == 64 for p in maps.values())
    assert all(step >= 20 for _, _, _, step, _, _ in r["maps"])           # burn-in dropped
    assert {d["statistic"] for d in r["diagnostics"]} >= {"cut_edges", "max_abs_deviation", "max_sc_share"}
    assert 0 < r["acceptance"] <= 1


def test_gelman_rubin_agreeing_chains_near_one():
    rng = random.Random(1)
    chains = [[rng.gauss(0, 1) for _ in range(500)] for _ in range(4)]
    assert gelman_rubin(chains) < 1.05
    assert gelman_rubin([[0.0] * 50 + [1.0] * 50, [5.0] * 100]) > 1.5
    assert gelman_rubin([[2.0] * 10, [2.0] * 10]) == 1.0                 # constant and identical
    assert gelman_rubin([[2.0] * 10, [3.0] * 10]) == float("inf")        # constant but stuck apart


def test_recom_with_regions_keeps_regions_whole_and_counts_splits():
    import random

    import networkx as nx

    from delimitation.ensemble import plan_stats, recom_chain
    from delimitation.seed import seed_district
    G = nx.grid_2d_graph(12, 12)
    reg = {n: f"M{n[0] // 4}{n[1] // 4}" for n in G}
    pop = {n: 1 for n in G}
    rng = random.Random(2)
    start = seed_district(G, pop, 3, 48, 0.10, rng, region=reg, surcharge=1.0)
    last = None
    for _, plan, _ in recom_chain(G, pop, start, 48, 0.10, 30, 10, rng, region=reg, surcharge=1.0):
        last = plan
        assert plan_stats(G, pop, plan, 48, region=reg)["split_mandals"] == 0
    assert plan_stats(G, pop, {n: (0 if n[1] < 6 else 1) for n in G}, 72, region=reg)["split_mandals"] == 3
    assert last is not None


# F21 town rule (scenario alt_urban) ------------------------------------------------------------
def _toy():
    import networkx as nx
    G = nx.convert_node_labels_to_integers(nx.grid_2d_graph(12, 12))
    pop = {n: 100 + (n * 37) % 50 for n in G}
    region = {n: (n // 24) * 10 + (n % 12) // 4 for n in G}
    town = {n: ("T1" if 26 <= n <= 40 else None) for n in G}
    return G, pop, region, town


def test_town_rule_off_gives_the_same_maps_draw_for_draw():
    import random
    from delimitation.ensemble import recom_chain
    from delimitation.seed import seed_district
    G, pop, region, town = _toy()
    q = sum(pop.values()) / 6
    for sd in range(3):
        r1, r2 = random.Random(sd), random.Random(sd)
        p1 = seed_district(G, pop, 6, q, 0.1, r1, region=region, surcharge=1.0)
        p2 = seed_district(G, pop, 6, q, 0.1, r2, region=region, surcharge=1.0, town=town, town_surcharge=0.0)
        c1 = [p for _, p, _ in recom_chain(G, pop, p1, q, 0.1, 40, 10, r1, region=region, surcharge=1.0)]
        c2 = [p for _, p, _ in recom_chain(G, pop, p2, q, 0.1, 40, 10, r2, region=region, surcharge=1.0,
                                           town=town, town_surcharge=0.0)]
        assert p1 == p2 and c1 == c2 and r1.random() == r2.random()


def test_town_rule_on_keeps_the_town_in_fewer_seats_and_maps_stay_legal():
    import random
    from delimitation.ensemble import recom_chain
    from delimitation.seed import check_plan, seed_district
    G, pop, region, town = _toy()
    q = sum(pop.values()) / 6
    pieces = {False: 0, True: 0}
    for on in (False, True):
        for sd in range(12):
            r = random.Random(sd)
            kw = {"town": town, "town_surcharge": 1.0} if on else {}
            p = seed_district(G, pop, 6, q, 0.1, r, region=region, surcharge=1.0, **kw)
            last = list(recom_chain(G, pop, p, q, 0.1, 60, 60, r, region=region, surcharge=1.0, **kw))[-1][1]
            assert all(x["legal"] and x["contiguous"] for x in check_plan(G, pop, last, q, 0.1))
            pieces[on] += len({last[n] for n in G if town[n]})
    assert pieces[True] < pieces[False]


def test_plan_stats_reports_split_towns_only_with_the_town_rule():
    from delimitation.ensemble import plan_stats
    G, pop, region, town = _toy()
    plan = {n: 1 if n < 33 else 2 for n in G}
    assert "split_towns" not in plan_stats(G, pop, plan, 7000, region=region)
    assert plan_stats(G, pop, plan, 7000, region=region, town=town)["split_towns"] == 1
