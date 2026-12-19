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
    if two:                     # coverage of the sets (stage set_votes): mostly sets seen once -> 'Rough'
        out_cov = {"maps": 50, "sets": 31, "f1": 24, "cov": 0.52, "chao1": 125, "chains": 2, "tv": 1.0, "common": 0,
                   "need": 444, "shownp": 0.71}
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
    if two:
        out = out.replace('"sets":', '"cov":' + json.dumps(out_cov, separators=(",", ":")) + ',"sets":', 1)
        dsets = json.loads(json.dumps(sets))[:2]            # full run: two sets, the second new
        for k, st in enumerate(dsets):
            st["dp"] = {"fam": 1, "famp": 0.8, "fams": 2, "ch": 12 - 4 * k, "lo": 0.3 - 0.2 * k, "hi": 0.6 - 0.2 * k,
                        "quick": k == 0}
            if k == 0:                                       # chain-bootstrap ranges (the second set: older report)
                st["dp"].update({"plo": 0.35, "phi": 0.55, "top": 0.98, "flo": 0.7, "fhi": 0.9})
            st.pop("urv", None)
        deep = {"sets": dsets, "cov": {"maps": 5400, "sets": 180, "f1": 40, "cov": 0.993, "chao1": 230, "chains": 12,
                                       "tv": 0.12, "tvm": 0.08, "common": 25, "need": 0, "fams": 60, "quick": 0.41,
                                       "rhat": {"cut_edges": 1.01}, "rmax": 1.03, "edge": 0.07, "dvs": -0.04,
                                       "shownp": 0.62, "covr": 0.97, "fcov": 0.999, "fcovr": 0.98,
                                       "tvn": 0.1, "ftv": 0.15, "ftvn": 0.1, "rfam": 1.02, "rstat": 1.01,
                                       "chao1r": 240, "qrun": "0.27.0_ensemble_alt_x"}}
        out = out.replace('"cov":', '"deep":' + json.dumps(deep, separators=(",", ":")) + ',"cov":', 1)
        out = out.replace('"W":', '"geo":{"lo0":83.6,"la1":18.6,"kx":0.95,"k":300},"W":', 1)   # map position: satellite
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


def test_set_count_is_what_was_seen_with_coverage(page_ur2):
    pg = page_ur2
    title = pg.locator("#title").inner_text()
    assert "seen in 50 simulated maps" in title and "possible way" not in title
    sub = pg.locator("#sub").inner_text()
    assert "probably more than 125" in sub and "Rough:" in sub and "24 of the 31 sets were seen on one map" in sub
    assert "share 0 sets" in sub and "roughly 444 more independent maps" in sub
    kp = pg.locator("#kpis").inner_text()
    assert "sets seen" in kp and "52%" in kp


def test_no_coverage_line_without_data(page_ur):
    assert "Rough:" not in page_ur.locator("#sub").inner_text()
    assert "possible way" not in page_ur.locator("#title").inner_text()


def test_full_run_view_shows_deep_sets_and_checks(page_ur2):
    pg = page_ur2
    pg.click('#ord button[data-v="d"]')
    pg.wait_for_timeout(200)
    assert "5,400 simulated maps" in pg.locator("#title").inner_text()
    setp = pg.locator("#setp").inner_text()
    assert "Full run:" in setp and "12 independent chains" in setp and "Passes the checks" in setp
    assert "quick run's sets hold 41%" in setp and "98%" in setp and "chance alone gives about 10%" in setp
    assert "probably more than 240" in setp
    c0, c1 = pg.locator("#sets .setcard").nth(0).inner_text(), pg.locator("#sets .setcard").nth(1).inner_text()
    assert "likely 35%–55%" in c0 and "12/12 chains" in c0 and "family of 2 sets" in c0 and "(70%–90%)" in c0
    assert "Not in the quick run" not in c0 and "share in one chain" not in c0
    assert "8/12 chains" in c1 and "Not in the quick run" in c1 and "share in one chain 10%–40%" in c1
    assert "Full run · 5,400 maps · 12 chains" in pg.locator("#qb").inner_text()
    pg.click('#ord button[data-v="p"]')
    pg.wait_for_timeout(200)
    assert "50 simulated maps" in pg.locator("#title").inner_text()


