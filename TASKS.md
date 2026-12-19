# TASKS.md — project to-do list

How to use: work top to bottom. Tick `- [x]` and add `(done YYYY-MM-DD)` when a task is finished **and** `pytest -q` passes.
Claude: run `/next-task`.

Legend: **Owner** = role responsible · **Dep** = tasks that must be done first · **DoD** = definition of done

---

## Phase 0 — Setup and formula library
- [x] T0.1 Create project structure, CLAUDE.md, config.yaml, slash commands — Owner: Architect (done 2026-12-06)
- [x] T0.2 Code formulas F1–F15 as tested Python functions — Owner: Data scientist (done 2026-12-06)
- [x] T0.3 Unit tests for every formula (26 tests passing) — Owner: Data scientist (done 2026-12-06)
- [x] T0.4 Plain-language formula guide `docs/FORMULAS.md` — Owner: Analyst (done 2026-12-06)
- [x] T0.5 Push to a shared Git repo (GitHub / Azure DevOps). MVP: no CI/CD — run `pytest -q` locally before every commit — Owner: Architect (done 2026-12-06)
- [x] T0.6 Set up local data store (Parquet + one DuckDB file `data/delimitation.duckdb`) and a stage runner `python -m delimitation.pipeline --stage <name> --scenario <id>` that writes each run to `data/gold/runs/<run_id>/` with `manifest.json`; pin deps in `requirements.lock` — Owner: Data engineer — DoD: allocation stage runs end to end on toy data (done 2026-12-06)
- [x] T0.7 Decide the 3 open questions and record in config.yaml: (a) 28 vs 13 district base, (b) bloc definitions (NDA combined vs TDP/JSP/BJP separate), (c) internal vs published tool — Owner: Analyst + sponsor (done 2026-12-06: 28 districts headline, NDA combined, internal tool; backup location still to decide)

