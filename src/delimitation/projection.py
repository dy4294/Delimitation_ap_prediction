"""F15: population projection until Census 2027 figures are published."""
from __future__ import annotations


def annual_growth(p_start: float, p_end: float, years: float) -> float:
    """Compound yearly growth between two counts (e.g. census 2001 -> 2011)."""
    return (p_end / p_start) ** (1 / years) - 1


def blended_growth(g_census: float, g_roll: float, alpha: float = 0.5) -> float:
    """Blend census growth with electoral-roll growth. alpha = weight on census."""
    return alpha * g_census + (1 - alpha) * g_roll


def project(p0: float, growth: float, years: float) -> float:
    """F15: P_t = P_0 x (1 + g)^years.  20 lakh at 1% for 16 years -> ~23.5 lakh."""
    return p0 * (1 + growth) ** years


def integer_total(values, total: int):
    """Round non-negative values to whole numbers that add up to `total` exactly (largest remainder)."""
    import numpy as np

    v = np.asarray(values, dtype=float)
    if (v < 0).any():
        raise ValueError("values must be non-negative")
    scaled = v * (total / v.sum()) if v.sum() > 0 else v
    base = np.floor(scaled).astype(np.int64)
    short = int(total - base.sum())
    if short:
        order = np.argsort(-(scaled - base), kind="stable")[:short]
        base[order] += 1
    return base


def project_units(pop_2011, growth, year: int, state_total: int | None = None, base_year: int = 2011):
    """F15 for many units: each unit grows at its own annual rate, then (optionally) all are scaled so the
    total equals an official state projection. Returns whole numbers.

    pop_2011: populations in the base year; growth: annual rate per unit (same length).
    """
    import numpy as np

    raw = np.array([project(p, g, year - base_year) for p, g in zip(pop_2011, growth)], dtype=float)
    return integer_total(raw, state_total if state_total is not None else int(round(raw.sum())))
