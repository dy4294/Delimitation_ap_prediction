"""Tasks T1.4 + T1.5 + T1.9: village / town / mandal / 2008 AC + PC boundaries -> building blocks and adjacency graph.

Source (config boundary_source; files kept unchanged in data/bronze/boundaries/<folder>/):
  GeoJSON layers for Andhra Pradesh - villages (incl. towns) with Census 2011 + LGD codes, 2011 mandals,
  28 current districts, 2008 assembly (175) and parliamentary (25) constituencies.
Needs silver census2011_village_pca (T1.1: `delim --ingest-census-village`).

Silver outputs
  boundary_polygons    one row per source village/town polygon: codes, name, node it belongs to, point inside
  census_unit_node     one row per census unit (census2011_village_pca.unit_id) -> graph node, and how
  census_ward_node     town wards that became their own nodes (big towns, rule split_nodes_above_seat_share)
  graph_nodes          the building blocks for drawing seats: population (+ SC/ST, 18+ est.), district, 2008 AC/PC
  graph_edges          node pairs that share a border (kind SHARED / OPEN / MANDAL / SPLIT / BRIDGE / CITY / CITY_EXT / MANDAL_LINK)
  ac_2008, pc_2008     2008 constituency attributes (numbers, names, reservation)
  _manifests/ingest_boundaries.json   coverage and connectivity checks

Plain-language rules (values in config boundary_rules, ASSUMED):
- A census village or town with its own polygon (matched by 2011 census code, or by name inside its mandal when
  the polygon has no code) is one node. Duplicate polygons with the same code are one node. A town that spans
  two current districts becomes one node per district (they touch each other).
- Census villages / town parts with NO polygon are pooled per 2011 mandal into one REMAINDER node, together with
  that mandal's unnamed / forest polygons. It touches the villages around the gaps (found by probing just outside
  each open border) and the remainders of neighbouring mandals.
- Unnamed polygons in mandals with nothing missing stay as EMPTY nodes (population 0) so forests do not cut a district.
- Every district graph must be connected for the map simulator: detached pieces (islands, enclaves) are linked to
  the nearest node of the district's main piece by a BRIDGE edge, and reported.
- Nodes bigger than half an average seat are split into their towns' 2011 census wards (T1.1 census2011_ward_pca).
  There are no 2011 ward polygons, so the wards of a city all touch each other and the city's outside neighbours
  (edges CITY / CITY_EXT): seats inside a city are population-correct but not guaranteed compact.
No geometry library is needed: neighbouring polygons share exact border points, so shared edges give adjacency.
"""
from __future__ import annotations

import collections
import itertools
import re
import json
import math
import shutil
from datetime import datetime, timezone
from pathlib import Path

import networkx as nx
import pandas as pd

from .allocation import new_seats
from .config import DEFAULT_PATH as DEFAULT_CONFIG, load_config
from .geo import bbox_of, in_polygons, polygons, probe_points, representative_point, ring_edges
from .ingest_reference import name_key
from .store import DEFAULT_DATA_DIR, ensure_layout, file_sha256

UNIT_COLS = ["unit_id", "census_code", "mandal_2011_code", "village_town_name", "unit_type", "district_code",
             "district_current", "total_population", "sc_population", "st_population", "population_18plus_2011_est",
             "households"]


# ---------------------------------------------------------------- read
def read_layer(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)["features"]


