"""Map simulator (ensemble) using ReCom from the open-source GerryChain library.

STATUS: scaffold - not yet tested against real AP data (TASKS.md Phase 3).

Plain words: start from a legal map, repeatedly merge two neighbouring seats and
re-split them randomly but legally, and save thousands of the resulting maps.

Run ONE district at a time (seats never cross district lines), then group ACs into PCs.
Requires: pip install -r requirements-geo.txt
"""
from __future__ import annotations

from functools import partial
from typing import Iterator


def run_recom_district(
    graph,                      # gerrychain.Graph of villages/wards in ONE district
    seed_assignment: dict,      # node -> starting seat id (must already be legal)
    pop_col: str = "population",
    tolerance: float = 0.10,
    steps: int = 50_000,
    thin: int = 50,
    seed: int = 42,
) -> Iterator[dict]:
    """Yield node->seat assignments for every `thin`-th step of a ReCom chain."""
    import random

    from gerrychain import MarkovChain, Partition, updaters
    from gerrychain.accept import always_accept
    from gerrychain.constraints import contiguous, within_percent_of_ideal_population
    from gerrychain.proposals import recom

    random.seed(seed)
    initial = Partition(graph, assignment=seed_assignment,
                        updaters={"population": updaters.Tally(pop_col, alias="population")})
    ideal = sum(initial["population"].values()) / len(initial)
    proposal = partial(recom, pop_col=pop_col, pop_target=ideal, epsilon=tolerance, node_repeats=2)
    chain = MarkovChain(
        proposal=proposal,
        constraints=[contiguous, within_percent_of_ideal_population(initial, tolerance)],
        accept=always_accept,
        initial_state=initial,
        total_steps=steps,
    )
    for i, part in enumerate(chain):
        if i % thin == 0:
            yield dict(part.assignment)


def gelman_rubin(chains: list[list[float]]) -> float:
    """R-hat for one summary statistic across chains. < 1.05 = chains agree (explored enough)."""
    import numpy as np

    x = np.asarray(chains, dtype=float)       # (m chains, n draws)
    m, n = x.shape
    chain_means = x.mean(axis=1)
    b = n * chain_means.var(ddof=1)
    w = x.var(axis=1, ddof=1).mean()
    var_hat = (n - 1) / n * w + b / n
    return float(np.sqrt(var_hat / w))
