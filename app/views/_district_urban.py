"""Districts (today's towns) page, "Urban & rural" tab: how the district's places count as urban or rural today
(F22, LGD urban local bodies) against Census 2011, what that does to its seat types, whether its cities stay
together (F21), and the map-data corrections (geo2) that touch it.

Reads silver urban_now_unit + census2011_village_pca (the page's corrected version), gold urban_mix / urban_seats /
urban_city_detail for the page's scenario and, for comparison, the Census 2011 scenario alt_urban. Displays only;
recommends no boundary.
"""
from __future__ import annotations

import re

import pandas as pd
import streamlit as st

import theme
from common import BADGE, indian, inr
from delimitation.allocation import round_half_up

TYPES = ("Rural", "Semi-urban", "Urban")


def _n(v) -> str:
    v = float(v)
    return str(int(round_half_up(v))) if abs(v - round_half_up(v)) < 0.05 else f"{v:.1f}"


def _rng(m, lo, hi) -> str:
    return _n(m) if _n(lo) == _n(hi) == _n(m) else f"{_n(m)} ({_n(lo)}–{_n(hi)})"


def _units(D, code_int: int) -> pd.DataFrame:
    if "silver.urban_now_unit" not in D.tables:
        return pd.DataFrame()
    return D._q("SELECT u.unit_id, u.urban_now, u.ulb_name, u.basis, u.lgd_category, u.census_2011, "
                "u.total_population, v.village_town_name, v.mandal_2011, v.unit_type "
                "FROM silver.urban_now_unit u JOIN silver.census2011_village_pca v USING (unit_id) "
                "WHERE CAST(v.district_code AS VARCHAR) = ?", (str(code_int),))


def _why(basis: str) -> str:
    """The stored rule, in plain words."""
    b = str(basis or "")
    km = re.search(r"(\d+) km", b)
    near = f"; joined to the nearest urban body ({km.group(1)} km)" if km and "nearest body in district" in b else ""
    if b == "town is a body":
        return "2011 town, an urban body today"
    if b.startswith("town became"):
        return "2011 census town, now its own urban body"
    if b.startswith("village became"):
        return "2011 village, now its own urban body"
    if b.startswith("statutory town merged"):
        return "2011 town, merged into a larger urban body"
    if b.startswith("census town, LGD"):
        return "2011 census town that LGD no longer lists as a village" + (near or ", inside the urban body of its mandal")
    if b.startswith("LGD"):
        if "rural" in b:
            return "LGD no longer lists it as a village, but no urban body is near: kept rural"
        return "2011 village that LGD no longer lists as a village" + (near or ", inside the urban body of its mandal")
    if b.startswith("census town with no body"):
        return "2011 census town, governed as a village (gram panchayat) today"
    return "village"


