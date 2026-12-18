"""Districts · today's towns: the Districts page (same three tabs, same features) for the scenario that belongs to
this page (config `page: districts_now`, scenario alt_urban_now), plus an "Urban & rural" tab.

What differs from the Districts page (which stays exactly as it was):
- map data: a corrected copy (geo2, config `boundary_corrections`): e.g. Tadepalle town back in Mangalagiri's
  constituency, Sattenapalle town with its own outline, mis-coded far-away village outlines removed, city
  constituencies' past votes spread over their city's wards;
- urban / rural: by today's urban local bodies (LGD, F22), not the Census 2011 town list;
- the map simulator keeps towns whole where population allows (F21), as in scenario alt_urban.
Displays only; it describes possible maps and recommends none.
"""
from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

if str(Path(__file__).resolve().parent) not in sys.path:     # the tab modules live next to this page
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import theme  # noqa: E402
from common import (config, data_or_stop, inr, page_header, remember_district, scenario_conf,  # noqa: E402
                    shared_district)
from delimitation.allocation import round_half_up  # noqa: E402

import _district_probs  # noqa: E402
import _district_sets  # noqa: E402
import _district_stability  # noqa: E402
import _district_urban  # noqa: E402

PAGE = "districts_now"

theme.inject()
cfg = config()
D0 = data_or_stop()
scenario = next((s["id"] for s in cfg.model.get("mvp_ensemble_scenarios", []) if s.get("page") == PAGE), None)
SHORT = cfg.raw.get("dashboard", {}).get("short_names", {})
if scenario is None or scenario not in D0.scenarios():
    theme.header("Districts · today's towns", "No results yet for this page's scenario.")
    st.code("\n".join([
        "delim --ingest-boundaries --geo geo2", "delim --map-shapes --geo geo2", "delim --urban-now --geo geo2",
        "delim --ingest-results --geo geo2"] + [f"delim --stage {s} --scenario {scenario or 'alt_urban_now'}"
                                                 for s in ("allocation", "seed_maps", "ensemble", "pc_grouping",
                                                           "reservation", "mandals", "urban", "combos")]), language="bash")
    st.stop()
D = D0.for_geo(scenario_conf(cfg, scenario).get("geo"))
page_header(D, scenario, cfg, "Districts · today's towns", compact=True, fixed=True)

dist = D.districts(scenario)
if dist.empty:
    st.info("No district results yet for this scenario.")
    st.stop()

rows = sorted(((SHORT.get(n, n), c, n) for n, c in zip(dist["district_name"], dist["district_code"])))
label_to = {lab: (code, full) for lab, code, full in rows}
opts = [r[0] for r in rows]
shared_district("districts_now_pick", opts)
with st.container(border=True, key="card_toolbar"):
    f = st.columns([1.6, 5], vertical_alignment="bottom")
    pick = f[0].selectbox("District", opts, key="districts_now_pick",
                          index=next((i for i, o in enumerate(opts) if "alluri" in o.lower()), 0))
remember_district(pick, "districts_now_pick")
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


_kw = _rng(("", d["kept_whole_p05"], d["kept_whole_p95"]))
_rs = _rng(("SC ", d["sc_seats_p05"], d["sc_seats_p95"]), ("ST ", d["st_seats_p05"], d["st_seats_p95"]))
f[1].markdown(
    f'<div class="ta-summary"><span><b>{inr(d["population"])}</b> people (2011)</span>'
    f'<span><b>{int(d["seats"])}</b> Assembly seats' + (f' · average seat {dev:+.1%} vs the state' if dev is not None else '')
    + f'</span><span><b>{_n(d["kept_whole_mean"])} of {int(d["mandals"])}</b> mandals kept in one seat '
    f'<small>({_kw})</small></span><span>Reserved: <b>{_n(d["sc_seats_mean"])} SC · {_n(d["st_seats_mean"])} ST</b> '
    f'<small>({_rs})</small></span></div>', unsafe_allow_html=True)
st.caption("Same views as **Districts**, with three changes: some map-data errors corrected (listed under *Urban & "
           "rural*); a place counts as urban if it is in today's municipal corporations, municipalities or nagar "
           "panchayats; towns are kept in one seat where their population allows. **Districts** is unchanged, so you "
           "can compare the two.")

t_div, t_opts, t_stab, t_urb = st.tabs(["Divisions", "Seat options & Lok Sabha", "Stability & reservation",
                                        "Urban & rural"])
with t_div:
    _district_sets.render(D, cfg, scenario, code)
with t_opts:
    _district_probs.render(D, cfg, scenario, pick)
with t_stab:
    _district_stability.render(D, cfg, scenario, code, pick)
with t_urb:
    _district_urban.render(D, cfg, scenario, code, pick)
