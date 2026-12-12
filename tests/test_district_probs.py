"""F17 district probabilities: Lok Sabha groupings per district (src/delimitation/district_probs.py)."""
import pandas as pd
import pytest

from delimitation.district_probs import district_patterns, pc_pieces


def _maps():
    # 2 maps, districts A (3 ACs) and B (3 ACs), Lok Sabha seats of 2 ACs
    rows = []
    # map 0: PC1 = A1 A2 (whole in A), PC2 = A3 B1 (shared), PC3 = B2 B3 (whole in B)
    for ac, d, pc in [("A-1", "A", 1), ("A-2", "A", 1), ("A-3", "A", 2), ("B-1", "B", 2), ("B-2", "B", 3), ("B-3", "B", 3)]:
        rows.append({"map_no": 0, "ac_id": ac, "district_code": d, "pc_no": pc})
    # map 1: same grouping
    for ac, d, pc in [("A-1", "A", 1), ("A-2", "A", 1), ("A-3", "A", 2), ("B-1", "B", 2), ("B-2", "B", 3), ("B-3", "B", 3)]:
        rows.append({"map_no": 1, "ac_id": ac, "district_code": d, "pc_no": pc})
    return pd.DataFrame(rows)


def test_pc_pieces_counts_acs_per_district():
    p = pc_pieces(_maps())
    r = p[(p.map_no == 0) & (p.pc_no == 2)].set_index("district_code")
    assert r.loc["A", "acs_here"] == 1 and r.loc["A", "acs_total"] == 2


def test_patterns_partners_and_counts():
    out = district_patterns(_maps(), {"A": "Alpha", "B": "Beta"})
    pa = out["patterns"][out["patterns"].district_code == "A"].iloc[0]
    assert pa["p"] == pytest.approx(1.0) and pa["whole"] == 1 and pa["shared"] == 1
    assert pa["label"] == "1 whole · 1 shared (1 Assembly seats here)"
    q = out["partners"].set_index(["district_code", "partner_code"])
    assert q.loc[("A", "B"), "p"] == pytest.approx(1.0) and q.loc[("A", "B"), "acs_here_mean"] == 1
    c = out["counts"].set_index(["district_code", "kind", "k"])["p"]
    assert c[("A", "whole", 1)] == pytest.approx(1.0) and c[("A", "touching", 2)] == pytest.approx(1.0)


def test_patterns_probabilities_sum_to_one_with_other_row():
    rows = []
    for m in range(5):        # 5 different shapes: A's m+1 ACs split over seats of different sizes
        for i in range(m + 2):
            rows.append({"map_no": m, "ac_id": f"A-{i}", "district_code": "A", "pc_no": 2 if i <= m else 1})
        rows.append({"map_no": m, "ac_id": "B-1", "district_code": "B", "pc_no": 2})
    out = district_patterns(pd.DataFrame(rows), top=3)
    pa = out["patterns"][out["patterns"].district_code == "A"]
    assert pa["p"].sum() == pytest.approx(1.0) and (pa["option"] == 99).sum() == 1