def village_polygons(features: list[dict], fixes: dict | None = None) -> list[dict]:
    """fixes (config boundary_corrections, one geography version): `recode` gives a polygon (found by its source
    code + source mandal) another census code; `uncode` clears a wrong code so the polygon is matched by name in
    its own mandal, or pooled. Each change is recorded in the polygon's `fix` field."""
    fixes = fixes or {}
    recode = {(str(r["code"]), str(r["sdt"])): str(r["to"]) for r in fixes.get("recode", [])}
    rename = {(str(r["code"]), str(r["sdt"])): str(r["name"]) for r in fixes.get("recode", []) if r.get("name")}
    uncode = {(str(r["code"]), str(r["sdt"])) for r in fixes.get("uncode", [])}
    out = []
    for i, f in enumerate(features):
        p = f.get("properties") or {}
        polys = polygons(f.get("geometry"))
        if not polys:
            continue
        name = (p.get("vilname11") or "").strip() or (p.get("vilnam_soi") or "").strip()
        code, sdt, fix = str(p.get("vilcode11") or "").strip(), str(p.get("sdtcode11") or "").strip(), None
        if (code, sdt) in recode:
            name = rename.get((code, sdt), name)          # the outline's true name, too (map tooltips)
            code, fix = recode[(code, sdt)], f"recode {code}->{recode[(code, sdt)]}"
        elif (code, sdt) in uncode:
            code, fix = "", f"uncode {code}"
        out.append({"i": i, "code": code, "sdt": sdt, "name": name, "key": name_key(name), "vil_lgd": p.get("vil_lgd"),
                    "gp_code": p.get("gp_code"), "polys": polys, "fix": fix})
    missing = (set(recode) | uncode) - {(str((f.get("properties") or {}).get("vilcode11") or "").strip(),
                                         str((f.get("properties") or {}).get("sdtcode11") or "").strip())
                                        for f in features}
    if missing:
        raise ValueError(f"boundary_corrections name polygons that are not in the source: {sorted(missing)}")
    return out


def town_key(name: str) -> str:
    """Town name without its census status: 'Mandapeta (M + OG)' -> key of 'Mandapeta'."""
    return name_key(re.sub(r"\s*\(.*$", "", str(name)))


class PolygonIndex:
    """Named polygons with bounding boxes, for point-in-polygon lookups."""

    def __init__(self, items: dict):
        self.polys = items
        self.box = {k: bbox_of(v) for k, v in items.items()}

    def find(self, x: float, y: float, keys=None):
        for k in (keys if keys is not None else self.polys):
            b = self.box[k]
            if b[0] <= x <= b[2] and b[1] <= y <= b[3] and in_polygons(x, y, self.polys[k]):
                return k
        return None


# ---------------------------------------------------------------- nodes
def assign_nodes(P: list[dict], units: pd.DataFrame, mandals: PolygonIndex, rules: dict):
    """Returns (nodes_of_poly: poly i -> [node ids], unit_node: DataFrame, poly_table rows)."""
    units = units.copy()
    code_set = set(units["census_code"])
    # node id per census code; towns spanning two current districts get one node per district
    span = units.groupby("census_code")["district_code"].nunique()
    def code_nodes(code):
        if span.get(code, 1) > 1:
            return [f"C{code}_{d}" for d in sorted(units.loc[units.census_code == code, "district_code"].unique())]
        return [f"C{code}"]

    coded = {q["code"] for q in P if q["code"] in code_set}
    missing = units[~units["census_code"].isin(coded)].copy()
    by_key = collections.defaultdict(list)
    for r in missing[missing.unit_type == "Village"].itertuples():
        by_key[(r.mandal_2011_code, name_key(r.village_town_name))].append(r.census_code)
    if rules.get("name_match_towns", False):        # a town polygon without a code, matched by its bare name
        for r in missing[missing.unit_type == "Town"].itertuples():
            by_key[(r.mandal_2011_code, town_key(r.village_town_name))].append(r.census_code)
    nodes_of_poly, method = {}, {}
    for q in P:
        if q["code"] in code_set:
            nodes_of_poly[q["i"]] = code_nodes(q["code"])
        else:
            key = q["key"] or (town_key(q["name"]) if q["name"] else "")
            hits = by_key.get((q["sdt"], key), []) if key else []
            if not hits and rules.get("name_match_towns", False) and q["name"]:
                hits = by_key.get((q["sdt"], town_key(q["name"])), [])
            if len(hits) == 1 and hits[0] not in method:
                nodes_of_poly[q["i"]] = code_nodes(hits[0])
                method[hits[0]] = "NAME_MATCH"
    covered = coded | set(method)

    attach = {str(k): str(v) for k, v in rules.get("orphan_mandal_attach", {}).items()}
    units["home_mandal"] = units["mandal_2011_code"].map(lambda m: attach.get(m, m))
    rem_mandals = set(units.loc[~units.census_code.isin(covered), "home_mandal"])

    poly_rows = []
    for q in P:
        x, y = representative_point(q["polys"])
        m = mandals.find(x, y, [q["sdt"]] if q["sdt"] in mandals.polys else None) or mandals.find(x, y)
        if q["i"] not in nodes_of_poly:
            nodes_of_poly[q["i"]] = [f"R{m}"] if m in rem_mandals else [f"E{q['i']}"]
        poly_rows.append({"poly_index": q["i"], "census_code": q["code"], "mandal_2011_code": q["sdt"], "name": q["name"],
                          "lgd_village_code": q["vil_lgd"], "gp_code": q["gp_code"], "point_mandal": m,
                          "node_id": ";".join(nodes_of_poly[q["i"]]), "x": x, "y": y,
                          **({"fix": q.get("fix")} if rules.get("_versioned") else {})})

    def unit_node(r):
        if r.census_code in covered:
            ns = code_nodes(r.census_code)
            n = ns[0] if len(ns) == 1 else f"C{r.census_code}_{r.district_code}"
            return n, method.get(r.census_code, "POLYGON")
        return f"R{r.home_mandal}", "REMAINDER"
    un = [(r.unit_id,) + unit_node(r) for r in units.itertuples()]
    unit_node_df = pd.DataFrame(un, columns=["unit_id", "node_id", "method"])
    return nodes_of_poly, unit_node_df, pd.DataFrame(poly_rows), rem_mandals


