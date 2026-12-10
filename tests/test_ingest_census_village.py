"""T1.1 village census tests on a tiny SYNTHETIC census (no real data): Khammam transfer, town de-duplication,
18+ estimate and range, LGD override, district totals for both maps, reconciliation guards."""
import pandas as pd
import pytest

from delimitation.config import load_config
from delimitation.ingest_census_village import (anomaly_flags, build, district_population, estimate_adults,
                                                present_day_ap, select_units)

CFG = load_config()


def row(dist, sd, code, ward, level, name, tru, pop, p06=0, sc=0, st=0, hh=None, m=None):
    m = pop // 2 if m is None else m
    return {"State": "28", "District": dist, "Subdistt": sd, "Town/Village": code, "Ward": ward, "EB": "000000",
            "Level": level, "Name": name, "TRU": tru, "No_HH": hh if hh is not None else max(pop // 4, 0),
            "TOT_P": pop, "TOT_M": m, "TOT_F": pop - m, "P_06": p06, "P_SC": sc, "P_ST": st}


def synthetic_tv() -> pd.DataFrame:
    r = [
        # Krishna (547): one mandal with 2 villages and a corporation listed twice (M Corp. + OG, and M Corp.)
        row("547", "00000", "000000", "0000", "DISTRICT", "Krishna", "Total", 2000, 200, 100, 10),
        row("547", "00000", "000000", "0000", "DISTRICT", "Krishna", "Rural", 800, 100, 60, 10),
        row("547", "00000", "000000", "0000", "DISTRICT", "Krishna", "Urban", 1200, 100, 40, 0),
        row("547", "05010", "000000", "0000", "SUB-DISTRICT", "Vijayawada", "Total", 2000, 200, 100, 10),
        row("547", "05010", "589001", "0000", "VILLAGE", "Alpha", "Rural", 500, 60, 40, 10),
        row("547", "05010", "589002", "0000", "VILLAGE", "Beta", "Rural", 300, 40, 20, 0),
        row("547", "05010", "802969", "0000", "TOWN", "Vijayawada (M Corp. + OG)", "Urban", 1200, 100, 40, 0),
        row("547", "05010", "802969", "0000", "TOWN", "Vijayawada (M Corp.)", "Urban", 1000, 80, 30, 0),
        row("547", "05010", "802969", "0001", "WARD", "Vijayawada (M Corp.) WARD NO.-0001", "Urban", 1000, 80, 30, 0),
        row("547", "05010", "802969", "0002", "WARD", "Alpha (OG) (Part) WARD NO.-0002 (Rural MDDS CODE:589001)",
            "Urban", 200, 20, 10, 0),
        # Khammam (541): Bhadrachalam mandal (CT stays in Telangana), Burgampadu (Sarapaka CT + Pinapaka stay),
        # a whole transferred mandal, and a mandal that stays in Telangana entirely
        row("541", "04730", "579042", "0000", "VILLAGE", "Yetapaka", "Rural", 300, 30, 0, 200),
        row("541", "04730", "579086", "0000", "TOWN", "Bhadrachalam (CT)", "Urban", 5000, 400, 300, 100),
        row("541", "04730", "579086", "0001", "WARD", "Bhadrachalam WARD NO.-0001", "Urban", 5000, 400, 300, 100),
        row("541", "04736", "579341", "0000", "VILLAGE", "Pinapaka Pattinagar", "Rural", 100, 10),
        row("541", "04736", "579346", "0000", "VILLAGE", "Seetharama Nagar", "Rural", 120, 12),
        row("541", "04736", "579352", "0000", "TOWN", "Sarapaka (CT)", "Urban", 2000, 200),
        row("541", "04731", "579100", "0000", "VILLAGE", "Kunavaram", "Rural", 400, 40, 0, 300),
        row("541", "04757", "579900", "0000", "TOWN", "Khammam (M Corp.)", "Urban", 9000, 900),
    ]
    return pd.DataFrame(r)


SHARES = pd.DataFrame({"District": ["547", "547", "541", "541"], "TRU": ["Rural", "Urban", "Rural", "Urban"],
                       "share": [0.75, 0.80, 0.70, 0.78], "c06": [0.11, 0.09, 0.12, 0.10]})
MANDAL_DISTRICT = {"05010": "NTR"}
LGD_D = pd.DataFrame({"district_code": [801, 802, 803, 804], "district_name": ["NTR", "Polavaram", "Eluru", "Krishna"]})


def test_select_units_keeps_larger_town_row_once():
    u = select_units(synthetic_tv())
    vij = u[u["Town/Village"] == "802969"]
    assert len(vij) == 1 and vij.iloc[0]["TOT_P"] == 1200
    assert "WARD" not in set(u.Level)


def test_present_day_ap_applies_act_19_of_2014():
    u = present_day_ap(select_units(synthetic_tv()), CFG.rule("khammam_transfer_2014"))
    kh = set(u.loc[u.District == "541", "Name"])
    assert kh == {"Yetapaka", "Seetharama Nagar", "Kunavaram"}          # Bhadrachalam CT, Sarapaka, Pinapaka, Khammam out


def test_estimate_adults_formula_and_range():
    u = select_units(synthetic_tv())
    u = estimate_adults(u[u.District == "547"], SHARES)
    alpha = u[u.Name == "Alpha"].iloc[0]
    assert alpha["est"] == round((500 - 60) * 0.75)                        # 330
    assert (u["low"] <= u["est"]).all() and (u["est"] <= u["high"]).all()
    assert (u["high"] <= u["TOT_P"] - u["P_06"]).all()


def test_estimate_adults_fails_without_share():
    u = select_units(synthetic_tv())
    with pytest.raises(ValueError, match="No C-13 share"):
        estimate_adults(u, SHARES[SHARES.District == "547"])


def test_anomaly_flags():
    u = pd.DataFrame([row("547", "1", "1", "0", "VILLAGE", "Camp", "Rural", 400, 10, m=390, hh=8)])
    assert set(anomaly_flags(u).iloc[0].split(";")) == {"SEX_RATIO_EXTREME", "HH_SIZE_OUTSIDE_2_8"}


def test_build_end_to_end_reconciles_and_links_wards():
    tv = synthetic_tv()
    v, wards, checks = build(tv, SHARES, CFG, MANDAL_DISTRICT, LGD_D, None)
    assert checks["total_population"] == 2000 + 300 + 120 + 400
    assert checks["khammam_transferred_population"] == 820
    assert set(v.loc[v.district_2011_code == "541", "district_current"]) == {"Polavaram", "Eluru"}
    assert v.unit_id.is_unique and wards.ward_id.is_unique
    assert len(wards) == 2 and wards.total_population.sum() == 1200      # Bhadrachalam ward dropped with its town
    og = wards[wards.is_outgrowth].iloc[0]
    assert og.og_village_code == "589001" and og.og_partial
    assert v.loc[v.village_town_name == "Alpha", "has_urban_outgrowth_part"].item()


def test_lgd_village_record_overrides_mandal_mapping():
    lgd_v = pd.DataFrame({"village_code": [9001], "village_census2011_code": pd.array([589002], "Int64"),
                          "mandal_code": [55], "mandal_name": ["Vijayawada Rural"], "district_code": [804],
                          "district_name": ["Krishna"]})
    v, _, checks = build(synthetic_tv(), SHARES, CFG, MANDAL_DISTRICT, LGD_D, lgd_v)
    beta = v[v.village_town_name == "Beta"].iloc[0]
    assert beta.district_current == "Krishna" and beta.mapping_basis == "LGD village record"
    assert beta.district_disagrees_with_lgd and checks["villages_where_lgd_district_differs_from_mandal_mapping"] == 1
    assert beta.lgd_village_code == 9001


def test_build_refuses_when_district_totals_do_not_reconcile():
    tv = synthetic_tv()
    tv.loc[tv.Name == "Beta", "TOT_P"] = 301
    with pytest.raises(ValueError, match="do not reconcile"):
        build(tv, SHARES, CFG, MANDAL_DISTRICT, LGD_D, None)


def test_district_population_both_maps_same_total():
    v, _, _ = build(synthetic_tv(), SHARES, CFG, MANDAL_DISTRICT, LGD_D, None)
    dp = district_population(v, CFG.rule("khammam_transfer_old_districts"))
    tot = dp.groupby("district_map")["population"].sum()
    assert tot[28] == tot[13] == v.total_population.sum()
    d13 = dp[dp.district_map == 13].set_index("district_name")["population"]
    assert d13["East Godavari"] == 300 + 400 and d13["West Godavari"] == 120   # Khammam transfer placed per config
    assert set(dp.district_code.str[:4]) == {"LGD-", "C11-"}
