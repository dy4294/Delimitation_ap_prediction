"""F20 urban / rural mix (urban.py) on a tiny hand-made example."""
import pandas as pd
import pytest

from delimitation import urban as U

# 4 blocks in one district: v1, v2 villages (rural), t1 a town node, W9 a ward node split from a big town.
NODES = pd.DataFrame({"node_id": ["v1", "v2", "t1", "W9"], "kind": ["UNIT", "UNIT", "UNIT", "WARD"],
                      "total_population": [100, 100, 100, 100]})
# census units: v1 = one village; v2 = village 60 + town part 40; t1 = town 100; big town u5 split into ward W9
UNITS = pd.DataFrame({"unit_id": ["u1", "u2", "u3", "u4", "u5"], "rural_urban": ["Rural", "Rural", "Urban", "Urban", "Urban"],
                      "total_population": [100, 60, 40, 100, 100]})
UNIT_NODE = pd.DataFrame({"unit_id": ["u1", "u2", "u3", "u4", "u5"], "node_id": ["v1", "v2", "v2", "t1", "t1"],
                          "method": ["CODE", "CODE", "CODE", "CODE", "SPLIT_TO_WARDS"]})
# map 0: seat 1 = v1 + v2 (20% urban), seat 2 = t1 + W9 (100%); map 1: seat 1 = v1 + t1 (50%), seat 2 = v2 + W9 (70%)
ASSIGN = pd.DataFrame({"map_no": [0] * 4 + [1] * 4, "district_code": "LGD-1",
                       "node_id": ["v1", "v2", "t1", "W9"] * 2, "seat": [1, 1, 2, 2, 1, 2, 1, 2]})


def _urban():
    return U.node_urban_population(NODES, UNIT_NODE, UNITS)


def test_node_urban_counts_towns_and_wards_once():
    u = _urban()
    assert u.to_dict() == {"v1": 0.0, "v2": 40.0, "t1": 100.0, "W9": 100.0}   # u5 lives in W9, not in t1 again
    assert u.sum() == UNITS.loc[UNITS.rural_urban == "Urban", "total_population"].sum()


def test_node_urban_never_above_population():
    bad = UNIT_NODE.assign(method="CODE")                 # forgetting the ward split double-counts u5 in t1
    with pytest.raises(AssertionError):
        U.node_urban_population(NODES, bad, UNITS)


def test_seat_type_cuts():
    assert [U.seat_type(x, .25, .5) for x in (0, .2499, .25, .4999, .5, 1)] == \
        ["Rural", "Rural", "Semi-urban", "Semi-urban", "Urban", "Urban"]
    with pytest.raises(ValueError):
        U.seat_type(.3, .5, .25)


def test_map_seat_urban_shares_use_population():
    pop = NODES.set_index("node_id")["total_population"]
    s = U.map_seat_urban(ASSIGN, pop, _urban()).set_index(["map_no", "ac_id"])["urban_share"]
    assert s.to_dict() == {(0, "LGD-1-01"): .2, (0, "LGD-1-02"): 1.0, (1, "LGD-1-01"): .5, (1, "LGD-1-02"): .7}


def test_seat_urban_follows_core_block_and_gives_ranges():
    pop = NODES.set_index("node_id")["total_population"]
    pm = U.map_seat_urban(ASSIGN, pop, _urban())
    track = pd.DataFrame({"ac_id": ["LGD-1-01"] * 2 + ["LGD-1-02"] * 2, "map_no": [0, 1, 0, 1],
                          "seat_m": ["LGD-1-01", "LGD-1-01", "LGD-1-02", "LGD-1-02"]})
    shown = pd.DataFrame({"ac_id": ["LGD-1-01", "LGD-1-02"], "map_no": [0, 0]})
    s = U.seat_urban(track, pm, shown, .25, .5).set_index("ac_id")
    assert s.loc["LGD-1-01", "seat_type"] == "Rural" and s.loc["LGD-1-02", "seat_type"] == "Urban"
    assert s.loc["LGD-1-01", "urban_share_mean"] == pytest.approx(.35)
    assert s.loc["LGD-1-01", ["p_rural", "p_urban"]].tolist() == [.5, .5]
    assert s.loc["LGD-1-01", "urban_share_p05"] <= .35 <= s.loc["LGD-1-01", "urban_share_p95"]


