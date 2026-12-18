"""T0.6 tests: run folders, manifests, never-overwrite, DuckDB read layer, allocation stage."""
import json
from pathlib import Path

import duckdb
import pandas as pd
import pytest

from delimitation.config import DEFAULT_PATH as CONFIG
from delimitation.pipeline import SAMPLE_FILE, main, run_stage
from delimitation.store import Run, latest_successful_run, list_runs, new_run_id, refresh_duckdb


def test_sample_data_is_labelled_and_sums_to_ap_total():
    df = pd.read_csv(SAMPLE_FILE)
    assert df["district_name"].str.startswith("SAMPLE").all()
    assert set(df.groupby("district_map").size()) == {28, 13}
    assert df.groupby("district_map")["population"].sum().eq(49_577_103).all()


def test_allocation_run_end_to_end(tmp_path):
    folder = run_stage("allocation", "base", sample=True, data_dir=tmp_path)
    m = json.loads((folder / "manifest.json").read_text())
    assert m["status"] == "success" and m["data_kind"] == "SAMPLE"
    assert m["config_version"] and len(m["config_sha256"]) == 64
    assert {o["name"] for o in m["outputs"]} == {"allocation", "allocation_summary"}
    assert len(m["inputs"]) == 1 and len(m["inputs"][0]["sha256"]) == 64

    alloc = pd.read_parquet(folder / "allocation.parquet")
    assert len(alloc) == 28 and alloc["seats_ac"].sum() == 266
    assert set(alloc["feasibility"]) <= {"GREEN", "AMBER", "RED"}
    summ = pd.read_parquet(folder / "allocation_summary.parquet").iloc[0]
    assert (summ.seats_ac, summ.seats_pc, summ.pcs_with_7_acs, summ.pcs_with_6_acs) == (266, 38, 38, 0)


def test_duckdb_read_layer(tmp_path):
    run_stage("allocation", "base", sample=True, data_dir=tmp_path)
    run_stage("allocation", "alt_13d", sample=True, data_dir=tmp_path)
    con = duckdb.connect(str(tmp_path / "delimitation.duckdb"), read_only=True)
    totals = dict(con.execute(
        "SELECT scenario_id, SUM(seats_ac) FROM gold.allocation GROUP BY 1").fetchall())
    assert totals == {"base": 266, "alt_13d": 266}
    assert con.execute("SELECT COUNT(*) FROM gold.runs WHERE status='success'").fetchone()[0] == 2
    con.close()


def test_latest_run_wins_per_scenario(tmp_path):
    run_stage("allocation", "base", sample=True, data_dir=tmp_path)
    second = run_stage("allocation", "base", sample=True, data_dir=tmp_path)
    assert latest_successful_run(tmp_path, "allocation", "base")["run_id"] == second.name
    con = duckdb.connect(str(tmp_path / "delimitation.duckdb"), read_only=True)
    ids = {r[0] for r in con.execute("SELECT DISTINCT run_id FROM gold.allocation").fetchall()}
    con.close()
    assert ids == {second.name}
    assert len(list_runs(tmp_path)) == 2          # old run still kept on disk


def test_run_folder_is_never_overwritten(tmp_path):
    rid = new_run_id("0.0.0", "allocation", "base")
    kwargs = dict(data_dir=tmp_path, run_id=rid, stage="allocation", scenario="base",
                  config_version="0.0.0", config_path=CONFIG)
    with Run(**kwargs):
        pass
    with pytest.raises(FileExistsError):
        with Run(**kwargs):
            pass


def test_failed_run_is_recorded_and_ignored(tmp_path):
    kwargs = dict(data_dir=tmp_path, run_id=new_run_id("0.0.0", "allocation", "base"),
                  stage="allocation", scenario="base", config_version="0.0.0", config_path=CONFIG)
    with pytest.raises(RuntimeError):
        with Run(**kwargs):
            raise RuntimeError("boom")
    m = list_runs(tmp_path)[0]
    assert m["status"] == "failed" and "boom" in m["error"]
    assert latest_successful_run(tmp_path) is None
    refresh_duckdb(tmp_path)                       # must not crash with only a failed run


def test_real_data_missing_gives_clear_error(tmp_path):
    with pytest.raises(FileNotFoundError, match="T1.3"):
        run_stage("allocation", "base", sample=False, data_dir=tmp_path)


