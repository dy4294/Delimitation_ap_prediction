"""T6.1: read layer for the Streamlit dashboard. Reads only, computes nothing new.

The app (`app/Home.py`) asks this module for tables; this module asks DuckDB (read-only) for views built by
`store.refresh_duckdb()`. Every answer carries where it came from (scenario, run, config version, data kind)
so the page can show it next to the number (golden rule 4, T6.5).

The SQL is plain enough to run on SQLite too (tests use SQLite with attached `gold` / `silver` schemas).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import pandas as pd

from .config import Config

# Pipeline stages the dashboard knows, in the order they are run, with the command that produces them.
STAGES = [
    ("allocation", "Seats per district (F1-F6)", "delim --stage allocation --scenario {s}"),
    ("seed_maps", "One starting map per district", "delim --stage seed_maps --scenario {s}"),
    ("ensemble", "Simulated legal maps (ReCom)", "delim --stage ensemble --scenario {s}"),
    ("pc_grouping", "Lok Sabha seats on every map", "delim --stage pc_grouping --scenario {s}"),
    ("reservation", "SC / ST / women's reservation on every map", "delim --stage reservation --scenario {s}"),
]
STATUS_ORDER = {"CONFIRMED": 0, "PENDING": 1, "ASSUMED": 2}


@dataclass(frozen=True)
class Source:
    """Where a number comes from - shown under every number on the dashboard."""
    scenario: str
    stage: str
    run_id: str
    config_version: str
    data_kind: str
    finished_at: str

    @property
    def synthetic(self) -> bool:
        return str(self.data_kind).lower() != "real"

    def label(self) -> str:
        kind = "SYNTHETIC sample data" if self.synthetic else "real data"
        return f"scenario {self.scenario} · config v{self.config_version} · run {self.run_id} · {kind}"


class DashboardData:
    """`query(sql, params) -> DataFrame` and `tables` ({'gold.allocation', ...}) are injected so the class can be
    tested without DuckDB. Use `DashboardData.from_duckdb(path)` in the app."""

    def __init__(self, query: Callable[[str, tuple], pd.DataFrame], tables: set[str]):
        self._q = query
        self.tables = set(tables)

    @classmethod
    def from_duckdb(cls, db_path: str | Path) -> "DashboardData":
        import duckdb

        db_path = Path(db_path)
        if not db_path.exists():
            raise FileNotFoundError(f"{db_path} not found. Run a pipeline stage or `delim --refresh-only` first.")
        con = duckdb.connect(str(db_path), read_only=True)      # the dashboard never writes

        def query(sql: str, params: tuple = ()) -> pd.DataFrame:
            return con.execute(sql, list(params)).df()

        names = query("SELECT table_schema || '.' || table_name AS t FROM information_schema.tables")["t"]
        return cls(query, set(names))

    # ------------------------------------------------------------------ runs
    def has(self, name: str) -> bool:
        return f"gold.{name}" in self.tables

    def runs(self) -> pd.DataFrame:
        if not self.has("runs"):
            return pd.DataFrame(columns=["run_id", "stage", "scenario", "status", "data_kind"])
        r = self._q("SELECT * FROM gold.runs", ())     # the empty-database table has no finished_at column
        return r.sort_values("finished_at", kind="stable") if "finished_at" in r.columns else r

    def scenarios(self) -> list[str]:
        """Scenarios with at least one successful run; 'base' first."""
        r = self.runs()
        s = sorted(set(r.loc[r["status"] == "success", "scenario"]))
        return sorted(s, key=lambda x: (x != "base", x))

    def latest(self, scenario: str) -> dict[str, Source]:
        """Latest successful run per stage for a scenario (the same runs the gold views point at)."""
        r = self.runs()
        r = r[(r["status"] == "success") & (r["scenario"] == scenario)]
        out = {}
        for _, row in r.iterrows():                               # ordered by finished_at: later wins
            out[row["stage"]] = Source(scenario, row["stage"], row["run_id"], str(row.get("config_version", "")),
                                       str(row.get("data_kind", "")), str(row.get("finished_at", "")))
        return out

    def pipeline_status(self, scenario: str, config_version: str | None = None) -> pd.DataFrame:
        """One row per known stage: done or not, run, config version, and the command to (re)run it."""
        latest = self.latest(scenario)
        rows = []
        for stage, what, cmd in STAGES:
            s = latest.get(stage)
            rows.append({"stage": stage, "what": what, "done": s is not None,
                         "run_id": s.run_id if s else None, "config_version": s.config_version if s else None,
                         "stale": bool(s and config_version and s.config_version != config_version),
                         "finished_at": s.finished_at if s else None, "command": cmd.format(s=scenario)})
        return pd.DataFrame(rows)

    # ------------------------------------------------------------------ tables
    def table(self, name: str, scenario: str) -> pd.DataFrame:
        """gold.<name> rows for one scenario (empty frame if the table is not built yet)."""
        if not self.has(name):
            return pd.DataFrame()
        return self._q(f"SELECT * FROM gold.{name} WHERE scenario_id = ?", (scenario,))

    def headline(self, scenario: str) -> dict:
        """The few numbers on the home page. Missing pieces are None, never guessed."""
        h: dict = {"seats_ac": None, "seats_pc": None, "population": None, "districts": None,
                   "districts_red": None, "districts_amber": None, "maps": None, "reserved": None}
        s = self.table("allocation_summary", scenario)
        if len(s):
            r = s.iloc[0]
            for k in ("seats_ac", "seats_pc", "population", "districts", "districts_red", "districts_amber"):
                h[k] = r[k].item() if hasattr(r[k], "item") else r[k]
        if self.has("ensemble_maps"):
            n = self._q("SELECT COUNT(DISTINCT map_no) AS n FROM gold.ensemble_maps WHERE scenario_id = ?",
                        (scenario,))["n"]
            h["maps"] = int(n.iloc[0]) if len(n) and n.iloc[0] else None
        rc = self.table("reservation_counts", scenario)
        if len(rc):
            h["reserved"] = {(r.level, r.category): (int(r.seats), int(r.women_seats)) for r in rc.itertuples()}
        return h


# ---------------------------------------------------------------------- rules
def rule_status_table(cfg: Config) -> pd.DataFrame:
    """Every rule with its value and status, unsettled ones first (for the Rules status panel)."""
    rows = [{"rule": r.name, "value": r.value if not isinstance(r.value, (dict, list)) or len(str(r.value)) < 60
             else f"{type(r.value).__name__} ({len(r.value)} items)", "status": r.status, "source": r.source}
            for r in cfg.rules.values()]
    df = pd.DataFrame(rows)
    df["value"] = df["value"].astype(str)
    return df.sort_values("status", key=lambda s: s.map(STATUS_ORDER), ascending=False,
                          kind="stable").reset_index(drop=True)


def status_counts(cfg: Config) -> dict[str, int]:
    out = {k: 0 for k in STATUS_ORDER}
    for r in cfg.rules.values():
        out[r.status] += 1
    return out
