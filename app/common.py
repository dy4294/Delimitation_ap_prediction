"""Shared by every dashboard page: data connection, config, scenario picker, badges. Displays only."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pandas as pd
import streamlit as st
from html import escape

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))          # works without `pip install -e .` too

from delimitation.config import load_config                    # noqa: E402
from delimitation.dashboard import DashboardData, is_stale, status_counts  # noqa: E402
from delimitation.store import DB_FILENAME, hosted_db          # noqa: E402

DATA_DIR = Path(os.environ.get("DELIM_DATA_DIR", ROOT / "data"))
DB_PATH = DATA_DIR / DB_FILENAME
if "DELIM_DATA_DIR" not in os.environ and not DB_PATH.exists():
    DB_PATH = hosted_db(ROOT / "deploy") or DB_PATH   # hosted copy (Streamlit Community Cloud): `delim --export-dashboard`
    #                                                    (deploy/delimitation.duckdb, or its .xz, unpacked once)
BADGE = {"CONFIRMED": ":green-badge[Confirmed]", "PENDING": ":blue-badge[Pending]", "ASSUMED": ":orange-badge[Assumed]"}


@st.cache_resource
def _data(db: str, mtime: float) -> DashboardData:     # mtime: reopen after `delim` refreshes the views
    return DashboardData.from_duckdb(db)


@st.cache_data
def _config(mtime: float):
    return load_config()


def config():
    return _config((ROOT / "config" / "config.yaml").stat().st_mtime)


def data_or_stop() -> DashboardData:
    if not DB_PATH.exists():
        st.error(f"No data yet: `{DB_PATH}` not found.")
        hosted = ROOT / "deploy" / DB_FILENAME
        head = (ROOT / ".git" / "HEAD")
        branch = head.read_text().strip().rsplit("/", 1)[-1] if head.is_file() else "unknown"
        st.caption(f"Also looked for the hosted copy `{hosted}` (or `.xz`): "
                   f"{'found' if hosted.exists() or Path(str(hosted) + '.xz').exists() else 'not found'}. "
                   f"Code branch: `{branch}`. Folders here: "
                   f"{', '.join(sorted(p.name for p in ROOT.iterdir() if not p.name.startswith('.')))}. "
                   "On Streamlit Cloud the app must run from the `deploy` branch (it holds deploy/delimitation.duckdb).")
        st.markdown("Run a stage first, for example:\n\n```bash\ndelim --stage allocation --scenario base --sample\n```")
        st.stop()
    D = _data(str(DB_PATH), DB_PATH.stat().st_mtime)
    D.cfg_raw = config().raw
    return D


def scenario_basis(cfg, scenario: str) -> str:
    """'state' or 'district': what a scenario's +/-tolerance is measured against (config tolerance_basis)."""
    for sc in (cfg.model.get("mvp_ensemble_scenarios") or []) + (cfg.raw.get("scenarios") or []):
        if isinstance(sc, dict) and sc.get("id") == scenario and "tolerance_basis" in sc:
            return str(sc["tolerance_basis"])
    r = cfg.rules.get("tolerance_basis")
    return str(r.value) if r else "state"


SCENARIO_LABELS = {"base": "base: ±10% of the state average seat", "alt_dtol": "alt_dtol: ±10% of each district's average seat",
                   "alt_263": "alt_263: 263 Assembly seats (s.10 alone; not a multiple of 38)", "alt_13d": "alt_13d: the 13 districts before 2022 (base rules)",
                   "alt_37": "alt_37: 37 Lok Sabha / 259 Assembly seats (rounded down)",
                   "alt_urban": "alt_urban: base + towns kept whole",
                   "alt_urban_now": "alt_urban_now: towns kept whole, today's towns, corrected map data"}


def scenario_conf(cfg, scenario: str) -> dict:
    """The scenario's config entry ({} if none)."""
    for sc in (cfg.model.get("mvp_ensemble_scenarios") or []) + (cfg.raw.get("scenarios") or []):
        if isinstance(sc, dict) and sc.get("id") == scenario:
            return sc
    return {}


def page_of(cfg, scenario: str) -> str | None:
    """A scenario that belongs to one page only (config `page:`, e.g. alt_urban_now -> districts_now)."""
    return scenario_conf(cfg, scenario).get("page")


def scenario_sidebar(D: DashboardData, cfg) -> str:
    """Scenario picker (remembered across pages) + config summary. Stops the page if there is nothing to show.
    Scenarios that belong to one page only (config `page:`) are not offered here."""
    scenarios = [s for s in D.scenarios() if not page_of(cfg, s)]
    if not scenarios:
        st.warning("The database has no successful runs yet. Run `delim --stage allocation --scenario base`.")
        st.stop()
    # Streamlit drops a widget's state when the page changes, so the choice is kept under a plain key ("_scenario")
    # and copied back into the widget on every page.
    ss = st.session_state
    if ss.get("_scenario") not in scenarios:
        ss["_scenario"] = ss.get("scenario") if ss.get("scenario") in scenarios else scenarios[0]
    ss["scenario"] = ss["_scenario"]
    ss["_scen_list"] = scenarios        # the picker itself is drawn by page_header, top right of every page
    scenario = ss["_scenario"]
    return scenario