# ---------------------------------------------------------------- edges
def edge_owners(P: list[dict], nd: int) -> dict:
    owner = collections.defaultdict(list)
    for q in P:
        for poly in q["polys"]:
            for ring in poly:
                for a, b in ring_edges(ring, nd):
                    owner[(a, b) if a < b else (b, a)].append(q["i"])
    return owner


def build_edges(P, nodes_of_poly, mandals: PolygonIndex, mandal_features, rem_mandals, rules) -> pd.DataFrame:
    nd, eps = int(rules["coordinate_decimals"]), float(rules["probe_offset_deg"])
    E = {}
    def add(a, b, kind):
        if a != b:
            k = (a, b) if a < b else (b, a)
            E.setdefault(k, kind)
    for ns in nodes_of_poly.values():                       # town split by district: parts touch
        for a, b in itertools.combinations(ns, 2):
            add(a, b, "SPLIT")
    polys_of = {q["i"]: q["polys"] for q in P}
    rem_keys = [m for m in rem_mandals if m in mandals.polys]
    for (a, b), owners in edge_owners(P, nd).items():
        if len(owners) > 1:
            for i, j in itertools.combinations(owners, 2):
                for x in nodes_of_poly[i]:
                    for y in nodes_of_poly[j]:
                        add(x, y, "SHARED")
        elif rem_keys:                                      # open border: which gap does it face?
            i = owners[0]
            p1, p2 = probe_points(a, b, eps)
            out = p2 if in_polygons(p1[0], p1[1], polys_of[i]) else p1
            m = mandals.find(out[0], out[1], rem_keys)
            if m:
                for x in nodes_of_poly[i]:
                    add(x, f"R{m}", "OPEN")
    mo = collections.defaultdict(set)                       # remainder <-> remainder of neighbouring mandal
    for f in mandal_features:
        k = str(f["properties"].get("sdtcode11"))
        for poly in polygons(f["geometry"]):
            for ring in poly:
                for a, b in ring_edges(ring, nd):
                    mo[(a, b) if a < b else (b, a)].add(k)
    for o in mo.values():
        if len(o) == 2:
            a, b = sorted(o)
            if a in rem_mandals and b in rem_mandals:
                add(f"R{a}", f"R{b}", "MANDAL")
    return pd.DataFrame([(a, b, k) for (a, b), k in E.items()], columns=["node_a", "node_b", "kind"])


def km(p, q) -> float:
    dx = (p[0] - q[0]) * 111.32 * math.cos(math.radians((p[1] + q[1]) / 2))
    return math.hypot(dx, (p[1] - q[1]) * 110.57)


