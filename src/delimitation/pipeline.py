"""Stage runner (task T0.6).

Usage:
    python -m delimitation.pipeline --stage allocation --scenario base --sample
    python -m delimitation.pipeline --stage allocation --scenario alt_13d --sample
    python -m delimitation.pipeline --list-runs

Each run writes to data/gold/runs/<run_id>/ with manifest.json, then refreshes DuckDB.
New stages (ensemble, crosswalk, montecarlo...) are added to STAGES.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

from .allocation import (allocate_seats, district_deviation, feasibility_status, new_seats, seat_quotas, seat_totals,
                         pc_composition, quota)
from .config import DEFAULT_PATH as DEFAULT_CONFIG, Config, load_config
from .geoversion import silver_dir
from .store import (DEFAULT_DATA_DIR, PROJECT_ROOT, Run, list_runs, new_run_id, refresh_duckdb)

SAMPLE_FILE = PROJECT_ROOT / "data" / "sample" / "sample_district_population.csv"
REAL_FILE_NAME = "district_population.parquet"    # produced by task T1.3 into data/silver/
REQUIRED_COLUMNS = {"district_code", "district_name", "district_map", "census_base", "population"}


def get_scenario(cfg: Config, scenario_id: str) -> dict:
    for s in cfg.model.get("mvp_ensemble_scenarios", []):
        if s["id"] == scenario_id:
            return s
    known = [s["id"] for s in cfg.model.get("mvp_ensemble_scenarios", [])]
    raise ValueError(f"Unknown scenario '{scenario_id}'. Known: {known}")


def load_district_population(data_dir: Path, sample: bool, scenario: dict | None = None) -> tuple[pd.DataFrame, Path, str]:
    """Returns (dataframe, source path, data_kind). A scenario with a geography version (`geo:`) reads that
    version's copy when it has one (alt_13d: the 13 old districts under their geo13 codes)."""
    if sample:
        path, kind = SAMPLE_FILE, "SAMPLE"
        df = pd.read_csv(path)
    else:
        path, kind = silver_dir(data_dir, scenario) / REAL_FILE_NAME, "REAL"
        if not path.exists():
            raise FileNotFoundError(f"{path} not found. Run task T1.3 first, or use --sample.")
        df = pd.read_parquet(path)
    missing = REQUIRED_COLUMNS - set(df.columns)
    if missing:
        raise ValueError(f"{path.name} is missing columns: {sorted(missing)}")
    return df, path, kind


# ---------------------------------------------------------------- stages
def stage_allocation(cfg: Config, scenario: dict, run: Run, df: pd.DataFrame) -> None:
    """F1-F6 for one scenario: seat totals, quotas, district allocation, feasibility."""
    factor, rounding = cfg.rule("expansion_factor"), scenario.get("rounding", cfg.rule("rounding"))
    tol = scenario.get("tolerance", cfg.rule("tolerance"))
    seats_ac, seats_pc = seat_totals(cfg, scenario)

    d = df[(df["district_map"] == scenario["district_map"]) &
           (df["census_base"] == scenario["census_base"])].copy()
    if d.empty:
        raise ValueError(f"No rows for district_map={scenario['district_map']}, "
                         f"census_base={scenario['census_base']}")
    if d["district_code"].duplicated().any():
        raise ValueError("Duplicate district_code values")

    total_pop = float(d["population"].sum())
    q_ac, q_pc = quota(total_pop, seats_ac), quota(total_pop, seats_pc)
    seats = allocate_seats(dict(zip(d["district_code"], d["population"])), seats_ac,
                           cfg.rule("min_seats_per_district"))
    margin = cfg.model.get("amber_margin", 0.02)

    d["entitlement"] = d["population"] / q_ac
    d["seats_ac"] = d["district_code"].map(seats)
    d["district_deviation"] = [district_deviation(p, s, q_ac) for p, s in zip(d["population"], d["seats_ac"])]
    d["feasibility"] = [feasibility_status(x, tol, margin) for x in d["district_deviation"]]
    d.insert(0, "scenario_id", scenario["id"])
    d = d.sort_values("district_code").reset_index(drop=True)

    comp = pc_composition(seats_ac, seats_pc, tuple(cfg.rule("ac_per_pc_allowed")))
    summary = pd.DataFrame([{
        "scenario_id": scenario["id"], "census_base": scenario["census_base"],
        "district_map": scenario["district_map"], "rounding": rounding, "tolerance": tol,
        "population": total_pop, "seats_ac": seats_ac, "seats_pc": seats_pc,
        "quota_ac": q_ac, "quota_pc": q_pc,
        "pcs_with_7_acs": comp.get(7, 0), "pcs_with_6_acs": comp.get(6, 0),
        "districts": len(d), "districts_red": int((d["feasibility"] == "RED").sum()),
        "districts_amber": int((d["feasibility"] == "AMBER").sum()),
    }])

    if d["seats_ac"].sum() != seats_ac:                       # belt and braces
        raise AssertionError("District seats do not add up to the state total")
    run.write_table("allocation", d)
    run.write_table("allocation_summary", summary)


def _town_lookup(cfg: Config, run: Run, nodes: pd.DataFrame, scenario: dict | None = None) -> tuple[dict, dict]:
    """F21: node_id -> Census 2011 town key (None = rural block), and town key -> name. Reads silver
    census_unit_node, census_ward_node, census2011_village_pca (and records them as run inputs)."""
    from . import urban as U

    silver = silver_dir(run.data_dir, scenario)
    need = {n: silver / f"{n}.parquet" for n in ("census_unit_node", "census_ward_node", "census2011_village_pca")}
    missing = [n for n, p in need.items() if not p.exists()]
    if missing:
        raise FileNotFoundError(f"Town rule needs silver {missing}: run `delim --ingest-census-village` and "
                                "`delim --ingest-boundaries` first.")
    for p in need.values():
        run.add_input(p)
    units = pd.read_parquet(need["census2011_village_pca"])
    names = {}
    if (scenario or {}).get("urban_basis") == "ulb":           # F22: a town = today's urban body (merged towns are one)
        from .urban_now import apply_urban_basis
        upath = silver / "urban_now_unit.parquet"
        if not upath.exists():
            raise FileNotFoundError("urban_basis ulb needs silver urban_now_unit: run `delim --urban-now --geo ...`")
        run.add_input(upath)
        un = pd.read_parquet(upath)
        units = apply_urban_basis(units, un)
        names = {f"ULB{c}": str(n) for c, n in un.dropna(subset=["ulb_code"])[["ulb_code", "ulb_name"]]
                 .drop_duplicates().itertuples(index=False)}
    t = U.node_town(nodes, pd.read_parquet(need["census_unit_node"]), units, pd.read_parquet(need["census_ward_node"]),
                    float(cfg.rule("town_node_share")))
    if not names:
        towns = units[units["unit_type"].astype(str).str.title() == "Town"]
        names = dict(zip(towns["census_code"].astype(str),
                         towns.get("village_town_name", towns["census_code"]).astype(str)))
    return {k: v for k, v in t.items() if v is not None}, names


def district_graphs(cfg: Config, scenario: dict, run: Run, df: pd.DataFrame) -> dict:
    """Shared by seed_maps / ensemble: graph, seats per district, quota, tolerance (28-district map only)."""
    import networkx as nx

    if scenario["district_map"] != 28 and not scenario.get("geo"):
        raise NotImplementedError("Maps for another district map need a geography version with those districts "
                                  "(alt_13d: `delim --old-districts --geo geo13`)")
    silver = silver_dir(run.data_dir, scenario)
    paths = [silver / "graph_nodes.parquet", silver / "graph_edges.parquet"]
    if not all(p.exists() for p in paths):
        raise FileNotFoundError("graph_nodes / graph_edges not found. Run `delim --ingest-boundaries` first.")
    for p in paths:
        run.add_input(p)
    nodes, edges = pd.read_parquet(paths[0]), pd.read_parquet(paths[1])
    seats_ac, _ = seat_totals(cfg, scenario)
    d = df[(df["district_map"] == scenario["district_map"]) & (df["census_base"] == scenario["census_base"])]
    pops = dict(zip(d["district_code"], d["population"]))
    seats = allocate_seats(pops, seats_ac, cfg.rule("min_seats_per_district"))
    graph_pop = nodes.groupby("district_code")["total_population"].sum()
    num = {c: int(str(c).replace("LGD-", "")) for c in pops}
    mism = {c: (int(p), int(graph_pop.get(num[c], 0))) for c, p in pops.items() if int(graph_pop.get(num[c], 0)) != int(p)}
    if mism:
        raise ValueError(f"Graph populations differ from district_population (re-run ingest steps): {mism}")
    G = nx.Graph()
    G.add_nodes_from(nodes["node_id"])
    G.add_edges_from(zip(edges["node_a"], edges["node_b"]))
    members = {c: nodes.loc[nodes["district_code"] == num[c], "node_id"].tolist() for c in pops}
    q = quota(float(d["population"].sum()), seats_ac)
    basis = str(scenario.get("tolerance_basis", cfg.rule("tolerance_basis") if "tolerance_basis" in cfg.rules else "state"))
    # F21 town rule (scenario alt_urban): town data is read only when it is on, so other runs are unchanged
    tsur = float(scenario.get("town_surcharge", cfg.rule("town_surcharge") if "town_surcharge" in cfg.rules else 0.0))
    town = _town_lookup(cfg, run, nodes, scenario)[0] if tsur > 0 else None
    return {"town": town, "town_surcharge": tsur,"G": G, "nodes": nodes, "seats": seats, "num": num, "members": members, "seats_ac": seats_ac,
            "quota": q, "population": float(d["population"].sum()), "basis": basis,
            "quotas": seat_quotas(pops, seats, q, basis),
            "tolerance": scenario.get("tolerance", cfg.rule("tolerance")),
            "pop": dict(zip(nodes["node_id"], nodes["total_population"])),
            "region": (dict(zip(nodes["node_id"], nodes["mandal_2011_code"].astype(str)))
                       if "mandal_2011_code" in nodes else None),
            "surcharge": float(cfg.rule("mandal_surcharge")) if "mandal_surcharge" in cfg.rules else 0.0}


def stage_seed_maps(cfg: Config, scenario: dict, run: Run, df: pd.DataFrame) -> None:
    """T3.1: one legal, contiguous starting map per district (the ensemble's seed).

    Seats per district come from the same allocation as stage_allocation (F1-F3). Building blocks and their
    neighbours come from silver graph_nodes / graph_edges (`delim --ingest-boundaries`, T1.4 / T1.9).
    """
    import random

    from .seed import check_plan, seed_district

    g = district_graphs(cfg, scenario, run, df)
    sp = cfg.model.get("seed_plan", {})
    base_seed = int(cfg.model.get("seed", 42))
    assign, seat_rows = [], []
    for code, k in sorted(g["seats"].items()):
        H = g["G"].subgraph(g["members"][code]).copy()
        plan = seed_district(H, g["pop"], k, g["quotas"][code], g["tolerance"], random.Random(base_seed + g["num"][code]),
                             int(sp.get("max_attempts", 300)), int(sp.get("trees_per_cut", 20)),
                             region=g["region"], surcharge=g["surcharge"], town=g["town"],
                             town_surcharge=g["town_surcharge"])
        for r in check_plan(H, g["pop"], plan, g["quotas"][code], g["tolerance"]):
            if not (r["legal"] and r["contiguous"]):
                raise AssertionError(f"Seed seat {code}-{r['seat']} is not legal: {r}")
            seat_rows.append({"scenario_id": scenario["id"], "district_code": code, "seat_id": f"{code}-{r['seat']:02d}",
                              **{k2: v for k2, v in r.items() if k2 != "seat"}})
        assign += [(scenario["id"], code, n, f"{code}-{s:02d}") for n, s in plan.items()]
    a = pd.DataFrame(assign, columns=["scenario_id", "district_code", "node_id", "seat_id"])
    seats_df = pd.DataFrame(seat_rows)
    if len(seats_df) != g["seats_ac"] or seats_df["population"].sum() != g["population"]:
        raise AssertionError("Seed maps do not cover every seat / person")
    run.write_table("seed_assignment", a)
    run.write_table("seed_seats", seats_df)


