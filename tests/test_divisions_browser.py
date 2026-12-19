"""Divisions tab, "Compare mandals across sets" (app/district_sets.html), checked in a real browser.

SYNTHETIC data only (six square mandals, three seats, three sets), built here. Skipped unless Playwright and a
Chrome / Chromium are installed (pip install playwright; playwright install chromium). Display only: the frame reads
the sets already on the page and changes no data."""
import json
import os
import shutil
from pathlib import Path

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

HTML = Path(__file__).resolve().parent.parent / "app" / "district_sets.html"
CHROME = os.environ.get("CHROME_PATH") or shutil.which("google-chrome") or shutil.which("chromium") or None


def _sq(x, y, w=100):
    return f"M{x},{y}L{x + w},{y}L{x + w},{y + w}L{x},{y + w}Z"


def _data():
    # mandals 1-5 drawn as squares (3 on top, 2 below); mandal 6 has no outline (noshape)
    pos = {"M1": (0, 0), "M2": (100, 0), "M3": (200, 0), "M4": (0, 100), "M5": (100, 100)}
    mandals = {}
    for i, (c, (x, y)) in enumerate(pos.items(), start=1):
        mandals[c] = {"n": f"Mandal {i}", "pop": 100000 + i, "kw": 1.0, "parts": [_sq(x, y)], "bb": [x, y, x + 100, y + 100],
                      "cx": x + 50, "cy": y + 50, "no": i}
    mandals["M6"] = {"n": "Mandal 6", "pop": 50000, "kw": 1.0, "parts": [], "bb": None, "cx": None, "cy": None, "no": 6, "noshape": True}

    def seat(codes):
        return {"codes": codes, "pop": 200000, "ac": "X", "sc": 0.0, "st": 0.0, "dev": 0.0, "devs": 0.0, "sh": {}}
    sets = [  # Set 1: M3 split between seats A and B (letters by lowest mandal number)
        {"o": 1, "p": 0.5, "maps": 10, "n": 10, "seats": [seat("M1;M2;M3*"), seat("M3*;M4"), seat("M5;M6")]},
        {"o": 2, "p": 0.3, "maps": 6, "n": 6, "seats": [seat("M1;M4"), seat("M2;M3"), seat("M5;M6")]},
        {"o": 3, "p": 0.2, "maps": 4, "n": 4, "seats": [seat("M1;M2"), seat("M3;M5"), seat("M4;M6")]},
    ]
    D = {"W": 300, "H": 200, "mandals": mandals, "villages": {}, "towns": {}, "sets": sets, "ideal": 200000, "dideal": 200000,
         "basis": "state", "madj": [["M1", "M2"], ["M2", "M3"], ["M1", "M4"], ["M4", "M5"], ["M2", "M5"]], "cmb": {},
         "dist": {"c": "LGD-TEST", "n": "Testpur", "full": "Testpur", "seats": 3, "pop": 650015, "mandals": 6, "maps": 20}}
    U = {"quick": True, "basis": "state", "compact": True, "look": "before", "four": [], "tol": 0.1, "share": 0.1, "votes": {},
         "pal": ["#4e79a7", "#f28e2b", "#59a14f", "#e15759", "#76b7b2", "#edc948"],
         "res": {"SC": ["#e9d7fe", "#b692f6", "#6941c6"], "ST": ["#fddcab", "#f38744", "#b54708"], "GEN": "#eef0f3", "cut": [0.5, 0.8],
                 "pill": {"SC": ["#f4ebff", "#6941c6"], "ST": ["#fef6ee", "#b54708"], "GEN": ["#f2f4f7", "#475467"]}}}
    safe = lambda o: json.dumps(o, separators=(",", ":")).replace("<", "\\u003c")  # noqa: E731
    return HTML.read_text(encoding="utf-8").replace("__DATA__", safe(D)).replace("__UI__", safe(U))


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            br = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox"]) if CHROME else p.chromium.launch()
        except Exception as e:  # pragma: no cover - no browser installed
            pytest.skip(f"no Chrome / Chromium: {e}")
        yield br
        br.close()


