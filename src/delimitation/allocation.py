"""F1-F6: seat totals, quota, district allocation, feasibility, deviation, PC composition."""
from __future__ import annotations

import math
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal

_MODES = {"half_up": ROUND_HALF_UP, "ceil": ROUND_CEILING, "floor": ROUND_FLOOR}


def round_half_up(x: float) -> int:
    """School rounding: 0.5 always goes up. Use this, never built-in round()."""
    return int(Decimal(str(x)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


# F1 ------------------------------------------------------------------------
def new_seats(current: int, factor: float = 1.5, rounding: str = "half_up") -> int:
    """F1: new seats = rounding(factor x current).  25 -> 38, 175 -> 263 (half_up)."""
    if rounding not in _MODES:
        raise ValueError(f"rounding must be one of {list(_MODES)}")
    value = Decimal(str(current)) * Decimal(str(factor))
    return int(value.quantize(Decimal("1"), rounding=_MODES[rounding]))


def assembly_total(ac_current: int, pc_new: int, factor: float = 1.5, rounding: str = "half_up",
                   rule: str = "nearest_multiple_of_ls") -> int:
    """F1b: new Assembly total. The Delimitation Act 2026 (s.8, first proviso) requires a state's Assembly seats to be
    an integral multiple of its Lok Sabha seats; s.10 (non-obstante) asks for +50%. Read together: 'nearest_multiple_of_ls': the multiple of pc_new nearest
    to factor x current (half up): AP 175 x 1.5 = 262.5 -> 7 x 38 = 266. 'as_is': rounding(factor x current) = 263."""
    raw = Decimal(str(ac_current)) * Decimal(str(factor))
    if rule == "as_is":
        return new_seats(ac_current, factor, rounding)
    if rule != "nearest_multiple_of_ls":
        raise ValueError(f"unknown assembly total rule {rule!r}")
    k = int((raw / Decimal(pc_new)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    return max(1, k) * pc_new


def seat_totals(cfg, scenario: dict | None = None) -> tuple[int, int]:
    """(Assembly seats, Lok Sabha seats) for a scenario, from config rules (scenario values override)."""
    scenario = scenario or {}
    factor = cfg.rule("expansion_factor")
    rounding = scenario.get("rounding", cfg.rule("rounding"))
    pc = new_seats(cfg.rule("seats_ls_current"), factor, rounding)
    rule = scenario.get("ac_total_rule", cfg.rule("ac_total_rule") if "ac_total_rule" in cfg.rules else "as_is")
    return assembly_total(cfg.rule("seats_ac_current"), pc, factor, rounding, rule), pc


# F2 ------------------------------------------------------------------------
def quota(population: float, seats: int) -> float:
    """F2: fair number of people per seat."""
    if seats <= 0:
        raise ValueError("seats must be positive")
    return population / seats


# F3 ------------------------------------------------------------------------
def allocate_seats(pop_by_unit: dict[str, float], total_seats: int, min_seats: int = 1) -> dict[str, int]:
    """F3: largest-remainder (Hamilton) allocation with a minimum per unit.

    1. entitlement = population / quota
    2. each unit gets max(min_seats, floor(entitlement))
    3. leftover seats go to the units furthest below their entitlement;
       if the minimum over-allocated, remove from units furthest above it.
    """
    if not pop_by_unit:
        raise ValueError("no units")
    if min_seats * len(pop_by_unit) > total_seats:
        raise ValueError("minimum seats exceed total seats")
    q = quota(sum(pop_by_unit.values()), total_seats)
    ent = {u: p / q for u, p in pop_by_unit.items()}
    seats = {u: max(min_seats, math.floor(e)) for u, e in ent.items()}

    diff = total_seats - sum(seats.values())
    while diff > 0:
        u = max(ent, key=lambda k: (ent[k] - seats[k], k))
        seats[u] += 1
        diff -= 1
    while diff < 0:
        eligible = [k for k in ent if seats[k] > min_seats]
        u = min(eligible, key=lambda k: (ent[k] - seats[k], k))
        seats[u] -= 1
        diff += 1

    assert sum(seats.values()) == total_seats
    return seats


# F4 ------------------------------------------------------------------------
def district_deviation(district_pop: float, district_seats: int, state_quota: float) -> float:
    """F4: average deviation forced on a district by its whole-number seat count."""
    return (district_pop / district_seats - state_quota) / state_quota


def feasibility_status(deviation: float, tolerance: float = 0.10, amber_margin: float = 0.02) -> str:
    """GREEN = room to draw fair seats, AMBER = tight, RED = cannot meet tolerance."""
    d = abs(deviation)
    if d <= tolerance - amber_margin:
        return "GREEN"
    if d <= tolerance:
        return "AMBER"
    return "RED"


# F5 ------------------------------------------------------------------------
def seat_deviation(seat_pop: float, state_quota: float) -> float:
    """F5: how far one seat is from the fair size (+0.08 = 8% too big)."""
    return (seat_pop - state_quota) / state_quota


def within_tolerance(seat_pop: float, state_quota: float, tolerance: float = 0.10) -> bool:
    return abs(seat_deviation(seat_pop, state_quota)) <= tolerance


def malapportionment(seat_pops: list[float]) -> float:
    """F5 (map score): Samuels-Snyder MAL = 1/2 * sum |seat share - population share|. 0 = perfect."""
    n, total = len(seat_pops), sum(seat_pops)
    return 0.5 * sum(abs(1 / n - p / total) for p in seat_pops)


# F6 ------------------------------------------------------------------------
def pc_composition(n_ac: int, n_pc: int, allowed: tuple[int, int] = (6, 7)) -> dict[int, int]:
    """F6: how many PCs hold `small` vs `big` ACs.  263 ACs, 38 PCs -> {7: 35, 6: 3}."""
    small, big = sorted(allowed)
    if small == big:
        if n_ac == small * n_pc:
            return {small: n_pc}
        raise ValueError(f"{n_ac} ACs cannot form {n_pc} PCs of {small}")
    x_big, rem = divmod(n_ac - n_pc * small, big - small)
    if rem != 0 or not 0 <= x_big <= n_pc:
        raise ValueError(f"{n_ac} ACs cannot form {n_pc} PCs of sizes {allowed}")
    return {big: x_big, small: n_pc - x_big}


def seat_quotas(district_pop: dict, seats: dict, state_quota: float, basis: str = "state") -> dict:
    """The seat size each district's +/-tolerance is measured against.

    basis 'state'    -> the state average seat (population / seats) for every district (base; stricter).
    basis 'district' -> each district's own average seat (district population / its seats), as the 2008
                        Delimitation Commission Guidelines word the +/-10% rule (scenario alt_dtol).
    """
    if basis == "state":
        return {c: float(state_quota) for c in seats}
    if basis == "district":
        return {c: float(district_pop[c]) / int(seats[c]) for c in seats}
    raise ValueError(f"tolerance_basis must be 'state' or 'district', not {basis!r}")
