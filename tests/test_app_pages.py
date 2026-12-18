"""Dashboard smoke test: every page opens without an error (Streamlit AppTest, no browser).

Runs on the SYNTHETIC sample data (allocation only), so most pages show their 'run this step first' message; the
test catches import errors, broken page paths in the top menu and exceptions before any data-dependent code.
Interactive checks inside the HTML views (clicks, presentation mode) are done in the live review with a browser.
"""
from pathlib import Path

import pytest

pytest.importorskip("duckdb")
testing = pytest.importorskip("streamlit.testing.v1")

ROOT = Path(__file__).resolve().parents[1]
PAGES = ["views/overview.py", "views/seat_explorer.py", "views/districts.py", "views/districts_now.py", "views/map.py",
         "views/rules.py"]


@pytest.fixture(scope="module")
def data_dir(tmp_path_factory):
    from delimitation.pipeline import run_stage
    d = tmp_path_factory.mktemp("data")
    run_stage("allocation", "base", sample=True, data_dir=d)
    return d


@pytest.mark.parametrize("page", PAGES)
def test_every_page_opens_without_error(page, data_dir, monkeypatch):
    monkeypatch.setenv("DELIM_DATA_DIR", str(data_dir))
    at = testing.AppTest.from_file(str(ROOT / "app" / "Home.py"), default_timeout=60)
    at.run()
    if page != "views/overview.py":
        at.switch_page(page)
        at.run()
    assert not at.exception, [e.value for e in at.exception]