def stale_stages(D: DashboardData, scenario: str, cfg) -> list[str]:
    return [s.stage for s in D.latest(scenario).values() if is_stale(s.stage, s.config_version, cfg.raw)]


def status_badges(D: DashboardData, scenario: str, cfg) -> tuple[str, list[str]]:
    """(badge HTML for the page header, longer notes for the 'Data notes' popover)."""
    import theme
    latest = D.latest(scenario)
    badges, notes = [], []
    if any(s.synthetic for s in latest.values()):
        badges.append(theme.badge("Synthetic sample data", "error"))
        notes.append("Some results come from SYNTHETIC sample data (clearly labelled test data), not the census.")
    if D.maps_from_quick_run(scenario):
        d = D.districts(scenario)
        n = int(d["maps"].max()) if len(d) and "maps" in d else None
        badges.append(theme.badge(f"Quick run{f' · {n} maps' if n else ''}", "info"))
        notes.append(f"The simulated maps come from a QUICK test run{f' ({n} maps per district)' if n else ''}: "
                     f"chains not converged, so ranges and 'x of N maps' are too narrow. Fine for trying the "
                     f"dashboard; do not draw conclusions from it.")
    stale = stale_stages(D, scenario, cfg)
    if stale:
        badges.append(theme.badge("Older results", "light"))
        notes.append(f"Made before a setting they use changed: {', '.join(stale)}. Re-run those steps.")
    notes.append("Seats, numbers and maps are simulations under assumed rules (see Rules & runs). They are "
                 "not the Delimitation Commission's map and recommend no boundary.")
    return " ".join(badges), notes


def scenario_picker(cfg) -> None:
    """The scenario select (same key and callback on every page) + run details."""
    ss = st.session_state
    scenarios = ss.get("_scen_list") or [ss.get("_scenario", "base")]
    st.selectbox("Scenario", scenarios, key="scenario", format_func=lambda s: SCENARIO_LABELS.get(s, s),
                 on_change=lambda: ss.__setitem__("_scenario", ss["scenario"]),
                 help="Rule sets in config/config.yaml. base: every Assembly seat within ±10% of the state "
                      "average seat. alt_dtol: within ±10% of its district's average seat, as the 2008 "
                      "Commission Guidelines word it. alt_263: 263 Assembly seats (+50% kept; not a multiple of 38). "
                      "alt_37: 37 Lok Sabha and 259 Assembly seats (both rounded down). "
                      "alt_urban: base rules, plus the map simulator keeps towns whole where population allows, "
                      "as the 2008 Commission did. "
                      "Only scenarios that have been run are listed.")


def page_header(D: DashboardData, scenario: str, cfg, title: str, subtitle: str = "", compact: bool = False,
                fixed: bool = False) -> None:
    """Standard page header (one block): eyebrow, title, subtitle, status badges; scenario + 'Data notes' on the right.
    compact=True (pages whose embedded view has its own title): one line with the badges only, no title."""
    import theme
    html, notes = status_badges(D, scenario, cfg)
    left, mid, right = st.columns([5, 2.2, 1], vertical_alignment="bottom")
    with left:
        if compact:
            st.markdown(f'<div class="ta-compact"><span class="ta-eyebrow">AP delimitation · {escape(title)}'
                        + ("" if fixed else f' · scenario {escape(scenario)}') + f'</span>{html}</div>',
                        unsafe_allow_html=True)
        else:
            theme.header(title, subtitle, eyebrow=f"AP delimitation · scenario {scenario}")
            st.markdown(f'<div class="ta-badges">{html}</div>', unsafe_allow_html=True)
    with mid:
        if fixed:                       # a page tied to one scenario: say which, no picker
            st.markdown(f'<div class="ta-fixed-scenario"><small>Scenario</small><br><b>'
                        f'{escape(SCENARIO_LABELS.get(scenario, scenario))}</b></div>', unsafe_allow_html=True)
        else:
            scenario_picker(cfg)
    with right:
        with st.popover("Data notes", width="content"):
            for n in notes:
                st.markdown(f"- {n}")
            st.markdown(f"Config version `{cfg.version}` · rules: " + " · ".join(
                f"{v} {k.lower()}" for k, v in status_counts(cfg).items()))
            runs = D.latest(scenario)
            if runs:
                st.caption("Runs behind this page: " + "; ".join(f"{k}: {r.label()}" for k, r in runs.items()))


def data_warnings(D: DashboardData, scenario: str, cfg, compact: bool = False) -> None:
    """Kept for older pages: the notes as one compact line (the header badges replace it)."""
    _, notes = status_badges(D, scenario, cfg)
    st.caption(" · ".join(notes[:-1]))