@pytest.fixture()
def page(browser):
    html = _data()
    ctx = browser.new_context(viewport={"width": 1400, "height": 1000})
    pg = ctx.new_page()
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    pg.on("console", lambda m: pg.errors.append(m.text) if m.type == "error" else None)
    pg.route("http://divisions.test/**", lambda r: r.fulfill(body=html, content_type="text/html"))
    pg.goto("http://divisions.test/index.html")
    yield pg
    assert pg.errors == [], pg.errors
    ctx.close()


def _drag_key_row(pg, code):
    pg.evaluate("""c=>{const src=document.querySelector(`#key tr.r[data-c="${c}"]`),dt=new DataTransfer(),sec=document.getElementById("mcsec");
      src.dispatchEvent(new DragEvent("dragstart",{bubbles:true,dataTransfer:dt}));
      window.__armed=document.getElementById("mcmp").classList.contains("armed");
      sec.dispatchEvent(new DragEvent("dragenter",{bubbles:true,cancelable:true,dataTransfer:dt}));
      sec.dispatchEvent(new DragEvent("dragover",{bubbles:true,cancelable:true,dataTransfer:dt}));
      window.__over=document.getElementById("mcmp").classList.contains("over");
      sec.dispatchEvent(new DragEvent("drop",{bubbles:true,cancelable:true,dataTransfer:dt}));
      src.dispatchEvent(new DragEvent("dragend",{bubbles:true,dataTransfer:dt}))}""", code)


def test_empty_state_then_drag_a_key_row_in(page):
    assert page.is_visible("#mcdrop") and "Drag mandals here" in page.inner_text("#mcdrop")
    _drag_key_row(page, "M1")
    assert page.evaluate("CM") == ["M1"]
    assert page.evaluate("[window.__armed, window.__over]") == [True, True]
    assert "over" not in page.get_attribute("#mcmp", "class") and "armed" not in page.get_attribute("#mcmp", "class")
    assert page.is_visible('#mcchips .mchip[data-c="M1"]')


def test_section_grip_drag_adds_nothing(page):
    page.evaluate("""()=>{const g=document.querySelector('#pgs .pg[data-k="key"] .grip'),dt=new DataTransfer(),sec=document.getElementById("mcsec");
      g.dispatchEvent(new DragEvent("dragstart",{bubbles:true,dataTransfer:dt}));sec.dispatchEvent(new DragEvent("drop",{bubbles:true,cancelable:true,dataTransfer:dt}));
      g.dispatchEvent(new DragEvent("dragend",{bubbles:true,dataTransfer:dt}))}""")
    assert page.evaluate("CM") == []


def test_matrix_matches_the_sets_and_together_counts(page):
    page.click('#topn button[data-v="99"]')
    for c in ("M1", "M2", "M3"):
        page.click(f'#key button[data-add="{c}"]')
    assert page.evaluate("CM") == ["M1", "M2", "M3"]
    cells = {(e["o"], e["c"]): e for e in page.eval_on_selector_all(
        "#mcmx .sc[data-o]", "es=>es.map(e=>({o:+e.dataset.o,c:e.dataset.c,t:e.textContent,part:e.classList.contains('part'),mate:e.classList.contains('mate')}))")}
    assert len(cells) == 9                               # 3 mandals x 3 sets
    assert cells[(1, "M3")]["t"] == "A·B" and cells[(1, "M3")]["part"]     # split mandal: both seats
    assert cells[(1, "M1")]["t"] == "A" and cells[(2, "M1")]["t"] == "A" and cells[(2, "M2")]["t"] == "B"
    assert cells[(3, "M3")]["t"] == "B"
    pills = page.eval_on_selector_all("#mcmx tfoot .tg", "es=>es.map(e=>e.dataset.k)")
    assert pills == ["all", "some", "some"]               # Set 1: M3 touches seat A, so all three share it ...
    assert page.inner_text("#mcmx tfoot .tg").startswith("◐")   # ... but only through part of a split mandal
    assert "only through part of a split mandal" in page.inner_text("#mchead")
    assert page.get_attribute("#mchead b[data-n]", "data-n") == "1"
    assert abs(float(page.get_attribute("#mchead b[data-w]", "data-w")) - 0.5) < 1e-9
    pairs = page.eval_on_selector_all("#mcpairs .pr", "es=>es.map(e=>e.textContent)")
    assert pairs == ["Mandal 2 + Mandal 3 2 of 3 sets · 80%", "Mandal 1 + Mandal 2 2 of 3 sets · 70%", "Mandal 1 + Mandal 3 1 of 3 sets · 50%"]
    assert page.eval_on_selector_all("path.cm", "es=>es.length") == 3          # chosen mandals outlined on the map


