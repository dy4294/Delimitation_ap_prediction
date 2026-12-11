# Streamlit dashboard (Phase 6)

Reads the latest successful run of each pipeline stage through `data/delimitation.duckdb`, **read-only**.
The dashboard never computes: everything it shows was made by a `delim` stage and is labelled with its
scenario, config version, run id and whether the data is real or the SYNTHETIC sample.

## Run it (on your machine)

```bash
source .venv/bin/activate
pip install -r requirements-geo.txt                      # streamlit + pydeck
delim --stage allocation --scenario base --sample        # quick test data (SYNTHETIC), or use real data
streamlit run app/Home.py                                # opens http://localhost:8501
```

For colleagues on the same office network: `streamlit run app/Home.py --server.address 0.0.0.0`, then
they open `http://<your-computer-name>:8501`. (MVP: no cloud hosting.)

Another data folder: `DELIM_DATA_DIR=/path/to/data streamlit run app/Home.py`.

Real-data walkthrough (Windows): `docs/QUICKRUN.md`.

## Pages

| Page | Task | State |
|---|---|---|
| Home: headline seats, reserved seats, seats per district, what has been run, rules status | T6.1 | built |
| District: mandals, kept whole / split, mandals that share a seat, SC/ST ranges, browse one map | T6.2 (part) | built |
| Predicted seats: most typical map, mandals per seat, past vote share per seat and mandal (party selector, YSRCP default) | T6.2 (part) | built |
| Rules status, Seat calculator, Reservation, Party projections, Incumbent impact | T6.2 | next |
| Map: villages coloured by predicted new seat, mandal outlines, today's (2008) constituency outline + where its people move, mandals coloured by a party's record (elections led / majorities, 2014-2024) | T6.3 | built (`delim --map-shapes`) |

All data access goes through `src/delimitation/dashboard.py` (tested in `tests/test_dashboard.py`); pages only
display. While a pipeline stage is writing, refresh the page after `delim` finishes (it rebuilds the views).
