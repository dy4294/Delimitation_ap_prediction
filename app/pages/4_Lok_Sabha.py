"""Lok Sabha: the 38 Lok Sabha seats of the illustrative map, each built from whole new Assembly seats.

One self-contained interactive view (SVG map + seat panel + table of all 38 seats) so hovering and clicking never
re-run the page. Reads batch outputs only (stages pc_grouping, reservation, mandals; `delim --map-shapes`).
Displays only; describes one simulated map and how often its features recur across all simulated maps.
"""
from __future__ import annotations

import json
import math
from collections import Counter

import pandas as pd
import streamlit as st

st.set_page_config(page_title="Lok Sabha · AP Delimitation", page_icon="🗺️", layout="wide",
                   initial_sidebar_state="collapsed")

import theme  # noqa: E402
from common import config, data_or_stop, page_header, scenario_sidebar  # noqa: E402
from delimitation.dashboard import reserved_odds, seat_labels  # noqa: E402

theme.inject()
cfg = config()
D = data_or_stop()
scenario = scenario_sidebar(D, cfg)
dash = cfg.raw.get("dashboard", {})
SHORT = dash.get("short_names", {})

page_header(D, scenario, cfg, "Lok Sabha seats",
            "The 38 Lok Sabha seats on the illustrative map, each made of whole new Assembly seats; hover or click.")

seats = D.table("predicted_seats", scenario)
dist = D.districts(scenario)
need = [seats.empty, dist.empty, "silver.map_mandals" not in D.tables, not D.has("predicted_mandals")]
if any(need) or "pc_no" not in seats:
    theme.alert("This page needs the Lok Sabha grouping, the reservation and the mandals steps, plus map shapes.",
                "warning")
    st.code(f"delim --stage pc_grouping --scenario {scenario}\ndelim --stage reservation --scenario {scenario}\n"
            f"delim --map-shapes\ndelim --stage mandals --scenario {scenario}", language="bash")
    st.stop()


def _short(n: str) -> str:
    n = str(n)
    return SHORT.get(n, n)


