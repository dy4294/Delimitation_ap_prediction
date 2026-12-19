"""Urban / rural sets (TEST): a listed mandal counts as an urban and a rural piece."""
import json

import pandas as pd

from delimitation.urban_sets import node_urban, piece_table, piece_variants, splittable, urban_rural_sets

# district D1, 2 seats; mandal 00001 (town T split into 2 wards + village V1), mandal 00002 (villages V2, V3)
NODES = pd.DataFrame({
    "node_id": ["W00001_900_0001", "W00001_900_0002", "C101", "C201", "C202"],
    "mandal_2011_code": ["00001", "00001", "00001", "00002", "00002"],
    "district_code": [1, 1, 1, 1, 1],
    "total_population": [60, 40, 50, 70, 80],
})
UNITS = pd.DataFrame({"unit_id": ["00001_900", "00001_101", "00002_201", "00002_202"],
                      "total_population": [100, 50, 70, 80], "urban": [True, False, False, False]})
UNIT_NODE = pd.DataFrame({"unit_id": ["00001_900", "00001_101", "00002_201", "00002_202"],
                          "node_id": ["C900", "C101", "C201", "C202"],
                          "method": ["SPLIT_TO_WARDS", "POLYGON", "POLYGON", "POLYGON"]})


def _assign(seat_of):
    rows = []
    for mp, m in enumerate(seat_of):
        rows += [{"map_no": mp, "district_code": "LGD-1", "node_id": n, "seat": s} for n, s in m.items()]
    return pd.DataFrame(rows)


def test_node_urban_passes_town_flag_to_wards():
    u = node_urban(NODES, UNITS, UNIT_NODE, "urban")
    assert u["W00001_900_0001"] == 60 and u["W00001_900_0002"] == 40
    assert u["C101"] == 0 and u["C201"] == 0


def test_piece_table_splits_listed_mandal_only():
    up = node_urban(NODES, UNITS, UNIT_NODE, "urban")
    a = _assign([{"W00001_900_0001": 1, "W00001_900_0002": 1, "C101": 2, "C201": 2, "C202": 1}])
    am = piece_table(a, NODES, up, ["00001"])
    got = am.set_index(["ac_id", "mandal_code"])["population"].to_dict()
    assert got[("LGD-1-01", "00001u")] == 100 and got[("LGD-1-02", "00001r")] == 50
    assert ("LGD-1-01", "00002") in got and "00002u" not in set(am["mandal_code"])
    assert am["population"].sum() == NODES["total_population"].sum()


def test_sets_refine_mandal_sets_and_keep_probabilities():
    up = node_urban(NODES, UNITS, UNIT_NODE, "urban")
    town_a = {"W00001_900_0001": 1, "W00001_900_0002": 1, "C101": 2, "C201": 2, "C202": 1}   # town with V3, village with V2
    town_b = {"W00001_900_0001": 1, "W00001_900_0002": 1, "C101": 1, "C201": 2, "C202": 2}   # mandal 00001 whole
    a = _assign([town_a, town_a, town_b])
    w = pd.DataFrame({"district_code": "LGD-1", "map_no": [0, 1, 2], "weight": [1.0, 1.0, 2.0]})
    s = urban_rural_sets(a, NODES, up, ["00001"], w)
    assert len(s) == 2 and abs(s["p_sop"].sum() - 1) < 1e-9
    top = s.iloc[0]
    assert abs(top["p_sop"] - 0.5) < 1e-9 and top["maps"] in (1, 2)
    for r in s.itertuples():
        seats = json.loads(r.seats)
        tot_u = sum(x["ur"].get("00001", [0, 0])[0] for x in seats)
        tot_r = sum(x["ur"].get("00001", [0, 0])[1] for x in seats)
        assert (tot_u, tot_r) == (100, 50)                                 # all of the mandal, split urban / rural
        holders = [x for x in seats if "00001" in x["codes"]]
        if len(holders) == 2:                                              # shared: "part of" at mandal level
            assert all("00001*" in x["codes"] for x in holders)
        toks = [t_ for x in seats for t_ in x["codes_ur"].split(";") if t_.startswith("00001")]
        assert any("u" in t_[5:] for t_ in toks) and any("r" in t_[5:] for t_ in toks)


