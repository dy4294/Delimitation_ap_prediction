"""Poll results workbook import (ingest_results.py) on a small hand-made workbook in the same format."""
import pandas as pd
import pytest

from delimitation import ingest_results as R
from delimitation.mandal_votes import census_mandals

BOOTH_COLS = ["Year", "Election", "Constituency (report no.)", "Assembly segment", "Polling station",
              "Village / locality / town", "Polling station name / address", "Location match / review status",
              "Mandal (reported / reference)", "Mandal match status / reference date", "Review issues",
              "Total votes\n(all parties)", "All other parties\n(excl. TDP, YSRCP, INC, JnP)", "TDP\nTelugu Desam",
              "YSRCP\nYuvajana Sramika Rythu Congress Party", "INC\nIndian National Congress",
              "BJP\nBharatiya Janata Party", "JnP\nJanasena Party", "Source PDF", "PDF page",
              "Source row / digital line", "Value source"]


def booth(year, elec, cons, seg, ps, village, mandal, status, other, tdp, ys, inc, bjp, jnp):
    total = other + tdp + ys + inc + jnp
    return [year, elec, cons, seg, ps, village, "x", "s", mandal, status, 0, total, other, tdp, ys, inc, bjp, jnp,
            "f.pdf", 1, 1, "PDF vector text"]


def workbook(tmp_path, rows):
    p = tmp_path / "Total_Results.xlsx"
    totals = pd.DataFrame([[2019, "Assembly", "Rampur", 9, 1000, 100, 400, 450, 50, 20, 0]],
                          columns=["Year", "Election", "Constituency", "Report constituency no.",
                                   "Total votes\n(all parties)", "All other parties", "TDP", "YSRCP", "INC", "BJP",
                                   "JnP"])
    with pd.ExcelWriter(p) as w:
        pd.DataFrame(rows, columns=BOOTH_COLS).to_excel(w, sheet_name="Booth votes", index=False)
        pd.DataFrame([["Constituency party totals"], [None]]).to_excel(w, sheet_name="Party totals", index=False,
                                                                        header=False)
        totals.to_excel(w, sheet_name="Party totals", index=False, startrow=2)
    return p


ROWS = [  # AC 9 = '128 Rampur' in 2014 (united numbering), '9 Rampur' in 2019
    booth(2014, "Assembly", "128 Rampur", "128 Rampur", "15", "Kotha Peta", "Rampur", "Reported in 2014 roll",
          10, 40, 50, 0, 6, 0),
    booth(2014, "Assembly", "128 Rampur", "128 Rampur", "16", "Kotha Peta", "Not verified", "Not verified; x",
          0, 30, 70, 0, 0, 0),
    booth(2019, "Assembly", "9 Rampur", "9 Rampur", "15", "Not verified", "Not verified", "Not verified; x",
          20, 30, 50, 0, 15, 0),
    booth(2019, "Assembly", "9 Rampur", "9 Rampur", "99", "Not verified", "Not verified", "Not verified; x",
          0, 50, 50, 0, 0, 0),
]
CENSUS = pd.DataFrame({"unit_id": ["u1", "u2"], "census_code": [1, 2], "unit_type": "Village",
                       "village_town_name": ["Rampur", "Kotha Peta"], "mandal_2011_code": ["00001", "00002"],
                       "mandal_2011": ["Rampur", "Kotha Peta"], "district_code": 7,
                       "population_18plus_2011_est": [300, 100]})
UNIT_NODE = pd.DataFrame({"unit_id": ["u1", "u2"], "node_id": ["n1", "n2"]})
NODES = pd.DataFrame({"node_id": ["n1", "n2"], "ac_2008_no": [9, 9], "district_code": 7,
                      "mandal_2011_code": ["00001", "00002"], "population_18plus_2011_est": [300, 100]})


