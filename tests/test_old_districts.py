"""The 13 districts before 2022 as geography version geo13 (scenario alt_13d)."""
import pandas as pd
import pytest

from delimitation.old_districts import build_old_districts, mandal_old_district

UNITS = pd.DataFrame({
    "mandal_2011_code": [1, 1, 2, 3, 4],
    "district_2011_code": [545, 545, 546, 547, 999],
    "district_2011": ["East Godavari", "East Godavari", "West Godavari", "Krishna", "Khammam"],
    "total_population": [100, 50, 200, 300, 40],
})
KHAMMAM = {4: "West Godavari"}


def test_mandal_old_district_moves_khammam_mandals():
    m, names = mandal_old_district(UNITS, KHAMMAM)
    assert m["00001"] == 545 and m["00002"] == 546 and m["00004"] == 546
    assert names == {545: "East Godavari", 546: "West Godavari", 547: "Krishna"}


def test_khammam_mandal_without_config_is_an_error():
    with pytest.raises(ValueError, match="Khammam"):
        mandal_old_district(UNITS, {})


def _silver(tmp_path, pops):
    s = tmp_path / "silver"; (s / "geo2").mkdir(parents=True)
    UNITS.to_parquet(s / "census2011_village_pca.parquet", index=False)
    pd.DataFrame({"node_id": ["a", "b", "c", "d", "e"], "mandal_2011_code": [1, 1, 2, 3, 4],
                  "district_code": [9, 9, 8, 7, 8], "district_current": ["x"] * 5,
                  "total_population": [100, 50, 200, 300, 40]}).to_parquet(s / "geo2" / "graph_nodes.parquet")
    pd.DataFrame({"mandal_2011_code": [1, 4], "district_code": [9, None]}).to_parquet(s / "geo2" / "map_villages.parquet")
    pd.DataFrame({"district_map": [28, 13, 13, 13], "district_code": ["LGD-1", "C-545", "C-546", "C-547"],
                  "population": [690] + pops}).to_parquet(s / "district_population.parquet")
    return tmp_path


def test_build_writes_geo13_and_checks_totals(tmp_path):
    d = _silver(tmp_path, [150, 240, 300])
    checks = build_old_districts(d, KHAMMAM)
    assert checks["districts"] == 3 and checks["population"] == 690
    g = pd.read_parquet(d / "silver" / "geo13" / "graph_nodes.parquet")
    assert g.set_index("node_id")["district_code"].to_dict() == {"a": 545, "b": 545, "c": 546, "d": 547, "e": 546}
    assert set(g["district_current"]) == {"East Godavari", "West Godavari", "Krishna"}
    v = pd.read_parquet(d / "silver" / "geo13" / "map_villages.parquet")
    assert v["district_code"].iloc[0] == 545 and pd.isna(v["district_code"].iloc[1])   # towns keep no district
    dp = pd.read_parquet(d / "silver" / "geo13" / "district_population.parquet")
    assert sorted(dp.loc[dp["district_map"] == 13, "district_code"]) == ["LGD-545", "LGD-546", "LGD-547"]
    assert (dp["district_map"] == 28).sum() == 1
    # the source version is not touched
    assert set(pd.read_parquet(d / "silver" / "geo2" / "graph_nodes.parquet")["district_code"]) == {7, 8, 9}


def test_build_refuses_wrong_census_totals(tmp_path):
    d = _silver(tmp_path, [150, 200, 300])     # West Godavari should be 240 with the Khammam mandal
    with pytest.raises(AssertionError, match="Census 2011"):
        build_old_districts(d, KHAMMAM)