## Phase 1 — Data foundation (critical path: start T1.4 and T1.6 early)
- [ ] T1.1 Census 2011 → bronze. **Mandal population + district SC/ST imported (2026-12-06)** via `delim --ingest-reference`. **Village/town/ward PCA TV for present-day AP built and verified (2026-12-10)**: `delim --ingest-census-village <folder>` (code + tests on branch `t1.1-census-village`). **Remaining:** copy the census files into `data/bronze/census2011/` on the data machine and run it; check the LGD match rate and `district_disagrees_with_lgd` in its manifest, then tick — Owner: Data engineer
- [x] T1.2 Download LGD codes for AP (28 districts, mandals, villages) → bronze — Owner: Data engineer — Dep: T0.6 (done 2026-12-06: LGD daily mirror, 28 districts / 688 mandals / 17,957 villages / 175 ACs + village & ward → AC maps; `delim --ingest-reference`)
- [x] T1.3 Build census-village → LGD-village mapping; remap 2011 data from 13 to 28 districts → silver — Owner: GIS engineer — Dep: T1.1, T1.2 — DoD: population totals reconcile to the state total within 0.1% (done 2026-12-06 at mandal level from the user's PCA workbook with new-district mapping; `delim --ingest-census-mandal`. The ≈46,000 people in partly transferred Bhadrachalam/Burgampadu villages are added by `--ingest-census-village`, which rebuilds `district_population` from village data — see T1.1)
- [ ] T1.4 Source village/ward boundary polygons (Survey of India / Bhuvan / APSAC; DataMeet fallback); confirm licence — Owner: GIS engineer — **Built 2026-12-10** (`delim --ingest-boundaries`, branch `t1.4-boundaries`): SOI village polygons with Census 2011 codes from `datta07/INDIAN-SHAPEFILES` (MIT; attribute SOI). 95.1% of population in its own polygon. **Open:** 2011 ward polygons for the 14 cities bigger than one seat; official SOI download to confirm
- [ ] T1.5 Source 2008 AC and PC boundary shapefiles — Owner: GIS engineer — **Built 2026-12-10** with T1.4 (same source): 175 ACs + 25 PCs → silver `ac_2008`, `pc_2008`; node → 2008 AC by point. Open: split cities to assign their ACs
- [ ] T1.6 Form-20 booth results 2014 / 2019 / 2024 → silver. **Import built and run (2026-12-06)** from the supplied workbooks: `delim --ingest-form20 <files>`. Remaining: review the 39 ACs flagged CHECK + 2014 Kaikalur (tracker tab "T1.6 review"), decide fix / accept per AC — Owner: Data engineer + Analyst — DoD: every flagged AC fixed or accepted with a reason
- [x] T1.7 Map polling booths / roll parts → villages & wards using roll part-locality lists (aggregates only, no personal data) — Owner: GIS engineer — Dep: T1.3, T1.6 — **Head start:** LGD gives every village and urban ward its AC (silver `lgd_village_ac`, `lgd_ward_ac`); remaining work is booth → village matching by name within each AC (done 2026-12-06: `delim --booth-places`; 72–81% of votes to an exact village or town, 17–25% to mandal, 1.5–3.4% unmatched)
- [x] T1.8 Verify SC/ST shares for AP from PCA and update docs examples — Owner: Analyst — Dep: T1.3 (done 2026-12-06: SC 17.10%, ST 5.33% of the 13 districts → 45 SC, 14 ST of 263; transferred mandals' SC/ST still unknown)
- [ ] T1.9 Build village/ward adjacency graph (networkx), one per district → gold — Owner: GIS engineer — Dep: T1.3, T1.4 — **Built 2026-12-10** with T1.4: silver `graph_nodes` / `graph_edges` (15,244 nodes, 43,672 edges, every district connected; 21 bridges reported). City split: 33 nodes > half a seat → 1,282 census wards as a city cluster (branch `t1.9-city-wards`); largest node 92,942. Tick after local run

## Phase 2 — Seat allocation and feasibility
- [ ] T2.1 Batch job: run F1–F4 for every scenario (census base × rounding × tolerance × district map) → gold.allocation — Owner: Data engineer — Dep: T1.3 — **First real run 2026-12-06** for base (28) and alt_13d (13): 28-map has Polavaram RED (−17.4%); 13-map all GREEN
- [ ] T2.2 District feasibility table (GREEN/AMBER/RED) → gold.feasibility — Owner: Data scientist — Dep: T2.1
- [ ] T2.3 Population projection F15 by district (2026/2029) as a third census-base scenario (what-if only: projections are not census figures under DA 2026 s.2(e)) — Owner: Data scientist — Dep: T1.3

## Phase 3 — Map simulator (ensemble)
- [ ] T3.1 Seed legal map per district (region-growing) that meets tolerance — Owner: Data scientist — Dep: T1.9, T2.1 — **Built 2026-12-10** (`delim --stage seed_maps --scenario base`, branch `t3.1-seed-maps`): random spanning-tree seed per district; on the real graph all 263 seats legal (±10%) and contiguous, 28 districts in ~5 s. Tick after local run
- [ ] T3.2 Benchmark `ensemble.run_recom_district` on one district (steps/sec), then run all 28 in parallel (one process per district) for the 2 `mvp_ensemble_scenarios` only — Owner: Data scientist — Dep: T3.1 — DoD: each scenario fits overnight (< 8 h) on the MVP machine — **Built 2026-12-10** (`delim --stage ensemble --scenario base`, `delim --benchmark-ensemble`; branch `t3.2-ensemble`): pure-Python ReCom (no GerryChain). Benchmark on the real graph: ~3.5 h on one core for 4 × 10,000 steps (slowest district ASR, 15 steps/s); short end-to-end run: every map 263 legal seats. Remaining: full run on the data machine, then T3.4 diagnostics; tick after that
- [ ] T3.3 Group ACs into 38 PCs (35×7 + 3×6) per map — Owner: Data scientist — Dep: T3.2 — **Built 2026-12-10** (`delim --stage pc_grouping --scenario base`; branch `t3.3-pc-grouping`): reads the latest ensemble run, groups every map's 263 ACs into 38 whole, contiguous PCs (35×7 + 3×6), each within ±10% of the PC quota (`pc_tolerance`, ASSUMED). PCs may cross district lines, as in 2008. Real-graph check: 4 maps, all 38 PCs legal, deviation −9.9% to +6.9%, ~0.4 s per map. Tick after the full ensemble run on the data machine
- [ ] T3.4 Diagnostics: 4 chains, R-hat < 1.05, ESS > 1,000 — Owner: Data scientist — Dep: T3.2
- [ ] T3.5 Apply F7–F8 reservation to each map → gold.ensemble_maps — Owner: Data scientist — Dep: T3.3, T1.8 — **Built 2026-12-10** (`delim --stage reservation --scenario base`; branch `t3.5-reservation`): writes ensemble_maps (per map, per AC: PC, deviation, SC/ST share, category, women's-seat chance), pc_reservation, reservation_counts, reservation_district_range (mean/p05/p95). Real-graph check, 6 maps: 45 SC + 15 ST + 203 GEN ACs and 6 SC + 2 ST + 30 GEN PCs on every map. Note: 15 ST ACs, not 14, once the Khammam-transfer mandals are counted. Tick after the full ensemble run

## Phase 4 — Votes and prediction
- [ ] T4.1 Build crosswalk F9 for each ensemble map; `validate_weights` must pass — Owner: GIS engineer — Dep: T1.7, T3.3
- [ ] T4.2 **Backtest A:** re-aggregate 2019 votes onto 2008 map → within ±2 pts in ≥ 90% of ACs — Owner: Data scientist — Dep: T1.7
- [ ] T4.3 **Backtest B:** reproduce 2008 SC/ST designations from 2001 data, ≥ 80% hit rate — Owner: Analyst — Dep: T3.5
- [ ] T4.4 Calibrate alliance transfer (F10) and swing SDs (F11) on 2014 vs 2019 vs 2024 — Owner: Data scientist — Dep: T1.6
- [ ] T4.5 Monte Carlo F12 per ensemble map (2,000 sims) → store summaries only (mean, p05, p95, P(majority)) in gold.projections — Owner: Data scientist — Dep: T4.1, T4.4

## Phase 5 — Effects and draft scoring
- [ ] T5.1 Map-effect baseline F13 from ensemble — Owner: Data scientist — Dep: T4.5
- [ ] T5.2 Incumbent overlap F14 for all 175 current MLAs → gold.incumbents — Owner: Analyst — Dep: T3.5
- [ ] T5.3 Draft-scoring job: ingest Commission draft map, score in < 4 hours — Owner: Data scientist — Dep: T5.1

## Phase 6 — Dashboard (Streamlit, local)
- [ ] T6.1 Streamlit app skeleton `app/Home.py` reading the latest gold run via DuckDB (read-only) — Owner: Developer — Dep: T2.1 — DoD: `streamlit run app/Home.py` opens with base scenario — **Built 2026-12-10** (branch `t6.1-dashboard-skeleton`): read layer `dashboard.py` (tested on SQLite) + home page (headline seats, reserved seats, seats per district, pipeline status with re-run commands, rules with CONFIRMED/PENDING/ASSUMED badges, SYNTHETIC and older-config warnings). Streamlit could not run in the build workspace; the page was smoke-tested with a stub. Tick after `streamlit run app/Home.py` opens on your machine
- [ ] T6.2 Streamlit pages: Rules status, Seat calculator, District feasibility, Reservation, Party projections, Incumbent impact — Owner: Developer — Dep: T6.1 — **District page built 2026-12-10** (`app/pages/3_District.py` + batch stage `mandals`: ac_mandals, mandal_seats, mandal_pairs, district_overview). **Predicted seats page built 2026-12-10** (`app/pages/2_Seats.py`; `delim --mandal-votes`; stage `mandals` writes predicted_seats, predicted_mandals, predicted_seat_votes). Map simulator now keeps mandals whole where population allows (`mandal_surcharge`, MANDAL_LINK; 183 → 594 of 671 kept whole). **Poll results workbook import 2026-12-11** (`delim --ingest-results`: QA vs official totals, swapped-column constituencies left out, 2024 Assembly from totals; statewide shares reproduced within ~0.5 pt). Remaining: seat calculator, reservation, projections, incumbents
- [ ] T6.3 pydeck map in Streamlit with ensemble slider and draft overlay — Owner: Developer — Dep: T6.1 — DoD: one district loads in < 3 s — **Built 2026-12-11** (`app/pages/3_Map.py`; `delim --map-shapes`; stage `mandals` writes predicted_node_seat, current_to_new, mandal_record, predicted_seat_record). City-only 2008 constituencies (e.g. Guntur East/West) shown via their city's wards: no census ward -> 2008 AC link
- [ ] T6.6 District probabilities page: per district, every possible mandal set per Assembly seat and the possible Lok Sabha shapes and neighbours, with chances (F17) — Owner: Developer — Dep: T6.2 — **Built 2026-12-12** (`app/pages/5_District_probabilities.py` + `app/district_probs.html`; stage `mandals` writes district_pc_patterns / partners / counts; tests `tests/test_district_probs.py`). The reference-plan benchmark (F16, `delim --ingest-plan`, stage `benchmark`) stays available as a pipeline step without a page. Tick after it opens on your machine
- [ ] T6.7 District sets page: whole-district divisions (Set 1, Set 2…) with numbered mandals per unnamed seat (F19) — Owner: Developer — Dep: T6.6 — **Built 2026-12-12** (`app/pages/6_District_sets.py` + `app/district_sets.html`; `mandals.district_sets`, stage mandals writes district_sets). Tick after it opens on your machine
- [ ] T6.8 Scenario alt_dtol: ±10% of each district's own average seat (2008 Guidelines wording), rule `tolerance_basis` — Owner: Developer — Dep: T3.2 — **Built 2026-12-12** (`allocation.seat_quotas`, seed + ensemble use per-district limits; scenario picker shown in the sidebar). Tick after `scripts/rebuild.sh alt_dtol` runs on your machine
- [ ] T6.9 Dashboard regrouped after the redundancy review: top menu Overview · Seat explorer · Districts · Map & past votes · Rules & runs; Seats page dropped; District / District probabilities / District sets became the tabs of Districts; Overview trimmed; one seat colour palette — Owner: Developer — **Built 2026-12-12**. Tick after it opens on your machine and on the hosted app
- [ ] T6.10 Urban / rural mix of the seats (F20): `urban` stage (urban_seats, urban_mix), Overview section and Map panel line — Owner: Developer — Dep: T6.2 — **Built 2026-12-12**. Tick after `delim --stage urban --scenario base` runs on real data
- [x] T6.11 District abstract on Overview (seats, sets covering 90% of maps, all sets, combinations, population, avg per seat, SC / ST seats with ranges, CSV download) — 2026-12-13
- [x] T6.12 Requirement #3 map look (four seat colours, striped split mandals, mandal dots; Map page too) + Divisions 'Past results' colouring (party majorities, seat borders, vote % on the map, in the Mandal key and in the mandal panel) — 2026-12-13
- [ ] T6.13 Requirements #4/#5/#6 + whole-seat past results: `combos` stage (mandal_combos, combo_votes, combo_ac_overlap), Divisions mandal panel and seat lines, Map layer switches — built 2026-12-13, owner review pending
- [x] T6.14 Divisions adjustable layout (Side by side / Panel below / Map only, drag bar, movable / collapsible / full-width sections, Reset) + review fixes: weighted share counted once per map, Others never ranked, misplaced votes (> max_mandal_coverage) left out of combinations, actual winner can be an "Other candidate" (Chirala 2014), combinations for alt_dtol, urban for alt_dtol — 2026-12-14
- [x] T6.16 Delimitation Act 2026 gap analysis: wording and status, 266 reasoning (s.10 non-obstante), women one-third of total, alt_37 (37 / 259) scenario, SC Lok Sabha seats spread by main district, SC knife-edge noted — 2026-12-14
- [ ] T6.21 TEST urban / rural sets (Mangalagiri; 2026-12-19 extended to every mixed mandal the maps can split, rule value auto, table district_sets_urv; Seat options tab: Past 3 elections colours): urban_sets.py, stage ur_sets, table district_sets_ur, Divisions toggle "Urban / rural sets (test)" + dotted urban part on the map; tests/test_urban_sets.py — built 2026-12-18; decide after review
- [ ] T6.22 YSRCP view on the Divisions tab: stage set_votes (set_votes.py, table district_sets_votes; past results on every set), order toggle By chance / YSRCP view, vote line per set card, seat colours counting every vote; tests/test_set_votes.py + browser tests (requested 2026-12-19; departs from golden rule 8, see note)
- [ ] T6.23 Full run of one district (Srikakulam LGD-519, 5 scenarios, 12 chains x 20,000 steps): deep.py, stages deep + deep_report, scripts/deep_district.sh; coverage counted per run of repeats, families without chaining, chance-corrected chain agreement, split R-hat incl. top families/sets, chain-bootstrap 90% ranges; Divisions 'Order sets: Full run'; coverage of the quick run (district_sets_coverage); Rules & runs lists the new stages; red-team reviewed 2026-12-19 (not yet settled: longer runs needed); tests/test_deep.py
- [ ] T6.24 Satellite background (Esri World Imagery + road / place-name overlay): Divisions 'Background: Plain / Satellite / Satellite + names' with seat-colour slider and failure message; Map & past votes layers 'Satellite' and 'Road & place names'; red-team reviewed 2026-12-19; commercial hosted use needs an ArcGIS developer account (see FORMULAS / DEPLOY)
- [ ] T6.20 Scenario alt_13d: base rules on the 13 districts before 2022 (old_districts.py, geo13 from geo2, `--old-districts`), pages read its geography; validator reads the scenario's district count; tests test_old_districts — built 2026-12-18; tick after review
- [ ] T6.19 Districts · today's towns: corrected map data (geo2: Sattenapalle/Tadepalle code, 4 far-away outlines, town name match, Tirupati NMA AC, Gannavaram name), F22 urban/rural by today's LGD urban bodies, city votes by LGD ward share, scenario alt_urban_now (full run), new page with the four tabs + Urban & rural; Districts page unchanged; tests test_geoversion / test_urban_now + extended — built 2026-12-18; tick after review
- [ ] T6.18 Divisions: Compare mandals across sets (drag from the Mandal key / mandal panel, + Compare, Shift+click; matrix of seats per set, same-seat summary, pairs; list kept per district) + browser tests (tests/test_divisions_browser.py) — built 2026-12-17; tick after review
- [ ] T6.17 F21 towns kept whole (scenario alt_urban, rule town_surcharge) + city measures (urban_cities, urban_city_detail) on Overview — built 2026-12-17; tick after review
- [ ] T6.15 Leadership summary line on Divisions (Set 1 seats by estimated first place), draw / label undrawn city seats, plain-word renames ("sets", "weighted share"), validate_results checks for the combos tables — from the 2026-12-14 review
- [ ] T1.10 (fixed in data version geo2 only, 2026-12-18; original silver unchanged on purpose) Fix Tadepalle town (census unit 802975, 64,149 people) placed near Sattenapalle in graph_nodes (wrong 2008 constituency, wrong neighbours); re-run boundaries + map steps — found 2026-12-13
- [ ] T6.4 Event log: analyst-maintained `data/silver/events.csv` (date, source link, event, status) shown as the tracker — Owner: Analyst
- [ ] T6.5 Every number shows scenario + config version + CONFIRMED/ASSUMED badge — Owner: Developer

## Post-MVP (not planned yet)
- FastAPI service · Power BI for leaders · LLM news/gazette classification · CI/CD · managed data platform

## Phase 7 — Governance and launch
- [ ] T7.1 Method note (internal): data, assumptions, limits — Owner: Analyst
- [ ] T7.2 DPDP review: confirm no personal data stored; caste data handling policy for Census 2027 — Owner: Legal adviser
- [ ] T7.3 Neutrality review of dashboard wording (light, internal audience) — Owner: Analyst
- [ ] T7.4 Acceptance sign-off against all DoD checks — Owner: Sponsor

## Watch list (update CLAUDE.md §6 when these change)
- [x] W1 132nd Amendment ratified by half the states (threshold reached 10 Dec 2026; AP 7 Dec)
- [x] W2a Presidential assent: Delimitation Act 2026, Act No. 23 of 2026, 12 Dec 2026 (gap analysis 2026-12-14: config 0.25.0)
- [ ] W2b Commencement notified under s.1(2) (then expansion_factor and women_share become CONFIRMED; census base fixed by s.2(e))
- [ ] W3 Delimitation Commission constituted (s.3: Supreme Court judge as chair, CEC or an EC, AP State Election Commissioner)
- [ ] W4 Census 2027 population figures published
- [ ] W5 Supreme Court outcome on AP Reorganisation Act Section 26 (once published, Commission orders cannot be questioned in court: s.11(2))
