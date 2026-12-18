"""T1.4 / T1.9 tests on a SYNTHETIC map: a 3 x 2 grid of square villages in two mandals, one village with no
polygon (a gap), one detached island village, a town split across two districts."""
import pandas as pd
import pytest

from delimitation.config import load_config
from delimitation.geo import in_polygons, polygons, representative_point
from delimitation.ingest_boundaries import build

RULES = dict(load_config().rule("boundary_rules"), orphan_mandal_attach={})


def square(x, y, s=1.0):
    return {"type": "Polygon", "coordinates": [[[x, y], [x + s, y], [x + s, y + s], [x, y + s], [x, y]]]}


def feat(geom, **props):
    return {"type": "Feature", "geometry": geom, "properties": props}


def layers():
    # villages: columns x=0,1 in mandal M1; x=2 in mandal M2. Village "V6" at (2,1) has NO polygon (gap).
    vill = [feat(square(0, 0), vilcode11="000001", sdtcode11="00001", vilname11="A"),
            feat(square(1, 0), vilcode11="000002", sdtcode11="00001", vilname11="B"),
            feat(square(2, 0), vilcode11="000003", sdtcode11="00002", vilname11="C"),
            feat(square(0, 1), vilcode11="000004", sdtcode11="00001", vilname11="D"),
            feat(square(1, 1), vilcode11="", sdtcode11="00001", vilname11="Eee"),     # no code: matched by name
            feat(square(9, 9), vilcode11="000007", sdtcode11="00002", vilname11="Island")]
    m1 = {"type": "Polygon", "coordinates": [[[0, 0], [2, 0], [2, 2], [0, 2], [0, 0]]]}
    m2 = {"type": "MultiPolygon", "coordinates": [[[[2, 0], [3, 0], [3, 2], [2, 2], [2, 0]]],
                                                   [[[9, 9], [10, 9], [10, 10], [9, 10], [9, 9]]]]}
    big = {"type": "Polygon", "coordinates": [[[-1, -1], [11, -1], [11, 11], [-1, 11], [-1, -1]]]}
    return {"villages": vill,
            "mandals": [feat(m1, sdtcode11="00001"), feat(m2, sdtcode11="00002")],
            "ac_2008": [feat(big, naaa="120", assem_name="ONE", type="GEN", district="X")],
            "pc_2008": [feat(big, p_no="1", parlament_="P")]}


def units():
    rows = [("00001_000001", "000001", "00001", "A", "Village", 1, "D1", 100),
            ("00001_000002", "000002", "00001", "B", "Village", 1, "D1", 200),
            ("00002_000003", "000003", "00002", "C", "Village", 1, "D1", 300),
            ("00001_000004", "000004", "00001", "D", "Village", 1, "D1", 400),
            ("00001_000005", "000005", "00001", "Eee", "Village", 1, "D1", 500),
            ("00002_000006", "000006", "00002", "F", "Village", 1, "D1", 600),     # no polygon -> remainder
            ("00002_000007", "000007", "00002", "Island", "Village", 1, "D1", 70)]
    df = pd.DataFrame(rows, columns=["unit_id", "census_code", "mandal_2011_code", "village_town_name", "unit_type",
                                     "district_code", "district_current", "total_population"])
    for c in ("sc_population", "st_population", "population_18plus_2011_est", "households"):
        df[c] = df["total_population"] // 10
    return df


def test_geometry_helpers():
    g = polygons(square(0, 0))
    assert in_polygons(0.5, 0.5, g) and not in_polygons(1.5, 0.5, g)
    x, y = representative_point(g)
    assert in_polygons(x, y, g)


