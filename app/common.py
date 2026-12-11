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
from delimitation.dashboard import DashboardData, status_counts  # noqa: E402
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
    return _data(str(DB_PATH), DB_PATH.stat().st_mtime)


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
            st.caption(f"Data folder: `{DATA_DIR}`")
    return scenario


def data_warnings(D: DashboardData, scenario: str, cfg, compact: bool = False) -> None:
    """Data-quality notices. compact=True (pages other than Home): one small line instead of boxes."""
    latest = D.latest(scenario)
    if any(s.synthetic for s in latest.values()):
        st.warning("Some results come from **SYNTHETIC sample data** (clearly labelled test data), not real census "
                   "figures.", icon="⚠️")
    quick = D.maps_from_quick_run(scenario)
    stale = [s.stage for s in latest.values() if s.config_version != cfg.version]
    if compact:
        import theme
        if quick:
            n = D.districts(scenario)
            n = int(n["maps"].max()) if len(n) and "maps" in n else None
            theme.alert(f"The maps come from a QUICK test run{f' ({n} maps per district)' if n else ''}. Fine for "
                        f"trying the dashboard; do not draw conclusions from it.", "warning", "Test data.")
        if stale:
            theme.alert(f"Some results were made with an older config ({', '.join(stale)}). Re-run them to update.",
                        "light")
        return
    if quick:
        st.warning("The simulated maps come from a **QUICK test run** (few maps, chains not converged). Fine for "
                   "trying the dashboard; do not draw conclusions from it.", icon="⏱️")
    if stale:
        st.info(f"Config is now v{cfg.version}, but these results were made with an older version: "
                f"{', '.join(stale)}. Re-run them to bring them up to date.")


def fmt(x, pattern="{:,}") -> str:
    return "—" if x is None else pattern.format(x)


def rng(mean, lo, hi, digits=1) -> str:
    """'4.9 (3–6)': mean with the 5th–95th percentile range (golden rule 5)."""
    if mean is None or pd.isna(mean):
        return "—"
    return f"{mean:.{digits}f} ({lo:.0f}–{hi:.0f})"