def test_full_run_not_settled_when_chains_disagree_beyond_chance(page_ur2):
    pg = page_ur2
    pg.evaluate("DP.cov.ftv=0.9;DP.cov.quick=0")
    pg.click('#ord button[data-v="d"]')
    pg.wait_for_timeout(200)
    setp = pg.locator("#setp").inner_text()
    assert "Not yet settled" in setp and "still disagree" in setp
    assert "older map run (0.27.0_ensemble_alt_x) and should be rerun" in setp


def test_full_run_button_absent_without_deep_data(page_ur):
    assert page_ur.locator('#ord button[data-v="d"]').count() == 0


def _jpeg():
    import io
    from PIL import Image
    b_ = io.BytesIO()
    Image.new("RGB", (256, 256), (60, 90, 50)).save(b_, "JPEG")
    return b_.getvalue()


def test_satellite_background_toggles_and_lines_tiles_up(page_ur2):
    import math
    pg = page_ur2
    jpg = _jpeg()
    pg.route("https://server.arcgisonline.com/**", lambda r: r.fulfill(status=200, content_type="image/jpeg", body=jpg))
    assert pg.locator("#satattr").is_hidden()
    pg.click('#bg button[data-v="sat"]')
    pg.wait_for_timeout(500)
    assert "sat" in pg.get_attribute("#map", "class") and not pg.locator("#satattr").is_hidden()
    txt = pg.locator("#satattr").inner_text()
    assert "Esri World Imagery" in txt and "model's predictions" in txt
    assert pg.locator("#satmsg").is_hidden() and "satfail" not in pg.get_attribute("#map", "class")
    tiles = pg.evaluate("[...gS.children].map(e=>[e.dataset.t,+e.getAttribute('x'),+e.getAttribute('y'),"
                        "+e.getAttribute('width'),+e.getAttribute('height'),e.getAttribute('href')])")
    assert 0 < len(tiles) <= 80 and all("World_Imagery" in t[5] for t in tiles)
    px = pg.evaluate("VB[2]/svg.clientWidth")                 # map units per screen pixel
    for t, x0, y0, w, h, _ in tiles:                          # every tile at its true Mercator size (+ < 1 px overlap)
        z, x, y = map(int, t.split("/")[:3])
        n = 2 ** z
        lon = lambda i: i / n * 360 - 180                      # noqa: E731
        lat = lambda j: math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * j / n))))  # noqa: E731
        assert abs(x0 - (lon(x) - 83.6) * 0.95 * 300) < 0.01 and abs(y0 - (18.6 - lat(y)) * 300) < 0.01
        assert 0 <= w - (lon(x + 1) - lon(x)) * 0.95 * 300 < px and 0 <= h - (lat(y) - lat(y + 1)) * 300 < px
    assert pg.evaluate("getComputedStyle(gF).opacity") == "0.6"           # default seat-colour strength
    pg.fill("#satop", "70")
    pg.dispatch_event("#satop", "input")
    assert pg.evaluate("getComputedStyle(gF).opacity") == "0.7"
    assert pg.evaluate("localStorage.getItem('dsets_satop')") == "70"
    assert pg.evaluate("gN.childElementCount") == 0                       # no names unless asked
    pg.click('#bg button[data-v="hyb"]')
    pg.wait_for_timeout(400)
    names = pg.evaluate("[...gN.children].map(e=>e.getAttribute('href'))")
    assert len(names) >= 2 and len(names) % 2 == 0 and any("World_Transportation" in h for h in names) \
        and any("World_Boundaries_and_Places" in h for h in names)
    assert pg.evaluate("localStorage.getItem('dsets_bg')") == "hyb"
    assert pg.get_attribute('#bg button[data-v="hyb"]', "aria-pressed") == "true"
    pg.click('#bg button[data-v="plain"]')
    pg.wait_for_timeout(200)
    assert pg.evaluate("gS.childElementCount+gN.childElementCount") == 0 and pg.locator("#satattr").is_hidden()


