"""Mandal-to-seat summaries (mandals.py) on a tiny hand-made example."""
import pandas as pd
import pytest

from delimitation import mandals as M

# 6 villages in 3 mandals (A: v1,v2  B: v3,v4  C: v5,v6), 100 people each, one district, 2 seats, 2 maps.
NODES = pd.DataFrame({"node_id": [f"v{i}" for i in range(1, 7)], "mandal_2011_code": list("AABBCC"),
                      "total_population": [100] * 6})
# map 0: seat 1 = A + B, seat 2 = C (every mandal whole)
# map 1: seat 1 = A + v3, seat 2 = v4 + C (mandal B split)
ASSIGN = pd.DataFrame({"map_no": [0] * 6 + [1] * 6, "district_code": "LGD-1",
                       "node_id": [f"v{i}" for i in range(1, 7)] * 2, "seat": [1, 1, 1, 1, 2, 2, 1, 1, 1, 2, 2, 2]})


def test_ac_mandals_shares_add_up():
    am = M.ac_mandals(ASSIGN, NODES)
    assert am.groupby("map_no")["population"].sum().eq(600).all()
    b = am[(am.map_no == 1) & (am.mandal_code == "B")].set_index("ac_id")["share_of_mandal"]
    assert b.to_dict() == {"LGD-1-01": 0.5, "LGD-1-02": 0.5}
    assert am.groupby(["map_no", "ac_id"])["share_of_seat"].sum().round(9).eq(1).all()


def test_main_seat_kept_whole_pairs_and_overview():
    am = M.ac_mandals(ASSIGN, NODES)
    ms = M.main_seats(am)
    split = ms[(ms.map_no == 1) & (ms.mandal_code == "B")].iloc[0]
    assert split.seats == 2 and split.ac_id == "LGD-1-01"           # tie -> lowest seat id, deterministic
    cat = pd.DataFrame({"map_no": [0, 0, 1, 1], "ac_id": ["LGD-1-01", "LGD-1-02"] * 2,
                        "category": ["SC", "GEN", "GEN", "ST"]})
    info = pd.DataFrame({"mandal_code": list("ABC"), "mandal_name": ["Ay", "Bee", "Cee"],
                         "population": [200] * 3, "sc": [20, 40, 0], "st": [0, 0, 100]})
    s = M.mandal_seats(ms, cat, info).set_index("mandal_code")
    assert s.loc["B", "p_kept_whole"] == 0.5 and s.loc["A", "p_kept_whole"] == 1.0
    assert s.loc["A", "p_main_seat_sc"] == 0.5 and s.loc["C", "p_main_seat_st"] == 0.5
    assert s.loc["C", "st_share"] == 0.5 and s.loc["B", "mandal_name"] == "Bee"
    p = M.mandal_pairs(ms).set_index(["mandal_code_a", "mandal_code_b"])["p_same_seat"]
    assert p.to_dict() == {("A", "B"): 1.0}                         # B's main seat is seat 1 on both maps
    ov = M.district_overview(am, ms, cat).iloc[0]
    assert (ov.seats, ov.mandals, ov.maps) == (2, 3, 2)
    assert ov.kept_whole_mean == pytest.approx(2.5) and ov.mandals_per_seat == pytest.approx(1.5)
    assert ov.sc_seats_mean == pytest.approx(0.5) and ov.st_seats_mean == pytest.approx(0.5)


def test_missing_nodes_are_an_error():
    with pytest.raises(ValueError, match="missing"):
        M.ac_mandals(ASSIGN, NODES[NODES.node_id != "v6"])