def test_read_booths_numbering_and_bjp_inside_other(tmp_path):
    b = R.read_booths(workbook(tmp_path, ROWS))
    assert b["ac_no"].tolist() == [9, 9, 9, 9]                         # 2014: 128 - 119; 2019 kept
    r = b.iloc[0]
    assert (r.BJP, r.OTHER_PARTIES, r.valid_votes) == (6, 4, 100)       # BJP taken out of 'All other parties'
    assert r[["TDP", "YSRCP", "JSP", "BJP", "INC", "OTHER_PARTIES"]].sum() == r.valid_votes
    assert b["mandal_usable"].tolist() == [True, False, False, False]
    assert b["booth_id"].is_unique
    t = R.read_totals(workbook(tmp_path, ROWS)).iloc[0]
    assert t.ac_no == 9 and t.OTHER_PARTIES == 80 and t.valid_votes == 1000


def test_totals_that_do_not_add_up_are_rejected(tmp_path):
    bad = [list(ROWS[0])]
    bad[0][11] += 1                                                     # total one vote off
    with pytest.raises(ValueError, match="Total votes"):
        R.read_booths(workbook(tmp_path, bad))


def test_place_rules_and_votes_by_election(tmp_path):
    b = R.read_booths(workbook(tmp_path, ROWS))
    placed = R.place(b, CENSUS, UNIT_NODE, NODES)
    by = placed.merge(b[["booth_id", "year", "ps"]], on=["booth_id", "year"])

    def one(y, ps):
        return by[(by.year == y) & (by.ps == ps)]
    assert one(2014, "15")[["mandal_2011_code", "method"]].iloc[0].tolist() == ["00001", "reported_mandal"]
    assert one(2014, "16")[["mandal_2011_code", "method"]].iloc[0].tolist() == ["00002", "village_name"]
    assert one(2019, "15")[["mandal_2011_code", "method"]].iloc[0].tolist() == ["00001", "ps_carryover"]
    spread = one(2019, "99").set_index("mandal_2011_code")["weight"]
    assert spread.to_dict() == {"00001": 0.75, "00002": 0.25}           # by adults
    assert placed.groupby("booth_id")["weight"].sum().round(9).eq(1).all()
    mv = R.mandal_votes(b, placed, census_mandals(CENSUS)).set_index(["year", "election", "mandal_code"])
    assert mv.loc[(2019, "Assembly", "00001"), "valid_votes"] == pytest.approx(100 + 0.75 * 100)
    assert mv.loc[(2019, "Assembly", "00001"), "share_placed_by_name"] == pytest.approx(100 / 175)
    assert mv.loc[(2014, "Assembly", "00002"), "share_YSRCP"] == pytest.approx(0.7)


def test_qa_flags_swapped_columns_and_totals_fill_in(tmp_path):
    b = R.read_booths(workbook(tmp_path, ROWS))
    t = R.read_totals(workbook(tmp_path, ROWS))
    qa = R.qa_table(b, t, 0.10).set_index(["year", "election", "report_no"])
    assert not qa.loc[(2019, "Assembly", 9), "flagged"]                       # booths agree with the total
    swapped = b.copy()
    m = swapped["year"] == 2019
    swapped.loc[m, ["TDP", "YSRCP"]] = swapped.loc[m, ["YSRCP", "TDP"]].to_numpy()   # columns swapped
    swapped.loc[m, "YSRCP"] = 0
    swapped.loc[m, "TDP"] = swapped.loc[m, "valid_votes"] - swapped.loc[m, ["JSP", "BJP", "INC", "OTHER_PARTIES"]].sum(axis=1)
    qa2 = R.qa_table(swapped, t, 0.10)
    row = qa2[(qa2.year == 2019) & (qa2.report_no == 9)].iloc[0]
    assert row["flagged"] and row["max_share_gap"] > 0.4
    tb = R.total_booths(swapped, t, qa2)
    assert tb["booth_id"].tolist() == ["2019-A-TOTAL-9"] and tb["valid_votes"].iloc[0] == 1000
    assert tb[["TDP", "YSRCP", "JSP", "BJP", "INC", "OTHER_PARTIES"]].sum(axis=1).iloc[0] == 1000


