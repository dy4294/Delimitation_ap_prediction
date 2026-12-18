"""T6.1: dashboard read layer, tested on SQLite (same SQL as the DuckDB views; no DuckDB needed)."""
import sqlite3

import pandas as pd
import pytest

from delimitation.config import load_config
from delimitation.dashboard import DashboardData, rule_status_table, status_counts


@pytest.fixture
def data():
    con = sqlite3.connect(":memory:")
    con.execute("ATTACH ':memory:' AS gold")

    def put(df, name):                       # pandas ignores schema= on SQLite, so copy into gold.<name>
        df.to_sql(f"tmp_{name}", con, index=False)
        con.execute(f"CREATE TABLE gold.{name} AS SELECT * FROM tmp_{name}")
    runs = pd.DataFrame([
        {"run_id": "r1", "stage": "allocation", "scenario": "base", "status": "success", "data_kind": "SAMPLE",
         "config_version": "0.9.0", "finished_at": "2026-12-01"},
        {"run_id": "r2", "stage": "allocation", "scenario": "base", "status": "success", "data_kind": "REAL",
         "config_version": "0.10.0", "finished_at": "2026-12-02"},
        {"run_id": "r3", "stage": "reservation", "scenario": "base", "status": "failed", "data_kind": "REAL",
         "config_version": "0.10.0", "finished_at": "2026-12-03"},
        {"run_id": "r4", "stage": "allocation", "scenario": "alt", "status": "success", "data_kind": "REAL",
         "config_version": "0.10.0", "finished_at": "2026-12-04"}])
    put(runs, "runs")
    put(pd.DataFrame([{"scenario_id": "base", "seats_ac": 263, "seats_pc": 38, "population": 49577103, "districts": 28,
                   "districts_red": 0, "districts_amber": 2}]), "allocation_summary")
    put(pd.DataFrame([{"scenario_id": "base", "map_no": m, "ac_id": f"a{a}"} for m in range(3) for a in range(4)]
                 ), "ensemble_maps")
    put(pd.DataFrame([{"scenario_id": "base", "level": "AC", "category": "SC", "seats": 45, "women_seats": 15}]
                 ), "reservation_counts")
    tables = {"gold." + t for (t,) in con.execute("SELECT name FROM gold.sqlite_master WHERE type='table'")}
    return DashboardData(lambda sql, p=(): pd.read_sql_query(sql, con, params=p), tables)


def test_scenarios_and_latest_successful_run(data):
    assert data.scenarios() == ["base", "alt"]
    latest = data.latest("base")
    assert set(latest) == {"allocation"}                    # the failed reservation run is ignored
    assert latest["allocation"].run_id == "r2" and not latest["allocation"].synthetic
    assert "config v0.10.0" in latest["allocation"].label()


def test_pipeline_status_marks_missing_and_stale_stages(data):
    ps = data.pipeline_status("base", config_version="0.11.0").set_index("stage")
    assert ps.loc["allocation", "done"] and ps.loc["allocation", "stale"]
    assert not ps.loc["ensemble", "done"] and ps.loc["ensemble", "command"] == "delim --stage ensemble --scenario base"


def test_headline_reads_only_what_exists(data):
    h = data.headline("base")
    assert (h["seats_ac"], h["seats_pc"], h["districts_red"], h["maps"]) == (263, 38, 0, 3)
    assert h["reserved"] == {("AC", "SC"): (45, 15)}
    empty = data.headline("alt")
    assert empty["seats_ac"] is None and empty["maps"] is None and empty["reserved"] is None
    assert data.table("not_built_yet", "base").empty


def test_rule_status_table_lists_every_rule_unsettled_first():
    cfg = load_config()
    rs = rule_status_table(cfg)
    assert len(rs) == len(cfg.rules) and rs["status"].iloc[0] == "ASSUMED"
    assert rs["status"].iloc[-1] == "CONFIRMED" and sum(status_counts(cfg).values()) == len(cfg.rules)


