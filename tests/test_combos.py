"""Seat combinations (combos.py) on a tiny hand-made district: 3 mandals, 2 seats, 3 maps."""
import pandas as pd
import pytest

from delimitation import combos as C
from delimitation import mandals as M

# map 0 and 1: seat 1 = mandal a + b, seat 2 = c.   map 2: seat 1 = a + half of c, seat 2 = b + half of c
AM = pd.DataFrame([
    (m, "D", f"D-0{s}", mc, pop, pop, so, sm)
    for m, s, mc, pop, so, sm in [
        (0, 1, "a", 100, .5, 1.0), (0, 1, "b", 100, .5, 1.0), (0, 2, "c", 200, 1.0, 1.0),
        (1, 1, "a", 100, .5, 1.0), (1, 1, "b", 100, .5, 1.0), (1, 2, "c", 200, 1.0, 1.0),
        (2, 1, "a", 100, .5, 1.0), (2, 1, "c", 100, .5, .5), (2, 2, "b", 100, .5, 1.0), (2, 2, "c", 100, .5, .5)]],
    columns=["map_no", "district_code", "ac_id", "mandal_code", "population", "adults", "share_of_seat",
             "share_of_mandal"])


def test_codes_match_the_district_sets_rule():
    g = C.seat_groups(AM)
    ds = M.district_sets(AM)
    import json
    set_codes = {s["codes"] for r in ds.itertuples() for s in json.loads(r.seats)}
    assert set(g["codes"]) == set_codes == {"a;b", "c", "a;c*", "b;c*"}


def test_mandal_combos_counts_maps_sets_and_people():
    mc = C.mandal_combos(C.seat_groups(AM))
    a = mc[mc.mandal_code == "a"].set_index("codes")
    assert a.loc["a;b", "maps"] == 2 and a.loc["a;b", "p"] == pytest.approx(2 / 3) and a.loc["a;b", "n_sets"] == 1
    assert a.loc["a;c*", "maps"] == 1 and a.loc["a;b", "population"] == 200
    assert list(a.index) == ["a;b", "a;c*"]                    # most frequent first
    c = mc[mc.mandal_code == "c"].set_index("codes")
    assert bool(c.loc["a;c*", "part"]) and not bool(c.loc["c", "part"])
    assert mc.groupby("mandal_code")["p"].sum().round(6).to_dict() == {"a": 1.0, "b": 1.0, "c": round(4 / 3, 6)}
    kept = C.mandal_combos(C.seat_groups(AM), min_share=0.5)     # rare combinations dropped
    assert set(kept["codes"]) == {"a;b", "c"}


def test_mandal_combos_weighting():
    w = pd.DataFrame({"district_code": "D", "map_no": [0, 1, 2], "weight": [0.0, 0.0, 1.0]})
    a = C.mandal_combos(C.seat_groups(AM), w).query("mandal_code == 'a'").set_index("codes")
    assert a.loc["a;c*", "p_sop"] == pytest.approx(1.0) and a.loc["a;b", "p_sop"] == pytest.approx(0.0)
    assert list(a.index)[0] == "a;c*"


def test_combo_votes_summarise_maps_and_rank():
    sv = pd.DataFrame({"map_no": [0, 1, 2, 0, 1, 2], "ac_id": ["D-01"] * 3 + ["D-02"] * 3, "year": 2019,
                       "election": "Assembly", "valid_votes": 100.0, "coverage": 1.0,
                       "share_X": [.6, .5, .4, .3, .3, .7], "share_Y": [.4, .5, .6, .7, .7, .3],
                       "share_XY": [1.0] * 6})
    v = C.combo_votes(C.seat_groups(AM), sv.drop(columns="share_XY"), ["X", "Y"]).set_index(["codes", "party"])
    assert v.loc[("a;b", "X"), "share"] == pytest.approx(.55) and v.loc[("a;b", "X"), "maps"] == 2
    assert v.loc[("a;b", "X"), "share_p05"] <= .55 <= v.loc[("a;b", "X"), "share_p95"]
    assert v.loc[("a;b", "X"), "rank"] == 1 and v.loc[("a;b", "Y"), "rank"] == 2
    assert v.loc[("a;b", "X"), "margin"] == pytest.approx(.10)
    assert v.loc[("c", "Y"), "rank"] == 1


def test_combo_votes_alliance_ranked_as_one_when_it_fought_together():
    # X stood only in part of the seats (its share is missing), its alliance XY = X + Z beat Y
    sv = pd.DataFrame({"map_no": [0, 1], "ac_id": ["D-01", "D-01"], "year": 2024, "election": "Assembly",
                       "valid_votes": 100.0, "coverage": 1.0, "share_X": [None, None], "share_Y": [.40, .40],
                       "share_Z": [None, None], "share_XY": [.58, .58]})
    v = C.combo_votes(C.seat_groups(AM), sv, ["X", "Y", "Z", "XY"], blocs={"XY": ["X", "Z"]})
    v = v[v.codes == "a;b"].set_index("party")
    assert v.loc["XY", "rank"] == 1 and v.loc["Y", "rank"] == 2      # never "Y first" when the alliance won
    assert v.loc["XY", "margin"] == pytest.approx(.18)
    sv2 = sv.assign(share_X=[.50, .50], share_Z=[.08, .08])         # members present too: still ranked as the alliance
    v2 = C.combo_votes(C.seat_groups(AM), sv2, ["X", "Y", "Z", "XY"], blocs={"XY": ["X", "Z"]})
    v2 = v2[v2.codes == "a;b"].set_index("party")
    assert v2.loc["XY", "rank"] == 1 and pd.isna(v2.loc["X", "rank"]) and pd.isna(v2.loc["Z", "rank"])


