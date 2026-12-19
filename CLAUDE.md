# CLAUDE.md — AP Delimitation Predictive Dashboard

This file tells Claude (and new team members) how this project works. Read it fully before changing code.

## 1. What this project is

A predictive, interactive dashboard for the post-2026 delimitation of **Andhra Pradesh**:

- How many seats AP gets (Lok Sabha 25 → 38; Assembly 175 → 266: +50% under the Delimitation Act 2026 s.10, rounded to an integral multiple of 38 under its s.8 first proviso (our reading of the two together); 263 kept as scenario `alt_263`, 37 Lok Sabha / 259 Assembly as `alt_37`)
- How those seats are shared across AP's 28 districts
- Thousands of simulated legal constituency maps (ensemble)
- SC / ST / women reservation on each map
- Past booth-level votes moved onto new seats, and Monte Carlo seat projections
- Who gains or loses from the new lines (map effect, incumbent impact)

Formulas F1–F22 are explained in plain language in `docs/FORMULAS.md`.

## 2. How to work in this repo

1. Open `TASKS.md`. Pick the **first unchecked task** whose dependencies are done.
2. Do the task. Keep changes small and focused.
3. Run `pytest -q`. All tests must pass. (MVP has no CI/CD pipeline — this local run is the only gate, so never skip it.)
4. Tick the task in `TASKS.md` (`- [ ]` → `- [x]`) and add the date.
5. If you changed a formula, update `docs/FORMULAS.md` and its unit test in the same change.

Shortcut: run the `/next-task` command (see `.claude/commands/next-task.md`).

## 3. Golden rules (do not break these)

1. **Rounding:** never use Python's built-in `round()` for seat counts — it rounds 262.5 to 262 (banker's rounding). Use `delimitation.allocation.new_seats()` / `round_half_up()`.
2. **Population vs electors:** boundaries and quotas use **population**. Votes and crosswalk weights use **electors**. Never mix them.
3. **Rules live in config only:** every legal or modelling assumption (factor, rounding, tolerance, district map, reservation order…) lives in `config/config.yaml` with a `status` of `CONFIRMED`, `PENDING` or `ASSUMED`. No magic numbers in code.
4. **Precompute, don't compute live:** the map ensemble and Monte Carlo runs are batch jobs. The dashboard only reads stored results, tagged with the config `version`.
5. **Show ranges, not single numbers:** every projection returns mean + 5th/95th percentile.
6. **Crosswalk weights must sum to 1 per booth** — enforced by `crosswalk.validate_weights()`.
7. **No personal data:** use electoral-roll *aggregates* only (part/booth level counts). Never store names, EPIC numbers or addresses. DPDP Act 2023 applies.
8. **Neutrality:** the tool describes and measures. It does not recommend boundaries for any party. Map-effect results are signals, not accusations.
9. **Raw data is never edited in place:** bronze = as received, silver = cleaned, gold = model-ready.
10. **Local MVP rules** in §7 apply: one DuckDB writer, one folder per run, summaries not raw draws.

## 4. Project layout

