"""Districts page, "Stability & reservation" tab: mandals kept whole, SC/ST ranges, one simulated map at a time.

(The "which mandals tend to share a seat" pairs table was dropped on 2026-12-12: the Divisions tab shows whole
divisions instead.)

Reads the `mandals` stage outputs (district_overview, mandal_seats, mandal_pairs, ac_mandals) and the
`reservation` stage's ensemble_maps. Displays only.
"""
from __future__ import annotations

import streamlit as st

from common import BADGE, indian, rng  # noqa: E402
from delimitation.allocation import round_half_up  # noqa: E402


def render(D, cfg, scenario: str, code: str, pick: str) -> None:  # noqa: C901
    """Mandals kept whole, seats each mandal touches, SC/ST seat ranges and one simulated map at a time."""
    dist = D.districts(scenario)
    if dist.empty or code not in set(dist["district_code"]):
        st.info("No district results yet for this scenario.")
        return
    d = dist[dist["district_code"] == code].iloc[0]

    m_ = D.district_mandals(scenario, code)
    kw = int(m_["p_kept_whole"].ge(0.5).sum()) if len(m_) else 0       # display count only
    st.markdown(f'<div class="ta-stabhead"><div class="ta-eyebrow">Stability & reservation · {int(d["maps"])} simulated maps'
                f'</div><div class="ta-card-title" style="font-size:1.25rem">{pick}: how stable are the lines?</div>'
                f'<div class="ta-sub">{kw} of {len(m_)} mandals stay whole on most maps. Each row: how often the mandal '
                f'is kept in one seat, how many seats it touches, and how often its main seat is reserved.</div></div>',
                unsafe_allow_html=True)
    st.caption(f"Seats it touches: mean (5th–95th percentile across {int(d['maps'])} simulated maps). The simulator keeps mandals whole "
               f"where population allows (2008 Commission practice). Mandals "
               f"bigger than one seat, or cities, are split by necessity. Whole-mandal preference: "
               f"{BADGE[cfg.rules['mandal_surcharge'].status] if 'mandal_surcharge' in cfg.rules else '—'} "
               f"Which mandals go together, as whole divisions: the "
               f"**Divisions** tab; seats with past votes: **Seat explorer**.")

    # ---------------------------------------------------------------- mandals
    m = m_
    show = m[["mandal_name", "population", "sc_share", "st_share", "p_kept_whole", "seats_mean", "seats_p05",
              "seats_p95", "p_main_seat_sc", "p_main_seat_st"]].copy()
    for c in ("sc_share", "st_share", "p_kept_whole", "p_main_seat_sc", "p_main_seat_st"):
        show[c] = show[c] * 100
    show["split over"] = [(f"{round_half_up(lo)} (every map)" if round_half_up(lo) == round_half_up(hi)
                           and abs(a - round_half_up(lo)) < 0.05 else rng(a, lo, hi))
                          for a, lo, hi in zip(show["seats_mean"], show["seats_p05"], show["seats_p95"])]
    pct = lambda label, help=None: st.column_config.NumberColumn(label, format="%.0f%%", help=help)  # noqa: E731
    bar = lambda label, help=None: st.column_config.ProgressColumn(label, format="%.0f%%", min_value=0,  # noqa: E731
                                                                   max_value=100, help=help)
    cols = ["mandal_name", "population", "p_kept_whole", "split over", "sc_share", "st_share",
            "p_main_seat_sc", "p_main_seat_st"]
    never = [c for c, w in (("p_main_seat_sc", "SC"), ("p_main_seat_st", "ST")) if not show[c].fillna(0).gt(0).any()]
    cols = [c for c in cols if c not in never]              # display only: a column of 0% says nothing
    st.dataframe(indian(show[cols]), hide_index=True, width="stretch",
                 height=(len(show) + 1) * 35 + 3,
                 column_config={
                     "mandal_name": "Mandal", "population": st.column_config.NumberColumn("Population"),
                     "sc_share": pct("SC %"), "st_share": pct("ST %"),
                     "p_kept_whole": bar("Kept whole", "Share of maps where the whole mandal is in one seat"),
                     "split over": st.column_config.TextColumn("Seats it touches",
                                                               help="Typical number (range on 9 in 10 maps)"),
                     "p_main_seat_sc": bar("Main seat SC", "Share of maps where its main seat is reserved SC"),
                     "p_main_seat_st": bar("Main seat ST", "Share of maps where its main seat is reserved ST")})
    if never:
        st.caption(" · ".join(f"No mandal's main seat is reserved {'SC' if c.endswith('sc') else 'ST'} on any map."
                              for c in never))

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
            box.dataframe(indian(one[cols]), hide_index=True, width="stretch", column_config={
                "ac_id": "Seat", "category": "Reserved", "pc_no": "Lok Sabha seat (simulated)",
                "population": st.column_config.NumberColumn("Population"),
                "deviation": st.column_config.NumberColumn("vs average seat", format="%+.1f%%"),
                "sc_share": pct("SC %"), "st_share": pct("ST %"), "mandals_count": "Mandals",
                "mandals": st.column_config.TextColumn("Mandals in the seat (share of mandal if split)", width="large")})
            box.caption(f"Seat numbers are labels within this simulated map, not official numbers. Tolerance "
                        f"±{cfg.rule('tolerance'):.0%} {BADGE[cfg.rules['tolerance'].status]}; reservation order "
                        f"{'ST seats first, then SC' if str(cfg.rule('reservation_order')).upper().startswith('ST') else 'SC seats first, then ST'} "
                        f"{BADGE[cfg.rules['reservation_order'].status]}. "
                        f"See it on **Map & past votes**.")