def test_split_labels_use_a_range_only_for_consecutive_seats(page):
    assert page.evaluate("[cmpLab([4,5,6,7]),cmpLab([1,4,6]),cmpLab([1,4,6,9]),cmpLab([0,2]),cmpLab([3])]") == ["E–H", "B·E·G", "B·E+2", "A·C", "D"]


def test_top6_columns_and_column_click_selects_the_set(page):
    page.evaluate("['M1','M4'].forEach(c=>cmpAdd(c))")
    assert page.eval_on_selector_all("#mcmx thead th.set", "es=>es.length") == 3
    assert page.inner_text("#mchead").startswith("✓ Share a seat")
    pills = page.eval_on_selector_all("#mcmx tfoot td .tg", "es=>es.map(e=>[e.dataset.k,e.className])")
    assert pills == [["none", "tg none"], ["all", "tg all"], ["none", "tg none"]]   # Set 2: M1 and M4 wholly in seat A
    page.click('#mcmx th.set[data-o="3"]')
    assert page.evaluate("S.set") == 3 and page.query_selector('#mcmx th.set.cur[data-o="3"]')


def test_duplicate_limit_keyboard_panel_remove_clear(page):
    page.evaluate("cmpAdd('M2')")
    page.evaluate("cmpAdd('M2')")
    assert page.evaluate("CM") == ["M2"] and "already" in page.inner_text("#mclive")
    page.focus('#key tr.r[data-c="M4"]')
    page.keyboard.press("+")
    assert page.evaluate("CM") == ["M2", "M4"]
    page.evaluate("focusMandal('M5')")
    page.click('#panel button[data-add="M5"]')
    assert page.evaluate("CM") == ["M2", "M4", "M5"]
    assert page.get_attribute('#panel button[data-add="M5"]', "aria-pressed") == "true"
    page.click('#key button[data-add="M5"]')               # pressing again removes
    assert page.evaluate("CM") == ["M2", "M4"]
    page.evaluate("cmpAdd('M6')")                           # no outline: can still be compared
    assert "no outline" in page.inner_text("#mcmx")
    page.click('#mcchips button[data-rm="M2"]')
    assert page.evaluate("CM") == ["M4", "M6"]
    page.click("#mcclear")
    assert page.evaluate("CM") == [] and page.is_visible("#mcdrop")
    page.evaluate("['M1','M2','M3','M4','M5','M6'].forEach(c=>cmpAdd(c))")
    assert len(page.evaluate("CM")) == 6                    # all six fit under the limit of 8
    assert page.evaluate("MCMAX") == 8


