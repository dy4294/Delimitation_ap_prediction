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