```
app/                      Streamlit dashboard (phase 6): Home.py = entry + top menu; views/ = the pages
                          (Overview, Seat explorer, Districts [tabs: Divisions, Seat options & Lok Sabha,
                          Stability & reservation], Districts · today's towns [same + Urban & rural; scenario alt_urban_now only], Map & past votes, Rules & runs)
config/config.yaml        all rules and parameters (versioned)
docs/FORMULAS.md          F1–F19 in plain language
docs/DATA_SOURCES.md      where every dataset comes from
data/bronze|silver|gold   data lake layers (not committed)
src/delimitation/
  config.py               load config + rule status
  allocation.py           F1–F6  seats, quota, district allocation, deviation, PC composition
  reservation.py          F7–F8  SC/ST and women reservation
  crosswalk.py            F9     booth → new seat vote re-aggregation
  votes.py                F10–F11 alliance transfer, log-ratio swing
  simulate.py             F12    Monte Carlo seat projections
  effects.py              F13–F14 map effect, incumbent overlap
  projection.py           F15    population projection
  benchmark.py            F16    reference plan vs model (ingest + comparison)
  district_probs.py       F17    Lok Sabha shapes and neighbours per district (Districts page, "Seat options & Lok Sabha" tab)
  pc_plans.py             F18    exact district-level Lok Sabha plans (fewest two-district seats)
  urban.py                F20–F21 urban / rural mix of the seats (Census 2011 towns), towns kept whole and city seats, ranges across maps
  urban_now.py            F22    urban / rural by today's urban local bodies (LGD), scenario alt_urban_now only
  geoversion.py                  corrected geography versions (data/silver/<version>/, config boundary_corrections), e.g. geo2
  old_districts.py               the 13 districts before 2022 as geography version geo13 (scenario alt_13d)
  urban_sets.py                  TEST: district sets with chosen mandals as urban + rural pieces (rule urban_rural_split_mandals)
  set_votes.py                   past results (2014/2019/2024) on every district set; the Divisions tab's YSRCP view (stage set_votes)
  combos.py                      seat combinations per mandal, estimated votes, present-constituency overlap
  deep.py                        full run of one district (stages deep, deep_report; scripts/deep_district.sh): coverage, families, R-hat, chain-bootstrap ranges
  ensemble.py             ReCom map simulator wrapper (needs gerrychain)
  store.py                run folders, manifests, DuckDB read layer (single writer)
  pipeline.py             stage runner CLI (`delim`)
data/sample/              SYNTHETIC test data (clearly labelled; committed)
tests/                    one test file per module
```

## 5. Commands

```bash
source .venv/bin/activate
pip install -r requirements.lock && pip install -e .   # core, exact versions
pip install -r requirements-geo.txt                    # GIS + ensemble + dashboard (later phases)
pytest -q                                              # run all tests
delim --stage allocation --scenario base --sample      # run a pipeline stage
delim --list-runs                                      # see all runs
delim --refresh-only                                   # rebuild DuckDB views (single writer)
delim --ingest-form20 path/to/AP_2024_Assembly.xlsx    # import booth results (T1.6); no path = re-import bronze
delim --ingest-reference                               # import LGD geography + Census 2011 from data/bronze (T1.1, T1.2)
delim --ingest-census-mandal path/to/census.xlsx       # mandal PCA + new districts -> district_population (T1.3)
delim --booth-places                                   # link booths to villages / towns / mandals (T1.7)
delim --ingest-census-village path/to/census_files     # village/town/ward PCA for present-day AP + 18+ estimate (T1.1)
delim --ingest-boundaries path/to/AP_geojson_folder    # village/mandal/2008 AC+PC polygons -> graph nodes + edges (T1.4, T1.5, T1.9)
delim --stage seed_maps --scenario base                # one legal, contiguous starting map per district (T3.1)
delim --benchmark-ensemble                             # short ReCom chains in every district -> estimated full-run time (T3.2)
delim --stage ensemble --scenario base                 # thousands of legal maps per district, ReCom (T3.2; batch job)
delim --stage pc_grouping --scenario base              # group each map's ACs into 38 PCs (T3.3; needs an ensemble run)
delim --stage reservation --scenario base              # SC/ST + women's reservation on every map, ACs and PCs (T3.5; needs pc_grouping)
delim --ingest-results path/to/Total_Results.xlsx      # poll results workbook -> votes by 2011 mandal, with QA (preferred)
delim --map-shapes                                     # simplified village / mandal / 2008 AC outlines for the Map page (after --ingest-boundaries)
delim --mandal-votes                                   # or from Form-20 files: booth votes -> 2011 mandals (needs --booth-places)
delim --stage mandals --scenario base                  # mandals per seat + predicted seats (+ past votes on them) (needs reservation)
delim --stage urban --scenario base                    # F20 urban / rural mix of the seats (needs mandals; minutes)
delim --stage ur_sets --scenario alt_urban_now         # TEST: urban / rural sets for the mandals in urban_rural_split_mandals (needs mandals; seconds)
delim --stage combos --scenario base                   # seat combinations per mandal, their estimated votes + present constituencies (needs mandals; seconds)
delim --stage set_votes --scenario base                # past results on every district set + YSRCP rank (Divisions tab, YSRCP view; needs mandals + reservation; seconds)
delim --ingest-boundaries --geo geo2                   # corrected map data -> data/silver/geo2/ (originals untouched); then --map-shapes --geo geo2,
delim --urban-now --geo geo2                           #   F22 today's urban bodies, and --ingest-results --geo geo2 (city votes by ward share)
delim --old-districts --geo geo13                      # geo2 regrouped into the 13 pre-2022 districts -> data/silver/geo13/ (scenario alt_13d)
delim --stage ensemble --scenario base --quick         # short ensemble to try everything in minutes (labelled QUICK)
delim --ingest-plan path/to/mapdata.json --plan-name "Name"   # a reference plan drawn elsewhere -> bronze + silver (F16)
delim --stage benchmark --scenario base                # compare every ingested plan with the latest run (Benchmark page)
scripts/rebuild.sh                                     # all six model stages (+ benchmark if a plan is loaded), then the dashboard
scripts/dashboard.sh                                   # dashboard on localhost:8502, read-only (needs requirements-geo.txt)
# Step-by-step real-data run on Windows: docs/QUICKRUN.md
```