def render(D, cfg, scenario: str, code: str, pick: str, compare: str = "alt_urban") -> None:  # noqa: C901
    code_int = int(str(code).replace("LGD-", ""))
    u = _units(D, code_int)
    if u.empty:
        theme.alert("This tab needs the urban-bodies table: run `delim --urban-now --geo geo2`.", "warning")
        return
    pop = float(u["total_population"].sum())
    u11 = float(u.loc[u["census_2011"] == "Urban", "total_population"].sum())
    unow = float(u.loc[u["urban_now"], "total_population"].sum())
    bodies = u.loc[u["urban_now"], "ulb_name"].nunique()
    st.markdown(f'<div class="ta-stabhead"><div class="ta-eyebrow">Urban & rural · today\'s urban bodies (LGD)</div>'
                f'<div class="ta-card-title" style="font-size:1.25rem">{pick}: who counts as urban today?</div>'
                f'<div class="ta-sub">A place is urban if it lies in one of today\'s municipal corporations, '
                f'municipalities or nagar panchayats. Census 2011 counted only its 2011 towns. Population figures stay '
                f'Census 2011.</div></div>', unsafe_allow_html=True)
    share = lambda x: "<1%" if 0 < x < 0.005 else f"{x:.0%}"  # noqa: E731
    moved = int((u["urban_now"] != (u["census_2011"] == "Urban")).sum())
    net = (f"{inr(abs(unow - u11))} people net {'to urban' if unow > u11 else 'to rural'}" if round(unow) != round(u11)
           else "no net change in urban people")
    theme.stats([
        {"label": "Urban by Census 2011", "value": share(u11 / pop), "note": f"{inr(u11)} of {inr(pop)} people",
         "icon": "people"},
        {"label": "Urban by today's bodies", "value": share(unow / pop), "note": f"{inr(unow)} people · "
         f"{bodies} urban bod{'y' if bodies == 1 else 'ies'}", "icon": "district"},
        {"label": "Places that changed", "value": str(moved), "note": net,
         "icon": "layers"},
    ])

    # ---------------------------------------------------------------- seat types
    st.markdown("##### Seat types in this district")
    mix = D.table("urban_mix", scenario)
    old = D.table("urban_mix", compare)
    if mix.empty or not (mix["scope"] == code).any():
        st.caption("Not available: the urban step has not been run for this scenario.")
    rows = []
    for t in TYPES:
        r = mix[(mix["scope"] == code) & (mix["seat_type"] == t)] if len(mix) else mix
        o = old[(old["scope"] == code) & (old["seat_type"] == t)] if len(old) else old
        rows.append({"Seat type": t,
                     "Today's towns (this page)": _rng(r["seats_mean"].iat[0], r["seats_p05"].iat[0], r["seats_p95"].iat[0]) if len(r) else ("0" if len(mix) else "not run"),
                     "Census 2011 towns (Districts page, alt_urban)": _rng(o["seats_mean"].iat[0], o["seats_p05"].iat[0], o["seats_p95"].iat[0]) if len(o) else ("0" if len(old) else "not run")})
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    cuts = (cfg.rules["urban_rural_cut"].value, cfg.rules["urban_urban_cut"].value) if "urban_rural_cut" in cfg.rules else (0.25, 0.5)
    st.caption(f"Seats per type: mean (5th–95th percentile across maps). Rural: under {cuts[0]:.0%} of the seat's people "
               f"urban; Urban: {cuts[1]:.0%} or more; Semi-urban in between "
               f"{BADGE[cfg.rules['urban_rural_cut'].status] if 'urban_rural_cut' in cfg.rules else ''}. "
               "Display only: the law has no urban or rural seats. The Districts page's alt_urban uses the uncorrected "
               "map data, so a difference can also come from the corrections listed below.")

    # ---------------------------------------------------------------- bodies
    st.markdown("##### Urban bodies today")
    b = u[u["urban_now"]].copy()
    if b.empty:
        st.caption("No place in this district lies in an urban body today.")
    else:
        g = b.groupby("ulb_name").agg(people=("total_population", "sum"),
                                      towns=("unit_type", lambda s: int((s.astype(str).str.title() == "Town").sum())),
                                      villages=("unit_type", lambda s: int((s.astype(str).str.title() != "Town").sum())),
                                      was_rural=("census_2011", lambda s: int((s == "Rural").sum())),
                                      mandals=("mandal_2011", lambda s: ", ".join(sorted(set(map(str, s)))))
                                      ).reset_index().sort_values("people", ascending=False)
        g = g.rename(columns={"ulb_name": "Urban body", "people": "People (2011)", "towns": "2011 towns",
                              "villages": "2011 villages", "was_rural": "Rural in 2011", "mandals": "2011 mandals"})
        st.dataframe(indian(g, ("People (2011)",)), hide_index=True, width="stretch",
                     column_config={"Rural in 2011": st.column_config.NumberColumn(
                         help="Places in this body that Census 2011 counted as rural")})

    # ---------------------------------------------------------------- changed places
    ch = u[u["urban_now"] != (u["census_2011"] == "Urban")].copy()
    st.markdown(f"##### Places whose status changed ({len(ch)})")
    if ch.empty:
        st.caption("None: every place counts the same as in Census 2011.")
    else:
        ch["Now"] = ch["urban_now"].map({True: "Urban", False: "Rural"})
        ch["Why"] = ch["basis"].map(_why)
        ch = ch.sort_values("total_population", ascending=False)
        show = ch[["village_town_name", "mandal_2011", "total_population", "census_2011", "Now", "ulb_name", "Why"]]
        show = show.rename(columns={"village_town_name": "Place", "mandal_2011": "2011 mandal",
                                    "total_population": "People (2011)", "census_2011": "2011",
                                    "ulb_name": "Urban body today"})
        st.dataframe(indian(show, ("People (2011)",)), hide_index=True, width="stretch", height=min(36 * (len(show) + 1) + 3, 460))
    kept = u[(~u["urban_now"]) & u["basis"].astype(str).str.contains("no urban body")]
    if len(kept):
        st.caption(f"{len(kept)} place(s) LGD lists as no longer rural stay rural here: no urban body covers their "
                   f"mandal or lies within {cfg.rule('urban_now_rules').get('max_km_outside_mandal', 20) if 'urban_now_rules' in cfg.rules else 20} km "
                   f"in the district ({inr(kept['total_population'].sum())} people).")

    # ---------------------------------------------------------------- cities
    cd = D.table("urban_city_detail", scenario)
    cd = cd[cd["district_code"] == code] if len(cd) else cd
    st.markdown("##### Are its cities kept together?")
    if not len(cd):
        st.caption("No town here is big enough to be split into ward blocks, so every town is one block and is never "
                   "split.")
    else:
        t = cd.copy()
        t["Seats it touches"] = [_rng(m, lo, hi) for m, lo, hi in zip(t["pieces"], t["pieces_p05"], t["pieces_p95"])]
        t["City seats"] = [_rng(m, lo, hi) for m, lo, hi in zip(t["own_seats"], t["own_seats_p05"], t["own_seats_p95"])]
        t["Fewest possible"] = t["min_pieces"].astype(int)
        t["Split more than needed"] = t["split_beyond_min"] * 100
        t = t.rename(columns={"name": "City", "population": "People (2011)", "quotas": "Seats' worth"})
        st.dataframe(indian(t[["City", "People (2011)", "Seats' worth", "Fewest possible", "Seats it touches",
                               "City seats", "Split more than needed"]], ("People (2011)",)), hide_index=True, width="stretch",
                     column_config={"Seats' worth": st.column_config.NumberColumn(
                                        format="%.2f", help="People ÷ the average seat"),
                                    "Split more than needed": st.column_config.ProgressColumn(
                                        format="%.0f%%", min_value=0, max_value=100,
                                        help="Share of maps where the city touches more seats than the fewest possible")})
        st.caption("City: a town big enough to be split into ward blocks. City seat: 90% or more of the seat's people "
                   "in that city. Fewest possible: its people / the largest legal seat, rounded up. Mean (5th–95th "
                   "percentile) across maps. Census 2011 wards have no outlines, so seats inside a city have the right "
                   "population but not a real shape.")

    # ---------------------------------------------------------------- corrections
    fixes = _fixes(D, cfg, code_int)
    with st.expander(f"Map-data corrections in this district ({len(fixes)})", expanded=False):
        if fixes:
            for f, tech in fixes:
                st.markdown(f"- {f}")
                if tech:
                    st.caption(tech)
        else:
            st.caption("None of the corrections touches this district.")
        st.caption("This page uses a corrected copy of the map data. The raw files are unchanged, and the "
                   "Districts page keeps the original copy. Every correction is listed in config "
                   "`boundary_corrections` " + (BADGE[cfg.rules['boundary_corrections'].status]
                                                if "boundary_corrections" in cfg.rules else "") + ".")