def test_build_nodes_edges_and_remainder():
    t, checks = build(layers(), units(), RULES)
    n = t["graph_nodes"].set_index("node_id")
    assert n["total_population"].sum() == 2170 and checks["population_total"] == 2170
    assert n.at["R00002", "total_population"] == 600 and n.at["R00002", "kind"] == "REMAINDER"
    assert n.at["C000005", "total_population"] == 500                     # recovered by name
    assert t["census_unit_node"].set_index("unit_id").at["00001_000005", "method"] == "NAME_MATCH"
    e = {(a, b): k for a, b, k in t["graph_edges"].itertuples(index=False)}
    assert e[("C000001", "C000002")] == "SHARED" and e[("C000002", "C000003")] == "SHARED"
    assert ("C000001", "C000005") not in e                                 # diagonal only: not neighbours
    assert e[("C000003", "R00002")] == "OPEN"                              # C touches the gap above it
    assert e[("C000005", "R00002")] == "OPEN"                              # Eee touches the gap to its right
    assert checks["bridges"] and checks["bridges"][0]["population"] == 70  # the island got a bridge
    assert n["ac_2008_no"].dropna().eq(1).all()


def test_town_split_across_districts_becomes_two_touching_nodes():
    lay, u = layers(), units()
    u.loc[len(u)] = ["00001_000004", "000004", "00001", "D", "Village", 2, "D2", 0, 0, 0, 0, 0]
    u.loc[u.index[-1], "unit_id"] = "00009_000004"
    t, _ = build(lay, u, RULES)
    e = {(a, b): k for a, b, k in t["graph_edges"].itertuples(index=False)}
    assert e[("C000004_1", "C000004_2")] == "SPLIT"


def test_population_is_never_lost():
    u = units()
    u.loc[0, "census_code"] = "999999"                                     # a code with no polygon anywhere
    t, checks = build(layers(), u, RULES)
    assert t["graph_nodes"]["total_population"].sum() == u["total_population"].sum()


def test_build_without_bridging_reports_disconnected_district():
    with pytest.raises(AssertionError, match="disconnected"):
        build(layers(), units(), dict(RULES, bridge_components=False, link_detached_mandal_pieces=False))


def test_big_town_split_into_wards_as_city_cluster():
    u = units()
    u.loc[u.unit_id == "00001_000004", "unit_type"] = "Town"                # D (400 people) is a town with 3 wards
    wards = pd.DataFrame({"ward_id": ["00001_000004_0001", "00001_000004_0002", "00001_000004_0003"],
                          "parent_unit_id": ["00001_000004"] * 3, "mandal_2011_code": ["00001"] * 3,
                          "total_population": [100, 150, 150], "sc_population": [10, 15, 15],
                          "st_population": [10, 15, 15], "population_18plus_2011_est": [10, 15, 15],
                          "households": [10, 15, 15]})
    t, checks = build(layers(), u, RULES, wards, split_threshold=350)
    n = t["graph_nodes"].set_index("node_id")
    assert "C000004" not in n.index and n.loc[n.kind == "WARD", "total_population"].sum() == 400
    assert n["total_population"].sum() == u["total_population"].sum()
    e = t["graph_edges"]
    wards_ids = sorted(n.index[n.kind == "WARD"])
    city = e[e.kind == "CITY"]
    assert len(city) == 3                                                   # 3 wards, all touching
    ext = e[(e.kind == "CITY_EXT") & (e.node_a.isin(wards_ids) | e.node_b.isin(wards_ids))]
    assert {"C000001", "C000005"} <= set(ext.node_a) | set(ext.node_b)     # D's old neighbours touch every ward
    assert checks["nodes_above_threshold_after_split"] == 2                # Eee (500) + remainder (600): villages, reported
    assert t["census_unit_node"].set_index("unit_id").at["00001_000004", "method"] == "SPLIT_TO_WARDS"


def test_detached_mandal_pieces_are_linked_to_the_main_body():
    import pandas as pd

    from delimitation.ingest_boundaries import bridge_components
    nodes = pd.DataFrame({"node_id": ["a", "b", "c", "d"], "district_code": 1, "mandal_2011_code": ["M1", "M1", "M2", "M1"],
                          "total_population": [10, 10, 10, 1], "x": [0.0, 0.01, 0.02, 0.03], "y": 0.0})
    edges = pd.DataFrame({"node_a": ["a", "b", "c"], "node_b": ["b", "c", "d"], "kind": "SHARED"})  # d: M1, cut off by M2
    e2, rep = bridge_components(nodes, edges, by="mandal_2011_code", kind="MANDAL_LINK")
    assert len(rep) == 1 and rep[0]["from"] == "d" and rep[0]["to"] == "b"
    assert (e2["kind"] == "MANDAL_LINK").sum() == 1


