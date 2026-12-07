"""Visual design layer: CSS, Plotly template and small HTML building blocks.

Purely presentational. No data processing happens here. All text coming from
uploaded data is HTML-escaped before it is rendered.
"""
from __future__ import annotations

import html

import plotly.graph_objects as go
import plotly.io as pio
import streamlit as st

# --------------------------------------------------------------------------- #
# Design tokens
# --------------------------------------------------------------------------- #
NAVY = "#0F1D33"
INK = "#1B2537"
MUTED = "#5B6B85"
PRIMARY = "#2457C5"
PRIMARY_SOFT = "#C9D8F5"
GOOD = "#15965F"
BAD = "#D43F4F"
SCEN = "#F29F3D"
GRID = "#EDF1F7"
FONT = "Inter, 'Segoe UI', system-ui, -apple-system, Roboto, 'Helvetica Neue', Arial, sans-serif"

COMPONENT_COLORS = {
    "Discounts": "#F2A0A8",
    "Returned sales": "#F6C78A",
    "Product cost": "#C8D1DE",
    "Delivery cost": "#9CC3F5",
    "Return handling": "#C6B6F0",
    "Contribution profit": GOOD,
}
DIVERGING = [[0.0, "#C8394A"], [0.25, "#EE9A9F"], [0.5, "#F7F5EF"], [0.75, "#8ED1AE"], [1.0, "#118A55"]]
BLUES = [[0.0, "#DCE7FA"], [1.0, "#1C47A6"]]
REDS = [[0.0, "#B4283A"], [1.0, "#F6C9CD"]]

# --------------------------------------------------------------------------- #
# Plotly template
# --------------------------------------------------------------------------- #
pio.templates["exec"] = go.layout.Template(layout=dict(
    font=dict(family=FONT, size=12.5, color="#3A4760"),
    title=dict(font=dict(family=FONT, size=15, color=NAVY), x=0.0, xanchor="left", xref="container",
               y=0.985, yanchor="top", yref="container", pad=dict(l=14, t=4)),
    paper_bgcolor="rgba(0,0,0,0)",
    plot_bgcolor="rgba(0,0,0,0)",
    colorway=[PRIMARY, SCEN, GOOD, "#8E6BD6", BAD, "#2BA3B8", "#7A8699"],
    xaxis=dict(showgrid=False, linecolor="#D3DAE6", tickcolor="#D3DAE6", ticks="outside", ticklen=4,
               zeroline=False, title=dict(font=dict(size=12, color=MUTED)), automargin=True),
    yaxis=dict(gridcolor=GRID, zeroline=True, zerolinecolor="#C9D1DF", zerolinewidth=1, showline=False,
               title=dict(font=dict(size=12, color=MUTED)), automargin=True),
    yaxis2=dict(showgrid=False, zeroline=False, tickmode="auto", nticks=7, title=dict(font=dict(size=12, color=MUTED))),
    legend=dict(orientation="h", yanchor="bottom", y=1.0, xanchor="right", x=1, bgcolor="rgba(0,0,0,0)",
                font=dict(size=11.5, color="#3A4760"), title=dict(text="")),
    hoverlabel=dict(bgcolor=NAVY, bordercolor=NAVY, font=dict(family=FONT, size=12, color="#FFFFFF")),
    bargap=0.32,
    barcornerradius=5,
    coloraxis=dict(colorbar=dict(thickness=10, outlinewidth=0, tickfont=dict(size=11, color=MUTED),
                                 title=dict(font=dict(size=11, color=MUTED)))),
    margin=dict(l=8, r=8, t=64, b=8),
))
pio.templates.default = "plotly_white+exec"

