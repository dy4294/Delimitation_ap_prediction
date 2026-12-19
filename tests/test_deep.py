"""Deep runs and set coverage (src/delimitation/deep.py)."""
import json

import pandas as pd

import numpy as np

from delimitation.deep import (chain_bootstrap, chao1_needed_maps, coverage_report, deep_jobs, discovery_curve,
                               families, good_turing, indicator_rhat, null_tv, run_counts, split_rhat)


def test_good_turing_and_chao1():
    g = good_turing([1] * 24 + [2] * 3 + [3, 4, 5, 8])      # Srikakulam's quick run: 31 sets in 50 maps
    assert (g["maps"], g["sets"], g["f1"], g["f2"]) == (50, 31, 24, 3)
    assert abs(g["coverage"] - 0.52) < 1e-9
    assert 100 < g["chao1"] < 140                          # far more sets than seen
    full = good_turing([10, 20, 30])                        # every set seen often: nothing missing
    assert full["coverage"] == 1 and full["chao1"] == 3


def test_maps_needed_grows_with_singletons_and_is_zero_when_covered():
    assert chao1_needed_maps([10, 20, 30]) == 0
    few = chao1_needed_maps([1] * 5 + [2] * 5 + [10] * 5)
    many = chao1_needed_maps([1] * 24 + [2] * 3 + [3, 4, 5, 8])
    assert 0 < few < many


def test_coverage_report_chains_and_weights():
    keys = pd.Series({0: 1, 1: 1, 2: 2, 3: 3, 4: 3, 5: 4})          # map -> set
    chains = pd.Series({0: 0, 1: 0, 2: 0, 3: 1, 4: 1, 5: 1})
    w = pd.Series({0: 1.0, 1: 1.0, 2: 2.0, 3: 1.0, 4: 1.0, 5: 4.0})
    r = coverage_report(keys, chains, w)
    assert r["chains"] == 2 and r["sets_in_every_chain"] == 0 and abs(r["tv_max"] - 1) < 1e-9   # chains share nothing
    assert abs(r["sop_mass_seen_once"] - 6 / 10) < 1e-9                                # sets 2 and 4 seen once
    same = coverage_report(pd.Series({0: 1, 1: 2, 2: 1, 3: 2}), pd.Series({0: 0, 1: 0, 2: 1, 3: 1}))
    assert same["tv_max"] == 0 and same["sets_in_every_chain"] == 2
    pc = json.loads(r["per_chain"])
    assert pc["0"]["maps"] == 3 and pc["1"]["sets"] == 2


def test_discovery_curve_is_monotone():
    keys = pd.Series({i: i % 7 for i in range(100)})
    c = discovery_curve(keys, pd.Series({i: i for i in range(100)}), points=10)
    assert c["sets_seen"].is_monotonic_increasing and c["sets_seen"].iloc[-1] == 7 and c["maps"].iloc[-1] == 100


def test_families_join_one_boundary_move():
    # a family = sets equal except in two seats (mandals moved between two neighbouring seats only)
    def row(o, groups):
        return {"option": o, "seats": json.dumps([{"codes": g} for g in groups])}
    sets = pd.DataFrame([row(1, ["a;b", "c;d", "e;f"]),
                         row(2, ["a;b", "c", "d;e;f"]),          # moved d between two seats: family of 1
                         row(3, ["a", "b;c", "d;e;f"]),          # one move from 2 but three seats from 1: no chaining
                         row(4, ["a;c", "b;e", "d;f"])])         # all three seats differ from 1 and 2: own family
    f = families(sets)
    assert f[1] == 1 and f[2] == 1 and f[3] == 3 and f[4] == 4


def test_deep_jobs_one_chain_each_with_own_seed():
    js = deep_jobs({"district": "LGD-1", "chains": 4, "steps": 10, "keep": 50, "seed": 42}, 5, 300, 42)
    assert len(js) == 5 and all(j["chains"] == 1 and j["steps"] == 300 for j in js)
    assert len({j["seed"] for j in js}) == 5 and [j["chain_id"] for j in js] == list(range(5))


def test_run_counts_collapse_repeats_within_a_chain():
    lab = pd.Series({0: "x", 1: "x", 2: "y", 3: "x", 4: "x", 5: "x"})
    ch = pd.Series({0: 0, 1: 0, 2: 0, 3: 0, 4: 1, 5: 1})
    rc = sorted(run_counts(lab, ch, pd.Series({i: i for i in range(6)})))
    assert rc == [1, 3]                       # x: runs [0-1], [3], chain 1 [4-5]; y: [2]
    r = coverage_report(lab, ch, order=pd.Series({i: i for i in range(6)}))
    assert r["runs"] == 4 and r["coverage_runs"] == 0.75


def test_null_tv_is_large_for_small_chains_and_agreement_is_judged_against_it():
    rng = np.random.default_rng(1)
    lab = pd.Series(rng.integers(0, 40, 240))            # 40 equally likely labels, independent draws
    ch = pd.Series(np.repeat(np.arange(6), 40))
    nt = null_tv(lab, ch, shuffles=10)
    assert 0.3 < nt < 0.9                                 # chance alone gives a big difference at 40 maps a chain


def test_split_rhat_flags_stuck_chains():
    mixed = np.tile([0, 1], 200).astype(float)
    ch = np.repeat([0, 1, 2, 3], 100)
    assert abs(split_rhat(mixed, ch) - 1) < 0.05
    stuck = np.repeat([0.0, 1.0, 0.0, 1.0], 100)          # each chain sits in one mode
    stuck[::7] = 1 - stuck[::7]
    assert split_rhat(stuck, ch) > 1.3
    lab = pd.Series(np.where(stuck > 0, "A", "B"))
    r = indicator_rhat(lab, pd.Series(ch), pd.Series(np.arange(400)), ["A"])
    assert r["A"] > 1.3


def test_chain_bootstrap_interval_contains_the_share():
    rng = np.random.default_rng(2)
    lab = pd.Series(rng.choice(["a", "b", "c"], 1200, p=[.5, .3, .2]))
    ch = pd.Series(np.repeat(np.arange(12), 100))
    bs = chain_bootstrap(lab, ch, b=500)
    for k_, p_ in (("a", .5), ("b", .3), ("c", .2)):
        assert bs.loc[k_, "lo"] < p_ < bs.loc[k_, "hi"]
    assert bs.loc["a", "top_share"] == 1.0
    part = chain_bootstrap(lab, ch, keep=["a"], b=200)   # shares stay out of all maps, not just the kept labels
    assert list(part.index) == ["a"] and part.loc["a", "hi"] < 0.6