@st.cache_data(show_spinner="Drawing the Lok Sabha map…", max_entries=4)
def build(scenario: str, token: str) -> dict:  # noqa: C901  (token: rebuild when the run changes)
    seats_ = D.table("predicted_seats", scenario)
    dist_ = D.districts(scenario)
    dname = dict(zip(dist_["district_code"], dist_["district_name"]))
    map_no = int(seats_["map_no"].iloc[0]) if "map_no" in seats_ else None
    n_maps = int(dist_["maps"].max()) if "maps" in dist_ else 0
    labels = seat_labels(seats_, {k: _short(v) for k, v in dname.items()})

    mand = D.table("mandal_seats", scenario)
    mname = {c: str(n).split(" H/O")[0].split(" H/o")[0].title() for c, n in zip(mand["mandal_code"], mand["mandal_name"])}
    mpop = dict(zip(mand["mandal_code"], mand["population"]))
    pm = D.table("predicted_mandals", scenario).set_index("mandal_code")

    # --- seat names: an Assembly seat by its largest mandal; a Lok Sabha seat by today's constituency giving most people
    ac_names = D.ac_names()
    ctn = D.table("current_to_new", scenario)
    pc_of = dict(zip(seats_["ac_id"], seats_["pc_no"].astype(int)))
    pc_name = {}
    if len(ctn):
        c = ctn[ctn["ac_2008"].astype(str).str.isdigit()].copy()
        c["pc"] = c["predicted_seat"].map(pc_of)
        top = c.groupby(["pc", "ac_2008"])["population"].sum().reset_index().sort_values("population", ascending=False)
        used = Counter()
        for pc, g in top.groupby("pc", sort=False):
            for a in g["ac_2008"]:
                nm = ac_names.get(int(a), str(a)).replace(" (City)", "").split(" (")[0]
                if used[nm] == 0:
                    pc_name[int(pc)] = nm
                    used[nm] += 1
                    break
    anchor = dict(zip(seats_["ac_id"], seats_.get("anchor", pd.Series(dtype=str))))

    # --- Lok Sabha seats on the shown map (reservation stage gives category; recompute size from the seats)
    pcr = D.table("pc_reservation", scenario) if D.has("pc_reservation") else pd.DataFrame()
    pcr = pcr[pcr["map_no"] == map_no] if len(pcr) and map_no is not None else pd.DataFrame()
    pc_cat = dict(zip(pcr["pc_no"].astype(int), pcr["category"])) if len(pcr) else {}
    total_pop = float(seats_["population"].sum())
    n_pc = int(seats_["pc_no"].nunique())
    ideal_pc, ideal_ac = total_pop / n_pc, total_pop / len(seats_)

    # how often each district combination of a Lok Sabha seat appears across all simulated maps
    pcs_all = D.table("pc_summary", scenario) if D.has("pc_summary") else pd.DataFrame()
    combo_maps, two_counts = {}, []
    if len(pcs_all) and "district_codes" in pcs_all:
        per_map = pcs_all.groupby("map_no")["district_codes"].apply(lambda s: set(s))
        n_all = len(per_map)
        cnt = Counter(dc for s in per_map for dc in s)
        combo_maps = {k: (v, n_all) for k, v in cnt.items()}
        two_counts = sorted(int((pcs_all[pcs_all["map_no"] == m]["districts"] > 1).sum()) for m in per_map.index)

    # --- projection: lon/lat -> SVG, 1000 px wide
    shapes = D.silver_rows("map_mandals")
    shapes["mandal_code"] = shapes["mandal_2011_code"].astype(str).str.zfill(5)
    shapes["poly"] = shapes["ring"].map(json.loads)
    lons = [p[0] for r in shapes["poly"] for p in r]
    lats = [p[1] for r in shapes["poly"] for p in r]
    lo0, lo1, la0, la1 = min(lons), max(lons), min(lats), max(lats)
    kx = math.cos(math.radians((la0 + la1) / 2))
    W = 1000.0
    s = W / ((lo1 - lo0) * kx)
    H = round((la1 - la0) * s, 1)

    def path(pts, close=True) -> str:
        out, last = [], None
        for lon, lat in pts:
            q = (round((lon - lo0) * kx * s, 1), round((la1 - lat) * s, 1))
            if q != last:
                out.append(f"{q[0]:g},{q[1]:g}")
                last = q
        if len(out) < 2:
            return ""
        return "M" + "L".join(out) + ("Z" if close else "")

    feats = []
    for r in shapes.itertuples():
        sid = pm["predicted_seat"].get(r.mandal_code, "") if r.mandal_code in pm.index else ""
        d = path(r.poly)
        if not d or not sid:
            continue
        touched = int(pm["seats_touched"].get(r.mandal_code, 1) or 1) if "seats_touched" in pm else 1
        share = pm["share_in_predicted_seat"].get(r.mandal_code) if "share_in_predicted_seat" in pm else None
        feats.append({"d": d, "ac": sid, "pc": pc_of.get(sid, 0), "m": mname.get(r.mandal_code, r.mandal_code),
                      "dist": _short(dname.get(sid.rsplit("-", 1)[0], "")), "pop": int(mpop.get(r.mandal_code, 0) or 0),
                      "split": touched > 1, "share": None if share is None or pd.isna(share) else round(float(share), 2)})

    # --- lines: Assembly borders, Lok Sabha borders, district borders (from the village-level seat borders)
    lines = D.seat_lines(scenario, None)
    acb, pcb, db = [], [], []
    for r in lines.itertuples():
        d = path(json.loads(r.path), close=False)
        if not d:
            continue
        a, b = r.seat_a, r.seat_b or ""
        if not b or pc_of.get(a) != pc_of.get(b):
            pcb.append(d)
        elif a != b:
            acb.append(d)
        if b and r.district_code != r.district_b:
            db.append(d)

    # label positions: centre of each Lok Sabha seat's mandals, weighted by area of the bounding box
    def centre(rows):
        xs = [float(p.split(",")[0]) for f in rows for p in f["d"][1:-1].split("L")]
        ys = [float(p.split(",")[1]) for f in rows for p in f["d"][1:-1].split("L")]
        return round(sum(xs) / len(xs), 1), round(sum(ys) / len(ys), 1)

    by_pc = {}
    for f in feats:
        by_pc.setdefault(f["pc"], []).append(f)

    pcs, acs_out = [], {}
    for pc, g in seats_.groupby("pc_no"):
        pc = int(pc)
        pop = float(g["population"].sum())
        sc = float((g["population"] * g["sc_share"]).sum() / pop) if "sc_share" in g else float("nan")
        stv = float((g["population"] * g["st_share"]).sum() / pop) if "st_share" in g else float("nan")
        dcodes = sorted(set(g["district_code"]))
        dcount = Counter(g["district_code"])
        key = ";".join(dcodes)
        k_n = combo_maps.get(key)
        acl = []
        for r in g.sort_values("ac_id").itertuples():
            cat, k, tot = reserved_odds(r)
            a = getattr(r, "anchor", None)
            acl.append({"id": r.ac_id, "name": labels.get(r.ac_id, r.ac_id).split(" (")[0],
                        "around": mname.get(str(a), "") if a else "",
                        "res": cat if cat in ("SC", "ST") else "GEN",
                        "odds": f"{k}/{tot} maps" if k is not None else "",
                        "pop": int(r.population), "dev": round(100 * float(r.deviation), 1),
                        "m": str(r.mandals).replace(" H/O", "").replace(" H/o", "")[:220],
                        "sure": None if pd.isna(getattr(r, "p_grouping_sop", float("nan")))
                        else round(100 * float(r.p_grouping_sop))})
            acs_out[r.ac_id] = {"pc": pc, "res": acl[-1]["res"], "dev": acl[-1]["dev"]}
        cx, cy = centre(by_pc[pc]) if pc in by_pc else (0, 0)
        pcs.append({"no": pc, "name": pc_name.get(pc, f"Lok Sabha {pc}"),
                    "res": pc_cat.get(pc, "GEN") if pc_cat.get(pc) in ("SC", "ST") else "GEN",
                    "pop": int(pop), "dev": round(100 * (pop / ideal_pc - 1), 1),
                    "sc": round(100 * sc, 1), "st": round(100 * stv, 1),
                    "districts": " + ".join(f"{_short(dname.get(dc, dc))} ({dcount[dc]})" for dc in dcodes),
                    "nd": len(dcodes), "same": list(k_n) if k_n else None, "lx": cx, "ly": cy, "acs": acl})
    pcs.sort(key=lambda p: p["no"])

    ac_cat = Counter(a["res"] for p in pcs for a in p["acs"])
    pc_catc = Counter(p["res"] for p in pcs)
    always = sorted(((k, v) for k, (v, n) in combo_maps.items() if n and v == n and ";" in k), key=lambda kv: kv[0])
    return {"W": W, "H": H, "feats": feats, "acb": acb, "pcb": pcb, "db": db, "pcs": pcs, "acs": acs_out,
            "idealpc": int(ideal_pc), "idealac": int(ideal_ac), "nmaps": n_maps, "map_no": map_no,
            "nac": len(seats_), "one_dist": sum(1 for p in pcs if p["nd"] == 1),
            "pc_sc": pc_catc.get("SC", 0), "pc_st": pc_catc.get("ST", 0),
            "ac_sc": ac_cat.get("SC", 0), "ac_st": ac_cat.get("ST", 0),
            "maxdev": round(max(abs(100 * (p["pop"] / ideal_pc - 1)) for p in pcs), 1) if pcs else 0,
            "two_min": min(two_counts) if two_counts else None, "two_max": max(two_counts) if two_counts else None,
            "two_maps": len(two_counts),
            "always": [" + ".join(_short(dname.get(x, x)) for x in k.split(";")) for k, _ in always]}


