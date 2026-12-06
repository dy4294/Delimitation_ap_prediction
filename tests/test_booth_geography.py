"""T1.7 tests: each matching step, and that booths never match places outside their own AC."""
import pandas as pd

from delimitation.booth_geography import clean_name, hamlet_parent, match_booths


def _places():
    villages = pd.DataFrame({"ac_no": [1, 1, 1, 2], "village_code": [10, 11, 12, 20],
                             "village_name": ["Mogili", "Janapadu", "Kedaripuram", "Mogili"], "mandal_code": [100, 100, 100, 200]})
    towns = pd.DataFrame({"ac_no": [1], "local_body_code": [900], "local_body_name": ["Nellore Municipal Corporation"]})
    mandals = pd.DataFrame({"ac_no": [1, 2], "mandal_code": [100, 200], "mandal_name": ["Bangarupalem", "Other"]})
    for df, col in ((villages, "village_name"), (towns, "local_body_name"), (mandals, "mandal_name")):
        df["key"] = df[col].map(clean_name)
    return villages, towns, mandals


def _booths(rows):
    return pd.DataFrame(rows, columns=["year", "booth_id", "ac_no", "ps_num", "village", "mandal"])


def test_clean_and_hamlet():
    assert clean_name("Sullurupeta Ward-12") == clean_name("Sullurupeta")
    assert clean_name("Not verified") == ""
    assert hamlet_parent("Mitttoor H/O Mogili") == clean_name("Mogili")
    assert hamlet_parent("Mogili") == ""


def test_each_step():
    v, t, m = _places()
    b = _booths([
        (2024, "b1", 1, 1, "MOGILI", "x"),                 # exact
        (2024, "b2", 1, 2, "Mitttoor H/O Mogili", "x"),    # hamlet
        (2024, "b3", 1, 3, "Nellore", "x"),                # town (prefix of official name)
        (2024, "b4", 1, 4, "Jaanpadu", "x"),               # fuzzy
        (2024, "b5", 1, 5, None, "x"),                     # neighbour (b4 and b6 both Janapadu)
        (2024, "b6", 1, 6, "Janapadu", "x"),
        (2024, "b7", 1, 7, "Somewhere", "Bangarupalem"),   # mandal fallback
        (2024, "b8", 1, 9, "Nowhere", "Unknown"),          # unmatched
    ])
    out = match_booths(b, v, t, m).set_index("booth_id")
    assert out.loc["b1", "method"] == "exact" and out.loc["b1", "village_code"] == 10
    assert out.loc["b2", "method"] == "hamlet" and out.loc["b2", "village_code"] == 10
    assert out.loc["b3", "unit_type"] == "TOWN" and out.loc["b3", "local_body_code"] == 900
    assert out.loc["b4", "method"] == "fuzzy" and out.loc["b4", "village_code"] == 11
    assert out.loc["b5", "method"] == "neighbour" and out.loc["b5", "village_code"] == 11
    assert out.loc["b7", "unit_type"] == "MANDAL" and out.loc["b7", "mandal_code"] == 100
    assert out.loc["b8", "unit_type"] == "UNMATCHED"
    assert out.loc["b1", "mandal_code"] == 100                # village matches also carry their mandal


def test_never_matches_outside_own_ac():
    v, t, m = _places()
    out = match_booths(_booths([(2024, "b1", 2, 1, "Mogili", "x")]), v, t, m)
    assert out.iloc[0]["village_code"] == 20                  # AC 2's Mogili, not AC 1's