def test_zero_for_everywhere_party_is_an_error_only_when_other_is_large():
    t = pd.DataFrame({"year": 2014, "election": "Assembly", "constituency": ["A", "B", "C", "D"],
                      "TDP": [40, 40, 40, 40], "YSRCP": [50, 50, 0, 50], "JSP": 0, "BJP": 0,
                      "INC": [5, 5, 5, 0], "OTHER_PARTIES": [5, 5, 55, 10], "valid_votes": 100})
    bad = R.bad_totals(t, 0.70, 0.25).tolist()
    assert bad == [False, False, True, False]        # C: YSRCP filed under 'other'; D: INC simply did not stand


def test_city_constituency_votes_go_to_the_city_wards_by_ward_share():
    """A city split into ward blocks has no constituency on its blocks; LGD's ward lists (united-AP numbers
    120-294) give each constituency its share of the city's adults."""
    from delimitation.ingest_results import city_ac_parts
    nodes = pd.DataFrame({"node_id": ["W1", "W2", "W3", "V"], "district_code": [5] * 4,
                          "mandal_2011_code": ["01001", "01001", "01002", "01003"],
                          "population_18plus_2011_est": [100.0, 100.0, 200.0, 50.0]})
    ward = pd.DataFrame({"ward_id": [1, 2, 3], "parent_unit_id": ["t1", "t1", "t1"], "node_id": ["W1", "W2", "W3"]})
    urban_now = pd.DataFrame({"unit_id": ["t1", "v1"], "ulb_code": ["77", None]})
    lw = pd.DataFrame({"state_code": [28] * 4 + [9], "local_body_code": [77, 77, 77, 77, 77],
                       "assembly_constituency_eci_code": [140, 140, 141, 141, 999]})     # 140 -> AC 21, 141 -> 22
    p = city_ac_parts(nodes, ward, urban_now, lw)
    s = p.groupby("ac_no")["adults"].sum()
    assert set(s.index) == {21, 22} and abs(s[21] - 200) < 1e-9 and abs(s[22] - 200) < 1e-9   # 400 adults, half each
    assert abs(p["adults"].sum() - 400) < 1e-9                              # the city's adults, no more
    m = p.groupby("mandal_2011_code")["adults"].sum()
    assert abs(m["01001"] - 200) < 1e-9 and abs(m["01002"] - 200) < 1e-9 and "01003" not in m


def test_city_votes_ignore_lgd_rows_that_put_wards_in_a_far_constituency():
    from delimitation.ingest_results import city_ac_parts
    nodes = pd.DataFrame({"node_id": ["W1", "W2"], "district_code": [5, 5], "mandal_2011_code": ["01001", "01001"],
                          "population_18plus_2011_est": [100.0, 100.0], "x": [83.3, 83.3], "y": [17.7, 17.7]})
    ward = pd.DataFrame({"ward_id": [1, 2], "parent_unit_id": ["t1", "t1"], "node_id": ["W1", "W2"]})
    un = pd.DataFrame({"unit_id": ["t1"], "ulb_code": ["77"]})
    lw = pd.DataFrame({"state_code": [28] * 4, "local_body_code": [77] * 4,
                       "assembly_constituency_eci_code": [140, 140, 140, 199]})       # 199 -> AC 80, 350 km away
    ac_xy = {21: (83.3, 17.72), 80: (80.62, 16.51)}
    p = city_ac_parts(nodes, ward, un, lw, ac_xy, 40)
    assert set(p["ac_no"]) == {21} and abs(p["adults"].sum() - 200) < 1e-9
    assert set(city_ac_parts(nodes, ward, un, lw)["ac_no"]) == {21, 80}               # without the check: both