def test_combo_ac_overlap_shares():
    assign = pd.DataFrame({"map_no": [0, 0, 0, 2, 2, 2, 2], "district_code": "D",
                           "node_id": ["na", "nb", "nc", "na", "nc1", "nb", "nc2"], "seat": [1, 1, 2, 1, 1, 2, 2]})
    nodes = pd.DataFrame({"node_id": ["na", "nb", "nc", "nc1", "nc2"], "total_population": [100, 100, 200, 100, 100],
                          "ac_2008_no": [7, 8, None, 9, 9]})
    g = C.seat_groups(AM)
    o = C.combo_ac_overlap(g[g.map_no.isin([0, 2])], assign, nodes).set_index(["codes", "ac_2008_no"])["share"]
    assert o[("a;b", 7)] == pytest.approx(.5) and o[("a;b", 8)] == pytest.approx(.5)
    assert o[("c", -1)] == pytest.approx(1.0)                  # city wards without a constituency number
    assert o[("a;c*", 9)] == pytest.approx(.5)


def test_overlap_counts_each_seat_once_when_a_mandal_is_split_into_several_seats():
    # one map, one city mandal 'c' split into two seats: both seats have the code 'c*'
    groups = pd.DataFrame({"district_code": ["D", "D"], "map_no": [1, 1], "ac_id": ["D-01", "D-02"],
                           "codes": ["c*", "c*"], "population": [100.0, 100.0]})
    assign = pd.DataFrame({"map_no": [1, 1, 1], "district_code": ["D"] * 3, "node_id": ["n1", "n2", "n3"],
                           "seat": [1, 1, 2]})
    nodes = pd.DataFrame({"node_id": ["n1", "n2", "n3"], "total_population": [60.0, 40.0, 100.0],
                          "ac_2008_no": [5, 6, 5]})
    ov = C.combo_ac_overlap(groups, assign, nodes)
    assert ov["share"].sum() == pytest.approx(1.0)
    assert ov.set_index("ac_2008_no")["share"].to_dict() == pytest.approx({5: 0.8, 6: 0.2})


def test_weighted_share_counts_each_map_once_when_a_mandal_is_split_into_several_seats():
    groups = pd.DataFrame({"district_code": ["D"] * 4, "map_no": [1, 1, 2, 2], "ac_id": ["D-01", "D-02"] * 2,
                           "codes": ["c*", "c*", "c*", "x"], "population": [100.0] * 4})
    weights = pd.DataFrame({"district_code": ["D", "D"], "map_no": [1, 2], "weight": [3.0, 1.0]})
    mc = C.mandal_combos(groups, weights)
    row = mc[mc["codes"] == "c*"].iloc[0]
    assert row["p"] == pytest.approx(1.0) and row["p_sop"] == pytest.approx(1.0)
    assert mc["p_sop"].le(1.0 + 1e-9).all()


def test_others_are_shown_but_never_ranked():
    groups = pd.DataFrame({"district_code": ["D"], "map_no": [1], "ac_id": ["D-01"], "codes": ["a"],
                           "population": [100.0]})
    sv = pd.DataFrame({"map_no": [1], "ac_id": ["D-01"], "year": [2014], "election": ["Assembly"],
                       "share_YSRCP": [0.30], "share_TDP": [0.25], "share_OTHER_PARTIES": [0.45],
                       "valid_votes": [1000.0], "coverage": [0.9]})
    cv = C.combo_votes(groups, sv, ["YSRCP", "TDP", "OTHER_PARTIES"])
    r = cv.set_index("party")
    assert r.loc["YSRCP", "rank"] == 1 and pd.isna(r.loc["OTHER_PARTIES", "rank"])
    assert r.loc["YSRCP", "margin"] == pytest.approx(0.05)


def test_prepare_votes_drops_misplaced_votes_only_when_asked():
    mv = pd.DataFrame({"mandal_code": ["m1", "m2"], "year": [2019, 2019], "valid_votes": [100.0, 250.0],
                       "YSRCP": [50.0, 120.0]})
    adults = pd.Series({"m1": 100.0, "m2": 100.0})
    assert len(M.prepare_votes(mv, ["YSRCP"], mandal_adults=adults, min_coverage=0.3)) == 2
    kept = M.prepare_votes(mv, ["YSRCP"], mandal_adults=adults, min_coverage=0.3, max_coverage=1.3)
    assert list(kept["mandal_code"]) == ["m1"]


def test_run_file_recorded_on_another_machine_is_found_under_this_data_folder(tmp_path):
    from delimitation.pipeline import _local_run_file
    f = tmp_path / "gold" / "runs" / "0.1_ensemble_base_X" / "ensemble_assignment.parquet"
    f.parent.mkdir(parents=True)
    f.write_bytes(b"x")
    assert _local_run_file(tmp_path, str(f)) == str(f)                                    # exists as recorded
    assert _local_run_file(tmp_path, "/Users/someone/data/gold/runs/0.1_ensemble_base_X/ensemble_assignment.parquet") == str(f)
    assert _local_run_file(tmp_path, r"C:\Users\x\data\gold\runs\0.1_ensemble_base_X\ensemble_assignment.parquet") == str(f)
    assert _local_run_file(tmp_path, "/nowhere/gold/runs/other/ensemble_assignment.parquet").startswith("/nowhere")
