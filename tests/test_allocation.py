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


def test_f4_feasible_seat_range():
    from delimitation.allocation import feasible_seat_range, seats_to_feasible
    q = AP_POP_2011 / 263
    assert feasible_seat_range(349_913, q) == (2, 2)            # Polavaram with the transferred villages
    assert feasible_seat_range(310_952, q) is None               # without them: no whole number of seats fits
    assert feasible_seat_range(1_959_544, q) == (10, 11)
    assert seats_to_feasible(2, (2, 2)) == 0
    assert seats_to_feasible(2, (3, 3)) == 1 and seats_to_feasible(12, (10, 11)) == -1
    assert seats_to_feasible(2, None) is None
    with pytest.raises(ValueError):
        feasible_seat_range(100, q, tolerance=1.0)


def test_f4_range_agrees_with_status():
    from delimitation.allocation import feasible_seat_range
    q = AP_POP_2011 / 263
    for pop in (150_000, 349_913, 604_047, 1_422_605, 4_290_589):
        rng = feasible_seat_range(pop, q, 0.10)
        for k in range(1, 30):
            inside = rng is not None and rng[0] <= k <= rng[1]
            assert inside == (feasibility_status(district_deviation(pop, k, q), 0.10, 0.0) != "RED")
