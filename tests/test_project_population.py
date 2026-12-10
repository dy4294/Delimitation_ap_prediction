"""T2.3 tests: F15 for many units, exact state totals, config inputs, scenarios (synthetic data only)."""
import numpy as np
import pandas as pd
import pytest

from delimitation.config import load_config
from delimitation.pipeline import all_scenarios, get_scenario
from delimitation.project_population import district_growth, project
from delimitation.projection import integer_total, project_units

CFG = load_config()


def test_integer_total_exact_and_order_preserving():
    assert integer_total([10.4, 20.4, 30.2], 61).tolist() == [11, 20, 30]   # tie on .4 -> first unit
    assert integer_total([1, 2, 3], 600).tolist() == [100, 200, 300]
    with pytest.raises(ValueError):
        integer_total([-1, 2], 1)


def test_project_units_growth_and_raking():
    raw = project_units([1000, 1000], [0.01, 0.0], 2026)                 # no state target: plain F15
    assert raw[0] == round(1000 * 1.01 ** 15) and raw[1] == 1000
    raked = project_units([1000, 1000], [0.01, 0.0], 2026, state_total=2500)
    assert raked.sum() == 2500 and raked[0] > raked[1]                    # faster grower keeps a bigger share


def test_config_a02_is_consistent():
    a02 = CFG.rule("census_district_population_a02")
    thirteen = [str(c) for c in range(542, 555)]
    assert sum(a02["2011"][d] for d in thirteen) == 49_386_799
    assert sum(a02["2001"][d] for d in thirteen) == 45_222_736
    proj = CFG.rule("state_population_projection_1march")
    assert proj[2011] == 49_577_000                                       # Technical Group base = present-day AP
    g = district_growth(CFG, ["552", "546"])
    assert g["552"] > g["546"] > 0                                       # Kurnool grew faster than West Godavari


def test_project_on_synthetic_villages_hits_official_totals():
    rows = []
    for dist, pop in (("546", 3936966), ("552", 4053463)):               # put each whole district in one village
        rows.append({"unit_id": f"x_{dist}", "district_2011_code": dist, "district_2011": "West Godavari"
                     if dist == "546" else "Kurnool", "district_code": int(dist), "district_current":
                     "WG" if dist == "546" else "KNL", "mandal_2011_code": dist + "00",
                     "total_population": pop, "sc_population": pop // 5, "st_population": pop // 50})
    v = pd.DataFrame(rows)
    a02 = {"2001": {"546": 3803517, "552": 3529494}, "2011": {"546": 3936966, "552": 4053463}}
    up, dp, checks = project(v, CFG, a02)
    for y in CFG.rule("projection_years"):
        assert up[up.year == y].population_projected.sum() == CFG.rule("state_population_projection_1march")[y]
    d = dp[(dp.district_map == 28) & (dp.census_base == 2026)].set_index("district_name")["population"]
    assert d["KNL"] / d["WG"] > 4053463 / 3936966                        # Kurnool's share rises
    assert set(dp.census_base) == set(CFG.rule("projection_years"))


def test_project_refuses_villages_that_disagree_with_config():
    v = pd.DataFrame([{"unit_id": "a", "district_2011_code": "546", "district_2011": "West Godavari",
                       "district_code": 1, "district_current": "WG", "mandal_2011_code": "00001",
                       "total_population": 5, "sc_population": 0, "st_population": 0}])
    with pytest.raises(ValueError, match="disagree"):
        project(v, CFG)


def test_projection_scenarios_are_known():
    ids = {s["id"] for s in all_scenarios(CFG)}
    assert {"base", "alt_13d", "proj_2026", "proj_2029"} <= ids
    assert get_scenario(CFG, "proj_2026")["census_base"] == 2026
    assert np.isclose(get_scenario(CFG, "proj_2029")["tolerance"], 0.10)
