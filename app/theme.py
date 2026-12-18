"""Dashboard look: a TailAdmin-style design system (white rounded cards on a grey-50 page, brand blue
#1d4ed8, soft badges and alerts) rebuilt for Streamlit, which cannot run Tailwind components directly.
Display only: no numbers are computed here.

Use:   theme.inject()                                  once per page, right after st.set_page_config
       theme.header(title, subtitle, eyebrow)          page title block
       theme.stats([...])                              row of stat cards (TailAdmin "metric" cards)
Font: Streamlit's bundled font everywhere (one family, nothing downloaded).
       theme.badge(text, tone) / theme.alert(...)      inline badge / alert box (HTML)
       with st.container(border=True, key="card_x"):  any key starting with "card" renders as a card
"""
from __future__ import annotations

from html import escape

import streamlit as st

BRAND = "#1d4ed8"
TONES = {  # (background, text, border) - TailAdmin success / error / warning / info / light
    "success": ("#ecfdf3", "#027a48", "#a6f4c5"),
    "error": ("#fef3f2", "#b42318", "#fecdca"),
    "warning": ("#fffaeb", "#b54708", "#fedf89"),
    "info": ("#eff6ff", "#1d4ed8", "#bfdbfe"),
    "light": ("#f2f4f7", "#344054", "#e4e7ec"),
}

ICONS = {  # simple 24-px line icons drawn for this project
    "seats": '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/>'
             '<rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
    "people": '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c.8-3.6 3.4-5.5 6.5-5.5s5.7 1.9 6.5 5.5"/>'
              '<circle cx="17" cy="9" r="2.5"/><path d="M16.5 14.6c2.6.2 4.4 1.9 5 4.9"/>',
    "map": '<path d="M3 6.5 8.5 4l7 2.5L21 4v13.5L15.5 20l-7-2.5L3 20z"/><path d="M8.5 4v13.5M15.5 6.5V20"/>',
    "layers": '<path d="m12 3 9 5-9 5-9-5z"/><path d="m3 13 9 5 9-5"/>',
    "check": '<circle cx="12" cy="12" r="9"/><path d="m8 12.5 2.7 2.7L16.5 9.5"/>',
    "alert": '<path d="M12 3.5 2.5 20h19z"/><path d="M12 10v4.5M12 17.2v.1"/>',
    "district": '<path d="M12 21s-7-5.5-7-11a7 7 0 0 1 14 0c0 5.5-7 11-7 11z"/><circle cx="12" cy="10" r="2.5"/>',
    "shield": '<path d="M12 3 4.5 6v6c0 4.5 3.2 7.8 7.5 9 4.3-1.2 7.5-4.5 7.5-9V6z"/>',
}

