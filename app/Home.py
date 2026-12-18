"""AP Delimitation dashboard: entry point and top navigation (T6.1).

Run:  streamlit run app/Home.py      (scripts/dashboard.sh does this; Streamlit Community Cloud starts here too)
Data: reads data/delimitation.duckdb read-only, or deploy/delimitation.duckdb on the hosted copy. Never computes.

Pages (2026-12-12, after the redundancy review): Overview · Seat explorer · Map & past votes · Districts · Rules & runs.
2026-12-18: + Districts · today's towns (scenario alt_urban_now: corrected map data, today's towns; Districts unchanged).
The former Seats page was dropped (Map and Seat explorer cover it); District, District probabilities and District sets
became the three tabs of Districts.
"""
from __future__ import annotations

import streamlit as st

st.set_page_config(page_title="AP Delimitation", page_icon="🗺️", layout="wide", initial_sidebar_state="collapsed")

nav = st.navigation([
    st.Page("views/overview.py", title="Overview", icon=":material/home:", default=True),
    st.Page("views/seat_explorer.py", title="Seat explorer", icon=":material/how_to_vote:", url_path="seat_explorer"),
    st.Page("views/districts.py", title="Districts", icon=":material/map:", url_path="districts"),
    st.Page("views/districts_now.py", title="Districts (today's towns)", icon=":material/location_city:",
            url_path="districts_now"),
    st.Page("views/map.py", title="Map & past votes", icon=":material/layers:", url_path="map"),
    st.Page("views/rules.py", title="Rules & runs", icon=":material/rule:", url_path="rules"),
], position="top")
import theme  # noqa: E402  menu styled at first paint, before the page's own code runs
theme.inject()
nav.run()