def ensemble_jobs(cfg: Config, g: dict, steps: int | None = None, chains: int | None = None) -> list[dict]:
    e = cfg.model.get("ensemble", {})
    sc = dict(zip(g["nodes"]["node_id"], g["nodes"]["sc_population"])) if "sc_population" in g["nodes"] else {}
    st = dict(zip(g["nodes"]["node_id"], g["nodes"]["st_population"])) if "st_population" in g["nodes"] else {}
    jobs = []
    for code, k in sorted(g["seats"].items(), key=lambda kv: -len(g["members"][kv[0]])):
        nodes = g["members"][code]
        H = g["G"].subgraph(nodes)
        jobs.append({"district": code, "nodes": nodes, "edges": list(H.edges),
                     "pop": {n: g["pop"][n] for n in nodes}, "seats": k, "quota": g["quotas"][code],
                     "tolerance": g["tolerance"], "steps": int(steps or e.get("steps", 10000)),
                     "thin": int(e.get("thin", 10)), "burn_in": float(e.get("burn_in", 0.1)),
                     "keep": int(e.get("maps_kept_per_district", 1000)), "chains": int(chains or e.get("chains", 4)),
                     "trees_per_step": int(e.get("trees_per_step", 10)), "seed": int(cfg.model.get("seed", 42)),
                     "seed_plan": {"max_attempts": int(cfg.model.get("seed_plan", {}).get("max_attempts", 300)),
                                   "trees_per_cut": int(cfg.model.get("seed_plan", {}).get("trees_per_cut", 20))},
                     "extra": {"sc": {n: sc.get(n, 0) for n in nodes}, "st": {n: st.get(n, 0) for n in nodes}},
                     "region": {n: g["region"][n] for n in nodes} if g.get("region") else None,
                     "surcharge": float(g.get("surcharge", 0.0)),
                     "mandal_cut_search": str(e.get("mandal_cut_search", "all_trees")),
                     **({"town": {n: g["town"][n] for n in nodes if n in g["town"]},
                         "town_surcharge": float(g["town_surcharge"])} if g.get("town") else {})})
    return jobs


def run_jobs(cfg: Config, jobs: list[dict]) -> list[dict]:
    """One process per district (config ensemble.parallel_workers; 'auto' = CPU cores - 1)."""
    import multiprocessing as mp
    import os

    from .ensemble import run_district

    w = cfg.model.get("ensemble", {}).get("parallel_workers", "auto")
    workers = max(1, (os.cpu_count() or 2) - 1) if w == "auto" else int(w)
    import sys
    import time

    t0, out = time.time(), []

    def tick(r):                       # a line per finished district, so a long run never looks stuck
        out.append(r)
        print(f"  district {r['district']} done ({len(out)}/{len(jobs)}, {time.time() - t0:.0f}s so far)",
              file=sys.stderr, flush=True)

    print(f"Running {len(jobs)} districts on {min(workers, len(jobs))} workers - "
          "this takes a few minutes; please don't press Control+C", file=sys.stderr, flush=True)
    if workers == 1 or len(jobs) == 1:
        for j in jobs:
            tick(run_district(j))
        return out
    with mp.get_context("spawn").Pool(min(workers, len(jobs))) as pool:
        for r in pool.imap_unordered(run_district, jobs, chunksize=1):
            tick(r)
    return sorted(out, key=lambda r: str(r["district"]))


def stage_ensemble(cfg: Config, scenario: dict, run: Run, df: pd.DataFrame) -> None:
    """T3.2: thousands of legal maps per district by ReCom (MVP ensemble scenarios only; config model.ensemble).

    Writes ensemble_assignment (district, map_no, chain, step, node_id, seat), ensemble_stats (every kept step:
    cut edges, population spread, highest SC / ST seat share) and ensemble_diagnostics (R-hat per statistic,
    acceptance rate, runtime). Statewide map m = map m of every district (districts are independent).
    """
    mvp = {s["id"] for s in cfg.model.get("mvp_ensemble_scenarios", [])}
    if scenario["id"] not in mvp:
        raise ValueError(f"Ensemble runs only for config mvp_ensemble_scenarios {sorted(mvp)} (compute budget)")
    g = district_graphs(cfg, scenario, run, df)
    results = run_jobs(cfg, ensemble_jobs(cfg, g))
    maps = pd.DataFrame([m for r in results for m in r["maps"]],
                        columns=["district_code", "map_no", "chain", "step", "node_id", "seat"])
    maps.insert(0, "scenario_id", scenario["id"])
    stats = pd.DataFrame([s for r in results for s in r["stats"]])
    diag = pd.DataFrame([d for r in results for d in r["diagnostics"]])
    runs = pd.DataFrame([{"district_code": r["district"], "nodes": r["nodes"], "seconds": round(r["seconds"], 1),
                          "steps_per_second": round(r["steps_per_second"], 1), "acceptance": round(r["acceptance"], 4)}
                         for r in results])
    rmax = float(cfg.model.get("ensemble", {}).get("rhat_max", 1.05))
    diag["converged"] = diag["rhat"] <= rmax
    run.write_table("ensemble_assignment", maps)
    run.write_table("ensemble_stats", stats)
    run.write_table("ensemble_diagnostics", diag)
    run.write_table("ensemble_runtime", runs)


def stage_pc_grouping(cfg: Config, scenario: dict, run: Run, df: pd.DataFrame) -> None:
    """T3.3: group every ensemble map's ACs into PCs (F6 sizes, pc_tolerance, contiguous, may cross districts).

    Reads the latest successful `ensemble` run for the scenario and silver graph_nodes / graph_edges.
    Writes pc_assignment (map_no, ac_id -> pc_no) and pc_summary (per PC: ACs, population, deviation, districts).
    """
    from .allocation import pc_composition
    from .pc import ac_graph
    from .store import latest_successful_run

    g = district_graphs(cfg, scenario, run, df)
    ens = latest_successful_run(run.data_dir, stage="ensemble", scenario=scenario["id"])
    if ens is None:
        raise FileNotFoundError(f"No successful ensemble run for '{scenario['id']}'. Run `--stage ensemble` first.")
    path = run.data_dir / "gold" / "runs" / ens["run_id"] / "ensemble_assignment.parquet"
    run.add_input(path)
    maps = pd.read_parquet(path)
    _, n_pc = seat_totals(cfg, scenario)
    sizes = pc_composition(g["seats_ac"], n_pc, tuple(cfg.rule("ac_per_pc_allowed")))
    pc_quota = g["population"] / n_pc
    tol = float(cfg.rule("pc_tolerance"))
    gp = cfg.model.get("pc_grouping", {})
    base_seed = int(cfg.model.get("seed", 42))
    district_of = {}
    assign, summary = [], []
    nodes = g["nodes"]
    old_of_node = (dict(zip(nodes["node_id"], nodes["pc_2008_source_no"].astype(str)))
                   if "pc_2008_source_no" in nodes else {})
    xy = (dict(zip(nodes["node_id"], zip(nodes["x"], nodes["y"]))) if {"x", "y"} <= set(nodes.columns) else {})
    d_sur = float(cfg.rule("pc_district_preference")) if "pc_district_preference" in cfg.rules else 0.0
    o_sur = float(cfg.rule("pc_continuity_2008")) if "pc_continuity_2008" in cfg.rules else 0.0
    jobs = []
    for m, mm in maps.groupby("map_no"):          # cheap per-map prep here; the grouping itself runs in parallel
        ac_id = mm["district_code"].astype(str) + "-" + mm["seat"].astype(int).map(lambda x: f"{x:02d}")
        plan = dict(zip(mm["node_id"], ac_id))
        district_of.update(dict(zip(ac_id, mm["district_code"])))
        A, ac_pop = ac_graph(g["G"], plan, g["pop"])
        old_pc = {}
        if old_of_node and o_sur:                 # each AC -> the 2008 Lok Sabha seat holding most of its people
            acc: dict = {}
            for n, a in plan.items():
                k = (a, old_of_node.get(n))
                acc[k] = acc.get(k, 0) + g["pop"].get(n, 0)
            for (a, o), v in sorted(acc.items(), key=lambda kv: kv[1]):
                old_pc[a] = o
        cen: dict = {}                            # population-weighted centre of each AC (for numbering)
        for n, a in plan.items():
            w = g["pop"].get(n, 0)
            if n in xy and w:
                c = cen.setdefault(a, [0.0, 0.0, 0.0])
                c[0] += xy[n][0] * w
                c[1] += xy[n][1] * w
                c[2] += w
        jobs.append({"map_no": int(m), "nodes": list(A.nodes), "edges": list(A.edges), "ac_pop": ac_pop,
                     "sizes": sizes, "pc_quota": pc_quota, "tol": tol, "seed": base_seed + int(m),
                     "max_attempts": int(gp.get("max_attempts", 300)), "trees_per_cut": int(gp.get("trees_per_cut", 50)),
                     "district": {a: district_of[a] for a in A.nodes}, "d_sur": d_sur, "old_pc": old_pc or None,
                     "o_sur": o_sur, "cen": cen})
    for r_ in sorted(_run_pc_jobs(cfg, jobs), key=lambda r: r["map_no"]):
        m, pcs = r_["map_no"], r_["pcs"]
        for r in r_["checks"]:
            ds = sorted({str(district_of[a]) for a, p in pcs.items() if p == r["pc"]})
            summary.append({"scenario_id": scenario["id"], "map_no": int(m), "pc_no": r["pc"], "acs": r["acs"],
                            "population": r["population"], "deviation": r["deviation"],
                            "districts": len(ds), "district_codes": ";".join(ds)})
        assign += [(scenario["id"], int(m), a, district_of[a], p) for a, p in pcs.items()]
    run.write_table("pc_assignment", pd.DataFrame(assign, columns=["scenario_id", "map_no", "ac_id", "district_code",
                                                                     "pc_no"]))
    run.write_table("pc_summary", pd.DataFrame(summary))


