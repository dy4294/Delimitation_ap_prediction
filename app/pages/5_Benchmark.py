"""Benchmark page: a reference plan (one finished map drawn elsewhere) next to this model, district by district.

Reads the `benchmark` stage outputs (benchmark_summary / _ac / _pc / _mandal / _district), the shown map
(predicted_seats, predicted_seat_lines, predicted_node_seat), mandal shapes (silver map_mandals) and the plan's own
drawing (silver reference_plan_shapes). Displays only: every number is precomputed by `delim --stage benchmark`.
"""
from __future__ import annotations

import colorsys
import json
import math
from collections import Counter
from pathlib import Path

import pandas as pd
import streamlit as st

st.set_page_config(page_title="Benchmark · AP Delimitation", page_icon="🗺️", layout="wide",
                   initial_sidebar_state="collapsed")

import theme  # noqa: E402
from common import config, data_or_stop, page_header, scenario_sidebar  # noqa: E402

from delimitation.dashboard import pc_place_names, seat_labels, seat_place_names  # noqa: E402

theme.inject()
cfg = config()
D = data_or_stop()
scenario = scenario_sidebar(D, cfg)
dash = cfg.raw.get("dashboard", {})
SHORT = dash.get("short_names", {})

page_header(D, scenario, cfg, "Benchmark",
            "A reference plan drawn elsewhere, set against this model on the same rules, district by district.")

summ = D.table("benchmark_summary", scenario) if D.has("benchmark_summary") else pd.DataFrame()
seats = D.table("predicted_seats", scenario)
if summ.empty or seats.empty or "silver.map_mandals" not in D.tables:
    theme.alert("No benchmark yet. Load a reference plan (its mapdata.json), then compare it with the latest model run:",
                "warning")
    st.code("delim --ingest-plan path/to/mapdata.json --plan-name \"My reference plan\"\n"
            f"delim --stage benchmark --scenario {scenario}", language="bash")
    st.caption("The plan file needs Lok Sabha seats with their Assembly seats (`pcs`) and one row per mandal with the "
               "seat it falls in (`feats`). The original file is kept unchanged in data/bronze/reference_plans/.")
    st.stop()

plans = D.silver_rows("reference_plans") if "silver.reference_plans" in D.tables else pd.DataFrame()
plan_ids = list(dict.fromkeys(summ["plan_id"]))
plan_name = dict(zip(plans.get("plan_id", []), plans.get("plan_name", []))) if len(plans) else {}
if len(plan_ids) > 1:
    pid = st.selectbox("Reference plan", plan_ids, format_func=lambda p: plan_name.get(p, p), key="bench_plan")
else:
    pid = plan_ids[0]


def _short(n) -> str:
    n = str(n)
    return SHORT.get(n, n)


def _f(x, nd=4):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) else round(x, nd)


def _hue(i: int, n: int, s=0.55, v=0.86) -> str:
    """Distinct colours for seat numbers 1..n (golden-angle hues, alternating lightness)."""
    h = (i * 0.618033988749895) % 1.0
    r, g, b = colorsys.hsv_to_rgb(h, s + 0.12 * (i % 2), v - 0.08 * (i % 3))
    return "#%02x%02x%02x" % (int(r * 255), int(g * 255), int(b * 255))


