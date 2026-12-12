"""F16 reference-plan benchmark (src/delimitation/benchmark.py)."""
import pandas as pd
import pytest

from delimitation import benchmark as B

PLAN = {
    "W": 100, "H": 80, "ideal": 300, "idealac": 150, "acb": "M0,0L1,1", "pcb": "M0,0L2,2", "db": "M0,0L3,3",
    "pcs": [
        {"no": 1, "name": "North", "res": "GEN", "pop": 300, "dev": 0, "sc": 10, "st": 1, "districts": "Ntr (1 AC), Guntur (1 AC)",
         "acs": [{"no": 1, "name": "Alpha", "res": "SC", "pop": 150, "dev": 0, "dist": "Ntr", "m": "A, B (part 1/2)"},
                 {"no": 2, "name": "Beta", "res": "GEN", "pop": 150, "dev": 0, "dist": "Guntur", "m": "B (part 1/2), C"}]},
    ],
    "feats": [
        {"d": "M0,0", "m": "A", "dist": "Ntr", "pop": 100, "pc": 1, "ac": 1, "acs": "AC 1 Alpha (100%)"},
        {"d": "M1,1", "m": "B", "dist": "Ntr", "pop": 100, "pc": 1, "ac": 1, "acs": "AC 1 Alpha (50%); AC 2 Beta (50%)"},
        {"d": "M2,2", "m": "Chilakaluripet\n H/O.Purushoth*", "dist": "Guntur", "pop": 100, "pc": 1, "ac": 2,
         "acs": "AC 2 Beta (100%)"},
    ],
}
OURS = pd.DataFrame({"mandal_code": ["001", "002", "003"], "district_code": ["D1", "D1", "D2"],
                     "mandal_name": ["A", "B", "Chilakaluripet H/O.Purushotha Patnam"],
                     "district_name": ["NTR", "NTR", "Guntur"], "population": [100, 100, 100]})


def test_parse_plan_splits_mandals_by_given_shares():
    t = B.parse_plan(PLAN, "p")
    assert len(t["plan_pc"]) == 1 and len(t["plan_ac"]) == 2
    b = t["plan_mandal_ac"][t["plan_mandal_ac"]["mandal_name"] == "B"]
    assert sorted(b["ac_no"]) == [1, 2] and b["share_of_mandal"].sum() == pytest.approx(1.0)
    assert t["plan_mandal_ac"]["mandal_name"].str.contains("\n").sum() == 0     # line breaks cleaned
    assert set(t["plan_shapes"]["kind"]) == {"mandal", "acb", "pcb", "db", "frame"}


def test_parse_plan_needs_pcs_and_feats():
    with pytest.raises(ValueError):
        B.parse_plan({"pcs": []}, "p")


def test_match_mandals_exact_prefix_alias_and_district_case():
    t = B.parse_plan(PLAN, "p")
    m = B.match_mandals(t["plan_mandal_ac"], OURS).set_index("mandal_name")
    assert m.loc["A", "mandal_code"] == "001" and m.loc["A", "match"] == "exact"          # 'Ntr' == 'NTR'
    assert m.loc["Chilakaluripet H/O.Purushoth", "match"] == "prefix"
    al = B.match_mandals(pd.DataFrame({"mandal_name": ["Nellipaka"], "district_name": ["Polavaram"]}),
                         pd.DataFrame({"mandal_code": ["9"], "mandal_name": ["Bhadrachalam"], "district_name": ["Polavaram"]}),
                         aliases={"Polavaram/Nellipaka": "Bhadrachalam"})
    assert al.iloc[0]["mandal_code"] == "9" and al.iloc[0]["match"] == "alias"


def test_match_never_reuses_one_of_our_mandals():
    pm = pd.DataFrame({"mandal_name": ["Kadapa", "Kadapa Rural"], "district_name": ["X", "X"]})
    ours = pd.DataFrame({"mandal_code": ["1"], "mandal_name": ["Kadapa"], "district_name": ["X"]})
    m = B.match_mandals(pm, ours)
    assert m["mandal_code"].notna().sum() == 1


def test_member_sets_keeps_big_pieces_of_a_seat():
    p = pd.DataFrame({"unit": [1, 1, 1], "mandal_code": ["a", "b", "c"], "people": [100, 5, 60],
                      "share_of_mandal": [1.0, 0.05, 0.08]})
    s = B.member_sets(p, "unit")
    assert s[1] == frozenset({"a", "c"})         # c: 8% of its mandal but 36% of the seat


def test_set_agreement_weights_maps():
    ref = pd.Series({1: frozenset({"a", "b"})})
    ours = pd.Series({(0, "D-01"): frozenset({"a", "b"}), (0, "D-02"): frozenset({"c"}),
                      (1, "D-01"): frozenset({"a"}), (1, "D-02"): frozenset({"b", "c"})})
    eq = B.set_agreement(ref, ours).iloc[0]
    assert eq["p_exact"] == pytest.approx(0.5) and eq["maps_exact"] == 1
    w = B.set_agreement(ref, ours, {("D", 0): 0.9, ("D", 1): 0.1}).iloc[0]
    assert w["p_exact"] == pytest.approx(0.9)
    assert w["best_set"] == "a;b"


def test_best_overlap_upper_bound_inside_split_mandals():
    ref = pd.DataFrame({"mandal_code": ["a", "b"], "r": [1, 1], "people": [100, 50]})
    our = pd.DataFrame({"mandal_code": ["a", "b", "b"], "o": ["x", "x", "y"], "people": [100, 30, 70]})
    ov = B.best_overlap(ref, our, "r", "o").iloc[0]
    assert ov["o"] == "x" and ov["shared"] == 130 and ov["overlap_ref"] == pytest.approx(130 / 150)