def test_empty_database_has_no_scenarios():
    """refresh_duckdb() on an empty data folder makes gold.runs with only 5 columns (no finished_at)."""
    con = sqlite3.connect(":memory:")
    con.execute("ATTACH ':memory:' AS gold")
    con.execute("CREATE TABLE gold.runs (run_id TEXT, stage TEXT, scenario TEXT, status TEXT, data_kind TEXT)")
    d = DashboardData(lambda sql, p=(): pd.read_sql_query(sql, con, params=p), {"gold.runs"})
    assert d.scenarios() == [] and d.latest("base") == {}


def test_district_page_reads(data):
    # reuse the fixture's connection via a fresh one with the district tables
    con = sqlite3.connect(":memory:")
    con.execute("ATTACH ':memory:' AS gold")

    def put(df, name):
        df.to_sql(f"tmp_{name}", con, index=False)
        con.execute(f"CREATE TABLE gold.{name} AS SELECT * FROM tmp_{name}")
    s = {"scenario_id": "base"}
    put(pd.DataFrame([{**s, "district_code": "LGD-1", "district_name": "Zed", "seats": 2},
                      {**s, "district_code": "LGD-2", "district_name": "Alpha", "seats": 3}]), "district_overview")
    put(pd.DataFrame([{**s, "district_code": "LGD-1", "mandal_code": c, "mandal_name": n, "population": p}
                      for c, n, p in (("A", "Ay", 10), ("B", "Bee", 30))]), "mandal_seats")
    put(pd.DataFrame([{**s, "district_code": "LGD-1", "mandal_code_a": "A", "mandal_code_b": "B", "p_same_seat": .4}]),
        "mandal_pairs")
    put(pd.DataFrame([{**s, "map_no": m, "district_code": "LGD-1", "ac_id": "LGD-1-01", "mandal_code": c,
                       "population": 10, "share_of_seat": .5, "share_of_mandal": f}
                      for m in (0, 1) for c, f in (("A", 1.0), ("B", 0.25))]), "ac_mandals")
    put(pd.DataFrame([{**s, "map_no": 0, "district_code": "LGD-1", "ac_id": "LGD-1-01", "pc_no": 4,
                       "deviation": .01, "sc_share": .2, "st_share": 0, "category": "SC"}]), "ensemble_maps")
    tables = {"gold." + t for (t,) in con.execute("SELECT name FROM gold.sqlite_master WHERE type='table'")}
    d = DashboardData(lambda sql, p=(): pd.read_sql_query(sql, con, params=p), tables)
    assert d.districts("base")["district_name"].tolist() == ["Alpha", "Zed"]
    assert d.district_mandals("base", "LGD-1")["mandal_name"].tolist() == ["Bee", "Ay"]
    assert d.district_pairs("base", "LGD-1")[["mandal_a", "mandal_b"]].iloc[0].tolist() == ["Ay", "Bee"]
    assert d.map_numbers("base") == [0, 1]
    one = d.district_map("base", "LGD-1", 0).iloc[0]
    assert one["mandals"] == "Ay; Bee (25%)" and one["category"] == "SC" and one["pc_no"] == 4
    assert d.district_map("base", "LGD-9", 0).empty


def test_share_style_scale():
    from delimitation.dashboard import share_style
    assert share_style(None) == "" and share_style(float("nan")) == ""
    assert share_style(0.0, "#ffffff", "#000000", 0.5).startswith("background-color: #ffffff; color: #111111")
    assert share_style(0.9, "#ffffff", "#000000", 0.5).startswith("background-color: #000000; color: #ffffff")
    assert "#808080" in share_style(0.25, "#ffffff", "#000000", 0.5)


