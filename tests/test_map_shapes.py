"""Map page batch: outline simplification, village/mandal/constituency rows, city-only constituencies."""
import json

import pandas as pd

from delimitation.geo import simplify
from delimitation.map_shapes import ac_rows, city_acs, mandal_rows, village_rows


def square(x0, y0, s=1.0, n=40):
    """Closed square ring with n extra collinear points per side."""
    pts = []
    for (ax, ay), (bx, by) in (((0, 0), (1, 0)), ((1, 0), (1, 1)), ((1, 1), (0, 1)), ((0, 1), (0, 0))):
        pts += [[x0 + s * (ax + (bx - ax) * i / n), y0 + s * (ay + (by - ay) * i / n)] for i in range(n)]
    return pts + [pts[0]]


def feat(props, ring):
    return {"type": "Feature", "properties": props, "geometry": {"type": "Polygon", "coordinates": [ring]}}


def test_simplify_drops_collinear_points_keeps_corners():
    r = square(0, 0)
    s = simplify(r, 1e-6)
    assert len(s) == 5 and s[0] == s[-1]
    assert {tuple(p) for p in s} == {(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)}


def test_rows_and_city_only_constituencies():
    villages = [feat({}, square(0, 0)), feat({}, square(1, 0))]
    pn = pd.DataFrame({"poly_index": [0, 1], "node_id": ["C1", "C2"], "district_code": 7,
                       "mandal_2011_code": ["00001", "00002"], "name": ["A", "B"]})
    v = village_rows(villages, pn, 1e-6, 5)
    assert v["node_id"].tolist() == ["C1", "C2"] and len(json.loads(v["ring"].iloc[0])) == 5
    m = mandal_rows([feat({"sdtcode11": "1", "sdtname": "Rampur", "Dist_LGD": 7}, square(0, 0))], 1e-6, 5)
    assert m["mandal_2011_code"].tolist() == ["00001"]
    acs = [feat({"naaa": "120", "assem_name": "VILLAGE AC", "type": "GEN"}, square(0, 0)),
           feat({"naaa": "121", "assem_name": "CITY EAST", "type": "GEN"}, square(5, 5, 0.1))]
    a = ac_rows(acs, 1e-6, 5)
    assert a["ac_2008_no"].tolist() == [1, 2] and a["ac_name"].tolist() == ["Village Ac", "City East"]
    nodes = pd.DataFrame({"node_id": ["C1", "W1"], "ac_2008_no": [1, None]})
    cities = pd.DataFrame({"city": ["Far Town", "Near City"], "x": [0.5, 5.06], "y": [0.5, 5.04]})
    c = city_acs(acs, nodes, cities)
    assert c[["ac_2008_no", "city"]].values.tolist() == [[2, "Near City"]]   # AC 1 has its own villages


def test_node_borders_shared_and_outside_edges():
    from delimitation.map_shapes import node_borders
    # two unit squares side by side share the edge x=1; a third square touches nobody
    sq = lambda x0, y0: [[x0, y0], [x0 + 1, y0], [x0 + 1, y0 + 1], [x0, y0 + 1], [x0, y0]]  # noqa: E731
    feats = [feat({}, sq(0, 0)), feat({}, sq(1, 0)), feat({}, sq(5, 5))]
    pn = pd.DataFrame({"poly_index": [0, 1, 2], "node_id": ["A", "B", "C"]})
    b = node_borders(feats, pn, 1e-9, 5)
    shared = b[b["node_b"] != ""]
    assert shared[["node_a", "node_b"]].values.tolist() == [["A", "B"]]
    assert sorted(map(tuple, json.loads(shared["path"].iloc[0]))) == [(1.0, 0.0), (1.0, 1.0)]
    assert set(b.loc[b["node_b"] == "", "node_a"]) == {"A", "B", "C"}        # outside edges of every node
