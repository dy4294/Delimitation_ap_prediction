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


def test_district_page_reads(data):
    # reuse the fixture's connection via a fresh one with the district tables
    con = sqlite3.connect(":memory:")
    con.execute("ATTACH ':memory:' AS gold")

    def put(df, name):
        df.to_sql(f"tmp_{name}", con, index=False)
        con.execute(f"CREATE TABLE gold.{name} AS SELECT * FROM tmp_{name}")
    s = {"scenario_id": "base"}
    put(pd.DataFrame([{**s, "district_code": "LGD-1", "district_name": "Zed", "seats": 2},
                      {**s, "district_code": "LGD-2", "district_name": "Alpha", "seats": 3}]), "district_overview")
    put(pd.DataFrame([{**s, "district_code": "LGD-1", "mandal_code": c, "mandal_name": n, "population": p}
                      for c, n, p in (("A", "Ay", 10), ("B", "Bee", 30))]), "mandal_seats")
    put(pd.DataFrame([{**s, "district_code": "LGD-1", "mandal_code_a": "A", "mandal_code_b": "B", "p_same_seat": .4}]),
        "mandal_pairs")
    put(pd.DataFrame([{**s, "map_no": m, "district_code": "LGD-1", "ac_id": "LGD-1-01", "mandal_code": c,
                       "population": 10, "share_of_seat": .5, "share_of_mandal": f}
                      for m in (0, 1) for c, f in (("A", 1.0), ("B", 0.25))]), "ac_mandals")
    put(pd.DataFrame([{**s, "map_no": 0, "district_code": "LGD-1", "ac_id": "LGD-1-01", "pc_no": 4,
                       "deviation": .01, "sc_share": .2, "st_share": 0, "category": "SC"}]), "ensemble_maps")
    tables = {"gold." + t for (t,) in con.execute("SELECT name FROM gold.sqlite_master WHERE type='table'")}
    d = DashboardData(lambda sql, p=(): pd.read_sql_query(sql, con, params=p), tables)
    assert d.districts("base")["district_name"].tolist() == ["Alpha", "Zed"]
    assert d.district_mandals("base", "LGD-1")["mandal_name"].tolist() == ["Bee", "Ay"]
    assert d.district_pairs("base", "LGD-1")[["mandal_a", "mandal_b"]].iloc[0].tolist() == ["Ay", "Bee"]
    assert d.map_numbers("base") == [0, 1]
    one = d.district_map("base", "LGD-1", 0).iloc[0]
    assert one["mandals"] == "Ay; Bee (25%)" and one["category"] == "SC" and one["pc_no"] == 4
    assert d.district_map("base", "LGD-9", 0).empty


def test_share_style_scale():
    from delimitation.dashboard import share_style
    assert share_style(None) == "" and share_style(float("nan")) == ""
    assert share_style(0.0, "#ffffff", "#000000", 0.5).startswith("background-color: #ffffff; color: #111111")
    assert share_style(0.9, "#ffffff", "#000000", 0.5).startswith("background-color: #000000; color: #ffffff")
    assert "#808080" in share_style(0.25, "#ffffff", "#000000", 0.5)