def test_predicted_map_is_one_statewide_map_and_votes_add_up():
    nodes = NODES.assign(population_18plus_2011_est=[50] * 6)
    am = M.ac_mandals(ASSIGN, nodes)
    ms = M.main_seats(am)
    pairs = M.mandal_pairs(ms)
    rep = M.representative_maps(ms, pairs)
    assert rep["map_no"].tolist() == [0]                      # map 0 keeps A+B together like the ensemble does
    cat = pd.DataFrame({"map_no": [0, 0, 1, 1], "ac_id": ["LGD-1-01", "LGD-1-02"] * 2, "category": ["SC", "GEN"] * 2})
    pred = M.predicted_seats(am, ms, rep, cat, {"A": "Ay", "B": "Bee", "C": "Cee"}).set_index("ac_id")
    assert pred.loc["LGD-1-01", "mandals"] == "Ay; Bee" and pred.loc["LGD-1-02", "mandals"] == "Cee"
    assert pred["p_grouping"].eq(1.0).all()                 # B's main seat is seat 1 on both maps
    mv = pd.DataFrame({"year": 2024, "mandal_code": list("ABC"), "YSRCP": [60, 20, 10], "OTHER_PARTIES": [40, 80, 90],
                       "valid_votes": 100})
    sv = M.seat_votes(am, mv, ["YSRCP"])
    one = sv[(sv.map_no == 1)].set_index("ac_id")
    assert one.loc["LGD-1-01", "YSRCP"] == pytest.approx(60 + 10)          # B split 50/50 by adults
    assert one["valid_votes"].sum() == pytest.approx(300)
    pv = M.predicted_seat_votes(sv, pred.reset_index(), ms, ["YSRCP"])
    r = pv[(pv.ac_id == "LGD-1-01") & (pv.party == "YSRCP")].iloc[0]
    assert r["share"] == pytest.approx(0.4)                                 # predicted map: (60 + 20) / 200
    assert r["share_p05"] <= r["share_p95"] and r["share_p05"] < 0.41 and r["share_p95"] > 0.46  # map 1: 70 / 150


def test_party_record_wins_majorities_and_years():
    votes = pd.DataFrame({"mandal_code": ["A"] * 3 + ["B"] * 3, "year": [2014, 2019, 2024] * 2,
                          "election": "Assembly", "valid_votes": 100,
                          "YSRCP": [45, 55, 30, 40, 40, 20], "TDP": [40, 35, 60, 50, 45, 70]})
    r = M.party_record(votes, ["mandal_code"], ["TDP", "YSRCP"]).set_index(["mandal_code", "party"])
    a = r.loc[("A", "YSRCP")]
    assert (a.wins, a.majorities, a.years_won, a.years_majority, a.years) == (2, 1, "2014, 2019", "2019", 3)
    b = r.loc[("B", "YSRCP")]
    assert (b.wins, b.majorities, b.years_won) == (0, 0, "")
    assert r.loc[("B", "TDP")].wins == 3 and r.loc[("A", "YSRCP")]["share_2019"] == pytest.approx(0.55)


def test_current_to_new_shares_and_city_wards():
    ns = pd.DataFrame({"node_id": ["n1", "n2", "w1", "w2"], "district_code": "LGD-1",
                       "predicted_seat": ["LGD-1-01", "LGD-1-02", "LGD-1-02", "LGD-1-03"]})
    nodes = pd.DataFrame({"node_id": ["n1", "n2", "w1", "w2"], "ac_2008_no": [5, 5, None, None],
                          "mandal_2011_code": ["00001", "00002", "00009", "00009"],
                          "total_population": [300, 100, 50, 150]})
    c = M.current_to_new(ns, nodes, {"00001": "Ay"}, {5: "Rampur"}, {"w1": "Big City", "w2": "Big City"})
    five = c[c.ac_2008 == "5"].set_index("predicted_seat")
    assert five["share_of_2008_ac"].to_dict() == {"LGD-1-01": 0.75, "LGD-1-02": 0.25}
    assert five.loc["LGD-1-01", "mandals"] == "Ay" and five["ac_2008_name"].iloc[0] == "Rampur"
    city = c[c.ac_2008 == "city wards: Big City"].set_index("predicted_seat")["share_of_2008_ac"]
    assert city.to_dict() == {"LGD-1-03": 0.75, "LGD-1-02": 0.25}