def test_cli(tmp_path, capsys):
    assert main(["--stage", "allocation", "--scenario", "base", "--sample", "--data-dir", str(tmp_path)]) == 0
    assert main(["--list-runs", "--data-dir", str(tmp_path)]) == 0
    assert "SAMPLE" in capsys.readouterr().out
    with pytest.raises(ValueError):
        run_stage("allocation", "nope", sample=True, data_dir=tmp_path)


def test_seed_maps_stage_on_synthetic_graph(tmp_path):
    """T3.1: stage_seed_maps reads silver graph_nodes / graph_edges and writes one legal plan per district."""
    import networkx as nx
    sample = pd.read_csv(SAMPLE_FILE)
    d28 = sample[sample.district_map == 28].reset_index(drop=True)
    silver = tmp_path / "silver"
    silver.mkdir(parents=True)
    rows, edges = [], []
    for i, r in d28.iterrows():                                 # each district: a 20 x 20 grid of equal blocks
        code = 9000 + i
        G = nx.convert_node_labels_to_integers(nx.grid_2d_graph(20, 20))
        per, extra = divmod(int(r.population), 400)
        for n in G.nodes:
            pop_n = per + (1 if n < extra else 0)
            rows.append({"node_id": f"{code}_{n}", "district_code": code, "total_population": pop_n,
                         "sc_population": pop_n * ((n * 7 + i) % 40) // 100, "st_population": pop_n * ((n * 3 + i) % 20) // 100,
                         "mandal_2011_code": f"{i:03d}{n // 50:02d}", "district_current": r.district_name})
        edges += [(f"{code}_{a}", f"{code}_{b}") for a, b in G.edges]
    pd.DataFrame(rows).to_parquet(silver / "graph_nodes.parquet", index=False)
    pd.DataFrame(edges, columns=["node_a", "node_b"]).to_parquet(silver / "graph_edges.parquet", index=False)
    dp = d28.copy()
    dp["district_code"] = [f"LGD-{9000 + i}" for i in range(len(dp))]
    dp.to_parquet(silver / "district_population.parquet", index=False)
    folder = run_stage("seed_maps", "base", sample=False, data_dir=tmp_path)
    seats = pd.read_parquet(folder / "seed_seats.parquet")
    assert len(seats) == 266 and seats["legal"].all() and seats["contiguous"].all()
    assert seats["population"].sum() == d28["population"].sum()
    # alt_dtol: the +/-10% is measured against each district's own average seat
    folder = run_stage("seed_maps", "alt_dtol", sample=False, data_dir=tmp_path)
    seats = pd.read_parquet(folder / "seed_seats.parquet")
    assert len(seats) == 266 and seats["legal"].all() and seats["contiguous"].all()
    davg = seats.groupby("district_code")["population"].transform("mean")
    assert ((seats["population"] / davg - 1).abs() <= 0.10 + 1e-9).all()


def test_ensemble_stage_on_synthetic_graph(tmp_path, monkeypatch):
    """T3.2: stage_ensemble writes maps, stats and diagnostics for every district (tiny chains)."""
    import networkx as nx
    import yaml
    sample = pd.read_csv(SAMPLE_FILE)
    d28 = sample[sample.district_map == 28].reset_index(drop=True)
    silver = tmp_path / "silver"
    silver.mkdir(parents=True)
    rows, edges = [], []
    for i, r in d28.iterrows():
        code = 9000 + i
        G = nx.convert_node_labels_to_integers(nx.grid_2d_graph(20, 20))
        per, extra = divmod(int(r.population), 400)
        for n in G.nodes:
            rows.append({"node_id": f"{code}_{n}", "district_code": code, "total_population": per + (1 if n < extra else 0),
                         "sc_population": 10, "st_population": 1})
        edges += [(f"{code}_{a}", f"{code}_{b}") for a, b in G.edges]
    pd.DataFrame(rows).to_parquet(silver / "graph_nodes.parquet", index=False)
    pd.DataFrame(edges, columns=["node_a", "node_b"]).to_parquet(silver / "graph_edges.parquet", index=False)
    dp = d28.copy()
    dp["district_code"] = [f"LGD-{9000 + i}" for i in range(len(dp))]
    dp.to_parquet(silver / "district_population.parquet", index=False)
    raw = yaml.safe_load(open(CONFIG))
    raw["model"]["ensemble"].update(steps=20, thin=5, chains=2, maps_kept_per_district=3, parallel_workers=1)
    small = tmp_path / "config.yaml"
    small.write_text(yaml.safe_dump(raw))
    folder = run_stage("ensemble", "base", sample=False, data_dir=tmp_path, config_path=small)
    a = pd.read_parquet(folder / "ensemble_assignment.parquet")
    assert a.groupby("map_no")["seat"].nunique().size == 3
    assert a.groupby(["map_no", "district_code"])["seat"].nunique().groupby("map_no").sum().eq(266).all()
    assert (folder / "ensemble_diagnostics.parquet").exists()


