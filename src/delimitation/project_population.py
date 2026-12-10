"""Task T2.3: projected population by district for 2026 / 2029 (F15), as extra census_base scenarios.

Plain words: every village and town grows at the 2001-2011 yearly rate of the 2011 district it was in;
then everything is scaled so the state total equals the official projection (Technical Group on
Population Projections, 1 March). Results are summed to the 28-district and 13-district maps.

Inputs : silver census2011_village_pca (from `delim --ingest-census-village`, T1.1); config rules
         census_district_population_a02, state_population_projection_1march, projection_method, projection_years.
Outputs: silver district_population_projected.parquet (same columns as district_population, census_base = year)
         silver census_unit_population_projected.parquet (unit_id x year)
         _manifests/project_population.json
The allocation stage reads district_population + district_population_projected, so scenarios with
census_base 2026 / 2029 (config model.allocation_scenarios) work like the 2011 ones.

These are what-if bases, not legal ones: the Commission will use a published census.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from .config import DEFAULT_PATH as DEFAULT_CONFIG, load_config
from .ingest_census_village import KHAMMAM
from .ingest_census_village import district_population
from .projection import annual_growth, project_units
from .store import DEFAULT_DATA_DIR, file_sha256


def _a02(cfg, a02: dict | None = None) -> dict:
    a02 = a02 if a02 is not None else cfg.rule("census_district_population_a02")
    return {str(y): {str(k): v for k, v in d.items()} for y, d in a02.items()}


def district_growth(cfg, districts, a02: dict | None = None) -> dict[str, float]:
    """Yearly growth 2001-2011 per 2011 district code (3-digit text), from config (Census A-02)."""
    a02 = _a02(cfg, a02)
    missing = sorted(set(districts) - set(a02["2001"]) - set(a02["2011"]))
    if missing or not set(districts) <= set(a02["2001"]):
        raise ValueError(f"No 2001/2011 population in config for 2011 districts {sorted(set(districts) - set(a02['2001']))}")
    return {d: annual_growth(a02["2001"][d], a02["2011"][d], 10) for d in districts}


def project(v: pd.DataFrame, cfg, a02: dict | None = None) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """v = census2011_village_pca rows; a02 overrides the config's Census A-02 figures (tests)."""
    a02_2011 = _a02(cfg, a02)["2011"]
    built = v[v.district_2011_code != KHAMMAM].groupby("district_2011_code")["total_population"].sum()
    bad = {d: (int(x), a02_2011.get(d)) for d, x in built.items() if a02_2011.get(d) != x}
    if bad:
        raise ValueError(f"Village totals disagree with config A-02 2011 figures: {bad}")
    growth = district_growth(cfg, sorted(v["district_2011_code"].unique()), a02)
    targets = {int(k): int(x) for k, x in cfg.rule("state_population_projection_1march").items()}
    years = cfg.rule("projection_years")
    g = v["district_2011_code"].map(growth)
    units, dists = [], []
    for year in years:
        if year not in targets:
            raise ValueError(f"No state projection in config for {year}")
        proj = project_units(v["total_population"], g, year, targets[year])
        u = v.assign(total_population=proj)
        units.append(pd.DataFrame({"unit_id": v["unit_id"], "year": year, "population_projected": proj}))
        # SC / ST are not projected; keep 2011 shares applied to the projected total (rounded) for reference
        for col in ("sc_population", "st_population"):
            share = (v[col] / v["total_population"].where(v["total_population"] > 0)).fillna(0)
            u[col] = (share * proj).round().astype(int)
        d = district_population(u, cfg.rule("khammam_transfer_old_districts"))
        d["census_base"] = year
        dists.append(d)
    up, dp = pd.concat(units, ignore_index=True), pd.concat(dists, ignore_index=True)
    checks = {
        "years": years, "state_targets": {y: targets[y] for y in years},
        "state_totals_built": {int(y): int(t) for y, t in up.groupby("year")["population_projected"].sum().items()},
        "growth_2001_2011_annual": {k: round(r, 5) for k, r in growth.items()},
        "district_population_28": {int(y): dict(zip(g2["district_name"], g2["population"].astype(int)))
                                   for y, g2 in dp[dp.district_map == 28].groupby("census_base")},
    }
    if any(checks["state_totals_built"][y] != targets[y] for y in years):
        raise AssertionError("Projected state total does not equal the official projection")
    return up, dp, checks


def project_population(data_dir: Path = DEFAULT_DATA_DIR, config_path: Path = DEFAULT_CONFIG) -> dict:
    cfg = load_config(config_path)
    silver = data_dir / "silver"
    src = silver / "census2011_village_pca.parquet"
    if not src.exists():
        raise FileNotFoundError(f"{src} not found. Run `delim --ingest-census-village` (T1.1) first.")
    v = pd.read_parquet(src)
    up, dp, checks = project(v, cfg)
    up.to_parquet(silver / "census_unit_population_projected.parquet", index=False)
    dp.to_parquet(silver / "district_population_projected.parquet", index=False)
    manifest = {"step": "project_population", "finished_at": datetime.now(timezone.utc).isoformat(),
                "config_version": cfg.version, "inputs": [{"file": str(src.relative_to(data_dir)), "sha256": file_sha256(src)}],
                "checks": checks, "outputs": ["census_unit_population_projected", "district_population_projected"]}
    (silver / "_manifests").mkdir(exist_ok=True)
    (silver / "_manifests" / "project_population.json").write_text(json.dumps(manifest, indent=2, default=str))
    return manifest

