"""Task T4.4: calibrate alliance vote transfer (F10) and swing sizes (F11/F12) from the 2014 / 2019 / 2024 results.

Input : silver ac_votes_5party (from `delim --ingest-form20`, T1.6): votes per year x AC for TDP, YSRCP, JSP,
        BJP, INC, OTHER_PARTIES and valid_votes. Booth data has no postal ballots (fine for shares).
Output: a gold run (stage 'vote_calibration', scenario 'all') with
        calibration_parameters  one row per parameter: estimate, 95% interval, n, current config value
        transfer_by_ac          per AC: what the alliance kept of its partners' earlier votes
        swing_by_ac             per AC x transition x bloc: total swing = statewide + regional + seat parts
The config is NOT changed automatically: copy the recommended values into config.yaml (model.*) after review.

Plain words
- Transfer efficiency e (F10): in 2019 TDP, JSP and BJP fought separately; in 2024 together. In each AC,
  the alliance's 2024 share minus its 2024 candidate's own 2019 share, compared with the partners' 2019 share,
  tells how much of the partners' vote followed the alliance. A regression across ACs with one intercept per
  region (to absorb the regional swing) gives e = the slope. e = 1: every partner vote moved; 0.9: 90% did.
  This is an estimate from one pair of elections; the interval comes from resampling ACs (bootstrap).
- Swings (F11): bloc shares -> log-ratios against OTHERS; swing = change between two elections, split into
  the statewide mean, each region's difference from it, and each AC's difference from its region.
  The SDs of those parts calibrate national_swing_sd, regional_sd and seat_noise_sd. With only two
  transitions the statewide part is a size seen twice, not a well-estimated SD - say so when using it.
- In a year the NDA parties fought separately, the 'NDA' bloc is the lead party + e x partners; the rest of
  the partners' vote is put in OTHERS (alliance_contested_together, bloc_map in config).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .votes import to_logratio

PARTIES = ["TDP", "YSRCP", "JSP", "BJP", "INC", "OTHER_PARTIES"]


# ---------------------------------------------------------------- geography
def ac_regions(cfg) -> pd.Series:
    """ac_no -> region (config ac_district_2011 + region_districts)."""
    d_of_ac = {}
    for district, (lo, hi) in cfg.raw["ac_district_2011"]["value"].items():
        for ac in range(lo, hi + 1):
            if ac in d_of_ac:
                raise ValueError(f"AC {ac} is in two districts")
            d_of_ac[ac] = district
    region_of = {d: r for r, ds in cfg.raw["region_districts"]["value"].items() for d in ds}
    missing = sorted(set(d_of_ac.values()) - set(region_of))
    if missing:
        raise ValueError(f"Districts with no region: {missing}")
    return pd.Series({ac: region_of[d] for ac, d in d_of_ac.items()}, name="region").rename_axis("ac_no")


# ---------------------------------------------------------------- shares
def party_shares(ac_votes: pd.DataFrame) -> pd.DataFrame:
    """Rows year x ac_no; columns party shares of valid votes."""
    v = ac_votes.set_index(["year", "ac_no"])
    if (v["valid_votes"] <= 0).any():
        raise ValueError("ACs with no valid votes")
    return v[PARTIES].div(v["valid_votes"], axis=0)


def nda_lead(ac_votes: pd.DataFrame, year: int, nda: list[str]) -> pd.Series:
    """The NDA party with most votes in each AC that year (the alliance candidate in a joint year)."""
    y = ac_votes[ac_votes.year == year].set_index("ac_no")[nda]
    return y.idxmax(axis=1)


# ---------------------------------------------------------------- F10 transfer
def _fit_slope(x: np.ndarray, y: np.ndarray, groups: np.ndarray) -> float:
    """OLS of y on x with one intercept per group; returns the slope on x."""
    cats = np.unique(groups)
    X = np.column_stack([x] + [(groups == c).astype(float) for c in cats])
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    return float(beta[0])


def estimate_transfer(ac_votes: pd.DataFrame, cfg, regions: pd.Series) -> tuple[dict, pd.DataFrame]:
    nda = cfg.raw["bloc_map"]["NDA"]
    sep, tog = cfg.raw["vote_calibration"]["transfer_pair"]
    together = cfg.raw["alliance_contested_together"]
    if together.get(sep, together.get(str(sep))) or not together.get(tog, together.get(str(tog))):
        raise ValueError(f"transfer_pair must be (separate year, joint year); got {sep}, {tog}")
    sh = party_shares(ac_votes)
    lead = nda_lead(ac_votes, tog, nda)
    acs = sorted(set(sh.loc[sep].index) & set(sh.loc[tog].index) & set(regions.index))
    rows = []
    for ac in acs:
        s0, s1, ld = sh.loc[(sep, ac)], sh.loc[(tog, ac)], lead[ac]
        partners = [p for p in nda if p != ld]
        rows.append({"ac_no": ac, "region": regions[ac], "lead_party": ld,
                     "nda_share_joint": float(s1[nda].sum()), "lead_share_separate": float(s0[ld]),
                     "partners_share_separate": float(s0[partners].sum())})
    t = pd.DataFrame(rows)
    t["gain_over_lead"] = t["nda_share_joint"] - t["lead_share_separate"]
    x, y, g = t["partners_share_separate"].to_numpy(), t["gain_over_lead"].to_numpy(), t["region"].to_numpy()
    e = _fit_slope(x, y, g)
    rng = np.random.default_rng(int(cfg.model.get("seed", 42)))
    boots = []
    for _ in range(int(cfg.raw["vote_calibration"]["bootstrap"])):
        i = rng.integers(0, len(t), len(t))
        if len(np.unique(g[i])) == len(np.unique(g)):
            boots.append(_fit_slope(x[i], y[i], g[i]))
    lo, hi = np.percentile(boots, [2.5, 97.5])
    regional = {r: float(np.mean(y[g == r] - e * x[g == r])) for r in np.unique(g)}
    t["swing_part"] = t["region"].map(regional)
    t["implied_transfer"] = ((t["gain_over_lead"] - t["swing_part"]) / t["partners_share_separate"]
                             .where(t["partners_share_separate"] > 0.01))
    return {"estimate": e, "ci_low": float(lo), "ci_high": float(hi), "n": len(t),
            "regional_nda_swing": regional}, t


# ---------------------------------------------------------------- F11 swings
def bloc_shares(ac_votes: pd.DataFrame, year: int, cfg, e: float) -> pd.DataFrame:
    """Bloc shares per AC (columns in config 'blocs' order; last = reference). Separate years use F10."""
    blocs, bmap = cfg.blocs, cfg.raw["bloc_map"]
    together = cfg.raw["alliance_contested_together"]
    joint = together.get(year, together.get(str(year)))
    sh = party_shares(ac_votes).loc[year]
    out = pd.DataFrame({b: sh[bmap[b]].sum(axis=1) for b in blocs}, index=sh.index)
    if not joint:
        lead = nda_lead(ac_votes, year, bmap["NDA"])
        lead_share = pd.Series([sh.at[a, lead[a]] for a in sh.index], index=sh.index)
        partners = out["NDA"] - lead_share
        out["NDA"] = lead_share + e * partners
        out[blocs[-1]] += (1 - e) * partners
    return out


def swing_parts(s0: pd.DataFrame, s1: pd.DataFrame, weights: pd.Series, regions: pd.Series, floor: float) -> pd.DataFrame:
    """Long table ac_no x bloc: total / statewide / regional / seat swing in log-ratio units."""
    acs = sorted(set(s0.index) & set(s1.index) & set(regions.index))
    blocs = list(s0.columns)
    a = to_logratio(np.clip(s0.loc[acs].to_numpy(), floor, None))
    b = to_logratio(np.clip(s1.loc[acs].to_numpy(), floor, None))
    sw = pd.DataFrame(b - a, index=acs, columns=blocs).iloc[:, :-1]       # drop the reference (always 0)
    w = weights.reindex(acs).fillna(0).to_numpy()
    reg = regions.reindex(acs)
    state = (sw.mul(w, axis=0).sum() / w.sum())
    region_mean = sw.mul(w, axis=0).groupby(reg.to_numpy()).sum().div(
        pd.Series(w, index=acs).groupby(reg.to_numpy()).sum(), axis=0)
    out = []
    for bloc in sw.columns:
        rm = reg.map(region_mean[bloc])
        out.append(pd.DataFrame({"ac_no": acs, "region": reg.to_numpy(), "bloc": bloc,
                                 "swing": sw[bloc].to_numpy(), "statewide": state[bloc],
                                 "regional": (rm - state[bloc]).to_numpy(), "seat": (sw[bloc] - rm).to_numpy()}))
    return pd.concat(out, ignore_index=True)


def calibrate(ac_votes: pd.DataFrame, cfg) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    vc = cfg.raw["vote_calibration"]
    regions = ac_regions(cfg)
    tr, transfer_by_ac = estimate_transfer(ac_votes, cfg, regions)
    e = tr["estimate"]
    floor = float(vc["share_floor"])
    weights = ac_votes.set_index(["year", "ac_no"])["valid_votes"]
    parts = []
    for y0, y1 in vc["swing_pairs"]:
        p = swing_parts(bloc_shares(ac_votes, y0, cfg, e), bloc_shares(ac_votes, y1, cfg, e),
                        weights.loc[y1], regions, floor)
        p.insert(0, "transition", f"{y0}-{y1}")
        parts.append(p)
    swings = pd.concat(parts, ignore_index=True)
    main = swings[swings.bloc.isin(vc["main_blocs"])]

    statewide = main.drop_duplicates(["transition", "bloc"])["statewide"]
    regional = main.drop_duplicates(["transition", "bloc", "region"])["regional"]
    m = cfg.model
    params = pd.DataFrame([
        {"parameter": "transfer_efficiency", "estimate": e, "ci_low": tr["ci_low"], "ci_high": tr["ci_high"],
         "n": tr["n"], "current_config": m.get("transfer_efficiency"),
         "method": f"slope of NDA {vc['transfer_pair'][1]} gain over its candidate's {vc['transfer_pair'][0]} "
                   "share on partners' share, region intercepts; 95% bootstrap over ACs"},
        {"parameter": "national_swing_sd", "estimate": float(np.sqrt(np.mean(statewide ** 2))), "ci_low": None,
         "ci_high": None, "n": int(len(statewide)), "current_config": m.get("national_swing_sd"),
         "method": "root-mean-square of statewide swings (main blocs x transitions); only 2 transitions - weak"},
        {"parameter": "regional_sd", "estimate": float(regional.std(ddof=1)), "ci_low": None, "ci_high": None,
         "n": int(len(regional)), "current_config": m.get("regional_swing_sd"),
         "method": "SD of region-minus-state swing (main blocs x transitions x regions), vote-weighted means"},
        {"parameter": "seat_noise_sd", "estimate": float(main["seat"].std(ddof=1)), "ci_low": None, "ci_high": None,
         "n": int(len(main)), "current_config": m.get("seat_noise_sd"),
         "method": "SD of AC-minus-region swing (main blocs x transitions x ACs)"},
    ])
    params["estimate"] = params["estimate"].round(4)
    by_bloc = (swings.groupby(["transition", "bloc"])
               .agg(statewide=("statewide", "first"), regional_sd=("regional", "std"), seat_sd=("seat", "std"))
               .reset_index())
    for _, r in by_bloc.iterrows():
        params.loc[len(params)] = {"parameter": f"detail:{r.transition}:{r.bloc}", "estimate": round(r.statewide, 4),
                                   "ci_low": round(r.regional_sd, 4), "ci_high": round(r.seat_sd, 4), "n": None,
                                   "current_config": None,
                                   "method": "statewide swing; ci_low = regional SD; ci_high = seat SD (all blocs, for reference)"}
    return params, transfer_by_ac, swings


def run_vote_calibration(data_dir=None, config_path=None):
    """Read silver ac_votes_5party, write a gold run. Returns the run folder."""
    from pathlib import Path

    from .config import DEFAULT_PATH, load_config
    from .store import DEFAULT_DATA_DIR, Run, new_run_id

    data_dir = Path(data_dir or DEFAULT_DATA_DIR)
    config_path = Path(config_path or DEFAULT_PATH)
    cfg = load_config(config_path)
    src = data_dir / "silver" / "ac_votes_5party.parquet"
    if not src.exists():
        raise FileNotFoundError(f"{src} not found. Run `delim --ingest-form20` (T1.6) first.")
    ac_votes = pd.read_parquet(src)
    run = Run(data_dir=data_dir, run_id=new_run_id(cfg.version, "vote_calibration", "all"), stage="vote_calibration",
              scenario="all", config_version=cfg.version, config_path=config_path, data_kind="REAL",
              parameters=cfg.raw["vote_calibration"])
    with run:
        run.add_input(src, rows=len(ac_votes))
        params, transfer_by_ac, swings = calibrate(ac_votes, cfg)
        run.write_table("calibration_parameters", params)
        run.write_table("transfer_by_ac", transfer_by_ac)
        run.write_table("swing_by_ac", swings)
    return run.folder, params
