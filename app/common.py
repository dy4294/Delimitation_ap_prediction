"""Shared by every dashboard page: data connection, config, scenario picker, badges. Displays only."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))          # works without `pip install -e .` too

from delimitation.config import load_config                    # noqa: E402
from delimitation.dashboard import DashboardData, is_stale, status_counts  # noqa: E402
from delimitation.store import DB_FILENAME                     # noqa: E402

DATA_DIR = Path(os.environ.get("DELIM_DATA_DIR", ROOT / "data"))
DB_PATH = DATA_DIR / DB_FILENAME
BADGE = {"CONFIRMED": "🟢 CONFIRMED", "PENDING": "🟡 PENDING", "ASSUMED": "🟠 ASSUMED"}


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
        st.markdown("Run a stage first, for example:\n\n```bash\ndelim --stage allocation --scenario base --sample\n```")
        st.stop()
    D = _data(str(DB_PATH), DB_PATH.stat().st_mtime)
    D.cfg_raw = config().raw
    return D


def scenario_sidebar(D: DashboardData, cfg) -> str:
    """Scenario picker (remembered across pages) + config summary. Stops the page if there is nothing to show."""
    scenarios = D.scenarios()
    if not scenarios:
        st.warning("The database has no successful runs yet. Run `delim --stage allocation --scenario base`.")
        st.stop()
    if st.session_state.get("scenario") not in scenarios:
        st.session_state["scenario"] = scenarios[0]
    with st.sidebar:
        with st.expander("Run details", expanded=False):
            scenario = st.selectbox("Scenario", scenarios, key="scenario",
                                    help="Rule sets defined in config/config.yaml; 'base' is the main one")
            st.markdown(f"Config version `{cfg.version}`")
            c = status_counts(cfg)
            st.markdown(f"Rules: {c['CONFIRMED']} confirmed · {c['PENDING']} pending · {c['ASSUMED']} assumed")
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
        badges.append(theme.badge(f"QUICK run{f' · {n} maps' if n else ''}", "warning"))
        notes.append(f"The simulated maps come from a QUICK test run{f' ({n} maps per district)' if n else ''}: "
                     f"chains not converged, so ranges and 'x of N maps' are too narrow. Fine for trying the "
                     f"dashboard; do not draw conclusions from it.")
    stale = stale_stages(D, scenario, cfg)
    if stale:
        badges.append(theme.badge("Older results", "light"))
        notes.append(f"Made before a setting they use changed: {', '.join(stale)}. Re-run those steps.")
    badges.append(theme.badge("Illustrative · not official", "info"))
    notes.append("Seats, numbers and maps are simulations under assumed rules (see Home → Run and rules). They are "
                 "not the Delimitation Commission's map and recommend no boundary.")
    return " ".join(badges), notes


def page_header(D: DashboardData, scenario: str, cfg, title: str, subtitle: str = "") -> None:
    """Standard page header: title (+ one-line subtitle) left, status badges and a 'Data notes' popover right."""
    import theme
    left, right = st.columns([4, 1.6], vertical_alignment="center")
    with left:
        theme.header(title, subtitle, eyebrow=f"AP delimitation · scenario {scenario}")
    html, notes = status_badges(D, scenario, cfg)
    with right:
        st.markdown(f"<div style='text-align:right;line-height:2'>{html}</div>", unsafe_allow_html=True)
        with st.popover("Data notes", width="stretch"):
            for n in notes:
                st.markdown(f"- {n}")


def data_warnings(D: DashboardData, scenario: str, cfg, compact: bool = False) -> None:
    """Kept for older pages: the notes as one compact line (the header badges replace it)."""
    _, notes = status_badges(D, scenario, cfg)
    st.caption(" · ".join(notes[:-1]))


def shared_district(key: str, options: list[str]) -> None:
    """Call before a district widget with session key `key`: the district chosen on any page carries over."""
    want = st.session_state.get("sel_district")
    if want in options:
        st.session_state[key] = want


def remember_district(name: str | None) -> None:
    if name:
        st.session_state["sel_district"] = name


def fmt(x, pattern="{:,}") -> str:
    return "—" if x is None else pattern.format(x)


def rng(mean, lo, hi, digits=1) -> str:
    """'4.9 (3–6)': mean with the 5th–95th percentile range (golden rule 5)."""
    if mean is None or pd.isna(mean):
        return "—"
    return f"{mean:.{digits}f} ({lo:.0f}–{hi:.0f})"
