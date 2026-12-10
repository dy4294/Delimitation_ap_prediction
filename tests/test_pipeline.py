"""T0.6 tests: run folders, manifests, never-overwrite, DuckDB read layer, allocation stage."""
import json
from pathlib import Path

import duckdb
import pandas as pd
import pytest

from delimitation.config import DEFAULT_PATH as CONFIG
from delimitation.pipeline import SAMPLE_FILE, main, run_stage
from delimitation.store import Run, latest_successful_run, list_runs, new_run_id, refresh_duckdb


def test_sample_data_is_labelled_and_sums_to_ap_total():
    df = pd.read_csv(SAMPLE_FILE)
    assert df["district_name"].str.startswith("SAMPLE").all()
    assert set(df.groupby("district_map").size()) == {28, 13}
    assert df.groupby("district_map")["population"].sum().eq(49_577_103).all()


def test_allocation_run_end_to_end(tmp_path):
    folder = run_stage("allocation", "base", sample=True, data_dir=tmp_path)
    m = json.loads((folder / "manifest.json").read_text())
    assert m["status"] == "success" and m["data_kind"] == "SAMPLE"
    assert m["config_version"] and len(m["config_sha256"]) == 64
    assert {o["name"] for o in m["outputs"]} == {"allocation", "allocation_summary"}
    assert len(m["inputs"]) == 1 and len(m["inputs"][0]["sha256"]) == 64

    alloc = pd.read_parquet(folder / "allocation.parquet")
    assert len(alloc) == 28 and alloc["seats_ac"].sum() == 263
    assert set(alloc["feasibility"]) <= {"GREEN", "AMBER", "RED"}
    summ = pd.read_parquet(folder / "allocation_summary.parquet").iloc[0]
    assert (summ.seats_ac, summ.seats_pc, summ.pcs_with_7_acs, summ.pcs_with_6_acs) == (263, 38, 35, 3)


def test_duckdb_read_layer(tmp_path):
    run_stage("allocation", "base", sample=True, data_dir=tmp_path)
    run_stage("allocation", "alt_13d", sample=True, data_dir=tmp_path)
    con = duckdb.connect(str(tmp_path / "delimitation.duckdb"), read_only=True)
    totals = dict(con.execute(
        "SELECT scenario_id, SUM(seats_ac) FROM gold.allocation GROUP BY 1").fetchall())
    assert totals == {"base": 263, "alt_13d": 263}
    assert con.execute("SELECT COUNT(*) FROM gold.runs WHERE status='success'").fetchone()[0] == 2
    con.close()


def test_latest_run_wins_per_scenario(tmp_path):
    run_stage("allocation", "base", sample=True, data_dir=tmp_path)
    second = run_stage("allocation", "base", sample=True, data_dir=tmp_path)
    assert latest_successful_run(tmp_path, "allocation", "base")["run_id"] == second.name
    con = duckdb.connect(str(tmp_path / "delimitation.duckdb"), read_only=True)
    ids = {r[0] for r in con.execute("SELECT DISTINCT run_id FROM gold.allocation").fetchall()}
    con.close()
    assert ids == {second.name}
    assert len(list_runs(tmp_path)) == 2          # old run still kept on disk


def test_run_folder_is_never_overwritten(tmp_path):
    rid = new_run_id("0.0.0", "allocation", "base")
    kwargs = dict(data_dir=tmp_path, run_id=rid, stage="allocation", scenario="base",
                  config_version="0.0.0", config_path=CONFIG)
    with Run(**kwargs):
        pass
    with pytest.raises(FileExistsError):
        with Run(**kwargs):
            pass


def test_failed_run_is_recorded_and_ignored(tmp_path):
    kwargs = dict(data_dir=tmp_path, run_id=new_run_id("0.0.0", "allocation", "base"),
                  stage="allocation", scenario="base", config_version="0.0.0", config_path=CONFIG)
    with pytest.raises(RuntimeError):
        with Run(**kwargs):
            raise RuntimeError("boom")
    m = list_runs(tmp_path)[0]
    assert m["status"] == "failed" and "boom" in m["error"]
    assert latest_successful_run(tmp_path) is None
    refresh_duckdb(tmp_path)                       # must not crash with only a failed run


def test_real_data_missing_gives_clear_error(tmp_path):
    with pytest.raises(FileNotFoundError, match="T1.3"):
        run_stage("allocation", "base", sample=False, data_dir=tmp_path)


def test_cli(tmp_path, capsys):
    assert main(["--stage", "allocation", "--scenario", "base", "--sample", "--data-dir", str(tmp_path)]) == 0
    assert main(["--list-runs", "--data-dir", str(tmp_path)]) == 0
    assert "SAMPLE" in capsys.readouterr().out
    with pytest.raises(ValueError):
        run_stage("allocation", "nope", sample=True, data_dir=tmp_path)


def test_feasibility_stage_end_to_end(tmp_path):
    folder = run_stage("feasibility", "base", sample=True, data_dir=tmp_path)
    m = json.loads((folder / "manifest.json").read_text())
    assert m["status"] == "success" and {o["name"] for o in m["outputs"]} == {"feasibility", "feasibility_summary"}
    f = pd.read_parquet(folder / "feasibility.parquet")
    assert len(f) == 28 and f["seats_ac"].sum() == 263
    assert set(f["feasibility"]) <= {"GREEN", "AMBER", "RED"} and f["reason"].str.len().gt(0).all()
    ok = f["feasible_seats_min"].notna()
    inside = (f.loc[ok, "seats_ac"] >= f.loc[ok, "feasible_seats_min"]) & (f.loc[ok, "seats_ac"] <= f.loc[ok, "feasible_seats_max"])
    assert (inside == f.loc[ok, "feasibility"].ne("RED")).all()
    s = pd.read_parquet(folder / "feasibility_summary.parquet").iloc[0]
    assert s.green + s.amber + s.red == 28
    con = duckdb.connect(str(tmp_path / "delimitation.duckdb"), read_only=True)
    assert con.execute("SELECT COUNT(*) FROM gold.feasibility").fetchone()[0] == 28
    con.close()
