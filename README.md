# AP Delimitation Predictive Dashboard

Models the post-2026 delimitation of Andhra Pradesh: seat counts, district allocation, simulated constituency maps, SC/ST/women reservation, and seat projections.

## Quick start
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pytest -q          # 26 tests should pass
```

## Try a formula
```python
import sys; sys.path.insert(0, "src")
from delimitation.allocation import new_seats, quota, pc_composition
new_seats(25), new_seats(175)          # (38, 263)
round(quota(49_577_103, 263))          # 188506
pc_composition(263, 38)                # {7: 35, 6: 3}
```

## Where to start
- `CLAUDE.md` — rules of the project (read first)
- `TASKS.md` — the to-do list, phase by phase
- `docs/FORMULAS.md` — every formula in plain language
- `docs/DATA_SOURCES.md` — what data we need and from where
- `config/config.yaml` — every assumption, with CONFIRMED / PENDING / ASSUMED status

## Using Claude Code
Open this folder in Claude Code and run `/next-task`, or `/explain-formula F9`.
