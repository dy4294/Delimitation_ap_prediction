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
from delimitation.allocation import round_half_up  # noqa: E402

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
d = dist[dist["district_code"] == code].iloc[0]
alloc = D.table("allocation", scenario)
arow = alloc[alloc["district_code"] == code] if len(alloc) and "district_code" in alloc else alloc.iloc[0:0]
dev = float(arow["district_deviation"].iloc[0]) if len(arow) and "district_deviation" in arow else None


def _n(v) -> str:
    """A mean as people read it: whole numbers stay whole, otherwise one decimal (no banker's rounding)."""
    v = float(v)
    return str(int(round_half_up(v))) if abs(v - round_half_up(v)) < 0.05 else f"{v:.1f}"


def _rng(*parts) -> str:
    """5th-95th percentile ranges, e.g. 'SC 1–2 · ST 0–1 across maps', or 'the same on every map'."""
    rs = [(lab, _n(lo), _n(hi)) for lab, lo, hi in parts]
    if all(lo == hi for _, lo, hi in rs):
        return "the same on every map"
    return " · ".join(f"{lab}{lo}–{hi}" for lab, lo, hi in rs) + " across maps"


theme.stats([
    {"label": "People (2011)", "value": f"{int(d['population']):,}", "icon": "people", "note": full},
    {"label": "Assembly seats", "value": int(d["seats"]), "icon": "seats",
     "note": (f"average seat {dev:+.1%} vs the state's · " if dev is not None else "") + f"{int(d['mandals'])} mandals"},
    {"label": "Mandals kept in one seat", "value": f"{_n(d['kept_whole_mean'])} of {int(d['mandals'])}",
     "icon": "district", "note": _rng(("range ", d["kept_whole_p05"], d["kept_whole_p95"]))},
    {"label": "Reserved Assembly seats", "value": f"{_n(d['sc_seats_mean'])} SC · {_n(d['st_seats_mean'])} ST",
     "icon": "shield", "note": _rng(("SC ", d["sc_seats_p05"], d["sc_seats_p95"]), ("ST ", d["st_seats_p05"], d["st_seats_p95"]))},
])

t_div, t_opts, t_stab = st.tabs(["Divisions", "Seat options & Lok Sabha", "Stability & reservation"])
with t_div:
    _district_sets.render(D, cfg, scenario, code)
with t_opts:
    _district_probs.render(D, cfg, scenario, pick)
with t_stab:
    _district_stability.render(D, cfg, scenario, code, pick)
