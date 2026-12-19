"""T6.1: read layer for the Streamlit dashboard. Reads only, computes nothing new.

The app (`app/Home.py`) asks this module for tables; this module asks DuckDB (read-only) for views built by
`store.refresh_duckdb()`. Every answer carries where it came from (scenario, run, config version, data kind)
so the page can show it next to the number (golden rule 4, T6.5).

The SQL is plain enough to run on SQLite too (tests use SQLite with attached `gold` / `silver` schemas).
"""
from __future__ import annotations

import re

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
    ("mandals", "How mandals fall into seats (district page)", "delim --stage mandals --scenario {s}"),
    ("urban", "Urban / rural mix of the seats", "delim --stage urban --scenario {s}"),
    ("combos", "Seat combinations per mandal", "delim --stage combos --scenario {s}"),
    ("ur_sets", "Urban / rural pieces of mixed mandals (test)", "delim --stage ur_sets --scenario {s}"),
    ("set_votes", "Past results and coverage of every district set", "delim --stage set_votes --scenario {s}"),
    ("deep", "Full run of one district (many long chains)", "scripts/deep_district.sh LGD-519 {s}"),
    ("deep_report", "Full run: sets, coverage, checks", "delim --stage deep_report --scenario {s} --district LGD-519"),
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
    quick: bool = False

    @property
    def synthetic(self) -> bool:
        return str(self.data_kind).lower() != "real"

    def label(self) -> str:
        kind = "SYNTHETIC sample data" if self.synthetic else "real data"
        quick = " · QUICK test run" if self.quick else ""
        return f"scenario {self.scenario} · config v{self.config_version} · run {self.run_id} · {kind}{quick}"