# ---------------------------------------------------------------- geo2 corrections (boundary_corrections)
def test_recode_gives_a_polygon_its_true_code_and_the_town_its_own_node():
    """Sattenapalle pattern: polygon C (mandal 00002) carries A's code -> recode it to F (A keeps its own outline)."""
    L = layers()
    L["villages"][2]["properties"]["vilcode11"] = "000001"                 # C's outline wrongly coded as A
    u = units()
    t0, _ = build(L, u, RULES)
    n0 = t0["graph_nodes"].set_index("node_id")
    assert "C000003" not in n0.index                                       # C lost its outline ...
    t, checks = build(L, u, RULES, fixes={"recode": [{"code": "000001", "sdt": "00002", "to": "000003", "name": "Cee"}]})
    assert t["boundary_polygons"].set_index("poly_index").at[2, "name"] == "Cee"          # the outline's true name
    n = t["graph_nodes"].set_index("node_id")
    assert n.at["C000003", "total_population"] == 300 and n.at["C000001", "total_population"] == 100
    assert checks["corrections"] == [{"poly_index": 2, "name": "Cee", "fix": "recode 000001->000003"}]
    assert "fix" in t["boundary_polygons"].columns and "fix" not in t0["boundary_polygons"].columns
    assert n["total_population"].sum() == n0["total_population"].sum()     # nobody lost or counted twice


def test_uncode_sends_a_far_away_code_back_to_its_own_mandal():
    L = layers()
    L["villages"][5]["properties"]["sdtcode11"] = "00001"     # outline filed under another mandal (far away)
    t0, _ = build(L, units(), RULES)
    assert t0["census_unit_node"].set_index("unit_id").at["00002_000007", "method"] == "POLYGON"
    t, _ = build(L, units(), RULES, fixes={"uncode": [{"code": "000007", "sdt": "00001"}]})
    un = t["census_unit_node"].set_index("unit_id")
    assert un.at["00002_000007", "method"] == "REMAINDER" and un.at["00002_000007", "node_id"] == "R00002"
    assert t["graph_nodes"]["total_population"].sum() == 2170


def test_a_correction_naming_a_polygon_that_does_not_exist_is_an_error():
    with pytest.raises(ValueError, match="not in the source"):
        build(layers(), units(), RULES, fixes={"uncode": [{"code": "999999", "sdt": "00001"}]})


def test_town_name_match_and_ac_override_and_name_fix():
    L = layers()
    L["villages"][4]["properties"].update(vilcode11="", vilname11="MANDAPETA")     # town outline without a code
    u = units()
    u.loc[u.unit_id == "00001_000005", ["village_town_name", "unit_type"]] = ["Mandapeta (M + OG)", "Town"]
    t0, _ = build(L, u, RULES)
    assert t0["census_unit_node"].set_index("unit_id").at["00001_000005", "method"] == "REMAINDER"
    t, _ = build(L, u, RULES, fixes={"name_match_towns": True, "ac_override": {"C000002": 7},
                                       "ac_name_fix": {1: "RIGHT NAME"}})
    assert t["census_unit_node"].set_index("unit_id").at["00001_000005", "method"] == "NAME_MATCH"
    n = t["graph_nodes"].set_index("node_id")
    assert n.at["C000002", "ac_2008_no"] == 7 and n.at["C000001", "ac_2008_no"] == 1
    assert t["ac_2008"].set_index("ac_2008_no").at[1, "ac_name"] == "RIGHT NAME"
    with pytest.raises(ValueError, match="does not exist"):
        build(L, u, RULES, fixes={"ac_override": {"C999999": 3}})


def test_geo2_config_names_every_correction_with_a_reason():
    c = load_config().rule("boundary_corrections")["geo2"]
    rows = c["recode"] + c["uncode"]
    assert rows and all(r.get("why") and r.get("sdt") and r.get("code") for r in rows)
    assert {"code": "802975", "sdt": "05058", "to": "802977"}.items() <= c["recode"][0].items()
