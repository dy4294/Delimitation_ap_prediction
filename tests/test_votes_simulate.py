import numpy as np
import pytest

from delimitation.simulate import majority_threshold, monte_carlo
from delimitation.votes import alliance_vote, apply_swing


def test_f10_alliance():
    assert alliance_vote(40, [8, 3], 0.9) == pytest.approx(49.9)


def test_f11_swing_doc_example():
    out = apply_swing(np.array([0.55, 0.40, 0.05]), np.array([-0.1, 0.0, 0.0]))
    assert out.sum() == pytest.approx(1.0)
    assert out[0] == pytest.approx(0.525, abs=1e-3)
    assert out[1] == pytest.approx(0.422, abs=1e-3)


def test_f11_never_negative():
    out = apply_swing(np.array([0.02, 0.9, 0.08]), np.array([-5.0, 0.0, 0.0]))
    assert (out > 0).all() and out.sum() == pytest.approx(1.0)


def test_f12_monte_carlo():
    rng = np.random.default_rng(0)
    S = 263
    nda = rng.uniform(0.45, 0.6, S)
    ysr = 0.95 - nda
    shares = np.column_stack([nda, ysr, np.full(S, 0.05)])
    regions = rng.integers(0, 5, S)
    proj = monte_carlo(shares, regions, ["NDA", "YSRCP", "OTH"], n_sims=500, seed=1)
    assert (proj.seats.sum(axis=1) == S).all()
    summ = proj.summary(majority_threshold(S))
    assert majority_threshold(263) == 132
    assert summ["NDA"]["mean"] > summ["YSRCP"]["mean"]
    assert 0 <= summ["NDA"]["p_majority"] <= 1
    assert summ["NDA"]["p05"] <= summ["NDA"]["mean"] <= summ["NDA"]["p95"]
    # reproducible
    again = monte_carlo(shares, regions, ["NDA", "YSRCP", "OTH"], n_sims=500, seed=1)
    assert (again.seats == proj.seats).all()
