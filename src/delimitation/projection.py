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