def test_list_is_kept_per_district_and_bad_storage_is_ignored(page):
    page.evaluate("['M3','M1'].forEach(c=>cmpAdd(c))")
    page.reload()
    assert page.evaluate("CM") == ["M3", "M1"]
    page.evaluate("localStorage.setItem(CMK+DS.c,'{not json')")
    page.reload()
    assert page.evaluate("CM") == []
    page.evaluate("localStorage.setItem(CMK+DS.c,JSON.stringify(['ELSEWHERE','M2','M2']))")
    page.reload()
    assert page.evaluate("CM") == ["M2"]


def test_hidden_in_compare_and_present_modes_kept_in_layouts(page):
    page.evaluate("cmpAdd('M1')")
    page.click("#cmpbtn")
    assert not page.is_visible("#mcsec")
    page.click('#topn button[data-v="6"]')
    assert page.is_visible("#mcsec") and page.evaluate("CM") == ["M1"]
    page.evaluate("presentOn(true)")
    assert not page.is_visible("#mcsec")
    page.evaluate("presentOn(false)")
    for lay in ("below", "maponly", "side"):
        page.click(f'#layseg button[data-l="{lay}"]')
        assert page.is_visible("#mcsec")


def test_shift_click_on_the_map_adds_plain_click_focuses(page):
    page.wait_for_timeout(600)
    box = page.evaluate("""(()=>{const r=ELM['M4'][0].getBoundingClientRect();for(const f of [.15,.25,.8,.85]){const x=r.left+r.width*f,y=r.top+r.height*f,t=document.elementFromPoint(x,y);
      if(t&&t.dataset&&t.dataset.c==='M4'&&t.dataset.seat==null)return[x,y]}return null})()""")   # a point on the mandal, not on its number label
    assert box
    page.mouse.move(*box)
    page.keyboard.down("Shift")
    page.mouse.down()
    page.mouse.up()
    page.keyboard.up("Shift")
    assert page.evaluate("CM") == ["M4"] and page.evaluate("S.focus") is None
    page.mouse.click(*box)
    assert page.evaluate("S.focus") == "M4"


def test_phone_width_frame_fits_and_first_column_sticks(page):
    page.evaluate("['M1','M2','M3','M4'].forEach(c=>cmpAdd(c))")
    page.set_viewport_size({"width": 390, "height": 900})
    page.wait_for_timeout(200)
    assert page.evaluate("document.getElementById('mcsec').getBoundingClientRect().right") <= 392
    page.evaluate("document.querySelector('.mcw').scrollLeft=300")
    off = page.evaluate("document.querySelector('#mcmx tbody th.stk').getBoundingClientRect().left-document.querySelector('.mcw').getBoundingClientRect().left")
    assert abs(off) <= 2


def test_saved_older_layout_gets_the_new_section_and_is_still_default(page):
    page.evaluate("""localStorage.setItem("dsLayout.v1",JSON.stringify({l:"side",pw:380,order:["votes","combos","villages"],pg:["sets","key"],col:{},wide:null}))""")
    page.reload()
    assert page.evaluate("[...document.querySelectorAll('#pgs>.pg')].map(e=>e.dataset.k)") == ["mcmp", "sets", "key"]
    assert page.evaluate("document.getElementById('layreset').hidden") is True
    page.evaluate("""localStorage.setItem("dsLayout.v1",JSON.stringify({pg:["key","sets"]}))""")
    page.reload()
    assert page.evaluate("[...document.querySelectorAll('#pgs>.pg')].map(e=>e.dataset.k)") == ["mcmp", "key", "sets"]
    assert page.evaluate("document.getElementById('msum').previousElementSibling.dataset.k") == "sets"   # combinations table stays under Sets


# ---- real mouse drag and drop + U / R pieces (2026-12-18): the earlier tests dispatch synthetic drag events; these
# move the mouse, as a person does. The Mandal key can be far below the Compare box (a dashboard frame does not scroll
# while dragging), so a drop pad appears in view when a drag starts.

def _data_ur():
    html = _data()
    D = json.loads(html.split("const D=", 1)[1].split(";\n", 1)[0]) if "const D=" in html else None
    return html, D