# --------------------------------------------------------------------------- #
# CSS
# --------------------------------------------------------------------------- #
_CSS = """
<style>
/* ---------- canvas ---------- */
[data-testid="stHeader"] { background: transparent; }
[data-testid="stMainBlockContainer"] { padding-top: 1.6rem; padding-bottom: 4rem; max-width: 1480px; }
hr { border-color: #E3E8F1; }

/* ---------- hero banner ---------- */
.hero { position: relative; overflow: hidden; border-radius: 20px; padding: 28px 34px 24px;
        background: linear-gradient(118deg, #0F1D33 0%, #17345F 52%, #2457C5 100%);
        box-shadow: 0 14px 34px rgba(15, 29, 51, .20); margin: 0 0 18px 0; }
.hero::before { content: ""; position: absolute; right: -90px; top: -120px; width: 360px; height: 360px;
        border-radius: 50%; background: radial-gradient(circle, rgba(110,164,255,.35), transparent 65%); }
.hero::after { content: ""; position: absolute; right: 140px; bottom: -150px; width: 300px; height: 300px;
        border-radius: 50%; background: radial-gradient(circle, rgba(242,159,61,.16), transparent 65%); }
.hero .eyebrow { position: relative; font-size: .72rem; letter-spacing: .16em; text-transform: uppercase;
        color: #9FC2FF; font-weight: 650; }
.hero .title { position: relative; color: #FFFFFF; font-size: 2.0rem; line-height: 1.2; font-weight: 750;
        margin: 6px 0 8px; letter-spacing: -.01em; }
.hero .sub { position: relative; color: #C8D5EC; font-size: .97rem; max-width: 900px; line-height: 1.55; }
.hero .chips { position: relative; display: flex; flex-wrap: wrap; gap: 8px; margin-top: 16px; }
.chip { display: inline-flex; align-items: center; gap: 6px; padding: 5px 12px; border-radius: 999px;
        font-size: .78rem; font-weight: 550; color: #EAF1FF; background: rgba(255,255,255,.10);
        border: 1px solid rgba(255,255,255,.18); }
.chip b { color: #FFFFFF; font-weight: 700; }
.chip.amber { background: rgba(242,159,61,.18); border-color: rgba(242,159,61,.45); color: #FFE2BC; }

/* ---------- section headers ---------- */
.sec { margin: 22px 0 10px; }
.sec .t { display: flex; align-items: center; gap: 10px; font-size: 1.18rem; font-weight: 700; color: #0F1D33;
          letter-spacing: -.005em; }
.sec .t::before { content: ""; width: 4px; height: 20px; border-radius: 4px;
          background: linear-gradient(180deg, #2457C5, #6EA4FF); }
.sec .s { color: #5B6B85; font-size: .88rem; margin: 4px 0 0 14px; line-height: 1.5; }
.grp { font-size: .7rem; letter-spacing: .14em; text-transform: uppercase; color: #7A889F; font-weight: 700;
       margin: 14px 0 6px 2px; }

/* ---------- KPI cards (st.metric) ---------- */
[data-testid="stMetric"] { position: relative; overflow: hidden; height: 100%; background: #FFFFFF;
        border: 1px solid #E3E8F1; border-radius: 14px; padding: 14px 18px 12px 20px;
        box-shadow: 0 1px 2px rgba(16,24,40,.04), 0 6px 18px rgba(16,24,40,.045);
        transition: box-shadow .2s ease, transform .2s ease; }
[data-testid="stMetric"]:hover { box-shadow: 0 2px 4px rgba(16,24,40,.06), 0 12px 28px rgba(16,24,40,.08);
        transform: translateY(-1px); }
[data-testid="stMetric"]::before { content: ""; position: absolute; left: 0; top: 0; bottom: 0; width: 4px;
        background: linear-gradient(180deg, #2457C5, #6EA4FF); }
[data-testid="stMetricLabel"] p { font-size: .74rem !important; text-transform: uppercase; letter-spacing: .07em;
        color: #5B6B85 !important; font-weight: 650 !important; }
[data-testid="stMetricValue"] { color: #0F1D33; letter-spacing: -.01em; }

/* ---------- tabs ---------- */
[data-testid="stTabs"] [role="tablist"] { gap: 2px; background: #FFFFFF; border: 1px solid #E3E8F1;
        border-radius: 14px; padding: 6px; box-shadow: 0 1px 2px rgba(16,24,40,.04), 0 6px 18px rgba(16,24,40,.04);
        overflow-x: auto; scrollbar-width: thin; }
[data-testid="stTab"] { height: auto; padding: 7px 11px; border-radius: 10px; margin: 0;
        transition: background .15s ease; white-space: nowrap; }
[data-testid="stTab"] p { font-size: .84rem; font-weight: 600; color: #51607A; }
[data-testid="stTab"]:hover { background: #F2F5FB; }
[data-testid="stTab"][aria-selected="true"] { background: #E9F0FD; }
[data-testid="stTab"][aria-selected="true"] p { color: #2457C5; }
[data-testid="stTabs"] .react-aria-SelectionIndicator,
[data-testid="stTabs"] [data-baseweb="tab-highlight"], [data-testid="stTabs"] [data-baseweb="tab-border"] { display: none; }

/* ---------- cards (keyed containers) ---------- */
[class*="st-key-card"] { background: #FFFFFF; border-radius: 16px !important; border-color: #E3E8F1 !important;
        box-shadow: 0 1px 2px rgba(16,24,40,.04), 0 6px 18px rgba(16,24,40,.045); }
[data-testid="stPlotlyChart"] { border-radius: 12px; }

/* ---------- insight cards ---------- */
.ins { position: relative; background: #FFFFFF; border: 1px solid #E3E8F1; border-radius: 14px;
       padding: 16px 20px 16px 22px; margin-bottom: 12px; overflow: hidden;
       box-shadow: 0 1px 2px rgba(16,24,40,.04), 0 6px 18px rgba(16,24,40,.04); }
.ins::before { content: ""; position: absolute; left: 0; top: 0; bottom: 0; width: 5px; background: var(--c); }
.ins .h { display: flex; align-items: center; gap: 10px; margin-bottom: 6px; }
.ins .n { flex: 0 0 auto; width: 26px; height: 26px; border-radius: 8px; display: grid; place-items: center;
          font-size: .8rem; font-weight: 750; color: var(--c); background: var(--bg); }
.ins .tt { font-weight: 700; color: #0F1D33; font-size: 1.0rem; }
.ins .tag { margin-left: auto; font-size: .68rem; font-weight: 700; letter-spacing: .08em; text-transform: uppercase;
            color: var(--c); background: var(--bg); padding: 3px 9px; border-radius: 999px; }
.ins .b { color: #3A4760; font-size: .93rem; line-height: 1.6; padding-left: 36px; }
.ins.bad  { --c: #D43F4F; --bg: #FCECEE; }
.ins.info { --c: #2457C5; --bg: #E9F0FD; }
.ins.good { --c: #15965F; --bg: #E6F5EE; }

/* ---------- landing page ---------- */
.feat-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 14px; margin: 6px 0 18px; }
.feat { background: #FFFFFF; border: 1px solid #E3E8F1; border-radius: 16px; padding: 18px 18px 16px;
        box-shadow: 0 1px 2px rgba(16,24,40,.04), 0 6px 18px rgba(16,24,40,.045); }
.feat .ic { width: 38px; height: 38px; border-radius: 11px; display: grid; place-items: center; font-size: 1.15rem;
        background: #E9F0FD; margin-bottom: 10px; }
.feat .ft { font-weight: 700; color: #0F1D33; margin-bottom: 4px; }
.feat .fd { color: #5B6B85; font-size: .87rem; line-height: 1.5; }
.steps { display: flex; gap: 10px; flex-wrap: wrap; margin: 4px 0 16px; }
.step { flex: 1 1 200px; display: flex; gap: 12px; align-items: flex-start; background: #FFFFFF;
        border: 1px dashed #C9D4E6; border-radius: 14px; padding: 14px 16px; }
.step .k { flex: 0 0 auto; width: 28px; height: 28px; border-radius: 50%; background: #2457C5; color: #fff;
        display: grid; place-items: center; font-weight: 700; font-size: .85rem; }
.step .d { color: #3A4760; font-size: .9rem; line-height: 1.45; }
.step .d b { color: #0F1D33; }

/* ---------- sidebar ---------- */
[data-testid="stSidebar"] { border-right: 1px solid #1E3050; }
[data-testid="stSidebar"] h2, [data-testid="stSidebar"] h3 { color: #FFFFFF; font-size: .78rem !important;
        letter-spacing: .14em; text-transform: uppercase; font-weight: 700; margin-top: .6rem; }
.brand { display: flex; align-items: center; gap: 12px; padding: 4px 2px 14px; margin-bottom: 8px;
         border-bottom: 1px solid #24385A; }
.brand .lg { width: 40px; height: 40px; border-radius: 12px; display: grid; place-items: center;
         background: linear-gradient(135deg, #2457C5, #6EA4FF); color: #fff; font-size: 1.2rem;
         box-shadow: 0 6px 16px rgba(36,87,197,.45); }
.brand .nm { color: #FFFFFF; font-weight: 750; font-size: 1.02rem; line-height: 1.15; }
.brand .sb { color: #8FA3C4; font-size: .74rem; letter-spacing: .04em; }
.side-foot { color: #8FA3C4; font-size: .76rem; line-height: 1.5; margin-top: 10px; padding-top: 10px;
         border-top: 1px solid #24385A; }

/* ---------- lever panels ---------- */
.ph { display: flex; gap: 12px; align-items: center; margin: 2px 0 6px; }
.ph .pn { flex: 0 0 auto; width: 30px; height: 30px; border-radius: 9px; display: grid; place-items: center;
          background: linear-gradient(135deg, #2457C5, #6EA4FF); color: #fff; font-weight: 750; font-size: .9rem; }
.ph .pt { font-weight: 700; color: #0F1D33; font-size: 1.0rem; line-height: 1.2; }
.ph .ps { color: #5B6B85; font-size: .8rem; }

/* ---------- misc ---------- */
[data-testid="stExpander"] details { background: #FFFFFF; border-radius: 14px; }
[data-testid="stAlert"] { border-radius: 12px; }
.stButton button[kind="primary"] { box-shadow: 0 6px 16px rgba(36,87,197,.28); font-weight: 650; }
.foot { text-align: center; color: #8A97AD; font-size: .78rem; margin-top: 34px; }
</style>
"""


