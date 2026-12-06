"""T1.3 tests: new-district matching, transferred mandals, district totals for both maps."""
import pandas as pd
import pytest

from delimitation.ingest_census_mandal import (attach_lgd_districts, district_key, district_population,
                                               transferred_rows)

LGD_D = pd.DataFrame({"district_code": [745, 747, 791, 748], "district_name":
                      ["Alluri Sitharama Raju", "Dr. B.R. Ambedkar Konaseema", "Polavaram", "Eluru"]})


def test_district_key_matches_variants():
    assert district_key("Dr. B.R. Ambedkar Konaseema") == district_key("Ambedkar Konaseema")
    assert district_key("Y.S.R. Kadapa") == district_key("YSR Kadapa")


def test_attach_lgd_districts_and_unknown_name_fails():
    df = pd.DataFrame({"new_district_name": ["Polavaram", "Dr. B.R. Ambedkar Konaseema"]})
    out = attach_lgd_districts(df.copy(), LGD_D)
    assert out["district_code"].tolist() == [791, 747]
    with pytest.raises(ValueError, match="not found"):
        attach_lgd_districts(pd.DataFrame({"new_district_name": ["Atlantis"]}), LGD_D)


def test_transferred_rows_population_only():
    cen = pd.DataFrame({"mandal_name_2011": ["Kunavaram", "Chintur", "Vararamachandrapuram", "Velairpadu", "Kukunoor"],
                        "population": [26245, 40725, 25597, 22882, 28392], "households": [1, 1, 1, 1, 1],
                        "males": [1, 1, 1, 1, 1], "females": [1, 1, 1, 1, 1], "khammam": [True] * 5})
    lgd_m = pd.DataFrame({"mandal_census2011_code": [4731, 4732, 4733, 4734, 4735],
                          "mandal_name": ["Kunavaram", "Chinturu", "Vararamachandrapuram", "Velairpadu", "Kukunoor"],
                          "district_name": ["Polavaram", "Polavaram", "Polavaram", "Eluru", "Eluru"]})
    t = transferred_rows(cen, lgd_m, LGD_D)
    assert t["population"].sum() == 143841
    assert t["sc"].isna().all() and t["st"].isna().all()                  # SC/ST unknown, not zero
    assert t.groupby("old_district")["population"].sum().to_dict() == {"East Godavari": 92567, "West Godavari": 51274}


def test_district_population_both_maps_same_total():
    m = pd.DataFrame({"old_district": ["East Godavari", "East Godavari", "West Godavari"],
                      "district_code": [747, 791, 748], "district_name": ["Konaseema", "Polavaram", "Eluru"],
                      "mandal_census2011_code": [1, 4731, 2], "population": pd.array([100, 50, 80], "Int64"),
                      "sc": pd.array([10, pd.NA, 8], "Int64"), "st": pd.array([1, pd.NA, 2], "Int64")})
    dp = district_population(m)
    tot = dp.groupby("district_map")["population"].sum()
    assert tot[28] == tot[13] == 230
    pol = dp[(dp.district_map == 28) & (dp.district_name == "Polavaram")].iloc[0]
    assert pol["population_without_scst"] == 50
    assert set(dp["district_code"].str[:4]) == {"LGD-", "C11-"}
