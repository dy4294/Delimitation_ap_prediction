"""Booth -> 2011 mandal placement and mandal vote shares (mandal_votes.py), on a hand-made example."""
import pandas as pd
import pytest

from delimitation.mandal_votes import coverage, mandal_votes, mkey, place_booths, census_mandals

CENSUS = pd.DataFrame({  # 2011 census units: mandals 00001 'Rampur', 00002 'Sitapur (Urban)', 00003 'Kotha Peta'
    "census_code": [100001, 100002, 800001, 100003], "unit_type": ["Village", "Village", "Town", "Village"],
    "mandal_2011_code": ["00001", "00001", "00002", "00003"],
    "mandal_2011": ["Rampur", "Rampur", "Sitapur (Urban)", "Kotha Peta"], "district_code": 7,
    "population_18plus_2011_est": [100, 100, 600, 200]})
LGD_V = pd.DataFrame({"village_code": [11, 12, 13], "village_census2011_code": [100001, None, 100003],
                      "mandal_code": [501, 501, 503]})
LGD_M = pd.DataFrame({"mandal_code": [501, 502, 503], "mandal_census2011_code": [1, None, None]})
AC_PARTS = pd.DataFrame({"ac_no": [9, 9], "district_code": 7, "mandal_2011_code": ["00001", "00003"],
                         "adults": [300, 100]})
BOOTHS = pd.DataFrame({"year": 2024, "booth_id": ["b1", "b2", "b3", "b4", "b5", "b6", "b7"], "ac_no": [9] * 6 + [99],
                       "mandal": ["x", "x", "x", "Sitapur Urban", "Kotha Peta Mandal", "Nowhere", "Nowhere"]})
PLACE = pd.DataFrame({"booth_id": ["b1", "b2", "b3", "b4", "b5", "b6", "b7"],
                      "unit_type": ["VILLAGE", "VILLAGE", "MANDAL", "TOWN", "UNMATCHED", "UNMATCHED", "UNMATCHED"],
                      "village_code": [11, 12, None, None, None, None, None],
                      "mandal_code": [501, 501, 503, None, None, None, None]})


def test_mkey():
    assert mkey("Sitapur (Urban)") == mkey("Sitapur Urban") == "sitapururban"
    assert mkey("Kotha Peta Mandal") == mkey("Kotha Peta") and mkey(None) == ""


def test_place_booths_each_rule():
    bm = place_booths(BOOTHS, PLACE, LGD_V, LGD_M, CENSUS, AC_PARTS)
    one = bm[bm.weight == 1.0].set_index("booth_id")
    assert one.loc["b1", ["mandal_2011_code", "method"]].tolist() == ["00001", "village"]
    assert one.loc["b2", ["mandal_2011_code", "method"]].tolist() == ["00001", "lgd_mandal"]   # village has no census code
    assert one.loc["b3", ["mandal_2011_code", "method"]].tolist() == ["00003", "lgd_villages"]  # new LGD mandal
    assert one.loc["b4", ["mandal_2011_code", "method"]].tolist() == ["00002", "printed_name"]
    assert one.loc["b5", ["mandal_2011_code", "method"]].tolist() == ["00003", "printed_name"]
    b6 = bm[bm.booth_id == "b6"].set_index("mandal_2011_code")["weight"]
    assert b6.to_dict() == {"00001": 0.75, "00003": 0.25}                                        # ac_spread by adults
    assert bm.loc[bm.booth_id == "b7", "method"].tolist() == ["unplaced"]                        # AC not in the graph
    placed = bm[bm.method != "unplaced"]
    assert placed.groupby("booth_id")["weight"].sum().round(9).eq(1).all()                       # golden rule 6


def test_mandal_votes_and_coverage():
    bm = place_booths(BOOTHS, PLACE, LGD_V, LGD_M, CENSUS, AC_PARTS)
    bv = BOOTHS[["year", "booth_id"]].assign(YSRCP=[40, 10, 5, 30, 0, 20, 9], TDP=[60, 10, 5, 70, 10, 20, 1],
                                            OTHER_PARTIES=0)
    bv["valid_votes"] = bv[["YSRCP", "TDP"]].sum(axis=1)
    mv = mandal_votes(bv, bm, ["YSRCP", "TDP"], census_mandals(CENSUS)).set_index("mandal_code")
    assert mv.loc["00001", "YSRCP"] == pytest.approx(40 + 10 + 0.75 * 20)
    assert mv.loc["00001", "share_YSRCP"] == pytest.approx(65 / 150)       # valid 100 + 20 + 0.75 x 40
    assert mv.loc["00002", "mandal_name"] == "Sitapur (Urban)" and mv.loc["00002", "share_TDP"] == pytest.approx(0.7)
    cov = coverage(bv, bm)[2024]
    assert cov["unplaced"] == pytest.approx(10 / 290 * 100, abs=0.01)       # b7: 10 of 290 valid votes
    assert sum(cov.values()) == pytest.approx(100)
