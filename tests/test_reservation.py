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


# T3.5 ---------------------------------------------------------------------
def test_reservation_plan_ap_2011_present_day():
    """Present-day AP incl. the 2014 Khammam transfer: SC 17.08%, ST 5.53% -> 45 SC / 15 ST of 263; 6 / 2 of 38."""
    from delimitation.reservation import reservation_plan
    ac = reservation_plan(1_000_000, 170_830, 55_270, 263, 0.3333)
    assert ac["counts"] == {"SC": 45, "ST": 15, "GEN": 203}
    assert ac["women"] == {"SC": 15, "ST": 5, "GEN": 68}
    pc = reservation_plan(1_000_000, 170_830, 55_270, 38, 0.3333)
    assert pc["counts"] == {"SC": 6, "ST": 2, "GEN": 30} and pc["women"] == {"SC": 2, "ST": 1, "GEN": 10}
    assert abs(pc["women_probability"]["ST"] - 0.5) < 1e-9


def test_reserve_table_matches_assign_reservation():
    import pandas as pd
    from delimitation.reservation import reserve_table
    seats = _toy_seats()
    df = pd.DataFrame([{"seat_id": s.seat_id, "district": s.district, "population": s.population,
                        "sc": s.sc, "st": s.st} for s in seats])
    out = reserve_table(df, 2, 1, "ST_first", True)
    assert dict(zip(out.seat_id, out.category)) == assign_reservation(seats, 2, 1, "ST_first", True)
    assert (out.category == "SC").sum() == 2 and (out.category == "ST").sum() == 1
    assert abs(out.sc_share.iloc[0] - 0.30) < 1e-9
