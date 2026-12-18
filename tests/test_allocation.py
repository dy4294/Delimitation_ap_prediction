import pytest

from delimitation.allocation import (
    allocate_seats, district_deviation, feasibility_status, malapportionment,
    new_seats, pc_composition, quota, round_half_up, seat_deviation,
)

AP_POP_2011 = 49_577_103


def test_f1_new_seats_ap():
    assert new_seats(25) == 38
    assert new_seats(175) == 263


def test_f1_builtin_round_pitfall():
    assert round(262.5) == 262          # why we never use built-in round()
    assert round_half_up(262.5) == 263


def test_f1_rounding_modes():
    assert new_seats(175, rounding="floor") == 262
    assert new_seats(175, rounding="ceil") == 263
    with pytest.raises(ValueError):
        new_seats(175, rounding="bankers")


def test_f2_quota():
    assert round(quota(AP_POP_2011, 263)) == 188_506
    assert round(quota(AP_POP_2011, 38)) == 1_304_661
    with pytest.raises(ValueError):
        quota(100, 0)


def test_f3_allocate_sums_and_minimum():
    pops = {"A": 2_000_000, "B": 1_000_000, "C": 50_000, "D": 3_333_333}
    seats = allocate_seats(pops, 30, min_seats=1)
    assert sum(seats.values()) == 30
    assert all(v >= 1 for v in seats.values())
    assert seats["D"] > seats["A"] > seats["B"]


def test_f3_largest_remainder_textbook():
    # entitlements 4.6, 3.3, 2.1 -> floors 4,3,2 (=9), 1 leftover -> A (0.6)
    seats = allocate_seats({"A": 460, "B": 330, "C": 210}, 10, min_seats=0)
    assert seats == {"A": 5, "B": 3, "C": 2}


def test_f4_district_deviation_example():
    q = quota(AP_POP_2011, 263)
    assert district_deviation(2_000_000, 11, q) == pytest.approx(-0.0355, abs=1e-3)
    assert district_deviation(2_000_000, 10, q) == pytest.approx(0.061, abs=1e-3)
    assert feasibility_status(0.061) == "GREEN"
    assert feasibility_status(0.095) == "AMBER"
    assert feasibility_status(0.12) == "RED"


def test_f5_seat_deviation_and_mal():
    assert seat_deviation(108, 100) == pytest.approx(0.08)
    assert malapportionment([100, 100, 100]) == pytest.approx(0.0)
    assert malapportionment([150, 50]) == pytest.approx(0.25)


def test_f6_pc_composition():
    assert pc_composition(263, 38) == {7: 35, 6: 3}
    assert pc_composition(175, 25) == {7: 25, 6: 0}
    with pytest.raises(ValueError):
        pc_composition(300, 38)


def test_f1b_assembly_total_is_a_multiple_of_lok_sabha_seats():
    from delimitation.allocation import assembly_total
    assert assembly_total(175, 38) == 266                    # 262.5 -> 7 x 38 (Delimitation Act 2026 s.8 first proviso)
    assert assembly_total(175, 38, rule="as_is") == 263
    assert pc_composition(266, 38) == {7: 38, 6: 0}


def test_seat_quotas_state_or_district_basis():
    """tolerance_basis: the +/-10% is measured against the state average seat (base) or the district's own (alt_dtol)."""
    from delimitation.allocation import seat_quotas
    pops, seats = {"A": 604047, "B": 300000}, {"A": 3, "B": 2}
    assert seat_quotas(pops, seats, 186380.0, "state") == {"A": 186380.0, "B": 186380.0}
    q = seat_quotas(pops, seats, 186380.0, "district")
    assert q["A"] == pytest.approx(201349) and q["B"] == 150000
    with pytest.raises(ValueError):
        seat_quotas(pops, seats, 1.0, "region")


def test_sample_districts_can_all_meet_the_state_limit():
    """The synthetic sample must be drawable under base (±10% of the state average seat with 266 seats); the map
    tests build seats from it. District 07 was +10.2% after the 263 -> 266 change (fixed 2026-12-12)."""
    from pathlib import Path

    import pandas as pd

    from delimitation.allocation import allocate_seats, quota, seat_totals
    from delimitation.config import load_config
    cfg = load_config()
    d = pd.read_csv(Path(__file__).resolve().parents[1] / "data" / "sample" / "sample_district_population.csv")
    d = d[d["district_map"] == 28]
    ac, _ = seat_totals(cfg, {"id": "base", "census_base": 2011, "district_map": 28})
    q = quota(float(d["population"].sum()), ac)
    seats = allocate_seats(dict(zip(d["district_name"], d["population"])), ac, cfg.rule("min_seats_per_district"))
    worst = max(abs(p / seats[n] / q - 1) for n, p in zip(d["district_name"], d["population"]))
    assert worst <= cfg.rule("tolerance") - 0.02          # with room to spare, so seed maps can be found