token = f"{cfg.version}|{len(seats)}|{int(seats['map_no'].iloc[0]) if 'map_no' in seats else ''}|" \
        f"{int(seats['population'].sum())}|{seats['pc_no'].astype(str).str.cat()[:200]}"
data = build(scenario, token)
quick = D.maps_from_quick_run(scenario)

tol = cfg.rules.get("tolerance")
pc_tol = cfg.rules.get("pc_tolerance")
acs_per = cfg.rules.get("ac_per_pc_allowed")
notes = {
    "tol": f"±{float(tol.value):.0%}" if tol else "±10%",
    "pctol": f"±{float(pc_tol.value):.0%}" if pc_tol else "±10%",
    "acper": " or ".join(str(x) for x in acs_per.value) if acs_per and isinstance(acs_per.value, (list, tuple))
    else "6–7",
    "quick": bool(quick),
}

HTML = r"""<!DOCTYPE html><html><head><meta charset="utf-8">
<style>
:root{--ink:#101828;--mut:#475467;--line:#e4e7ec;--panel:#fff;--bg:#f9fafb;--brand:#465fff;--band:#1d2939;--acc:#d92d6b;--st:#0b8f6a}
*{box-sizing:border-box;min-width:0}
body{margin:0;background:transparent;color:var(--ink);font:15px/1.5 "Source Sans 3","Source Sans Pro",system-ui,-apple-system,"Segoe UI",sans-serif}
h2,h3{margin:0;line-height:1.15}
.band{background:var(--band);color:#fff;border-radius:14px;padding:18px 22px 16px}
.band h2{font-size:24px;font-weight:700;max-width:46ch}
.band p{color:#d0d5dd;margin:6px 0 0;max-width:95ch;font-size:14px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px 24px;margin-top:14px}
.kpis div{font-size:13px;color:#d0d5dd}.kpis b{display:block;font-size:26px;line-height:1.1;color:#fff;font-weight:700}
.kpis b.a{color:#ff7aa8}
.ctl{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:14px 0 10px}
.ctl span{font-size:13px;color:var(--mut);margin-right:4px}
.ctl button{font-weight:600;font-size:14px;font-family:inherit;min-height:36px;padding:0 14px;border:1px solid var(--line);background:#fff;color:var(--ink);border-radius:8px;cursor:pointer}
.ctl button[aria-pressed=true]{background:var(--brand);color:#fff;border-color:var(--brand)}
.ctl button:focus-visible{outline:3px solid #9bb0ff;outline-offset:2px}
.ctl .clear{margin-left:auto;color:var(--mut)}
.grid{display:grid;grid-template-columns:minmax(0,1fr) 340px;gap:14px}
@media(max-width:900px){.grid{grid-template-columns:minmax(0,1fr)}}
.mapbox{background:#fff;border:1px solid var(--line);border-radius:12px;position:relative;min-height:300px;padding:6px}
#map{width:100%;height:auto;display:block;max-height:720px}
#map path.m{stroke:#fff;stroke-width:.25;cursor:pointer;transition:opacity .12s}
#map path.m.dim{opacity:.22}
#map path.m:hover{stroke:#101828;stroke-width:.8}
.mark{position:absolute;right:10px;bottom:8px;font-size:11px;color:#667085;background:rgba(255,255,255,.85);padding:2px 6px;border-radius:4px}
#tip{position:absolute;pointer-events:none;background:var(--band);color:#fff;font-size:12.5px;padding:7px 10px;border-radius:8px;display:none;max-width:270px;line-height:1.4;z-index:3}
aside{background:#fff;border:1px solid var(--line);border-radius:12px;padding:14px 16px;max-height:740px;overflow:auto}
aside h2{font-size:22px}
.tag{display:inline-block;font-weight:700;font-size:12px;padding:1px 7px;border-radius:999px;background:var(--acc);color:#fff;margin-left:6px;vertical-align:middle}
.tag.ST{background:var(--st)}.tag.GEN{background:#eaecf0;color:#344054}
.eye{font-size:11px;letter-spacing:.06em;text-transform:uppercase;color:var(--brand);font-weight:700}
aside dl{display:grid;grid-template-columns:auto 1fr;gap:3px 12px;margin:10px 0;font-size:14px}aside dt{color:var(--mut)}aside dd{margin:0;font-weight:600}
aside p{font-size:13.5px;color:var(--mut);margin:8px 0 0}
.acl{margin:6px 0 0;padding:0;list-style:none;font-size:13.5px}.acl li{padding:7px 0;border-top:1px solid var(--line)}.acl small{color:var(--mut)}
.acl li.on{background:#eef1ff;margin:0 -8px;padding:7px 8px;border-radius:6px}
.legend{display:flex;flex-wrap:wrap;gap:6px 16px;font-size:13px;color:var(--mut);margin-top:8px;align-items:center}
.legend i{display:inline-block;width:13px;height:13px;border-radius:3px;vertical-align:-2px;margin-right:6px}
.legend .ln{display:inline-block;width:22px;height:0;border-top:2.4px solid #101828;vertical-align:3px;margin-right:6px}
.legend .ln.t{border-top-width:1px;opacity:.7}.legend .ln.d{border-top:1.6px dashed #101828;opacity:.6}
.sec{margin-top:18px}.sec h3{font-size:19px;margin-bottom:8px}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:10px}
.stat{background:#fff;border:1px solid var(--line);border-radius:12px;padding:12px 14px}
.stat b{display:block;font-size:22px}.stat span{font-size:13px;color:var(--mut)}
.bars{margin-top:6px}.bar{display:flex;align-items:center;gap:8px;font-size:12.5px;margin:3px 0}
.bar .t{flex:1;height:8px;background:#f2f4f7;border-radius:4px;overflow:hidden}.bar .f{height:100%;background:var(--brand)}
.bar .l{width:150px;color:var(--mut)}.bar .v{width:46px;text-align:right;font-variant-numeric:tabular-nums}
.tw{border:1px solid var(--line);border-radius:12px;background:#fff;overflow-x:auto}
table{border-collapse:collapse;width:100%;font-size:13.5px}
th,td{padding:7px 10px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
th{font-weight:600;color:var(--mut);background:#f9fafb;position:sticky;top:0;z-index:1}
td.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
tr.r{cursor:pointer}tr.r:hover,tr.r.on{background:#eef1ff}
.res{font-weight:700}.res.SC{color:var(--acc)}.res.ST{color:var(--st)}
.dot{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:6px}
.dev.bad{color:#b42318;font-weight:600}
.notes ul{margin:0;padding-left:20px;max-width:100ch;font-size:14px;color:#344054}.notes li{margin:5px 0}
</style></head><body>
<div class="band">
  <h2 id="h"></h2><p id="hp"></p>
  <div class="kpis" id="kpis"></div>
</div>
<div class="ctl" role="group" aria-label="Colour map by"><span>Colour by</span>
  <button data-m="pc" aria-pressed="true">Lok Sabha seat</button>
  <button data-m="ac" aria-pressed="false">Assembly seat</button>
  <button data-m="pcres" aria-pressed="false">Lok Sabha reservation</button>
  <button data-m="res" aria-pressed="false">Assembly reservation</button>
  <button data-m="dev" aria-pressed="false">Size vs average</button>
  <button class="clear" id="clr" hidden>✕ Clear selection</button>
</div>
<div class="grid">
  <div class="mapbox"><svg id="map" role="img" aria-label="Map of Andhra Pradesh mandals coloured by Lok Sabha seat"></svg>
    <div id="tip"></div><div class="mark" id="mark"></div></div>
  <aside id="info"></aside>
</div>
<div class="legend" id="legend"></div>

<div class="sec"><h3>How stable is this layout across the simulated maps</h3><div class="stats" id="stats"></div></div>

<div class="sec"><h3>All Lok Sabha seats and their Assembly seats</h3>
<div class="tw"><table id="tbl"><thead><tr><th>#</th><th>Lok Sabha seat (our name)</th><th>Reservation</th><th>People (2011)</th><th>vs average</th><th>SC %</th><th>ST %</th><th>Districts (Assembly seats)</th><th>Same districts in (maps)</th></tr></thead><tbody></tbody></table></div></div>

<div class="sec notes"><h3>Rules used, and where this could be wrong</h3><ul id="notes"></ul></div>
<script>
const D=__DATA__, N=__NOTES__;
const $=id=>document.getElementById(id), svg=$('map'), tip=$('tip'), info=$('info'), tb=document.querySelector('#tbl tbody'), lg=$('legend');
const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt=n=>Number(n).toLocaleString('en-IN'), f1=v=>Number(v).toFixed(1), sg=v=>(v>0?'+':'')+Number(v).toFixed(1);
let mode='pc', sel=0, selAc='', pcBy={};
D.pcs.forEach(p=>pcBy[p.no]=p);
const pcCol=no=>`hsl(${(no*137.508)%360} ${52+(no%3)*10}% ${56+(no%4)*5}%)`;
const acCol=id=>{let h=0;for(const c of id)h=(h*31+c.charCodeAt(0))>>>0;return `hsl(${h%360} ${45+(h>>9)%25}% ${58+(h>>4)%18}%)`};
const resCol={GEN:'#d0d5dd',SC:'#d92d6b',ST:'#0b8f6a'};
const devCol=d=>{const t=Math.max(-1,Math.min(1,d/10));return t<0?`hsl(215 75% ${92-(-t)*48}%)`:`hsl(345 75% ${92-t*46}%)`};
function col(f){const p=pcBy[f.pc];if(!p)return '#eee';
  if(mode==='pc')return pcCol(f.pc); if(mode==='ac')return acCol(f.ac);
  if(mode==='pcres')return resCol[p.res];
  if(mode==='res'){const a=D.acs[f.ac];return resCol[a?a.res:'GEN']} return devCol(p.dev)}
// header + KPIs
$('h').textContent=`Andhra Pradesh: ${D.pcs.length} Lok Sabha seats, each made of whole Assembly seats`;
$('hp').textContent=`One illustrative simulated map (not the Delimitation Commission's): ${D.nac} Assembly seats grouped into ${D.pcs.length} Lok Sabha seats of ${N.acper} Assembly seats each. `+
  (D.nmaps?`Stability figures compare it with all ${D.nmaps} simulated maps.`:'')+(N.quick?' QUICK test run: figures are rough.':'');
$('kpis').innerHTML=[
 [`${D.pcs.length} · ${D.nac}`,'Lok Sabha · Assembly seats'],
 [`${D.one_dist} of ${D.pcs.length}`,'Lok Sabha seats inside one district'],
 [`${D.pc_sc} SC · ${D.pc_st} ST`,`Lok Sabha reserved; ${D.ac_sc} SC · ${D.ac_st} ST Assembly`,'a'],
 [`±${f1(D.maxdev)}%`,`largest Lok Sabha size gap (limit ${N.pctol})`],
 [fmt(D.idealpc),'average Lok Sabha seat (people, 2011)']].map(([b,t,c])=>`<div><b class="${c||''}">${b}</b>${t}</div>`).join('');
$('mark').textContent='Illustrative simulated map · not official'+(N.quick?' · QUICK run':'');
// map
svg.setAttribute('viewBox',`0 0 ${D.W} ${D.H}`);
const ns='http://www.w3.org/2000/svg', frag=document.createDocumentFragment();
D.feats.forEach(f=>{const e=document.createElementNS(ns,'path');e.setAttribute('d',f.d);e.setAttribute('class','m');e._f=f;frag.appendChild(e)});
svg.appendChild(frag);
const mk=(arr,st)=>{const e=document.createElementNS(ns,'path');e.setAttribute('d',arr.join(''));e.setAttribute('style',st+';fill:none;pointer-events:none');svg.appendChild(e);return e};
mk(D.acb,'stroke:#101828;stroke-width:.45;opacity:.55');
mk(D.db,'stroke:#101828;stroke-width:.9;stroke-dasharray:3 2;opacity:.6');
mk(D.pcb,'stroke:#101828;stroke-width:1.7;stroke-linejoin:round');
const hl=document.createElementNS(ns,'g');svg.appendChild(hl);
D.pcs.forEach(p=>{const t=document.createElementNS(ns,'text');t.setAttribute('x',p.lx);t.setAttribute('y',p.ly);t.textContent=p.no;
  t.setAttribute('style','font:700 16px system-ui,sans-serif;text-anchor:middle;dominant-baseline:middle;fill:#fff;paint-order:stroke;stroke:#101828;stroke-width:4px;pointer-events:none');svg.appendChild(t)});
const paths=[...svg.querySelectorAll('path.m')];
function paint(){
  paths.forEach(e=>{const f=e._f;e.style.fill=col(f);e.classList.toggle('dim',!!sel&&f.pc!==sel);e.style.strokeWidth=sel&&f.pc===sel?'.6':''});
  lg.innerHTML=(mode==='pc'?'<span>Each colour is one Lok Sabha seat; numbers are our labels.</span>'
   :mode==='ac'?'<span>Each colour is one Assembly seat (mandal coloured by the seat holding most of its people).</span>'
   :mode==='pcres'?Object.entries(resCol).map(([k,c])=>`<span><i style="background:${c}"></i>${k==='GEN'?'General':k} Lok Sabha seat</span>`).join('')
   :mode==='res'?Object.entries(resCol).map(([k,c])=>`<span><i style="background:${c}"></i>${k==='GEN'?'General':k} Assembly seat</span>`).join('')
   :[-10,-5,0,5,10].map(v=>`<span><i style="background:${devCol(v)}"></i>${v>0?'+':''}${v}%</span>`).join('')+`<span>Lok Sabha seat size vs average ${fmt(D.idealpc)}</span>`)
   +'<span><span class="ln"></span>Lok Sabha border</span><span><span class="ln t"></span>Assembly border</span><span><span class="ln d"></span>district border</span>';
  document.querySelectorAll('.ctl button[data-m]').forEach(b=>b.setAttribute('aria-pressed',b.dataset.m===mode));
  $('clr').hidden=!sel;
}
function intro(){
  info.innerHTML=`<div class="eye">State</div><h2>Pick a Lok Sabha seat</h2>
  <p>Hover a mandal to see its seats; click it, or a row in the table, for the seat's story. Thick lines are Lok Sabha borders, thin lines Assembly borders, dashed lines district borders.</p>
  <dl><dt>Lok Sabha seats</dt><dd>${D.pcs.length}</dd><dt>Assembly seats</dt><dd>${D.nac}</dd><dt>Average Lok Sabha seat</dt><dd>${fmt(D.idealpc)}</dd><dt>Average Assembly seat</dt><dd>${fmt(D.idealac)}</dd>
  <dt>Seats crossing a district line</dt><dd>${D.pcs.length-D.one_dist}</dd></dl>
  <p>Biggest gaps from the average size:</p><div class="bars">${[...D.pcs].sort((a,b)=>Math.abs(b.dev)-Math.abs(a.dev)).slice(0,6).map(p=>bar(`${p.no}. ${p.name}`,Math.abs(p.dev),10,sg(p.dev)+'%')).join('')}</div>`;
}
function bar(l,v,max,txt){return `<div class="bar"><span class="l">${esc(l)}</span><span class="t"><span class="f" style="display:block;width:${Math.min(100,100*v/max)}%"></span></span><span class="v">${txt}</span></div>`}
function show(no,ac){
  sel=no;selAc=ac||'';const p=pcBy[no];
  const same=p.same?`${p.same[0]} of ${p.same[1]} maps`:'—';
  info.innerHTML=`<div class="eye">Lok Sabha seat ${p.no}</div><h2>${esc(p.name)}${p.res!=='GEN'?`<span class="tag ${p.res}">${p.res}</span>`:''}</h2>
  <dl><dt>People (2011)</dt><dd>${fmt(p.pop)}</dd><dt>vs average</dt><dd class="dev ${Math.abs(p.dev)>10?'bad':''}">${sg(p.dev)}%</dd>
  <dt>SC / ST</dt><dd>${f1(p.sc)}% / ${f1(p.st)}%</dd><dt>Districts</dt><dd>${esc(p.districts)}</dd><dt>Same districts in</dt><dd>${same}</dd></dl>
  <h3 style="font-size:15px;margin-top:10px">${p.acs.length} Assembly seats</h3><ol class="acl">${p.acs.map(a=>`<li class="${a.id===selAc?'on':''}"><b>${esc(a.name)}</b>${a.res!=='GEN'?` <span class="tag ${a.res}">${a.res}${a.odds?' · '+a.odds:''}</span>`:''}
   · ${fmt(a.pop)} (${sg(a.dev)}%)<br><small>${a.around&&!a.m.startsWith(a.around)?'around '+esc(a.around)+' · ':''}${esc(a.m)}${a.sure!=null?` · same mandals in ${a.sure}% of maps`:''}</small></li>`).join('')}</ol>
  <p>Seat names are our labels (Lok Sabha: today's constituency giving it most people). One simulated map; the table's last column shows how often the same district mix recurs.</p>`;
  tb.querySelectorAll('tr').forEach(r=>r.classList.toggle('on',+r.dataset.no===no));paint();
}
function clear(){sel=0;selAc='';tb.querySelectorAll('tr.on').forEach(r=>r.classList.remove('on'));intro();paint()}
document.querySelectorAll('.ctl button[data-m]').forEach(b=>b.onclick=()=>{mode=b.dataset.m;paint()});
$('clr').onclick=clear;
document.addEventListener('keydown',e=>{if(e.key==='Escape')clear()});
svg.addEventListener('mousemove',ev=>{const f=ev.target._f;if(!f){tip.style.display='none';return}
  const p=pcBy[f.pc],a=D.acs[f.ac],b=svg.parentNode.getBoundingClientRect(),acn=(p&&p.acs.find(x=>x.id===f.ac)||{}).name||f.ac;
  tip.innerHTML=`<b>${esc(f.m)}</b> mandal · ${esc(f.dist)}<br>${fmt(f.pop)} people${f.split?' · split between seats':''}<br>Assembly: <b>${esc(acn)}</b>${a&&a.res!=='GEN'?' ('+a.res+')':''}${f.split&&f.share!=null?` (${Math.round(f.share*100)}% of the mandal)`:''}<br>Lok Sabha ${p.no}: <b>${esc(p.name)}</b>${p.res!=='GEN'?' ('+p.res+')':''} · ${sg(p.dev)}%`;
  tip.style.display='block';tip.style.left=Math.min(ev.clientX-b.left+14,b.width-280)+'px';tip.style.top=(ev.clientY-b.top+14)+'px'});
svg.addEventListener('mouseleave',()=>tip.style.display='none');
svg.addEventListener('click',ev=>{const f=ev.target._f;if(f)show(f.pc,f.ac)});
// table
tb.innerHTML=D.pcs.map(p=>`<tr class="r" data-no="${p.no}" tabindex="0"><td class="n">${p.no}</td><td><span class="dot" style="background:${pcCol(p.no)}"></span><b>${esc(p.name)}</b></td>
 <td class="res ${p.res}">${p.res==='GEN'?'General':p.res}</td><td class="n">${fmt(p.pop)}</td><td class="n dev ${Math.abs(p.dev)>10?'bad':''}">${sg(p.dev)}%</td><td class="n">${f1(p.sc)}</td><td class="n">${f1(p.st)}</td>
 <td>${esc(p.districts)}<br><small style="color:#667085">${p.acs.map(a=>esc(a.name+(a.res!=='GEN'?' ('+a.res+')':''))).join(' · ')}</small></td>
 <td class="n">${p.same?p.same[0]+'/'+p.same[1]:'—'}</td></tr>`).join('');
tb.querySelectorAll('tr').forEach(r=>{const go=()=>{show(+r.dataset.no);svg.scrollIntoView({behavior:'smooth',block:'center'})};r.onclick=go;r.onkeydown=e=>{if(e.key==='Enter')go()}});
// stability stats
const st=[];
st.push(`<div class="stat"><b>${D.one_dist} of ${D.pcs.length}</b><span>Lok Sabha seats inside one district on this map${D.two_min!=null?`; across ${D.two_maps} maps, ${D.two_min}–${D.two_max} seats cross a district line`:''}.</span></div>`);
const sames=D.pcs.filter(p=>p.same).map(p=>p.same[0]/p.same[1]);
if(sames.length){const hi=sames.filter(x=>x>=0.9).length;st.push(`<div class="stat"><b>${hi} of ${D.pcs.length}</b><span>Lok Sabha seats whose district mix appears on 9 in 10 simulated maps or more.</span></div>`)}
if(D.always.length)st.push(`<div class="stat"><b>${D.always.length}</b><span>district pairings on every map: ${D.always.map(esc).join(', ')}.</span></div>`);
const out=D.pcs.filter(p=>Math.abs(p.dev)>5).length;
st.push(`<div class="stat"><b>${out} of ${D.pcs.length}</b><span>Lok Sabha seats more than ±5% from the average size (limit ${N.pctol}).</span>
 <div class="bars">${[[-10,-5],[-5,0],[0,5],[5,10]].map(([a,b])=>{const n=D.pcs.filter(p=>p.dev>=a&&p.dev<b).length;return bar(`${a>0?'+':''}${a}% to ${b>0?'+':''}${b}%`,n,D.pcs.length,n)}).join('')}</div></div>`);
$('stats').innerHTML=st.join('');
// notes
$('notes').innerHTML=[
 `<b>Assembly seats</b> stay inside one district, are contiguous, use whole mandals where population allows, and are within ${N.tol} of the average ${fmt(D.idealac)} people (2011 Census).`,
 `<b>Lok Sabha seats</b> are ${N.acper} whole Assembly seats, within ${N.pctol} of ${fmt(D.idealpc)} people; a seat may cross a district line only where the grouping needs it.`,
 `<b>Reservation</b>: ${D.pc_sc} SC and ${D.pc_st} ST Lok Sabha seats, ${D.ac_sc} SC and ${D.ac_st} ST Assembly seats on this map, ST first then SC by population share. Which areas are reserved changes between maps; the Assembly tags show on how many maps the same area is reserved.`,
 `<b>Split mandals</b>: a big mandal can be shared by two seats; the map colours a mandal by the seat holding most of its people (hover says when it is split).`,
 `<b>One map of ${D.nmaps||'many'}</b>: this is the statewide map whose Assembly seats are the most common under this model's rules (from the Delimitation Act and the 2008 guidelines, set in config; not an official map); it is illustrative, not a forecast. "Same districts in" is the share of all simulated maps that have a Lok Sabha seat with exactly this mix of districts.`,
 `<b>Names</b> are our labels: Assembly seats by district and number, Lok Sabha seats by today's constituency that gives them most people. Neutral: the page describes possible maps and recommends none.`
].map(x=>`<li>${x}</li>`).join('');
intro();paint();
const fit=()=>{try{if(window.frameElement)window.frameElement.style.height=(document.documentElement.scrollHeight+4)+'px'}catch(e){}};
fit();new ResizeObserver(fit).observe(document.body);
</script></body></html>"""

html = HTML.replace("__DATA__", json.dumps(data, separators=(",", ":"))).replace("__NOTES__", json.dumps(notes))
st.components.v1.html(html, height=2600, scrolling=False)