def test_best_overlap_is_one_to_one():
    ref = pd.DataFrame({"mandal_code": ["a", "a"], "r": [1, 2], "people": [60, 40]})
    our = pd.DataFrame({"mandal_code": ["a"], "o": ["x"], "people": [100]})
    ov = B.best_overlap(ref, our, "r", "o").set_index("r")
    assert ov.loc[1, "o"] == "x" and pd.isna(ov.loc[2, "o"]) and ov.loc[2, "shared"] == 0


def test_summary_targets_and_equal_split_caveat():
    ens = pd.DataFrame({"ac_st": [15, 15], "pc_max_abs_dev_pct": [8.0, 9.0]})
    s = B.summary_table({"ac_st": 14, "pc_max_abs_dev_pct": 5.0}, ens, targets={"ac_st": 15},
                        approx_balance=True).set_index("check")
    assert s.loc["ac_st", "better"] == "ours" and s.loc["ac_st", "target"] == 15
    assert s.loc["pc_max_abs_dev_pct", "better"] == "approx"
    assert s.loc["pc_sc", "better"] == "n/a"


def test_plan_checks_counts_rules():
    ac = pd.DataFrame({"ac_no": [1, 2, 3, 4], "pc_no": [1, 1, 2, 2], "population": [100, 100, 130, 70],
                       "district_key": ["ntr", "guntur", "x", "x"], "category": ["SC", "GEN", "ST", "GEN"]})
    pcs = pd.DataFrame({"pc_no": [1, 2], "category": ["GEN", "SC"]})
    ma = pd.DataFrame({"mandal_code": ["a", "a", "b"], "ac_no": [1, 2, 3], "share_of_mandal": [0.5, 0.5, 1.0]})
    r = B.plan_checks(ac, pcs, ma, 400, 4, 2, 0.10, {"ntr"}, {"guntur"})
    assert (r["ac_sc"], r["ac_st"], r["pc_sc"]) == (1, 1, 1)
    assert r["pc_krishna_crossing"] == 1 and r["pc_one_district"] == 1
    assert r["ac_beyond_tol_state"] == 2 and r["ac_beyond_tol_district"] == 2   # x: 130 / 70 vs average 100
    assert r["split_mandals"] == 1


def test_summary_table_verdicts():
    ens = pd.DataFrame({"split_mandals": [70, 80, 90], "ac_total": [266] * 3, "pc_one_district": [20, 22, 24]})
    s = B.summary_table({"split_mandals": 195, "ac_total": 266, "pc_one_district": 19}, ens).set_index("check")
    assert s.loc["split_mandals", "better"] == "ours"
    assert s.loc["ac_total", "better"] == "same"
    assert s.loc["pc_one_district", "better"] == "ours"


def _ours_tables():
    em = pd.DataFrame({"map_no": [0, 0, 1, 1], "ac_id": ["D1-01", "D2-01"] * 2, "district_code": ["D1", "D2"] * 2,
                       "pc_no": [1, 1, 1, 1], "population": [150, 150] * 2, "category": ["SC", "GEN"] * 2})
    pcr = pd.DataFrame({"map_no": [0, 1], "pc_no": [1, 1], "category": ["GEN", "GEN"]})
    am = pd.DataFrame({"map_no": [0, 0, 0, 0, 1, 1, 1], "ac_id": ["D1-01", "D1-01", "D2-01", "D2-01", "D1-01", "D2-01", "D2-01"],
                       "mandal_code": ["001", "002", "002", "003", "001", "002", "003"],
                       "population": [100, 50, 50, 100, 100, 100, 100],
                       "share_of_mandal": [1, 0.5, 0.5, 1, 1, 1, 1], "share_of_seat": [0.67, 0.33, 0.33, 0.67, 1, 0.5, 0.5]})
    ps = pd.DataFrame({"ac_id": ["D1-01", "D2-01"], "map_no": [0, 0], "district_code": ["D1", "D2"], "pc_no": [1, 1],
                       "population": [150, 150], "category": ["SC", "GEN"]})
    return em, pcr, am, ps


def test_compare_plan_end_to_end():
    t = B.parse_plan(PLAN, "p")
    em, pcr, am, ps = _ours_tables()
    r = B.compare_plan("p", t["plan_ac"], t["plan_pc"], t["plan_mandal_ac"], OURS, em, pcr, am, ps, None,
                       {"D1": "NTR", "D2": "Guntur"}, 2, 1, 300, 0.10, {"ntr"}, {"guntur"})
    s = r["benchmark_summary"].set_index("check")
    assert s.loc["mandals_matched", "reference"] == 3
    assert s.loc["pc_krishna_crossing", "reference"] == 1 and s.loc["pc_krishna_crossing", "ours_mean"] == 1
    a = r["benchmark_ac"].set_index("ac_no")
    assert a.loc[1, "p_exact"] == pytest.approx(0.5)      # {A, B} on map 0 only
    assert a.loc[1, "ac_id"] == "D1-01" and a.loc[1, "overlap_ref_max"] == pytest.approx(1.0)
    assert a.loc[1, "overlap_ref"] == pytest.approx(125 / 150)   # half of B spread evenly: 50 x 50 / 100
    assert r["benchmark_mandal"]["same_ac"].all()
    assert set(r) == {"benchmark_summary", "benchmark_ac", "benchmark_pc", "benchmark_mandal", "benchmark_district",
                      "benchmark_match"}
    assert all((v["plan_id"] == "p").all() for v in r.values())