def test_pc_grouping_stage_after_ensemble(tmp_path):
    """T3.3: pc_grouping reads the latest ensemble run and groups every map's 266 ACs into 38 PCs."""
    import networkx as nx
    import yaml
    sample = pd.read_csv(SAMPLE_FILE)
    d28 = sample[sample.district_map == 28].reset_index(drop=True)
    silver = tmp_path / "silver"
    silver.mkdir(parents=True)
    rows, edges, side = [], [], 20
    for i, r in d28.iterrows():                               # districts side by side in a long strip
        code = 9000 + i
        G = nx.convert_node_labels_to_integers(nx.grid_2d_graph(side, side))
        per, extra = divmod(int(r.population), side * side)
        for n in G.nodes:
            pop_n = per + (1 if n < extra else 0)
            rows.append({"node_id": f"{code}_{n}", "district_code": code, "total_population": pop_n,
                         "sc_population": pop_n * ((n * 7 + i) % 40) // 100, "st_population": pop_n * ((n * 3 + i) % 20) // 100,
                         "mandal_2011_code": f"{i:03d}{n // 50:02d}", "district_current": r.district_name,
                         "ac_2008_no": i + 1})
        edges += [(f"{code}_{a}", f"{code}_{b}") for a, b in G.edges]
        if i:                                                 # join to the previous district along one side
            edges += [(f"{code - 1}_{(side - 1) * side + k}", f"{code}_{k}") for k in range(side)]
    pd.DataFrame(rows).to_parquet(silver / "graph_nodes.parquet", index=False)
    pd.DataFrame(edges, columns=["node_a", "node_b"]).to_parquet(silver / "graph_edges.parquet", index=False)
    dp = d28.copy()
    dp["district_code"] = [f"LGD-{9000 + i}" for i in range(len(dp))]
    dp.to_parquet(silver / "district_population.parquet", index=False)
    raw = yaml.safe_load(open(CONFIG))
    raw["model"]["ensemble"].update(steps=10, thin=5, chains=1, maps_kept_per_district=2, parallel_workers=1)
    small = tmp_path / "config.yaml"
    small.write_text(yaml.safe_dump(raw))
    run_stage("ensemble", "base", sample=False, data_dir=tmp_path, config_path=small)
    folder = run_stage("pc_grouping", "base", sample=False, data_dir=tmp_path, config_path=small)
    s = pd.read_parquet(folder / "pc_summary.parquet")
    assert s.groupby("map_no").size().eq(38).all() and s.groupby("map_no")["acs"].sum().eq(266).all()
    assert s["deviation"].abs().max() <= 0.10
    folder = run_stage("reservation", "base", sample=False, data_dir=tmp_path, config_path=small)   # T3.5
    em = pd.read_parquet(folder / "ensemble_maps.parquet")
    pr = pd.read_parquet(folder / "pc_reservation.parquet")
    rc = pd.read_parquet(folder / "reservation_counts.parquet").set_index(["level", "category"])["seats"]
    for t, lvl, n in ((em, "AC", 266), (pr, "PC", 38)):
        per = t.groupby(["map_no", "category"]).size().unstack(fill_value=0)
        assert per.sum(axis=1).eq(n).all() and all(per[c].eq(rc[(lvl, c)]).all() for c in ("SC", "ST", "GEN"))
    assert (pd.read_parquet(folder / "reservation_district_range.parquet").eval("p05 <= mean <= p95")).all()
    mandals = sorted({r_["mandal_2011_code"] for r_ in rows})                                     # test votes
    k = 1000                                    # votes in the thousands, so mandal-years pass the coverage check
    mv = pd.DataFrame([{"year": y, "mandal_code": m, "district_code": 9000 + int(m[:3]), "YSRCP": (40 + int(m[3:])) * k,
                        "TDP": 50 * k, "JSP": 0, "BJP": 0, "INC": 0, "OTHER_PARTIES": (10 - int(m[3:])) * k,
                        "valid_votes": 100 * k} for y in (2019, 2024) for m in mandals])
    mv.to_parquet(silver / "mandal_votes.parquet", index=False)
    folder = run_stage("mandals", "base", sample=False, data_dir=tmp_path, config_path=small)       # district page
    ov = pd.read_parquet(folder / "district_overview.parquet")
    assert len(ov) == len(d28) and ov["mandals"].eq(8).all() and ov["seats"].sum() == 266
    am = pd.read_parquet(folder / "ac_mandals.parquet")
    assert am.groupby("map_no")["population"].sum().eq(int(d28["population"].sum())).all()
    dpp = pd.read_parquet(folder / "district_pc_patterns.parquet")                         # F17
    assert dpp.groupby("district_code")["p"].sum().round(6).eq(1).all() and dpp["district_code"].nunique() == len(d28)
    pps = pd.read_parquet(folder / "pc_plans_summary.parquet").iloc[0]                    # F18
    assert pps["plans"] >= 1 and 0 <= pps["fewest_shared"] <= 38
    dsets = pd.read_parquet(folder / "district_sets.parquet")                              # F19
    assert dsets.groupby("district_code")["p"].sum().le(1.0001).all() and dsets["district_code"].nunique() == len(d28)
    dpc = pd.read_parquet(folder / "district_pc_counts.parquet")
    assert dpc.groupby(["district_code", "kind"])["p"].sum().round(6).eq(1).all()
    ps = pd.read_parquet(folder / "predicted_seats.parquet")
    assert len(ps) == 266 and ps["map_no"].nunique() == 1 and ps["pc_no"].nunique() == 38
    pv = pd.read_parquet(folder / "predicted_seat_votes.parquet")
    assert set(pv["party"]) >= {"YSRCP", "TDP"} and pv["share"].dropna().between(0, 1).all()
    assert pv.loc[pv["party"].isin(["YSRCP", "TDP"]), "share"].notna().any()   # parties not on the ballot stay empty

    # F20 urban / rural mix: one census unit per block; the first 40 blocks of every district are towns
    units = pd.DataFrame([{"unit_id": f"u{r_['node_id']}", "total_population": r_["total_population"],
                           "rural_urban": "Urban" if int(r_["node_id"].split("_")[1]) < 40 else "Rural"} for r_ in rows])
    units.to_parquet(silver / "census2011_village_pca.parquet", index=False)
    pd.DataFrame({"unit_id": units["unit_id"], "node_id": units["unit_id"].str[1:], "method": "CODE"}) \
        .to_parquet(silver / "census_unit_node.parquet", index=False)
    folder = run_stage("urban", "base", sample=False, data_dir=tmp_path, config_path=small)
    us = pd.read_parquet(folder / "urban_seats.parquet")
    assert len(us) == 266 and us["urban_share"].between(0, 1).all()
    assert (us["urban_share_p05"] <= us["urban_share_p95"]).all()
    mix = pd.read_parquet(folder / "urban_mix.parquet")
    st_ = mix[mix["scope"] == "state"]
    assert st_["seats_mean"].sum() == pytest.approx(266) and st_["seats_shown"].sum() == 266
    assert st_["urban_share"].iloc[0] == pytest.approx(units.loc[units.rural_urban == "Urban", "total_population"].sum()
                                                       / units["total_population"].sum())

    # F21 cities kept together: the first 40 blocks of each district are wards of one city per district
    units2 = units.assign(unit_type=units["rural_urban"].map({"Urban": "Town", "Rural": "Village"}),
                          census_code=units["unit_id"])
    first = units2["rural_urban"] == "Urban"
    dist_of = units2["unit_id"].str[1:].str.rsplit("_", n=1).str[0]
    city_units = pd.DataFrame({"unit_id": "city_" + dist_of[first].unique(), "unit_type": "Town",
                               "census_code": "C" + dist_of[first].unique(), "rural_urban": "Urban",
                               "total_population": 0})
    pd.concat([units2, city_units]).to_parquet(silver / "census2011_village_pca.parquet", index=False)
    pd.DataFrame({"ward_id": units2.loc[first, "unit_id"], "parent_unit_id": "city_" + dist_of[first],
                  "node_id": units2.loc[first, "unit_id"].str[1:]}).to_parquet(silver / "census_ward_node.parquet", index=False)
    folder = run_stage("urban", "base", sample=False, data_dir=tmp_path, config_path=small)
    uc = pd.read_parquet(folder / "urban_cities.parquet").set_index("metric")
    assert {"city_seats", "mixed_city_seats", "excess_pieces", "city_seats_possible"} <= set(uc.index)
    assert (uc["p05"] <= uc["mean"] + 1e-9).all() and (uc["mean"] <= uc["p95"] + 1e-9).all()
    ud = pd.read_parquet(folder / "urban_city_detail.parquet")
    assert len(ud) and (ud["pieces"] >= ud["min_pieces"] - 1e-9).all() and ud["split_beyond_min"].between(0, 1).all()

    # seat combinations (requirements #4, #6): every mandal in its combinations, votes, present constituencies
    folder = run_stage("combos", "base", sample=False, data_dir=tmp_path, config_path=small)
    mc = pd.read_parquet(folder / "mandal_combos.parquet")
    assert mc["p"].between(0, 1).all() and (mc.groupby(["district_code", "mandal_code"])["p"].sum() >= 0.9).all()
    assert (mc["pop_min"] <= mc["population"] + 0.5).all() and (mc["population"] <= mc["pop_max"] + 0.5).all()
    ov = pd.read_parquet(folder / "combo_ac_overlap.parquet")
    assert ov.groupby(["district_code", "codes"])["share"].sum().between(0.95, 1.0001).all()
    cv = pd.read_parquet(folder / "combo_votes.parquet")
    assert len(cv) and cv["share"].dropna().between(0, 1).all() and (cv["share_p05"] <= cv["share_p95"] + 1e-9).all()
    assert set(cv["codes"]) <= set(mc["codes"])

    # F16 benchmark: a "reference plan" that is exactly our shown map must agree with it completely
    shown = am.merge(ps[["map_no", "ac_id"]], on=["map_no", "ac_id"])
    dname = dict(zip(dp["district_code"], dp["district_name"]))
    ac_no = {a: i + 1 for i, a in enumerate(sorted(ps["ac_id"]))}
    feats = []
    for m, g in shown.groupby("mandal_code"):
        top = g.sort_values("share_of_mandal").iloc[-1]           # not 'main': that name is the CLI entry point
        feats.append({"d": "M0,0", "m": m, "dist": dname[top["district_code"]], "pop": int(g["population"].sum()),
                      "ac": ac_no[top["ac_id"]], "pc": int(ps.set_index("ac_id").loc[top["ac_id"], "pc_no"]),
                      "acs": "; ".join(f"AC {ac_no[r_.ac_id]} X ({r_.share_of_mandal * 100:.4f}%)" for r_ in g.itertuples())})
    pcs = [{"no": int(pc), "name": f"P{pc}", "res": "GEN", "pop": int(g["population"].sum()), "dev": 0,
            "districts": "", "acs": [{"no": ac_no[r_.ac_id], "name": r_.ac_id, "res": "GEN", "pop": int(r_.population),
                                      "dev": 0, "dist": dname[r_.district_code], "m": ""} for r_ in g.itertuples()]}
           for pc, g in ps.groupby("pc_no")]
    plan = tmp_path / "plan" / "mapdata.json"
    plan.parent.mkdir()
    plan.write_text(json.dumps({"pcs": pcs, "feats": feats}))
    assert main(["--ingest-plan", str(plan), "--plan-name", "Self", "--data-dir", str(tmp_path)]) == 0
    folder = run_stage("benchmark", "base", sample=False, data_dir=tmp_path, config_path=small)
    bs = pd.read_parquet(folder / "benchmark_summary.parquet").set_index("check")
    assert bs.loc["mandals_matched", "reference"] == len(feats)
    assert bs.loc["people_same_ac_max_pct", "reference"] == pytest.approx(100, abs=0.01)
    assert bs.loc["ac_total", "reference"] == 266
    ba = pd.read_parquet(folder / "benchmark_ac.parquet")
    assert len(ba) == 266 and (ba["maps_exact"] >= 1).all()


def test_quick_flag_is_recorded(tmp_path):
    folder = run_stage("allocation", "base", sample=True, data_dir=tmp_path, quick=True)
    assert json.loads((folder / "manifest.json").read_text())["parameters"]["quick"] is True