def pc_group_map(job: dict) -> dict:
    """One map's Lok Sabha grouping (worker for stage_pc_grouping): group, number north to south, check."""
    import random

    import networkx as nx

    from .pc import check_pcs, group_pcs
    A = nx.Graph()
    A.add_nodes_from(job["nodes"])
    A.add_edges_from(job["edges"])
    pcs = group_pcs(A, job["ac_pop"], job["sizes"], job["pc_quota"], job["tol"], random.Random(job["seed"]),
                    job["max_attempts"], job["trees_per_cut"], district=job["district"],
                    district_surcharge=job["d_sur"], old_pc=job["old_pc"], old_pc_surcharge=job["o_sur"])
    if job["cen"]:                                # number seats north to south, zig-zag in bands (2008 practice)
        cen: dict = {}
        for a, c in job["cen"].items():
            t = cen.setdefault(pcs[a], [0.0, 0.0, 0.0])
            for i in range(3):
                t[i] += c[i]
        pts = {p_: (c[0] / c[2], c[1] / c[2]) for p_, c in cen.items() if c[2]}
        band = lambda y: int((19.5 - y) // 0.75)                 # ~80 km latitude bands from the north
        order = sorted(pts, key=lambda p_: (band(pts[p_][1]),
                                            -pts[p_][0] if band(pts[p_][1]) % 2 == 0 else pts[p_][0]))
        renum = {old: i + 1 for i, old in enumerate(order)}
        pcs = {a: renum.get(p_, p_) for a, p_ in pcs.items()}
    checks = check_pcs(A, job["ac_pop"], pcs, job["pc_quota"], job["tol"], job["sizes"])
    for r in checks:
        if not (r["legal"] and r["contiguous"]):
            raise AssertionError(f"Map {job['map_no']}: PC {r['pc']} is not legal: {r}")
    return {"map_no": job["map_no"], "pcs": pcs, "checks": checks}


def _run_pc_jobs(cfg: Config, jobs: list[dict]) -> list[dict]:
    """Group every map's ACs into PCs, one process per map (config ensemble.parallel_workers), with progress lines."""
    import multiprocessing as mp
    import os
    import sys
    import time

    w = cfg.model.get("ensemble", {}).get("parallel_workers", "auto")
    workers = max(1, (os.cpu_count() or 2) - 1) if w == "auto" else int(w)
    t0, out = time.time(), []
    step = max(1, len(jobs) // 10)

    def tick(r):
        out.append(r)
        if len(out) % step == 0 or len(out) == len(jobs):
            print(f"  maps grouped {len(out)}/{len(jobs)} ({time.time() - t0:.0f}s so far)", file=sys.stderr, flush=True)

    print(f"Grouping {len(jobs)} maps into Lok Sabha seats on {min(workers, len(jobs))} workers - "
          "please don't press Control+C", file=sys.stderr, flush=True)
    if workers == 1 or len(jobs) <= 1:
        for j in jobs:
            tick(pc_group_map(j))
        return out
    with mp.get_context("spawn").Pool(min(workers, len(jobs))) as pool:
        for r in pool.imap_unordered(pc_group_map, jobs, chunksize=1):
            tick(r)
    return out


def stage_reservation(cfg: Config, scenario: dict, run: Run, df: pd.DataFrame) -> None:
    """T3.5: F7-F8 reservation on every ensemble map, for ACs and for PCs.

    Reads the latest successful `pc_grouping` run for the scenario and the ensemble run it was built from.
    Writes ensemble_maps (per map, per AC: PC, population, deviation, SC/ST share, category, women's-seat chance),
    pc_reservation (per map, per PC), reservation_counts (seats + women's seats per category and level) and
    reservation_district_range (per district and category: mean, p05, p95 of reserved ACs across maps).
    """
    import numpy as np

    from .reservation import reservation_plan, reserve_table
    from .store import latest_successful_run

    g = district_graphs(cfg, scenario, run, df)
    pcr = latest_successful_run(run.data_dir, stage="pc_grouping", scenario=scenario["id"])
    if pcr is None:
        raise FileNotFoundError(f"No successful pc_grouping run for '{scenario['id']}'. Run `--stage pc_grouping` first.")
    ens_paths = [_local_run_file(run.data_dir, i["path"]) for i in pcr["inputs"]
                 if i["path"].endswith("ensemble_assignment.parquet")]
    if not ens_paths:
        raise FileNotFoundError(f"pc_grouping run {pcr['run_id']} does not record its ensemble input")
    pc_path = run.data_dir / "gold" / "runs" / pcr["run_id"] / "pc_assignment.parquet"
    for p in (ens_paths[0], pc_path):
        run.add_input(p)
    maps, pcs = pd.read_parquet(ens_paths[0]), pd.read_parquet(pc_path)
    nodes = g["nodes"].set_index("node_id")[["total_population", "sc_population", "st_population"]]
    tot = nodes.sum()
    women = float(cfg.rule("women_share"))
    n_pc = int(pcs.groupby("map_no").pc_no.nunique().iloc[0])
    wround = str(cfg.rule("women_rounding")) if "women_rounding" in cfg.rules else "total_then_categories"
    plan_ac = reservation_plan(tot.total_population, tot.sc_population, tot.st_population, g["seats_ac"], women, wround)
    plan_pc = reservation_plan(tot.total_population, tot.sc_population, tot.st_population, n_pc, women, wround)
    ac_order, ac_spread = cfg.rule("reservation_order"), bool(cfg.rule("sc_district_spread"))
    pc_order, pc_spread = cfg.rule("pc_reservation_order"), bool(cfg.rule("pc_sc_district_spread"))
    ac_rows, pc_rows = [], []
    for m, mm in maps.groupby("map_no"):
        mm = mm.join(nodes, on="node_id")
        mm["seat_id"] = mm["district_code"].astype(str) + "-" + mm["seat"].astype(int).map(lambda x: f"{x:02d}")
        ac = mm.groupby("seat_id").agg(district=("district_code", "first"), population=("total_population", "sum"),
                                       sc=("sc_population", "sum"), st=("st_population", "sum")).reset_index()
        ac = reserve_table(ac, plan_ac["counts"]["SC"], plan_ac["counts"]["ST"], ac_order, ac_spread)
        ac = ac.merge(pcs[pcs.map_no == m][["ac_id", "pc_no"]], left_on="seat_id", right_on="ac_id", how="left")
        if ac["pc_no"].isna().any():
            raise AssertionError(f"Map {m}: ACs missing from pc_assignment (re-run pc_grouping)")
        pc = ac.groupby("pc_no").agg(population=("population", "sum"), sc=("sc", "sum"), st=("st", "sum"),
                                     acs=("seat_id", "size"), districts=("district", "nunique")).reset_index()
        # DA 2026 s.9(1)(c): a PC counts in its main district (most of its people) so SC PCs can be spread
        main = (ac.groupby(["pc_no", "district"])["population"].sum().reset_index()
                .sort_values(["pc_no", "population", "district"], ascending=[True, False, True])
                .drop_duplicates("pc_no").set_index("pc_no")["district"])
        pc["seat_id"], pc["district"] = pc["pc_no"], pc["pc_no"].map(main).astype(str)
        pc = reserve_table(pc, plan_pc["counts"]["SC"], plan_pc["counts"]["ST"], pc_order, pc_spread)
        ac["map_no"], pc["map_no"] = int(m), int(m)
        ac_rows.append(ac)
        pc_rows.append(pc)
    ac = pd.concat(ac_rows, ignore_index=True)
    pc = pd.concat(pc_rows, ignore_index=True)
    ac["deviation"] = ac["population"] / g["quota"] - 1                 # always against the state average seat
    ac["deviation_basis"] = ac["population"] / ac["district"].map(g["quotas"]) - 1   # against what the limit uses
    pc["deviation"] = pc["population"] / (g["population"] / n_pc) - 1
    ac["women_probability"] = ac["category"].map(plan_ac["women_probability"])
    pc["women_probability"] = pc["category"].map(plan_pc["women_probability"])
    for t, plan in ((ac, plan_ac), (pc, plan_pc)):
        got = t.groupby(["map_no", "category"]).size().unstack(fill_value=0)
        for c, n in plan["counts"].items():
            if not (got.get(c, 0) == n).all():
                raise AssertionError(f"Reserved {c} seats per map differ from {n}")
    ac.insert(0, "scenario_id", scenario["id"])
    pc.insert(0, "scenario_id", scenario["id"])
    run.write_table("ensemble_maps", ac[["scenario_id", "map_no", "seat_id", "district", "pc_no", "population",
                                         "deviation", "deviation_basis", "sc_share", "st_share", "category", "women_probability"]]
                    .rename(columns={"seat_id": "ac_id", "district": "district_code"}))
    run.write_table("pc_reservation", pc[["scenario_id", "map_no", "pc_no", "acs", "districts", "population",
                                          "deviation", "sc_share", "st_share", "category", "women_probability"]])
    counts = [{"scenario_id": scenario["id"], "level": lvl, "category": c, "seats": n, "women_seats": plan["women"][c],
               "state_share": {"SC": plan["sc_share"], "ST": plan["st_share"]}.get(c)}
              for lvl, plan in (("AC", plan_ac), ("PC", plan_pc)) for c, n in plan["counts"].items()]
    run.write_table("reservation_counts", pd.DataFrame(counts))
    per = ac.groupby(["map_no", "district", "category"]).size().unstack(fill_value=0)
    per = per.reindex(columns=["SC", "ST", "GEN"], fill_value=0).stack().rename("seats").reset_index()
    rng = per.groupby(["district", "category"])["seats"].agg(
        mean="mean", p05=lambda x: float(np.percentile(x, 5)), p95=lambda x: float(np.percentile(x, 95)),
        p_at_least_one=lambda x: float((x > 0).mean())).reset_index()
    rng.insert(0, "scenario_id", scenario["id"])
    run.write_table("reservation_district_range", rng.rename(columns={"district": "district_code"}))


def stage_mandals(cfg: Config, scenario: dict, run: Run, df: pd.DataFrame) -> None:
    """T6.2 support: how mandals fall into seats on every map (see mandals.py). Needs a reservation run.

    Reads the latest successful `reservation` run (ensemble_maps: AC categories) and the ensemble run it was built
    from, silver graph_nodes, and mandal names from silver census2011_village_pca when present.
    """
    from . import mandals as M
    from .store import latest_successful_run

    silver = silver_dir(run.data_dir, scenario)
    res = latest_successful_run(run.data_dir, stage="reservation", scenario=scenario["id"])
    if res is None:
        raise FileNotFoundError(f"No successful reservation run for '{scenario['id']}'. Run `--stage reservation` first.")
    ens_paths = [_local_run_file(run.data_dir, i["path"]) for i in res["inputs"]
                 if i["path"].endswith("ensemble_assignment.parquet")]
    if not ens_paths:
        raise FileNotFoundError(f"reservation run {res['run_id']} does not record its ensemble input")
    cat_path = run.data_dir / "gold" / "runs" / res["run_id"] / "ensemble_maps.parquet"
    node_path = silver / "graph_nodes.parquet"
    for p in (ens_paths[0], cat_path, node_path):
        run.add_input(p)
    assign = pd.read_parquet(ens_paths[0])
    category = pd.read_parquet(cat_path)[["map_no", "ac_id", "category"]]
    nodes = pd.read_parquet(node_path)
    nodes["mandal_2011_code"] = nodes["mandal_2011_code"].astype(str).str.zfill(5)
    info = (nodes.groupby("mandal_2011_code").agg(population=("total_population", "sum"),
                                                  sc=("sc_population", "sum"), st=("st_population", "sum"),
                                                  district_name=("district_current", "first"))
            .reset_index().rename(columns={"mandal_2011_code": "mandal_code"}))
    names_path = silver / "census2011_village_pca.parquet"
    if names_path.exists():
        run.add_input(names_path)
        v = pd.read_parquet(names_path, columns=["mandal_2011_code", "mandal_2011"])
        v["mandal_2011_code"] = v["mandal_2011_code"].astype(str).str.zfill(5)
        names = v.drop_duplicates("mandal_2011_code").set_index("mandal_2011_code")["mandal_2011"]
        info["mandal_name"] = info["mandal_code"].map(names)
    else:
        info["mandal_name"] = None
    info["mandal_name"] = info["mandal_name"].fillna(info["mandal_code"])

    chunks, mss = [], []
    for _, part in assign.groupby(assign["map_no"] // 100):          # bounded memory: 100 maps at a time
        am = M.ac_mandals(part, nodes)
        chunks.append(am)
        mss.append(M.main_seats(am))
    am, ms = pd.concat(chunks, ignore_index=True), pd.concat(mss, ignore_index=True)
    total = int(nodes["total_population"].sum())
    if not am.groupby("map_no")["population"].sum().eq(total).all():
        raise AssertionError("Mandal pieces do not add up to the state population on every map")
    sid = scenario["id"]
    run.write_table("ac_mandals", am.assign(scenario_id=sid))
    run.write_table("mandal_seats", M.mandal_seats(ms, category, info).assign(scenario_id=sid))
    pairs = M.mandal_pairs(ms)
    run.write_table("mandal_pairs", pairs.assign(scenario_id=sid))

    # the map to show and the chances per seat, both weighted by the Commission's guidelines (sop_weighting)
    names = dict(zip(info["mandal_code"], info["mandal_name"]))
    cat_full = pd.read_parquet(cat_path)
    cat_cols = [c for c in ("map_no", "ac_id", "category", "pc_no", "deviation", "sc_share", "st_share")
                if c in cat_full.columns]
    weights = None
    epath = silver / "graph_edges.parquet"
    if epath.exists():
        run.add_input(epath)
        dev = cat_full[["map_no", "ac_id", "deviation"]].assign(
            district_code=cat_full["ac_id"].str.rsplit("-", n=1).str[0]) if "deviation" in cat_full.columns else \
            pd.DataFrame(columns=["map_no", "ac_id", "deviation", "district_code"])
        weights = M.sop_map_weights(assign, nodes, pd.read_parquet(epath, columns=["node_a", "node_b"]), dev,
                                    float(scenario.get("tolerance", cfg.rule("tolerance"))),
                                    cfg.raw.get("sop_weighting", {}))
        run.write_table("map_sop_weights", weights.assign(scenario_id=sid))
    share = float(cfg.rule("set_member_share")) if "set_member_share" in cfg.rules else 0.10
    rep = M.likely_map(am, weights, share) if weights is not None else M.representative_maps(ms, pairs)
    pred = M.predicted_seats(am, ms, rep, cat_full[cat_cols], names)
    track = M.seat_track(pred, assign, nodes)
    on_shown = track.merge(pred[["ac_id", "map_no"]], on=["ac_id", "map_no"])
    shown_sets = M.seat_members(on_shown, am, share).groupby("ac_id")[["mandal_code", "part"]].apply(M.set_key)
    pred["shown_set"] = pred["ac_id"].map(shown_sets)
    pred["core_node"] = pred["ac_id"].map(track.drop_duplicates("ac_id").set_index("ac_id")["core_node"])
    if "category" in cat_full.columns:
        pred = pred.merge(M.reservation_odds(track, cat_full[["map_no", "ac_id", "category"]]), on="ac_id", how="left")
    cat3 = cat_full[["map_no", "ac_id", "category"]] if "category" in cat_full.columns else None
    combos_all = M.seat_combos(track, am, top=10_000, weights=weights, min_share=share, cat=cat3)
    own = combos_all.merge(pred[["ac_id", "shown_set"]].rename(columns={"shown_set": "mandal_codes"}),
                           on=["ac_id", "mandal_codes"])[["ac_id", "maps", "p", "p_sop"]]
    pred = pred.drop(columns=[c for c in ("maps_with_grouping", "p_grouping") if c in pred.columns]).merge(
        own.rename(columns={"maps": "maps_with_grouping", "p": "p_grouping", "p_sop": "p_grouping_sop"}),
        on="ac_id", how="left")                  # same definition as the options list (mandal sets, >=10% rule)
    run.write_table("predicted_seats", pred.assign(scenario_id=sid))
    odds, sizes = M.seat_mandal_odds(track, am, weights)
    odds["district_code"] = odds["ac_id"].str.rsplit("-", n=1).str[0]
    sizes["district_code"] = sizes["ac_id"].str.rsplit("-", n=1).str[0]
    run.write_table("seat_mandal_odds", odds.assign(scenario_id=sid))
    run.write_table("seat_size_odds", sizes.assign(scenario_id=sid))
    if "pc_no" in cat_full.columns and "pc_no" in pred.columns:       # possible mandals / Assembly seats per Lok Sabha seat
        pmo, pao = M.pc_mandal_odds(pred, track, am, cat_full[["map_no", "ac_id", "pc_no"]], weights,
                                    min_share=share, assign=assign, nodes=nodes)
        run.write_table("pc_mandal_odds", pmo.assign(scenario_id=sid))
        run.write_table("pc_ac_odds", pao.assign(scenario_id=sid))
    shown_opt = combos_all.merge(pred[["ac_id", "shown_set"]].rename(columns={"shown_set": "mandal_codes"}),
                                 on=["ac_id", "mandal_codes"])
    combos = pd.concat([combos_all[combos_all["option"] <= 10], shown_opt[shown_opt["option"] > 10]],
                       ignore_index=True).drop_duplicates(["ac_id", "option"])
    combos["district_code"] = combos["ac_id"].str.rsplit("-", n=1).str[0]
    run.write_table("seat_combos", combos.assign(scenario_id=sid))
    run.write_table("district_sets", M.district_sets(am, weights, share, cat=cat3).assign(scenario_id=sid))   # F19
    pm = ms.merge(rep[["district_code", "map_no"]], on=["district_code", "map_no"])
    pm = pm.merge(am[["map_no", "ac_id", "mandal_code", "share_of_mandal"]], on=["map_no", "ac_id", "mandal_code"])
    run.write_table("predicted_mandals", pm[["district_code", "mandal_code", "ac_id", "seats", "share_of_mandal"]]
                    .rename(columns={"ac_id": "predicted_seat", "seats": "seats_touched",
                                     "share_of_mandal": "share_in_predicted_seat"}).assign(scenario_id=sid))
    # map page: each block's predicted seat, and where each 2008 constituency's people move
    ns = M.node_seats(assign, rep)
    run.write_table("predicted_node_seat", ns.assign(scenario_id=sid))
    ac_path = silver / "ac_2008.parquet"
    ac_names = {}
    if ac_path.exists():
        acs = pd.read_parquet(ac_path)
        ac_names = dict(zip(acs["ac_2008_no"].astype(int), acs["ac_name"].astype(str)))
    city_of = {}
    wpath = silver / "census_ward_node.parquet"
    if wpath.exists() and names_path.exists():
        wn = pd.read_parquet(wpath, columns=["node_id", "parent_unit_id"])
        towns = pd.read_parquet(names_path, columns=["unit_id", "village_town_name"]).set_index("unit_id")
        city_of = dict(zip(wn["node_id"], wn["parent_unit_id"].map(towns["village_town_name"])))
    if "ac_2008_no" in nodes.columns:            # today's constituency of each block (from --ingest-boundaries)
        run.write_table("current_to_new", M.current_to_new(ns, nodes, names, ac_names, city_of).assign(scenario_id=sid))
    else:
        print("current_to_new skipped: graph_nodes has no ac_2008_no (re-run --ingest-boundaries)", file=sys.stderr)
    bpath = silver / "map_node_borders.parquet"
    if bpath.exists():
        run.add_input(bpath)
        run.write_table("predicted_seat_lines", M.seat_lines(pd.read_parquet(bpath), ns).assign(scenario_id=sid))

    mv_path = silver / "mandal_votes.parquet"
    if mv_path.exists():
        run.add_input(mv_path)
        mv = pd.read_parquet(mv_path)
        mv["mandal_code"] = mv["mandal_code"].astype(str).str.zfill(5)
        if "election" not in mv.columns:          # older single-election files: Assembly
            mv["election"] = "Assembly"
        parties = cfg.raw.get("party_columns", ["TDP", "YSRCP", "JSP", "BJP", "INC"])
        vq = cfg.raw.get("vote_quality", {})
        blocs = {b: m for b, m in vq.get("show_blocs", {}).items()}
        together = cfg.raw.get("alliance_contested_together", {})
        adults = am.groupby(["map_no", "mandal_code"])["adults"].sum().groupby("mandal_code").mean()
        located = M.located_by_year(mv)
        mv = M.prepare_votes(mv, parties, blocs, together, adults, float(vq.get("min_mandal_coverage", 0.0)))
        cols = parties + list(blocs)
        sv = M.seat_votes(am, mv, cols, float(vq.get("min_seat_coverage", 0.0)),
                          float(vq.get("min_contested_share", 0.0)))
        run.write_table("predicted_seat_votes", M.predicted_seat_votes(sv, pred, ms, cols, track).assign(scenario_id=sid))
        mrec = M.party_record(mv, ["mandal_code"], parties, blocs, float(vq.get("close_margin", 0.01)))
        cov = mv.pivot_table(index=["mandal_code", "election"], columns="year", values="coverage", aggfunc="first")
        cov.columns = [f"coverage_{c}" for c in cov.columns]
        mrec = mrec.merge(cov.reset_index(), on=["mandal_code", "election"], how="left")
        mrec = mrec.merge(info[["mandal_code", "mandal_name"]], on="mandal_code", how="left")
        mrec = mrec.merge(located, on=["mandal_code", "election"], how="left")
        dcode = nodes.groupby("mandal_2011_code")["district_code"].first()
        mrec["district_code"] = mrec["mandal_code"].map(dcode).map(lambda c: f"LGD-{c}" if pd.notna(c) else None)
        run.write_table("mandal_record", mrec.assign(scenario_id=sid))
        on_rep = sv.merge(pred[["map_no", "ac_id", "district_code"]], on=["map_no", "ac_id"])
        run.write_table("predicted_seat_record",
                        M.party_record(on_rep, ["district_code", "ac_id"], parties, blocs,
                                       float(vq.get("close_margin", 0.01))).assign(scenario_id=sid))
    ov = M.district_overview(am, ms, category)
    dn = nodes.groupby("district_code").agg(district_name=("district_current", "first"),
                                            population=("total_population", "sum")).reset_index()
    dn["district_code"] = dn["district_code"].map(lambda c: str(c) if str(c).startswith("LGD-") else f"LGD-{c}")
    ov["district_code"] = ov["district_code"].astype(str)
    ov = ov.merge(dn, on="district_code", how="left")
    run.write_table("district_overview", ov.assign(scenario_id=sid))

    # F17 District probabilities: how each district's Assembly seats group into Lok Sabha seats across all maps
    if {"pc_no", "district_code"} <= set(cat_full.columns):
        from .district_probs import district_patterns
        short = (cfg.raw.get("dashboard", {}) or {}).get("short_names", {})
        dnames = {r.district_code: short.get(r.district_name, r.district_name) for r in dn.itertuples(index=False)}
        dp = district_patterns(cat_full[["map_no", "ac_id", "district_code", "pc_no"]], dnames)
        run.write_table("district_pc_patterns", dp["patterns"].assign(scenario_id=sid))
        run.write_table("district_pc_partners", dp["partners"].assign(scenario_id=sid))
        run.write_table("district_pc_counts", dp["counts"].assign(scenario_id=sid))

        # F18 district-level Lok Sabha plans: fewest two-district seats, every plan reaching it, balance, pairings
        if epath.exists():
            from .pc_plans import district_adjacency, summarise
            lgd = lambda c: str(c) if str(c).startswith("LGD-") else f"LGD-{c}"  # noqa: E731
            nd = nodes[["node_id", "district_code"]].assign(district_code=nodes["district_code"].map(lgd))
            adj = district_adjacency(nd, pd.read_parquet(epath, columns=["node_a", "node_b"]))
            m0 = cat_full[cat_full["map_no"] == cat_full["map_no"].min()]
            acs_d = m0.groupby("district_code").size().astype(int).to_dict()
            pop_d = nodes.assign(dc=nodes["district_code"].map(lgd)).groupby("dc")["total_population"].sum().to_dict()
            n_pc_ = max(1, m0["pc_no"].nunique())
            size = max(1, len(m0) // n_pc_)
            if len(m0) % n_pc_:                 # e.g. alt_263: Lok Sabha seats of 6 and 7 - not counted (yet)
                run.write_table("pc_plans_summary", pd.DataFrame([{
                    "fewest_shared": None, "plans": 0, "capped": False, "scenario_id": sid,
                    "reason": f"{len(m0)} Assembly seats are not a multiple of {n_pc_} Lok Sabha seats"}]))
                return
            plan = summarise({k: v for k, v in acs_d.items()}, {k: float(pop_d.get(k, 0)) for k in acs_d}, adj, size,
                             int(cfg.rule("plan_limit")), float(cfg.rule("pc_tolerance")),
                             float(cfg.rule("plan_tight")), bool(cfg.rule("plan_extra")))
            per_map = cat_full.groupby(["map_no", "pc_no"])["district_code"].nunique()
            shared = (per_map > 1).groupby("map_no").sum()
            within2 = (per_map <= 2).groupby("map_no").all()
            three = (per_map >= 3).groupby("map_no").sum()
            plan["summary"] = plan["summary"].assign(
                ens_shared_mean=float(shared.mean()), ens_shared_p05=float(shared.quantile(0.05)),
                ens_shared_p95=float(shared.quantile(0.95)), ens_maps=int(shared.size),
                ens_maps_max2=float(within2.mean()), ens_three_mean=float(three.mean()), size=size)
            for k_, v_ in plan.items():
                run.write_table(f"pc_plans_{k_}", v_.assign(scenario_id=sid))


def stage_benchmark(cfg: Config, scenario: dict, run: Run, df: pd.DataFrame) -> None:
    """F16: compare every ingested reference plan (`--ingest-plan`) with this model (see benchmark.py).

    Reads silver reference_plan_* tables, the latest successful `reservation` run (ensemble_maps, pc_reservation)
    and `mandals` run (ac_mandals, predicted_seats, mandal_seats, map_sop_weights), and silver graph_nodes.
    Writes benchmark_summary, benchmark_ac, benchmark_pc, benchmark_mandal, benchmark_district, benchmark_match
    (one block of rows per plan_id)."""
    from . import benchmark as B
    from .store import latest_successful_run

    silver = silver_dir(run.data_dir, scenario)
    plan_files = [silver / f"{t}.parquet" for t in B.SILVER_TABLES]
    if not all(p.exists() for p in plan_files):
        raise FileNotFoundError("No reference plan ingested. Run `delim --ingest-plan path/to/mapdata.json` first.")
    res = latest_successful_run(run.data_dir, stage="reservation", scenario=scenario["id"])
    man = latest_successful_run(run.data_dir, stage="mandals", scenario=scenario["id"])
    if res is None or man is None:
        raise FileNotFoundError(f"Needs successful reservation and mandals runs for '{scenario['id']}'.")
    gold = run.data_dir / "gold" / "runs"
    paths = {"ensemble_maps": gold / res["run_id"] / "ensemble_maps.parquet",
             "pc_reservation": gold / res["run_id"] / "pc_reservation.parquet",
             "ac_mandals": gold / man["run_id"] / "ac_mandals.parquet",
             "predicted_seats": gold / man["run_id"] / "predicted_seats.parquet",
             "mandal_seats": gold / man["run_id"] / "mandal_seats.parquet",
             "map_sop_weights": gold / man["run_id"] / "map_sop_weights.parquet",
             "graph_nodes": silver / "graph_nodes.parquet"}
    for p in [*plan_files, *(p for p in paths.values() if p.exists())]:
        run.add_input(p)
    t = {k: pd.read_parquet(p) for k, p in paths.items() if p.exists()}
    plans = {name: pd.read_parquet(p) for name, p in zip(B.SILVER_TABLES, plan_files)}
    nodes = t["graph_nodes"]
    names = nodes.groupby("district_code")["district_current"].first().to_dict()
    ours = t["mandal_seats"][["district_code", "mandal_code", "mandal_name", "district_name", "population"]]
    ac_total, pc_total = seat_totals(cfg, scenario)
    banks = cfg.rule("krishna_banks")
    north, south = {B.norm(x) for x in banks["north"]}, {B.norm(x) for x in banks["south"]}
    tol = float(scenario.get("tolerance", cfg.rule("tolerance")))
    from .reservation import reservation_plan
    tot = nodes[["total_population", "sc_population", "st_population"]].sum()
    women = float(cfg.rule("women_share"))
    r_ac = reservation_plan(tot.total_population, tot.sc_population, tot.st_population, ac_total, women)["counts"]
    r_pc = reservation_plan(tot.total_population, tot.sc_population, tot.st_population, pc_total, women)["counts"]
    targets = {"ac_total": ac_total, "pc_total": pc_total, "ac_sc": r_ac["SC"], "ac_st": r_ac["ST"],
               "pc_sc": r_pc["SC"], "pc_st": r_pc["ST"]}
    out: dict[str, list] = {}
    for pid in plans["reference_plans"]["plan_id"]:
        pick = lambda k: plans[k][plans[k]["plan_id"] == pid].drop(columns=["plan_id"])
        r = B.compare_plan(pid, pick("reference_plan_ac"), pick("reference_plan_pc"), pick("reference_plan_mandal_ac"),
                           ours, t["ensemble_maps"], t["pc_reservation"], t["ac_mandals"], t["predicted_seats"],
                           t.get("map_sop_weights"), names, ac_total, pc_total,
                           float(nodes["total_population"].sum()), tol, north, south,
                           float(cfg.rule("set_member_share")), cfg.rule("mandal_name_aliases"), targets)
        for k, v in r.items():
            out.setdefault(k, []).append(v)
    for k, v in out.items():
        run.write_table(k, pd.concat(v, ignore_index=True).assign(scenario_id=scenario["id"]))


def _local_run_file(data_dir: Path, recorded: str) -> str:
    """A gold run file recorded in a manifest. If it was recorded on another machine or under another path (the
    data folder moved or is mounted elsewhere), use the same run folder and file under this data_dir."""
    if Path(recorded).exists():
        return recorded
    from pathlib import PureWindowsPath
    rp = PureWindowsPath(recorded) if "\\" in recorded else Path(recorded)   # a Windows manifest read on Mac / Linux
    alt = Path(data_dir) / "gold" / "runs" / rp.parent.name / rp.name
    return str(alt) if alt.exists() else recorded


def stage_urban(cfg: Config, scenario: dict, run: Run, df: pd.DataFrame) -> None:
    """F20: urban / rural mix of the new seats. Needs a mandals run (shown map + seat tracking) and silver
    graph_nodes, census_unit_node and census2011_village_pca (Census 2011 Rural/Urban flag per village / town).

    Writes urban_seats (per seat of the shown map: urban share there and across maps, type, chance of each type)
    and urban_mix (per scope = state or district, per type: seats mean / p05 / p95 across maps, seats on the shown
    map, average people per seat and deviation, SC / ST seats). Population only (golden rule 2)."""
    from . import mandals as M
    from . import urban as U
    from .store import latest_successful_run

    silver = silver_dir(run.data_dir, scenario)
    need = {n: silver / f"{n}.parquet" for n in ("graph_nodes", "census_unit_node", "census2011_village_pca")}
    missing = [n for n, p in need.items() if not p.exists()]
    if missing:
        raise FileNotFoundError(f"Missing silver {missing}. Run `delim --ingest-census-village` and "
                                "`delim --ingest-boundaries` first.")
    res = latest_successful_run(run.data_dir, stage="reservation", scenario=scenario["id"])
    mrun = latest_successful_run(run.data_dir, stage="mandals", scenario=scenario["id"])
    if res is None or mrun is None:
        raise FileNotFoundError(f"Needs successful reservation and mandals runs for '{scenario['id']}'.")
    ens_paths = [_local_run_file(run.data_dir, i["path"]) for i in res["inputs"]
                 if i["path"].endswith("ensemble_assignment.parquet")]
    if not ens_paths:
        raise FileNotFoundError(f"reservation run {res['run_id']} does not record its ensemble input")
    gold = run.data_dir / "gold" / "runs"
    pred_path, cat_path = gold / mrun["run_id"] / "predicted_seats.parquet", gold / res["run_id"] / "ensemble_maps.parquet"
    for p in (ens_paths[0], pred_path, cat_path, *need.values()):
        run.add_input(p)
    nodes = pd.read_parquet(need["graph_nodes"])
    units = pd.read_parquet(need["census2011_village_pca"], columns=["unit_id", "rural_urban", "total_population"])
    if scenario.get("urban_basis") == "ulb":                   # F22: today's urban local bodies
        from .urban_now import apply_urban_basis
        upath = silver / "urban_now_unit.parquet"
        if not upath.exists():
            raise FileNotFoundError("urban_basis ulb needs silver urban_now_unit: run `delim --urban-now --geo ...`")
        run.add_input(upath)
        units = apply_urban_basis(units, pd.read_parquet(upath))
    urban = U.node_urban_population(nodes, pd.read_parquet(need["census_unit_node"]), units)
    pop = nodes.drop_duplicates("node_id").set_index("node_id")["total_population"].astype(float)
    census_urban = float(units.loc[units["rural_urban"].astype(str).str.strip().str.title() == "Urban",
                                   "total_population"].sum())
    gap = abs(float(urban.sum()) - census_urban) / max(census_urban, 1)
    if gap > 0.01:                       # town wards are re-counted from the ward tables; they should agree
        raise AssertionError(f"Urban people on the graph differ from the census by {gap:.1%}")
    rural_cut, urban_cut = float(cfg.rule("urban_rural_cut")), float(cfg.rule("urban_urban_cut"))

    assign = pd.read_parquet(ens_paths[0])
    per_map = pd.concat([U.map_seat_urban(part, pop, urban) for _, part in assign.groupby(assign["map_no"] // 100)],
                        ignore_index=True)
    pred = pd.read_parquet(pred_path)
    track = M.seat_track(pred, assign, nodes)
    seats = U.seat_urban(track, per_map, pred[["ac_id", "map_no"]], rural_cut, urban_cut)
    cats = pd.read_parquet(cat_path, columns=["map_no", "ac_id", "category"])
    shown = pred.assign(district_code=pred["ac_id"].str.rsplit("-", n=1).str[0]) \
        .drop_duplicates("district_code").set_index("district_code")["map_no"].astype(int).to_dict()
    mix = U.urban_mix(per_map, cats, rural_cut, urban_cut, shown)
    sid = scenario["id"]
    run.write_table("urban_seats", seats.assign(scenario_id=sid))
    run.write_table("urban_mix", mix.assign(scenario_id=sid))

    # F21: are cities kept together? (every scenario; ranges across maps)
    if (silver / "census_ward_node.parquet").exists() and "town_node_share" in cfg.rules:
        town, names = _town_lookup(cfg, run, nodes, scenario)
        ward = pd.read_parquet(silver / "census_ward_node.parquet")
        wtown = pd.Series(town).reindex(ward["node_id"])
        cities = set(wtown.dropna().astype(str))
        g = district_graphs(cfg, scenario, run, df)
        quota_of = {str(c): float(q) for c, q in g["quotas"].items()}
        state, city = U.map_city_metrics(assign, pop, pd.Series(town, dtype=object), cities, quota_of,
                                         float(g["tolerance"]), float(cfg.rule("city_seat_share")),
                                         "smallest_seat" if scenario.get("urban_basis") == "ulb" else "average_seat")
        st_sum, per_city = U.summarise_city(state, city, names)
        run.write_table("urban_cities", st_sum.assign(scenario_id=sid))
        run.write_table("urban_city_detail", per_city.assign(scenario_id=sid))


def stage_combos(cfg: Config, scenario: dict, run: Run, df: pd.DataFrame) -> None:
    """Seat combinations (requirements #4, #6): mandal_combos (each mandal's combinations: share of maps, sets,
    people), combo_votes (estimated past votes per combination, mean / 5th / 95th percentile over its maps, who came
    first and by how much) and combo_ac_overlap (present constituencies each combination overlaps). Reads the latest
    mandals run (ac_mandals, map_sop_weights), its ensemble assignment, silver graph_nodes and mandal_votes.
    No new simulation."""
    from . import combos as C
    from . import mandals as M
    from .store import latest_successful_run

    silver = silver_dir(run.data_dir, scenario)
    mrun = latest_successful_run(run.data_dir, stage="mandals", scenario=scenario["id"])
    if mrun is None:
        raise FileNotFoundError(f"Needs a successful mandals run for '{scenario['id']}'.")
    mdir = run.data_dir / "gold" / "runs" / mrun["run_id"]
    ens = [_local_run_file(run.data_dir, i["path"]) for i in mrun["inputs"]
           if i["path"].endswith("ensemble_assignment.parquet")]
    need = [mdir / "ac_mandals.parquet", silver / "graph_nodes.parquet"]
    missing = [str(p_) for p_ in need if not p_.exists()] + ([] if ens else ["ensemble_assignment (in the mandals run inputs)"])
    if missing:
        raise FileNotFoundError(f"Missing: {missing}")
    for p_ in need + [ens[0]]:
        run.add_input(p_)
    am = pd.read_parquet(mdir / "ac_mandals.parquet")
    am["mandal_code"] = am["mandal_code"].astype(str).str.zfill(5)
    wpath = mdir / "map_sop_weights.parquet"
    weights = pd.read_parquet(wpath) if wpath.exists() else None
    share = float(cfg.rule("set_member_share")) if "set_member_share" in cfg.rules else 0.10
    keep_share = float(cfg.rule("combo_min_share")) if "combo_min_share" in cfg.rules else 0.0
    groups = C.seat_groups(am, share)
    keep = C.keep_combos(groups, keep_share)
    sid = scenario["id"]
    run.write_table("mandal_combos", C.mandal_combos(groups, weights, keep_share).assign(scenario_id=sid))
    nodes = pd.read_parquet(silver / "graph_nodes.parquet")
    assign = pd.read_parquet(ens[0], columns=["map_no", "district_code", "node_id", "seat"])
    assign["node_id"] = assign["node_id"].astype(str)
    nodes["node_id"] = nodes["node_id"].astype(str)
    run.write_table("combo_ac_overlap", C.combo_ac_overlap(groups, assign, nodes, keep).assign(scenario_id=sid))

    mv_path = silver / "mandal_votes.parquet"
    if mv_path.exists():                       # same guards and sharing as the mandals stage (predicted_seat_votes)
        run.add_input(mv_path)
        mv = pd.read_parquet(mv_path)
        mv["mandal_code"] = mv["mandal_code"].astype(str).str.zfill(5)
        if "election" not in mv.columns:
            mv["election"] = "Assembly"
        parties = cfg.raw.get("party_columns", ["TDP", "YSRCP", "JSP", "BJP", "INC"])
        vq = cfg.raw.get("vote_quality", {})
        blocs = {b: m for b, m in vq.get("show_blocs", {}).items()}
        together = cfg.raw.get("alliance_contested_together", {})
        adults = am.groupby(["map_no", "mandal_code"])["adults"].sum().groupby("mandal_code").mean()
        mv = M.prepare_votes(mv, parties, blocs, together, adults, float(vq.get("min_mandal_coverage", 0.0)),
                             max_coverage=vq.get("max_mandal_coverage"))
        cols = parties + ["OTHER_PARTIES"] + list(blocs)
        sv = M.seat_votes(am, mv, [c for c in cols if c != "OTHER_PARTIES"], float(vq.get("min_seat_coverage", 0.0)),
                          float(vq.get("min_contested_share", 0.0)))
        if "OTHER_PARTIES" in sv and "share_OTHER_PARTIES" not in sv:
            sv["share_OTHER_PARTIES"] = sv["OTHER_PARTIES"] / sv["valid_votes"].where(sv["valid_votes"] > 0)
        run.write_table("combo_votes", C.combo_votes(groups, sv, cols, keep, blocs).assign(scenario_id=sid))


def stage_ur_sets(cfg: Config, scenario: dict, run: Run, df: pd.DataFrame) -> None:
    """TEST (2026-12-18): urban / rural sets (urban_sets.py) for the districts holding a mandal listed in rule
    urban_rural_split_mandals: the district sets again, with each listed mandal as an urban and a rural piece.
    Reads the latest mandals run (map_sop_weights, its ensemble assignment), the reservation run (SC / ST per map) and
    silver graph_nodes, census_unit_node, census2011_village_pca (+ urban_now_unit for urban_basis: ulb).
    Writes district_sets_ur and district_sets_urv (placements of each split mandal's parts per mandal set). No new
    simulation. Rule value 'auto': every mixed mandal that some map places differently (urban_sets.splittable)."""
    from . import urban_sets as UR
    from .store import latest_successful_run

    rule = cfg.rule("urban_rural_split_mandals") if "urban_rural_split_mandals" in cfg.rules else []
    auto = isinstance(rule, str) and rule.strip().lower() == "auto"
    split = [] if auto else [str(c).zfill(5) for c in rule]
    if not auto and not split:
        raise ValueError("Rule urban_rural_split_mandals is empty: nothing to split")
    silver = silver_dir(run.data_dir, scenario)
    mrun = latest_successful_run(run.data_dir, stage="mandals", scenario=scenario["id"])
    res = latest_successful_run(run.data_dir, stage="reservation", scenario=scenario["id"])
    if mrun is None or res is None:
        raise FileNotFoundError(f"Needs successful reservation and mandals runs for '{scenario['id']}'.")
    gold = run.data_dir / "gold" / "runs"
    mdir = gold / mrun["run_id"]
    ens = [_local_run_file(run.data_dir, i["path"]) for i in mrun["inputs"]
           if i["path"].endswith("ensemble_assignment.parquet")]
    need = [silver / "graph_nodes.parquet", silver / "census_unit_node.parquet",
            silver / "census2011_village_pca.parquet", mdir / "map_sop_weights.parquet",
            gold / res["run_id"] / "ensemble_maps.parquet"]
    ulb = scenario.get("urban_basis") == "ulb"
    if ulb:
        need.append(silver / "urban_now_unit.parquet")
    missing = [str(p_) for p_ in need if not p_.exists()] + ([] if ens else ["ensemble_assignment (mandals run inputs)"])
    if missing:
        raise FileNotFoundError(f"Missing: {missing}")
    for p_ in need + [ens[0]]:
        run.add_input(p_)
    nodes = pd.read_parquet(need[0])
    units = pd.read_parquet(need[2], columns=["unit_id", "rural_urban", "total_population"])
    if ulb:
        un = pd.read_parquet(need[-1], columns=["unit_id", "urban_now"])
        units = units.merge(un, on="unit_id", how="left")
        units["urban"] = units["urban_now"].fillna(False).astype(bool)
    else:
        units["urban"] = units["rural_urban"].eq("Urban")
    upop = UR.node_urban(nodes, units, pd.read_parquet(need[1]), "urban")
    assign = pd.read_parquet(ens[0], columns=["map_no", "district_code", "node_id", "seat"])
    weights = pd.read_parquet(need[3])
    cat = pd.read_parquet(need[4])[["map_no", "ac_id", "category"]]
    share = float(cfg.rule("set_member_share")) if "set_member_share" in cfg.rules else 0.10
    if auto:                            # every mixed mandal whose urban and rural parts are placed differently on a map
        split = UR.splittable(assign, nodes, upop, share)
    out = UR.urban_rural_sets(assign, nodes, upop, split, weights, share, cat=cat)
    out["split_mandals"] = ";".join(split)
    out["urban_basis"] = "today" if ulb else "census2011"
    run.write_table("district_sets_ur", out.assign(scenario_id=scenario["id"]))
    var = UR.piece_variants(assign, nodes, upop, split, weights, share)
    run.write_table("district_sets_urv", var.assign(scenario_id=scenario["id"], urban_basis=out["urban_basis"].iloc[0]
                                                     if len(out) else ("today" if ulb else "census2011")))


def stage_set_votes(cfg: Config, scenario: dict, run: Run, df: pd.DataFrame) -> None:
    """Past Assembly results (2014, 2019, 2024) on EVERY district set of the latest mandals run (set_votes.py), and how
    well the maps cover each district's sets (district_sets_coverage: Good-Turing coverage, Chao1, chain agreement):
    mandal votes moved onto each map's seats (a split mandal by its adults), a seat won by YSRCP or by TDP with its
    allies in the years they fought together (config alliance_contested_together); per set the seats each side would
    have won (mean, min, max over the set's maps), close seats (vote_quality.close_margin), per seat the share of the
    set's maps YSRCP wins, and the set's rank in its district by YSRCP's seats (the Divisions tab's YSRCP view).
    Reads the mandals run (its ensemble assignment, map_sop_weights), the reservation run (ensemble_maps), silver
    graph_nodes and mandal_votes. Writes district_sets_votes. No new simulation; display only."""
    import json

    from . import set_votes as SV
    from .store import latest_successful_run
    from .urban_sets import piece_table

    silver = silver_dir(run.data_dir, scenario)
    mrun = latest_successful_run(run.data_dir, stage="mandals", scenario=scenario["id"])
    res = latest_successful_run(run.data_dir, stage="reservation", scenario=scenario["id"])
    if mrun is None or res is None:
        raise FileNotFoundError(f"Needs successful reservation and mandals runs for '{scenario['id']}'.")
    gold = run.data_dir / "gold" / "runs"
    ens = [_local_run_file(run.data_dir, i["path"]) for i in mrun["inputs"]
           if i["path"].endswith("ensemble_assignment.parquet")]
    need = [silver / "graph_nodes.parquet", silver / "mandal_votes.parquet",
            gold / mrun["run_id"] / "map_sop_weights.parquet", gold / res["run_id"] / "ensemble_maps.parquet"]
    missing = [str(p_) for p_ in need if not p_.exists()] + ([] if ens else ["ensemble_assignment (mandals run inputs)"])
    if missing:
        raise FileNotFoundError(f"Missing: {missing}")
    for p_ in need + [ens[0]]:
        run.add_input(p_)
    nodes = pd.read_parquet(need[0])
    assign = pd.read_parquet(ens[0], columns=["map_no", "district_code", "node_id", "seat"])
    ally = [int(y) for y, v in (cfg.raw.get("alliance_contested_together", {}) or {}).items() if v]
    close = float((cfg.raw.get("vote_quality", {}) or {}).get("close_margin", 0.01))
    share = float(cfg.rule("set_member_share")) if "set_member_share" in cfg.rules else 0.10
    win = SV.seat_winners(SV.seat_votes(assign, nodes, pd.read_parquet(need[1])), ally)
    am = piece_table(assign, nodes, pd.Series(dtype=float), [])
    cat = pd.read_parquet(need[3])[["map_no", "ac_id", "category"]]
    out = SV.rank_sets(am, win, pd.read_parquet(need[2]), cat, share, close)
    out = out.rename(columns={"seats": "n_seats", "seats_json": "seats"})
    # how well the maps cover each district's sets (red-team review 2026-12-19): Good-Turing coverage, Chao1,
    # agreement between chains; the Divisions tab says "N sets seen in M maps" with these, never "N possible ways"
    from . import deep as DP
    chains = pd.read_parquet(ens[0], columns=["map_no", "district_code", "chain"]).drop_duplicates(["district_code", "map_no"])
    wt = pd.read_parquet(need[2])
    cov = []
    for dc, g_ in out.groupby("district_code"):
        key = pd.Series({int(m): int(r.option) for r in g_.itertuples(index=False) for m in json.loads(r.map_list)})
        ch = chains[chains["district_code"] == dc].set_index("map_no")["chain"]
        w_ = wt[wt["district_code"] == dc].set_index("map_no")["weight"]
        c = DP.coverage_report(key, ch.reindex(key.index), w_)
        c.update({"district_code": dc, "maps_needed_for_95": DP.chao1_needed_maps(key.value_counts().tolist()),
                  "stored_sets_p_sop": float(g_.nsmallest(20, "option")["p_sop"].sum())})
        cov.append(c)
    run.write_table("district_sets_coverage", pd.DataFrame(cov).assign(scenario_id=scenario["id"]))
    out = out.drop(columns=["map_list"])
    run.write_table("district_sets_votes", out.assign(scenario_id=scenario["id"], side_a="YSRCP",
                                                      side_b="TDP (+ JSP, BJP in " + ", ".join(map(str, ally)) + ")"))


def stage_deep(cfg: Config, scenario: dict, run: Run, df: pd.DataFrame) -> None:
    """Deep (full-length) ensemble for ONE district (`--district`, `--chains`, `--steps`; deep.py): many independent
    ReCom chains in parallel, every post-burn-in state kept (thinned by model.ensemble.deep_thin). Writes
    deep_assignment (map_no, chain, step, node_id, seat), deep_stats, deep_diagnostics (R-hat across chains),
    deep_runtime. Own table names: the dashboard's ensemble data is untouched. Batch job (minutes to hours)."""
    import multiprocessing as mp
    import os
    import time

    from . import deep as DP

    code = str(scenario["district"])
    g = district_graphs(cfg, scenario, run, df)
    base = [j for j in ensemble_jobs(cfg, g) if j["district"] == code]
    if not base:
        raise ValueError(f"District {code} not found (known: {sorted(g['seats'])[:5]}...)")
    e = cfg.model.get("ensemble", {})
    base[0]["thin"] = int(e.get("deep_thin", 20))
    jobs = DP.deep_jobs(base[0], int(scenario["chains"]), int(scenario["steps"]), int(cfg.model.get("seed", 42)))
    w = e.get("parallel_workers", "auto")
    workers = max(1, (os.cpu_count() or 2) - 1) if w == "auto" else int(w)
    t0, res = time.time(), []
    print(f"Deep run {code} ({scenario['id']}): {len(jobs)} chains x {scenario['steps']} steps on "
          f"{min(workers, len(jobs))} workers", file=sys.stderr, flush=True)
    with mp.get_context("spawn").Pool(min(workers, len(jobs))) as pool:
        for r in pool.imap_unordered(DP.run_chain, jobs, chunksize=1):
            res.append(r)
            print(f"  chain {r['chain_id']} done ({len(res)}/{len(jobs)}, {time.time() - t0:.0f}s)",
                  file=sys.stderr, flush=True)
    res.sort(key=lambda r: r["chain_id"])
    order = res[0]["order"]
    import numpy as np
    meta = [(r["chain_id"], m, step) for r in res for m, step, _ in r["states"]]
    seats = np.concatenate([vec for r in res for _, _, vec in r["states"]])
    k, n_ = len(meta), len(order)
    mt = np.array(meta, dtype=np.int64).reshape(-1, 3) if k else np.zeros((0, 3), dtype=np.int64)
    a = pd.DataFrame({"district_code": pd.Categorical([code] * (k * n_)),
                      "map_no": np.repeat(mt[:, 0] * 100000 + mt[:, 1], n_).astype(np.int32),
                      "chain": np.repeat(mt[:, 0], n_).astype(np.int16),
                      "step": np.repeat(mt[:, 2], n_).astype(np.int32),
                      "node_id": pd.Categorical.from_codes(np.tile(np.arange(n_), k), categories=order),
                      "seat": seats.astype(np.int16)})
    run.write_table("deep_assignment", a.assign(scenario_id=scenario["id"]))
    st = pd.DataFrame([x for r in res for x in r["stats"]])
    run.write_table("deep_stats", st.assign(scenario_id=scenario["id"]))
    from .ensemble import gelman_rubin
    diag = []
    for col in [c_ for c_ in st.columns if c_ not in ("district_code", "chain", "step")]:
        ch = [g_[col].tolist() for _, g_ in st.groupby("chain")]
        n_min = min(len(x) for x in ch)
        diag.append({"district_code": code, "statistic": col,
                     "rhat": gelman_rubin([x[:n_min] for x in ch]) if len(ch) > 1 and n_min > 1 else float("nan"),
                     "chains": len(ch), "states_per_chain": n_min})
    run.write_table("deep_diagnostics", pd.DataFrame(diag).assign(scenario_id=scenario["id"]))
    run.write_table("deep_runtime", pd.DataFrame([{"district_code": code, "chain": r["chain_id"],
                                                   "seconds": round(r["seconds"], 1), "acceptance": r["acceptance"],
                                                   "states": len(r["states"])} for r in res])
                    .assign(scenario_id=scenario["id"]))


def stage_deep_report(cfg: Config, scenario: dict, run: Run, df: pd.DataFrame) -> None:
    """What a deep run (`--stage deep`) says about ONE district (`--district`): every set with its weighted chance
    (SOP weights as in the mandals stage) and its share in each chain; coverage (Good-Turing, Chao1, maps still
    needed for 95%), convergence (R-hat, between-chain total variation), the sets-seen curve; near-duplicate
    families; how much of the deep mass the quick run's sets cover; urban / rural placements of every mixed mandal;
    past results per set (YSRCP vs TDP + allies); seat sizes against the ±10% limit. Writes deep_* tables."""
    import json

    import numpy as np

    from . import deep as DP
    from . import mandals as M
    from . import set_votes as SV
    from . import urban_sets as UR
    from .store import latest_successful_run

    code, sid = str(scenario["district"]), scenario["id"]
    dr = latest_successful_run(run.data_dir, stage="deep", scenario=sid)
    if dr is None or str(dr.get("parameters", {}).get("district")) != code:
        raise FileNotFoundError(f"No deep run for {code} in '{sid}': run --stage deep --district {code} first")
    gold = run.data_dir / "gold" / "runs"
    silver = silver_dir(run.data_dir, scenario)
    g = district_graphs(cfg, scenario, run, df)
    run.add_input(gold / dr["run_id"] / "deep_assignment.parquet")
    a = pd.read_parquet(gold / dr["run_id"] / "deep_assignment.parquet")
    a["node_id"] = a["node_id"].astype(str)
    a["district_code"] = a["district_code"].astype(str)
    chain_of = a.drop_duplicates("map_no").set_index("map_no")["chain"]
    step_of = a.drop_duplicates("map_no").set_index("map_no")["step"]
    nodes = pd.read_parquet(silver / "graph_nodes.parquet")
    nodes = nodes[nodes["node_id"].isin(set(a["node_id"]))]
    share = float(cfg.rule("set_member_share")) if "set_member_share" in cfg.rules else 0.10
    tol = float(scenario.get("tolerance", cfg.rule("tolerance")))
    q = float(g["quotas"][code])
    # seat sizes and SOP weights
    pop = dict(zip(nodes["node_id"], nodes["total_population"]))
    a["pop"] = a["node_id"].map(pop).fillna(0)
    sp = a.groupby(["map_no", "seat"])["pop"].sum().reset_index()
    sp["deviation"] = sp["pop"] / q - 1
    sp["ac_id"] = code + "-" + sp["seat"].astype(int).map(lambda s_: f"{s_:02d}")
    sp["district_code"] = code
    edges = pd.read_parquet(silver / "graph_edges.parquet", columns=["node_a", "node_b"])
    weights = M.sop_map_weights(a, nodes, edges, sp[["map_no", "ac_id", "deviation", "district_code"]], tol,
                                cfg.raw.get("sop_weighting", {}))
    am = UR.piece_table(a, nodes, pd.Series(dtype=float), [])
    sets = M.district_sets(am, weights, share, top=10 ** 6, with_maps=True)
    maps_of = {int(r.option): json.loads(r.map_list) for r in sets.itertuples(index=False)}
    key = pd.Series({mp: o for o, ms in maps_of.items() for mp in ms}, name="option")
    fam = DP.families(sets)
    chains = sorted(chain_of.unique())
    w = weights.set_index("map_no")["weight"]
    wk = w.reindex(key.index).fillna(0.0)
    per_chain = pd.crosstab(key, chain_of.reindex(key.index), values=wk, aggfunc="sum").fillna(0.0)
    per_chain = per_chain.reindex(columns=chains, fill_value=0.0)
    per_chain = per_chain / per_chain.sum(axis=0)            # weighted, like p_sop (red team 2026-12-19)
    out = sets.drop(columns=["map_list", "map_acs"]).copy()
    out["family"] = out["option"].map(fam)
    out["chain_share_min"] = out["option"].map(per_chain.min(axis=1))
    out["chain_share_max"] = out["option"].map(per_chain.max(axis=1))
    out["chains_seen"] = out["option"].map((per_chain > 0).sum(axis=1))
    fam_p = out.groupby("family")["p_sop"].sum()
    out["family_p_sop"] = out["family"].map(fam_p)
    out["family_size"] = out["family"].map(out.groupby("family").size())
    # 90% intervals by resampling whole chains (the independent units), for the 200 most likely sets and families
    fkey = key.map(fam)
    bs = DP.chain_bootstrap(key, chain_of, w, keep=out.nsmallest(200, "option")["option"].tolist())
    out["p_lo"], out["p_hi"] = out["option"].map(bs["lo"]), out["option"].map(bs["hi"])
    out["top_share"] = out["option"].map(bs["top_share"])
    bf = DP.chain_bootstrap(fkey, chain_of, w, keep=fam_p.sort_values(ascending=False).head(200).index.tolist())
    out["family_p_lo"], out["family_p_hi"] = out["family"].map(bf["lo"]), out["family"].map(bf["hi"])
    out["family_top_share"] = out["family"].map(bf["top_share"])
    # quick run's sets: how much of the deep mass they cover
    qrun = latest_successful_run(run.data_dir, stage="mandals", scenario=sid)
    quick_cov = float("nan")
    quick_run = None
    if qrun is not None and (gold / qrun["run_id"] / "district_sets.parquet").exists():
        qpath = [i["path"] for i in qrun["inputs"] if i["path"].endswith("ensemble_assignment.parquet")][0]
        quick_run = Path(qpath).parent.name                   # the ensemble run the quick sets come from
        qa = UR.piece_table(pd.read_parquet(_local_run_file(run.data_dir, qpath),
                            columns=["map_no", "district_code", "node_id", "seat"]).query("district_code == @code"),
                            nodes, pd.Series(dtype=float), [])
        qkeys = set(M.district_sets(qa, None, share, top=10 ** 6)["seats"].map(
            lambda js: "|".join(s_["codes"] for s_ in json.loads(js))))
        dk = out["seats"].map(lambda js: "|".join(s_["codes"] for s_ in json.loads(js)))
        out["in_quick_run"] = dk.isin(qkeys)
        quick_cov = float(out.loc[out["in_quick_run"], "p_sop"].sum())
    cov = DP.coverage_report(key, chain_of, w, step_of)
    fc = DP.coverage_report(fkey, chain_of, w, step_of)   # the same checks on families of near-identical sets
    cov.update({f"family_{k}": v for k, v in fc.items() if k in (
        "coverage", "chao1", "f1", "tv_max", "tv_mean", "tv_null", "sets_in_every_chain", "sop_mass_seen_once",
        "coverage_runs", "chao1_runs", "runs", "needed_runs_for_95")})
    top_f = fam_p.sort_values(ascending=False).head(5)
    cov["top_families"] = json.dumps([{"family": int(f_), "p_sop": round(float(p_), 4),
                                       "lo": round(float(bf.loc[f_, "lo"]), 4), "hi": round(float(bf.loc[f_, "hi"]), 4)}
                                      for f_, p_ in top_f.items()])
    # mode-mixing check: split R-hat of "the map has this family / set" for the 5 most likely of each
    rh_f = DP.indicator_rhat(fkey, chain_of, step_of, top_f.index.tolist())
    rh_s = DP.indicator_rhat(key, chain_of, step_of, out.nsmallest(5, "option")["option"].tolist())
    cov.update({"district_code": code, "scenario_id": sid, "deep_run": dr["run_id"],
                "maps_needed_for_95": DP.chao1_needed_maps(key.value_counts().tolist()),
                "families": int(out["family"].nunique()), "quick_run_sets_cover_p_sop": quick_cov,
                "quick_run": quick_run, "deep_config_version": dr.get("config_version"),
                "seats": int(g["seats"][code]), "quota": q, "tolerance": tol,
                "district_avg_vs_state": float((nodes["total_population"].sum() / g["seats"][code])
                                               / (g["population"] / g["seats_ac"]) - 1),
                "seats_within_1pt_of_limit": float((sp["deviation"].abs() > tol - 0.01).mean()),
                "mean_abs_deviation": float(sp["deviation"].abs().mean()),
                "max_abs_deviation": float(sp["deviation"].abs().max())})
    diag = pd.read_parquet(gold / dr["run_id"] / "deep_diagnostics.parquet")
    cov["rhat_stats_max"] = float(diag["rhat"].max())
    cov["rhat_family_max"] = float(np.nanmax(list(rh_f.values()))) if rh_f else float("nan")
    cov["rhat_set_max"] = float(np.nanmax(list(rh_s.values()))) if rh_s else float("nan")
    cov["rhat_max"] = float(np.nanmax([cov["rhat_stats_max"], cov["rhat_family_max"], cov["rhat_set_max"]]))
    cov["rhat"] = json.dumps({**{r.statistic: round(float(r.rhat), 3) for r in diag.itertuples(index=False)},
                              **{f"family {int(k_)}": round(float(v_), 3) for k_, v_ in rh_f.items()},
                              **{f"set {int(k_)}": round(float(v_), 3) for k_, v_ in rh_s.items()}})
    run.write_table("deep_coverage", pd.DataFrame([cov]))
    order = (step_of * 1000 + chain_of).rename("order")                # interleave chains step by step
    run.write_table("deep_curve", DP.discovery_curve(key, order).assign(district_code=code, scenario_id=sid))
    run.write_table("deep_sets", out.assign(scenario_id=sid))
    mapset = pd.DataFrame({"map_no": key.index.astype(int), "option": key.to_numpy().astype(int)})
    mapset["family"] = mapset["option"].map(fam).astype(int)
    mapset["chain"] = mapset["map_no"].map(chain_of).astype(int)
    mapset["step"] = mapset["map_no"].map(step_of).astype(int)
    mapset["weight"] = mapset["map_no"].map(w).fillna(0.0)
    run.write_table("deep_map_sets", mapset.assign(district_code=code, scenario_id=sid))   # which set each map has
    # urban / rural: every mixed mandal the maps divide differently
    units = pd.read_parquet(silver / "census2011_village_pca.parquet", columns=["unit_id", "rural_urban", "total_population"])
    ulb = scenario.get("urban_basis") == "ulb" and (silver / "urban_now_unit.parquet").exists()
    if ulb:
        un = pd.read_parquet(silver / "urban_now_unit.parquet", columns=["unit_id", "urban_now"])
        units = units.merge(un, on="unit_id", how="left")
        units["urban"] = units["urban_now"].fillna(False).astype(bool)
    else:
        units["urban"] = units["rural_urban"].eq("Urban")
    upop = UR.node_urban(nodes, units, pd.read_parquet(silver / "census_unit_node.parquet"), "urban")
    split = UR.splittable(a, nodes, upop, share)
    pv = UR.piece_variants(a, nodes, upop, split, weights, share, top=40)
    run.write_table("deep_ur", pv.assign(scenario_id=sid, urban_basis="today" if ulb else "census2011"))
    # past results per set
    mv = silver / "mandal_votes.parquet"
    if mv.exists():
        ally = [int(y) for y, v in (cfg.raw.get("alliance_contested_together", {}) or {}).items() if v]
        close = float((cfg.raw.get("vote_quality", {}) or {}).get("close_margin", 0.01))
        mvd = pd.read_parquet(mv)
        mvd = mvd[mvd["mandal_code"].astype(str).str.split(".").str[0].str.zfill(5).isin(
            set(nodes["mandal_2011_code"].astype(str).str.split(".").str[0].str.zfill(5)))]
        win = SV.seat_winners(SV.seat_votes(a, nodes, mvd), ally)
        rv = SV.rank_sets(am, win, weights, None, share, close)
        run.write_table("deep_set_votes", rv.drop(columns=["seats_json"]).assign(scenario_id=sid))


STAGES = {"allocation": stage_allocation, "seed_maps": stage_seed_maps, "ensemble": stage_ensemble,
          "pc_grouping": stage_pc_grouping, "reservation": stage_reservation, "mandals": stage_mandals,
          "urban": stage_urban, "combos": stage_combos, "ur_sets": stage_ur_sets, "set_votes": stage_set_votes, "deep": stage_deep, "deep_report": stage_deep_report, "benchmark": stage_benchmark}


# ---------------------------------------------------------------- runner
def run_stage(stage: str, scenario_id: str, sample: bool = False,
              data_dir: Path = DEFAULT_DATA_DIR, config_path: Path = DEFAULT_CONFIG,
              refresh: bool = True, quick: bool = False, extra: dict | None = None) -> Path:
    """Run one stage for one scenario. Returns the run folder.

    quick=True uses config model.ensemble.quick (few steps / maps) and records `quick: true` in the run's
    parameters; the dashboard labels such runs QUICK."""
    if stage not in STAGES:
        raise ValueError(f"Unknown stage '{stage}'. Known: {list(STAGES)}")
    cfg = load_config(config_path)
    scenario = get_scenario(cfg, scenario_id)
    if quick:
        cfg.model.setdefault("ensemble", {}).update(cfg.model.get("ensemble", {}).get("quick", {}))
        scenario = {**scenario, "quick": True}
    if extra:
        scenario = {**scenario, **extra}           # stage options (e.g. deep: district, chains, steps), in the manifest
    df, src, kind = load_district_population(data_dir, sample, None if sample else scenario)

    run = Run(data_dir=data_dir, run_id=new_run_id(cfg.version, stage, scenario_id), stage=stage,
              scenario=scenario_id, config_version=cfg.version, config_path=Path(config_path),
              data_kind=kind, parameters=scenario)
    with run:
        run.add_input(src, rows=len(df))
        STAGES[stage](cfg, scenario, run, df)
    if refresh:
        try:
            refresh_duckdb(data_dir)      # single writer, after the run
        except Exception as e:            # e.g. the database is busy: the run itself is saved and complete
            print(f"Run saved, but the dashboard views were not refreshed ({type(e).__name__}: {e}).\n"
                  "Close the dashboard and run:  .venv/bin/python -m delimitation.pipeline --refresh-only",
                  file=sys.stderr)
    return run.folder


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="AP delimitation pipeline stage runner")
    ap.add_argument("--stage", choices=sorted(STAGES))
    ap.add_argument("--scenario", default="base")
    ap.add_argument("--district", help="--stage deep / deep_report: the district (e.g. LGD-519)")
    ap.add_argument("--chains", type=int, default=8, help="--stage deep: independent chains (default 8)")
    ap.add_argument("--steps", type=int, default=10000, help="--stage deep: steps per chain (default 10,000)")
    ap.add_argument("--sample", action="store_true", help="use synthetic sample data (marked SAMPLE)")
    ap.add_argument("--quick", action="store_true",
                    help="short ensemble (config model.ensemble.quick) to try the pipeline in minutes; labelled QUICK")
    ap.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    ap.add_argument("--geo", metavar="VERSION",
                    help="corrected geography version (config boundary_corrections, e.g. geo2): --ingest-boundaries, "
                         "--map-shapes, --urban-now and --ingest-results write to data/silver/VERSION/ and leave the "
                         "original tables")
    ap.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    ap.add_argument("--no-refresh", action="store_true", help="skip DuckDB refresh (parallel workers)")
    ap.add_argument("--refresh-only", action="store_true", help="only rebuild DuckDB views")
    ap.add_argument("--list-runs", action="store_true")
    ap.add_argument("--export-dashboard", nargs="?", const="", metavar="DUCKDB",
                    help="copy the dashboard's data into one self-contained file (default deploy/delimitation.duckdb)")
    ap.add_argument("--ingest-form20", nargs="*", metavar="XLSX",
                    help="import booth-results workbooks (T1.6); no paths = re-import everything in data/bronze/form20")
    ap.add_argument("--ingest-reference", action="store_true",
                    help="import LGD geography + Census 2011 tables from data/bronze (T1.1, T1.2)")
    ap.add_argument("--ingest-census-mandal", nargs="?", const="", metavar="XLSX",
                    help="import mandal-level Census 2011 PCA with new-district mapping (T1.3)")
    ap.add_argument("--ingest-census-village", nargs="?", const="", metavar="DIR",
                    help="village/town/ward Census 2011 PCA for present-day AP (T1.1); DIR = folder with the census "
                         "files to copy into bronze, omit to rebuild from bronze")
    ap.add_argument("--ingest-boundaries", nargs="?", const="", metavar="DIR",
                    help="village/town/mandal + 2008 AC/PC boundaries -> building blocks and adjacency graph "
                         "(T1.4, T1.5, T1.9); DIR = folder with the AP GeoJSON files, omit to rebuild from bronze")
    ap.add_argument("--benchmark-ensemble", type=int, nargs="?", const=200, metavar="STEPS",
                    help="T3.2 benchmark: short ReCom chains in every district, then the estimated full-run time")
    ap.add_argument("--map-shapes", action="store_true",
                    help="simplified village / mandal / 2008 constituency outlines for the Map page (after --ingest-boundaries)")
    ap.add_argument("--ingest-results", nargs="?", const="", metavar="XLSX",
                    help="poll results workbook (Total_Results.xlsx: booth votes + party totals) -> votes by 2011 "
                         "mandal for 2014/2019 Assembly + Lok Sabha and 2024 Lok Sabha")
    ap.add_argument("--mandal-votes", action="store_true",
                    help="2014/2019/2024 booth votes -> 2011 mandals (silver mandal_votes); needs --booth-places")
    ap.add_argument("--old-districts", metavar="FROM", nargs="?", const="geo2",
                    help="the 13 districts before 2022 as geography version --geo (default geo13), from version FROM "
                         "(default geo2, the corrected map data) - for scenario alt_13d")
    ap.add_argument("--urban-now", action="store_true",
                    help="F22: every 2011 village / town -> today's urban local body (LGD) or rural (silver "
                         "urban_now_unit; with --geo for that geography version)")
    ap.add_argument("--booth-places", action="store_true",
                    help="link every booth to a village / town / mandal (T1.7)")
    ap.add_argument("--ingest-plan", metavar="JSON",
                    help="reference plan (mapdata.json: pcs + feats) -> bronze copy + silver reference_plan_* (F16)")
    ap.add_argument("--plan-name", help="display name for --ingest-plan (default: the file's title or folder)")
    a = ap.parse_args(argv)

    if a.ingest_plan:
        from .benchmark import ingest_plan
        r = ingest_plan(a.ingest_plan, a.data_dir, name=a.plan_name)
        print(f"Reference plan '{r['plan_name']}' (id {r['plan_id']}): {r['pcs']} Lok Sabha, {r['acs']} Assembly seats, "
              f"{r['mandals']} mandals, population {r['population']:,}")
        print("     next: delim --stage benchmark --scenario base")
        if not a.no_refresh:
            refresh_duckdb(a.data_dir)
        return 0

    if a.ingest_census_village is not None:
        from .ingest_census_village import ingest_census_village
        c = ingest_census_village(a.ingest_census_village or None, a.data_dir, a.config)["checks"]
        print(f"Census 2011 villages: {c['villages']:,} villages, {c['town_rows']} town rows, {c['wards']:,} wards | "
              f"population {c['total_population']:,} (official AP match: {c['matches_official_ap_2011']})")
        print(f"     18+ (estimate, not electors): {c['population_18plus_2011_est']:,} "
              f"range {c['population_18plus_2011_range'][0]:,}-{c['population_18plus_2011_range'][1]:,}")
        print(f"     LGD village match: {c['lgd_village_match_pct_of_villages']}% of villages; "
              f"district differs from mandal mapping: {c['villages_where_lgd_district_differs_from_mandal_mapping']}")
        if not a.no_refresh:
            refresh_duckdb(a.data_dir)
        return 0
    if a.ingest_boundaries is not None:
        from .ingest_boundaries import ingest_boundaries
        c = ingest_boundaries(a.ingest_boundaries or None, a.data_dir, a.config, geo=a.geo)["checks"]
        print(f"Boundaries: {c['nodes']:,} nodes, {c['edges']:,} edges {c['edges_by_kind']} | population "
              f"{c['population_total']:,} ({c['population_in_own_polygon_pct']}% in its own polygon)")
        print(f"     {len(c['bridges'])} bridges added to connect districts; largest node {c['largest_node_population']:,}")
        if not a.no_refresh:
            refresh_duckdb(a.data_dir)
        return 0
    if a.benchmark_ensemble is not None:
        from .store import Run as _Run
        cfg = load_config(a.config)
        sc = get_scenario(cfg, a.scenario)
        df, _, _ = load_district_population(a.data_dir, a.sample)
        probe = _Run(data_dir=a.data_dir, run_id="benchmark", stage="benchmark", scenario=sc["id"],
                     config_version=cfg.version, config_path=a.config)
        probe.add_input = lambda *x, **k: None
        g = district_graphs(cfg, sc, probe, df)
        res = run_jobs(cfg, ensemble_jobs(cfg, g, steps=a.benchmark_ensemble, chains=1))
        e = cfg.model.get("ensemble", {})
        full = sum(e.get("chains", 4) * e.get("steps", 10000) / r["steps_per_second"] for r in res)
        for r in sorted(res, key=lambda r: -r["nodes"]):
            print(f"{r['district']:<10} nodes {r['nodes']:>5}  {r['steps_per_second']:>7.0f} steps/s  "
                  f"acceptance {r['acceptance']:.2f}")
        print(f"Full run ({e.get('chains', 4)} chains x {e.get('steps', 10000)} steps): ~{full / 3600:.2f} h "
              f"on one core; divide by the number of worker processes")
        return 0
    if a.old_districts is not None:
        from .old_districts import build_old_districts
        cfg = load_config(a.config)
        c = build_old_districts(a.data_dir, cfg.rule("khammam_transfer_old_districts"), src=a.old_districts or None,
                                out=a.geo or "geo13")
        print(f"Old districts: {c['districts']} districts, population {c['population']:,} (from {c['source_version']})")
        if not a.no_refresh:
            refresh_duckdb(a.data_dir)
        return 0
    if a.urban_now:
        from .urban_now import build_urban_now
        cfg = load_config(a.config)
        rules = cfg.rule("urban_now_rules") if "urban_now_rules" in cfg.rules else {}
        c = build_urban_now(a.data_dir, geo=a.geo, both_counts_urban=bool(rules.get("both_counts_urban", True)),
                            max_km=float(rules["max_km_outside_mandal"]), overrides=rules.get("overrides"),
                            min_namesake=int(rules["min_namesake_people"]),
                            ct_without_body=str(rules["ct_without_body"]))["checks"]
        print(f"Today's urban bodies: {c['bodies']} ({c['bodies_with_people']} matched to 2011 places) | urban people "
              f"{c['urban_people_2011']:,} by Census 2011 -> {c['urban_people_now']:,} by today's bodies")
        if c["bodies_without_people"]:
            print(f"     bodies with no 2011 place found: {c['bodies_without_people']}")
        if not a.no_refresh:
            refresh_duckdb(a.data_dir)
        return 0
    if a.map_shapes:
        from .map_shapes import build_map_shapes
        r = build_map_shapes(a.data_dir, a.config, geo=a.geo)
        print(f"Map shapes: {r['village_parts']:,} village outlines ({r['points']:,} points), "
              f"{r['mandal_parts']} mandal and {r['ac_parts']} constituency outlines")
        if not a.no_refresh:
            refresh_duckdb(a.data_dir)
        return 0
    if a.ingest_results is not None:
        from .ingest_results import ingest_results
        r = ingest_results(a.ingest_results or None, a.data_dir, geo=a.geo)
        print(f"Poll results: {r['booth_rows']:,} booth rows -> {r['mandals']} mandals with votes")
        print(f"     constituencies whose booth columns disagree with official totals (booths not used): {r['flagged']}")
        for k, c in r["coverage"].items():
            print(f"     {k}: {c}")
        if not a.no_refresh:
            refresh_duckdb(a.data_dir)
        return 0
    if a.mandal_votes:
        from .mandal_votes import build_mandal_votes
        r = build_mandal_votes(a.data_dir)
        print(f"Past votes by 2011 mandal: {r['mandals']} mandals")
        for y, c in r["coverage"].items():
            print(f"     {y}: % of valid votes placed by method {c}")
        if not a.no_refresh:
            refresh_duckdb(a.data_dir)
        return 0
    if a.booth_places:
        from .booth_geography import build_booth_place
        for year, s in build_booth_place(a.data_dir)["summary"].items():
            print(f"{year}: {s['booths']:,} booths | % of votes by place type: {s['by_unit_pct_votes']}")
        if not a.no_refresh:
            refresh_duckdb(a.data_dir)
        return 0
    if a.ingest_census_mandal is not None:
        from .ingest_census_mandal import ingest_census_mandal
        c = ingest_census_mandal(a.ingest_census_mandal or None, a.data_dir)["checks"]
        print(f"Census 2011 mandals: {c['workbook_rows']} rows, population {c['workbook_population']:,} "
              f"(SC {c['workbook_sc']:,}, ST {c['workbook_st']:,}), {c['new_districts']} new districts")
        print(f"     + transferred mandals {c['transferred_mandals_added']}: {c['transferred_population_added']:,}"
              f" -> total {c['total_population_used']:,}")
        print(f"     not included: {c['not_included']}")
        if not a.no_refresh:
            refresh_duckdb(a.data_dir)
        return 0
    if a.ingest_reference:
        from .ingest_reference import ingest_reference
        c = ingest_reference(a.data_dir)["checks"]
        print(f"LGD: {c['lgd_districts']} districts, {c['lgd_mandals']} mandals, {c['lgd_villages']:,} villages, "
              f"{c['lgd_acs_with_ac_no']}/{c['lgd_acs']} ACs numbered (name match: {c['lgd_acs_by_name_match'] or '-'})")
        print(f"     {c['villages_mapped_to_ac']:,} villages and {c['urban_wards_mapped_to_ac']:,} urban wards mapped to ACs")
        print(f"Census 2011 (13 districts): population {c['census_residual_13_district_population']:,}, "
              f"SC {c['census_residual_13_district_sc']:,}, ST {c['census_residual_13_district_st']:,}")
        if not a.no_refresh:
            refresh_duckdb(a.data_dir)
        return 0
    if a.ingest_form20 is not None:
        from .ingest_form20 import ingest
        m = ingest(a.ingest_form20, a.data_dir)
        for year, s in m["summary"].items():
            print(f"{year}: {s['booths']:,} booths | ACs OK {s['acs_ok']}, CHECK {s['acs_check']}, "
                  f"no data {s['acs_no_booth_data'] or '-'} | unallocated {s['unallocated_pct']}%")
            print(f"      5 parties + OTHER_PARTIES: {s['match_status']}")
        if not a.no_refresh:
            refresh_duckdb(a.data_dir)
        return 0
    if a.list_runs:
        for m in list_runs(a.data_dir):
            print(f"{m['finished_at'][:19]}  {m['status']:<8} {m['data_kind']:<6} {m['run_id']}")
        return 0
    if a.refresh_only:
        print(f"DuckDB refreshed: {refresh_duckdb(a.data_dir)}")
        return 0
    if a.export_dashboard is not None:
        from .store import export_dashboard_db
        refresh_duckdb(a.data_dir)
        export_dashboard_db(a.data_dir, Path(a.export_dashboard) if a.export_dashboard else None)
        return 0
    if not a.stage:
        ap.error("--stage is required")
    extra = {"district": a.district, "chains": a.chains, "steps": a.steps} if a.stage in ("deep", "deep_report") else None
    if extra and not a.district:
        ap.error("--stage deep / deep_report needs --district (e.g. --district LGD-519)")
    folder = run_stage(a.stage, a.scenario, a.sample, a.data_dir, a.config, refresh=not a.no_refresh, quick=a.quick,
                       extra=extra)
    print(f"Run saved: {folder}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
