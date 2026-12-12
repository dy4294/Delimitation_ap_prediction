"""T3.3 tests: grouping ACs into PCs on SYNTHETIC graphs."""
import random

import networkx as nx
import pytest

from delimitation.allocation import pc_composition
from delimitation.pc import ac_graph, check_pcs, group_pcs


def test_ac_graph_from_blocks():
    G = nx.path_graph(6)                                     # blocks 0-5 in a line
    plan = {0: "a", 1: "a", 2: "b", 3: "b", 4: "c", 5: "c"}
    A, ac_pop = ac_graph(G, plan, {n: 10 for n in G})
    assert set(A.edges) == {("a", "b"), ("b", "c")} and ac_pop == {"a": 20, "b": 20, "c": 20}


@pytest.mark.parametrize("n_ac,n_pc", [(26, 4), (33, 5), (45, 7)])   # equal ACs: 6- and 7-AC PCs both legal
def test_group_pcs_sizes_legal_contiguous(n_ac, n_pc):
    A = nx.convert_node_labels_to_integers(nx.grid_2d_graph(n_ac // 5 + 1, 5)).subgraph(range(n_ac)).copy()
    pop = {a: 100 for a in A}
    sizes = pc_composition(n_ac, n_pc)
    q = 100 * n_ac / n_pc
    plan = group_pcs(A, pop, sizes, q, 0.10, random.Random(3))
    rows = check_pcs(A, pop, plan, q, 0.10, sizes)
    assert len(rows) == n_pc and set(plan) == set(A)
    assert all(r["legal"] and r["contiguous"] for r in rows)


def test_group_pcs_rejects_wrong_sizes_and_disconnected():
    A = nx.path_graph(10)
    with pytest.raises(ValueError, match="do not match"):
        group_pcs(A, {a: 1 for a in A}, {7: 1, 6: 1}, 5, 0.1, random.Random(1))
    A.remove_edge(4, 5)
    with pytest.raises(ValueError, match="not connected"):
        group_pcs(A, {a: 1 for a in A}, {5: 2}, 5, 0.1, random.Random(1))


def test_equal_acs_cannot_make_legal_six_ac_pcs_when_average_is_near_seven():
    """263 / 38 = 6.92: with EQUAL ACs a 6-AC PC is 13% short, so only bigger-than-average ACs can form one."""
    A = nx.convert_node_labels_to_integers(nx.grid_2d_graph(6, 5)).subgraph(range(27)).copy()
    with pytest.raises(RuntimeError, match="no legal PC grouping"):
        group_pcs(A, {a: 100 for a in A}, pc_composition(27, 4), 675, 0.10, random.Random(1), max_attempts=5)


def test_group_pcs_keeps_pcs_inside_districts_when_asked():
    # a 4 x 7 grid of equal ACs; each row of 7 is one district -> 4 PCs of 7, one district each, are possible
    A = nx.convert_node_labels_to_integers(nx.grid_2d_graph(4, 7), label_attribute="rc")
    district = {a: A.nodes[a]["rc"][0] for a in A}
    pop = {a: 100 for a in A}
    sizes, q = {7: 4}, 700
    one = []
    for seed in range(5):
        plan = group_pcs(A, pop, sizes, q, 0.10, random.Random(seed), district=district, district_surcharge=1.0)
        assert all(r["legal"] and r["contiguous"] for r in check_pcs(A, pop, plan, q, 0.10, sizes))
        one.append(sum(len({district[a] for a in A if plan[a] == p}) == 1 for p in set(plan.values())))
    assert sum(one) >= 15                                   # mostly whole-district PCs (4 of 4 is ideal)


def test_group_pcs_keeps_2008_cores_when_asked():
    # 2 x 14 grid; old (2008) seats are the left and right halves of each row; districts are rows
    A = nx.convert_node_labels_to_integers(nx.grid_2d_graph(2, 14), label_attribute="rc")
    district = {a: A.nodes[a]["rc"][0] for a in A}
    old = {a: (A.nodes[a]["rc"][0], A.nodes[a]["rc"][1] // 7) for a in A}
    pop = {a: 100 for a in A}
    plan = group_pcs(A, pop, {7: 4}, 700, 0.10, random.Random(1), district=district, district_surcharge=1.0,
                     old_pc=old, old_pc_surcharge=1.0)
    groups = {}
    for a, p in plan.items():
        groups.setdefault(p, set()).add(old[a])
    assert all(len(g) == 1 for g in groups.values())          # every new seat = one old seat


def test_pc_group_map_worker_numbers_north_to_south():
    """stage_pc_grouping's parallel worker: legal PCs, numbered from the north (higher y) down."""
    pytest.importorskip("duckdb")                       # pipeline module imports the DuckDB store
    from delimitation.pipeline import pc_group_map
    A = nx.convert_node_labels_to_integers(nx.grid_2d_graph(7, 2))          # 14 ACs, rows 0..6
    job = {"map_no": 0, "nodes": list(A.nodes), "edges": list(A.edges), "ac_pop": {a: 100 for a in A},
           "sizes": {7: 2}, "pc_quota": 700, "tol": 0.10, "seed": 1, "max_attempts": 300, "trees_per_cut": 20,
           "district": {a: "D" for a in A}, "d_sur": 0.0, "old_pc": None, "o_sur": 0.0,
           "cen": {a: [80.0 * 100, (19.0 - a // 2 * 0.5) * 100, 100.0] for a in A}}   # AC 0 is furthest north
    r = pc_group_map(job)
    assert sorted(set(r["pcs"].values())) == [1, 2] and all(c["legal"] and c["contiguous"] for c in r["checks"])
    assert r["pcs"][0] == 1 and r["pcs"][13] == 2
