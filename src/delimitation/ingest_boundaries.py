"""Tasks T1.4 + T1.5 + T1.9: village / town / mandal / 2008 AC + PC boundaries -> building blocks and adjacency graph.

Source (config boundary_source; files kept unchanged in data/bronze/boundaries/<folder>/):
  GeoJSON layers for Andhra Pradesh - villages (incl. towns) with Census 2011 + LGD codes, 2011 mandals,
  28 current districts, 2008 assembly (175) and parliamentary (25) constituencies.
Needs silver census2011_village_pca (T1.1: `delim --ingest-census-village`).

Silver outputs
  boundary_polygons    one row per source village/town polygon: codes, name, node it belongs to, point inside
  census_unit_node     one row per census unit (census2011_village_pca.unit_id) -> graph node, and how
  graph_nodes          the building blocks for drawing seats: population (+ SC/ST, 18+ est.), district, 2008 AC/PC
  graph_edges          node pairs that share a border (kind SHARED / OPEN / MANDAL / SPLIT / BRIDGE)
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
No geometry library is needed: neighbouring polygons share exact border points, so shared edges give adjacency.
"""
from __future__ import annotations

import collections
import itertools
import json
import math
import shutil
from datetime import datetime, timezone
from pathlib import Path

import networkx as nx
import pandas as pd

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


def village_polygons(features: list[dict]) -> list[dict]:
    out = []
    for i, f in enumerate(features):
        p = f.get("properties") or {}
        polys = polygons(f.get("geometry"))
        if not polys:
            continue
        name = (p.get("vilname11") or "").strip() or (p.get("vilnam_soi") or "").strip()
        out.append({"i": i, "code": str(p.get("vilcode11") or "").strip(), "sdt": str(p.get("sdtcode11") or "").strip(),
                    "name": name, "key": name_key(name), "vil_lgd": p.get("vil_lgd"), "gp_code": p.get("gp_code"),
                    "polys": polys})
    return out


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
    nodes_of_poly, method = {}, {}
    for q in P:
        if q["code"] in code_set:
            nodes_of_poly[q["i"]] = code_nodes(q["code"])
        else:
            hits = by_key.get((q["sdt"], q["key"]), []) if q["key"] else []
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
                          "node_id": ";".join(nodes_of_poly[q["i"]]), "x": x, "y": y})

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


def bridge_components(nodes: pd.DataFrame, edges: pd.DataFrame) -> tuple[pd.DataFrame, list[dict]]:
    """Link every detached piece of a district to the nearest node of its largest piece."""
    G = nx.Graph()
    G.add_nodes_from(nodes["node_id"])
    G.add_edges_from(zip(edges["node_a"], edges["node_b"]))
    xy = dict(zip(nodes["node_id"], zip(nodes["x"], nodes["y"])))
    pop = dict(zip(nodes["node_id"], nodes["total_population"]))
    new, report = [], []
    for d, g in nodes.groupby("district_code"):
        comps = sorted(nx.connected_components(G.subgraph(g["node_id"])), key=lambda c: (-len(c), min(c)))
        main = comps[0]
        for c in comps[1:]:
            a, b, dist = min(((u, v, km(xy[u], xy[v])) for u in c for v in main), key=lambda t: t[2])
            new.append((min(a, b), max(a, b), "BRIDGE"))
            report.append({"district_code": int(d), "nodes": len(c), "population": int(sum(pop[n] for n in c)),
                           "from": a, "to": b, "km": round(dist, 2)})
            main = main | c
    if new:
        edges = pd.concat([edges, pd.DataFrame(new, columns=["node_a", "node_b", "kind"])], ignore_index=True)
    return edges, report


# ---------------------------------------------------------------- build
def build(layers: dict, units: pd.DataFrame, rules: dict) -> tuple[dict, dict]:
    """layers: name -> list of GeoJSON features (villages, mandals, ac_2008, pc_2008)."""
    P = village_polygons(layers["villages"])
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

    edges, bridges = bridge_components(nodes, edges) if rules.get("bridge_components", True) else (edges, [])

    ac_tbl = pd.DataFrame([{"ac_2008_source_no": str(f["properties"].get("naaa")),
                            "ac_2008_no": int(f["properties"].get("naaa")) - 119,
                            "ac_name": f["properties"].get("assem_name"), "reserved": f["properties"].get("type"),
                            "district_2011": f["properties"].get("district")} for f in layers["ac_2008"]])
    pc_tbl = pd.DataFrame([{"pc_2008_source_no": str(f["properties"].get("p_no")),
                            "pc_name": f["properties"].get("parlament_")} for f in layers["pc_2008"]])
    tables = {"boundary_polygons": poly_table, "census_unit_node": unit_node, "graph_nodes": nodes,
              "graph_edges": edges.reset_index(drop=True), "ac_2008": ac_tbl, "pc_2008": pc_tbl}
    return tables, check(units, unit_node, nodes, edges, bridges, poly_table, no_district)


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
        "population_in_own_polygon_pct": share(m.isin(["POLYGON", "NAME_MATCH"])),
        "population_in_remainder_pct": share(m.eq("REMAINDER")),
        "name_matched_units": int(m.eq("NAME_MATCH").sum()),
        "largest_node_population": int(nodes["total_population"].max()),
        "bridges": bridges,
        "nodes_without_2008_ac": int(nodes["ac_2008_no"].isna().sum()),
        "population_total": int(nodes["total_population"].sum()),
    }


# ---------------------------------------------------------------- run
def ingest_boundaries(src: str | Path | None = None, data_dir: Path = DEFAULT_DATA_DIR,
                      config_path: Path = DEFAULT_CONFIG) -> dict:
    cfg = load_config(config_path)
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
    tables, checks = build(layers, units, rules)
    for name, df in tables.items():
        df.to_parquet(silver / f"{name}.parquet", index=False)
    manifest = {"step": "ingest_boundaries", "finished_at": datetime.now(timezone.utc).isoformat(),
                "config_version": cfg.version, "source": source,
                "inputs": [{"file": str((bronze / f).relative_to(data_dir)), "sha256": file_sha256(bronze / f)}
                           for f in source["files"].values()] + [{"file": str(path.relative_to(data_dir)),
                                                                   "sha256": file_sha256(path)}],
                "checks": checks, "outputs": list(tables)}
    (silver / "_manifests").mkdir(exist_ok=True)
    (silver / "_manifests" / "ingest_boundaries.json").write_text(json.dumps(manifest, indent=2, default=str))
    return manifest
