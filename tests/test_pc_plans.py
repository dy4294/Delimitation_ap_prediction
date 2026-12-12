"""F18 district-level Lok Sabha plans (src/delimitation/pc_plans.py)."""
import pandas as pd
import pytest

from delimitation.pc_plans import district_adjacency, enumerate_plans, plan_balance, summarise


def test_district_adjacency_from_graph_edges():
    nodes = pd.DataFrame({"node_id": ["a", "b", "c"], "district_code": ["X", "Y", "Y"]})
    edges = pd.DataFrame({"node_a": ["a", "b"], "node_b": ["b", "c"]})
    assert district_adjacency(nodes, edges) == {"X": {"Y"}, "Y": {"X"}}


def test_line_of_three_districts():
    acs = {"A": 5, "B": 5, "C": 4}                       # 14 ACs -> 2 Lok Sabha seats, both shared
    adj = {"A": {"B"}, "B": {"A", "C"}, "C": {"B"}}
    fewest, plans, capped = enumerate_plans(acs, adj, extra=False)
    assert fewest == 2 and plans == [(("A", 5, "B", 2), ("B", 3, "C", 4))] and not capped


def test_whole_seats_need_no_sharing_and_isolated_leftover_fails():
    assert enumerate_plans({"A": 7, "B": 14}, {"A": {"B"}, "B": {"A"}})[0] == 0
    assert enumerate_plans({"A": 3, "B": 4}, {})[0] is None      # leftovers that cannot meet a neighbour


def test_summary_counts_balance_and_pairings():
    acs = {"A": 5, "B": 5, "C": 4}
    adj = {"A": {"B"}, "B": {"A", "C"}, "C": {"B"}}
    pop = {"A": 500.0, "B": 500.0, "C": 400.0}             # every AC = 100 people -> perfect balance
    r = summarise(acs, pop, adj, extra=False)
    s = r["summary"].iloc[0]
    assert (s["fewest_shared"], s["plans"], s["plans_within_tight"]) == (2, 1, 1) and s["best_max_dev"] == pytest.approx(0)
    assert r["district_pairs"]["in_every_plan"].all() and len(r["best"]) == 2
    assert plan_balance((("A", 5, "B", 2), ("B", 3, "C", 4)), acs, {"A": 600.0, "B": 500.0, "C": 400.0}) > 0.05
    d = r["district"].set_index("district_code")
    assert d.loc["B", "shared"] == "3:C;2:A" and d.loc["B", "p"] == pytest.approx(1)
