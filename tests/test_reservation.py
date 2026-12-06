from delimitation.reservation import (
    Seat, assign_reservation, reserved_count, women_seat_counts, women_seat_probability,
)


def test_f7_counts_ap_example():
    assert reserved_count(263, 0.17) == 45
    assert reserved_count(263, 0.055) == 14


def _toy_seats():
    # 6 seats across 2 districts
    return [
        Seat("S1", "D1", 100, sc=30, st=1),
        Seat("S2", "D1", 100, sc=28, st=2),
        Seat("S3", "D1", 100, sc=25, st=40),   # tribal seat
        Seat("S4", "D2", 100, sc=20, st=1),
        Seat("S5", "D2", 100, sc=10, st=1),
        Seat("S6", "D2", 100, sc=5, st=1),
    ]


def test_f7_st_first_and_spread():
    res = assign_reservation(_toy_seats(), n_sc=2, n_st=1, order="ST_first", district_spread=True)
    assert res["S3"] == "ST"
    # spread rule: D1 and D2 each get an SC seat instead of S1+S2 both in D1
    assert sorted(k for k, v in res.items() if v == "SC") == ["S1", "S4"]
    assert list(res.values()).count("GEN") == 3


def test_f7_no_spread_picks_highest_share():
    res = assign_reservation(_toy_seats(), n_sc=2, n_st=1, district_spread=False)
    assert sorted(k for k, v in res.items() if v == "SC") == ["S1", "S2"]


def test_f8_women():
    assert women_seat_counts({"SC": 45, "ST": 14, "GEN": 204}) == {"SC": 15, "ST": 5, "GEN": 68}
    assert round(263 / 3) == 88
    assert women_seat_probability() == 1 / 3