def bridge_components(nodes: pd.DataFrame, edges: pd.DataFrame, by: str = "district_code",
                      kind: str = "BRIDGE") -> tuple[pd.DataFrame, list[dict]]:
    """Link every detached piece of a group (district; or mandal with by='mandal_2011_code', kind='MANDAL_LINK')
    to the nearest node of the group's largest piece."""
    G = nx.Graph()
    G.add_nodes_from(nodes["node_id"])
    G.add_edges_from(zip(edges["node_a"], edges["node_b"]))
    xy = dict(zip(nodes["node_id"], zip(nodes["x"], nodes["y"])))
    pop = dict(zip(nodes["node_id"], nodes["total_population"]))
    new, report = [], []
    for d, g in nodes.groupby(by):
        comps = sorted(nx.connected_components(G.subgraph(g["node_id"])),
                       key=lambda c: (-sum(pop[n] for n in c), -len(c), min(c)))
        main = comps[0]
        for c in comps[1:]:
            a, b, dist = min(((u, v, km(xy[u], xy[v])) for u in c for v in main
                              if pd.notna(xy[u][0]) and pd.notna(xy[v][0])),
                             key=lambda t: t[2], default=(min(c), min(main), float("nan")))
            new.append((min(a, b), max(a, b), kind))
            report.append({by: d if by == "mandal_2011_code" else int(d), "nodes": len(c),
                           "population": int(sum(pop[n] for n in c)), "from": a, "to": b, "km": round(dist, 2)})
            main = main | c
    if new:
        edges = pd.concat([edges, pd.DataFrame(new, columns=["node_a", "node_b", "kind"])], ignore_index=True)
    return edges, report


# ---------------------------------------------------------------- big towns -> wards
SUMS = ["total_population", "sc_population", "st_population", "population_18plus_2011_est", "households"]


def split_big_nodes(nodes, edges, unit_node, units, wards, threshold: float):
    """Replace town units inside nodes larger than `threshold` people by their 2011 census wards.

    No 2011 ward polygons exist, so (ward_adjacency = city_cluster) all pieces of a split node touch each other
    (CITY) and every outside neighbour of the node (CITY_EXT). Returns nodes, edges, unit_node, ward_node, report.
    """
    u = units.merge(unit_node, on="unit_id")
    has_wards = set(wards["parent_unit_id"])
    nodes, edges, unit_node = nodes.copy(), edges.copy(), unit_node.copy()
    new_nodes, new_edges, ward_rows, report, drop = [], [], [], [], set()
    for _, n in nodes[nodes["total_population"] > threshold].iterrows():
        nid = n["node_id"]
        split = u[(u.node_id == nid) & (u.unit_type == "Town") & u.unit_id.isin(has_wards)]
        if split.empty:
            report.append({"node_id": nid, "population": int(n["total_population"]), "split": False,
                           "why": "no wards (not a town)"})
            continue
        w = wards[wards.parent_unit_id.isin(split.unit_id)]
        pieces = []
        for r in w.itertuples():
            wid = f"W{r.ward_id}"
            pieces.append(wid)
            new_nodes.append({"node_id": wid, "kind": "WARD", "district_code": n["district_code"],
                              "district_current": n["district_current"], "mandal_2011_code": r.mandal_2011_code,
                              "x": n["x"], "y": n["y"], "census_units": 0, "ac_2008_source_no": None,
                              "ac_2008_no": pd.NA, "pc_2008_source_no": n.get("pc_2008_source_no"),
                              **{c: int(getattr(r, c)) for c in SUMS}})
            ward_rows.append({"ward_id": r.ward_id, "parent_unit_id": r.parent_unit_id, "node_id": wid})
        rest = int(n["total_population"]) - int(split["total_population"].sum())
        idx = nodes.index[nodes.node_id == nid][0]
        if (u.node_id == nid).sum() > len(split) or n["kind"] == "REMAINDER":
            for c in SUMS:
                nodes.at[idx, c] = int(n[c]) - int(split[c].sum())
            nodes.at[idx, "census_units"] = int(n["census_units"]) - len(split)
            pieces.append(nid)
        else:
            drop.add(nid)
        outside = set(edges.loc[edges.node_a == nid, "node_b"]) | set(edges.loc[edges.node_b == nid, "node_a"])
        for a, b in itertools.combinations(sorted(pieces), 2):
            new_edges.append((a, b, "CITY"))
        for p_ in pieces:
            for o in outside:
                if o != p_:
                    new_edges.append((min(p_, o), max(p_, o), "CITY_EXT"))
        unit_node.loc[unit_node.unit_id.isin(split.unit_id), "method"] = "SPLIT_TO_WARDS"
        report.append({"node_id": nid, "population": int(n["total_population"]), "split": True, "wards": len(w),
                       "remaining_population": rest,
                       "largest_ward": int(w["total_population"].max()) if len(w) else 0})
    edges = edges[~edges.node_a.isin(drop) & ~edges.node_b.isin(drop)]
    edges = pd.concat([edges, pd.DataFrame(new_edges, columns=["node_a", "node_b", "kind"])], ignore_index=True)
    edges = edges.drop_duplicates(["node_a", "node_b"]).reset_index(drop=True)
    nodes = pd.concat([nodes[~nodes.node_id.isin(drop)], pd.DataFrame(new_nodes)], ignore_index=True)
    return nodes, edges, unit_node, pd.DataFrame(ward_rows, columns=["ward_id", "parent_unit_id", "node_id"]), report