def test_satellite_failure_says_so_and_falls_back(page_ur2):
    pg = page_ur2
    pg.route("https://server.arcgisonline.com/**", lambda r: r.fulfill(status=429, body="rate limited"))
    pg.click('#bg button[data-v="sat"]')
    pg.wait_for_timeout(600)
    assert not pg.locator("#satmsg").is_hidden()
    assert "not available right now" in pg.locator("#satmsg").inner_text()
    assert "satfail" in pg.get_attribute("#map", "class")
    pg.click('#bg button[data-v="plain"]')
    pg.wait_for_timeout(100)
    assert "satfail" not in (pg.get_attribute("#map", "class") or "")


def test_no_satellite_switch_without_map_position(page_ur):
    assert not page_ur.locator("#bgfld").is_visible()


def test_satellite_survives_zooming_in_and_back_quickly(page_ur2):
    """Tiles of a zoom left and re-entered within 2.5 s must not be removed by the first call's clean-up timer
    (seen 2026-12-19: one click on a mandal emptied the picture)."""
    pg = page_ur2
    jpg = _jpeg()
    pg.route("https://server.arcgisonline.com/**", lambda r: r.fulfill(status=200, content_type="image/jpeg", body=jpg))
    pg.click('#bg button[data-v="sat"]')
    pg.wait_for_timeout(400)
    pg.evaluate("""(()=>{const v=[...VB];satTiles([v[0],v[1],v[2]/8,v[3]/8]);satTiles(v);
                    satTiles([v[0],v[1],v[2]/8,v[3]/8]);satTiles(v)})()""")
    n0 = pg.evaluate("gS.childElementCount")
    pg.wait_for_timeout(2900)                                 # past every clean-up timer
    n1 = pg.evaluate("[...gS.children].filter(e=>e.dataset.t.split('/')[0]===String(satZoom())).length")
    assert n1 > 0 and n1 <= n0


def test_full_screen_map_fills_the_window_and_esc_leaves(page_ur2):
    pg = page_ur2
    jpg = _jpeg()
    pg.route("https://server.arcgisonline.com/**", lambda r: r.fulfill(status=200, content_type="image/jpeg", body=jpg))
    assert "Full screen" in pg.locator("#fsbtn").inner_text()
    assert pg.locator("#mapfs .fsonly").is_hidden()
    pg.click("#fsbtn")
    pg.wait_for_timeout(500)
    assert "mapfs" in pg.get_attribute("body", "class")
    vh = pg.evaluate("innerHeight")
    assert abs(pg.evaluate("document.getElementById('map').getBoundingClientRect().height") - vh) < 2
    assert pg.locator("#legend").is_hidden() and not pg.locator("#mapfs .fsonly").is_hidden()
    pg.click('#mapfs [data-bgv="hyb"]')                       # background switch inside full screen
    pg.wait_for_timeout(300)
    assert pg.get_attribute('#bg button[data-v="hyb"]', "aria-pressed") == "true"
    assert pg.get_attribute('#mapfs [data-bgv="hyb"]', "aria-pressed") == "true"
    assert pg.evaluate("gN.childElementCount") > 0
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(500)
    assert "mapfs" not in (pg.get_attribute("body", "class") or "")
    assert pg.locator("#fsbtn").inner_text().startswith("⛶")


