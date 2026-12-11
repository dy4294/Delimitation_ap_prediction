"""District page: mandals, seats, which mandals tend to share a seat, SC/ST ranges, and one simulated map at a time.

Reads the `mandals` stage outputs (district_overview, mandal_seats, mandal_pairs, ac_mandals) and the
`reservation` stage's ensemble_maps. Displays only.
"""
from __future__ import annotations

import streamlit as st

st.set_page_config(page_title="District · AP Delimitation", page_icon="🗺️", layout="wide", initial_sidebar_state="collapsed")

import theme  # noqa: E402
from common import (BADGE, config, data_or_stop, page_header, remember_district, rng, scenario_sidebar,  # noqa: E402
                    shared_district)

theme.inject()

cfg = config()
D = data_or_stop()
scenario = scenario_sidebar(D, cfg)
page_header(D, scenario, cfg, "District overview",
            "Census 2011 mandals and how they fall into the new seats across all simulated legal maps.")

dist = D.districts(scenario)
if dist.empty:
    st.info("No district results yet. They come from the map steps, run in this order:")
    st.code("\n".join(f"delim --stage {s} --scenario {scenario}"
                      for s in ("seed_maps", "ensemble", "pc_grouping", "reservation", "mandals")), language="bash")
    st.caption("Add `--quick` to the ensemble step to try it in minutes (results are labelled QUICK).")
    st.stop()

src = D.latest(scenario).get("mandals")
names = dict(zip(dist["district_name"], dist["district_code"]))
shared_district("district_page", list(names))
with st.container(border=True, key="card_toolbar"):
    f = st.columns([1.6, 5], vertical_alignment="bottom")
    pick = f[0].selectbox("District", list(names), key="district_page")
    f[1].caption("A mandal's **main seat** is the seat holding most of its people. Ranges: 5th–95th percentile "
                 "across the simulated maps.")
remember_district(pick, "district_page")
code = names[pick]
d = dist[dist["district_code"] == code].iloc[0]

# ---------------------------------------------------------------- overview
theme.stats([
    {"label": "People (2011)", "value": f"{int(d['population']):,}", "icon": "people", "note": pick},
    {"label": "Assembly seats", "value": int(d["seats"]), "icon": "seats",
     "note": f"{d['mandals_per_seat']:.1f} mandals per seat"},
    {"label": "Mandals kept in one seat", "value": f"{d['kept_whole_mean']:.0f} of {int(d['mandals'])}",
     "icon": "district", "note": f"range {d['kept_whole_p05']:.0f}–{d['kept_whole_p95']:.0f} across maps"},
    {"label": "Reserved seats", "value": f"{d['sc_seats_mean']:.1f} SC · {d['st_seats_mean']:.1f} ST",
     "icon": "shield", "note": f"SC {d['sc_seats_p05']:.0f}–{d['sc_seats_p95']:.0f} · "
                               f"ST {d['st_seats_p05']:.0f}–{d['st_seats_p95']:.0f} across maps"},
])
st.caption(f"Ranges: 5th–95th percentile across {int(d['maps'])} simulated maps. The simulator keeps mandals whole "
           f"where population allows (2008 Commission practice; whole-mandal preference "
           f"{BADGE[cfg.rules['mandal_surcharge'].status] if 'mandal_surcharge' in cfg.rules else ''}). Mandals "
           f"bigger than one seat, or cities, are split by necessity. Seats with past votes: **Seats** page; "
           f"everything on a map: **Map** page.")

# ---------------------------------------------------------------- mandals
st.subheader("Mandals")
m = D.district_mandals(scenario, code)
show = m[["mandal_name", "population", "sc_share", "st_share", "p_kept_whole", "seats_mean", "seats_p05",
          "seats_p95", "p_main_seat_sc", "p_main_seat_st"]].copy()
for c in ("sc_share", "st_share", "p_kept_whole", "p_main_seat_sc", "p_main_seat_st"):
    show[c] = show[c] * 100
