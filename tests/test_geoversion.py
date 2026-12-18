"""Corrected geography versions: SilverDir reads a version's copy when it exists, the main table otherwise; the
original tables and the scenarios on them are never touched."""
import pandas as pd
import pytest

from delimitation.config import load_config
from delimitation.geoversion import SilverDir, corrections, silver_dir


def test_silver_dir_prefers_the_version_copy_and_falls_back(tmp_path):
    s = tmp_path / "silver"
    (s / "geo2").mkdir(parents=True)
    (s / "a.parquet").write_text("main")
    (s / "b.parquet").write_text("main")
    (s / "geo2" / "a.parquet").write_text("v2")
    v = SilverDir(s, "geo2")
    assert (v / "a.parquet").read_text() == "v2" and (v / "b.parquet").read_text() == "main"
    assert v / "new.parquet" == s / "geo2" / "new.parquet"            # a table only the version will have
    assert SilverDir(s) / "a.parquet" == s / "a.parquet"               # no version: the originals
    assert v.out("c.parquet") == s / "geo2" / "c.parquet" and SilverDir(s).out("c.parquet") == s / "c.parquet"
    assert silver_dir(tmp_path, {"id": "x", "geo": "geo2"}).version == "geo2"
    assert silver_dir(tmp_path, {"id": "base"}).version is None


def test_only_the_new_scenario_uses_the_corrected_version():
    cfg = load_config()
    sc = {s["id"]: s for s in cfg.model["mvp_ensemble_scenarios"]}
    assert sc["alt_urban_now"]["geo"] == "geo2" and sc["alt_urban_now"]["urban_basis"] == "ulb"
    assert sc["alt_urban_now"]["page"] == "districts_now"
    assert all("geo" not in sc[k] and "urban_basis" not in sc[k] for k in ("base", "alt_dtol", "alt_37", "alt_urban"))
    assert corrections(cfg, None) == {} and "recode" in corrections(cfg, "geo2")
    with pytest.raises(ValueError):
        corrections(cfg, "geo9")
    for r in ("boundary_corrections", "urban_now_rules"):
        assert cfg.rules[r].status in ("CONFIRMED", "PENDING", "ASSUMED")