def test_whole_mandal_stays_whole_at_mandal_level():
    up = node_urban(NODES, UNITS, UNIT_NODE, "urban")
    m = {"W00001_900_0001": 1, "W00001_900_0002": 1, "C101": 1, "C201": 2, "C202": 2}
    s = urban_rural_sets(_assign([m]), NODES, up, ["00001"], None)
    seats = json.loads(s.iloc[0]["seats"])
    one = next(x for x in seats if "00001" in x["codes"])
    assert "00001" in one["codes"].split(";") and one["ur"]["00001"] == [100, 50]


def test_refinement_sums_to_mandal_sets():
    """Every urban / rural set lies inside one mandal set: a small rural piece (under 10% of the mandal) in another
    seat must not create a set that mixes maps of different mandal sets (review 2026-12-18)."""
    import numpy as np
    from delimitation.mandals import district_sets
    up = node_urban(NODES, UNITS, UNIT_NODE, "urban")
    rng = np.random.default_rng(3)
    ids = list(NODES["node_id"])
    maps = [{n: int(rng.integers(1, 3)) for n in ids} for _ in range(40)]
    a = _assign(maps)
    w = pd.DataFrame({"district_code": "LGD-1", "map_no": range(40), "weight": rng.uniform(0.1, 1, 40)})
    ur = urban_rural_sets(a, NODES, up, ["00001"], w, top=99)
    am = piece_table(a, NODES, up, [])
    ms = district_sets(am, w, top=99)
    key = lambda js: "|".join(sorted(x["codes"] for x in json.loads(js)))
    tot = ur.assign(k=ur["seats"].map(key)).groupby("k")["p_sop"].sum()
    ref = ms.assign(k=ms["seats"].map(key)).set_index("k")["p_sop"]
    assert set(tot.index) == set(ref.index)
    assert (tot - ref.reindex(tot.index)).abs().max() < 1e-9


TOWN_A = {"W00001_900_0001": 1, "W00001_900_0002": 1, "C101": 2, "C201": 2, "C202": 1}   # U in seat 1, R in seat 2
TOWN_B = {"W00001_900_0001": 1, "W00001_900_0002": 1, "C101": 1, "C201": 2, "C202": 2}   # mandal 00001 whole


def test_splittable_lists_only_mandals_whose_parts_are_ever_apart():
    up = node_urban(NODES, UNITS, UNIT_NODE, "urban")
    assert splittable(_assign([TOWN_A, TOWN_B]), NODES, up) == ["00001"]
    assert splittable(_assign([TOWN_B, TOWN_B]), NODES, up) == []       # always together: nothing to split
    # mandal 00002 has no urban people: never listed
    assert "00002" not in splittable(_assign([TOWN_A]), NODES, up)


def test_piece_variants_sum_to_set_share_and_count_people():
    up = node_urban(NODES, UNITS, UNIT_NODE, "urban")
    w = pd.DataFrame({"district_code": "LGD-1", "map_no": [0, 1, 2], "weight": [1.0, 1.0, 2.0]})
    v = piece_variants(_assign([TOWN_A, TOWN_A, TOWN_B]), NODES, up, ["00001"], w)
    sets = v[v["key"] != ""]
    assert len(sets) == 2 and set(sets["mandal_code"]) == {"00001"}
    tot = sum(x["p"] for vl in sets["variants"] for x in json.loads(vl))
    assert abs(tot - 1.0) < 1e-9                                        # every map in exactly one placement
    for r in sets.itertuples():
        su = [x for x in json.loads(r.seat_ur) if x]
        assert sum(x[0] for x in su) == 100 and sum(x[1] for x in su) == 50
    a_row = sets[sets["variants"].map(lambda s_: json.loads(s_)[0]["maps"] == 2)].iloc[0]
    vl = json.loads(a_row["variants"])
    assert len(vl) == 1 and abs(vl[0]["p"] - 0.5) < 1e-9
    seats_u = [i for i, x in enumerate(vl[0]["ur"]) if x and x[0] > 0]
    seats_r = [i for i, x in enumerate(vl[0]["ur"]) if x and x[1] > 0]
    assert len(seats_u) == 1 and len(seats_r) == 1 and seats_u != seats_r  # urban and rural in different seats
    assert vl[0]["u"] == seats_u and vl[0]["r"] == seats_r              # the placement key is stored, not re-inferred
    summ = json.loads(v[v["key"] == ""].iloc[0]["sum"])
    assert summ == {"u": {"1": 1.0}, "r": {"1": 1.0}}