def _fixes(D, cfg, code_int: int) -> list[tuple[str, str]]:
    """(plain summary, technical detail) for the corrections whose place is in this district."""
    if "boundary_corrections" not in cfg.rules:
        return []
    geo = getattr(D, "geo", None) or "geo2"
    c = cfg.rule("boundary_corrections").get(geo, {}) or {}
    codes = {str(r["code"]): r for r in c.get("recode", [])} | {str(r["code"]): r for r in c.get("uncode", [])}
    codes |= {str(r["to"]): r for r in c.get("recode", [])}
    nodes = {str(k).lstrip("C"): v for k, v in (c.get("ac_override") or {}).items()}
    want = sorted(set(codes) | set(nodes))
    if not want:
        return []
    ph = ",".join("?" * len(want))
    v = D._q(f"SELECT census_code, village_town_name, mandal_2011, district_code FROM silver.census2011_village_pca "
             f"WHERE CAST(census_code AS VARCHAR) IN ({ph})", tuple(want))
    v = v[v["district_code"].astype(str) == str(code_int)]
    out = []
    for r in v.itertuples():
        cc = str(r.census_code)
        if cc in codes:
            row = codes[cc]
            out.append((f"**{r.village_town_name}** ({r.mandal_2011}): {row.get('summary') or 'outline corrected'}",
                        str(row.get("why", ""))))
        if cc in nodes:
            out.append((f"**{r.village_town_name}** ({r.mandal_2011}): its present constituency now follows the "
                        f"official LGD list (constituency {nodes[cc]})", "Its outline's point fell in another constituency."))
    for no, name in (c.get("ac_name_fix") or {}).items():
        if "silver.ac_2008" in D.tables:
            hit = D._q("SELECT ac_2008_no FROM silver.ac_2008 WHERE ac_2008_no = ?", (int(no),))
            if len(hit) and _ac_in_district(D, int(no), code_int):
                out.append((f"Present constituency {no} is named **{str(name).title()}**",
                            "The raw map layer spells it differently."))
    return list(dict.fromkeys(out))


def _ac_in_district(D, ac_no: int, code_int: int) -> bool:
    if "silver.graph_nodes" not in D.tables:
        return False
    r = D._q("SELECT COUNT(*) AS n FROM silver.graph_nodes WHERE ac_2008_no = ? AND CAST(district_code AS VARCHAR) = ?",
             (ac_no, str(code_int)))
    return bool(len(r) and int(r["n"].iat[0]) > 0)