CSS = """
/* never override Streamlit's icon font (icons are font ligatures: overriding shows words like "arrow_right") */
[data-testid="stIconMaterial"], span[class*="material-symbols"], .material-symbols-rounded {
  font-family: 'Material Symbols Rounded' !important; }
.stApp { background: linear-gradient(180deg,#e8f0fc 0%,#eef4fb 320px,#f1f6fc 100%); color: #1d2939; }
.ta-title, .ta-sub, .ta-eyebrow, .ta-stat, .ta-kv, .ta-legend, .ta-alert, .ta-badge, .ta-bar { font-family: inherit; }
/* tablet: columns wrap instead of squeezing controls */
@media (max-width: 1100px) {
  div[data-testid="stHorizontalBlock"] { flex-wrap: wrap; row-gap: .5rem; }
  div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"] { min-width: calc(50% - 1rem) !important; }
  div.st-key-mainrow div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"] { min-width: 100% !important; }
  @media (min-width: 901px) { div[data-testid="stButtonGroup"] > div { flex-wrap: wrap !important; row-gap: 4px; overflow-x: visible !important; } }
  /* a column holding a segmented control gets the full row so its buttons stay on one line */
  div[data-testid="stColumn"]:has(div[data-testid="stButtonGroup"]) { min-width: 100% !important; }
}
/* toolbar reacts to its OWN width (the sidebar can narrow it without the window changing) */
div.st-key-card_toolbar { container-type: inline-size; }
@container (max-width: 1150px) {
  /* two rows, not three: Find / Area / Party / Election on one line, the Colour-by buttons on a line below */
  div.st-key-card_toolbar div[data-testid="stHorizontalBlock"] { flex-wrap: wrap; row-gap: .5rem; }
  div.st-key-card_toolbar div[data-testid="stColumn"]:has(div[data-testid="stButtonGroup"]) {
    min-width: 100% !important; order: 99; }
}
@media (max-width: 900px) {
  div[data-testid="stButtonGroup"] > div { flex-wrap: wrap !important; row-gap: 4px; overflow-x: visible !important; }
  div[data-testid="stButtonGroup"] button { padding: 0 8px; font-size: 13px; }
}
/* story strip: the one-line headline above the map */
.ta-story { background:#eff6ff; border:1px solid #dbeafe; border-radius:10px; padding:8px 14px; margin:2px 0 10px;
            font-size:14px; color:#1d2939; line-height:1.45; }
/* map card: keep the legend clear of the map's own buttons; label inside the map that a screenshot keeps */
div.st-key-card_map .ta-legend { padding-right: 72px; min-height: 44px; align-content: flex-start; }
div.st-key-card_map [data-testid="stDeckGlJsonChart"] { position: relative; }
div.st-key-card_map [data-testid="stDeckGlJsonChart"]::after {
  content: var(--map-mark, "Simulated map"); position: absolute; left: 8px; bottom: 8px;
  background: rgba(255,255,255,.88); color: #475467; font-size: 11px; padding: 2px 6px; border-radius: 6px;
  pointer-events: none; z-index: 5; }
.block-container { padding-top: 3.4rem; padding-bottom: 3rem; max-width: 1480px; }
header[data-testid="stHeader"] { background: #0a1a40; border-bottom: 3px solid #16a34a; }
/* top menu on the navy bar: light text, active page in a white pill */
header[data-testid="stHeader"] a, header[data-testid="stHeader"] a span, header[data-testid="stHeader"] [data-testid="stIconMaterial"] {
  color: #dbeafe !important; }
header[data-testid="stHeader"] a:hover { background: rgba(255,255,255,.10) !important; }
header[data-testid="stHeader"] a[aria-current="page"], header[data-testid="stHeader"] a[aria-current="page"] span,
header[data-testid="stHeader"] a[aria-current="page"] [data-testid="stIconMaterial"] {
  background: #ffffff !important; color: #0a1a40 !important; }
header[data-testid="stHeader"] button, header[data-testid="stHeader"] svg { color: #dbeafe; fill: currentColor; }
/* no sidebar: the scenario picker sits in every page header */
div.st-key-card_toolbar [data-testid="stPopoverButton"] { min-height: 40px; justify-content: space-between;
  font-weight: 400; border-color: #d0d5dd; }
@media (min-width: 641px) {
  section[data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"], [data-testid="stExpandSidebarButton"] {
    display: none !important; } }
/* phones: Streamlit moves the page menu into the sidebar, so keep its open button, styled for the navy bar */
@media (max-width: 640px) {
  [data-testid="stExpandSidebarButton"], [data-testid="stSidebarCollapsedControl"] button {
    background: #ffffff !important; color: #0a1a40 !important; border-radius: 8px !important; }
  [data-testid="stExpandSidebarButton"] *, [data-testid="stSidebarCollapsedControl"] button * { color: #0a1a40 !important; }
  [data-testid="stExpandSidebarButton"]::after { content: "Menu"; margin-left: 4px; font-weight: 600; font-size: 14px;
    color: #0a1a40; }
  [data-testid="stExpandSidebarButton"] { width: auto !important; padding: 0 10px !important; }
  div.st-key-card_map::before { content: "Pinch or tap − to see the whole state"; display: block; font-size: 12px;
    color: #475467; margin-bottom: 4px; }
  section[data-testid="stSidebar"] { background: #0a1a40; }
  section[data-testid="stSidebar"] a, section[data-testid="stSidebar"] a span { color: #dbeafe !important; }
  section[data-testid="stSidebar"] a[aria-current="page"], section[data-testid="stSidebar"] a[aria-current="page"] span {
    background: #fff !important; color: #0a1a40 !important; }
  .ta-grid { grid-template-columns: 1fr 1fr !important; gap: 8px !important; }
  .ta-icon { display: none !important; }
  .ta-stat { padding: 12px 12px 10px !important; }
  .ta-value { font-size: 1.25rem !important; }
  .ta-row .ta-badge { font-size: .7rem; padding: 1px 7px; }
  .ta-title { font-size: 1.35rem !important; }
  [data-testid="stExpandSidebarButton"] { box-shadow: 0 0 0 2px #93c5fd; }
  div[data-testid="stColumn"], div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"] { min-width: 100% !important; flex: 1 1 100% !important; }
  [data-testid="stSidebarCollapseButton"] * { opacity: 1 !important; color: #dbeafe !important; }
}
h1, h2, h3, h4 { color: #1d2939; letter-spacing: -0.01em; }

/* cards: any st.container(border=True, key="card...") */
div[class*="st-key-card"] { background: #fff; border: 1px solid #d3e0f3 !important; border-radius: 12px;
  padding: 18px 20px; box-shadow: 0 1px 3px rgba(10,26,64,.06); }
div[data-testid="stMetric"] { background: #fff; border: 1px solid #e4e7ec; border-radius: 12px; padding: 14px 18px;
  box-shadow: 0 1px 2px rgba(16,24,40,.05); }
div[data-testid="stMetricLabel"] p { color: #667085; font-size: .85rem; }
div[data-testid="stMetricValue"] { color: #1d2939; font-weight: 600; font-size: 1.5rem; }

/* brand colour on Streamlit controls (no .streamlit/config.toml: it stopped Streamlit 1.68 starting on macOS) */
.stButton button[kind="primary"], [data-testid="stBaseButton-segmented_controlActive"],
div[data-testid="stButtonGroup"] button[aria-checked="true"], div[data-testid="stButtonGroup"] button[aria-pressed="true"],
[data-testid="stBaseButton-pillsActive"] { background: #1d4ed8 !important; border-color: #1d4ed8 !important;
  color: #fff !important; }
.stButton button:hover { border-color: #1d4ed8; color: #1d4ed8; }
a, .stPageLink a { color: #1d4ed8; }

/* tabs: a white bar of pills; the open tab is filled dark blue (Streamlit 1.68 uses role=tablist / role=tab) */
.stTabs [role="tablist"], .stTabs [data-baseweb="tab-list"] { gap: 4px; background: #fff; border: 1px solid #d3e0f3;
  border-radius: 12px; padding: 4px; box-shadow: 0 1px 3px rgba(10,26,64,.06); width: fit-content; max-width: 100%;
  flex-wrap: wrap; }
.stTabs [role="tab"] { padding: 7px 16px !important; color: #344054; font-weight: 600; border-radius: 9px !important;
  height: auto; border: 0 !important; }
.stTabs [role="tab"] p { font-weight: 600; }
.stTabs [role="tab"]:hover { background: #eff6ff; color: #1d4ed8; }
.stTabs [role="tab"][aria-selected="true"] { background: #1d4ed8 !important; color: #fff !important; }
.stTabs [role="tab"][aria-selected="true"] p, .stTabs [role="tab"][aria-selected="true"] * { color: #fff !important; }
.stTabs [data-baseweb="tab-highlight"], .stTabs [data-baseweb="tab-border"], .stTabs .react-aria-SelectionIndicator { display: none !important; }
.stDataFrame { border: 1px solid #d3e0f3; border-radius: 12px; overflow: hidden; background: #fff; }
/* section headings: a short green bar, the secondary accent */
div[data-testid="stMarkdownContainer"] h4 { border-left: 4px solid #16a34a; padding-left: 10px; color: #0a1a40; font-size: 1.15rem !important; }
/* the brand colour also for focus/accents that Streamlit draws itself (hosted app has no theme flags) */
input:focus, [data-baseweb="select"] > div:focus-within { border-color: #1d4ed8 !important; box-shadow: 0 0 0 1px #1d4ed8 !important; }
[data-testid="stPopoverButton"]:hover, [data-testid="stPopoverButton"]:focus-visible { border-color: #1d4ed8 !important; color: #1d4ed8 !important; }
[data-testid="stSidebarCollapseButton"] button, [data-testid="stSidebarCollapseButton"] svg { color: #dbeafe !important; }
@media (max-width: 1100px) { .ta-badges { margin-bottom: 12px; } }
div[data-testid="stCaptionContainer"], div[data-testid="stCaptionContainer"] p { color: #475467; font-size: .85rem; }

/* segmented controls never overflow their column: buttons wrap to a second line instead */
/* scrolling side panels: a soft fade shows there is more below */
div.st-key-card_panel::after { content: ""; position: sticky; bottom: -1px; display: block; height: 26px;
  margin-top: -26px; background: linear-gradient(rgba(255,255,255,0), #fff); pointer-events: none; }
/* compact page header: eyebrow and status pills on one line, level with the scenario picker */
.ta-compact { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; padding-bottom: 10px; }
/* project components */
.ta-stabhead { background: linear-gradient(135deg,#0a1a40 0%,#0f2d6e 60%,#1a45a3 100%); box-shadow: inset 0 -4px 0 #16a34a;
  border-radius: 16px; padding: 16px 22px 18px; margin: 4px 0 10px; }
.ta-stabhead .ta-eyebrow { color: #93c5fd; } .ta-stabhead .ta-card-title { color: #fff; } .ta-stabhead .ta-sub { color: #dbeafe; margin: 4px 0 0; }
.ta-eyebrow { font-size: .78rem; font-weight: 700; color: #15803d; text-transform: uppercase; letter-spacing: .06em; }
.ta-title { font-size: 1.625rem; font-weight: 600; color: #1d2939; margin: 2px 0 2px; line-height: 1.25; }
.ta-sub { color: #475467; font-size: .92rem; margin-bottom: 4px; max-width: 980px; }
.ta-grid { display: grid; gap: 14px; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); margin: 6px 0 14px; }
.ta-stat { background: #fff; border: 1px solid #d3e0f3; border-radius: 12px; padding: 18px 18px 16px;
  box-shadow: 0 1px 2px rgba(16,24,40,.05); }
.ta-icon { width: 44px; height: 44px; border-radius: 12px; background: #eff6ff; display: flex; align-items: center;
  justify-content: center; margin-bottom: 14px; color: #1d4ed8; }
.ta-icon svg { width: 22px; height: 22px; fill: none; stroke: currentColor; stroke-width: 1.7; stroke-linecap: round;
  stroke-linejoin: round; }
.ta-label { color: #667085; font-size: .85rem; }
.ta-value { color: #1d2939; font-size: 1.55rem; font-weight: 600; line-height: 1.2; margin-top: 2px; }
.ta-row { display: flex; align-items: end; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
.ta-note { color: #667085; font-size: .8rem; margin-top: 6px; }
.ta-badge { display: inline-flex; align-items: center; gap: 4px; border-radius: 999px; padding: 2px 10px;
  font-size: .78rem; font-weight: 500; white-space: nowrap; }
.ta-alert { display: flex; gap: 10px; border-radius: 12px; padding: 10px 14px; border: 1px solid; font-size: .9rem;
  margin: 4px 0 12px; align-items: flex-start; }
.ta-alert svg { width: 18px; height: 18px; flex: none; margin-top: 2px; fill: none; stroke: currentColor;
  stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
.ta-kv { display: flex; justify-content: space-between; gap: 12px; padding: 8px 0; border-bottom: 1px solid #f2f4f7;
  font-size: .9rem; }
.ta-kv span:first-child { color: #667085; }
.ta-kv span:last-child { color: #1d2939; font-weight: 500; text-align: right; }
.ta-card-title { font-size: 1.05rem; font-weight: 600; color: #1d2939; margin-bottom: 2px; }
.ta-legend { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 14px; font-size: .82rem; color: #344054; }
.ta-legend b { font-weight: 600; color: #1d2939; margin-right: 4px; flex-basis: 100%; }
.ta-legend > span { white-space: nowrap; }
.ta-badges { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 6px; }
/* one-line district summary next to the picker */
.ta-summary { display: flex; flex-wrap: wrap; gap: 6px 22px; font-size: .9rem; color: #344054; padding-bottom: 6px; }
.ta-summary b { color: #0a1a40; font-weight: 600; }
.ta-summary small { color: #667085; font-size: .8rem; }
.ta-fixed-scenario { font-size: .85rem; color: #344054; line-height: 1.25; padding-bottom: 6px; }
.ta-fixed-scenario small { color: #667085; font-size: .78rem; }
/* visible keyboard focus in the brand colour (3:1 against white) */
button:focus-visible, a:focus-visible, [role="tab"]:focus-visible, input:focus-visible {
  outline: 3px solid #1d4ed8 !important; outline-offset: 2px; }
.ta-chip { display: inline-block; width: 18px; height: 12px; border-radius: 3px; vertical-align: middle;
  margin-right: 5px; border: 1px solid rgba(16,24,40,.15); }
.ta-bar { display: flex; align-items: center; gap: 8px; font-size: .88rem; padding: 3px 0; }
.ta-bar .t { flex: 1; height: 8px; background: #f2f4f7; border-radius: 99px; overflow: hidden; }
.ta-bar .f { height: 8px; border-radius: 99px; }
"""


