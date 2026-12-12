"""Districts: one page for everything about one district, in three tabs.

- Divisions: the whole ways its mandals can be divided into its Assembly seats (Set 1, Set 2, ...; F19).
- Seat options & Lok Sabha: every possible mandal set per Assembly seat, how its seats form Lok Sabha seats, and the
  exact state-level Lok Sabha plans (F17, F18).
- Stability & reservation: mandals kept whole, SC/ST seat ranges, one simulated map at a time.

Replaces the former District, District probabilities and District sets pages (2026-12-12). One district picker
drives all three tabs. Displays only; it describes possible maps and recommends none.
"""
from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

if str(Path(__file__).resolve().parent) not in sys.path:     # the tab modules live next to this page
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import theme  # noqa: E402
from common import config, data_or_stop, page_header, remember_district, scenario_sidebar, shared_district  # noqa: E402

import _district_probs  # noqa: E402
import _district_sets  # noqa: E402
import _district_stability  # noqa: E402

theme.inject()
cfg = config()
D = data_or_stop()
scenario = scenario_sidebar(D, cfg)
SHORT = cfg.raw.get("dashboard", {}).get("short_names", {})
page_header(D, scenario, cfg, "Districts",
            "Pick a district: the ways its mandals divide into seats, each seat's options, its Lok Sabha seats, and "
            "how stable the lines are.")

dist = D.districts(scenario)
if dist.empty:
    st.info("No district results yet. They come from the map steps, run in this order:")
    st.code("\n".join(f"delim --stage {s} --scenario {scenario}"
                      for s in ("seed_maps", "ensemble", "pc_grouping", "reservation", "mandals")), language="bash")
    st.caption("Add `--quick` to the ensemble step to try it in minutes (results are labelled QUICK).")
    st.stop()

rows = sorted(((SHORT.get(n, n), c, n) for n, c in zip(dist["district_name"], dist["district_code"])))
label_to = {lab: (code, full) for lab, code, full in rows}
opts = [r[0] for r in rows]
shared_district("districts_pick", opts)
with st.container(border=True, key="card_toolbar"):
    f = st.columns([1.6, 5], vertical_alignment="bottom")
    pick = f[0].selectbox("District", opts, key="districts_pick",
                          index=next((i for i, o in enumerate(opts) if "alluri" in o.lower()), 0))
    f[1].caption("One district for all three tabs. **Divisions**: whole ways to divide it into seats. "
                 "**Seat options & Lok Sabha**: each seat's possible mandal sets and its Lok Sabha seats. "
                 "**Stability & reservation**: mandals kept whole and SC/ST ranges.")
remember_district(pick, "districts_pick")
code, full = label_to[pick]

t_div, t_opts, t_stab = st.tabs(["Divisions", "Seat options & Lok Sabha", "Stability & reservation"])
with t_div:
    _district_sets.render(D, cfg, scenario, code)
with t_opts:
    _district_probs.render(D, cfg, scenario, pick)
with t_stab:
    _district_stability.render(D, cfg, scenario, code, pick)