def test_map_reads_and_city_constituency():
    con = sqlite3.connect(":memory:")
    con.execute("ATTACH ':memory:' AS gold")
    con.execute("ATTACH ':memory:' AS silver")

    def put(df, schema, name):
        df.to_sql(f"tmp_{schema}_{name}", con, index=False)
        con.execute(f"CREATE TABLE {schema}.{name} AS SELECT * FROM tmp_{schema}_{name}")
    s = {"scenario_id": "base"}
    put(pd.DataFrame({"poly_index": [0, 1], "part": 0, "node_id": ["C1", "C2"], "district_code": 7,
                      "mandal_2011_code": ["00001", "00002"], "name": ["A", "B"], "ring": "[[0,0],[1,0],[1,1],[0,0]]"}),
        "silver", "map_villages")
    put(pd.DataFrame({"node_id": ["C1", "C2"], "district_code": 7, "ac_2008_no": [5.0, None]}), "silver",
        "graph_nodes")
    put(pd.DataFrame({"ac_2008_no": [95], "ac_name": ["Guntur East"], "city": ["Big City"], "km_to_city_point": 2.0}),
        "silver", "ac_2008_city")
    put(pd.DataFrame([{**s, "node_id": "C1", "district_code": "LGD-7", "predicted_seat": "LGD-7-01"},
                      {**s, "node_id": "C2", "district_code": "LGD-7", "predicted_seat": "LGD-7-02"}]),
        "gold", "predicted_node_seat")
    put(pd.DataFrame([{**s, "ac_2008": "5", "ac_2008_name": "Rampur", "district_code": "LGD-7",
                       "predicted_seat": "LGD-7-01", "population": 10, "share_of_2008_ac": 1.0, "mandals": "A"},
                      {**s, "ac_2008": "city wards: Big City", "ac_2008_name": "city wards: Big City",
                       "district_code": "LGD-7", "predicted_seat": "LGD-7-02", "population": 5,
                       "share_of_2008_ac": 1.0, "mandals": "B"}]), "gold", "current_to_new")
    tables = {f"{sc}.{t}" for sc in ("gold", "silver")
              for (t,) in con.execute(f"SELECT name FROM {sc}.sqlite_master WHERE type='table'")}
    d = DashboardData(lambda sql, p=(): pd.read_sql_query(sql, con, params=p), tables)
    v = d.map_villages("base", "LGD-7")
    assert v.set_index("node_id")["predicted_seat"].to_dict() == {"C1": "LGD-7-01", "C2": "LGD-7-02"}
    assert v["ac_2008_no"].isna().tolist() == [False, True]
    acs = d.current_acs("base", "LGD-7")
    assert set(acs["ac_2008"]) == {"5", "city wards: Big City", "95"}
    moves, city = d.moves_of("base", "95")                         # city-only constituency -> its city's wards
    assert city == "Big City" and moves["predicted_seat"].tolist() == ["LGD-7-02"]
    moves, city = d.moves_of("base", "5")
    assert city is None and moves["predicted_seat"].tolist() == ["LGD-7-01"]


def test_map_classes_zoom_and_seat_names():
    from delimitation.dashboard import (class_colour, class_labels, class_of, class_style, count_colour_pal,
                                        seat_labels, view_for)
    br = [0.30, 0.40, 0.45, 0.50, 0.55, 0.60]
    pal = ["#ffffcc", "#d9f0a3", "#addd8e", "#78c679", "#41b6c4", "#2c7fb8", "#253494"]
    assert [class_of(x, br) for x in (0.1, 0.30, 0.499, 0.50, 0.7)] == [0, 1, 3, 4, 6]
    assert class_of(None, br) is None and class_colour(float("nan"), br, pal, "#bdbdbd") == [189, 189, 189]
    assert class_labels(br)[0] == "under 30%" and class_labels(br)[4] == "50-55%" and class_labels(br)[-1] == "60%+"
    assert "color: #ffffff" in class_style(0.65, br, pal) and "color: #111111" in class_style(0.1, br, pal)
    assert count_colour_pal(3, ["#000000", "#111111", "#222222", "#333333"]) == [51, 51, 51]
    state = view_for([76.7, 84.8], [12.6, 19.2], 820, 580)
    assert 5.0 < state["zoom"] < 6.5                      # whole state fits (deck.gl 512-px tiles)
    seats = pd.DataFrame({"ac_id": ["LGD-745-02", "LGD-506-10"], "category": ["ST", "GEN"]})
    assert seat_labels(seats, {"LGD-745": "Alluri Sitharama Raju", "LGD-506": "Guntur"}) == {
        "LGD-745-02": "Alluri Sitharama Raju 2 (ST)", "LGD-506-10": "Guntur 10"}
    odds = seats.assign(maps_sc=[0, 0], maps_st=[14, 0], maps_total=[20, 20])
    assert seat_labels(odds, {"LGD-745": "ASR"})["LGD-745-02"] == "ASR 2 (ST, 14/20 maps)"