def _ur_html(two=False):
    import re
    base = _data()
    ur_seats = {1: [{"M3": [60000, 0]}, {"M3": [0, 40000]}, None], 2: [None, {"M3": [60000, 40000]}, None],
                3: [None, {"M3": [60000, 40000]}, None]}
    m = re.search(r'"sets":(\[.*?\]),"ideal"', base)
    sets = json.loads(m.group(1))
    for st in sets:
        for i, row in enumerate(ur_seats[st["o"]]):
            if row:
                st["seats"][i]["ur"] = row
        st["urv"] = {"M3": [{"p": st["p"], "maps": st["maps"],      # per mandal: placements of its U and R parts
                             "ur": [(r_ or {}).get("M3") for r_ in ur_seats[st["o"]]]}]}
    if two:                     # a second split mandal whose parts stay together, and a small R part of mandal 3
        for st in sets:
            st["urv"]["M5"] = [{"p": st["p"], "maps": st["maps"], "ur": [None, None, [30000, 70000]]}]
        sets[0]["urv"]["M3"][0]["ur"] = [[60000, 0], [0, 38000], [0, 2000]]
    ur = {"sets": json.loads(json.dumps(sets)), "basis": "census2011", "uv": ["U1"], "ut": [],
          "split": {"M3": {"n": "Mandal 3", "u": 60000, "r": 40000}}, "sum": {"M3": {"u": {"1": 1.0}, "r": {"1": 0.5, "2": 0.5}}}}
    if two:
        ur["split"]["M5"] = {"n": "Mandal 5", "u": 30000, "r": 70000}
        ur["sum"]["M5"] = {"u": {"1": 1.0}, "r": {"1": 1.0}}
    js = json.dumps(sets, separators=(",", ":")).replace("<", "\\u003c")
    out = base[:m.start(1)] + js + base[m.end(1):]
    vil = {"U1": {"n": "Town 3", "m": "M3", "parts": [_sq(200, 0, 50)], "bb": [200, 0, 250, 50], "cx": 225, "cy": 25},
           "R1": {"n": "Village 3", "m": "M3", "parts": [_sq(250, 50, 50)], "bb": [250, 50, 300, 100], "cx": 275, "cy": 75}}
    if two:                     # YSRCP view: the stored sets re-ordered by past wins, with a vote line
        ys = json.loads(json.dumps(sets))[::-1]
        for k, st in enumerate(ys):
            st["y"] = {"r": k + 1, "n": len(ys), "tie": 1, "tiep": st["p"], "best": k == 0, "a": [1, 3 - k, 0],
                       "b": [2, k, 3], "rg": [[1, 1], [3 - k, 3 - k], [0, 0]], "close": [0, 0, 0], "safe": 0,
                       "back": 3 - k, "split": 1}
            for seat in st["seats"]:
                seat["yw"] = [1.0, 1.0, 0.0]
        out = out.replace('"sets":', '"ysets":' + json.dumps(ys, separators=(",", ":")).replace("<", "\\u003c") + ',"sets":', 1)
    out = out.replace('"villages":{}', '"villages":' + json.dumps(vil, separators=(",", ":")), 1)
    return out.replace('"cmb":{}', '"cmb":{},"ur":' + json.dumps(ur, separators=(",", ":")), 1)


@pytest.fixture()
def page_ur(browser):
    html = _ur_html()
    ctx = browser.new_context(viewport={"width": 1400, "height": 700})
    pg = ctx.new_page()
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    pg.on("console", lambda m: pg.errors.append(m.text) if m.type == "error" else None)
    pg.route("http://divisions.test/**", lambda r: r.fulfill(body=html, content_type="text/html"))
    pg.goto("http://divisions.test/index.html")
    pg.evaluate("localStorage.clear()")
    yield pg
    assert pg.errors == [], pg.errors
    ctx.close()


