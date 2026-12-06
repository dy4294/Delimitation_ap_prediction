import numpy as np
import pytest

from delimitation.config import load_config
from delimitation.effects import ensemble_percentile, incumbent_high_impact, map_effect, overlap_score
from delimitation.ensemble import gelman_rubin
from delimitation.projection import annual_growth, blended_growth, project


def test_f13_map_effect():
    ens = np.array([148, 150, 150, 152, 149, 151, 150])
    assert map_effect(160, ens) == 10
    assert ensemble_percentile(160, ens) == 100.0


def test_f14_overlap_example():
    assert overlap_score(1.5, 2.0, 1.9) == pytest.approx(0.625)
    assert incumbent_high_impact(0.625, False) is False
    assert incumbent_high_impact(0.4, False) is True
    assert incumbent_high_impact(0.9, True) is True


def test_f15_projection():
    assert project(20, 0.01, 16) == pytest.approx(23.46, abs=0.01)
    assert annual_growth(100, 121, 2) == pytest.approx(0.10)
    assert blended_growth(0.01, 0.02, 0.5) == pytest.approx(0.015)


def test_rhat_identical_chains_close_to_one():
    rng = np.random.default_rng(0)
    chains = [rng.normal(0, 1, 2000).tolist() for _ in range(4)]
    assert gelman_rubin(chains) < 1.05


def test_config_loads_and_flags_assumptions():
    cfg = load_config()
    assert cfg.rule("seats_ls_current") == 25
    assert cfg.rule("expansion_factor") == 1.5
    assert any(r.name == "tolerance" for r in cfg.assumptions())
    assert cfg.blocs[-1] == "OTHERS"
