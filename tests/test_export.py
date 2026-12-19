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
