"""Local data store: run folders, manifests and the DuckDB read layer (task T0.6).

Plain words:
- Every pipeline run writes into its OWN folder: data/gold/runs/<run_id>/  (never overwritten).
- Each run folder has manifest.json saying how the numbers were made
  (config, input fingerprints, git commit, time, success/failure, sample or real data).
- DuckDB is only a READ layer of views over Parquet files. refresh_duckdb() is the only
  function that writes to the .duckdb file - one writer, so parallel jobs never collide.
"""
from __future__ import annotations

import hashlib
import json
import sys
import os
import platform
import subprocess
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = PROJECT_ROOT / "data"
DB_FILENAME = "delimitation.duckdb"
LAYERS = ("bronze", "silver", "gold")


# ---------------------------------------------------------------- helpers
def ensure_layout(data_dir: Path = DEFAULT_DATA_DIR) -> None:
    """Create data/bronze, data/silver, data/gold/runs if missing."""
    for layer in LAYERS:
        (data_dir / layer).mkdir(parents=True, exist_ok=True)
    (data_dir / "gold" / "runs").mkdir(parents=True, exist_ok=True)


def file_sha256(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def git_commit(root: Path = PROJECT_ROOT) -> str | None:
    """Current git commit (with '-dirty' if there are uncommitted changes), or None."""
    try:
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=root,
                             capture_output=True, text=True, timeout=10, check=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain"], cwd=root,
                               capture_output=True, text=True, timeout=10).stdout.strip()
        return f"{sha}-dirty" if dirty else sha
    except Exception:
        return None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def new_run_id(config_version: str, stage: str, scenario: str, now: datetime | None = None) -> str:
    """e.g. 0.1.0_allocation_base_20261206T090000123456Z"""
    now = now or _now()
    return f"{config_version}_{stage}_{scenario}_{now:%Y%m%dT%H%M%S%f}Z"


# ---------------------------------------------------------------- runs
@dataclass
class Run:
    """A single pipeline run. Use as a context manager:

        with Run(data_dir, run_id, ...) as run:
            run.add_input(path)
            run.write_table("allocation", df)

    On exit the manifest is written with status 'success' or 'failed'.
    """
    data_dir: Path
    run_id: str
    stage: str
    scenario: str
    config_version: str
    config_path: Path
    data_kind: str = "REAL"            # "SAMPLE" for synthetic test data - shown on the dashboard
    parameters: dict = field(default_factory=dict)
    inputs: list = field(default_factory=list)
    outputs: list = field(default_factory=list)

    @property
    def folder(self) -> Path:
        return self.data_dir / "gold" / "runs" / self.run_id

    def __enter__(self) -> "Run":
        ensure_layout(self.data_dir)
        self.folder.mkdir(parents=False, exist_ok=False)   # never overwrite a run
        self._t0 = time.time()
        self._started = _now().isoformat()
        return self

    def add_input(self, path: str | Path, rows: int | None = None) -> None:
        p = Path(path)
        self.inputs.append({"path": str(p), "sha256": file_sha256(p), "rows": rows})

    def write_table(self, name: str, df: pd.DataFrame) -> Path:
        out = self.folder / f"{name}.parquet"
        df.to_parquet(out, index=False)
        self.outputs.append({"name": name, "path": out.name, "rows": int(len(df))})
        return out

    def __exit__(self, exc_type, exc, tb) -> bool:
        manifest = {
            "run_id": self.run_id,
            "stage": self.stage,
            "scenario": self.scenario,
            "status": "failed" if exc_type else "success",
            "error": f"{exc_type.__name__}: {exc}" if exc_type else None,
            "data_kind": self.data_kind,
            "config_version": self.config_version,
            "config_sha256": file_sha256(self.config_path),
            "parameters": self.parameters,
            "git_commit": git_commit(),
            "python": platform.python_version(),
            "started_at": self._started,
            "finished_at": _now().isoformat(),
            "duration_s": round(time.time() - self._t0, 3),
            "inputs": self.inputs,
            "outputs": self.outputs,
        }
        tmp = self.folder / "manifest.json.tmp"                  # write then rename: never a half-written manifest
        tmp.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        os.replace(tmp, self.folder / "manifest.json")
        return False   # never swallow the error


def list_runs(data_dir: Path = DEFAULT_DATA_DIR) -> list[dict]:
    """All run manifests, oldest first."""
    runs_dir = data_dir / "gold" / "runs"
    manifests = []
    if runs_dir.exists():
        for m in runs_dir.glob("*/manifest.json"):
            try:
                manifests.append(json.loads(m.read_text(encoding="utf-8")))
            except (OSError, ValueError) as e:                   # one damaged manifest must not stop everything
                print(f"Skipping unreadable run manifest {m}: {e}", file=sys.stderr)
    return sorted(manifests, key=lambda m: m["finished_at"])