def test_freq_class_counts_against_elections_with_data():
    from delimitation.dashboard import freq_class
    assert [freq_class(n, 3) for n in (0, 1, 2, 3)] == [0, 1, 2, 3]       # never / some / most / every time
    assert freq_class(2, 2) == 3 and freq_class(1, 2) == 1                 # 2 of 2 is 'every time', not 'most'
    assert freq_class(1, 1) is None                                        # one election is not a pattern
    assert freq_class(None, 3) is None and freq_class(1, 0) is None


def test_seat_colour_graph_touching_seats_differ():
    from delimitation.dashboard import DISTINCT_PALETTE, seat_colour_graph
    seats = [f"S{i}" for i in range(12)]
    pairs = [(f"S{i}", f"S{i + 1}") for i in range(11)] + [("S0", "S5"), ("S2", "S7"), ("S3", "S11")]
    col = seat_colour_graph(seats, pairs)
    assert all(col[a] != col[b] for a, b in pairs)
    assert col == seat_colour_graph(seats, pairs)                         # deterministic
    assert len({tuple(c) for c in col.values()}) > 3                       # an even mix, not 2-3 colours
    assert {tuple(c) for c in col.values()} <= {tuple(int(h[i:i + 2], 16) for i in (1, 3, 5)) for h in DISTINCT_PALETTE}


def test_is_stale_ignores_display_only_config_changes():
    from delimitation.dashboard import is_stale
    raw = {"version": "0.18.0", "results_valid_from": {"default": "0.14.0", "mandals": "0.18.0"}}
    assert not is_stale("ensemble", "0.15.0", raw)
    assert is_stale("mandals", "0.17.0", raw) and not is_stale("mandals", "0.18.0", raw)
    assert is_stale("allocation", "0.9.1", raw)
    assert is_stale("x", "0.1.0", {"version": "0.2.0"}) and not is_stale("x", "0.2.0", {"version": "0.2.0"})


def test_seat_place_names_use_the_anchor_and_directions_for_shared_cities():
    from delimitation.dashboard import seat_place_names
    seats = pd.DataFrame({"ac_id": ["D-01", "D-02", "D-03"], "district_code": "D", "anchor": ["M1", "M2", "M2"]})
    nodes = pd.DataFrame({"node_id": ["a", "b", "c", "d"], "mandal_2011_code": ["M1", "M2", "M2", "M2"],
                          "total_population": [10, 10, 10, 10], "x": [80.0, 81.0, 81.0, 81.2], "y": [16.0, 17.2, 16.8, 17.0]})
    ns = pd.DataFrame({"node_id": ["a", "b", "c", "d"], "predicted_seat": ["D-01", "D-02", "D-03", "D-03"]})
    n = seat_place_names(seats, nodes, ns, {"M1": "Vempalle", "M2": "Guntur (Urban)"})
    assert n["D-01"] == "Vempalle"
    assert n["D-02"] == "Guntur North" and n["D-03"] == "Guntur South"          # city seats: directions, no 'Urban'
    seats1 = seats[seats.ac_id != "D-03"]
    assert seat_place_names(seats1, nodes, ns, {"M1": "Vempalle", "M2": "Guntur (Urban)"})["D-02"] == "Guntur City"