class DashboardData:
    """`query(sql, params) -> DataFrame` and `tables` ({'gold.allocation', ...}) are injected so the class can be
    tested without DuckDB. Use `DashboardData.from_duckdb(path)` in the app."""

    def __init__(self, query: Callable[[str, tuple], pd.DataFrame], tables: set[str]):
        self._q = query
        self.tables = set(tables)
        self.cfg_raw: dict | None = None          # set by the app: lets pipeline_status use results_valid_from
        self.geo: str | None = None               # corrected geography version read by for_geo()

    @classmethod
    def from_duckdb(cls, db_path: str | Path) -> "DashboardData":
        import duckdb

        db_path = Path(db_path)
        if not db_path.exists():
            raise FileNotFoundError(f"{db_path} not found. Run a pipeline stage or `delim --refresh-only` first.")
        def query(sql: str, params: tuple = ()) -> pd.DataFrame:
            # a short read-only connection per query: never holds the file open, so `delim` can refresh the views
            # while the dashboard runs, and two browser tabs re-running at once never share a connection
            con = duckdb.connect(str(db_path), read_only=True)
            try:
                return con.execute(sql, list(params)).df()
            finally:
                con.close()

        names = query("SELECT table_schema || '.' || table_name AS t FROM information_schema.tables")["t"]
        return cls(query, set(names))

    def for_geo(self, version: str | None) -> "DashboardData":
        """The same data, but every `silver.<table>` read takes the corrected geography version's copy
        (schema silver_<version>, from data/silver/<version>/) when it has one. The original object is unchanged,
        so pages on the original tables are not affected."""
        if not version:
            return self
        schema = f"silver_{version}"
        have = {t.split(".", 1)[1] for t in self.tables if t.startswith(schema + ".")}
        if not have:
            return self
        pat, q0 = re.compile(r"\bsilver\.(\w+)"), self._q

        def query(sql: str, params: tuple = ()) -> pd.DataFrame:
            return q0(pat.sub(lambda m: f"{schema}.{m.group(1)}" if m.group(1) in have else m.group(0), sql), params)
        d = DashboardData(query, self.tables | {f"silver.{t}" for t in have})
        d.cfg_raw, d.geo = self.cfg_raw, version
        return d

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
                                       str(row.get("data_kind", "")), str(row.get("finished_at", "")),
                                       bool(row.get("quick", False) == True))  # noqa: E712 (NaN-safe)
        return out

    def pipeline_status(self, scenario: str, config_version: str | None = None) -> pd.DataFrame:
        """One row per known stage: done or not, run, config version, and the command to (re)run it."""
        latest = self.latest(scenario)
        rows = []
        for stage, what, cmd in STAGES:
            s = latest.get(stage)
            rows.append({"stage": stage, "what": what, "done": s is not None,
                         "run_id": s.run_id if s else None, "config_version": s.config_version if s else None,
                         "stale": bool(s and config_version and (is_stale(stage, s.config_version, self.cfg_raw)
                                                                  if self.cfg_raw is not None
                                                                  else s.config_version != config_version)),
                         "finished_at": s.finished_at if s else None, "command": cmd.format(s=scenario)})
        return pd.DataFrame(rows)

    # ------------------------------------------------------------------ tables
    def table(self, name: str, scenario: str) -> pd.DataFrame:
        """gold.<name> rows for one scenario (empty frame if the table is not built yet)."""
        if not self.has(name):
            return pd.DataFrame()
        return self._q(f"SELECT * FROM gold.{name} WHERE scenario_id = ?", (scenario,))

    def rows(self, name: str, scenario: str, **eq) -> pd.DataFrame:
        """gold.<name> rows for one scenario filtered by column = value (filtering happens in the database)."""
        if not self.has(name):
            return pd.DataFrame()
        where = " AND ".join(["scenario_id = ?"] + [f"{k} = ?" for k in eq])
        return self._q(f"SELECT * FROM gold.{name} WHERE {where}", (scenario, *eq.values()))

    def maps_from_quick_run(self, scenario: str) -> bool:
        s = self.latest(scenario).get("ensemble")
        return bool(s and s.quick)

    # ------------------------------------------------------------------ district page
    def districts(self, scenario: str) -> pd.DataFrame:
        """district_overview (from the mandals stage), sorted by name."""
        d = self.table("district_overview", scenario)
        return d.sort_values("district_name").reset_index(drop=True) if len(d) else d

    def district_mandals(self, scenario: str, district_code: str) -> pd.DataFrame:
        m = self.rows("mandal_seats", scenario, district_code=district_code)
        return m.sort_values("population", ascending=False).reset_index(drop=True) if len(m) else m

    def district_pairs(self, scenario: str, district_code: str) -> pd.DataFrame:
        """Mandal pairs with names, most often together first."""
        p = self.rows("mandal_pairs", scenario, district_code=district_code)
        if p.empty:
            return p
        names = self.district_mandals(scenario, district_code).set_index("mandal_code")["mandal_name"]
        p["mandal_a"], p["mandal_b"] = p["mandal_code_a"].map(names), p["mandal_code_b"].map(names)
        return p.sort_values("p_same_seat", ascending=False).reset_index(drop=True)

    def map_numbers(self, scenario: str) -> list[int]:
        if not self.has("district_overview") or not self.has("ac_mandals"):
            return []
        r = self._q("SELECT DISTINCT map_no FROM gold.ac_mandals WHERE scenario_id = ? ORDER BY map_no", (scenario,))
        return [int(x) for x in r["map_no"]]

    def district_map(self, scenario: str, district_code: str, map_no: int) -> pd.DataFrame:
        """One simulated map of one district: per AC its PC, category, deviation and the mandals in it."""
        am = self.rows("ac_mandals", scenario, district_code=district_code, map_no=int(map_no))
        if am.empty:
            return am
        names = self.district_mandals(scenario, district_code).set_index("mandal_code")["mandal_name"]
        am["mandal_name"] = am["mandal_code"].map(names).fillna(am["mandal_code"])
        am = am.sort_values(["ac_id", "population"], ascending=[True, False])
        am["piece"] = am.apply(lambda r: r["mandal_name"] + ("" if r["share_of_mandal"] > 0.999
                                                             else f" ({r['share_of_mandal']:.0%})"), axis=1)
        out = am.groupby("ac_id").agg(population=("population", "sum"), mandals=("piece", "; ".join),
                                      mandals_count=("mandal_code", "nunique")).reset_index()
        em = self.rows("ensemble_maps", scenario, district_code=district_code, map_no=int(map_no))
        if len(em):
            out = out.merge(em[["ac_id", "pc_no", "deviation", "sc_share", "st_share", "category"]], on="ac_id",
                            how="left")
        return out

    # ------------------------------------------------------------------ predicted seats page
    def predicted_seats(self, scenario: str, district_code: str) -> pd.DataFrame:
        p = self.rows("predicted_seats", scenario, district_code=district_code)
        return p.sort_values("ac_id").reset_index(drop=True) if len(p) else p

    def predicted_mandals(self, scenario: str, district_code: str) -> pd.DataFrame:
        return self.rows("predicted_mandals", scenario, district_code=district_code)

    def seat_votes(self, scenario: str, district_code: str, party: str, year: int,
                   election: str = "Assembly") -> pd.DataFrame:
        return self.rows("predicted_seat_votes", scenario, district_code=district_code, party=party, year=int(year),
                         election=election)

    def vote_options(self, scenario: str) -> tuple[list[str], list[tuple[int, str]]]:
        """Parties and (year, election) pairs in predicted_seat_votes, latest first (empty if no votes imported)."""
        if not self.has("predicted_seat_votes"):
            return [], []
        r = self._q("SELECT DISTINCT party, year, election FROM gold.predicted_seat_votes WHERE scenario_id = ?",
                    (scenario,))
        el = sorted({(int(y), str(e)) for y, e in zip(r["year"], r["election"])}, key=lambda t: (-t[0], t[1]))
        return sorted(r["party"].unique()), el

    def mandal_votes(self, district_code: str, year: int, election: str = "Assembly") -> pd.DataFrame:
        """silver.mandal_votes for one district (district_code 'LGD-519' or 519), year and election."""
        if "silver.mandal_votes" not in self.tables:
            return pd.DataFrame()
        code = int(str(district_code).replace("LGD-", ""))
        return self._q("SELECT * FROM silver.mandal_votes WHERE district_code = ? AND year = ? AND election = ?",
                       (code, int(year), election))

    # ------------------------------------------------------------------ map page
    def silver_rows(self, name: str, where: str = "", params: tuple = ()) -> pd.DataFrame:
        if f"silver.{name}" not in self.tables:
            return pd.DataFrame()
        return self._q(f"SELECT * FROM silver.{name}" + (f" WHERE {where}" if where else ""), params)

    def map_villages(self, scenario: str, district_code: str | None) -> pd.DataFrame:
        """Village outlines of a district (None = whole state) with each block's predicted seat and 2008 AC."""
        if district_code is None:
            v = self.silver_rows("map_villages")
            ns = self.table("predicted_node_seat", scenario)
            nodes = self.silver_rows("graph_nodes")
        else:
            code = int(str(district_code).replace("LGD-", ""))
            v = self.silver_rows("map_villages", "district_code = ?", (code,))
            ns = self.rows("predicted_node_seat", scenario, district_code=district_code)
            nodes = self.silver_rows("graph_nodes", "district_code = ?", (code,))
        if v.empty:
            return v
        if len(ns):
            v = v.merge(ns[["node_id", "predicted_seat"]], on="node_id", how="left")
        if len(nodes) and "ac_2008_no" in nodes.columns:
            v = v.merge(nodes[["node_id", "ac_2008_no"]], on="node_id", how="left")
        return v

    def map_mandals(self, mandal_codes: list[str]) -> pd.DataFrame:
        if not mandal_codes:
            return pd.DataFrame()
        marks = ",".join("?" * len(mandal_codes))
        return self.silver_rows("map_mandals", f"mandal_2011_code IN ({marks})", tuple(mandal_codes))

    def map_acs(self, ac_nos: list[int]) -> pd.DataFrame:
        if not ac_nos:
            return pd.DataFrame()
        marks = ",".join("?" * len(ac_nos))
        return self.silver_rows("map_acs_2008", f"ac_2008_no IN ({marks})", tuple(int(a) for a in ac_nos))

    def current_acs(self, scenario: str, district_code: str) -> pd.DataFrame:
        """2008 constituencies with people in this district (+ city-only ones of its cities)."""
        c = self.rows("current_to_new", scenario, district_code=district_code)
        if c.empty:
            return c
        out = c.groupby(["ac_2008", "ac_2008_name"], as_index=False)["population"].sum()
        cities = [a.replace("city wards: ", "") for a in out["ac_2008"] if a.startswith("city wards")]
        extra = self.silver_rows("ac_2008_city")
        if len(extra) and cities:
            extra = extra[extra["city"].isin(cities)]
            out = pd.concat([out, pd.DataFrame({"ac_2008": extra["ac_2008_no"].astype(int).astype(str),
                                                "ac_2008_name": extra["ac_name"] + " (city)", "population": 0})])
        return out.drop_duplicates("ac_2008").reset_index(drop=True)

    def moves_of(self, scenario: str, ac_2008: str) -> tuple[pd.DataFrame, str | None]:
        """Where a 2008 constituency's people go. City-only constituencies return their city's ward rows + city."""
        c = self.rows("current_to_new", scenario, ac_2008=str(ac_2008))
        if len(c):
            return c.sort_values("population", ascending=False), None
        city = self.silver_rows("ac_2008_city", "ac_2008_no = ?", (int(ac_2008),)) if str(ac_2008).isdigit() \
            else pd.DataFrame()
        if city.empty:
            return c, None
        name = city["city"].iloc[0]
        return self.rows("current_to_new", scenario, ac_2008=f"city wards: {name}"), name

    def seat_lines(self, scenario: str, district_code: str | None) -> pd.DataFrame:
        """Borders between predicted seats (for drawing seat outlines)."""
        if not self.has("predicted_seat_lines"):
            return pd.DataFrame()
        if district_code is None:
            return self.table("predicted_seat_lines", scenario)
        return self._q("SELECT * FROM gold.predicted_seat_lines WHERE scenario_id = ? AND (district_code = ? OR "
                       "district_b = ?)", (scenario, district_code, district_code))

    def ac_names(self) -> dict:
        """2008 constituency number -> title-case name."""
        a = self.silver_rows("ac_2008")
        if a.empty:
            return {}
        import re
        fix = lambda x: re.sub(r"\((sc|st)\)", lambda m: f"({m.group(1).upper()})", str(x).title(), flags=re.I)  # noqa: E731
        return {int(n): fix(x) for n, x in zip(a["ac_2008_no"], a["ac_name"]) if not pd.isna(n)}

    def mandal_record(self, scenario: str, district_code: str | None, party: str, election: str) -> pd.DataFrame:
        if district_code is None:
            return self.rows("mandal_record", scenario, party=party, election=election)
        return self.rows("mandal_record", scenario, district_code=district_code, party=party, election=election)

    def mandal_coverage(self, scenario: str, district_code: str | None, election: str) -> pd.DataFrame:
        """Per mandal: coverage_<year> (valid votes / adults) from any party's row: tells 'party not on the ballot'
        apart from 'no usable votes' even when the chosen party has no row at all."""
        if not self.has("mandal_record"):
            return pd.DataFrame()
        r = (self.rows("mandal_record", scenario, election=election) if district_code is None else
             self.rows("mandal_record", scenario, district_code=district_code, election=election))
        cols = [c for c in r.columns if c.startswith("coverage_")]
        return r[["mandal_code"] + cols].drop_duplicates("mandal_code") if len(r) and cols else pd.DataFrame()

    def seat_record(self, scenario: str, district_code: str, party: str, election: str) -> pd.DataFrame:
        return self.rows("predicted_seat_record", scenario, district_code=district_code, party=party,
                         election=election)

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
def _ver(v) -> tuple:
    try:
        return tuple(int(x) for x in str(v).split("."))
    except ValueError:
        return (0,)