def inject() -> None:
    """Add the theme CSS to the page (call once, right after st.set_page_config)."""
    st.markdown(f"<style>{CSS}</style>", unsafe_allow_html=True)


def icon(name: str) -> str:
    return f'<svg viewBox="0 0 24 24">{ICONS.get(name, ICONS["layers"])}</svg>'


def badge(text: str, tone: str = "light") -> str:
    bg, fg, _ = TONES.get(tone, TONES["light"])
    return f'<span class="ta-badge" style="background:{bg};color:{fg}">{escape(str(text))}</span>'


def header(title: str, subtitle: str = "", eyebrow: str = "") -> None:
    st.markdown((f'<div class="ta-eyebrow">{escape(eyebrow)}</div>' if eyebrow else "") +
                f'<div class="ta-title">{escape(title)}</div>' +
                (f'<div class="ta-sub">{subtitle}</div>' if subtitle else ""), unsafe_allow_html=True)


def alert_html(text: str, tone: str = "info", title: str = "") -> str:
    bg, fg, bd = TONES.get(tone, TONES["info"])
    head = f"<b>{escape(title)}</b> " if title else ""
    return (f'<div class="ta-alert" style="background:{bg};color:{fg};border-color:{bd}">'
            f'{icon("alert" if tone in ("warning", "error") else "check")}<div>{head}{text}</div></div>')


