"""Independent validation of every stored result the dashboard reads (no dashboard code).

Usage (from the project folder):  python scripts/validate_results.py . base      (or alt_dtol)
Checks, against the latest successful run of each stage: population totals, 266 seats, every seat within the
tolerance on every map, SC / ST counts and ST ranking, the scenario's Lok Sabha seats (38 of 7 in base), every seat one connected piece,
the shown map, district tables, sets and combinations, past-vote shares, the urban / rural mix, no personal-data
columns. Prints PASS / FAIL per check. Needs pandas, pyarrow, pyyaml, networkx (all in requirements).
"""
import json, sys, glob, os
import numpy as np, pandas as pd, yaml
ROOT = sys.argv[1] if len(sys.argv) > 1 else "."; SCEN = sys.argv[2] if len(sys.argv) > 2 else "base"
G = f"{ROOT}/data/gold/runs"
cfg = yaml.safe_load(open(f"{ROOT}/config/config.yaml"))
SCN = next((s for s in cfg.get("model", {}).get("mvp_ensemble_scenarios", []) if s.get("id") == SCEN), {})
GEO = SCN.get("geo")                       # corrected geography version: its silver copies, else the main ones
def S_(name):
    p = f"{ROOT}/data/silver/{GEO}/{name}" if GEO else None
    return p if p and os.path.exists(p) else f"{ROOT}/data/silver/{name}"
rule = lambda k: cfg["rules"][k]["value"] if isinstance(cfg["rules"][k], dict) else cfg["rules"][k]
res = []
def chk(name, ok, detail=""):
    res.append(("PASS" if ok else "FAIL", name, detail))
def latest(stage):
    best = None
    for m in glob.glob(f"{G}/*/manifest.json"):
        j = json.load(open(m))
        if j.get("stage") == stage and j.get("scenario") == SCEN and j.get("status") == "success":
            if best is None or os.path.basename(os.path.dirname(m)).split("_")[-1] > os.path.basename(best).split("_")[-1]:
                best = os.path.dirname(m)
    return best
def rd(stage, table):
    d = latest(stage); p = f"{d}/{table}.parquet" if d else None
    return pd.read_parquet(p) if p and os.path.exists(p) else None

nodes = pd.read_parquet(S_("graph_nodes.parquet"))
TOT = int(nodes.total_population.sum()); SC = int(nodes.sc_population.sum()); ST = int(nodes.st_population.sum())
tol = float(rule("tolerance"))
_ids = [s["id"] for s in cfg["model"]["mvp_ensemble_scenarios"]]
if SCEN not in _ids:
    sys.exit(f"Unknown scenario '{SCEN}'. Use one of: {', '.join(_ids)}   e.g.  python scripts/validate_results.py . base")
scen = next(s for s in cfg["model"]["mvp_ensemble_scenarios"] if s["id"] == SCEN)
# the scenario's own seat totals (DA 2026 s.10 + s.8 first proviso), recomputed here, not taken from the code
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP
_mode = {"half_up": ROUND_HALF_UP, "floor": ROUND_FLOOR, "ceil": ROUND_CEILING}[scen.get("rounding", rule("rounding"))]
_f = Decimal(str(rule("expansion_factor")))
n_pc = int((Decimal(rule("seats_ls_current")) * _f).quantize(Decimal(1), rounding=_mode))
_raw = Decimal(rule("seats_ac_current")) * _f
n_ac = (int((_raw / n_pc).quantize(Decimal(1), rounding=ROUND_HALF_UP)) * n_pc
        if scen.get("ac_total_rule", rule("ac_total_rule")) == "nearest_multiple_of_ls"
        else int(_raw.quantize(Decimal(1), rounding=_mode)))
print(f"{SCEN}: {n_ac} Assembly seats, {n_pc} Lok Sabha seats")
basis = scen.get("tolerance_basis", rule("tolerance_basis"))

# 1 inputs
chk("graph: node ids unique", nodes.node_id.is_unique)
chk("graph: no negative populations", (nodes[["total_population", "sc_population", "st_population"]] >= 0).all().all())
chk("graph: SC+ST <= population in every block", ((nodes.sc_population + nodes.st_population) <= nodes.total_population + 0.5).all())
cens = pd.read_parquet(S_("census2011_village_pca.parquet"))
chk("graph population = census units (incl. wards)", abs(TOT - int(cens.total_population.sum())) / TOT < 0.002,
    f"graph {TOT:,} vs census units {int(cens.total_population.sum()):,}")
