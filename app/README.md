# Streamlit dashboard (Phase 6)

Reads the latest successful run of each pipeline stage through `data/delimitation.duckdb`, **read-only**.
The dashboard never computes: everything it shows was made by a `delim` stage and is labelled with its
scenario, config version, run id and whether the data is real or the SYNTHETIC sample.

## Run it (on your machine)

```bash
source .venv/bin/activate
pip install -r requirements-geo.txt                      # streamlit + pydeck
delim --stage allocation --scenario base --sample        # quick test data (SYNTHETIC), or use real data
scripts/dashboard.sh                                     # opens http://localhost:8502 (this computer only)
```

The dashboard is internal (`config.decisions.audience`): it listens on localhost only, has no login, and loads no
web fonts; the map background tiles come from CARTO / OpenStreetMap. Do not expose it on a network without adding authentication first.

Another data folder: `DELIM_DATA_DIR=/path/to/data streamlit run app/Home.py`.

Real-data walkthrough (Windows): `docs/QUICKRUN.md`.

## Pages

| Page | Task | State |
|---|---|---|
| Home: headline seats, reserved seats, seats per district, what has been run, rules status | T6.1 | built |
| Map (page 1): whole state by mandal or one district by village; colour by new seat, vote share, times first or majorities (every / most / some / never); search, click-to-select, seat labels, dotted estimates, today's constituency → new seats | T6.3 | built (`delim --map-shapes`) |
| Seats (page 2): most typical map, mandals per seat, past vote share per seat and mandal (party optional, none pre-selected) | T6.2 (part) | built |
| District (page 3): mandals, kept whole / split, mandals that share a seat, SC/ST ranges, browse one map | T6.2 (part) | built |
| Rules status, Seat calculator, Reservation, Party projections, Incumbent impact | T6.2 | next |

Look: `app/theme.py`, a TailAdmin-style design system for Streamlit (cards, stat tiles, badges, alerts; Outfit
font, brand blue #1d4ed8, navy and light blue with a green accent). Map and table colours stay in `config.yaml` → `dashboard` and are the same for every party.

All data access goes through `src/delimitation/dashboard.py` (tested in `tests/test_dashboard.py`); pages only
display. While a pipeline stage is writing, refresh the page after `delim` finishes (it rebuilds the views).