def _mouse_drag(pg, src, dest_sel, wait_pad=True):
    src.scroll_into_view_if_needed()
    b = src.bounding_box()
    x, y = b["x"] + min(40, b["width"] / 2), b["y"] + b["height"] / 2
    pg.mouse.move(x, y)
    pg.mouse.down()
    for i in range(1, 6):
        pg.mouse.move(x + i * 4, y - i * 4)
    seen = None
    if wait_pad:
        assert pg.locator("#dpad").is_visible()
        seen = pg.evaluate("[parseFloat(document.getElementById('dpad').style.top), scrollY, innerHeight]")
    t = pg.locator(dest_sel).bounding_box()
    tx, ty = t["x"] + t["width"] / 2, t["y"] + t["height"] / 2
    for i in range(1, 16):
        pg.mouse.move(x + (tx - x) * i / 15, y + (ty - y) * i / 15)
    pg.mouse.up()
    pg.wait_for_timeout(150)
    return seen


def test_real_mouse_drag_from_far_below_uses_the_drop_pad(page_ur):
    pg = page_ur
    row = pg.locator('#key tr.r[data-c="M2"]')
    row.scroll_into_view_if_needed()
    assert not pg.locator("#mcsec").is_visible() or pg.locator("#mcsec").bounding_box()["y"] < 0   # Compare box out of view
    top, sy, vh = _mouse_drag(pg, row, "#dpad")
    assert sy <= top <= sy + vh                                                # the pad appeared in the part of the page in view
    assert pg.evaluate("CM") == ["M2"]
    assert pg.locator("#dpad").is_hidden()
    assert "added to Compare mandals" in pg.locator("#dtoast").inner_text()


def test_real_mouse_drag_onto_the_compare_box_still_works(page):
    pg = page
    pg.evaluate("localStorage.clear()")
    pg.set_viewport_size({"width": 1400, "height": 3000})                    # both in view
    _mouse_drag(pg, pg.locator('#key tr.r[data-c="M4"]'), "#mcmp", wait_pad=False)
    assert pg.evaluate("CM") == ["M4"]
    assert pg.locator("#dpad").is_hidden()


def test_drag_cancelled_hides_pad_and_adds_nothing(page_ur):
    pg = page_ur
    row = pg.locator('#key tr.r[data-c="M1"]')
    row.scroll_into_view_if_needed()
    b = row.bounding_box()
    pg.mouse.move(b["x"] + 40, b["y"] + 10)
    pg.mouse.down()
    for i in range(1, 6):
        pg.mouse.move(b["x"] + 40 + i * 6, b["y"] + 10 + i * 3)
    assert pg.locator("#dpad").is_visible()
    pg.keyboard.press("Escape")
    pg.mouse.up()
    pg.wait_for_timeout(150)
    assert pg.evaluate("CM") == [] and pg.locator("#dpad").is_hidden()


def test_ur_labels_chips_and_variant_box(page_ur):
    pg = page_ur
    chips = pg.locator('#key tr.r[data-c="M3"] .urchip')
    assert chips.count() == 2 and chips.nth(0).inner_text() == "3U" and chips.nth(1).inner_text() == "3R"
    card = pg.locator('#sets .setcard[data-o="1"]').inner_text()
    assert "3U 60,000" in card and "3R 40,000" in card
    assert "3U → Seat A (60,000)" in card and "3R → Seat B (40,000)" in card
    assert "U = urban part" in pg.locator("#legend").inner_text()