@st.cache_data(show_spinner="Preparing the benchmark…", max_entries=4)
def build(scenario: str, pid: str, token: str) -> dict:  # noqa: C901
    pick = lambda t: (lambda x: x[x["plan_id"] == pid])(D.table(t, scenario))  # noqa: E731
    s, bac, bpc, bm, bd = (pick(t) for t in ("benchmark_summary", "benchmark_ac", "benchmark_pc",
                                             "benchmark_mandal", "benchmark_district"))
    seats_ = D.table("predicted_seats", scenario)
    dist_ = D.districts(scenario)
    dname = dict(zip(dist_["district_code"], dist_["district_name"]))
    dshort = {k: _short(v) for k, v in dname.items()}
    long_short = {str(v).lower(): dshort.get(k, v) for k, v in dname.items()}
    sd = lambda n: long_short.get(str(n).lower(), _short(n))  # noqa: E731   plan's district name -> short name

    def shorten(text) -> str:
        """'Ntr (7 AC), Y.S.R. Kadapa (2 AC)' -> 'NTR (7 AC), Kadapa (2 AC)' (the dashboard's short district names)."""
        out = []
        for part in str(text or "").split(","):
            nm, _, rest = part.strip().partition(" (")
            out.append(sd(nm) + (f" ({rest}" if rest else ""))
        return ", ".join(o for o in out if o)

    labels = seat_labels(seats_, dshort)
    mand = D.table("mandal_seats", scenario)
    mname = {c: str(n).split(" H/O")[0].split(" H/o")[0].title() for c, n in zip(mand["mandal_code"], mand["mandal_name"])}
    pc_of = dict(zip(seats_["ac_id"], seats_["pc_no"].astype(int)))
    nodes = D.silver_rows("graph_nodes")
    nseat = D.table("predicted_node_seat", scenario) if D.has("predicted_node_seat") else pd.DataFrame()
    place, pc_new = {}, {}
    if len(nodes) and len(nseat) and {"x", "y"} <= set(nodes.columns) and "anchor" in seats_:
        place = seat_place_names(seats_, nodes, nseat, mname)
        cnt = Counter(place.values())
        place = {k: (f"{v} ({dshort.get(k.rsplit('-', 1)[0], '')})" if cnt[v] > 1 else v) for k, v in place.items()}
    pc_2008 = D.silver_rows("pc_2008") if "silver.pc_2008" in D.tables else pd.DataFrame()
    if len(nodes) and len(nseat) and len(pc_2008) and {"pc_2008_source_no", "ac_2008_no"} <= set(nodes.columns):
        pc_new = pc_place_names(pc_of, nodes, nseat, pc_2008, D.ac_names())

    # ---- our map (our projection, same as the Seat explorer)
    shapes = D.silver_rows("map_mandals")
    shapes["mandal_code"] = shapes["mandal_2011_code"].astype(str).str.zfill(5)
    shapes["poly"] = shapes["ring"].map(json.loads)
    lons = [p[0] for r in shapes["poly"] for p in r]
    lats = [p[1] for r in shapes["poly"] for p in r]
    lo0, lo1, la0, la1 = min(lons), max(lons), min(lats), max(lats)
    kx = math.cos(math.radians((la0 + la1) / 2))
    W = 1000.0
    k = W / ((lo1 - lo0) * kx)
    H = round((la1 - la0) * k, 1)

    def path(pts, close=True):
        out, last, bb = [], None, [1e9, 1e9, -1e9, -1e9]
        for lon, lat in pts:
            q = (round((lon - lo0) * kx * k, 1), round((la1 - lat) * k, 1))
            if q != last:
                out.append(f"{q[0]:g},{q[1]:g}")
                last = q
                bb = [min(bb[0], q[0]), min(bb[1], q[1]), max(bb[2], q[0]), max(bb[3], q[1])]
        return ("M" + "L".join(out) + ("Z" if close else ""), bb) if len(out) > 1 else ("", bb)

    pm = D.table("predicted_mandals", scenario).set_index("mandal_code")
    om: dict = {}
    for r in shapes.itertuples():
        d, bb = path(r.poly)
        if not d:
            continue
        m = om.setdefault(r.mandal_code, {"parts": [], "bb": [1e9, 1e9, -1e9, -1e9]})
        m["parts"].append(d)
        m["bb"] = [min(m["bb"][0], bb[0]), min(m["bb"][1], bb[1]), max(m["bb"][2], bb[2]), max(m["bb"][3], bb[3])]
        if r.mandal_code in pm.index:
            m["ac"] = str(pm.loc[r.mandal_code, "predicted_seat"])
    lines = D.seat_lines(scenario, None)
    oacb, opcb, odb = [], [], []
    for r in lines.itertuples():
        d, _ = path(json.loads(r.path), close=False)
        if not d:
            continue
        a, b = r.seat_a, r.seat_b or ""
        if not b or pc_of.get(a) != pc_of.get(b):
            opcb.append(d)
        elif a != b:
            oacb.append(d)
        if b and r.district_code != r.district_b:
            odb.append(d)

    # ---- the reference plan's own drawing (its own projection)
    rs = D.silver_rows("reference_plan_shapes", "plan_id = ?", (pid,)) if "silver.reference_plan_shapes" in D.tables \
        else pd.DataFrame()
    code_by_name = {}
    if D.has("benchmark_match"):
        mt = pick("benchmark_match")
        code_by_name = {(a, b): c for a, b, c in zip(mt["mandal_name"], mt["district_name"], mt["mandal_code"])
                        if isinstance(c, str)}
    rm, rb, frame = [], {}, (1000.0, 900.0)
    for r in rs.itertuples():
        if r.kind == "mandal":
            rm.append({"c": code_by_name.get((r.mandal_name, r.district_name)), "n": str(r.mandal_name).split(" H/O")[0],
                       "d": sd(r.district_name), "ac": int(r.ac_no), "pc": int(r.pc_no), "p": r.path})
        elif r.kind == "frame":
            w_, h_ = str(r.path).split()
            frame = (float(w_), float(h_))
        else:
            rb[r.kind] = r.path
    for m in rm:                                   # bounding box of each reference mandal (for zooming)
        xs, ys = [], []
        for tok in m["p"].replace("M", " ").replace("L", " ").replace("Z", " ").split():
            if "," in tok:
                x_, y_ = tok.split(",")[:2]
                try:
                    xs.append(float(x_))
                    ys.append(float(y_))
                except ValueError:
                    pass
        m["bb"] = [min(xs), min(ys), max(xs), max(ys)] if xs else None

    # ---- seats
    ours_ac = {}
    for r in seats_.itertuples():
        cat = getattr(r, "category", "GEN")
        ours_ac[r.ac_id] = {"n": place.get(r.ac_id) or labels.get(r.ac_id, r.ac_id).split(" (")[0],
                            "code": labels.get(r.ac_id, r.ac_id).split(" (")[0], "dc": r.district_code,
                            "pc": int(r.pc_no), "res": cat if cat in ("SC", "ST") else "GEN", "pop": int(r.population),
                            "dev": _f(getattr(r, "deviation", None))}
    ours_pc = {int(pc): {"n": pc_new.get(int(pc)) or f"Lok Sabha {pc}", "acs": sorted(g["ac_id"])}
               for pc, g in seats_.groupby("pc_no")}
    ref_ac = {}
    for r in bac.itertuples():
        ref_ac[int(r.ac_no)] = {
            "n": r.ac_name, "pc": int(r.pc_no), "d": sd(r.district_name), "res": r.category, "pop": int(r.population),
            "dev": _f(r.deviation_pct, 2), "set": [c for c in str(r.ref_set or "").split(";") if c],
            "best": [c for c in str(r.best_set or "").split(";") if c], "pex": _f(r.p_exact, 3), "pcl": _f(r.p_close, 3),
            "bj": _f(r.best_jaccard, 3), "mx": int(r.maps_exact or 0), "maps": int(r.maps or 0),
            "our": r.ac_id if isinstance(r.ac_id, str) else None, "ovx": _f(getattr(r, "overlap_ref_max", None), 3),
            "nm": int(getattr(r, "n_mandals", 0) or 0),
            "oset": [c for c in str(getattr(r, "our_set", "") or "").split(";") if c], "ov": _f(r.overlap_ref, 3), "ou": _f(r.overlap_union, 3),
            "agr": r.agreement, "txt": r.mandals_text}
    ref_pc = {}
    for r in bpc.itertuples():
        ref_pc[int(r.pc_no)] = {"n": r.pc_name, "res": r.category, "pop": int(r.population), "dev": _f(r.deviation_pct, 2),
                                "dist": shorten(r.districts), "kr": bool(r.crosses_krishna), "nd": int(r.n_districts),
                                "our": int(r.our_pc) if _f(r.our_pc) is not None else None, "ov": _f(r.overlap_ref, 3),
                                "ovx": _f(getattr(r, "overlap_ref_max", None), 3),
                                "ou": _f(r.overlap_union, 3), "pcl": _f(r.p_close, 3), "bj": _f(r.best_jaccard, 3),
                                "acs": sorted(a for a, v in ref_ac.items() if v["pc"] == int(r.pc_no))}
    n_ref_pc = max(ref_pc) if ref_pc else 38
    n_ref_ac = max(ref_ac) if ref_ac else 266
    pc_col = {p: _hue(p, n_ref_pc) for p in ref_pc}
    ac_col = {a: _hue(a * 7, n_ref_ac, 0.45, 0.9) for a in ref_ac}
    # our seats take the colour of the reference seat they share most people with (same colour = same seat)
    mrow = bm.set_index("mandal_code") if len(bm) else pd.DataFrame()
    pe = []
    for code, m in om.items():
        if code in mrow.index:
            x = mrow.loc[code]
            pe.append((m.get("ac"), int(x["ac_no"]), int(x["pc_no"]), float(x["population"] or 0)))
    pe = pd.DataFrame(pe, columns=["ac", "rac", "rpc", "pop"])
    rev_ac = pe.groupby(["ac", "rac"])["pop"].sum().reset_index().sort_values("pop").drop_duplicates("ac", keep="last")
    rev_ac = dict(zip(rev_ac["ac"], rev_ac["rac"]))
    pe["opc"] = pe["ac"].map(pc_of)
    rev_pc = pe.groupby(["opc", "rpc"])["pop"].sum().reset_index().sort_values("pop").drop_duplicates("opc", keep="last")
    rev_pc = {int(a): int(b) for a, b in zip(rev_pc["opc"], rev_pc["rpc"])}
    for a, v in ours_ac.items():
        v["col"] = ac_col.get(rev_ac.get(a), "#d0d5dd")
        v["rev"] = rev_ac.get(a)
    for p, v in ours_pc.items():
        v["col"] = pc_col.get(rev_pc.get(p), "#d0d5dd")
        v["rev"] = rev_pc.get(p)

    mandals = {}
    for r in bm.itertuples():
        mandals[r.mandal_code] = {"n": mname.get(r.mandal_code, str(r.mandal_name).title()), "d": sd(r.district_name),
                                  "pop": int(r.population or 0), "rac": int(r.ac_no), "rpc": int(r.pc_no),
                                  "oac": r.ac_id if isinstance(r.ac_id, str) else None,
                                  "opc": int(r.our_pc) if _f(r.our_pc) is not None else None,
                                  "sac": bool(r.same_ac), "spc": bool(r.same_pc), "rsp": bool(r.ref_split)}
    rows = []
    for r in s.itertuples():
        rows.append({"k": r.check, "l": r.label, "u": r.unit, "rule": r.rule, "ref": _f(r.reference, 2),
                     "t": _f(getattr(r, "target", None), 0),
                     "m": _f(getattr(r, "ours_mean", None), 2), "lo": _f(getattr(r, "ours_p05", None), 2),
                     "hi": _f(getattr(r, "ours_p95", None), 2), "sh": _f(getattr(r, "ours_shown", None), 2),
                     "b": r.better})
    dists = []
    for r in bd.itertuples():
        dists.append({"c": r.district_code, "n": dshort.get(r.district_code, r.district_name),
                      "oac": int(r.ours_ac or 0), "rac": int(r.ref_ac or 0), "rbt": int(r.ref_beyond_tol or 0),
                      "same": _f(r.ref_same_set_pct, 1), "ppl": _f(r.people_same_seat_pct, 1),
                      "rsm": int(getattr(r, "ref_split_mandals", 0) or 0), "rin": int(r.ref_pc_inside or 0),
                      "rtouch": int(r.ref_pc_touching or 0)})
    dists.sort(key=lambda d: d["n"])
    meta = plans[plans["plan_id"] == pid].iloc[0].to_dict() if len(plans) and (plans["plan_id"] == pid).any() else {}
    return {"plan": {"id": pid, "name": str(meta.get("plan_name") or pid), "file": str(meta.get("source_file") or ""),
                     "ingested": str(meta.get("ingested_at") or "")},
            "W": W, "H": H, "om": om, "ob": {"acb": oacb, "pcb": opcb, "db": odb},
            "RW": frame[0], "RH": frame[1], "rm": rm, "rb": rb,
            "oac": ours_ac, "opc": ours_pc, "rac": ref_ac, "rpc": ref_pc, "pcc": {str(k): v for k, v in pc_col.items()},
            "acc": {str(k): v for k, v in ac_col.items()}, "mand": mandals, "sum": rows, "dists": dists,
            "dn": dshort, "nmaps": int(bac["maps"].max()) if len(bac) else 0}


token = f"{cfg.version}|{pid}|{len(summ)}|{summ['reference'].astype(str).str.cat()[:200]}|{len(seats)}"
data = build(scenario, pid, token)
ui = {"quick": bool(D.maps_from_quick_run(scenario)), "scenario": scenario,
      "tol": float(cfg.rules["tolerance"].value) if "tolerance" in cfg.rules else 0.10}
TEMPLATE = (Path(__file__).resolve().parent.parent / "benchmark.html").read_text(encoding="utf-8")
html = TEMPLATE.replace("__DATA__", json.dumps(data, separators=(",", ":"))).replace(
    "__UI__", json.dumps(ui, separators=(",", ":")))
st.components.v1.html(html, height=2400, scrolling=False)