edges = pd.read_parquet(S_("graph_edges.parquet"))
ec = [c for c in edges.columns if c != "length"][:2]
chk("graph edges point to real blocks", edges[ec[0]].isin(nodes.node_id).all() and edges[ec[1]].isin(nodes.node_id).all())

# 2 allocation
al = rd("allocation", "allocation"); al = al[al.scenario_id == SCEN] if "scenario_id" in al else al
chk(f"allocation: {n_ac} Assembly seats", int(al.seats_ac.sum()) == n_ac, str(int(al.seats_ac.sum())))
_nd = int(scen.get("district_map", 28))
chk(f"allocation: {_nd} districts", len(al) == _nd)
chk("allocation: population = graph", int(al.population.sum()) == TOT, f"{int(al.population.sum()):,} vs {TOT:,}")
q = TOT / n_ac
chk("allocation: deviation = pop/(seats*quota)-1", np.allclose(al.district_deviation, al.population / (al.seats_ac * q) - 1, atol=1e-6))

# 3 every simulated map (reservation output = all maps, all seats)
em = rd("reservation", "ensemble_maps")
maps = em.map_no.nunique()
chk(f"maps: {maps} simulated statewide maps, {n_ac} seats each", (em.groupby("map_no").ac_id.nunique() == n_ac).all())
chk("maps: seat populations add up to the state on every map", np.allclose(em.groupby("map_no").population.sum(), TOT))
per_d = em.groupby(["map_no", "district_code"]).ac_id.nunique().unstack()
chk("maps: every district has its allocated seats on every map",
    (per_d.eq(al.set_index("district_code").seats_ac.reindex(per_d.columns), axis=1)).all().all())
if basis == "district":
    dq = em.groupby(["map_no", "district_code"]).population.transform("mean")
    dev = em.population / dq - 1
else:
    dev = em.population / q - 1
chk(f"maps: every seat within ±{tol:.0%} ({basis} average)", (dev.abs() <= tol + 1e-9).all(),
    f"max |dev| {dev.abs().max():.2%}; seats outside: {int((dev.abs() > tol + 1e-9).sum())}")
cc = em.groupby(["map_no", "category"]).size().unstack(fill_value=0)
sc_n = int(np.floor(n_ac * SC / TOT + 0.5)); st_n = int(np.floor(n_ac * ST / TOT + 0.5))
chk(f"maps: SC seats = round_half_up({n_ac} x {SC/TOT:.2%}) = {sc_n} on every map", (cc.get("SC", 0) == sc_n).all(), str(sorted(set(cc.get("SC", [0])))))
chk(f"maps: ST seats = round_half_up({n_ac} x {ST/TOT:.2%}) = {st_n} on every map", (cc.get("ST", 0) == st_n).all(), str(sorted(set(cc.get("ST", [0])))))
st_ok = []
for m, g in em.groupby("map_no"):
    stg = g[g.category == "ST"]; rest = g[g.category != "ST"]
    st_ok.append(stg.st_share.min() >= rest.st_share.max() - 1e-9 if len(stg) and len(rest) else True)
chk("maps: ST seats are the highest-ST-share seats statewide", all(st_ok), f"{sum(not x for x in st_ok)} maps break it")
pcs = em.groupby(["map_no", "pc_no"]).ac_id.nunique()
_per = n_ac // n_pc if n_ac % n_pc == 0 else None   # 266 / 38 and 259 / 37 = 7; alt_263 mixes 6 and 7
chk(f"maps: {n_pc} Lok Sabha seats" + (f", {_per} Assembly seats each" if _per else ", 6 or 7 Assembly seats each"),
    (em.groupby("map_no").pc_no.nunique() == n_pc).all() and ((pcs == _per).all() if _per else pcs.isin([6, 7]).all()))
pq_ = TOT / n_pc; pdv = em.groupby(["map_no", "pc_no"]).population.sum() / pq_ - 1
chk(f"maps: Lok Sabha seats within ±{rule('pc_tolerance'):.0%}", (pdv.abs() <= float(rule("pc_tolerance")) + 1e-9).all(), f"max {pdv.abs().max():.2%}")

