"""Seat options & Lok Sabha tab: 'Past 3 elections' colours (app/views/_district_probs.py::_past_block)."""
import sys
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

for _p in ("app", "app/views"):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / _p))
st = pytest.importorskip("streamlit")
from _district_probs import _past_block  # noqa: E402


class _D:
    def __init__(self, df):
        self.df = df

    def has(self, name):
        return name == "predicted_seat_votes"

    def table(self, name, scenario):
        return self.df


def _rows(ac, shares):
    """shares: {year: {party: share}}"""
    return [{"ac_id": ac, "year": y, "election": "Assembly", "party": p, "share": s}
            for y, d in shares.items() for p, s in d.items()]


CFG = SimpleNamespace(raw={"alliance_contested_together": {2014: True, 2019: False, 2024: True},
                           "dashboard": {"four_colours": ["#b", "#g", "#o", "#y"]}})


def test_counts_wins_and_colours():
    df = pd.DataFrame(_rows("A-1", {2014: {"YSRCP": .50, "TDP": .45, "NDA": .45},
                                    2019: {"YSRCP": .52, "TDP": .40, "NDA": None},
                                    2024: {"YSRCP": .38, "TDP": .60, "NDA": .60}}))
    p = _past_block(_D(df), CFG, "base")
    assert p["seat"]["YSRCP"]["A-1"] == [2, "2014, 2019"]
    assert p["seat"]["TDP"]["A-1"] == [1, "2024"]
    assert p["col"] == {3: "#b", 2: "#g", 1: "#o", 0: "#dc6a66"}


def test_alliance_seat_given_to_jsp_is_not_a_ysrcp_win():
    # 2024: TDP not on the ballot (JSP stood for the alliance): the NDA share decides, not YSRCP vs nothing
    df = pd.DataFrame(_rows("A-2", {2014: {"YSRCP": .40, "TDP": .55, "NDA": .55},
                                    2019: {"YSRCP": .45, "TDP": .40, "NDA": None},
                                    2024: {"YSRCP": .35, "TDP": None, "NDA": .63}}))
    p = _past_block(_D(df), CFG, "base")
    assert p["seat"]["YSRCP"]["A-2"] == [1, "2019"]
    assert p["seat"]["TDP"]["A-2"][0] == 2


def test_2019_uses_tdp_alone_and_missing_year_gives_no_colour():
    df = pd.DataFrame(_rows("A-3", {2014: {"YSRCP": .40, "TDP": .55, "NDA": .55},
                                    2019: {"YSRCP": .41, "TDP": .40, "NDA": .60},   # NDA ignored in 2019
                                    2024: {"YSRCP": .35, "TDP": .60, "NDA": .60}})
                      + _rows("A-4", {2014: {"YSRCP": .40, "TDP": .55, "NDA": .55},
                                      2019: {"YSRCP": None, "TDP": None, "NDA": None},
                                      2024: {"YSRCP": .35, "TDP": .60, "NDA": .60}}))
    p = _past_block(_D(df), CFG, "base")
    assert p["seat"]["YSRCP"]["A-3"] == [1, "2019"]
    assert "A-4" not in p["seat"]["YSRCP"] and "A-4" not in p["seat"]["TDP"]


def test_no_table_gives_empty():
    class _N(_D):
        def has(self, name):
            return False
    assert _past_block(_N(None), CFG, "base") == {}
