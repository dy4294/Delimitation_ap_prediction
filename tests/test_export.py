"""export_dashboard_db: one self-contained DuckDB file with real tables (for hosting)."""
import pandas as pd
import pytest

duckdb = pytest.importorskip("duckdb")
pytest.importorskip("pyarrow")


def test_export_makes_real_tables_without_parquet(tmp_path):
    from delimitation.store import DB_FILENAME, export_dashboard_db, refresh_duckdb
    data = tmp_path / "data"
    (data / "silver").mkdir(parents=True)
    pd.DataFrame({"a": [1, 2]}).to_parquet(data / "silver" / "t.parquet")
    refresh_duckdb(data)
    out = export_dashboard_db(data, tmp_path / "deploy" / DB_FILENAME)
    (data / "silver" / "t.parquet").unlink()                   # the export must not need the Parquet files
    con = duckdb.connect(str(out), read_only=True)
    assert con.execute("SELECT sum(a) FROM silver.t").fetchone()[0] == 3
    assert con.execute("SELECT count(*) FROM gold.runs").fetchone()[0] == 0


def test_corrected_geography_version_gets_its_own_schema_and_is_exported(tmp_path):
    from delimitation.store import DB_FILENAME, export_dashboard_db, refresh_duckdb
    data = tmp_path / "data"
    (data / "silver" / "geo2").mkdir(parents=True)
    (data / "silver" / "_manifests").mkdir()
    pd.DataFrame({"a": [1, 2]}).to_parquet(data / "silver" / "t.parquet")
    pd.DataFrame({"a": [10, 20]}).to_parquet(data / "silver" / "geo2" / "t.parquet")
    db = refresh_duckdb(data)
    con = duckdb.connect(str(db), read_only=True)
    assert con.execute("SELECT sum(a) FROM silver.t").fetchone()[0] == 3                 # originals unchanged
    assert con.execute("SELECT sum(a) FROM silver_geo2.t").fetchone()[0] == 30
    assert not con.execute("SELECT count(*) FROM information_schema.schemata WHERE schema_name = 'silver__manifests'"
                           ).fetchone()[0]
    con.close()
    out = export_dashboard_db(data, tmp_path / "deploy" / DB_FILENAME)
    con = duckdb.connect(str(out), read_only=True)
    assert con.execute("SELECT sum(a) FROM silver_geo2.t").fetchone()[0] == 30


def test_identical_geography_version_tables_are_stored_once(tmp_path):
    from delimitation.store import DB_FILENAME, export_dashboard_db, refresh_duckdb
    data = tmp_path / "data"
    for v in ("geo13", "geo2"):
        (data / "silver" / v).mkdir(parents=True)
    pd.DataFrame({"a": [1, 2]}).to_parquet(data / "silver" / "t.parquet")
    pd.DataFrame({"a": [10, 20]}).to_parquet(data / "silver" / "geo2" / "t.parquet")
    pd.DataFrame({"a": [20, 10]}).to_parquet(data / "silver" / "geo13" / "t.parquet")   # same rows, other order
    pd.DataFrame({"a": [10, 21]}).to_parquet(data / "silver" / "geo2" / "u.parquet")
    pd.DataFrame({"a": [10, 20]}).to_parquet(data / "silver" / "geo13" / "u.parquet")   # differs: its own table
    refresh_duckdb(data)
    out = export_dashboard_db(data, tmp_path / "deploy" / DB_FILENAME)
    con = duckdb.connect(str(out), read_only=True)
    kinds = dict(con.execute("SELECT table_schema || '.' || table_name, table_type FROM information_schema.tables "
                             "WHERE table_schema LIKE 'silver%'").fetchall())
    assert kinds["silver_geo13.t"] == "BASE TABLE" and kinds["silver_geo2.t"] == "VIEW"
    assert kinds["silver_geo13.u"] == "BASE TABLE" and kinds["silver_geo2.u"] == "BASE TABLE"
    assert con.execute("SELECT sum(a) FROM silver_geo2.t").fetchone()[0] == 30
    assert con.execute("SELECT sum(a) FROM silver_geo2.u").fetchone()[0] == 31
    assert con.execute("SELECT sum(a) FROM silver.t").fetchone()[0] == 3                # originals keep their own data


def test_compressed_hosted_copy_is_written_and_unpacked_once(tmp_path):
    from delimitation.store import DB_FILENAME, export_dashboard_db, hosted_db, refresh_duckdb
    data = tmp_path / "data"
    (data / "silver").mkdir(parents=True)
    pd.DataFrame({"a": range(1000)}).to_parquet(data / "silver" / "t.parquet")
    refresh_duckdb(data)
    out = export_dashboard_db(data, tmp_path / "deploy" / DB_FILENAME)
    xz = tmp_path / "deploy" / (DB_FILENAME + ".xz")
    assert xz.exists() and xz.stat().st_size < out.stat().st_size
    out.unlink()                                            # the hosted branch carries only the .xz
    got = hosted_db(tmp_path / "deploy", tmp_path / "cache")
    assert got is not None and got.exists() and got != out
    con = duckdb.connect(str(got), read_only=True)
    assert con.execute("SELECT sum(a) FROM silver.t").fetchone()[0] == 499500
    con.close()
    t0 = got.stat().st_mtime_ns
    assert hosted_db(tmp_path / "deploy", tmp_path / "cache") == got and got.stat().st_mtime_ns == t0   # not again
    assert hosted_db(tmp_path / "nothing", tmp_path / "cache") is None


def test_full_run_maps_are_cut_to_the_example_maps_the_dashboard_draws(tmp_path):
    from delimitation.store import DB_FILENAME, DEEP_EXAMPLE_SETS, export_dashboard_db
    data = tmp_path / "data"
    data.mkdir()
    con = duckdb.connect(str(data / DB_FILENAME))
    con.execute("CREATE SCHEMA gold; CREATE SCHEMA silver")
    n_sets = DEEP_EXAMPLE_SETS + 5
    con.execute("CREATE TABLE gold.deep_sets AS SELECT 'base' AS scenario_id, 'LGD-1' AS district_code, "
                "range::INT + 1 AS option, (range * 10)::BIGINT AS example_map FROM range(?)", [n_sets])
    con.execute("CREATE TABLE gold.deep_assignment AS SELECT 'base' AS scenario_id, 'LGD-1' AS district_code, "
                "(m.range)::BIGINT AS map_no, 'N' || n.range AS node_id, (n.range % 3)::INT AS seat "
                "FROM range(?) m, range(4) n", [n_sets * 10])
    con.execute("CREATE TABLE gold.deep_coverage AS SELECT 'base' AS scenario_id, 0.8 AS coverage")
    con.close()
    out = export_dashboard_db(data, tmp_path / "deploy" / DB_FILENAME)
    c = duckdb.connect(str(out), read_only=True)
    kept = sorted(r[0] for r in c.execute("SELECT DISTINCT map_no FROM gold.deep_assignment").fetchall())
    assert kept == [10 * i for i in range(DEEP_EXAMPLE_SETS)]           # example maps of the top sets only
    assert c.execute("SELECT count(*) FROM gold.deep_assignment").fetchone()[0] == 4 * DEEP_EXAMPLE_SETS
    assert c.execute("SELECT count(*) FROM gold.deep_sets").fetchone()[0] == n_sets      # other tables in full
    assert c.execute("SELECT count(*) FROM gold.deep_coverage").fetchone()[0] == 1
