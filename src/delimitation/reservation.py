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
def women_seat_counts(counts_by_category: dict[str, int], share: float = 1 / 3,
                      method: str = "total_then_categories") -> dict[str, int]:
    """F8: women's seats by category (SC, ST, GEN).

    total_then_categories (DA 2026 s.8(c): 'as nearly as may be, one-third' of the TOTAL, including SC/ST women):
      total = round_half_up(all seats x share); SC and ST women = round_half_up(category x share) (Arts 330A(2),
      332A(2); s.8 third proviso: they rotate within SC / ST seats); GEN = total - SC women - ST women.  266 -> 89, 259 -> 86, 37 -> 12.
    per_category: round each category on its own and add up (the rule before 0.25.0; 259 -> 87, 37 -> 13)."""
    if method == "per_category":
        return {cat: round_half_up(n * share) for cat, n in counts_by_category.items()}
    if method != "total_then_categories":
        raise ValueError("method must be total_then_categories or per_category")
    total = round_half_up(sum(counts_by_category.values()) * share)
    out = {cat: round_half_up(n * share) for cat, n in counts_by_category.items() if cat != "GEN"}
    if "GEN" in counts_by_category:
        out["GEN"] = max(0, min(counts_by_category["GEN"], total - sum(out.values())))
    return {cat: out[cat] for cat in counts_by_category}


def women_seat_probability(share: float = 1 / 3) -> float:
    """F8: until the selection method is published, every seat has this chance."""
    return share


# T3.5: reservation on a whole map -------------------------------------------
def reserve_table(seats_df, n_sc: int, n_st: int, order: str, district_spread: bool):
    """F7 on one map. `seats_df` has seat_id, district, population, sc, st (one row per seat).

    Returns a copy with sc_share, st_share and category ('SC' | 'ST' | 'GEN').
    """
    seats = [Seat(r.seat_id, str(r.district), float(r.population), float(r.sc), float(r.st))
             for r in seats_df.itertuples(index=False)]
    cat = assign_reservation(seats, n_sc, n_st, order=order, district_spread=district_spread)
    out = seats_df.copy()
    out["sc_share"] = out["sc"] / out["population"]
    out["st_share"] = out["st"] / out["population"]
    out["category"] = out["seat_id"].map(cat)
    return out


def reservation_plan(population: float, sc: float, st: float, n_seats: int, women_share: float,
                     women_method: str = "total_then_categories") -> dict:
    """F7 + F8 counts for one level (ACs or PCs): reserved seats from the state's SC / ST shares, women's seats
    inside each category, and each category's chance that a seat is a women's seat (method not yet known)."""
    n_sc, n_st = reserved_count(n_seats, sc / population), reserved_count(n_seats, st / population)
    counts = {"SC": n_sc, "ST": n_st, "GEN": n_seats - n_sc - n_st}
    women = women_seat_counts(counts, women_share, women_method)
    return {"sc_share": sc / population, "st_share": st / population, "counts": counts, "women": women,
            "women_probability": {c: (women[c] / n if n else 0.0) for c, n in counts.items()}}
