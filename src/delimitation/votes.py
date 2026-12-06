"""F10-F11: alliance vote transfer and log-ratio swing."""
from __future__ import annotations

import numpy as np

EPS = 1e-6


# F10 -----------------------------------------------------------------------
def alliance_vote(lead: float, partners: list[float], transfer_efficiency: float = 0.9) -> float:
    """F10: lead party + efficiency x partners.  40 + 0.9 x (8 + 3) = 49.9"""
    return lead + transfer_efficiency * sum(partners)


# F11 -----------------------------------------------------------------------
def to_logratio(shares: np.ndarray) -> np.ndarray:
    """Shares -> log-odds against the LAST party (reference). Works on (..., K) arrays."""
    s = np.clip(np.asarray(shares, dtype=float), EPS, None)
    s = s / s.sum(axis=-1, keepdims=True)
    return np.log(s / s[..., -1:])


def from_logratio(eta: np.ndarray) -> np.ndarray:
    """Log-odds -> shares that are positive and sum to 1 (softmax)."""
    e = np.exp(eta - eta.max(axis=-1, keepdims=True))
    return e / e.sum(axis=-1, keepdims=True)


def apply_swing(shares: np.ndarray, swing: np.ndarray) -> np.ndarray:
    """F11: add swing in log-odds space, convert back. Shares never go negative.

    swing has the same last dimension as shares; the reference (last) entry is ignored.
    Example: [0.55, 0.40, 0.05] with swing [-0.1, 0, 0] -> [0.525, 0.422, 0.053]
    """
    swing = np.array(swing, dtype=float)
    swing[..., -1] = 0.0
    return from_logratio(to_logratio(shares) + swing)
