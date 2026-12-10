"""T3.1 tests: random spanning-tree seed plans on SYNTHETIC grid graphs."""
import random

import networkx as nx
import pytest

from delimitation.seed import check_plan, cut_one_seat, seed_district, subtree_populations


def grid(w, h, people=100):
    G = nx.convert_node_labels_to_integers(nx.grid_2d_graph(w, h))
    return G, {n: people for n in G.nodes}


def test_subtree_populations_sum_up():
    T = nx.path_graph(4)
    below, parent = subtree_populations(T, {0: 1, 1: 2, 2: 3, 3: 4}, root=0)
    assert below[0] == 10 and below[2] == 7 and parent[0] is None and parent[3] == 2


def test_cut_one_seat_is_connected_and_in_range():
    G, pop = grid(6, 6)                                         # 3,600 people
    part = cut_one_seat(G, pop, 4, 810, 990, random.Random(1), trees=50)
    assert part and 810 <= sum(pop[n] for n in part) <= 990
    assert nx.is_connected(G.subgraph(part)) and nx.is_connected(G.subgraph(set(G) - part))


@pytest.mark.parametrize("seats,tol", [(1, 0.10), (4, 0.10), (6, 0.05)])
def test_seed_district_legal_and_contiguous(seats, tol):
    G, pop = grid(12, 10)                                       # 12,000 people
    q = 12_000 / seats
    plan = seed_district(G, pop, seats, q, tol, random.Random(7))
    rows = check_plan(G, pop, plan, q, tol)
    assert len(rows) == seats and set(plan) == set(G)
    assert all(r["legal"] and r["contiguous"] for r in rows)
    assert sum(r["population"] for r in rows) == 12_000


def test_seed_is_reproducible():
    G, pop = grid(8, 8)
    a = seed_district(G, pop, 4, 1600, 0.1, random.Random(3))
    b = seed_district(G, pop, 4, 1600, 0.1, random.Random(3))
    assert a == b


def test_impossible_district_fails_clearly():
    G, pop = grid(4, 4)                                         # 1,600 people
    with pytest.raises(ValueError, match="cannot make"):
        seed_district(G, pop, 3, 1000, 0.10, random.Random(1))  # needs 2,700-3,300
    G.remove_edges_from(list(G.edges(0)))
    with pytest.raises(ValueError, match="not connected"):
        seed_district(G, pop, 2, 800, 0.10, random.Random(1))
