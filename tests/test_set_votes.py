"""Past results on every district set (src/delimitation/set_votes.py)."""
import pandas as pd

from delimitation.set_votes import rank_sets, seat_votes, seat_winners
from delimitation.urban_sets import piece_table

# district D1 with 2 seats; mandal 00001 = nodes A (60 adults), B (40); mandal 00002 = node C (100)
NODES = pd.DataFrame({"node_id": ["A", "B", "C"], "mandal_2011_code": ["00001", "00001", "00002"],
                      "population_18plus_2011_est": [60, 40, 100], "total_population": [100, 60, 150],
                      "district_code": [1, 1, 1]})
VOTES = pd.DataFrame([
    # mandal 00001: YSRCP strong; mandal 00002: TDP strong, JSP big in 2024 (alliance year)
    {"year": 2014, "election": "Assembly", "mandal_code": "00001", "YSRCP": 600, "TDP": 400, "JSP": 0, "BJP": 0},
    {"year": 2014, "election": "Assembly", "mandal_code": "00002", "YSRCP": 450, "TDP": 550, "JSP": 0, "BJP": 0},
    {"year": 2019, "election": "Assembly", "mandal_code": "00001", "YSRCP": 700, "TDP": 300, "JSP": 0, "BJP": 0},
    {"year": 2019, "election": "Assembly", "mandal_code": "00002", "YSRCP": 520, "TDP": 400, "JSP": 80, "BJP": 0},
    {"year": 2024, "election": "Assembly", "mandal_code": "00001", "YSRCP": 450, "TDP": 0, "JSP": 550, "BJP": 0},
    {"year": 2024, "election": "Assembly", "mandal_code": "00002", "YSRCP": 300, "TDP": 700, "JSP": 0, "BJP": 0},
    {"year": 2019, "election": "Lok Sabha", "mandal_code": "00001", "YSRCP": 1, "TDP": 999, "JSP": 0, "BJP": 0},
])
ALLY = [2014, 2024]


def _assign(maps):
    return pd.DataFrame([{"map_no": i, "district_code": "LGD-1", "node_id": n, "seat": s}
                         for i, m in enumerate(maps) for n, s in m.items()])


def test_split_mandal_votes_shared_by_adults_and_lok_sabha_ignored():
    sv = seat_votes(_assign([{"A": 1, "B": 2, "C": 2}]), NODES, VOTES)
    y = sv[(sv.year == 2014) & (sv.party == "YSRCP")].set_index("ac_id")["votes"]
    assert y["LGD-1-01"] == 600 * 0.6 and y["LGD-1-02"] == 600 * 0.4 + 450
    assert sv["votes"].sum() == VOTES[VOTES.election == "Assembly"][["YSRCP", "TDP", "JSP", "BJP"]].sum().sum()


def test_alliance_counts_allies_only_in_alliance_years():
    w = seat_winners(seat_votes(_assign([{"A": 1, "B": 1, "C": 2}]), NODES, VOTES), ALLY)
    w = w.set_index(["ac_id", "year"])["winner"]
    assert w[("LGD-1-01", 2024)] == "B"          # JSP stood for the alliance: not a YSRCP win against 'no TDP'
    assert w[("LGD-1-02", 2019)] == "A"          # 2019: TDP alone (400 + 0), JSP's 80 not added; YSRCP 520 wins
    assert w[("LGD-1-02", 2014)] == "B"


def test_rank_sets_all_sets_counts_and_order():
    whole = {"A": 1, "B": 1, "C": 2}             # set X: 00001 | 00002
    cut = {"A": 1, "B": 2, "C": 2}               # set Y: 00001* | 00001*;00002
    a = _assign([whole, whole, cut])
    sv = seat_votes(a, NODES, VOTES)
    win = seat_winners(sv, ALLY)
    am = piece_table(a, NODES, pd.Series(dtype=float), [])          # mandal level, as the mandal sets
    r = rank_sets(am, win, None, None)
    assert len(r) == 2 and abs(r["p_sop"].sum() - 1) < 1e-9
    x = r.set_index("maps")
    # whole: seat 1 = 00001 (YSRCP 2014, 2019; alliance 2024), seat 2 = 00002 (TDP 2014, YSRCP 2019, TDP 2024)
    assert (x.loc[2, "a_2014"], x.loc[2, "a_2019"], x.loc[2, "a_2024"]) == (1, 2, 0)
    assert x.loc[2, "a_total"] + x.loc[2, "b_total"] == 6
    # cut: seat 1 = 60% of 00001 (YSRCP 2014, 2019); seat 2 = 40% of 00001 + 00002: 2014 YSRCP 690 v 710 -> alliance
    assert (x.loc[1, "a_2014"], x.loc[1, "a_2019"]) == (1, 2)
    assert list(r["rank_a"]) == [1, 2] and r.iloc[0]["a_total"] >= r.iloc[1]["a_total"]
    import json
    seats = json.loads(r.set_index("maps").loc[2, "seats_json"])
    assert [s_["yw"] for s_ in seats] == [[1.0, 1.0, 0.0], [0.0, 1.0, 0.0]]     # per seat: share of maps won by A
    assert x.loc[2, "a_safe"] == 0 and x.loc[2, "a_won_prev_lost_last"] == 2      # both seats won 2019, lost 2024


def test_exact_tie_is_neither_side():
    v = VOTES.copy()
    v.loc[(v.year == 2014) & (v.mandal_code == "00002"), ["YSRCP", "TDP"]] = [500, 500]
    w = seat_winners(seat_votes(_assign([{"A": 1, "B": 1, "C": 2}]), NODES, v), ALLY).set_index(["ac_id", "year"])
    assert w.loc[("LGD-1-02", 2014), "winner"] == "T" and w.loc[("LGD-1-02", 2014), "margin"] == 0


def test_votes_conserved_on_every_map_and_rank_independent_of_row_order():
    maps = [{"A": 1, "B": 1, "C": 2}, {"A": 1, "B": 2, "C": 2}, {"A": 2, "B": 1, "C": 1}]
    a = _assign(maps)
    sv = seat_votes(a, NODES, VOTES)
    per_map = sv.groupby("map_no")["votes"].sum()
    assert (per_map == VOTES[VOTES.election == "Assembly"][["YSRCP", "TDP", "JSP", "BJP"]].sum().sum()).all()
    w = pd.DataFrame({"district_code": "LGD-1", "map_no": [0, 1, 2], "weight": [1.0, 3.0, 0.0]})
    am = piece_table(a, NODES, pd.Series(dtype=float), [])
    r1 = rank_sets(am, seat_winners(sv, ALLY), w, None)
    r2 = rank_sets(am.sample(frac=1, random_state=3), seat_winners(sv.sample(frac=1, random_state=4), ALLY), w, None)
    assert r1[["groups", "rank_a", "p_sop"]].equals(r2[["groups", "rank_a", "p_sop"]])
    assert abs(r1["p_sop"].sum() - 1) < 1e-9 and r1["p_sop"].max() == 0.75     # weights, not map counts
    assert (r1["tie_band_p_sop"] >= r1["p_sop"]).all() and r1["split_mandals"].isin([0, 1]).all()