def test_seat_lines_and_located_by_year():
    borders = pd.DataFrame({"node_a": ["v1", "v2", "v4"], "node_b": ["v2", "v3", "v5"], "path": ["p1", "p2", "p3"]})
    ns = pd.DataFrame({"node_id": ["v1", "v2", "v3", "v4", "v5"],
                       "predicted_seat": ["LGD-1-01", "LGD-1-01", "LGD-1-02", "LGD-1-02", "LGD-2-01"]})
    sl = M.seat_lines(borders, ns)
    out = M.seat_lines(pd.DataFrame({"node_a": ["v1"], "node_b": [""], "path": ["p0"]}), ns)
    assert out[["seat_a", "seat_b", "district_b"]].values.tolist() == [["LGD-1-01", "", ""]]
    assert sl["path"].tolist() == ["p2", "p3"]                    # v1-v2 lie in the same seat
    assert sl.iloc[1][["district_code", "district_b"]].tolist() == ["LGD-1", "LGD-2"]
    mv = pd.DataFrame({"mandal_code": ["A", "A"], "election": "Assembly", "year": [2014, 2019],
                       "share_placed_by_name": [0.9, 0.2]})
    loc = M.located_by_year(mv).set_index("mandal_code")
    assert loc.loc["A", "located_2014"] == 0.9 and loc.loc["A", "located_2019"] == 0.2


def test_vote_guards_not_contested_coverage_blocs_and_fair_first():
    mv = pd.DataFrame({"mandal_code": ["A", "A", "B", "C"], "year": [2019, 2024, 2024, 2024],
                       "election": "Lok Sabha", "valid_votes": [100, 100, 100, 5],
                       "TDP": [40, 0, 30, 2], "JSP": [5, 45, 0, 1], "YSRCP": [50, 50, 35, 2],
                       "OTHER_PARTIES": [5, 5, 35, 0]})
    adults = pd.Series({"A": 150, "B": 150, "C": 150})
    v = M.prepare_votes(mv, ["TDP", "JSP", "YSRCP"], {"NDA": ["TDP", "JSP"]}, {2019: False, 2024: True}, adults, 0.3)
    assert "C" not in set(v["mandal_code"])                                    # 5 / 150 votes: too few counted
    a24 = v[(v.mandal_code == "A") & (v.year == 2024)].iloc[0]
    assert pd.isna(a24["TDP"]) and a24["NDA"] == 45                             # TDP not on the ballot, not 0%
    assert pd.isna(v[(v.mandal_code == "A") & (v.year == 2019)]["NDA"]).all()   # bloc only when allied
    rec = M.party_record(v, ["mandal_code"], ["TDP", "JSP", "YSRCP"], {"NDA": ["TDP", "JSP"]}).set_index(
        ["mandal_code", "party"])
    assert rec.loc[("A", "TDP"), "years"] == 1                                 # 2024 not counted against TDP
    assert rec.loc[("B", "YSRCP"), "wins"] == 0                                # others combined (35) not beaten
    assert rec.loc[("A", "NDA"), "wins"] == 0 and rec.loc[("A", "YSRCP"), "wins"] == 2
    assert rec.loc[("B", "YSRCP"), "close"] == 0                               # 35 vs 30: 5 points apart