def latest_successful_run(data_dir: Path = DEFAULT_DATA_DIR, stage: str | None = None,
                          scenario: str | None = None) -> dict | None:
    ok = [m for m in list_runs(data_dir) if m["status"] == "success"
          and (stage is None or m["stage"] == stage) and (scenario is None or m["scenario"] == scenario)]
    return ok[-1] if ok else None


# ---------------------------------------------------------------- DuckDB read layer
def _sql_path(p: Path) -> str:
    return str(p).replace("'", "''")


def refresh_duckdb(data_dir: Path = DEFAULT_DATA_DIR) -> Path:
    """THE ONLY WRITER to the .duckdb file. Rebuilds views:

    silver.<table>      -> data/silver/<table>.parquet
    gold.<table>        -> that table from the LATEST successful run of EACH (stage, scenario),
                           unioned across scenarios (has a run_id column)
    gold.runs           -> one row per run manifest (success and failed)
    """
    import duckdb

    ensure_layout(data_dir)
    db_path = data_dir / DB_FILENAME
    con = duckdb.connect(str(db_path))
    try:
        for layer in LAYERS:
            con.execute(f"CREATE SCHEMA IF NOT EXISTS {layer}")

        for pq in sorted((data_dir / "silver").glob("*.parquet")):
            con.execute(f"CREATE OR REPLACE VIEW silver.{pq.stem} AS "
                        f"SELECT * FROM read_parquet('{_sql_path(pq)}')")
        # corrected geography versions (data/silver/<version>/, e.g. geo2): schema silver_<version>
        for sub in sorted(p for p in (data_dir / "silver").iterdir() if p.is_dir() and not p.name.startswith(("_", "."))):
            files = sorted(sub.glob("*.parquet"))
            if files and sub.name.isidentifier():
                con.execute(f"CREATE SCHEMA IF NOT EXISTS silver_{sub.name}")
                for pq in files:
                    con.execute(f"CREATE OR REPLACE VIEW silver_{sub.name}.{pq.stem} AS "
                                f"SELECT * FROM read_parquet('{_sql_path(pq)}')")

        runs = list_runs(data_dir)
        latest: dict[tuple, dict] = {}
        for m in runs:
            if m["status"] == "success":
                latest[(m["stage"], m["scenario"])] = m          # later overwrites earlier
        tables: dict[str, list[tuple[str, Path]]] = {}
        for m in latest.values():
            for o in m["outputs"]:
                tables.setdefault(o["name"], []).append(
                    (m["run_id"], data_dir / "gold" / "runs" / m["run_id"] / o["path"]))
        for name, parts in tables.items():
            union = " UNION ALL BY NAME ".join(
                f"SELECT *, '{rid}' AS run_id FROM read_parquet('{_sql_path(p)}')" for rid, p in parts)
            con.execute(f"CREATE OR REPLACE VIEW gold.{name} AS {union}")

        runs_df = pd.DataFrame([{**{k: m[k] for k in ("run_id", "stage", "scenario", "status", "data_kind",
                                                      "config_version", "git_commit", "started_at",
                                                      "finished_at", "duration_s", "error")},
                                 "quick": bool((m.get("parameters") or {}).get("quick", False))} for m in runs])
        if runs_df.empty:
            con.execute("CREATE OR REPLACE TABLE gold.runs (run_id VARCHAR, stage VARCHAR, scenario VARCHAR, "
                        "status VARCHAR, data_kind VARCHAR)")
        else:
            con.register("runs_df", runs_df)
            con.execute("CREATE OR REPLACE TABLE gold.runs AS SELECT * FROM runs_df")
    finally:
        con.close()
    return db_path


def _same_table(con, a: str, b: str) -> bool:
    """True when two tables have the same columns (names and types, in order) and the same rows (as multisets)."""
    ca = con.execute(f"DESCRIBE SELECT * FROM {a}").fetchall()
    cb = con.execute(f"DESCRIBE SELECT * FROM {b}").fetchall()
    if [(r[0], r[1]) for r in ca] != [(r[0], r[1]) for r in cb]:
        return False
    if con.execute(f"SELECT count(*) FROM {a}").fetchone()[0] != con.execute(f"SELECT count(*) FROM {b}").fetchone()[0]:
        return False
    return con.execute(f"SELECT count(*) FROM (SELECT * FROM {a} EXCEPT ALL SELECT * FROM {b})").fetchone()[0] == 0


DEEP_EXAMPLE_SETS = 20                    # full-run sets whose example map the dashboard can draw (_deep_block)


