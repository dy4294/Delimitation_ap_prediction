"""F13-F14: map effect against the ensemble, and incumbent impact."""
from __future__ import annotations

import numpy as np


# F13 -----------------------------------------------------------------------
def map_effect(draft_seats: float, ensemble_seats: np.ndarray) -> float:
    """F13: seats a party wins on the draft map minus the median over simulated maps (same votes)."""
    return float(draft_seats - np.median(ensemble_seats))


def ensemble_percentile(draft_value: float, ensemble_values: np.ndarray) -> float:
    """F13: % of simulated maps with a value <= the draft. >95 or <5 = unusual (a signal, not proof)."""
    return float((np.asarray(ensemble_values) <= draft_value).mean() * 100)


# F14 -----------------------------------------------------------------------
def overlap_score(shared_pop: float, old_pop: float, new_pop: float) -> float:
    """F14: Jaccard overlap = shared / (old + new - shared).  1 = unchanged, 0 = different seat."""
    union = old_pop + new_pop - shared_pop
    if union <= 0:
        raise ValueError("invalid populations")
    return shared_pop / union


def incumbent_high_impact(score: float, reservation_changed: bool, threshold: float = 0.5) -> bool:
    """F14: flag MLAs whose seat mostly changed or whose seat's reservation status flipped."""
    return score < threshold or reservation_changed