def test_pc_place_names_prefer_the_2008_lok_sabha_seat():
    from delimitation.dashboard import pc_place_names
    nodes = pd.DataFrame({"node_id": list("abcd"), "total_population": [50, 40, 30, 20],
                          "pc_2008_source_no": ["1", "1", "1", "2"], "ac_2008_no": [10, 11, 12, 13]})
    ns = pd.DataFrame({"node_id": list("abcd"), "predicted_seat": ["A", "A", "B", "B"]})
    names = pc_place_names({"A": 1, "B": 2}, nodes, ns, pd.DataFrame({"pc_2008_source_no": ["1", "2"],
                                                                     "pc_name": ["GUNTUR", "BAPATLA (SC)"]}),
                           {10: "Tenali", 12: "Ponnur", 13: "Repalle"})
    assert names[1] == "Guntur" and names[2] in ("Ponnur", "Bapatla")


def test_pc_place_names_does_not_confuse_similar_towns():
    """'Narasaraopet' must not go to the seat holding 'Narasannapeta' (same first 6 letters)."""
    from delimitation.dashboard import pc_place_names
    nodes = pd.DataFrame({"node_id": list("abcd"), "total_population": [50, 40, 30, 20],
                          "pc_2008_source_no": ["1", "1", "2", "2"], "ac_2008_no": [10, 11, 12, 13]})
    ns = pd.DataFrame({"node_id": list("abcd"), "predicted_seat": ["A", "A", "B", "B"]})
    names = pc_place_names({"A": 1, "B": 2}, nodes, ns,
                           pd.DataFrame({"pc_2008_source_no": ["1", "2"], "pc_name": ["SRIKAKULAM", "NARASARAOPET"]}),
                           {10: "Narasannapeta", 11: "Srikakulam", 12: "Narasaraopet", 13: "Chilakaluripet"})
    assert names[1] == "Srikakulam" and names[2] == "Narasaraopet"


def test_district_abstract_counts_core_sets_combinations_and_reserved():
    import json

    import pandas as pd

    from delimitation.dashboard import district_abstract
    dist = pd.DataFrame({"district_code": ["D1", "D2"], "district_name": ["One", "Two"], "population": [600, 301],
                         "seats": [3, 2], "sc_seats_mean": [1.0, 0.0], "sc_seats_p05": [1, 0], "sc_seats_p95": [1, 0],
                         "st_seats_mean": [0.0, 0.4], "st_seats_p05": [0, 0], "st_seats_p95": [0, 1]})
    s = lambda *c: json.dumps([{"codes": x} for x in c])   # noqa: E731
    sets = pd.DataFrame({"district_code": ["D1", "D1", "D1", "D2"], "option": [1, 2, 3, 1],
                         "seats": [s("a;b", "c", "d"), s("a", "b;c", "d"), s("a;c", "b", "d"), s("x", "y")],
                         "p_sop": [0.6, 0.35, 0.05, 0.5], "n_sets": [7, 7, 7, 4]})
    seats = pd.DataFrame({"district_code": ["D1"] * 3 + ["D2"] * 2, "category": ["SC", "GEN", "GEN", "GEN", "ST"]})
    a = district_abstract(dist, sets, seats, coverage=0.9).set_index("district_code")
    assert a.loc["D1", "sets_core"] == 2 and not a.loc["D1", "sets_core_capped"]       # 0.6 + 0.35 >= 0.9
    assert a.loc["D1", "combinations"] == 5                  # a;b c d a b;c  ('d' counted once)
    assert a.loc["D1", "sets_all"] == 7 and a.loc["D1", "avg_population"] == 200
    assert a.loc["D2", "avg_population"] == 151              # 150.5 rounds half up, never to even
    assert a.loc["D2", "sets_core_capped"]                   # the stored sets cover only 50%
    assert (a.loc["D1", "sc_seats"], a.loc["D2", "st_seats"]) == (1, 1)