Adding a new stage: write `stage_<name>(cfg, scenario, run, df)` in `pipeline.py`, register it in `STAGES`, write outputs only via `run.write_table()`, add a test in `tests/test_pipeline.py`.

## 6. Current legal status (update when it changes)

- **Delimitation Act, 2026** (Act No. 23 of 2026; passed as the Delimitation Bill 2026, Bill No. 159-F; President's assent 12 Dec 2026; Gazette of India Extraordinary Part II s.1 No. 52, 12 Dec 2026). It comes into force on a date the Central Government notifies (s.1(2)). **Pending:** commencement notification; constitution of the Commission (s.3: a serving or retired Supreme Court judge as chair, the CEC or an Election Commissioner he nominates, and the AP State Election Commissioner); the Commission's s.8 / s.9 orders.
- The Constitution (132nd Amendment) raises the caps (850 Lok Sabha, 650 Assembly); it reached the 14-state ratification threshold on 10 Dec 2026 (AP ratified 7 Dec). The Act cites Arts 81, 82, 170, 239AA(2)(b) and (bc), 330, 330A, 332, 332A, 334A but names no amendment.
- s.10 (+50%, opening "Notwithstanding anything contained in this Act") and the s.8 first proviso (Assembly total an integral multiple of Lok Sabha seats) cannot both be met exactly: 25 × 1.5 = 37.5 and 175 × 1.5 = 262.5 are not whole. The model reads s.10 as a floor ("an increase of fifty per cent") together with the proviso: **38 Lok Sabha** (the smallest count that is at least +50%) and **266 Assembly** (the multiple of 38 that is at least 262.5 and nearest to it: +52%, the same ratio as 38 / 25, keeping today's 7 Assembly seats per Lok Sabha seat). This is our reading, not the Act's text. If s.10's non-obstante clause is taken to set the proviso aside, the answer is 263 (`alt_263`). `alt_37` (37 and 259 = 7 × 37, both rounded down, −1.5%) is kept as a sensitivity case. 262 (s.10 rounded down with 38 Lok Sabha seats) is not modelled.
- Women: "as nearly as may be, one-third" of the total, including SC/ST women (s.8(c)); one-third of the SC and ST seats go to SC and ST women (Arts 330A(2), 332A(2)); allotted by rotation, SC/ST women's seats rotating within SC/ST seats (s.8 second and third provisos). The model counts one-third of the total and names no seat (rule `women_rounding`).
- SC seats are "distributed in different parts of the State" (s.9(1)(c)) for ACs and PCs alike: the model caps each district's SC seats at its share of the State's SC population (for PCs: the SC population of the PCs based in it, a PC being based in the district holding most of its people). ST seats go where the ST share is the largest (s.9(1)(d)).
- Map-data corrections (2026-12-18, red-team review): five mis-coded village outlines (Sattenapalle/Tadepalle and four far-away villages) are corrected only in data version geo2 (config `boundary_corrections`), used by scenario alt_urban_now and the page Districts · today's towns; every other scenario and page keeps the original data. That page also counts urban / rural by today's urban local bodies (LGD, F22).
- Urban / rural: no urban or rural seats and no urban quota in the Act, Art 170 or the 2008 Guidelines; urban areas count only through s.9(1)(a) (municipal corporation / municipality / ward). 2008 practice kept towns smaller than a seat whole and formed big-city seats from wards; scenario `alt_urban` adds that (rule `town_surcharge`), base does not.
- Seat size limit: ±10% of the **state** average seat in `base`; the 2008 Guidelines word it as ±10% of the **district** average, kept as scenario `alt_dtol` (rule `tolerance_basis`). The Act sets no number: the ±10%, seats inside districts, whole villages and mandal integrity are 2008 Guideline practice under the identically worded s.9(1)(a).
- Census base: the latest census figures published as on the date of commencement (s.2(e)). 2011 unless commencement is notified after Census 2027 figures are published; the timing is the Central Government's choice.
- Orders apply only from the first general election after the existing Assembly / Lok Sabha is dissolved (s.11(4)–(5)); by-elections use the old map. Published orders cannot be questioned in any court (s.11(2)).
- AP has 28 districts (Polavaram and Markapuram notified 30 Dec 2025, effective 31 Dec 2025). Scenario `alt_13d` keeps base rules but shares seats among the 13 districts before April 2022 (data version geo13), as a sensitivity case.
- Section 26 of the AP Reorganisation Act 2014 (175 → 225) is subject to Art 170(3): Supreme Court, K. Purushottam Reddy v. UoI, 2025 INSC 894 (25 Jul 2025). The Act does not mention it; the model treats the +50% / multiple-of-38 rule as governing.
- The Delimitation Act 2026 repeals the Delimitation Act 2002 (s.14). Its s.9(1)(a)–(d) keep the 2002 criteria; s.9(1)(e) adds women's seats and their rotation.

## 7. Architecture (MVP — fully local, one machine)

**Not in the MVP:** Databricks, CI/CD, FastAPI, Power BI, LLM news feed, any cloud service.

```
data/bronze/      raw files exactly as downloaded (never edited)
data/silver/      cleaned Parquet, keyed by LGD codes
data/gold/runs/<run_id>/   model outputs as Parquet + manifest.json
data/delimitation.duckdb   read layer: views over silver + latest gold run
app/              Streamlit dashboard (reads DuckDB, read-only)
```

| Layer | MVP tool | Why |
|---|---|---|
| Storage | Parquet files + DuckDB (`spatial` extension) | No server, fast SQL, handles geometry |
| Pipeline | `python -m delimitation.pipeline --stage <name> --scenario <id>` | One command per stage, no orchestrator |
| Heavy compute | Python `multiprocessing`, one worker per district | ReCom runs are independent per district |
| GIS checks | geopandas + QGIS (manual visual checks) | Free, local |
| Form-20 OCR | pdfplumber for text PDFs; Tesseract (`eng`+`tel`) for scans | Local, free |
| Dashboard | Streamlit + pydeck (deck.gl) | One language (Python); reads DuckDB directly |
| Tracker | `data/silver/events.csv` maintained by the analyst | No cloud feed needed |

### Local architecture rules
1. **One writer to DuckDB.** Parallel workers write Parquet files only. A final single step refreshes DuckDB views. DuckDB does not allow two writing processes at once.
2. **Every run gets its own folder** `data/gold/runs/<config_version>_<timestamp>/` with `manifest.json` (config hash, input file checksums, git commit, runtime). This replaces Delta time travel. Never overwrite a run.
3. **Store summaries, not raw simulations.** Per map: mean, 5th/95th percentile, P(majority). Raw draws are discarded.
4. **Compute budget:** allocation (F1–F4) runs for all scenarios; ensemble + Monte Carlo only for the scenarios listed in `config.model.mvp_ensemble_scenarios`.
5. **The dashboard never computes.** It reads the latest gold run.
6. **Big files are not in Git.** Raw data lives in `data/` (git-ignored) and is backed up to the team's shared drive.
7. **Pin dependencies** (`pip freeze > requirements.lock`) — with no CI, the lock file is what keeps everyone's results identical.

**Hosting (2026-12-12):** the read-only dashboard is also hosted as a private Streamlit Community Cloud app from the `deploy` branch. `delim --export-dashboard` copies what the dashboard reads into one file, `deploy/delimitation.duckdb` (real tables, no bronze, aggregates only); the app uses it when `data/` is absent. Pipeline runs stay local. Steps: `docs/DEPLOY.md`.

**Later (post-MVP):** FastAPI, Power BI, managed platform, CI/CD, LLM event classification.