def alert(text: str, tone: str = "info", title: str = "") -> None:
    st.markdown(alert_html(text, tone, title), unsafe_allow_html=True)


def stat_html(label: str, value, note: str = "", icon_name: str = "layers", tag: str = "", tag_tone: str = "light") -> str:
    return (f'<div class="ta-stat"><div class="ta-icon">{icon(icon_name)}</div>'
            f'<div class="ta-label">{escape(label)}</div>'
            f'<div class="ta-row"><div class="ta-value">{escape(str(value))}</div>'
            f'{badge(tag, tag_tone) if tag else ""}</div>'
            f'{f"<div class=ta-note>{note}</div>" if note else ""}</div>')


def stats(cards: list[dict]) -> None:
    """cards: [{label, value, note?, icon?, tag?, tone?}] -> one responsive row of TailAdmin stat cards."""
    st.markdown('<div class="ta-grid">' + "".join(
        stat_html(c["label"], c["value"], c.get("note", ""), c.get("icon", "layers"), c.get("tag", ""),
                  c.get("tone", "light")) for c in cards) + "</div>", unsafe_allow_html=True)


def kv_html(rows: list[tuple[str, str]]) -> str:
    """Label / value rows for side panels (values may contain badge HTML)."""
    return "".join(f'<div class="ta-kv"><span>{escape(k)}</span><span>{v}</span></div>' for k, v in rows)