def inject_css() -> None:
    st.markdown(_CSS, unsafe_allow_html=True)


def esc(x) -> str:
    return html.escape(str(x))


def brand() -> None:
    st.sidebar.markdown(
        '<div class="brand"><div class="lg">◆</div><div><div class="nm">Profit Decision Support</div>'
        '<div class="sb">Management analytics</div></div></div>', unsafe_allow_html=True)


def hero(title: str, subtitle: str, chips: list[str] | None = None, eyebrow: str = "Profitability analytics") -> None:
    chip_html = "".join(chips or [])
    st.markdown(
        f'<div class="hero"><div class="eyebrow">{esc(eyebrow)}</div><div class="title">{esc(title)}</div>'
        f'<div class="sub">{esc(subtitle)}</div>'
        + (f'<div class="chips">{chip_html}</div>' if chip_html else "") + "</div>",
        unsafe_allow_html=True)


def chip(label: str, value: str = "", amber: bool = False) -> str:
    v = f" <b>{esc(value)}</b>" if value else ""
    return f'<span class="chip{" amber" if amber else ""}">{esc(label)}{v}</span>'


def section(title: str, subtitle: str = "") -> None:
    sub = f'<div class="s">{esc(subtitle)}</div>' if subtitle else ""
    st.markdown(f'<div class="sec"><div class="t">{esc(title)}</div>{sub}</div>', unsafe_allow_html=True)


