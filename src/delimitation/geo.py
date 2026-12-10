"""Pure-Python polygon helpers (no shapely): rings, edges, point-in-polygon, areas, outward probe points."""
from __future__ import annotations
import math

def polygons(geom):
    """GeoJSON Polygon/MultiPolygon -> list of polygons, each a list of rings (outer first)."""
    if geom is None:
        return []
    if geom["type"] == "Polygon":
        return [geom["coordinates"]]
    if geom["type"] == "MultiPolygon":
        return list(geom["coordinates"])
    raise ValueError(f"unsupported geometry {geom['type']}")

def rnd(p, nd=6):
    return (round(p[0], nd), round(p[1], nd))

def ring_edges(ring, nd=6):
    pts = [rnd(p, nd) for p in ring]
    for a, b in zip(pts, pts[1:]):
        if a != b:
            yield a, b

def ring_area(ring):
    s = 0.0
    for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
        s += x1 * y2 - x2 * y1
    return s / 2.0

def bbox_of(polys):
    xs = [p[0] for poly in polys for p in poly[0]]
    ys = [p[1] for poly in polys for p in poly[0]]
    return (min(xs), min(ys), max(xs), max(ys))

def in_ring(x, y, ring):
    inside = False
    n = len(ring)
    j = n - 1
    for i in range(n):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-300) + xi:
            inside = not inside
        j = i
    return inside

def in_polygons(x, y, polys):
    for poly in polys:
        if in_ring(x, y, poly[0]) and not any(in_ring(x, y, h) for h in poly[1:]):
            return True
    return False

def probe_points(a, b, eps=2e-5):
    """Two points just either side of edge a-b's midpoint."""
    mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
    dx, dy = b[0] - a[0], b[1] - a[1]
    L = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / L * eps, dx / L * eps
    return (mx + nx, my + ny), (mx - nx, my - ny)

def representative_point(polys):
    """A point inside the largest polygon: centroid if inside, else probe along an edge."""
    poly = max(polys, key=lambda p: abs(ring_area(p[0])))
    ring = poly[0]
    A = ring_area(ring)
    if A != 0:
        cx = sum((x1 + x2) * (x1 * y2 - x2 * y1) for (x1, y1), (x2, y2) in zip(ring, ring[1:])) / (6 * A)
        cy = sum((y1 + y2) * (x1 * y2 - x2 * y1) for (x1, y1), (x2, y2) in zip(ring, ring[1:])) / (6 * A)
        if in_polygons(cx, cy, [poly]):
            return cx, cy
    for a, b in zip(ring, ring[1:]):
        for p in probe_points(a, b):
            if in_polygons(p[0], p[1], [poly]):
                return p
    return ring[0][0], ring[0][1]
