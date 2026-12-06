"""F12: Monte Carlo seat projections.

For each simulation: draw a statewide swing per party, a regional swing per party,
and seat-level noise (all in log-odds), then the seat winner = highest share.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .votes import from_logratio, to_logratio


@dataclass
class SeatProjection:
    blocs: list[str]
    seats: np.ndarray          # (n_sims, K) seats won per simulation

    def summary(self, majority: int) -> dict[str, dict[str, float]]:
        out = {}
        for k, name in enumerate(self.blocs):
            col = self.seats[:, k]
            out[name] = {
                "mean": float(col.mean()),
                "p05": float(np.percentile(col, 5)),
                "p95": float(np.percentile(col, 95)),
                "p_majority": float((col >= majority).mean()),
            }
        return out


def majority_threshold(total_seats: int) -> int:
    """263 -> 132"""
    return total_seats // 2 + 1


def monte_carlo(
    shares: np.ndarray,
    region_idx: np.ndarray,
    blocs: list[str],
    mean_swing: np.ndarray | None = None,
    national_sd: float = 0.10,
    regional_sd: float = 0.08,
    seat_sd: float = 0.15,
    n_sims: int = 10_000,
    seed: int = 42,
    chunk: int = 1_000,
) -> SeatProjection:
    """F12.
    shares:     (S, K) baseline vote shares per seat (rows sum to 1, last bloc = reference)
    region_idx: (S,) integer region of each seat
    mean_swing: (K,) expected statewide swing in log-odds (e.g. from polls); default 0
    """
    shares = np.asarray(shares, dtype=float)
    S, K = shares.shape
    region_idx = np.asarray(region_idx)
    R = int(region_idx.max()) + 1
    mu = np.zeros(K) if mean_swing is None else np.asarray(mean_swing, dtype=float)
    base = to_logratio(shares)                     # (S, K)
    rng = np.random.default_rng(seed)
    results = np.zeros((n_sims, K), dtype=int)

    for start in range(0, n_sims, chunk):
        n = min(chunk, n_sims - start)
        nat = rng.normal(mu, national_sd, size=(n, 1, K))
        reg = rng.normal(0, regional_sd, size=(n, R, K))[:, region_idx, :]
        noise = rng.normal(0, seat_sd, size=(n, S, K))
        eta = base[None] + nat + reg + noise
        eta[..., -1] = 0.0                         # reference bloc stays at 0
        winners = from_logratio(eta).argmax(axis=-1)          # (n, S)
        results[start:start + n] = np.stack([(winners == k).sum(axis=1) for k in range(K)], axis=1)

    return SeatProjection(blocs=blocs, seats=results)
