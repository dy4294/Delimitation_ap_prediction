# AP Delimitation Predictive Dashboard

Models the post-2026 delimitation of Andhra Pradesh: seat counts, district allocation, simulated constituency maps, SC/ST/women reservation, and seat projections. MVP runs fully on one machine (no cloud, no CI/CD).

## 1. Set up (once, on a Mac)
```bash
cd ~/code/Delimitation_ap_prediction
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.lock      # exact versions (Python 3.11+). On older Python: pip install -r requirements.txt
pip install -e .                      # makes the `delim` command available
pytest -q                             # all tests should pass
```

## 2. Run a pipeline stage
```bash
delim --stage allocation --scenario base --sample      # F1-F4 for 28 districts, synthetic data
delim --stage allocation --scenario alt_13d --sample   # same for 13 districts
delim --list-runs                                      # every run, newest last
```
Each run is saved to `data/gold/runs/<run_id>/` with a `manifest.json` (settings, input fingerprints, git commit, time, SUCCESS/FAILED, SAMPLE/REAL). Runs are never overwritten.

`--sample` uses made-up districts (see `data/sample/README.md`). Without it, the stage reads real data from `data/silver/district_population.parquet` (produced by task T1.3).

## 3. Look at the results (DuckDB)
```bash
python -c "import duckdb; c=duckdb.connect('data/delimitation.duckdb', read_only=True); print(c.sql('SELECT * FROM gold.allocation_summary'))"
```
Views: `gold.allocation`, `gold.allocation_summary` (latest successful run per scenario), `gold.runs` (all runs), `silver.<table>` (every Parquet file in `data/silver`).

Only the pipeline writes to the DuckDB file. For parallel jobs use `--no-refresh`, then run `delim --refresh-only` once at the end.

## 4. Backup
`data/` is not stored in Git. Back it up to the team's shared drive (location to be confirmed).

## Where to start
- `CLAUDE.md` — rules of the project (read first)
- `TASKS.md` — the to-do list, phase by phase
- `docs/FORMULAS.md` — every formula in plain language
- `docs/DATA_SOURCES.md` — what data we need and from where
- `config/config.yaml` — every assumption, with CONFIRMED / PENDING / ASSUMED status

## Using Claude Code
Open this folder in Claude Code and run `/next-task`, or `/explain-formula F9`.