def chip(colour: str, label: str = "", style: str = "") -> str:
    return f'<span><span class="ta-chip" style="background:{colour};{style}"></span>{escape(label)}</span>'


def bar_html(label: str, n: int, total: int, colour: str, note: str = "", value: str | None = None) -> str:
    w = 0 if not total else round(100 * n / total)
    return (f'<div class="ta-bar"><span title="{escape(label)}" style="flex:0 0 42%;min-width:0;line-height:1.2;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{escape(label)}</span><div class="t" style="min-width:40px"><div class="f" '
            f'style="width:{w}%;background:{colour}"></div></div><span style="flex:0 0 auto;min-width:28px;text-align:right">'
            f'{value if value is not None else f"<b>{n}</b>"}{note}</span></div>')


def stack_html(parts: list[tuple[str, str, float]], note: str = "") -> str:
    """One 100% stacked bar + a legend list. parts: (label, colour, value); values are shown as % of their total."""
    total = sum(v for _, _, v in parts) or 1
    bar = "".join(f'<div title="{escape(lab)}" style="width:{100 * v / total:.2f}%;background:{c}"></div>'
                  for lab, c, v in parts if v > 0)
    rows = "".join(f'<div class="ta-kv"><span><span class="ta-chip" style="background:{c}"></span>{escape(lab)}'
                   f'</span><span>{100 * v / total:.0f}%</span></div>' for lab, c, v in parts)
    return (f'<div style="display:flex;height:12px;border-radius:99px;overflow:hidden;margin:6px 0 6px;'
            f'background:#f2f4f7">{bar}</div>{rows}' + (f'<div class="ta-note">{note}</div>' if note else ""))