show["split over"] = [rng(a, b, c) for a, b, c in zip(show["seats_mean"], show["seats_p05"], show["seats_p95"])]
pct = lambda label, help=None: st.column_config.NumberColumn(label, format="%.0f%%", help=help)  # noqa: E731
st.dataframe(show.drop(columns=["seats_mean", "seats_p05", "seats_p95"]), hide_index=True, width="stretch",
             column_config={
                 "mandal_name": "Mandal", "population": st.column_config.NumberColumn("Population", format="localized"),
                 "sc_share": pct("SC %"), "st_share": pct("ST %"),
                 "p_kept_whole": pct("Kept whole", "Share of maps where the whole mandal is in one seat"),
                 "split over": st.column_config.TextColumn("Seats it touches", help="Mean (5th–95th percentile)"),
                 "p_main_seat_sc": pct("Main seat SC", "Share of maps where its main seat is reserved SC"),
                 "p_main_seat_st": pct("Main seat ST", "Share of maps where its main seat is reserved ST")})

# ---------------------------------------------------------------- pairs
st.subheader("Which mandals tend to share a seat")
pairs = D.district_pairs(scenario, code)
if pairs.empty:
    st.caption("No pairs: every mandal has its own main seat on every map.")
else:
    lo = st.slider("Show pairs together on at least this share of maps", 0, 100, 50, step=5, format="%d%%")
    p = pairs[pairs["p_same_seat"] * 100 >= lo].assign(p_same_seat=lambda x: x["p_same_seat"] * 100)
    st.dataframe(p[["mandal_a", "mandal_b", "p_same_seat"]], hide_index=True, width="stretch",
                 column_config={"mandal_a": "Mandal A", "mandal_b": "Mandal B",
                                "p_same_seat": pct("Same main seat", "Share of maps")})
    st.caption(f"{len(p)} of {len(pairs)} pairs shown. Pairs that never share a seat are not listed.")

# ---------------------------------------------------------------- one map
maps = D.map_numbers(scenario)
box = st.expander(f"Advanced: look at one simulated map (of {len(maps)})", expanded=False)
if maps:
    n = box.select_slider("Simulated map", options=maps, value=maps[0], format_func=lambda i: f"{i + 1}")
    one = D.district_map(scenario, code, n)
    if len(one):
        one["ac_id"] = one["ac_id"].map(lambda x: x.rsplit("-", 1)[0] and f"{pick} {int(x.rsplit('-', 1)[1])}")
        one = one.assign(deviation=one["deviation"] * 100, sc_share=one["sc_share"] * 100,
                         st_share=one["st_share"] * 100)
        one = one.assign(category=one["category"].map({"GEN": "General"}).fillna(one["category"])) \
            if "category" in one else one
        cols = [c for c in ("ac_id", "category", "pc_no", "population", "deviation", "sc_share", "st_share",
                            "mandals_count", "mandals") if c in one.columns]
        box.dataframe(one[cols], hide_index=True, width="stretch", column_config={
            "ac_id": "Seat", "category": "Reserved", "pc_no": "Lok Sabha seat (simulated)",
            "population": st.column_config.NumberColumn("Population", format="localized"),
            "deviation": st.column_config.NumberColumn("vs average seat", format="%+.1f%%"),
            "sc_share": pct("SC %"), "st_share": pct("ST %"), "mandals_count": "Mandals",
            "mandals": st.column_config.TextColumn("Mandals in the seat (share of mandal if split)", width="large")})
        box.caption(f"Seat numbers are labels within this simulated map, not official numbers. Tolerance "
                    f"±{cfg.rule('tolerance'):.0%} {BADGE[cfg.rules['tolerance'].status]}; reservation order "
                    f"{'ST seats first, then SC' if str(cfg.rule('reservation_order')).upper().startswith('ST') else 'SC seats first, then ST'} "
                    f"{BADGE[cfg.rules['reservation_order'].status]}. "
                    f"See it on the **Map** page.")
