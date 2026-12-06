import pandas as pd
import pytest

from delimitation.crosswalk import build_weights, reaggregate, to_shares, validate_weights


def _parts():
    return pd.DataFrame({
        "booth_id":    ["B1", "B1", "B2"],
        "new_seat_id": ["A", "B", "B"],
        "electors":    [600, 400, 800],
    })


def test_f9_doc_example():
    w = build_weights(_parts())
    votes = pd.DataFrame({"booth_id": ["B1", "B1", "B2"], "party": ["NDA", "YSRCP", "NDA"],
                          "votes": [500, 300, 400]})
    out = reaggregate(votes, w)
    assert out.loc["A", "NDA"] == pytest.approx(300)
    assert out.loc["B", "NDA"] == pytest.approx(200 + 400)
    assert out.loc["A", "YSRCP"] == pytest.approx(180)
    assert to_shares(out).sum(axis=1).round(6).eq(1).all()


def test_f9_weights_sum_to_one():
    validate_weights(build_weights(_parts()))


def test_f9_bad_weights_raise():
    bad = pd.DataFrame({"booth_id": ["B1", "B1"], "new_seat_id": ["A", "B"], "weight": [0.7, 0.7]})
    with pytest.raises(ValueError):
        validate_weights(bad)


def test_f9_missing_booth_raises():
    w = build_weights(_parts())
    votes = pd.DataFrame({"booth_id": ["B9"], "party": ["NDA"], "votes": [10]})
    with pytest.raises(ValueError):
        reaggregate(votes, w)
