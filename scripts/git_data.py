"""Export the dashboard data held in git (deploy/delimitation.duckdb, the latest committed data) to Parquet and
compare it with the local data, table by table.

Usage (from the project folder, with the project's DuckDB, which can read the committed file):
    python scripts/git_data.py                       # export + compare, writes data/_git/
    python scripts/git_data.py --adopt               # also: local silver tables that differ from git take git's
                                                     #   version (old local files kept in data/_git/local_silver/)
Golden rules: bronze (raw) files are never touched; only aggregates (the committed file has no personal data);
DuckDB views are rebuilt afterwards by `delim --refresh-only` (the one writer).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]


def digest(con, rel: str) -> tuple[int, list[str], str]:
    """Rows, sorted columns, and a content hash that ignores row and column order."""
    cols = sorted(c[0] for c in con.execute(f"DESCRIBE SELECT * FROM {rel}").fetchall())
    rows = con.execute(f"SELECT count(*) FROM {rel}").fetchone()[0]
    if not cols:
        return rows, cols, ""
    sel = ", ".join(f'CAST("{c}" AS VARCHAR)' for c in cols)
    h = con.execute(f"SELECT coalesce(sum(hash(concat_ws('|', {sel}))) % 1000000007, 0) FROM {rel}").fetchone()[0]
    return rows, cols, hashlib.md5(f"{rows}|{cols}|{h}".encode()).hexdigest()[:12]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(ROOT / "deploy" / "delimitation.duckdb"), help="the committed dashboard data")
    ap.add_argument("--adopt", action="store_true", help="replace differing local silver tables by git's")
    a = ap.parse_args()
    out = ROOT / "data" / "_git"
    (out / "silver").mkdir(parents=True, exist_ok=True)
    (out / "gold").mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(":memory:")
    con.execute(f"ATTACH '{a.db}' AS g (READ_ONLY)")
    tabs = con.execute("SELECT schema_name, table_name FROM duckdb_tables() WHERE database_name = 'g'").fetchall()
    report = []
    for schema, name in sorted(tabs):
        dest = out / ("silver" if schema.startswith("silver") else "gold") / (
            f"{name}.parquet" if schema in ("silver", "gold") else f"{schema}.{name}.parquet")
        con.execute(f"COPY g.{schema}.\"{name}\" TO '{dest}' (FORMAT parquet)")
        row = {"table": f"{schema}.{name}", "git_rows": None, "local_rows": None, "same": None}
        row["git_rows"], gcols, ghash = digest(con, f"g.{schema}.\"{name}\"")
        local = ROOT / "data" / "silver" / f"{name}.parquet" if schema == "silver" else None
        if local is not None and local.exists():
            row["local_rows"], lcols, lhash = digest(con, f"read_parquet('{local}')")
            row["same"] = ghash == lhash
            row["columns_only_in_git"] = sorted(set(gcols) - set(lcols))
            row["columns_only_local"] = sorted(set(lcols) - set(gcols))
        report.append(row)
    (out / "compare.json").write_text(json.dumps(report, indent=1))
    diff = [r for r in report if r["same"] is False]
    print(f"git data: {len(report)} tables exported to {out}")
    print(f"silver tables that differ from local: {len(diff)}")
    for r in diff:
        print(f"  {r['table']}: git {r['git_rows']:,} rows, local {r['local_rows']:,} rows"
              + (f" | only in git: {r['columns_only_in_git']}" if r.get("columns_only_in_git") else ""))
    if a.adopt and diff:
        keep = out / "local_silver"
        keep.mkdir(exist_ok=True)
        for r in diff:
            name = r["table"].split(".", 1)[1]
            src = ROOT / "data" / "silver" / f"{name}.parquet"
            shutil.copy2(src, keep / src.name)                        # the old local file, kept
            shutil.copy2(out / "silver" / f"{name}.parquet", src)      # git's version
            print(f"  adopted git's {name} (old local copy in {keep})")
        print("next: delim --refresh-only")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