# ---------------------------------------------------------------- build
def build(layers: dict, units: pd.DataFrame, rules: dict, wards: pd.DataFrame | None = None,
          split_threshold: float | None = None, fixes: dict | None = None) -> tuple[dict, dict]:
    """layers: name -> list of GeoJSON features (villages, mandals, ac_2008, pc_2008). fixes: one geography
    version's boundary_corrections (None = the source as it is)."""
    fixes = fixes or {}
    rules = {**rules, **{k: fixes[k] for k in ("name_match_towns", "ac_override", "ac_name_fix") if k in fixes},
             **({"_versioned": True} if fixes else {})}
    P = village_polygons(layers["villages"], fixes)
    mandals = PolygonIndex({str(f["properties"]["sdtcode11"]): polygons(f["geometry"]) for f in layers["mandals"]})
    nodes_of_poly, unit_node, poly_table, rem_mandals = assign_nodes(P, units, mandals, rules)
    edges = build_edges(P, nodes_of_poly, mandals, layers["mandals"], rem_mandals, rules)

    u = units.merge(unit_node, on="unit_id")
    agg = u.groupby("node_id").agg(
        total_population=("total_population", "sum"), sc_population=("sc_population", "sum"),
        st_population=("st_population", "sum"), population_18plus_2011_est=("population_18plus_2011_est", "sum"),
        households=("households", "sum"), census_units=("unit_id", "size"),
        district_code=("district_code", lambda s: s.mode().iat[0]),
        mandal_2011_code=("mandal_2011_code", lambda s: s.mode().iat[0]))
    all_nodes = set(itertools.chain.from_iterable(nodes_of_poly.values())) | set(agg.index)
    nodes = agg.reindex(sorted(all_nodes)).reset_index().rename(columns={"index": "node_id"})
    for c in ["total_population", "sc_population", "st_population", "population_18plus_2011_est", "households",
              "census_units"]:
        nodes[c] = nodes[c].fillna(0).astype(int)
    nodes["kind"] = nodes["node_id"].str[0].map({"C": "UNIT", "R": "REMAINDER", "E": "EMPTY"})
    # points and mandal for nodes without census units
    pt = poly_table.assign(nid=poly_table["node_id"].str.split(";")).explode("nid")
    first = pt.groupby("nid").first()
    nodes["x"] = nodes["node_id"].map(first["x"])
    nodes["y"] = nodes["node_id"].map(first["y"])
    nodes["mandal_2011_code"] = nodes["mandal_2011_code"].fillna(nodes["node_id"].map(first["point_mandal"]))
    for i, r in nodes[nodes.x.isna()].iterrows():            # remainder with no polygon at all: mandal point
        m = r["node_id"][1:]
        if m in mandals.polys:
            nodes.at[i, "x"], nodes.at[i, "y"] = representative_point(mandals.polys[m])
    m2d = units.groupby("mandal_2011_code")["district_code"].agg(lambda s: s.mode().iat[0])
    nodes["district_code"] = nodes["district_code"].fillna(nodes["mandal_2011_code"].map(m2d))
    no_district = nodes["district_code"].isna()
    nodes = nodes[~no_district].copy()                       # e.g. a polygon outside every AP mandal
    nodes["district_code"] = nodes["district_code"].astype(int)
    names = units.drop_duplicates("district_code").set_index("district_code")["district_current"]
    nodes["district_current"] = nodes["district_code"].map(names)
    keep = set(nodes["node_id"])
    edges = edges[edges.node_a.isin(keep) & edges.node_b.isin(keep)]

    # 2008 constituencies of each node (by its point)
    ac = PolygonIndex({str(f["properties"].get("naaa")): polygons(f["geometry"]) for f in layers["ac_2008"]})
    pc = PolygonIndex({str(f["properties"].get("p_no")): polygons(f["geometry"]) for f in layers["pc_2008"]})
    nodes["ac_2008_source_no"] = [ac.find(x, y) if pd.notna(x) else None for x, y in zip(nodes.x, nodes.y)]
    nodes["ac_2008_no"] = pd.to_numeric(nodes["ac_2008_source_no"], errors="coerce").sub(119).astype("Int64")
    nodes["pc_2008_source_no"] = [pc.find(x, y) if pd.notna(x) else None for x, y in zip(nodes.x, nodes.y)]
    for node, no in (rules.get("ac_override") or {}).items():        # boundary_corrections: official LGD AC
        hit = nodes["node_id"] == str(node)
        if not hit.any():
            raise ValueError(f"ac_override names a node that does not exist: {node}")
        nodes.loc[hit, "ac_2008_no"] = int(no)
        nodes.loc[hit, "ac_2008_source_no"] = str(int(no) + 119)

    edges, bridges = bridge_components(nodes, edges) if rules.get("bridge_components", True) else (edges, [])
    ward_node, splits = pd.DataFrame(columns=["ward_id", "parent_unit_id", "node_id"]), []
    if wards is not None and split_threshold:
        nodes, edges, unit_node, ward_node, splits = split_big_nodes(nodes, edges, unit_node, units, wards,
                                                                     split_threshold)
    mandal_links = []
    if rules.get("link_detached_mandal_pieces", False):    # mandal integrity: a mandal is one piece in the graph
        edges, mandal_links = bridge_components(nodes, edges, by="mandal_2011_code", kind="MANDAL_LINK")

    ac_fix = {int(k): v for k, v in (rules.get("ac_name_fix") or {}).items()}
    ac_tbl = pd.DataFrame([{"ac_2008_source_no": str(f["properties"].get("naaa")),
                            "ac_2008_no": int(f["properties"].get("naaa")) - 119,
                            "ac_name": ac_fix.get(int(f["properties"].get("naaa")) - 119, f["properties"].get("assem_name")),
                            "reserved": f["properties"].get("type"),
                            "district_2011": f["properties"].get("district")} for f in layers["ac_2008"]])
    pc_tbl = pd.DataFrame([{"pc_2008_source_no": str(f["properties"].get("p_no")),
                            "pc_name": f["properties"].get("parlament_")} for f in layers["pc_2008"]])
    tables = {"boundary_polygons": poly_table, "census_unit_node": unit_node, "census_ward_node": ward_node,
              "graph_nodes": nodes, "graph_edges": edges.reset_index(drop=True), "ac_2008": ac_tbl, "pc_2008": pc_tbl}
    checks = check(units, unit_node, nodes, edges, bridges, poly_table, no_district)
    checks["split_threshold"] = split_threshold
    checks["corrections"] = [{"poly_index": q["i"], "name": q["name"], "fix": q["fix"]} for q in P if q.get("fix")]
    checks["ac_overrides"] = dict(rules.get("ac_override") or {})
    checks["nodes_split_into_wards"] = splits
    checks["mandal_links"] = {"pieces": len(mandal_links),
                              "population": int(sum(r["population"] for r in mandal_links)),
                              "longest_km": max((r["km"] for r in mandal_links if r["km"] == r["km"]), default=0)}
    checks["nodes_above_threshold_after_split"] = (int((nodes["total_population"] > split_threshold).sum())
                                                   if split_threshold else None)
    return tables, checks


