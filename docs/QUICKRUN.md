# Quick real-data run (macOS: `scripts/quickrun.sh`; Windows PowerShell: `scripts/quickrun.ps1`) — see the dashboard with real maps in ~15 minutes

This builds everything the dashboard shows from **real** 2011 census data, with a **short** map simulation
(`--quick`: 2 chains × 400 steps, 50 maps per district). Quick runs are labelled QUICK on every page:
good for checking the pipeline and the pages, **not** for conclusions. For the full run, drop `--quick`
from the ensemble step (≈3.5 h on one core, less with more cores).

## macOS / Linux

```bash
git fetch origin t6.1-dashboard-skeleton
git worktree add ../Delimitation_dashboard t6.1-dashboard-skeleton   # separate checkout; your main is untouched
cd ../Delimitation_dashboard
./scripts/quickrun.sh --reuse-bronze ../Delimitation_ap_prediction/data/bronze \
    --census-kit ../Delimitation_ap_prediction/data/bronze/census_kit/src \
    --results ../Delimitation_ap_prediction/data/bronze/results/Total_Results.xlsx
```
Creates `.venv` (Python 3.11+, via uv if installed), links the LGD / census reference files read-only, downloads the
boundaries, runs every step and opens the dashboard on http://localhost:8502.

## 0. Inputs (one-off)

| Input | You give the script | Notes |
|---|---|---|
| Census village kit | `-CensusKit <...>\AP_Census2011_build_kit\src` | the kit's `raw\` workbook is used for the mandal step automatically |
| Boundaries | `-Boundaries "<...>\STATES\ANDHRA PRADESH"` | `git clone --depth 1 --filter=blob:none --sparse https://github.com/datta07/INDIAN-SHAPEFILES.git` then `git sparse-checkout set "STATES/ANDHRA PRADESH"`, or the AP_boundaries kit |
| Poll results workbook `Total_Results.xlsx` | `-Results <path>` (optional) | votes by mandal for 2014/2019/2024; without it the maps are built but not coloured by votes |
| (older) Form-20 booth workbooks | `-Form20 <folder>` (optional) | only if you have no results workbook |
| LGD tables + census reference (.rda) | nothing | downloaded automatically into `data\bronze` the first time (ramSeraph/opendata `lgd-parquet-latest`; saketlab/censusindia); `-NoDownload` to forbid |

## 1. Run

**Every new PowerShell window** starts in `C:\WINDOWS\system32` with `(base)` — first:

```powershell
cd C:\Users\<you>\Documents\Delimitation_ap_prediction
conda activate delim
git pull ; pip install -e .
```

Easiest: one script runs every step below and stops at the first error:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\quickrun.ps1 -CensusKit C:\path\to\AP_Census2011_build_kit\src -Boundaries "C:\path\to\STATES\ANDHRA PRADESH" -Form20 C:\path\to\form20_workbooks
# imports already done? add -SkipImports ; full ensemble instead of quick? add -Full
```

Or step by step:

```powershell
delim --ingest-reference                                   # LGD + census tables (skip if silver already has them)
delim --ingest-census-village C:\data\census_kit\src       # 17,582 villages/towns, total 49,577,103
delim --ingest-boundaries C:\data\AP_boundaries            # 16,496 building blocks, ~89k links
delim --stage allocation  --scenario base                  # seats per district
delim --stage seed_maps   --scenario base                  # one legal starting map per district
delim --stage ensemble    --scenario base --quick          # simulated maps (minutes)
delim --stage pc_grouping --scenario base                  # Lok Sabha seats on every map
delim --stage reservation --scenario base                  # SC / ST / women
delim --ingest-form20                                      # booth results 2014/2019/2024 (from data\bronze\form20; skip if done)
delim --booth-places                                       # booths -> villages / towns / mandals
delim --mandal-votes                                       # booth votes -> 2011 mandals (prints % of votes placed)
delim --stage mandals     --scenario base                  # mandals per seat, predicted seats, votes on them
delim --stage urban       --scenario base                  # urban / rural mix of the seats (F20)
delim --stage combos      --scenario base                  # seat combinations, their votes, present constituencies
scripts/dashboard.sh 2235          # Mac/Linux; on Windows see app/README.md
```

Each step prints a short check line; the import steps print totals you can compare with the comments above.
If `delim` is not found, use `python -m delimitation.pipeline` with the same arguments.

## 2. What you should see

- **Home:** 263 / 38 seats, seats per district from real census figures, reserved seats (45 SC, 15 ST, 203 GEN),
  every step ✅ in "What has been run", a ⏱️ QUICK warning.
- **Map** (first in the left menu): opens on the new seats for the whole state. Search a constituency or new seat at
  the top (e.g. Gurazala), or click the map; pick **Vote share / Times first / Majorities** and a party to colour
  mandals by past votes. Dotted mandals are estimates (mostly the constituency average).
- **Seats:** pick a district, and optionally a party and election → the most typical simulated map's seats with their
  mandals, reservation, Lok Sabha seat number and past vote share.
- **District:** mandals, how often each is kept whole, which mandals tend to share a seat, SC/ST seat ranges, and
  (under *Advanced*) one simulated map at a time.

## 3. If something fails

Paste the last ~20 lines of the error. Common ones: a missing input file (the message names it), or
"Graph populations differ from district_population" (re-run the three import steps in order).