def is_stale(stage: str, run_version: str, cfg_raw: dict) -> bool:
    """A run is out of date only when a setting it depends on changed after it ran: config `results_valid_from`
    names, per stage (or `default`), the first config version whose results are still current. Display-only
    config changes therefore do not flag every result as stale."""
    vf = (cfg_raw or {}).get("results_valid_from") or {}
    since = vf.get(stage, vf.get("default"))
    if since is None:
        return str(run_version) != str((cfg_raw or {}).get("version"))
    return _ver(run_version) < _ver(since)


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


# ---------------------------------------------------------------------- colours
def _hex(c: str) -> tuple[int, int, int]:
    c = c.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def share_style(share, low: str = "#f7fbff", high: str = "#08306b", top: float = 0.70) -> str:
    """CSS for a table cell: background from `low` (0%) to `high` (`top` or more), readable text colour.
    One neutral scale for every party (golden rule 8)."""
    if share is None or pd.isna(share):
        return ""
    t = max(0.0, min(1.0, float(share) / top)) if top > 0 else 0.0
    a, b = _hex(low), _hex(high)
    r, g, bl = (round(x + (y - x) * t) for x, y in zip(a, b))
    text = "#ffffff" if t > 0.55 else "#111111"
    return f"background-color: #{r:02x}{g:02x}{bl:02x}; color: {text}"


