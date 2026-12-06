"""F7-F8: SC/ST reserved seats and women's reservation."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from .allocation import round_half_up


@dataclass
class Seat:
    seat_id: str
    district: str
    population: float
    sc: float
    st: float


# F7 ------------------------------------------------------------------------
def reserved_count(total_seats: int, share: float) -> int:
    """F7: number of reserved seats = round(total x population share).  263 x 0.17 -> 45."""
    return round_half_up(total_seats * share)


def assign_reservation(
    seats: list[Seat], n_sc: int, n_st: int, order: str = "ST_first", district_spread: bool = True
) -> dict[str, str]:
    """F7: pick which seats are reserved. Returns {seat_id: 'SC' | 'ST' | 'GEN'}.

    ST: seats with the highest ST share.  SC: seats with the highest SC share,
    capped per district in proportion to the district's SC population (spread rule),
    then topped up without caps if the caps leave seats unfilled.
    """
    if n_sc + n_st > len(seats):
        raise ValueError("more reserved seats than seats")
    result = {s.seat_id: "GEN" for s in seats}

    def pick_st(pool):
        for s in sorted(pool, key=lambda s: s.st / s.population, reverse=True)[:n_st]:
            result[s.seat_id] = "ST"

    def pick_sc(pool):
        ranked = sorted(pool, key=lambda s: s.sc / s.population, reverse=True)
        chosen: list[Seat] = []
        if district_spread:
            sc_by_d = defaultdict(float)
            for s in seats:
                sc_by_d[s.district] += s.sc
            total_sc = sum(sc_by_d.values())
            cap = {d: max(1, round_half_up(n_sc * v / total_sc)) for d, v in sc_by_d.items()}
            used = defaultdict(int)
            for s in ranked:
                if len(chosen) == n_sc:
                    break
                if used[s.district] < cap[s.district]:
                    chosen.append(s)
                    used[s.district] += 1
        for s in ranked:  # top-up
            if len(chosen) == n_sc:
                break
            if s not in chosen:
                chosen.append(s)
        for s in chosen:
            result[s.seat_id] = "SC"

    if order == "ST_first":
        pick_st(seats)
        pick_sc([s for s in seats if result[s.seat_id] == "GEN"])
    elif order == "SC_first":
        pick_sc(seats)
        pick_st([s for s in seats if result[s.seat_id] == "GEN"])
    else:
        raise ValueError("order must be ST_first or SC_first")
    return result


# F8 ------------------------------------------------------------------------
def women_seat_counts(counts_by_category: dict[str, int], share: float = 1 / 3) -> dict[str, int]:
    """F8: women's seats inside each category (SC, ST, GEN separately)."""
    return {cat: round_half_up(n * share) for cat, n in counts_by_category.items()}


def women_seat_probability(share: float = 1 / 3) -> float:
    """F8: until the selection method is published, every seat has this chance."""
    return share
