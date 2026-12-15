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