def test_four_colour_keeps_neighbours_apart_with_four_colours():
    from delimitation.dashboard import four_colour
    pal = ["a", "b", "c", "d", "e"]
    # a wheel: hub touches a ring of 5 (an odd ring needs 3 colours, plus the hub = 4: greedy can need 5)
    ring = [f"r{i}" for i in range(5)]
    pairs = [(ring[i], ring[(i + 1) % 5]) for i in range(5)] + [("hub", r) for r in ring]
    col = four_colour(["hub"] + ring, pairs, pal)
    assert all(col[a] != col[b] for a, b in pairs)
    assert max(col.values()) <= 3                       # 4 colours, never the 5th
    assert four_colour(["x", "y"], [], pal) == {"x": 0, "y": 0}   # nothing touching: one colour is enough
    assert four_colour(["hub"] + ring, pairs, pal) == col          # deterministic


def test_majority_class_matches_map_rule():
    from delimitation.dashboard import majority_class
    assert [majority_class(n, 3) for n in (3, 2, 1, 0)] == [3, 2, 1, 0]
    assert majority_class(2, 2) == 2                    # 2 of 2 elections with data: "Two", as on the Map page
    assert majority_class(1, 1) is None                 # one election is too little to call a pattern
    assert majority_class(None, 3) is None and majority_class(1, float("nan")) is None
    assert majority_class(2, 2, is_bloc=True) == 3      # NDA: every time it fought together
    assert majority_class(1, 2, is_bloc=True) == 1 and majority_class(0, 2, is_bloc=True) == 0


def test_mandal_vote_shares_keeps_missing_years_as_none():
    import pandas as pd

    from delimitation.dashboard import mandal_vote_shares
    rec = pd.DataFrame({"mandal_code": ["5053", "05074"], "party": ["YSRCP", "JSP"],
                        "share_2014": [0.42151, None], "share_2019": [None, None], "share_2024": [0.3823, None]})
    years, sh = mandal_vote_shares(rec)
    assert years == [2014, 2019, 2024]
    assert sh == {"05053": {"YSRCP": [0.4215, None, 0.3823]}}     # all-missing rows dropped; codes padded to 5 digits


def test_for_geo_reads_the_corrected_copy_and_leaves_the_original_alone():
    seen = []
    D = DashboardData(lambda sql, p=(): (seen.append(sql), pd.DataFrame())[1],
                      {"gold.runs", "silver.graph_nodes", "silver.census2011_village_pca", "silver_geo2.graph_nodes",
                       "silver_geo2.urban_now_unit"})
    G = D.for_geo("geo2")
    G._q("SELECT * FROM silver.graph_nodes n JOIN silver.census2011_village_pca v ON 1=1")
    assert seen[-1] == "SELECT * FROM silver_geo2.graph_nodes n JOIN silver.census2011_village_pca v ON 1=1"
    assert "silver.urban_now_unit" in G.tables and "silver.urban_now_unit" not in D.tables and G.geo == "geo2"
    D._q("SELECT * FROM silver.graph_nodes")
    assert seen[-1] == "SELECT * FROM silver.graph_nodes"                 # the original object is unchanged
    assert D.for_geo(None) is D and D.for_geo("geo9") is D                # no such version: the originals


def test_page_scenarios_are_kept_off_the_other_pages():
    pytest.importorskip("streamlit")
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
    from common import page_of, scenario_conf
    cfg = load_config()
    assert page_of(cfg, "alt_urban_now") == "districts_now" and page_of(cfg, "base") is None
    assert scenario_conf(cfg, "alt_urban_now")["geo"] == "geo2" and scenario_conf(cfg, "nope") == {}
