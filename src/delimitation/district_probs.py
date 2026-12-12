"""District probabilities (F17, docs/FORMULAS.md): how each district's Lok Sabha seats can be formed.

The Assembly side (possible mandal sets per seat, with chances) is already in the mandals stage (seat_combos). This
module adds the Lok Sabha side, per district, from every simulated statewide map (ensemble_maps: map_no, ac_id,
district_code, pc_no):

* pattern  - the shape of the grouping on a map: how many Lok Sabha seats are *whole* (all 7 Assembly seats in the
             district) and how many Assembly seats the district gives to each *shared* one, e.g.
             "2 whole · 2 shared (4 + 3 Assembly seats here)"; which neighbours they are shared with is in `partners`
* partners - for every other district: on what share of maps it shares a Lok Sabha seat with this district, and
             how many Assembly seats each side gives to that shared seat
* counts   - share of maps with k whole Lok Sabha seats, and with k Lok Sabha seats touching the district

Maps are statewide (map m = map m of every district), so every map counts once (equal weights).
"""
from __future__ import annotations

from collections import Counter, defaultdict

import numpy as np
import pandas as pd


def pc_pieces(maps: pd.DataFrame) -> pd.DataFrame:
    """Per map, Lok Sabha seat and district: how many Assembly seats the district gives to the seat.
    Returns map_no, pc_no, district_code, acs_here, acs_total."""
    g = maps.groupby(["map_no", "pc_no", "district_code"]).size().rename("acs_here").reset_index()
    g["acs_total"] = g.groupby(["map_no", "pc_no"])["acs_here"].transform("sum")
    return g


def district_patterns(maps: pd.DataFrame, names: dict | None = None, top: int = 12) -> dict[str, pd.DataFrame]:
    """Lok Sabha groupings per district across all maps.

    names: district_code -> short name (for labels). Returns
      patterns: district_code, option (1 = most common), pattern (signature), label, whole, shared, maps, p
                (top `top` per district; the rest are summed in an 'Other groupings' row with option 99)
      partners: district_code, partner_code, maps, p, acs_here_mean, acs_partner_mean
      counts:   district_code, kind ('whole' / 'touching'), k, maps, p
    """
    names = names or {}
    pieces = pc_pieces(maps)
    n_maps = maps["map_no"].nunique()
    by = defaultdict(Counter)                    # district -> signature -> maps
    part = defaultdict(lambda: defaultdict(list))  # district -> partner -> [(here, there)] per map (one per shared seat)
    part_maps = defaultdict(Counter)              # district -> partner -> maps where they share a seat
    whole_k, touch_k = defaultdict(Counter), defaultdict(Counter)
    for m, pm in pieces.groupby("map_no"):
        per_pc = {pc: g for pc, g in pm.groupby("pc_no")}
        for d, dm in pm.groupby("district_code"):
            whole, shared, seen = 0, [], set()
            for r in dm.itertuples(index=False):
                if r.acs_here == r.acs_total:
                    whole += 1
                    continue
                others = per_pc[r.pc_no]
                others = others[others["district_code"] != d]
                shared.append((int(r.acs_here), tuple(sorted((str(o.district_code), int(o.acs_here))
                                                             for o in others.itertuples(index=False)))))
                for o in others.itertuples(index=False):
                    part[d][o.district_code].append((int(r.acs_here), int(o.acs_here)))
                    seen.add(o.district_code)
            for p in seen:
                part_maps[d][p] += 1
            sig = (whole, tuple(sorted((h for h, _ in shared), reverse=True)))   # shape: partners are in `partners`
            by[d][sig] += 1
            whole_k[d][whole] += 1
            touch_k[d][whole + len(shared)] += 1

    def label(sig) -> str:
        whole, shared = sig
        bits = [f"{whole} whole"] if whole else []
        if shared:
            bits.append(f"{len(shared)} shared ({' + '.join(str(h) for h in shared)} Assembly seats here)")
        return " · ".join(bits) if bits else "none"

    rows = []
    for d, cnt in by.items():
        ranked = cnt.most_common()
        for i, (sig, n) in enumerate(ranked[:top], start=1):
            rows.append({"district_code": d, "option": i, "pattern": repr(sig), "label": label(sig), "whole": sig[0],
                         "shared": len(sig[1]), "maps": n, "p": n / n_maps})
        rest = sum(n for _, n in ranked[top:])
        if rest:
            rows.append({"district_code": d, "option": 99, "pattern": "other", "label": f"{len(ranked) - top} other groupings",
                         "whole": None, "shared": None, "maps": rest, "p": rest / n_maps})
    prow = []
    for d, pp in part.items():
        for c, lst in pp.items():
            prow.append({"district_code": d, "partner_code": c, "maps": part_maps[d][c], "p": part_maps[d][c] / n_maps,
                         "acs_here_mean": float(np.mean([a for a, _ in lst])),
                         "acs_partner_mean": float(np.mean([b for _, b in lst]))})
    crow = [{"district_code": d, "kind": kind, "k": k, "maps": n, "p": n / n_maps}
            for kind, src in (("whole", whole_k), ("touching", touch_k)) for d, cnt in src.items()
            for k, n in sorted(cnt.items())]
    cols_p = ["district_code", "option", "pattern", "label", "whole", "shared", "maps", "p"]
    cols_q = ["district_code", "partner_code", "maps", "p", "acs_here_mean", "acs_partner_mean"]
    return {"patterns": pd.DataFrame(rows, columns=cols_p),
            "partners": pd.DataFrame(prow, columns=cols_q).sort_values(["district_code", "p"], ascending=[True, False]),
            "counts": pd.DataFrame(crow, columns=["district_code", "kind", "k", "maps", "p"])}
