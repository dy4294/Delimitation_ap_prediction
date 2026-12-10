"""T4.4 tests on SYNTHETIC elections with a known transfer efficiency and known swing parts."""
import numpy as np
import pandas as pd
import pytest

from delimitation.config import load_config
from delimitation.vote_calibration import (ac_regions, bloc_shares, calibrate, estimate_transfer, swing_parts)

CFG = load_config()
REG = ac_regions(CFG)
TRUE_E = 0.80


def synthetic(seed=1, noise=0.01):
    """175 ACs, 3 elections. 2019 separate; 2024 joint with transfer TRUE_E; 2014 TDP+BJP joint (no JSP)."""
    rng = np.random.default_rng(seed)
    region_shift = {"Uttarandhra": 0.02, "Godavari": 0.05, "Krishna-Guntur": 0.0, "South Coast": -0.02,
                    "Rayalaseema": -0.04}
    rows = []
    for ac in range(1, 176):
        r = REG[ac]
        jsp = rng.uniform(0.01, 0.15 if r == "Godavari" else 0.06)
        bjp = rng.uniform(0.005, 0.03)
        tdp = rng.uniform(0.30, 0.42)
        inc = rng.uniform(0.005, 0.02)
        ysr = rng.uniform(0.40, 0.52)
        oth = max(1 - (tdp + jsp + bjp + inc + ysr), 0.02)
        s19 = np.array([tdp, ysr, jsp, bjp, inc, oth]); s19 /= s19.sum()
        lead_is_jsp = ac % 12 == 0
        lead, partners = (s19[2], s19[0] + s19[3]) if lead_is_jsp else (s19[0], s19[2] + s19[3])
        nda24 = lead + TRUE_E * partners + 0.08 + region_shift[r] + rng.normal(0, noise)
        rest = 1 - nda24
        ysr24, inc24 = rest * 0.86, rest * 0.02
        oth24 = rest - ysr24 - inc24
        tdp24, jsp24 = (0.0, nda24) if lead_is_jsp else (nda24, 0.0)
        s24 = [tdp24, ysr24, jsp24, 0.0, inc24, oth24]
        s14 = np.array([0.45, 0.44, 0.0, 0.03, 0.03, 0.05]) + rng.normal(0, 0.005, 6); s14 = np.clip(s14, 0, None); s14 /= s14.sum()
        for year, s in ((2014, s14), (2019, s19), (2024, s24)):
            valid = 180_000
            votes = np.round(np.array(s) * valid).astype(int)
            rows.append(dict(zip(["TDP", "YSRCP", "JSP", "BJP", "INC", "OTHER_PARTIES"], votes),
                             year=year, ac_no=ac, valid_votes=int(votes.sum())))
    return pd.DataFrame(rows)


def test_regions_cover_all_175_acs():
    assert sorted(REG.index) == list(range(1, 176))
    assert set(REG) == set(CFG.raw["region_districts"]["value"])


def test_transfer_efficiency_recovered():
    tr, by_ac = estimate_transfer(synthetic(), CFG, REG)
    assert abs(tr["estimate"] - TRUE_E) < 0.05
    assert tr["ci_low"] < TRUE_E < tr["ci_high"] and tr["n"] == 175
    assert set(by_ac.lead_party) == {"TDP", "JSP"}
    assert tr["regional_nda_swing"]["Godavari"] > tr["regional_nda_swing"]["Rayalaseema"]


def test_transfer_pair_must_be_separate_then_joint():
    cfg = load_config()
    cfg.raw["vote_calibration"]["transfer_pair"] = [2014, 2024]          # both joint years
    with pytest.raises(ValueError, match="transfer_pair"):
        estimate_transfer(synthetic(), cfg, REG)


def test_bloc_shares_sum_to_one_and_apply_transfer_in_separate_year():
    v = synthetic()
    b19 = bloc_shares(v, 2019, CFG, 0.8)
    assert np.allclose(b19.sum(axis=1), 1)
    raw = bloc_shares(v, 2019, CFG, 1.0)
    assert (b19["NDA"] <= raw["NDA"] + 1e-12).all() and (b19["OTHERS"] >= raw["OTHERS"] - 1e-12).all()
    assert np.allclose(bloc_shares(v, 2024, CFG, 0.8)["NDA"], bloc_shares(v, 2024, CFG, 1.0)["NDA"])  # joint year


def test_swing_parts_add_up():
    v = synthetic()
    s0, s1 = bloc_shares(v, 2019, CFG, 0.8), bloc_shares(v, 2024, CFG, 0.8)
    w = v[v.year == 2024].set_index("ac_no")["valid_votes"]
    p = swing_parts(s0, s1, w, REG, 0.005)
    assert np.allclose(p["statewide"] + p["regional"] + p["seat"], p["swing"])
    assert set(p.bloc) == set(CFG.blocs[:-1])


def test_calibrate_outputs_parameters():
    params, by_ac, swings = calibrate(synthetic(), CFG)
    main = params.set_index("parameter")
    assert {"transfer_efficiency", "national_swing_sd", "regional_sd", "seat_noise_sd"} <= set(main.index)
    assert abs(main.at["transfer_efficiency", "estimate"] - TRUE_E) < 0.05
    assert (main.loc[["national_swing_sd", "regional_sd", "seat_noise_sd"], "estimate"] > 0).all()
    assert set(swings.transition) == {"2014-2019", "2019-2024"}


def test_run_writes_gold_run(tmp_path):
    pytest.importorskip("pyarrow")
    from delimitation.vote_calibration import run_vote_calibration
    (tmp_path / "silver").mkdir()
    synthetic().to_parquet(tmp_path / "silver" / "ac_votes_5party.parquet", index=False)
    folder, params = run_vote_calibration(tmp_path)
    assert (folder / "calibration_parameters.parquet").exists() and (folder / "manifest.json").exists()
    assert "transfer_efficiency" in set(params.parameter)