def check(units, unit_node, nodes, edges, bridges, poly_table, no_district) -> dict:
    pop = units.set_index("unit_id")["total_population"]
    m = unit_node.set_index("unit_id")["method"]
    villages = units.set_index("unit_id")["unit_type"].eq("Village")
    G = nx.Graph()
    G.add_nodes_from(nodes["node_id"])
    G.add_edges_from(zip(edges["node_a"], edges["node_b"]))
    disconnected = [int(d) for d, g in nodes.groupby("district_code")
                    if not nx.is_connected(G.subgraph(g["node_id"]))]
    if int(nodes["total_population"].sum()) != int(pop.sum()):
        raise AssertionError("Graph nodes do not hold the full census population")
    if disconnected:
        raise AssertionError(f"Districts still disconnected after bridging: {disconnected}")
    share = lambda mask: round(float(pop[mask].sum() / pop.sum() * 100), 2)  # noqa: E731
    return {
        "source_polygons": len(poly_table), "polygons_outside_every_district": int(no_district.sum()),
        "census_units": len(units), "nodes": len(nodes), "edges": len(edges),
        "edges_by_kind": edges["kind"].value_counts().to_dict(),
        "nodes_by_kind": nodes["kind"].value_counts().to_dict(),
        "villages_with_own_polygon_pct": round(float(m[villages].isin(["POLYGON", "NAME_MATCH"]).mean() * 100), 2),
        "population_in_own_polygon_pct": share(m.isin(["POLYGON", "NAME_MATCH", "SPLIT_TO_WARDS"])),
        "population_in_city_wards_pct": share(m.eq("SPLIT_TO_WARDS")),
        "population_in_remainder_pct": share(m.eq("REMAINDER")),
        "name_matched_units": int(m.eq("NAME_MATCH").sum()),
        "largest_node_population": int(nodes["total_population"].max()),
        "bridges": bridges,
        "nodes_without_2008_ac": int(nodes["ac_2008_no"].isna().sum()),
        "population_total": int(nodes["total_population"].sum()),
    }