# ---------------------------------------------------------------------- map colours (display only)
SEAT_PALETTE = ["#4e79a7", "#f28e2b", "#59a14f", "#e15759", "#76b7b2", "#edc948", "#b07aa1", "#ff9da7",
                "#9c755f", "#86bcb6", "#d37295", "#a0cbe8", "#8cd17d", "#f1ce63", "#bab0ac", "#499894"]


# One reservation colour scale for every view (display only). Purple / orange stay apart for colour-blind
# readers; shades are bins of "share of maps on which the seat is reserved": under 50%, 50-80%, 80%+.
# A seat counts as SC / ST in a set only when it is reserved on at least half of that set's maps (RES_CUT[0]).
RES_SCALE = {"SC": ["#e9d7fe", "#b692f6", "#6941c6"], "ST": ["#fddcab", "#f38744", "#b54708"], "GEN": "#eef0f3",
             "cut": [0.5, 0.8], "pill": {"SC": ["#f4ebff", "#6941c6"], "ST": ["#fef6ee", "#b54708"],
                                         "GEN": ["#f2f4f7", "#475467"]}}


def res_shade(cat: str, share: float | None) -> str:
    """Fill colour for a seat reserved `cat` on `share` of the maps (0-1); General grey otherwise."""
    if cat not in ("SC", "ST"):
        return RES_SCALE["GEN"]
    f = 1.0 if share is None else float(share)
    lo, hi = RES_SCALE["cut"]
    return RES_SCALE[cat][0 if f < lo else (1 if f < hi else 2)]


def seat_colour(seat_ids: list[str]) -> dict:
    """Stable categorical colour per seat id (RGB list)."""
    return {s: list(_hex(SEAT_PALETTE[i % len(SEAT_PALETTE)])) for i, s in enumerate(sorted(set(seat_ids)))}


def reserved_odds(row) -> tuple[str | None, int | None, int | None]:
    """(category on the shown map, maps where the same area is reserved that way, maps in total) for a seat row."""
    cat = getattr(row, "category", None)
    if cat not in ("SC", "ST"):
        return cat, None, None
    k = getattr(row, "maps_sc" if cat == "SC" else "maps_st", None)
    n = getattr(row, "maps_total", None)
    if k is None or n is None or pd.isna(k) or pd.isna(n):
        return cat, None, None
    return cat, int(k), int(n)


def seat_labels(seats: pd.DataFrame, district_names: dict) -> dict:
    """'LGD-745-02' -> 'Alluri Sitharama Raju 2 (ST, 18/20 maps)': readable seat names. Reservation varies between
    simulated maps, so it always carries how many maps reserve the same area (numbers are labels, not official)."""
    out = {}
    for r in seats.itertuples(index=False):
        d, n = r.ac_id.rsplit("-", 1)
        cat, k, tot = reserved_odds(r)
        tag = "" if cat not in ("SC", "ST") else (f" ({cat}, {k}/{tot} maps)" if k is not None else f" ({cat})")
        out[r.ac_id] = f"{district_names.get(d, d)} {int(n)}{tag}"
    return out


