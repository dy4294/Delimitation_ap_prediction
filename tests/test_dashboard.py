"""T6.1: dashboard read layer, tested on SQLite (same SQL as the DuckDB views; no DuckDB needed)."""
import sqlite3

import pandas as pd
import pytest

from delimitation.config import load_config
from delimitation.dashboard import DashboardData, rule_status_table, status_counts


@pytest.fixture
def data():
    con = sqlite3.connect(":memory:")
    con.execute("ATTACH ':memory:' AS gold")

    def put(df, name):                       # pandas ignores schema= on SQLite, so copy into gold.<name>
        df.to_sql(f"tmp_{name}", con, index=False)
        con.execute(f"CREATE TABLE gold.{name} AS SELECT * FROM tmp_{name}")
    runs = pd.DataFrame([
        {"run_id": "r1", "stage": "allocation", "scenario": "base", "status": "success", "data_kind": "SAMPLE",
         "config_version": "0.9.0", "finished_at": "2026-12-01"},
        {"run_id": "r2", "stage": "allocation", "scenario": "base", "status": "success", "data_kind": "REAL",
         "config_version": "0.10.0", "finished_at": "2026-12-02"},
        {"run_id": "r3", "stage": "reservation", "scenario": "base", "status": "failed", "data_kind": "REAL",
         "config_version": "0.10.0", "finished_at": "2026-12-03"},
        {"run_id": "r4", "stage": "allocation", "scenario": "alt", "status": "success", "data_kind": "REAL",
         "config_version": "0.10.0", "finished_at": "2026-12-04"}])
    put(runs, "runs")
    put(pd.DataFrame([{"scenario_id": "base", "seats_ac": 263, "seats_pc": 38, "population": 49577103, "districts": 28,
                   "districts_red": 0, "districts_amber": 2}]), "allocation_summary")
    put(pd.DataFrame([{"scenario_id": "base", "map_no": m, "ac_id": f"a{a}"} for m in range(3) for a in range(4)]
                 ), "ensemble_maps")
    put(pd.DataFrame([{"scenario_id": "base", "level": "AC", "category": "SC", "seats": 45, "women_seats": 15}]
                 ), "reservation_counts")
    tables = {"gold." + t for (t,) in con.execute("SELECT name FROM gold.sqlite_master WHERE type='table'")}
    return DashboardData(lambda sql, p=(): pd.read_sql_query(sql, con, params=p), tables)


def test_scenarios_and_latest_successful_run(data):
    assert data.scenarios() == ["base", "alt"]
    latest = data.latest("base")
    assert set(latest) == {"allocation"}                    # the failed reservation run is ignored
    assert latest["allocation"].run_id == "r2" and not latest["allocation"].synthetic
    assert "config v0.10.0" in latest["allocation"].label()


def test_pipeline_status_marks_missing_and_stale_stages(data):
    ps = data.pipeline_status("base", config_version="0.11.0").set_index("stage")
    assert ps.loc["allocation", "done"] and ps.loc["allocation", "stale"]
    assert not ps.loc["ensemble", "done"] and ps.loc["ensemble", "command"] == "delim --stage ensemble --scenario base"


def test_headline_reads_only_what_exists(data):
    h = data.headline("base")
    assert (h["seats_ac"], h["seats_pc"], h["districts_red"], h["maps"]) == (263, 38, 0, 3)
    assert h["reserved"] == {("AC", "SC"): (45, 15)}
    empty = data.headline("alt")
    assert empty["seats_ac"] is None and empty["maps"] is None and empty["reserved"] is None
    assert data.table("not_built_yet", "base").empty


def test_rule_status_table_lists_every_rule_unsettled_first():
    cfg = load_config()
    rs = rule_status_table(cfg)
    assert len(rs) == len(cfg.rules) and rs["status"].iloc[0] == "ASSUMED"
    assert rs["status"].iloc[-1] == "CONFIRMED" and sum(status_counts(cfg).values()) == len(cfg.rules)


def test_empty_database_has_no_scenarios():
    """refresh_duckdb() on an empty data folder makes gold.runs with only 5 columns (no finished_at)."""
    con = sqlite3.connect(":memory:")
    con.execute("ATTACH ':memory:' AS gold")
    con.execute("CREATE TABLE gold.runs (run_id TEXT, stage TEXT, scenario TEXT, status TEXT, data_kind TEXT)")
    d = DashboardData(lambda sql, p=(): pd.read_sql_query(sql, con, params=p), {"gold.runs"})
    assert d.scenarios() == [] and d.latest("base") == {}