def test_seat_votes_hide_shares_with_thin_coverage_or_partial_ballot():
    am = pd.DataFrame({"map_no": 0, "ac_id": ["S1", "S1", "S2"], "mandal_code": ["A", "B", "C"],
                       "adults": [100, 100, 100]})
    mv = pd.DataFrame({"year": 2024, "election": "Lok Sabha", "mandal_code": ["A", "B", "C"],
                       "valid_votes": [80, 80, 80], "TDP": [40, float("nan"), 30], "YSRCP": [30, 50, 40],
                       "OTHER_PARTIES": [10, 30, 10]})
    sv = M.seat_votes(am, mv, ["TDP", "YSRCP"], min_seat_coverage=0.8, min_contested=0.8).set_index("ac_id")
    assert sv.loc["S1", "coverage"] == 1.0
    assert pd.isna(sv.loc["S1", "share_TDP"])                    # TDP on the ballot for only half of S1's votes
    assert sv.loc["S1", "share_YSRCP"] == 80 / 160
    sv2 = M.seat_votes(am, mv[mv.mandal_code != "B"], ["TDP", "YSRCP"], 0.8, 0.8).set_index("ac_id")
    assert sv2.loc["S1", "coverage"] == 0.5 and pd.isna(sv2.loc["S1", "share_YSRCP"])   # half the seat unknown


def test_party_record_survives_a_row_where_no_named_party_has_votes():
    v = pd.DataFrame({"mandal_code": ["A", "A"], "year": [2019, 2024], "election": "Lok Sabha",
                      "valid_votes": [100, 100], "TDP": [float("nan"), 40], "YSRCP": [float("nan"), 50],
                      "OTHER_PARTIES": [100, 10]})
    rec = M.party_record(v, ["mandal_code"], ["TDP", "YSRCP"]).set_index("party")
    assert rec.loc["YSRCP", "wins"] == 1 and rec.loc["YSRCP", "years"] == 1



def test_sop_weights_favour_whole_mandals_and_compact_maps():
    # 4 villages in a row, 2 mandals (A: v1 v2, B: v3 v4); 2 seats. Map 0 keeps mandals whole, map 1 splits both.
    nodes = pd.DataFrame({"node_id": ["v1", "v2", "v3", "v4"], "mandal_2011_code": ["A", "A", "B", "B"],
                          "total_population": [10, 10, 10, 10], "district_code": "D"})
    edges = pd.DataFrame({"node_a": ["v1", "v2", "v3"], "node_b": ["v2", "v3", "v4"]})
    assign = pd.DataFrame({"district_code": "D", "map_no": [0] * 4 + [1] * 4, "node_id": ["v1", "v2", "v3", "v4"] * 2,
                           "seat": [1, 1, 2, 2, 1, 2, 2, 1]})
    seats = pd.DataFrame({"district_code": "D", "map_no": [0, 0, 1, 1], "deviation": [0, 0, 0, 0]})
    w = M.sop_map_weights(assign, nodes, edges, seats, 0.10, {"mandal_split": 1, "cut_share": 0.2,
                                                              "deviation": 0.05}).set_index("map_no")
    assert w.loc[0, "avoidable_splits"] == 0 and w.loc[1, "avoidable_splits"] == 2
    assert w.loc[0, "cut_edges"] == 1 and w.loc[1, "cut_edges"] == 2
    assert w.loc[0, "weight"] > 0.99 and abs(w["weight"].sum() - 1) < 1e-9


def _toy():
    # one district, 3 maps, nodes n1..n4 (mandals A, A, B, C); seat ids D-01 / D-02
    nodes = pd.DataFrame({"node_id": ["n1", "n2", "n3", "n4"], "mandal_2011_code": ["A", "A", "B", "C"],
                          "total_population": [50, 10, 20, 20]})
    assign = pd.DataFrame({"map_no": [0] * 4 + [1] * 4 + [2] * 4, "district_code": "D",
                           "node_id": ["n1", "n2", "n3", "n4"] * 3,
                           "seat": [1, 1, 1, 2,   2, 1, 2, 1,   1, 1, 2, 2]})
    return nodes, assign, M.ac_mandals(assign, nodes)


def test_seat_track_follows_the_core_node_not_a_shared_mandal():
    nodes, assign, am = _toy()
    pred = pd.DataFrame({"ac_id": ["D-01"], "map_no": [0]})
    tr = M.seat_track(pred, assign, nodes).sort_values("map_no")
    assert tr["core_node"].iloc[0] == "n1" and tr["seat_m"].tolist() == ["D-01", "D-02", "D-01"]


