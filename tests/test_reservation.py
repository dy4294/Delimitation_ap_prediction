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


# Delimitation Act 2026 gap analysis (2026-12-14) ----------------------------
def test_f8_women_one_third_of_the_total_as_nearly_as_may_be():
    """DA 2026 s.8(c): 'as nearly as may be, one-third' of the TOTAL, incl. SC/ST women (inside SC/ST seats)."""
    from delimitation.reservation import reservation_plan
    cases = {266: 89, 263: 88, 262: 87, 259: 86, 38: 13, 37: 12}
    for n, want in cases.items():
        p = reservation_plan(1_000_000, 170_830, 55_270, n, 0.3333)
        assert sum(p["women"].values()) == want, n
        assert p["women"]["SC"] <= p["counts"]["SC"] and p["women"]["ST"] <= p["counts"]["ST"]
    # same counts as the old per-category rule where both are one-third of the total (266, 263, 38)
    for n in (266, 263, 38):
        p = reservation_plan(1_000_000, 170_830, 55_270, n, 0.3333)
        assert women_seat_counts(p["counts"], 0.3333, "per_category") == p["women"]
    # the old rule overshoots at 259 and 37
    p = reservation_plan(1_000_000, 170_830, 55_270, 259, 0.3333)
    assert sum(women_seat_counts(p["counts"], 0.3333, "per_category").values()) == 87


def test_alt_37_scenario_gives_259_assembly_and_44_14_reserved():
    from delimitation.allocation import assembly_total, new_seats
    from delimitation.reservation import reservation_plan
    assert new_seats(25, 1.5, "floor") == 37 and assembly_total(175, 37, 1.5, "floor") == 259
    p = reservation_plan(1_000_000, 170_830, 55_270, 259, 0.3333)
    assert p["counts"] == {"SC": 44, "ST": 14, "GEN": 201}
    assert reservation_plan(1_000_000, 170_830, 55_270, 37, 0.3333)["counts"] == {"SC": 6, "ST": 2, "GEN": 29}


def test_sc_knife_edge_at_17_105_percent():
    """38 x 17.08% = 6.49 SC Lok Sabha seats; from 17.105% it becomes 7 (and 46 SC ACs of 266)."""
    from delimitation.reservation import reserved_count
    assert (reserved_count(38, 0.1708), reserved_count(266, 0.1708)) == (6, 45)
    assert (reserved_count(38, 0.17106), reserved_count(266, 0.17106)) == (7, 46)


def test_sc_pcs_spread_across_main_districts():
    """DA 2026 s.9(1)(c): with spread on, one district cannot take every SC PC even if it has the top SC shares."""
    seats = [Seat(f"P{i}", "D1", 100, 30 - i, 0) for i in range(4)] + \
            [Seat(f"Q{i}", f"D{i + 2}", 100, 20 - i, 0) for i in range(4)]
    spread = assign_reservation(seats, n_sc=3, n_st=0, district_spread=True)
    flat = assign_reservation(seats, n_sc=3, n_st=0, district_spread=False)
    assert sorted(k for k, v in flat.items() if v == "SC") == ["P0", "P1", "P2"]
    sc = [k for k, v in spread.items() if v == "SC"]
    assert len(sc) == 3 and sum(k.startswith("P") for k in sc) < 3
