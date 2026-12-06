"""F9: move booth-level votes onto new seats.

weight(booth, new_seat) = electors of the booth living in new_seat / electors of the booth
votes(new_seat, party)  = sum over booths of weight x booth votes for party

Uses ELECTORS (not population) - golden rule #2.
"""
from __future__ import annotations

import pandas as pd


def build_weights(booth_parts: pd.DataFrame) -> pd.DataFrame:
    """Input columns: booth_id, new_seat_id, electors (electors of that booth inside that seat).
    Output adds `weight`."""
    df = booth_parts.groupby(["booth_id", "new_seat_id"], as_index=False)["electors"].sum()
    df["weight"] = df["electors"] / df.groupby("booth_id")["electors"].transform("sum")
    return df


def validate_weights(weights: pd.DataFrame, tol: float = 1e-3) -> None:
    """Every booth's weights must sum to 1. Raises if not."""
    sums = weights.groupby("booth_id")["weight"].sum()
    bad = sums[(sums - 1).abs() > tol]
    if not bad.empty:
        raise ValueError(f"{len(bad)} booths have weights not summing to 1: {bad.head().to_dict()}")
    if (weights["weight"] < 0).any():
        raise ValueError("negative weights found")


def reaggregate(booth_votes: pd.DataFrame, weights: pd.DataFrame) -> pd.DataFrame:
    """booth_votes columns: booth_id, party, votes.  Returns new_seat_id x party votes (wide)."""
    validate_weights(weights)
    merged = booth_votes.merge(weights[["booth_id", "new_seat_id", "weight"]], on="booth_id", how="inner")
    missing = set(booth_votes["booth_id"]) - set(weights["booth_id"])
    if missing:
        raise ValueError(f"{len(missing)} booths have no crosswalk entry")
    merged["w_votes"] = merged["votes"] * merged["weight"]
    return merged.pivot_table(index="new_seat_id", columns="party", values="w_votes", aggfunc="sum", fill_value=0.0)


def to_shares(seat_votes: pd.DataFrame) -> pd.DataFrame:
    """Convert vote counts to vote shares per seat (rows sum to 1)."""
    return seat_votes.div(seat_votes.sum(axis=1), axis=0)
