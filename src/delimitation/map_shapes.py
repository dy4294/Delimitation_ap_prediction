"""Map shapes for the dashboard's Map page (batch, run once after --ingest-boundaries).

Reads the boundary files kept in data/bronze/boundaries/ap and writes simplified outlines (Douglas-Peucker,
tolerances in config `model.map_shapes`) to silver:
  map_villages  one row per village polygon part: poly_index, node_id, district_code, mandal_2011_code, name, ring
  map_mandals   one row per 2011 mandal polygon part: mandal_2011_code, mandal_name, district_lgd, ring
  map_acs_2008  one row per 2008 assembly constituency polygon part: ac_2008_no, ac_name, reserved, ring
  map_node_borders  every border shared by two graph nodes (node_a, node_b, path): the mandals stage keeps those
                between different predicted seats as seat outlines
  ac_2008_city  2008 constituencies made only of city ward blocks (no village of their own, e.g. Guntur East /
                West): the city whose wards they are part of (nearest split city to the constituency's outline centre)
`ring` is the outer ring as a JSON list of [lon, lat] (holes dropped: display only). The dashboard draws these and
never computes geometry. Boundaries: Survey of India (via datta07/INDIAN-SHAPEFILES), attribution required.
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from .config import DEFAULT_PATH as DEFAULT_CONFIG, load_config
from .geo import polygons, ring_area, simplify
from .store import DEFAULT_DATA_DIR

AC_OFFSET = 119            # united-AP numbering in the 2008 layer (naaa 120-294)


def ring_json(ring, tol: float, nd: int) -> str:
    return json.dumps([[round(x, nd), round(y, nd)] for x, y in simplify(ring, tol)], separators=(",", ":"))


def village_rows(features: list[dict], poly_node: pd.DataFrame, tol: float, nd: int) -> pd.DataFrame:
    rows = []
    pn = poly_node.set_index("poly_index")
    for i, f in enumerate(features):
        if i not in pn.index:
            continue
        r = pn.loc[i]
        for part, poly in enumerate(polygons(f.get("geometry"))):
            rows.append({"poly_index": i, "part": part, "node_id": r["node_id"], "district_code": r["district_code"],
                         "mandal_2011_code": r["mandal_2011_code"], "name": r["name"],
                         "ring": ring_json(poly[0], tol, nd)})
    return pd.DataFrame(rows)


def mandal_rows(features: list[dict], tol: float, nd: int) -> pd.DataFrame:
    rows = []
    for f in features:
        p = f.get("properties") or {}
        for part, poly in enumerate(polygons(f.get("geometry"))):
            rows.append({"mandal_2011_code": str(p.get("sdtcode11") or "").zfill(5), "mandal_name": p.get("sdtname"),
                         "district_lgd": p.get("Dist_LGD"), "part": part, "ring": ring_json(poly[0], tol, nd)})
    return pd.DataFrame(rows)


def ac_rows(features: list[dict], tol: float, nd: int) -> pd.DataFrame:
    rows = []
    for f in features:
        p = f.get("properties") or {}
        no = int(p["naaa"]) - AC_OFFSET
        for part, poly in enumerate(polygons(f.get("geometry"))):
            rows.append({"ac_2008_no": no, "ac_name": str(p.get("assem_name") or "").title(), "reserved": p.get("type"),
                         "part": part, "ring": ring_json(poly[0], tol, nd)})
    return pd.DataFrame(rows)


def centroid(ring) -> tuple[float, float]:
    a = ring_area(ring)
    if not a:
        return (sum(p[0] for p in ring) / len(ring), sum(p[1] for p in ring) / len(ring))
    cx = sum((x1 + x2) * (x1 * y2 - x2 * y1) for (x1, y1), (x2, y2) in zip(ring, ring[1:])) / (6 * a)
    cy = sum((y1 + y2) * (x1 * y2 - x2 * y1) for (x1, y1), (x2, y2) in zip(ring, ring[1:])) / (6 * a)
    return (cx, cy)


def city_acs(features: list[dict], nodes: pd.DataFrame, city_points: pd.DataFrame) -> pd.DataFrame:
    """2008 constituencies with no non-ward block -> nearest split city (city_points: city, x, y)."""
    import math
    have = set(nodes.loc[nodes["ac_2008_no"].notna(), "ac_2008_no"].astype(int))
    rows = []
    for f in features:
        p = f.get("properties") or {}
        no = int(p["naaa"]) - AC_OFFSET
        if no in have or city_points.empty:
            continue
        polys = polygons(f.get("geometry"))
        outer = max((poly[0] for poly in polys), key=lambda r: abs(ring_area(r)))
        cx, cy = centroid(outer)
        d = city_points.assign(km=[math.hypot((x - cx) * 111 * math.cos(math.radians(cy)), (y - cy) * 111)
                                    for x, y in zip(city_points["x"], city_points["y"])]).sort_values("km").iloc[0]
        rows.append({"ac_2008_no": no, "ac_name": str(p.get("assem_name") or "").title(), "city": d["city"],
                     "km_to_city_point": round(float(d["km"]), 1)})
    return pd.DataFrame(rows, columns=["ac_2008_no", "ac_name", "city", "km_to_city_point"])


def build_map_shapes(data_dir: Path = DEFAULT_DATA_DIR, config_path: Path = DEFAULT_CONFIG,
                     geo: str | None = None) -> dict:
    """geo: a corrected geography version: reads its boundary tables and writes the shapes to data/silver/<geo>/."""
    from .geoversion import SilverDir, corrections
    cfg = load_config(config_path)
    ac_fix = {int(k): v for k, v in (corrections(cfg, geo).get("ac_name_fix") or {}).items()}
    files = cfg.rule("boundary_source")["files"]
    ms = cfg.model.get("map_shapes", {})
    tol_v, tol_a, nd = float(ms.get("village_tolerance_deg", 0.0003)), float(ms.get("area_tolerance_deg", 0.0008)), \
        int(ms.get("decimals", 5))
    bronze, silver = data_dir / "bronze" / "boundaries" / "ap", SilverDir(data_dir / "silver", geo)
    need = [bronze / files["villages"], bronze / files["mandals"], bronze / files["ac_2008"],
            silver / "boundary_polygons.parquet", silver / "graph_nodes.parquet"]
    missing = [str(p) for p in need if not p.exists()]
    if missing:
        raise FileNotFoundError(f"Missing {missing}: run --ingest-boundaries first")

    def layer(name):
        with open(bronze / files[name], encoding="utf-8") as fh:
            return json.load(fh)["features"]

    bp = pd.read_parquet(silver / "boundary_polygons.parquet", columns=["poly_index", "node_id", "name",
                                                                        "mandal_2011_code"])
    nodes = pd.read_parquet(silver / "graph_nodes.parquet", columns=["node_id", "district_code"])
    bp = bp.dropna(subset=["node_id"]).merge(nodes, on="node_id", how="left")
    v = village_rows(layer("villages"), bp, tol_v, nd)
    m = mandal_rows(layer("mandals"), tol_a, nd)
    a = ac_rows(layer("ac_2008"), tol_a, nd)
    if ac_fix and "ac_name" in a.columns:
        a["ac_name"] = [str(ac_fix[int(n)]).title() if int(n) in ac_fix else x for n, x in zip(a["ac_2008_no"], a["ac_name"])]
    city_pts = pd.DataFrame(columns=["city", "x", "y"])
    wpath, upath = silver / "census_ward_node.parquet", silver / "census2011_village_pca.parquet"
    if wpath.exists() and upath.exists():
        wn = pd.read_parquet(wpath, columns=["node_id", "parent_unit_id"])
        towns = pd.read_parquet(upath, columns=["unit_id", "village_town_name"]).set_index("unit_id")
        allnodes = pd.read_parquet(silver / "graph_nodes.parquet", columns=["node_id", "x", "y", "ac_2008_no"])
        w = wn.merge(allnodes[["node_id", "x", "y"]], on="node_id")
        w["city"] = w["parent_unit_id"].map(towns["village_town_name"])
        city_pts = w.groupby("city", as_index=False)[["x", "y"]].mean()
    else:
        allnodes = pd.read_parquet(silver / "graph_nodes.parquet", columns=["node_id", "ac_2008_no"])
    city_acs(layer("ac_2008"), allnodes, city_pts).to_parquet(silver.out("ac_2008_city.parquet"), index=False)
    bpn = bp[["poly_index", "node_id"]]
    node_borders(layer("villages"), bpn, tol_v, nd).to_parquet(silver.out("map_node_borders.parquet"), index=False)
    v.to_parquet(silver.out("map_villages.parquet"), index=False)
    m.to_parquet(silver.out("map_mandals.parquet"), index=False)
    a.to_parquet(silver.out("map_acs_2008.parquet"), index=False)
    return {"village_parts": len(v), "mandal_parts": len(m), "ac_parts": len(a),
            "points": int(sum(s.count("],[") + 1 for s in v["ring"]))}


# ---------------------------------------------------------------------- shared borders (for seat outlines)
def _chain(segs: list[tuple]) -> list[list]:
    """Join unordered segments ((x1,y1),(x2,y2)) into polylines."""
    from collections import defaultdict
    adj = defaultdict(list)
    for i, (a, b) in enumerate(segs):
        adj[a].append((i, b))
        adj[b].append((i, a))
    used, lines = set(), []
    starts = [p for p, nb in adj.items() if len(nb) != 2] + list(adj)
    for s in starts:
        for i, nxt in adj[s]:
            if i in used:
                continue
            line, cur = [s], s
            while True:
                step = next(((j, q) for j, q in adj[cur] if j not in used), None)
                if step is None:
                    break
                used.add(step[0])
                cur = step[1]
                line.append(cur)
                if len(adj[cur]) != 2:
                    break
            if len(line) > 1:
                lines.append(line)
    return lines


def node_borders(features: list[dict], poly_node: pd.DataFrame, tol: float, nd: int, coord_nd: int = 6) -> pd.DataFrame:
    """Every border shared by two different graph nodes, as simplified polylines: node_a, node_b, path (JSON).
    Edges with only one owner (state boundary, coast, holes where a place has no outline) get node_b = ''."""
    from collections import defaultdict
    owner = dict(zip(poly_node["poly_index"], poly_node["node_id"]))
    edge_nodes: dict = {}
    for i, f in enumerate(features):
        n = owner.get(i)
        if n is None:
            continue
        for poly in polygons(f.get("geometry")):
            for ring in poly:
                pts = [(round(p[0], coord_nd), round(p[1], coord_nd)) for p in ring]
                for a, b in zip(pts, pts[1:]):
                    if a == b:
                        continue
                    k = (a, b) if a < b else (b, a)
                    s = edge_nodes.get(k)
                    if s is None:
                        edge_nodes[k] = n
                    elif s != n and not isinstance(s, tuple):
                        edge_nodes[k] = (s, n) if s < n else (n, s)
    pairs = defaultdict(list)
    for k, v in edge_nodes.items():                 # shared edge -> (a, b); edge with one owner -> (a, '') = outside
        pairs[v if isinstance(v, tuple) else (v, "")].append(k)
    rows = []
    for (a, b), segs in pairs.items():
        for line in _chain(segs):
            path = [[round(x, nd), round(y, nd)] for x, y in simplify(line, tol)]
            rows.append({"node_a": a, "node_b": b, "path": json.dumps(path, separators=(",", ":"))})
    return pd.DataFrame(rows, columns=["node_a", "node_b", "path"])