def party_label(p: str, labels: dict | None = None) -> str:
    """Display name of a party column or bloc (config dashboard.party_labels), e.g. OTHER_PARTIES -> Others."""
    return (labels or {}).get(p, p)


def share_colour(share, low: str = "#f7fbff", high: str = "#08306b", top: float = 0.70) -> list:
    """Vote share -> RGB on one neutral sequential scale (white 0% -> dark `top`+); None -> grey."""
    if share is None or pd.isna(share):
        return [200, 200, 200]
    t = max(0.0, min(1.0, float(share) / top)) if top > 0 else 0.0
    a, b = _hex(low), _hex(high)
    return [round(x + (y - x) * t) for x, y in zip(a, b)]


def view_for(xs: list, ys: list, width_px: int = 900, height_px: int = 580, pad: float = 1.15) -> dict:
    """Centre and zoom that fit the given longitudes / latitudes into a deck.gl map of this size
    (deck.gl / Mapbox zoom 0 = a 512-px world)."""
    import math
    lon_span = max(max(xs) - min(xs), 0.02)
    lat_mid = (max(ys) + min(ys)) / 2
    lat_span = max(max(ys) - min(ys), 0.02) / math.cos(math.radians(lat_mid))
    z_lon = math.log2(width_px * 360 / (512 * lon_span * pad))
    z_lat = math.log2(height_px * 360 / (512 * lat_span * pad))
    return {"longitude": (min(xs) + max(xs)) / 2, "latitude": lat_mid, "zoom": max(4.5, min(13.0, min(z_lon, z_lat)))}


def class_of(share, breaks: list) -> int | None:
    """Index of the class a share falls in (0 .. len(breaks)); None if missing."""
    if share is None or pd.isna(share):
        return None
    return sum(1 for b in breaks if share >= b)


def class_colour(share, breaks: list, palette: list, no_data: str = "#bdbdbd") -> list:
    i = class_of(share, breaks)
    return list(_hex(no_data if i is None else palette[i]))


def class_labels(breaks: list) -> list[str]:
    """['under 30%', '30-40%', ..., '60%+']"""
    pct = [round(b * 100) for b in breaks]
    return [f"under {pct[0]}%"] + [f"{a}-{b}%" for a, b in zip(pct, pct[1:])] + [f"{pct[-1]}%+"]


def class_style(share, breaks: list, palette: list) -> str:
    """CSS for a table cell coloured with the same classes as the map."""
    i = class_of(share, breaks)
    if i is None:
        return ""
    r, g, b = _hex(palette[i])
    text = "#ffffff" if (0.299 * r + 0.587 * g + 0.114 * b) < 140 else "#111111"
    return f"background-color: {palette[i]}; color: {text}"


COUNT_WORDS = ["Never", "Once", "Twice", "All three"]
FREQ_WORDS = ["Never", "Some", "Most", "Every time"]


def freq_class(n, years, min_years: int = 2) -> int | None:
    """How often, out of the elections with usable data where the party stood: 0 never, 1 some, 2 most (more than
    half), 3 every time. Fewer than min_years elections is too little to call a pattern -> None (shown as no data).
    3 of 3 and 2 of 2 are 'every time'; 1 of 2 is 'some'."""
    if n is None or years is None or pd.isna(n) or pd.isna(years) or int(years) < max(1, min_years):
        return None
    n, years = int(n), int(years)
    if n >= years:
        return 3
    return 2 if 2 * n > years else (1 if n > 0 else 0)


DISTINCT_PALETTE = ["#8dd3c7", "#bebada", "#fb8072", "#80b1d3", "#fdb462", "#b3de69", "#fccde5", "#bc80bd",
                    "#ccebc5", "#ffed6f", "#d9d9d9", "#a6cee3"]   # muted, distinct (ColorBrewer Set3-like): seats
#                                                                  should not read as party colours


def seat_colour_graph(seat_ids: list[str], pairs: list[tuple[str, str]], palette: list[str] | None = None) -> dict:
    """Categorical colour per seat such that touching seats differ (greedy colouring, most-connected first).
    pairs: (seat_a, seat_b) that share a border. Deterministic for the same input."""
    palette = palette or DISTINCT_PALETTE
    nb: dict[str, set] = {s: set() for s in seat_ids}
    for a, b in pairs:
        if a in nb and b in nb and a != b:
            nb[a].add(b)
            nb[b].add(a)
    out: dict[str, int] = {}
    count = [0] * len(palette)
    for s in sorted(nb, key=lambda x: (-len(nb[x]), x)):
        used = {out[t] for t in nb[s] if t in out}
        free = [i for i in range(len(palette)) if i not in used] or [len(out) % len(palette)]
        out[s] = min(free, key=lambda i: (count[i], i))        # least-used free colour: a varied, even mix
        count[out[s]] += 1
    return {s: list(_hex(palette[i % len(palette)])) for s, i in out.items()}