def test_old_satellite_tiles_stay_until_the_new_zoom_has_loaded(page_ur2):
    """Slow network: after zooming, the old picture must stay underneath until the new tiles arrive."""
    pg = page_ur2
    jpg = _jpeg()
    held = []

    def tile(r):
        if getattr(tile, "hold", False):
            held.append(r)                                     # answered later, as on a slow network
        else:
            r.fulfill(status=200, content_type="image/jpeg", body=jpg)
    pg.route("https://server.arcgisonline.com/**", tile)
    pg.click('#bg button[data-v="sat"]')
    pg.wait_for_timeout(500)
    z0 = pg.evaluate("satZoom()")
    tile.hold = True
    pg.evaluate("(()=>{const v=[...VB];satTiles([v[0],v[1],v[2]/8,v[3]/8])})()")
    pg.wait_for_timeout(2900)                                  # past the first clean-up check, new tiles not in yet
    assert held and pg.evaluate(f"[...gS.children].filter(e=>e.dataset.t.split('/')[0]==='{z0}').length") > 0
    tile.hold = False
    for r in held:
        r.fulfill(status=200, content_type="image/jpeg", body=jpg)
    pg.wait_for_timeout(5500)                                  # new tiles in: the old ones go at the next check
    assert pg.evaluate("[...gS.children].filter(e=>e.dataset.ok==='1'&&gS._want.has(e.dataset.t)).length") > 0
    assert pg.evaluate(f"[...gS.children].filter(e=>e.dataset.t.split('/')[0]==='{z0}').length") == 0


def test_failed_satellite_tiles_are_retried_and_the_message_clears(page_ur2):
    pg = page_ur2
    jpg = _jpeg()
    seen = {}

    def tile(r):
        u = r.request.url.split("?")[0]
        seen[u] = seen.get(u, 0) + 1
        if seen[u] == 1:
            r.fulfill(status=429, body="busy")                 # the first try of every tile is rate-limited
        else:
            r.fulfill(status=200, content_type="image/jpeg", body=jpg)
    pg.route("https://server.arcgisonline.com/**", tile)
    pg.click('#bg button[data-v="sat"]')
    pg.wait_for_timeout(700)
    assert not pg.locator("#satmsg").is_hidden()
    pg.wait_for_timeout(2500)                                  # retried after 1.5 s
    assert pg.locator("#satmsg").is_hidden()
    assert pg.evaluate("[...gS.children].filter(e=>e.dataset.ok==='1').length") > 0


def test_full_screen_map_with_present_mode_and_esc_keep_the_focus(page_ur2):
    pg = page_ur2
    pg.route("https://server.arcgisonline.com/**", lambda r: r.fulfill(status=200, content_type="image/jpeg",
                                                                        body=_jpeg()))
    pg.evaluate("focusMandal(Object.keys(M)[0])")
    pg.wait_for_timeout(500)
    focus = pg.evaluate("S.focus")
    pg.click("#fsbtn")
    pg.wait_for_timeout(400)
    pg.evaluate("document.body.classList.add('present','fs')")
    assert abs(pg.evaluate("document.getElementById('map').getBoundingClientRect().height")
               - pg.evaluate("innerHeight")) < 2
    pg.evaluate("document.body.classList.remove('present','fs')")
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(400)
    assert "mapfs" not in (pg.get_attribute("body", "class") or "") and pg.evaluate("S.focus") == focus


def test_zoom_buttons(page_ur2):
    pg = page_ur2
    w0 = pg.evaluate("VB[2]")
    pg.click("#zin")
    pg.wait_for_timeout(600)
    w1 = pg.evaluate("VB[2]")
    assert w1 < w0 * 0.75                                      # zoomed in (limits as for Ctrl/⌘ + scroll)
    pg.click("#zout")
    pg.wait_for_timeout(600)
    assert pg.evaluate("VB[2]") > w1 * 1.3
    pg.locator("#map").focus()
    pg.keyboard.press("+")
    pg.wait_for_timeout(600)
    assert pg.evaluate("VB[2]") < w0