# 4 contiguity of every seat on every map
asg = rd("ensemble", "ensemble_assignment")
if asg is not None:
    import networkx as nx
    Gr = nx.Graph(); Gr.add_nodes_from(nodes.node_id); Gr.add_edges_from(zip(edges[ec[0]], edges[ec[1]]))
    bad = 0; tot_seats = 0
    for (m, d, s), g in asg.groupby(["map_no", "district_code", "seat"]):
        tot_seats += 1
        if len(g) > 1 and not nx.is_connected(Gr.subgraph(g.node_id)):
            bad += 1
    chk(f"maps: every seat is one connected piece ({tot_seats:,} seats checked)", bad == 0, f"{bad} broken")
    once = asg.groupby("map_no").node_id.agg(lambda x: x.is_unique and len(x) == len(nodes))
    chk("maps: every block in exactly one seat on every map", once.all())

# 5 shown map (predicted seats)
ps = rd("mandals", "predicted_seats")
chk(f"shown map: {n_ac} seats", len(ps) == n_ac)
chk("shown map: one statewide map", ps.map_no.nunique() == 1)
chk("shown map: population adds up", int(ps.population.sum()) == TOT)
chk("shown map: SC / ST counts", (ps.category.eq("SC").sum(), ps.category.eq("ST").sum()) == (sc_n, st_n),
    f"{ps.category.eq('SC').sum()} SC, {ps.category.eq('ST').sum()} ST")
same = ps.merge(em, on=["map_no", "ac_id"], suffixes=("", "_e"))
chk("shown map: matches the simulated map it came from", len(same) == n_ac and (same.population == same.population_e).all() and (same.category == same.category_e).all())

# 6 district tables
ov = rd("mandals", "district_overview")
o = ov.set_index("district_code"); a = al.set_index("district_code")
chk("district overview: seats = allocation", (o.seats == a.seats_ac.reindex(o.index)).all())
chk("district overview: population = allocation", (o.population == a.population.reindex(o.index)).all())
for c in ("sc", "st"):
    chk(f"district overview: {c.upper()} 5th <= 95th and mean within 1 seat of the range", ((o[f"{c}_seats_p05"] <= o[f"{c}_seats_p95"]) & (o[f"{c}_seats_mean"] >= o[f"{c}_seats_p05"] - 1) & (o[f"{c}_seats_mean"] <= o[f"{c}_seats_p95"] + 1)).all())
chk("district overview: SC means sum to the state count", abs(o.sc_seats_mean.sum() - sc_n) < 1e-6 and abs(o.st_seats_mean.sum() - st_n) < 1e-6)
ds = rd("mandals", "district_sets")
okn = okp = oks = True
for r in ds.itertuples():
    seats = json.loads(r.seats); ndist = int(a.loc[r.district_code, "seats_ac"])
    okn &= len(seats) == ndist
    okp &= abs(sum(s["pop"] for s in seats) - a.loc[r.district_code, "population"]) <= 1 + 0.001 * a.loc[r.district_code, "population"]
chk("district sets: every set has the district's number of seats", okn)
chk("district sets: every set's seats add up to the district population", okp)
chk("district sets: shares between 0 and 1, never above 100% in total",
    ds.p_sop.between(0, 1).all() and (ds.groupby("district_code").p_sop.sum() <= 1 + 1e-6).all() and (ds.groupby("district_code").p.sum() <= 1 + 1e-6).all())
chk("district sets: options ordered best first", all((g.sort_values("option").p_sop.diff().dropna() <= 1e-12).all() for _, g in ds.groupby("district_code")))
sc_ = rd("mandals", "seat_combos")
chk("seat combos: shares between 0 and 1, <= 100% per seat", sc_.p.between(0, 1).all() and (sc_.groupby("ac_id").p.sum() <= 1 + 1e-6).all())
chk("seat combos: population inside its min-max", ((sc_.pop_min <= sc_.population + 0.5) & (sc_.population <= sc_.pop_max + 0.5)).all())
ms = rd("mandals", "mandal_seats")
if ms is not None and "population" in ms:
    chk("mandal table: mandal populations add up to the state", abs(int(ms.population.sum()) - TOT) <= 0.001 * TOT, f"{int(ms.population.sum()):,}")
    if "p_kept_whole" in ms: chk("mandal table: kept-whole chance between 0 and 1", ms.p_kept_whole.between(0, 1).all())