def panel_title(n: int, title: str, subtitle: str = "") -> None:
    sub = f'<div class="ps">{esc(subtitle)}</div>' if subtitle else ""
    st.markdown(f'<div class="ph"><div class="pn">{n}</div><div><div class="pt">{esc(title)}</div>{sub}</div></div>',
                unsafe_allow_html=True)


def group(label: str) -> None:
    st.markdown(f'<div class="grp">{esc(label)}</div>', unsafe_allow_html=True)


TONE_TAG = {"bad": "Attention", "info": "Context", "good": "Strength"}


def insight_card(n: int, tone: str, title: str, text: str) -> None:
    tone = tone if tone in TONE_TAG else "info"
    st.markdown(
        f'<div class="ins {tone}"><div class="h"><div class="n">{n}</div><div class="tt">{esc(title)}</div>'
        f'<div class="tag">{TONE_TAG[tone]}</div></div><div class="b">{esc(text)}</div></div>',
        unsafe_allow_html=True)


def features(items: list[tuple[str, str, str]]) -> None:
    cards = "".join(f'<div class="feat"><div class="ic">{ic}</div><div class="ft">{esc(t)}</div>'
                    f'<div class="fd">{esc(d)}</div></div>' for ic, t, d in items)
    st.markdown(f'<div class="feat-grid">{cards}</div>', unsafe_allow_html=True)


def steps(items: list[tuple[str, str]]) -> None:
    html_ = "".join(f'<div class="step"><div class="k">{i}</div><div class="d"><b>{esc(t)}</b><br>{esc(d)}</div></div>'
                    for i, (t, d) in enumerate(items, 1))
    st.markdown(f'<div class="steps">{html_}</div>', unsafe_allow_html=True)


def footer() -> None:
    st.markdown('<div class="foot">Historical figures are computed from the uploaded file · Scenario and goal-seek '
                'figures are hypothetical estimates, not forecasts · Data stays in your browser session</div>',
                unsafe_allow_html=True)
