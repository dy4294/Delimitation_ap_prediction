"""Divisions tab (app/district_sets.html): the script parses, and the features the owner signed off on
(2026-12-13: four seat colours, striped split mandals, mandal dots, Past results colouring with seat borders,
party picker, vote % on the map and in the Mandal key, mandal vote-share table) stay wired in."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

HTML = Path(__file__).resolve().parent.parent / "app" / "district_sets.html"


def _script() -> str:
    s = HTML.read_text(encoding="utf-8")
    return "\n".join(re.findall(r"<script>(.*?)</script>", s, re.S)).replace("__DATA__", "{}").replace("__UI__", "{}")


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_divisions_script_parses(tmp_path):
    f = tmp_path / "divisions.js"
    f.write_text(_script(), encoding="utf-8")
    r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


@pytest.mark.parametrize("hook", [
    'data-v="votes"',                 # Colour seats by -> Past results
    'id="party"',                     # party picker
    'id="ring"',                      # seat borders (filter) in Past results
    'id="hatch"',                     # stripes on split mandals
    "class\",\"mdot\"",               # a dot per mandal
    "function colourSet(",            # four colours, touching seats never alike
    "function mTouch(",               # ... including mandals that touch as drawn
    "function voteTable(",            # mandal panel: vote share by year
    "function shareShort(",           # vote % under each mandal name
    "constituency total, no booth results yet",   # 2024 (no booth data) flagged, never passed off as mandal-level
    "function mandalCombos(",          # requirement #4: a mandal's seat combinations
    "Weighted share of maps",          # combinations shown as a table, one row each
    "function yrCell(",                # estimated first place + lead per year
    "function comboDetail(",           # requirement #6: estimated votes + present constituencies and their results
    "function pastLine(",              # whole-seat past votes on every set seat
    "no election was held on these lines",    # estimates are labelled as estimates
])
def test_divisions_features_present(hook):
    assert hook in HTML.read_text(encoding="utf-8")