def count_colour_pal(n, palette: list, no_data: str = "#bdbdbd") -> list:
    """0..3 -> one of 4 ordinal colours; missing -> grey."""
    if n is None or pd.isna(n):
        return list(_hex(no_data))
    return list(_hex(palette[max(0, min(len(palette) - 1, int(n)))]))


def count_colour(n, top: int = 3, low: str = "#f7fbff", high: str = "#08306b") -> list:
    """0..top on one neutral sequential scale (same for every party); None -> grey."""
    if n is None or pd.isna(n):
        return [200, 200, 200]
    t = max(0.0, min(1.0, float(n) / top)) if top else 0.0
    a, b = _hex(low), _hex(high)
    return [round(x + (y - x) * (0.12 + 0.88 * t if n else 0.0)) for x, y in zip(a, b)]


_COMPASS = ["East", "North-East", "North", "North-West", "West", "South-West", "South", "South-East"]


def _clean_place(v: str) -> tuple[str, bool]:
    """'Visakhapatnam (Urban)' -> ('Visakhapatnam', True); 'Madanapalle' -> ('Madanapalle', False)."""
    v = str(v).strip()
    urban = "(urban)" in v.lower() or v.lower().endswith(" urban")
    for t in ("(Urban)", "(URBAN)", "(urban)", " Urban"):
        v = v.replace(t, "")
    v = v.replace("(Rural)", "Rural").replace("(R)", "Rural").replace("  ", " ").strip()
    return v, urban


def seat_place_names(seats: pd.DataFrame, nodes: pd.DataFrame, node_seat: pd.DataFrame,
                     mandal_names: dict) -> dict:
    """Readable names for the new Assembly seats, in the way the 2008 Delimitation Order names constituencies: after
    the place they are built around (their largest mandal, 'anchor'). A city mandal on its own is '<city> City'; where
    several seats share one anchor, each gets a different direction from the anchor's centre ('Visakhapatnam North',
    'Vijayawada Central'), chosen so no two seats share one. Labels only, not official.
    seats: ac_id, district_code, anchor. nodes: node_id, mandal_2011_code, total_population, x, y.
    node_seat: node_id, predicted_seat. Returns ac_id -> name."""
    import math
    n = nodes[["node_id", "mandal_2011_code", "total_population", "x", "y"]].merge(
        node_seat[["node_id", "predicted_seat"]], on="node_id", how="inner")
    n = n[n["total_population"] > 0]
    w = n["total_population"]
    cen = n.assign(wx=n["x"] * w, wy=n["y"] * w).groupby("predicted_seat")[["wx", "wy", "total_population"]].sum()
    seat_xy = {s_: (r.wx / r.total_population, r.wy / r.total_population) for s_, r in cen.iterrows()}
    mc = n.assign(wx=n["x"] * w, wy=n["y"] * w).groupby("mandal_2011_code")[["wx", "wy", "total_population"]].sum()
    m_xy = {m: (r.wx / r.total_population, r.wy / r.total_population) for m, r in mc.iterrows()}
    base, urban = {}, {}
    for r in seats.itertuples():
        base[r.ac_id], urban[r.ac_id] = _clean_place(mandal_names.get(str(r.anchor), r.anchor) or r.ac_id)
    out: dict = {}
    groups: dict = {}
    for r in seats.itertuples():
        groups.setdefault((r.district_code, base[r.ac_id]), []).append(r)
    for (_, nm), rs in groups.items():
        if len(rs) == 1:
            out[rs[0].ac_id] = nm + (" City" if urban[rs[0].ac_id] else "")
            continue
        c = m_xy.get(str(rs[0].anchor))
        pts = {r.ac_id: seat_xy.get(r.ac_id) for r in rs}
        if c is None or any(p is None for p in pts.values()) or len(rs) > 9:
            for i, r in enumerate(sorted(rs, key=lambda r: r.ac_id), 1):
                out[r.ac_id] = f"{nm} {i}"
            continue
        kx = math.cos(math.radians(c[1]))
        d = {k: ((p[0] - c[0]) * kx, p[1] - c[1]) for k, p in pts.items()}
        far = max(math.hypot(*v) for v in d.values()) or 1.0
        labels = (["East", "North", "West", "South"] if len(rs) <= 4 else list(_COMPASS)) + ["Central"]
        centre_of = {"East": 0, "North-East": 45, "North": 90, "North-West": 135, "West": 180, "South-West": 225,
                     "South": 270, "South-East": 315}
        cost = {}
        for k, (dx, dy) in d.items():
            ang = (math.degrees(math.atan2(dy, dx)) + 360) % 360
            r_ = math.hypot(dx, dy) / far
            for lab in labels:
                if lab == "Central":
                    cost[(k, lab)] = 4.0 * r_ * 180
                else:
                    diff = abs((ang - centre_of[lab] + 180) % 360 - 180)
                    cost[(k, lab)] = diff + (60 if r_ < 0.15 else 0)
        free, todo = set(labels), set(d)
        for (k, lab) in sorted(cost, key=lambda kl: cost[kl]):     # greedy: best (seat, direction) pairs first
            if k in todo and lab in free:
                out[k] = f"{nm} {lab}"
                todo.discard(k)
                free.discard(lab)
        for i, k in enumerate(sorted(todo), 1):
            out[k] = f"{nm} {i}"
    return out


