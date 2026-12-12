"""T1.1 / T1.2 tests on tiny synthetic LGD and census files."""
import pandas as pd
import pytest

from delimitation.ingest_reference import build_census, build_lgd, name_key


def _write_lgd(bronze):
    d = bronze / "lgd"
    d.mkdir(parents=True)
    pd.DataFrame({"district_code": ["510", "999"], "district_name": ["Srikakulam", "Elsewhere"],
                  "state_code": ["28", "29"], "district_census_2011_code": ["542", "600"]}
                 ).to_parquet(d / "districts.2026-12-05.x.parquet")
    pd.DataFrame({"subdistrict_code": ["1"], "subdistrict_name": ["Ichchapuram"], "district_code": ["510"],
                  "district_name": ["Srikakulam"], "state_code": ["28"], "subdistrict_census_2011_code": ["4801"]}
                 ).to_parquet(d / "subdistricts.2026-12-05.x.parquet")
    pd.DataFrame({"village_code": ["100", "101"], "village_name": ["Muchendra", "Kedaripuram"],
                  "village_status": ["Inhabitant"] * 2, "state_code": ["28"] * 2, "district_code": ["510"] * 2,
                  "district_name": ["Srikakulam"] * 2, "subdistrict_code": ["1"] * 2,
                  "subdistrict_name": ["Ichchapuram"] * 2, "village_census_2011_code": ["580001", "00000"]}
                 ).to_parquet(d / "villages.2026-12-05.x.parquet")
    pd.DataFrame({"assembly_constituency_code": ["3001", "3002"], "assembly_constituency_name": ["Ichchapuram", "Mummidivaram"],
                  "parliament_constituency_code": ["400", "401"], "parliament_constituency_name": ["Srikakulam", "Vizag"],
                  "state_code": ["28", "28"]}).to_parquet(d / "assembly_constituencies.2026-12-05.x.parquet")
    pd.DataFrame({"village_code": ["100", "101"], "village_census_2011_code": ["580001", ""],
                  "subdistrict_code": ["1", "1"], "district_code": ["510", "510"],
                  "assembly_constituency_code": ["3001", "3002"],
                  "assembly_constituency_eci_code": ["120", "62"],            # second code is wrong on purpose
                  "state_code": ["28", "28"]}).to_parquet(d / "constituencies_mapping_pri.2026-12-05.x.parquet")
    pd.DataFrame({"ward_code": ["w1"], "ward_name": ["Ward 1"], "local_body_code": ["9"], "local_body_name": ["Town"],
                  "local_body_type_name": ["Municipality"], "district_code": ["510"],
                  "assembly_constituency_code": ["3001"], "assembly_constituency_eci_code": ["120"],
                  "state_code": ["28"]}).to_parquet(d / "constituencies_mapping_urban.2026-12-05.x.parquet")


def test_name_key_handles_spellings():
    assert name_key("Pithapuram") == name_key("Pitapuram")
    assert name_key("Vijayawada West") != name_key("Vijayawada East")
    assert name_key("Kurupam (ST)") == name_key("Kurupam")


def test_build_lgd_numbers_and_mapping(tmp_path):
    pytest.importorskip("pyarrow")             # writes Parquet
    _write_lgd(tmp_path)
    names = pd.DataFrame({"ac_no": [1, 43], "ac_name": ["Ichchapuram", "Mummidivaram"], "reserved": ["GEN", "GEN"]})
    t = build_lgd(tmp_path, names)
    acs = t["lgd_acs"].set_index("ac_name_lgd")
    assert acs.loc["Ichchapuram", "ac_no"] == 1 and acs.loc["Ichchapuram", "ac_no_source"] == "ECI code - 119"
    assert acs.loc["Mummidivaram", "ac_no"] == 43 and acs.loc["Mummidivaram", "ac_no_source"] == "name match"
    assert len(t["lgd_districts"]) == 1                                     # AP only
    v = t["lgd_villages"].set_index("village_code")
    assert v.loc[100, "village_census2011_code"] == 580001 and pd.isna(v.loc[101, "village_census2011_code"])
    assert t["lgd_village_ac"].set_index("village_code").loc[101, "ac_no"] == 43
    assert t["lgd_ward_ac"]["ac_no"].tolist() == [1]


def test_build_census(tmp_path):
    pyreadr = pytest.importorskip("pyreadr")
    d = tmp_path / "census2011"
    d.mkdir()
    sub = pd.DataFrame({"state_code": [28, 28, 29], "district": ["Srikakulam", "Khammam", "X"],
                        "subdistrict": ["Ichchapuram", "Kunavaram", "Y"], "population": [100.0, 50.0, 1.0],
                        "males": [50.0, 25.0, 1.0], "females": [50.0, 25.0, 0.0], "households": [20.0, 10.0, 1.0]})
    pca = pd.DataFrame({"state_code": [28, 28], "district_code": [542, 541], "district": ["Srikakulam", "Khammam"],
                        "households": [20.0, 10.0], "population": [100.0, 50.0], "males": [50.0, 25.0],
                        "females": [50.0, 25.0], "population_0_6": [10.0, 5.0], "sc_population": [17.0, 8.0],
                        "st_population": [5.0, 20.0], "literate": [60.0, 30.0], "workers": [40.0, 20.0]})
    pyreadr.write_rdata(str(d / "census_subdistricts_2011.rda"), sub, df_name="census_subdistricts_2011")
    pyreadr.write_rdata(str(d / "census_2011_pca.rda"), pca, df_name="census_2011_pca")
    t = build_census(tmp_path)
    dist = t["census2011_districts"].set_index("district_code")
    assert bool(dist.loc[542, "residual_ap"]) and not bool(dist.loc[541, "residual_ap"])
    m = t["census2011_mandals"]
    assert len(m) == 2 and m["khammam"].tolist() == [False, True]
    assert m["district_census2011_code"].tolist() == [542, 541]
