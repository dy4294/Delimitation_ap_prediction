"""District page: mandals, seats, which mandals tend to share a seat, SC/ST ranges, and one simulated map at a time.

Reads the `mandals` stage outputs (district_overview, mandal_seats, mandal_pairs, ac_mandals) and the
`reservation` stage's ensemble_maps. Displays only.
"""
from __future__ import annotations

import streamlit as st

st.set_page_config(page_title="District · AP Delimitation", page_icon="🗺️", layout="wide")

from common import BADGE, config, data_or_stop, data_warnings, rng, scenario_sidebar  # noqa: E402

cfg = config()
D = data_or_stop()
scenario = scenario_sidebar(D, cfg)
st.title("District drill-down")
st.caption("2011 census mandals and how they fall into the new assembly seats across the simulated legal maps. "
           "A mandal's **main seat** is the seat holding most of its people. Describes possible maps; "
           "it does not recommend any.")
data_warnings(D, scenario, cfg)

dist = D.districts(scenario)
if dist.empty:
    st.info("No district results yet. They come from the map steps, run in this order:")
    st.code("\n".join(f"delim --stage {s} --scenario {scenario}"
                      for s in ("seed_maps", "ensemble", "pc_grouping", "reservation", "mandals")), language="bash")
    st.caption("Add `--quick` to the ensemble step to try it in minutes (results are labelled QUICK).")
    st.stop()

src = D.latest(scenario).get("mandals")
names = dict(zip(dist["district_name"], dist["district_code"]))
with st.sidebar:
    pick = st.selectbox("District", list(names), key="district")
code = names[pick]
d = dist[dist["district_code"] == code].iloc[0]

# ---------------------------------------------------------------- overview
st.subheader(pick)
k = st.columns(6)
k[0].metric("Population (2011)", f"{int(d['population']):,}")
k[1].metric("Assembly seats", int(d["seats"]))
k[2].metric("Mandals", int(d["mandals"]))
k[3].metric("Mandals per seat", f"{d['mandals_per_seat']:.1f}")
k[4].metric("Mandals kept whole", rng(d["kept_whole_mean"], d["kept_whole_p05"], d["kept_whole_p95"]),
            help="Average across maps, with the 5th–95th percentile range")
k[5].metric("SC / ST seats", f"{rng(d['sc_seats_mean'], d['sc_seats_p05'], d['sc_seats_p95'])} / "
                             f"{rng(d['st_seats_mean'], d['st_seats_p05'], d['st_seats_p95'])}",
            help="Average across maps (5th–95th percentile)")
st.caption(f"{int(d['maps'])} simulated maps · {src.label() if src else ''}")
st.caption(f"The simulator keeps mandals whole where population allows (2008 Commission practice; rule "
           f"`mandal_surcharge` {BADGE[cfg.rules['mandal_surcharge'].status] if 'mandal_surcharge' in cfg.rules else ''}). "
           f"Mandals bigger than one seat, or cities, are split by necessity. Predicted seats with past votes: "
           f"see the **Predicted seats** page.")

# ---------------------------------------------------------------- mandals
st.subheader("Mandals")
m = D.district_mandals(scenario, code)
show = m[["mandal_name", "population", "sc_share", "st_share", "p_kept_whole", "seats_mean", "seats_p05",
          "seats_p95", "p_main_seat_sc", "p_main_seat_st"]].copy()
for c in ("sc_share", "st_share", "p_kept_whole", "p_main_seat_sc", "p_main_seat_st"):
    show[c] = show[c] * 100
show["split over"] = [rng(a, b, c) for a, b, c in zip(show["seats_mean"], show["seats_p05"], show["seats_p95"])]
pct = lambda label, help=None: st.column_config.NumberColumn(label, format="%.0f%%", help=help)  # noqa: E731
st.dataframe(show.drop(columns=["seats_mean", "seats_p05", "seats_p95"]), hide_index=True, use_container_width=True,
             column_config={
                 "mandal_name": "Mandal", "population": st.column_config.NumberColumn("Population", format="%d"),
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
    st.dataframe(p[["mandal_a", "mandal_b", "p_same_seat"]], hide_index=True, use_container_width=True,
                 column_config={"mandal_a": "Mandal", "mandal_b": "Mandal",
                                "p_same_seat": pct("Same main seat", "Share of maps")})
    st.caption(f"{len(p)} of {len(pairs)} pairs shown. Pairs that never share a seat are not listed.")

# ---------------------------------------------------------------- one map
st.subheader("Browse one simulated map")
maps = D.map_numbers(scenario)
if maps:
    n = st.select_slider("Map number", options=maps, value=maps[0])
    one = D.district_map(scenario, code, n)
    if len(one):
        one = one.assign(deviation=one["deviation"] * 100, sc_share=one["sc_share"] * 100,
                         st_share=one["st_share"] * 100)
        cols = [c for c in ("ac_id", "category", "pc_no", "population", "deviation", "sc_share", "st_share",
                            "mandals_count", "mandals") if c in one.columns]
        st.dataframe(one[cols], hide_index=True, use_container_width=True, column_config={
            "ac_id": "Seat", "category": "Reserved", "pc_no": "Lok Sabha seat no.",
            "population": st.column_config.NumberColumn("Population", format="%d"),
            "deviation": st.column_config.NumberColumn("vs quota", format="%+.1f%%"),
            "sc_share": pct("SC %"), "st_share": pct("ST %"), "mandals_count": "Mandals",
            "mandals": st.column_config.TextColumn("Mandals in the seat (share of mandal if split)", width="large")})
        st.caption(f"Seat numbers are labels within this map, not official numbers. Tolerance "
                   f"±{cfg.rule('tolerance'):.0%} {BADGE[cfg.rules['tolerance'].status]}; reservation order "
                   f"{cfg.rule('reservation_order')} {BADGE[cfg.rules['reservation_order'].status]}. "
                   f"Map outlines on a map view come next (T6.3).")