def pc_place_names(pc_of: dict, nodes: pd.DataFrame, node_seat: pd.DataFrame, pc_2008: pd.DataFrame,
                   ac_2008_names: dict) -> dict:
    """Names for the new Lok Sabha seats: the 2008 Lok Sabha seat that gives each most of its people (largest overlap
    first, each 2008 name used once); the rest after the 2008 Assembly constituency that gives them most people.
    pc_of: ac_id -> pc_no on the shown map. nodes: node_id, total_population, pc_2008_source_no, ac_2008_no."""
    n = nodes.merge(node_seat[["node_id", "predicted_seat"]], on="node_id")
    n = n[n["total_population"] > 0].copy()
    n["pc"] = n["predicted_seat"].map(pc_of)
    n["ac_2008_no"] = pd.to_numeric(n["ac_2008_no"], errors="coerce")
    n["pc_2008_source_no"] = n["pc_2008_source_no"].astype(str).where(n["pc_2008_source_no"].notna())
    pname = {str(k): str(v).title().replace(" (Sc)", "").replace(" (St)", "")
             for k, v in zip(pc_2008["pc_2008_source_no"], pc_2008["pc_name"])}
    ov = (n.dropna(subset=["pc"]).groupby(["pc", "pc_2008_source_no"])["total_population"].sum().reset_index()
          .sort_values("total_population", ascending=False))
    out, used = {}, set()
    # first: a 2008 name goes to the new seat holding its namesake town (the 2008 AC(s) whose name starts with it)
    acn = {int(k): str(v).replace(" (City)", "").split(" (")[0] for k, v in ac_2008_names.items()}
    ac_by = (n.dropna(subset=["pc", "ac_2008_no"]).groupby(["ac_2008_no", "pc"])["total_population"].sum()
             .reset_index().sort_values("total_population", ascending=False).drop_duplicates("ac_2008_no"))
    home = dict(zip(ac_by["ac_2008_no"].astype(int), ac_by["pc"].astype(int)))
    key = lambda x: re.sub(r"[^a-z]", "", str(x).lower())[:8]       # 'Anakapalli' ~ 'Anakapalle'; not 'Narasannapeta'
    for nm in sorted(set(pname.values())):
        towns = [a for a, t in acn.items() if key(t) == key(nm) and a in home]
        if not towns:
            continue
        votes = {}
        for a in towns:
            votes[home[a]] = votes.get(home[a], 0) + 1
        pc = max(votes, key=lambda k: votes[k])
        if pc not in out and nm[:7].lower() not in used:
            out[pc] = nm
            used.add(nm[:7].lower())
    for r in ov.itertuples():
        pc, nm = int(r.pc), pname.get(str(r.pc_2008_source_no))
        if pc in out or not nm or nm[:7].lower() in used:
            continue
        out[pc] = nm
        used.add(nm[:7].lower())
    ac = (n.dropna(subset=["pc", "ac_2008_no"]).groupby(["pc", "ac_2008_no"])["total_population"].sum().reset_index()
          .sort_values("total_population", ascending=False))
    for r in ac.itertuples():
        pc = int(r.pc)
        nm = str(ac_2008_names.get(int(r.ac_2008_no), "")).replace(" (City)", "").split(" (")[0]
        if pc in out or not nm or nm[:7].lower() in used:      # 'Anakapalle' vs 'Anakapalli': one is enough
            continue
        out[pc] = nm
        used.add(nm[:7].lower())
    return out