def test_ur_pieces_in_compare_by_click_and_by_real_drag(page_ur):
    pg = page_ur
    pg.locator('#key tr.r[data-c="M3"] .urchip[data-c="M3U"]').click()
    assert pg.evaluate("CM") == ["M3U"]
    _mouse_drag(pg, pg.locator('#key tr.r[data-c="M3"] .urchip[data-c="M3R"]'), "#dpad")
    assert pg.evaluate("CM") == ["M3U", "M3R"]
    cells = pg.evaluate("""[...document.querySelectorAll('#mcmx tbody tr')].map(r=>[r.dataset.c,[...r.querySelectorAll('td .sc')].map(x=>x.textContent.trim())])""")
    got = dict(cells)
    assert got["M3U"][:3] == ["A", "B", "B"] and got["M3R"][:3] == ["B", "B", "B"]
    tags = pg.evaluate("[...document.querySelectorAll('#mcmx tfoot .tg')].map(t=>t.dataset.k)")
    assert tags[:3] == ["none", "all", "all"]                                  # Set 1: U in A, R in B; Sets 2, 3: together
    assert "3U" in pg.locator("#mcchips").inner_text()


def test_piece_ignored_without_ur_data(page):
    assert page.evaluate("cmpAdd('M3U')") is False and page.evaluate("CM") == []


def test_ur_map_tags(page_ur):
    """'3U' / '3R' tags on the map at the urban and rural parts (synthetic: the town is village T1, the rest V1)."""
    pg = page_ur
    tags = pg.evaluate("[...document.querySelectorAll('#map g.urmap text')].map(t=>t.textContent)")
    assert sorted(tags) == ["3R", "3U"], tags


@pytest.fixture()
def page_ur2(browser):
    html = _ur_html(two=True)
    ctx = browser.new_context(viewport={"width": 1400, "height": 900})
    pg = ctx.new_page()
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    pg.route("http://divisions.test/**", lambda r: r.fulfill(body=html, content_type="text/html"))
    pg.goto("http://divisions.test/index.html")
    yield pg
    assert pg.errors == [], pg.errors
    ctx.close()


def test_several_split_mandals_together_line_small_parts_and_summary(page_ur2):
    pg = page_ur2
    card = pg.locator('#sets .setcard[data-o="1"]').inner_text()
    assert "Mandal 3 (3) in Set 1" in card                          # parts apart: a box of its own
    assert "small part in C (2,000)" in card and "3R → Seat B (38,000)" in card   # under 10% of R: not a seat of it
    assert "U and R together in one seat in this set: Mandal 5 (5)" in card
    assert "Mandal 5 (5) in Set 1" not in card                      # no box for a mandal whose parts stay together
    exp = pg.locator(".urexp").inner_text()
    assert "Split here: Mandal 3 (3U 60,000" in exp and "Mandal 5 (5U 30,000" in exp
    assert "How many seats each mandal" in exp                      # several mandals: summary folded away
    tags = pg.evaluate("[...document.querySelectorAll('svg .urmap text')].map(t => t.textContent)")
    assert {"3U", "3R"} <= set(tags)                                 # Mandal 5 has no village outlines: tags beside its name
    assert {"5U", "5R"} <= set(tags)


def test_ysrcp_view_orders_sets_by_past_wins_and_back(page_ur2):
    pg = page_ur2
    assert pg.locator("#ordfld").is_visible()
    first_chance = pg.evaluate("SETS[0].o")
    pg.click('#ord button[data-v="y"]')
    pg.wait_for_timeout(200)
    cards = pg.locator("#sets .setcard")
    top = cards.nth(0).inner_text()
    assert "YSRCP #1" in top and "Best for YSRCP" in top and "YSRCP 1 / 3 / 0" in top and "TDP+ 2 / 0 / 3" in top
    assert pg.evaluate("SETS[0].o") != first_chance and pg.evaluate("S.set") == pg.evaluate("SETS[0].o")
    assert "YSRCP view:" in pg.locator("#setp").inner_text()
    pg.click('#ord button[data-v="p"]')
    pg.wait_for_timeout(200)
    assert pg.evaluate("SETS[0].o") == first_chance and "YSRCP #" not in cards.nth(0).inner_text()


def test_ysrcp_view_hidden_without_data(page_ur):
    assert not page_ur.locator("#ordfld").is_visible()