def test_seat_combos_odds_sizes_and_reservation_via_the_core_node():
    nodes, assign, am = _toy()
    tr = M.seat_track(pd.DataFrame({"ac_id": ["D-01"], "map_no": [0]}), assign, nodes)
    c = M.seat_combos(tr, am)
    assert set(c["mandal_codes"]) == {"A;B", "A*;B", "A"}                      # '*' = only part of mandal A
    cc = c.set_index("mandal_codes")
    assert cc.loc["A;B", "population"] == 80 and cc.loc["A*;B", "population"] == 70   # the seat's people on those maps
    assert cc.loc["A*;B", "part_shares"] == "A:0.833"                           # 50 of mandal A's 60 people
    odds, sizes = M.seat_mandal_odds(tr, am)
    assert odds.set_index("mandal_code").loc["A", "p_in_seat"] == 1.0
    assert abs(odds.set_index("mandal_code").loc["B", "p_in_seat"] - 2 / 3) < 1e-9
    cat = pd.DataFrame({"map_no": [0, 1, 2], "ac_id": ["D-01", "D-02", "D-01"], "category": ["SC", "GEN", "SC"]})
    r = M.reservation_odds(tr, cat).iloc[0]
    assert (r["maps_total"], r["maps_sc"]) == (3, 2)


def test_likely_map_prefers_the_most_common_sets():
    nodes, assign, am = _toy()
    assign2 = pd.concat([assign, assign[assign.map_no == 2].assign(map_no=3)])
    am2 = M.ac_mandals(assign2, nodes)
    assert M.likely_map(am2, None)["map_no"].iloc[0] == 2                     # its sets appear on 2 of 4 maps


def test_pc_mandal_odds_follows_the_largest_assembly_seat():
    nodes, assign, am = _toy()
    pred = pd.DataFrame({"ac_id": ["D-01", "D-02"], "map_no": [0, 0], "pc_no": [1, 2], "population": [80, 20]})
    tr = M.seat_track(pred, assign, nodes)
    cat = pd.DataFrame({"map_no": [0, 0, 1, 1, 2, 2], "ac_id": ["D-01", "D-02"] * 3, "pc_no": [1, 2, 2, 1, 1, 1]})
    mo, ao = M.pc_mandal_odds(pred, tr, am, cat)
    m1 = mo[mo.pc_no == 1].set_index("mandal_code")
    assert m1.loc["A", "p"] == 1.0 and abs(m1.loc["C", "p"] - 1 / 3) < 1e-9     # C joins only on map 2
    assert abs(m1.loc["A", "p_part"] - 1 / 3) < 1e-9                            # map 1: only part of A
    a1 = ao[ao.pc_no == 1].set_index("ac_id")
    assert a1.loc["D-01", "p"] == 1.0 and abs(a1.loc["D-02", "p"] - 1 / 3) < 1e-9
    assert abs(mo.groupby("pc_no")["p"].max() - 1.0).max() < 1e-9


def test_big_mandal_piece_counts_when_it_is_a_large_share_of_the_seat():
    # mandal A has 1000 people; 90 of them (9% of A) form most of seat D-02 (90 of 100 people)
    nodes = pd.DataFrame({"node_id": ["a1", "a2", "b1"], "mandal_2011_code": ["A", "A", "B"],
                          "total_population": [910, 90, 10]})
    assign = pd.DataFrame({"map_no": 0, "district_code": "D", "node_id": ["a1", "a2", "b1"], "seat": [1, 2, 2]})
    am = M.ac_mandals(assign, nodes)
    tr = M.seat_track(pd.DataFrame({"ac_id": ["D-02"], "map_no": [0]}), assign, nodes)
    mem = M.seat_members(tr, am)
    assert set(mem["mandal_code"]) == {"A", "B"}