def test_urban_mix_counts_add_up_and_track_reservation():
    pop = NODES.set_index("node_id")["total_population"]
    pm = U.map_seat_urban(ASSIGN, pop, _urban())
    cats = pd.DataFrame({"map_no": [0, 0, 1, 1], "ac_id": ["LGD-1-01", "LGD-1-02"] * 2,
                         "category": ["SC", "GEN", "GEN", "GEN"]})
    m = U.urban_mix(pm, cats, .25, .5, {"LGD-1": 0})
    st = m[m.scope == "state"].set_index("seat_type")
    assert st["seats_mean"].sum() == 2                      # every seat has exactly one type on every map
    assert st.loc["Urban", "seats_mean"] == 1.5              # map 0: 1 urban; map 1: 0.5 and 0.7 -> both urban
    assert st.loc["Rural", "seats_shown"] == 1 and st.loc["Rural", "sc_mean"] == .5
    assert st.loc["Rural", "urban_share"] == pytest.approx(.6)   # 240 urban of 400 people, any map
    assert set(m.scope) == {"state", "LGD-1"}


# F21 town integrity and city seats -------------------------------------------------------------
def test_node_town_wards_and_town_blocks():
    from delimitation.urban import node_town
    nodes = pd.DataFrame({"node_id": ["W1", "W2", "T", "V", "M"], "total_population": [50, 50, 80, 40, 100]})
    units = pd.DataFrame({"unit_id": ["c", "t", "v", "m1", "m2"], "unit_type": ["Town", "Town", "Village", "Town", "Village"],
                          "census_code": ["900", "901", "1", "902", "2"], "total_population": [100, 80, 40, 40, 60]})
    unit_node = pd.DataFrame({"unit_id": ["c", "t", "v", "m1", "m2"], "node_id": [None, "T", "V", "M", "M"],
                              "method": ["SPLIT_TO_WARDS", "CODE", "CODE", "CODE", "CODE"]})
    ward_node = pd.DataFrame({"ward_id": ["w1", "w2"], "parent_unit_id": ["c", "c"], "node_id": ["W1", "W2"]})
    t = node_town(nodes, unit_node, units, ward_node, 0.5)
    assert t["W1"] == t["W2"] == "900" and t["T"] == "901" and t["V"] is None
    assert t["M"] is None                       # town holds 40% of the block, under town_node_share 0.5


def test_city_metrics_count_pieces_and_city_seats():
    from delimitation.urban import map_city_metrics, summarise_city
    # one city of 4 wards (400 people) in a district of quota 200: two maps
    assign = pd.DataFrame({"map_no": [0] * 6 + [1] * 6, "district_code": "D",
                           "node_id": ["w1", "w2", "w3", "w4", "v1", "v2"] * 2,
                           "seat": [1, 1, 2, 2, 3, 3] + [1, 2, 2, 3, 1, 3]})
    pop = pd.Series({"w1": 100, "w2": 100, "w3": 100, "w4": 100, "v1": 100, "v2": 100}, dtype=float)
    town = pd.Series({"w1": "C", "w2": "C", "w3": "C", "w4": "C", "v1": None, "v2": None}, dtype=object)
    state, city = map_city_metrics(assign, pop, town, {"C"}, {"D": 200.0}, 0.1, 0.9)
    s = state.set_index("map_no")
    assert s.loc[0, "city_seats"] == 2 and s.loc[0, "excess_pieces"] == 0 and s.loc[0, "mixed_city_seats"] == 0
    assert s.loc[1, "city_seats"] == 1 and s.loc[1, "excess_pieces"] == 1 and s.loc[1, "mixed_city_seats"] == 2
    assert (state["city_seats_possible"] == 2).all()
    st, per = summarise_city(state, city, {"C": "Citytown"})
    assert per.loc[0, "name"] == "Citytown" and per.loc[0, "min_pieces"] == 2 and per.loc[0, "pieces"] == 2.5
    assert per.loc[0, "split_beyond_min"] == 0.5 and set(st["metric"]) >= {"city_seats", "excess_pieces"}


def test_city_seats_possible_by_smallest_seat_only_when_asked():
    from delimitation.urban import map_city_metrics
    # a city of 390 people (1.95 average seats of 200): 2 seats of 195 are legal (+/-10%)
    assign = pd.DataFrame({"map_no": 0, "district_code": "D", "node_id": ["a", "b", "c"], "seat": [1, 2, 2]})
    pop = pd.Series({"a": 195.0, "b": 100.0, "c": 95.0})
    town = pd.Series({"a": "C", "b": "C", "c": "C"}, dtype=object)
    s_avg, _ = map_city_metrics(assign, pop, town, {"C"}, {"D": 200.0}, 0.1, 0.9)
    s_new, _ = map_city_metrics(assign, pop, town, {"C"}, {"D": 200.0}, 0.1, 0.9, possible_by="smallest_seat")
    assert int(s_avg["city_seats_possible"].iat[0]) == 1 and int(s_new["city_seats_possible"].iat[0]) == 2
    assert int(s_new["city_seats"].iat[0]) == 2 <= int(s_new["city_seats_possible"].iat[0])