def district_abstract(dist: pd.DataFrame, sets: pd.DataFrame, seats: pd.DataFrame | None = None,
                      coverage: float = 0.9) -> pd.DataFrame:
    """District abstract (display only, from stored summaries): one row per district.

    dist: district_overview (district_code, district_name, population, seats, sc/st_seats_mean/_p05/_p95).
    sets: district_sets (district_code, option, seats JSON, p_sop or p, n_sets), options best first.
    seats: predicted_seats (district_code, category) for the reserved seats on the shown map.
    Returns district_code, district_name, seats, population, avg_population, sets_core (fewest sets that together
    cover `coverage` of the maps, guideline-weighted; None if the stored sets do not reach it), sets_core_capped
    (True when the stored list ran out first), sets_all (every distinct set seen), combinations (distinct seat
    mandal groups inside the core sets), sc_seats / st_seats (shown map, else mean), sc_lo/sc_hi/st_lo/st_hi (5th-95th
    percentile across maps)."""
    import json

    from .allocation import round_half_up

    rows = []
    shown = {}
    if seats is not None and len(seats) and {"district_code", "category"} <= set(seats.columns):
        shown = seats.groupby("district_code")["category"].agg(lambda c: (int((c == "SC").sum()), int((c == "ST").sum())))
    for r in dist.itertuples(index=False):
        s = sets[sets["district_code"] == r.district_code].sort_values("option") if len(sets) else sets
        col = "p_sop" if "p_sop" in s else "p"
        cum, core, combos = 0.0, 0, set()
        for x in s.itertuples(index=False):
            core += 1
            cum += float(getattr(x, col) or 0)
            for seat in json.loads(x.seats or "[]"):
                combos.add(seat.get("codes", ""))
            if cum >= coverage - 1e-9:
                break
        reached = cum >= coverage - 1e-9
        n_all = int(s["n_sets"].max()) if len(s) and "n_sets" in s else len(s)
        sc_st = shown.get(r.district_code) if len(shown) else None
        rows.append({
            "district_code": r.district_code, "district_name": r.district_name, "seats": int(r.seats),
            "population": int(r.population),
            "avg_population": int(round_half_up(r.population / r.seats)) if r.seats else None,
            "sets_core": core if len(s) else None, "sets_core_capped": bool(len(s)) and not reached,
            "sets_all": n_all if len(s) else None, "combinations": len(combos) if len(s) else None,
            "sc_seats": sc_st[0] if sc_st else getattr(r, "sc_seats_mean", None),
            "st_seats": sc_st[1] if sc_st else getattr(r, "st_seats_mean", None),
            "sc_lo": getattr(r, "sc_seats_p05", None), "sc_hi": getattr(r, "sc_seats_p95", None),
            "st_lo": getattr(r, "st_seats_p05", None), "st_hi": getattr(r, "st_seats_p95", None)})
    return pd.DataFrame(rows)


def four_colour(seat_ids: list[str], pairs: list[tuple[str, str]], palette: list[str]) -> dict:
    """Colour index per seat, touching seats always different, using as few of `palette` as possible and at most 4
    when a 4-colouring exists (any flat map has one). Exact search (DSATUR order + backtracking, bounded); if the
    bound is hit, falls back to greedy over the whole palette (still no touching pair alike). Deterministic.
    Returns seat -> index into palette."""
    nb: dict[str, set] = {s: set() for s in seat_ids}
    for a, b in pairs:
        if a in nb and b in nb and a != b:
            nb[a].add(b)
            nb[b].add(a)
    seats = sorted(nb, key=lambda x: (-len(nb[x]), x))

    def solve(k: int, budget: list) -> dict | None:
        col: dict[str, int] = {}

        def pick():
            best = None
            for s in seats:
                if s in col:
                    continue
                sat = len({col[t] for t in nb[s] if t in col})
                key = (-sat, -len(nb[s]), s)
                if best is None or key < best[0]:
                    best = (key, s)
            return best[1] if best else None

        def go() -> bool:
            s = pick()
            if s is None:
                return True
            used = {col[t] for t in nb[s] if t in col}
            for c in range(k):
                if c in used:
                    continue
                budget[0] -= 1
                if budget[0] < 0:
                    return False
                col[s] = c
                if go():
                    return True
                del col[s]
            return False
        return col if go() else None

    for k in range(1, min(4, len(palette)) + 1):
        got = solve(k, [200_000])
        if got is not None:
            return got
    out: dict[str, int] = {}
    for s in seats:
        used = {out[t] for t in nb[s] if t in out}
        out[s] = next((i for i in range(len(palette)) if i not in used), len(out) % len(palette))
    return out


def majority_class(majorities, years, is_bloc: bool = False, min_years: int = 2) -> int | None:
    """Mandal colour class for a party's Assembly record (same rule as the Map page's Majorities view):
    3 / 2 / 1 / 0 = majority (over half the valid votes) in that many elections; a bloc (NDA) is 3 when it had a
    majority every time it fought together, 1 some of the time, 0 never. None = fewer than min_years elections with
    usable data (too little to call a pattern)."""
    if majorities is None or years is None or pd.isna(majorities) or pd.isna(years) or int(years) < min_years:
        return None
    n, y = int(majorities), int(years)
    if is_bloc:
        return 3 if n >= y and n > 0 else (1 if n > 0 else 0)
    return max(0, min(3, n))


def mandal_vote_shares(rec: pd.DataFrame) -> tuple[list[int], dict]:
    """mandal_record rows (one election type) -> (years, {mandal_code(5 digits): {party: [share per year]}}).
    None = not on the ballot or no usable votes that year; shares rounded to 4 decimals. Display only."""
    years = sorted(int(c.split("_")[1]) for c in rec.columns if c.startswith("share_") and c.split("_")[1].isdigit())
    out: dict = {}
    for r in rec.itertuples(index=False):
        vals = [None if pd.isna(getattr(r, f"share_{y}")) else round(float(getattr(r, f"share_{y}")), 4) for y in years]
        if any(v is not None for v in vals):
            out.setdefault(str(r.mandal_code).split(".")[0].zfill(5), {})[r.party] = vals
    return years, out