def export_dashboard_db(data_dir: Path = DEFAULT_DATA_DIR, out_path: Path | None = None) -> Path:
    """Copy what the dashboard reads into ONE self-contained DuckDB file (for hosting, e.g. Streamlit Community Cloud).

    The normal read layer is views over Parquet files by absolute path, which only work on this machine. This
    writes real tables instead: every gold view (latest successful run per stage and scenario), gold.runs and
    every silver table. Bronze (raw files) is never copied. Read-only for the source; overwrites out_path.
    Only aggregates are in these layers (golden rule 7), so the file holds no personal data.
    """
    import duckdb

    src = data_dir / DB_FILENAME
    if not src.exists():
        raise FileNotFoundError(f"{src} not found. Run a pipeline stage or `delim --refresh-only` first.")
    out = Path(out_path or (data_dir.parent / "deploy" / DB_FILENAME))
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    for leftover in (tmp, Path(str(tmp) + ".wal")):
        if leftover.exists():
            leftover.unlink()
    con = duckdb.connect(str(tmp))                       # the new file is the writable database ...
    try:
        con.execute(f"ATTACH '{_sql_path(src)}' AS src (READ_ONLY)")   # ... the read layer is only read
        objs = con.execute("SELECT schema_name, table_name FROM duckdb_tables() WHERE database_name = 'src' "
                           "UNION ALL SELECT schema_name, view_name FROM duckdb_views() "
                           "WHERE database_name = 'src' AND NOT internal").fetchall()
        for layer in LAYERS:
            con.execute(f"CREATE SCHEMA IF NOT EXISTS {layer}")
        n, shared = 0, 0
        copied: dict[str, list[str]] = {}            # table name -> silver schemas already holding a real copy
        for schema, name in sorted(objs):
            if schema not in ("gold", "silver") and not schema.startswith("silver_"):
                continue
            con.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
            same = None
            if schema.startswith("silver"):          # a geography version's table identical to one already copied
                for other in copied.get(name, []):   # (e.g. geo13 repeats most of geo2): store it once, view the rest
                    if _same_table(con, f'src.{other}."{name}"', f'src.{schema}."{name}"'):
                        same = other
                        break
            if same:
                con.execute(f'CREATE VIEW {schema}."{name}" AS SELECT * FROM {same}."{name}"')
                shared += 1
            elif schema == "gold" and name == "deep_assignment" and ("gold", "deep_sets") in objs:
                # a full run keeps every map (millions of rows); the dashboard shows one example map for each of the
                # DEEP_EXAMPLE_SETS most likely sets, so only those maps are copied
                con.execute(f'CREATE TABLE gold."deep_assignment" AS SELECT a.* FROM src.gold."deep_assignment" a '
                            f'JOIN (SELECT DISTINCT scenario_id, CAST(district_code AS VARCHAR) AS dc, example_map '
                            f'FROM src.gold."deep_sets" WHERE option <= {DEEP_EXAMPLE_SETS}) s '
                            f'ON a.scenario_id = s.scenario_id AND CAST(a.district_code AS VARCHAR) = s.dc '
                            f'AND a.map_no = s.example_map')
            else:
                con.execute(f'CREATE TABLE {schema}."{name}" AS SELECT * FROM src.{schema}."{name}"')
                if schema.startswith("silver"):
                    copied.setdefault(name, []).append(schema)
            n += 1
        con.execute("DETACH src")
        con.execute("CHECKPOINT")
    finally:
        con.close()
    os.replace(tmp, out)
    print(f"Exported {n} tables to {out} ({out.stat().st_size / 1e6:.1f} MB; {shared} identical geography-version "
          "tables stored once and shown as views)")
    xz = pack_hosted_db(out)
    print(f"Compressed copy for GitHub (limit 100 MB): {xz} ({xz.stat().st_size / 1e6:.1f} MB). Commit this file; "
          f"the app unpacks it on first start.")
    return out


HOSTED_XZ_SUFFIX = ".xz"


def pack_hosted_db(db: Path) -> Path:
    """xz-compressed copy of the exported database (GitHub refuses files over 100 MB; DuckDB files shrink a lot)."""
    import lzma
    import shutil

    out = Path(str(db) + HOSTED_XZ_SUFFIX)
    tmp = out.with_name(out.name + ".tmp")
    with open(db, "rb") as src_, lzma.open(tmp, "wb", preset=6) as dst:
        shutil.copyfileobj(src_, dst, length=1 << 20)
    os.replace(tmp, out)
    return out


def hosted_db(deploy_dir: Path, unpack_dir: Path | None = None) -> Path | None:
    """The hosted copy of the database: deploy/delimitation.duckdb, or the compressed deploy/delimitation.duckdb.xz
    unpacked once into a cache folder (keyed by the archive's size and time, so a new push unpacks again).
    None when neither exists."""
    import lzma
    import shutil
    import tempfile

    raw = deploy_dir / DB_FILENAME
    if raw.exists():
        return raw
    xz = Path(str(raw) + HOSTED_XZ_SUFFIX)
    if not xz.exists():
        return None
    st_ = xz.stat()
    base = Path(unpack_dir or os.environ.get("DELIM_UNPACK_DIR") or Path(tempfile.gettempdir()) / "delimitation_hosted")
    out = base / f"{st_.st_size}_{int(st_.st_mtime)}" / DB_FILENAME
    if not out.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(out.name + f".{os.getpid()}.tmp")
        with lzma.open(xz, "rb") as src_, open(tmp, "wb") as dst:
            shutil.copyfileobj(src_, dst, length=1 << 20)
        os.replace(tmp, out)                       # atomic: two sessions starting at once never see half a file
    return out