# 7 past votes on new seats
pv = rd("mandals", "predicted_seat_votes")
if pv is not None and len(pv):
    blocs = set(cfg.get("blocs", {}) if isinstance(cfg.get("blocs"), dict) else cfg.get("blocs", [])) | {"NDA"}
    s = pv[~pv.party.isin(blocs)].groupby(["ac_id", "year", "election"]).share.sum()
    chk("past votes: party shares per seat/election never above 100% (alliance rows excluded)", (s <= 1 + 1e-6).all(), f"max {s.max():.4f}")
    v = pv.dropna(subset=["share_p05", "share_p95"])
    chk("past votes: 5th <= 95th percentile, shares 0-1", (v.share_p05 <= v.share_p95 + 1e-9).all() and v.share_p05.between(0, 1).all() and v.share_p95.between(0, 1).all())
    chk("past votes: coverage between 0 and 1", pv.coverage.dropna().between(0, 1 + 1e-9).all())

# 8 urban / rural
um = rd("urban", "urban_mix"); us = rd("urban", "urban_seats")
if um is not None:
    stt = um[um.scope == "state"]
    chk(f"urban: seat types add up to {n_ac} (shown map and mean)", int(stt.seats_shown.sum()) == n_ac and abs(stt.seats_mean.sum() - n_ac) < 1e-6)
    chk("urban: district seat types add up to the state", int(um[um.scope != "state"].seats_shown.sum()) == n_ac)
    if SCN.get("urban_basis") == "ulb":     # F22: today's urban local bodies
        un = pd.read_parquet(S_("urban_now_unit.parquet"))
        urb_c, what = int(un.loc[un.urban_now, "total_population"].sum()), "today's urban bodies"
    else:
        urb_c, what = int(cens.loc[cens.rural_urban.astype(str).str.title() == "Urban", "total_population"].sum()), "census towns"
    chk(f"urban: state urban share = {what} / population", abs(stt.urban_share.iloc[0] - urb_c / TOT) < 0.005,
        f"{stt.urban_share.iloc[0]:.2%} vs {what} {urb_c / TOT:.2%}")
    chk("urban: every seat's share 0-1, 5th <= 95th, type matches the cut-offs",
        us.urban_share.between(0, 1).all() and (us.urban_share_p05 <= us.urban_share_p95 + 1e-9).all()
        and (us.seat_type == np.select([us.urban_share < rule("urban_rural_cut"), us.urban_share < rule("urban_urban_cut")], ["Rural", "Semi-urban"], "Urban")).all())
    chk("urban: chances of the three types add to 1", np.allclose(us[["p_rural", "p_semi_urban", "p_urban"]].sum(axis=1), 1))
else:
    res.append(("SKIP", "urban: not run for this scenario", ""))

# 9 no personal data in anything the dashboard reads
bad_cols = []
for d in {latest(s) for s in ("allocation", "reservation", "mandals", "urban", "pc_grouping")} - {None}:
    for f in glob.glob(f"{d}/*.parquet"):
        import pyarrow.parquet as pq
        for c in pq.ParquetFile(f).schema_arrow.names:
            if any(k in c.lower() for k in ("epic", "voter_name", "elector_name", "address", "mobile", "phone", "father")):
                bad_cols.append(f"{os.path.basename(f)}:{c}")
chk("no personal data columns (EPIC, names, addresses, phones)", not bad_cols, ", ".join(bad_cols))

# 10 config status
for k in ("tolerance", "urban_rural_cut", "urban_urban_cut"):
    st_ = cfg["rules"][k].get("status") if isinstance(cfg["rules"][k], dict) else None
    chk(f"config: {k} has a status", st_ in ("CONFIRMED", "PENDING", "ASSUMED"), str(st_))

print(f"SCENARIO {SCEN}: {maps} maps | runs: " + ", ".join(f"{s}={os.path.basename(latest(s) or '-')[:22]}" for s in ("allocation", "ensemble", "reservation", "mandals", "urban")))
for r in res: print(f"  {r[0]:4}  {r[1]}" + (f"   [{r[2]}]" if r[2] else ""))
print(f"  -> {sum(r[0]=='PASS' for r in res)} pass, {sum(r[0]=='FAIL' for r in res)} fail, {sum(r[0]=='SKIP' for r in res)} skipped")