def pct_table(df, cols: list[str], scale: float, style_fn, column_config: dict | None = None):
    """Styler for st.dataframe where % columns are TEXT ('47%' or '—'), so empty cells never show 'None', coloured
    from the numbers. scale: 100 when the column holds shares (0-1), 1 when it already holds percents."""
    import pandas as pd
    cols = [c for c in cols if c in df.columns]
    num = df[cols].apply(pd.to_numeric, errors="coerce")
    disp = df.copy()
    cc = column_config if column_config is not None else {}
    for c in disp.columns:  # any other empty cell: '—' (Styler would print 'None')
        if c in cols or not disp[c].isna().any():
            continue
        entry = cc.get(c)
        tc = entry.get("type_config") if isinstance(entry, dict) else None
        if pd.api.types.is_numeric_dtype(disp[c]):
            fmt_ = (tc or {}).get("format") if isinstance(tc, dict) else None

            def show(v, fmt_=fmt_):
                if pd.isna(v):
                    return "—"
                if fmt_ and "%" in fmt_:
                    try:
                        return fmt_ % v
                    except (TypeError, ValueError):
                        pass
                return f"{v:,.0f}"
            disp[c] = disp[c].map(show)
        else:
            disp[c] = disp[c].astype(object).where(disp[c].notna(), "—")
        # a column turned into text must not keep a number column config (Streamlit flags every '—')
        if isinstance(entry, dict) and isinstance(tc, dict) and tc.get("type") in ("number", "progress"):
            cc[c] = st.column_config.TextColumn(entry.get("label") or c, help=entry.get("help"))
    for c in cols:
        disp[c] = num[c].map(lambda v: "—" if pd.isna(v) else f"{v * scale:.0f}%")
    styles = pd.DataFrame("", index=df.index, columns=disp.columns)
    for c in cols:
        styles[c] = num[c].map(style_fn)
    return disp.style.apply(lambda _: styles, axis=None)


def label_odds(labels: dict, seats) -> dict:
    """Add reservation odds to GENERAL seat names that are reserved on >= 20% of maps:
    'Palnadu 2' -> 'Palnadu 2 (GEN, reserved on 12/50 maps)'. SC/ST names already carry their odds."""
    import pandas as pd
    out = dict(labels)
    if not {"maps_sc", "maps_st", "maps_total"} <= set(seats.columns):
        return out
    for r in seats.itertuples(index=False):
        if getattr(r, "category", None) in ("SC", "ST") or pd.isna(r.maps_total) or not r.maps_total:
            continue
        k = int((r.maps_sc or 0) + (r.maps_st or 0))
        if k >= 0.2 * r.maps_total and r.ac_id in out:
            out[r.ac_id] = f"{out[r.ac_id]} (GEN, reserved on {k}/{int(r.maps_total)} maps)"
    return out


def shared_district(key: str, options: list[str]) -> None:
    """Call before a district widget with session key `key`: a district chosen on ANOTHER page carries over.
    Only a change of the shared choice is applied, so a pick made here is never undone."""
    want = st.session_state.get("sel_district")
    seen = f"_{key}_applied"
    if want in options and (key not in st.session_state or want != st.session_state.get(seen)):
        st.session_state[key] = want              # also when Streamlit dropped the widget state on a page change
    st.session_state[seen] = want


def remember_district(name: str | None, key: str | None = None) -> None:
    """After a district widget: share its value with the other pages."""
    if name:
        st.session_state["sel_district"] = name
        if key:
            st.session_state[f"_{key}_applied"] = name


def html_frame(html: str, height: int = 2000) -> None:
    """Show one of the interactive HTML views (Seat explorer, Divisions, Seat options).

    Uses st.iframe (Streamlit 1.56+; st.components.v1.html is deprecated and being removed). The frame sizes itself to
    its content; the views also set their own height (fitFrame), so both agree. Falls back on older Streamlit."""
    if hasattr(st, "iframe"):
        st.iframe(html, height="content")
    else:                                                   # pragma: no cover - older Streamlit
        import streamlit.components.v1 as components
        components.html(html, height=height, scrolling=False)


def inr(n) -> str:
    """Indian digit grouping, as everywhere else in the dashboard: 604047 -> '6,04,047'."""
    if n is None or (isinstance(n, float) and pd.isna(n)):
        return "—"
    n = int(n)
    sgn, d = ("-" if n < 0 else ""), str(abs(n))
    if len(d) <= 3:
        return sgn + d
    head, tail = d[:-3], d[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return sgn + ",".join(parts + [tail])


def indian(df, cols=("population",)):
    """Show whole-number columns with Indian grouping (6,04,047) while sorting stays numeric (display only)."""
    cols = [c for c in cols if c in df.columns]
    return df.style.format({c: inr for c in cols}) if cols else df


def fmt(x, pattern="{:,}") -> str:
    return "—" if x is None else pattern.format(x)


def rng(mean, lo, hi, digits=1) -> str:
    """'4.9 (3–6)': mean with the 5th–95th percentile range (golden rule 5)."""
    if mean is None or pd.isna(mean):
        return "—"
    from delimitation.allocation import round_half_up
    return f"{mean:.{digits}f} ({round_half_up(lo)}–{round_half_up(hi)})"