# ---------------------------------------------------------------- run
def ingest_boundaries(src: str | Path | None = None, data_dir: Path = DEFAULT_DATA_DIR,
                      config_path: Path = DEFAULT_CONFIG, geo: str | None = None) -> dict:
    """geo: a corrected geography version (config boundary_corrections); its tables go to data/silver/<geo>/ and
    the original silver tables are left as they are."""
    from .geoversion import SilverDir, corrections
    cfg = load_config(config_path)
    fixes = corrections(cfg, geo)
    source, rules = cfg.rule("boundary_source"), cfg.rule("boundary_rules")
    ensure_layout(data_dir)
    bronze = data_dir / "bronze" / "boundaries" / "ap"
    bronze.mkdir(parents=True, exist_ok=True)
    if src:
        for f in source["files"].values():
            shutil.copy2(Path(src) / f, bronze / f)
    layers = {k: read_layer(bronze / f) for k, f in source["files"].items()}
    silver = data_dir / "silver"
    path = silver / "census2011_village_pca.parquet"
    if not path.exists():
        raise FileNotFoundError(f"{path} not found. Run `delim --ingest-census-village` (T1.1) first.")
    units = pd.read_parquet(path, columns=UNIT_COLS)
    wpath = silver / "census2011_ward_pca.parquet"
    wards = pd.read_parquet(wpath) if wpath.exists() else None
    seats = new_seats(cfg.rule("seats_ac_current"), cfg.rule("expansion_factor"), cfg.rule("rounding"))
    threshold = float(units["total_population"].sum()) / seats * float(rules["split_nodes_above_seat_share"])
    tables, checks = build(layers, units, rules, wards, threshold, fixes)
    sv = SilverDir(silver, geo)
    for name, df in tables.items():
        df.to_parquet(sv.out(f"{name}.parquet"), index=False)
    manifest = {"step": "ingest_boundaries", "finished_at": datetime.now(timezone.utc).isoformat(),
                "config_version": cfg.version, "source": source, "geo": geo,
                "inputs": [{"file": str((bronze / f).relative_to(data_dir)), "sha256": file_sha256(bronze / f)}
                           for f in source["files"].values()] + [{"file": str(path.relative_to(data_dir)),
                                                                   "sha256": file_sha256(path)}],
                "checks": checks, "outputs": list(tables)}
    (silver / "_manifests").mkdir(exist_ok=True)
    (silver / "_manifests" / f"ingest_boundaries{'_' + geo if geo else ''}.json").write_text(
        json.dumps(manifest, indent=2, default=str))
    return manifest