def test_pc_odds_follow_the_seat_by_its_people_when_nodes_are_given():
    nodes, assign, am = _toy()
    pred = pd.DataFrame({"ac_id": ["D-01", "D-02"], "map_no": [0, 0], "pc_no": [1, 2], "population": [80, 20]})
    tr = M.seat_track(pred, assign, nodes)
    cat = pd.DataFrame({"map_no": [0, 0, 1, 1, 2, 2], "ac_id": ["D-01", "D-02"] * 3, "pc_no": [1, 2, 2, 1, 1, 1]})
    mo, _ = M.pc_mandal_odds(pred, tr, am, cat, assign=assign, nodes=nodes)
    assert mo[(mo.pc_no == 1) & (mo.mandal_code == "A")]["p"].iloc[0] == 1.0


def test_district_sets_group_identical_divisions():
    """F19: the same division of a district's mandals on two maps is one set; seats are unnamed mandal groups."""
    import json

    from delimitation.mandals import district_sets
    rows = []
    for m, split in ((0, ("a", "b")), (1, ("a", "b")), (2, ("a", "c"))):   # map 2 puts c with a
        g1 = split
        g2 = tuple(x for x in "abcd" if x not in g1)
        for seat, ms in (("D-01", g1), ("D-02", g2)):
            for c in ms:
                rows.append({"map_no": m, "district_code": "D", "ac_id": seat, "mandal_code": c, "population": 100,
                             "share_of_mandal": 1.0})
    ds = district_sets(pd.DataFrame(rows))
    assert list(ds["maps"]) == [2, 1] and ds["p"].sum() == pytest.approx(1) and ds["n_sets"].iloc[0] == 2
    first = json.loads(ds.iloc[0]["seats"])
    assert [s["codes"] for s in first] == ["a;b", "c;d"] and first[0]["pop"] == 200
    assert ds["example_map"].iloc[1] == 2 and ds["example_map"].iloc[0] in (0, 1)   # a map that has the set
    assert [s["ac"] for s in first] == ["D-01", "D-02"]                              # its seat ids, for village colours


def test_district_sets_and_seat_combos_carry_reservation_shares():
    """Each set's seats carry the share of maps (with that set) on which they are SC / ST."""
    import json

    from delimitation.mandals import district_sets
    rows, cat = [], []
    for m, split, res in ((0, ("a", "b"), ("SC", "GEN")), (1, ("a", "b"), ("GEN", "GEN")), (2, ("a", "c"), ("ST", "SC"))):
        g2 = tuple(x for x in "abcd" if x not in split)
        for (seat, ms), r in zip((("D-01", split), ("D-02", g2)), res):
            cat.append({"map_no": m, "ac_id": seat, "category": r})
            for c in ms:
                rows.append({"map_no": m, "district_code": "D", "ac_id": seat, "mandal_code": c, "population": 100,
                             "share_of_mandal": 1.0})
    ds = district_sets(pd.DataFrame(rows), cat=pd.DataFrame(cat))
    first, second = json.loads(ds.iloc[0]["seats"]), json.loads(ds.iloc[1]["seats"])
    assert first[0]["sc"] == pytest.approx(0.5) and first[0]["st"] == 0 and first[1]["sc"] == 0
    assert second[0]["st"] == 1 and second[1]["sc"] == 1
    assert "sc" not in json.loads(district_sets(pd.DataFrame(rows)).iloc[0]["seats"])[0]   # no categories, no field


def test_party_record_with_no_usable_votes_is_empty_not_an_error():
    from delimitation.mandals import party_record
    v = pd.DataFrame({"mandal_code": ["a"], "year": [2024], "election": ["Assembly"], "valid_votes": [0], "TDP": [0]})
    out = party_record(v, ["mandal_code"], ["TDP"])
    assert out.empty and {"party", "wins", "majorities"} <= set(out.columns)
