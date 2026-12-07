"""Profitability Decision-Support App (Streamlit).

Run:  .venv/Scripts/python.exe -m streamlit run app.py
Data is uploaded by the user, processed in memory and kept only in that user's session.
"""
from __future__ import annotations

import math
from dataclasses import replace

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

import analytics as an
import ui
from analytics import DIM_LABELS, Levers, _fmt_inr as inr

st.set_page_config(page_title="Profitability Decision Support", page_icon="📈", layout="wide")
ui.inject_css()

GOOD, BAD, NEUTRAL, ACCENT = ui.GOOD, ui.BAD, "#7A8699", ui.PRIMARY
SCEN = ui.SCEN
LIGHT = ui.PRIMARY_SOFT
_card_n = [0]


def pct(x, d=1):
    return "n/a" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x * 100:.{d}f}%"


def chart(fig, h=380):
    fig.update_layout(height=h, legend_title_text="")
    _card_n[0] += 1
    with st.container(border=True, key=f"card_chart_{_card_n[0]}"):
        st.plotly_chart(fig, width="stretch", theme=None, config={"displaylogo": False})


# --------------------------------------------------------------------------- #
# Upload & session-scoped data handling
# --------------------------------------------------------------------------- #
ui.brand()
st.sidebar.warning(
    "**Public classroom app.** Do not upload confidential, commercially sensitive or personal data. "
    "Files are processed in memory for your session only and are not stored.", icon="⚠️")
up = st.sidebar.file_uploader("Upload order data (CSV)", type=["csv"], key="uploader",
                              help="Any CSV with the required columns is accepted, whatever its file name.")

sig = None if up is None else (getattr(up, "file_id", None), up.name, up.size)
if st.session_state.get("_sig") != sig:
    # new upload, replacement or removal: clear everything derived from the previous file
    for key in list(st.session_state.keys()):
        if key != "uploader":
            del st.session_state[key]
    st.session_state["_sig"] = sig
    if up is not None:
        try:
            st.session_state["_data"] = an.load_and_clean(up.getvalue())
        except an.DataValidationError as e:
            st.session_state["_error"] = str(e)
        except Exception as e:  # never echo file contents
            st.session_state["_error"] = f"The file could not be processed ({type(e).__name__}). Please check that it is a valid CSV."

TITLE = "Profitability Decision-Support Dashboard"
SUBTITLE = ("Sales are strong but profit is not. Find the real drivers, test interventions and size "
            "what it takes to reach your profitability target.")

if up is None:
    ui.hero(TITLE, SUBTITLE, [ui.chip("Diagnose"), ui.chip("Simulate"), ui.chip("Goal-seek"), ui.chip("Prioritise")])
    st.info("👈 **Upload your order-level CSV file in the sidebar to begin.** Nothing is analysed until a file is uploaded.")
    ui.features([
        ("📊", "Diagnose profitability", "Reconciled waterfall from gross sales to contribution profit, with margins by "
                                         "category, product, campaign, channel and city."),
        ("🔍", "Find the real drivers", "Discount depth, returns, delivery punctuality and cost structure, with the "
                                        "loss-making segment combinations ranked automatically."),
        ("🧪", "Test decisions", "What-if levers for discounts, returns, delivery and costs, with overlaps between "
                                 "levers removed so benefits are not double-counted."),
        ("🎯", "Hit a target", "Goal seek finds a combination that reaches a profit or margin target, or proves "
                               "it is out of reach within your limits."),
    ])
    ui.steps([("Upload", "Add a CSV in the sidebar. Any file name works."),
              ("Filter", "Focus on dates, categories, campaigns or cities."),
              ("Decide", "Read the insights, run scenarios and rank actions.")])
    with st.container(border=True, key="card_schema"):
        st.markdown("**Required columns** (names are matched ignoring case and spaces):")
        st.code(", ".join(an.REQUIRED_COLUMNS))
        st.markdown("**Optional columns** (unlock more analysis): " + ", ".join(an.OPTIONAL_COLUMNS))
        st.caption("Returned must be Yes/No (or True/False, 1/0). Amounts are in INR per order line.")
    ui.footer()
    st.stop()

if "_error" in st.session_state:
    ui.hero(TITLE, SUBTITLE)
    st.error(f"**This file cannot be used.** {st.session_state['_error']}")
    st.stop()

data, report = st.session_state["_data"]
dims = an.available_dimensions(data)

# --------------------------------------------------------------------------- #
# Filters
# --------------------------------------------------------------------------- #
st.sidebar.header("Filters")
st.sidebar.caption("Leave a filter empty to include everything.")
fdf = data
fsig = []
if "Order_Date" in data.columns and data["Order_Date"].notna().any():
    dmin, dmax = data["Order_Date"].min().date(), data["Order_Date"].max().date()
    dr = st.sidebar.date_input("Order date range", value=(dmin, dmax), min_value=dmin, max_value=dmax, key="f_date")
    if isinstance(dr, (list, tuple)) and len(dr) == 2:
        fdf = fdf[(fdf["Order_Date"] >= pd.Timestamp(dr[0])) & (fdf["Order_Date"] <= pd.Timestamp(dr[1]))]
        fsig.append(tuple(dr))
    else:
        st.sidebar.caption("Select both a start and end date.")
for d in dims:
    opts = sorted(data[d].astype(str).unique())
    sel = st.sidebar.multiselect(DIM_LABELS[d], opts, key=f"f_{d}")
    if sel:
        fdf = fdf[fdf[d].isin(sel)]
    fsig.append(tuple(sel))
fsig = tuple(fsig)

st.sidebar.caption(f"Showing **{len(fdf):,}** of {len(data):,} valid orders.")
st.sidebar.markdown('<div class="side-foot">Actual = historical figures from your file.<br>Scenario = hypothetical '
                    'estimate under stated assumptions.</div>', unsafe_allow_html=True)

_chips = [ui.chip("Orders in view", f"{len(fdf):,}")]
if "Order_Date" in fdf.columns and fdf["Order_Date"].notna().any():
    _chips.append(ui.chip("Period", f"{fdf['Order_Date'].min():%d %b %Y} – {fdf['Order_Date'].max():%d %b %Y}"))
_active = sum(1 for d in dims if st.session_state.get(f"f_{d}"))
if "Order_Date" in data.columns and data["Order_Date"].notna().any():
    _dr = st.session_state.get("f_date")
    _active += int(bool(_dr) and tuple(_dr) != (dmin, dmax))
_chips.append(ui.chip("Filters", f"{_active} active" if _active else "none"))
_chips.append(ui.chip("Scenario figures are estimates", amber=True))
ui.hero(TITLE, "Actual results are historical figures from the uploaded file. Scenario and goal-seek figures are "
               "hypothetical estimates under stated assumptions, not forecasts or guarantees.", _chips)

if fdf.empty:
    st.warning("**No orders match the current filters.** Widen or clear some filters in the sidebar.")
    st.stop()

K = an.kpis(fdf)

tabs = st.tabs([":material/space_dashboard: Overview", ":material/troubleshoot: Profit drivers",
                ":material/local_shipping: Returns & delivery", ":material/lightbulb: Management Insights",
                ":material/tune: What-if scenarios", ":material/track_changes: Goal seek",
                ":material/flag: Action priorities", ":material/menu_book: Definitions & data quality"])

# --------------------------------------------------------------------------- #
# 1. Overview
# --------------------------------------------------------------------------- #
with tabs[0]:
    ui.group("Financial performance")
    c = st.columns(4)
    c[0].metric("Net sales (after discounts)", inr(K["net_sales"]), help="Gross sales minus discounts, before returns.")
    c[1].metric("Net revenue kept (after returns)", inr(K["net_revenue"]))
    c[2].metric("Contribution profit", inr(K["profit"]))
    c[3].metric("Contribution margin", pct(K["margin"]), help="Contribution profit ÷ net revenue kept.")
    ui.group("Volume, pricing & returns")
    c = st.columns(4)
    c[0].metric("Orders", f"{K['orders']:,.0f}", help=f"{K['units']:,.0f} units")
    c[1].metric("Average discount", f"{K['avg_discount_pct']:.1f}%", help="Total discounts ÷ gross sales")
    c[2].metric("Return rate (orders)", pct(K["return_rate"]), help=f"By value: {pct(K['return_rate_value'])} of net sales")
    c[3].metric("Loss-making orders", pct(K["loss_order_share"]))
    if "on_time_rate" in K or "avg_rating" in K:
        ui.group("Delivery & customer")
        c = st.columns(4)
        if "on_time_rate" in K:
            c[0].metric("On-time delivery", pct(K["on_time_rate"]))
            c[1].metric("Avg delay vs promise", f"{K['avg_delay_hours']:+.1f} h")
        if "avg_rating" in K:
            c[2].metric("Avg customer rating", f"{K['avg_rating']:.2f} / 5")
            c[3].metric("Orders with a rating", pct(K["rating_coverage"]))

    ui.section("Profit bridge and trend", "How gross sales turn into contribution profit, and how this moved over time.")
    left, right = st.columns([1.1, 1])
    with left:
        ret_cogs = float(fdf.loc[fdf["Returned"], "cogs"].sum())
        steps = [("Gross sales", K["gross"], "absolute"), ("Discounts", -K["discount_amt"], "relative"),
                 ("Net sales", K["net_sales"], "total"), ("Returned sales", -K["returned_sales"], "relative"),
                 ("Net revenue kept", K["net_revenue"], "total"),
                 ("Product cost – kept orders", -(K["cogs"] - ret_cogs), "relative"),
                 ("Product cost – returned items", -ret_cogs, "relative"),
                 ("Delivery cost", -K["delivery"], "relative"), ("Return handling", -K["return_handling"], "relative"),
                 ("Contribution profit", K["profit"], "total")]
        fig = go.Figure(go.Waterfall(
            x=[s[0] for s in steps], y=[s[1] for s in steps], measure=[s[2] for s in steps],
            text=[inr(s[1]) for s in steps], textposition="outside", textfont=dict(size=11, color="#3A4760"),
            connector=dict(line=dict(color="#C9D1DF", width=1, dash="dot")),
            decreasing=dict(marker=dict(color="#E8838D")), increasing=dict(marker=dict(color=GOOD)),
            totals=dict(marker=dict(color=ACCENT))))
        fig.update_layout(title="From gross sales to contribution profit (actual)", showlegend=False)
        fig.update_xaxes(tickangle=-30)
        fig.update_yaxes(tickprefix="₹")
        chart(fig, 430)
    with right:
        if "Order_Date" in fdf.columns and fdf["Order_Date"].notna().any():
            freq = "W" if (fdf["Order_Date"].max() - fdf["Order_Date"].min()).days > 27 else "D"
            t = fdf.dropna(subset=["Order_Date"]).set_index("Order_Date").resample(freq)[["net_revenue", "profit"]].sum()
            t["margin"] = t["profit"] / t["net_revenue"].replace(0, np.nan)
            fig = make_subplots(specs=[[{"secondary_y": True}]])
            fig.add_bar(x=t.index, y=t["net_revenue"], name="Net revenue kept", marker_color=LIGHT)
            fig.add_bar(x=t.index, y=t["profit"], name="Contribution profit", marker_color=ACCENT)
            fig.add_scatter(x=t.index, y=t["margin"] * 100, name="Margin %", mode="lines+markers",
                            line=dict(color=SCEN, width=3, shape="spline"),
                            marker=dict(size=7, color="#FFFFFF", line=dict(color=SCEN, width=2)), secondary_y=True)
            fig.update_yaxes(tickprefix="₹", secondary_y=False)
            fig.update_yaxes(title_text="Margin %", secondary_y=True)
            fig.update_layout(title=f"{'Weekly' if freq == 'W' else 'Daily'} revenue, profit and margin", barmode="overlay")
            chart(fig, 430)
        else:
            st.info("No usable Order_Date column, so the trend chart is not available.")

    if dims:
        ui.section("Profit by segment", "Bars show contribution profit (red = loss); the line shows the margin.")
        dsel = st.selectbox("Compare profit by", dims, format_func=DIM_LABELS.get, key="ov_dim")
        g = an.group_summary(fdf, dsel).sort_values("profit")
        fig = make_subplots(specs=[[{"secondary_y": True}]])
        fig.add_bar(x=g[dsel], y=g["profit"], name="Contribution profit",
                    marker_color=[GOOD if v >= 0 else BAD for v in g["profit"]])
        fig.add_scatter(x=g[dsel], y=g["margin"] * 100, name="Margin %", mode="markers+lines",
                        line=dict(color=SCEN, width=3),
                        marker=dict(size=8, color="#FFFFFF", line=dict(color=SCEN, width=2)), secondary_y=True)
        fig.update_yaxes(title_text="Contribution profit", tickprefix="₹", secondary_y=False)
        fig.update_yaxes(title_text="Margin %", secondary_y=True)
        fig.update_layout(title=f"Contribution profit and margin by {DIM_LABELS[dsel].lower()}")
        chart(fig)

# --------------------------------------------------------------------------- #
# 2. Profit drivers
# --------------------------------------------------------------------------- #
with tabs[1]:
    ui.section("What is driving profitability?", "Comparisons show historical associations within the data. They "
               "point to where to look, not proof of cause and effect.")
    dim_opts = dims + ["Discount_Band"] + (["Delivery_Status"] if "Delivery_Status" in fdf.columns else [])
    a, b = st.columns(2)
    with a:
        d1 = st.selectbox("Break down by", dim_opts, format_func=DIM_LABELS.get, key="dr_dim")
        p = an.per_100_gross(fdf, d1)
        order = an.group_summary(fdf, d1).sort_values("margin")[d1].astype(str).tolist()
        long = p.melt(id_vars=d1, var_name="Component", value_name="₹ per ₹100 gross")
        long[d1] = long[d1].astype(str)
        fig = px.bar(long, y=d1, x="₹ per ₹100 gross", color="Component", orientation="h",
                     category_orders={d1: order},
                     color_discrete_map=ui.COMPONENT_COLORS,
                     title=f"Where each ₹100 of gross sales goes, by {DIM_LABELS[d1].lower()}")
        fig.update_layout(legend=dict(orientation="h", yanchor="top", y=-0.16, xanchor="left", x=0))
        chart(fig, 460)
    with b:
        g = an.group_summary(fdf, "Discount_Band")
        fig = make_subplots(specs=[[{"secondary_y": True}]])
        fig.add_bar(x=g["Discount_Band"], y=g["margin"] * 100, name="Margin %",
                    marker_color=[GOOD if v >= 0 else BAD for v in g["margin"]])
        fig.add_scatter(x=g["Discount_Band"], y=g["return_rate"] * 100, name="Return rate %",
                        mode="lines+markers", line=dict(color=SCEN, width=3),
                        marker=dict(size=8, color="#FFFFFF", line=dict(color=SCEN, width=2)), secondary_y=True)
        fig.update_layout(title="Margin and return rate by discount depth")
        fig.update_yaxes(title_text="Margin %", secondary_y=False)
        fig.update_yaxes(title_text="Return rate %", secondary_y=True)
        chart(fig, 460)
        st.caption("Orders per band: " + ", ".join(f"{r.Discount_Band}: {r.orders:,.0f}" for r in g.itertuples()))

    if len(dims) >= 2:
        a, b = st.columns(2)
        with a:
            r1 = st.selectbox("Heat-map rows", dims, index=0, format_func=DIM_LABELS.get, key="hm_r")
            rest = [d for d in dims if d != r1]
            default_c = rest.index("Campaign") if "Campaign" in rest else 0
            c1 = st.selectbox("Heat-map columns", rest, index=default_c, format_func=DIM_LABELS.get, key="hm_c")
            g = an.group_summary(fdf, [r1, c1])
            pv = g.pivot(index=r1, columns=c1, values="margin") * 100
            fig = px.imshow(pv, text_auto=".1f", color_continuous_scale=ui.DIVERGING, color_continuous_midpoint=0,
                            aspect="auto", labels=dict(color="Margin %"),
                            title=f"Contribution margin % by {DIM_LABELS[r1].lower()} × {DIM_LABELS[c1].lower()}")
            chart(fig, 460)
        with b:
            bub = "Product" if "Product" in dims else dims[0]
            g = an.group_summary(fdf, bub)
            g["Return rate %"] = g["return_rate"] * 100
            g["Margin %"] = g["margin"] * 100
            fig = px.scatter(g, x="avg_discount_pct", y="Return rate %", size="net_sales", color="Margin %",
                             color_continuous_scale=ui.DIVERGING, color_continuous_midpoint=0, hover_name=bub,
                             labels={"avg_discount_pct": "Average discount %", "net_sales": "Net sales ₹"},
                             title=f"{DIM_LABELS[bub]}s: discount vs return rate (bubble = net sales)")
            fig.update_traces(marker=dict(line=dict(color="#FFFFFF", width=1.5), opacity=0.92))
            fig.update_xaxes(showgrid=True, gridcolor=ui.GRID)
            chart(fig, 460)

    ui.section("Biggest loss-making segment combinations",
               "Two-way segments with at least 30 orders, ranked by contribution loss.")
    hs = an.hotspots(fdf, top_n=15)
    if hs.empty:
        st.success("No two-way segment combination with at least 30 orders is loss-making in the current selection.")
    else:
        st.dataframe(hs.round({"Net sales": 0, "Profit": 0}), hide_index=True, column_config={
            "Net sales": st.column_config.NumberColumn("Net sales (₹)", format="localized"),
            "Profit": st.column_config.NumberColumn("Profit (₹)", format="localized"),
            "Margin": st.column_config.NumberColumn(format="percent"),
            "Return rate": st.column_config.NumberColumn(format="percent"),
            "Avg discount %": st.column_config.NumberColumn(format="%.1f")})
        st.caption("'Likely driver' names the metric most above the overall average for that segment.")

    with st.expander("Full segment table"):
        d2 = st.selectbox("Segment by", dim_opts, format_func=DIM_LABELS.get, key="tbl_dim")
        g = an.group_summary(fdf, d2).sort_values("profit")
        cols = [d2, "orders", "net_sales", "net_revenue", "profit", "margin", "avg_discount_pct", "return_rate",
                "loss_order_share", "profit_share"] + [c for c in ["on_time_rate", "avg_rating"] if c in g.columns]
        st.dataframe(g[cols], hide_index=True, column_config={
            "orders": st.column_config.NumberColumn("Orders", format="localized"),
            "net_sales": st.column_config.NumberColumn("Net sales (₹)", format="localized"),
            "net_revenue": st.column_config.NumberColumn("Net revenue kept (₹)", format="localized"),
            "profit": st.column_config.NumberColumn("Profit (₹)", format="localized"),
            "margin": st.column_config.NumberColumn("Margin", format="percent"),
            "avg_discount_pct": st.column_config.NumberColumn("Avg discount %", format="%.1f"),
            "return_rate": st.column_config.NumberColumn("Return rate", format="percent"),
            "loss_order_share": st.column_config.NumberColumn("Loss-making orders", format="percent"),
            "profit_share": st.column_config.NumberColumn("Share of profit", format="percent"),
            "on_time_rate": st.column_config.NumberColumn("On-time", format="percent"),
            "avg_rating": st.column_config.NumberColumn("Avg rating", format="%.2f")})

# --------------------------------------------------------------------------- #
# 3. Returns & delivery
# --------------------------------------------------------------------------- #
with tabs[2]:
    ui.section("Returns", "Why customers send orders back, and where return rates are highest.")
    a, b = st.columns(2)
    with a:
        if "Return_Reason" in fdf.columns and fdf["Returned"].any():
            r = fdf[fdf["Returned"]].groupby("Return_Reason").agg(orders=("w", "size"), profit=("profit", "sum")).reset_index()
            r = r.sort_values("orders")
            fig = px.bar(r, x="orders", y="Return_Reason", orientation="h", color="profit",
                         color_continuous_scale=ui.REDS, labels={"orders": "Returned orders", "Return_Reason": "",
                                                                  "profit": "Contribution ₹"},
                         title="Return reasons (colour = contribution lost on those orders)")
            chart(fig)
        else:
            st.info("No returns or no Return_Reason column in the current selection.")
    with b:
        if dims:
            rd = st.selectbox("Return rate by", dims, format_func=DIM_LABELS.get, key="rr_dim")
            g = an.group_summary(fdf, rd).sort_values("return_rate")
            g["Return rate %"] = g["return_rate"] * 100
            fig = px.bar(g, x="Return rate %", y=rd, orientation="h",
                         labels={rd: ""}, title=f"Return rate by {DIM_LABELS[rd].lower()}",
                         color_discrete_sequence=[SCEN])
            fig.add_vline(x=K["return_rate"] * 100, line_dash="dot", line_color=ui.NAVY, line_width=1.5,
                          annotation_text="overall", annotation_font=dict(size=11, color=ui.MUTED))
            chart(fig)

    if "Delivery_Status" in fdf.columns:
        ui.section("Delivery & customer experience", "Punctuality against the promised delivery time, and how it "
                   "relates to ratings, returns and margin.")
        g = an.group_summary(fdf, "Delivery_Status")
        order = [s for s in ["On time", "Late 0-6 h", "Late 6-12 h", "Late >12 h", "Unknown"] if s in set(g["Delivery_Status"])]
        g = g.set_index("Delivery_Status").loc[order].reset_index()
        a, b = st.columns(2)
        with a:
            fig = make_subplots(specs=[[{"secondary_y": True}]])
            fig.add_bar(x=g["Delivery_Status"], y=g["orders"], name="Orders", marker_color=LIGHT)
            if "avg_rating" in g.columns:
                fig.add_scatter(x=g["Delivery_Status"], y=g["avg_rating"], name="Avg rating", mode="lines+markers",
                                line=dict(color=ACCENT, width=3),
                                marker=dict(size=8, color="#FFFFFF", line=dict(color=ACCENT, width=2)), secondary_y=True)
            fig.update_layout(title="Delivery punctuality and customer rating")
            fig.update_yaxes(title_text="Orders", secondary_y=False)
            fig.update_yaxes(title_text="Avg rating (1-5)", secondary_y=True)
            chart(fig)
        with b:
            fig = make_subplots(specs=[[{"secondary_y": True}]])
            fig.add_bar(x=g["Delivery_Status"], y=g["margin"] * 100, name="Margin %", marker_color=ACCENT)
            fig.add_scatter(x=g["Delivery_Status"], y=g["return_rate"] * 100, name="Return rate %",
                            mode="lines+markers", line=dict(color=SCEN, width=3),
                            marker=dict(size=8, color="#FFFFFF", line=dict(color=SCEN, width=2)), secondary_y=True)
            fig.update_layout(title="Margin and return rate by delivery punctuality")
            fig.update_yaxes(title_text="Margin %", secondary_y=False)
            fig.update_yaxes(title_text="Return rate %", secondary_y=True)
            chart(fig)
        if dims:
            od = st.selectbox("On-time rate by", dims, format_func=DIM_LABELS.get, key="ot_dim")
            g2 = an.group_summary(fdf, od).sort_values("on_time_rate")
            g2["On-time %"] = g2["on_time_rate"] * 100
            fig = px.bar(g2, x=od, y="On-time %", labels={od: ""},
                         title=f"On-time delivery rate by {DIM_LABELS[od].lower()}", color_discrete_sequence=[ACCENT])
            chart(fig, 340)
    else:
        st.info("Delivery-time columns (Promised_Delivery_Hours, Actual_Delivery_Hours) are not available.")
    if "Customer_Rating" in fdf.columns and fdf["Customer_Rating"].notna().any():
        fig = px.histogram(fdf.dropna(subset=["Customer_Rating"]), x="Customer_Rating", nbins=20,
                           title="Distribution of customer ratings (rated orders only)", color_discrete_sequence=[ACCENT])
        fig.update_layout(bargap=0.08)
        chart(fig, 300)

# --------------------------------------------------------------------------- #
# 4. Management insights
# --------------------------------------------------------------------------- #
with tabs[3]:
    ui.section("Management Insights", "Generated automatically from the orders in the current filter selection. "
               "Findings describe historical patterns; they are associations, not proven causes.")
    _ins = an.generate_insights(fdf)
    c = st.columns(3)
    c[0].metric("Findings", f"{len(_ins)}")
    c[1].metric("Need attention", f"{sum(i['tone'] == 'bad' for i in _ins)}")
    c[2].metric("Context", f"{sum(i['tone'] != 'bad' for i in _ins)}")
    st.write("")
    for n_, item in enumerate(_ins, 1):
        ui.insight_card(n_, item["tone"], item["title"], item["text"])
    st.info("Next step: use **What-if scenarios** to test interventions, **Goal seek** to size what a target needs, "
            "and **Action priorities** to rank options.")

# --------------------------------------------------------------------------- #
# 5. What-if scenarios
# --------------------------------------------------------------------------- #
max_disc = float(math.ceil(data["Discount_Pct"].max()))
default_cap = float(min(max_disc, max(0.0, 5 * round(np.nanpercentile(data["Discount_Pct"], 75) / 5))))


def current_levers() -> Levers:
    ss = st.session_state
    return Levers(
        discount_cap=ss.get("lv_cap", default_cap) if ss.get("lv_cap_on", False) else None,
        cap_scope=tuple(ss.get("lv_cap_scope", ())), cap_scope_dim="Campaign" if "Campaign" in dims else None,
        volume_loss_per_pp=ss.get("lv_vol", 1.0),
        return_reduction=ss.get("lv_ret", 0.0) / 100, return_scope=tuple(ss.get("lv_ret_scope", ())),
        return_scope_dim="Category" if "Category" in dims else None,
        late_fix=ss.get("lv_late", 0.0) / 100, recovery=ss.get("lv_rec", 0.0) / 100,
        delivery_cost_reduction=ss.get("lv_deliv", 0.0) / 100, product_cost_reduction=ss.get("lv_cost", 0.0) / 100)


def reset_levers():
    for k in ["lv_cap_on", "lv_cap", "lv_cap_scope", "lv_ret", "lv_ret_scope", "lv_late", "lv_rec", "lv_deliv", "lv_cost"]:
        st.session_state.pop(k, None)


with tabs[4]:
    ui.section("What-if scenario analysis", "Change the decision levers below. The scenario is applied to the orders "
               "in the current filter selection and compared with their actual results. All scenario figures are estimates.")
    lc, rc = st.columns([1, 1.5])
    with lc:
        st.button("↺ Reset all levers to actual", on_click=reset_levers)
        with st.container(border=True, key="card_lv_disc"):
            ui.panel_title(1, "Discount policy", "Limit the deepest discounts")
            st.toggle("Apply a maximum discount cap", key="lv_cap_on")
            st.slider("Maximum discount allowed (%)", 0.0, max_disc, default_cap, 0.5, key="lv_cap",
                      disabled=not st.session_state.get("lv_cap_on", False))
            if "Campaign" in dims:
                st.multiselect("Apply cap only to these campaigns (empty = all)",
                               sorted(data["Campaign"].unique()), key="lv_cap_scope")
            st.number_input("Assumption: % of affected orders lost per 1 pp of discount removed", 0.0, 10.0, 1.0, 0.1,
                            key="lv_vol", help="Not measured in the data. 0 = customers buy regardless of the discount; "
                                               "higher = more price-sensitive customers. Test several values.")
        with st.container(border=True, key="card_lv_ret"):
            ui.panel_title(2, "Returns", "Avoid returns and recover returned stock")
            st.slider("Returns avoided (%)", 0.0, 100.0, 0.0, 0.5, key="lv_ret",
                      help="e.g. better size guides, product content, quality checks")
            if "Category" in dims:
                st.multiselect("Only in these categories (empty = all)", sorted(data["Category"].unique()),
                               key="lv_ret_scope")
            st.slider("Returned stock value recovered (%)", 0.0, 100.0, 0.0, 0.5, key="lv_rec",
                      help="Share of the product cost of returned items recovered by restocking/refurbishing.")
        with st.container(border=True, key="card_lv_ops"):
            ui.panel_title(3, "Operations & costs", "Delivery punctuality and unit costs")
            st.slider("Late deliveries made on time (%)", 0.0, 100.0, 0.0, 0.5, key="lv_late",
                      disabled="late_w" not in data.columns,
                      help="Also avoids the same share of returns whose reason mentions late delivery. "
                           "No effect on demand or ratings is assumed.")
            st.slider("Delivery cost reduction (%)", 0.0, 50.0, 0.0, 0.5, key="lv_deliv")
            st.slider("Product (unit) cost reduction (%)", 0.0, 30.0, 0.0, 0.5, key="lv_cost")

    LV = current_levers()
    scen = an.apply_scenario(fdf, LV)
    S = an.kpis(scen)
    with rc:
        ui.group("Scenario vs actual")
        if LV.is_baseline():
            st.info("No levers changed: the scenario equals the actual results (check: profit difference "
                    f"{inr(S['profit'] - K['profit'])}).")
        def _dl(diff, text, tol=1e-9):
            return None if abs(diff) < tol else text

        c = st.columns(3)
        c[0].metric("Contribution profit", inr(S["profit"]), delta=_dl(S["profit"] - K["profit"], inr(S["profit"] - K["profit"]), 0.5))
        c[1].metric("Contribution margin", pct(S["margin"]),
                    delta=_dl(S["margin"] - K["margin"], f"{(S['margin'] - K['margin']) * 100:+.1f} pp", 5e-5))
        c[2].metric("Net revenue kept", inr(S["net_revenue"]),
                    delta=_dl(S["net_revenue"] - K["net_revenue"], inr(S["net_revenue"] - K["net_revenue"]), 0.5))
        c = st.columns(3)
        c[0].metric("Orders (expected)", f"{S['orders']:,.0f}",
                    delta=_dl(S["orders"] - K["orders"], f"{S['orders'] - K['orders']:+,.0f}", 0.5))
        c[1].metric("Return rate", pct(S["return_rate"]), delta_color="inverse",
                    delta=_dl(S["return_rate"] - K["return_rate"], f"{(S['return_rate'] - K['return_rate']) * 100:+.1f} pp", 5e-5))
        if "on_time_rate" in S:
            c[2].metric("On-time delivery", pct(S["on_time_rate"]),
                        delta=_dl(S["on_time_rate"] - K["on_time_rate"],
                                  f"{(S['on_time_rate'] - K['on_time_rate']) * 100:+.1f} pp", 5e-5))

        rows = [("Gross sales", "gross"), ("Discounts", "discount_amt"), ("Net sales", "net_sales"),
                ("Returned sales", "returned_sales"), ("Net revenue kept", "net_revenue"), ("Product cost", "cogs"),
                ("Returned stock recovered", "recovery"), ("Delivery cost", "delivery"),
                ("Return handling", "return_handling"), ("Contribution profit", "profit")]
        comp = pd.DataFrame({"Measure": [r[0] for r in rows],
                             "Actual (₹)": [K[r[1]] for r in rows], "Scenario (₹, est.)": [S[r[1]] for r in rows]})
        comp["Change (₹)"] = comp["Scenario (₹, est.)"] - comp["Actual (₹)"]
        extra = pd.DataFrame({"Measure": ["Contribution margin", "Margin on net sales", "Return rate", "Average discount %"],
                              "Actual": [pct(K["margin"]), pct(K["margin_on_net_sales"]), pct(K["return_rate"]),
                                         f"{K['avg_discount_pct']:.1f}%"],
                              "Scenario (est.)": [pct(S["margin"]), pct(S["margin_on_net_sales"]), pct(S["return_rate"]),
                                                  f"{S['avg_discount_pct']:.1f}%"]})
        ui.group("Profit bridge: actual vs scenario")
        st.dataframe(comp.round(0), hide_index=True, column_config={c: st.column_config.NumberColumn(format="localized")
                                                           for c in comp.columns[1:]})
        st.dataframe(extra, hide_index=True)

        att = an.lever_attribution(fdf, LV)
        if len(att):
            ui.group("Contribution of each lever")
            st.caption("Each lever on its own vs. all together. The 'interaction' row shows how much levers overlap "
                       "(e.g. recovering stock is worth less once returns fall), so benefits are not double-counted.")
            st.dataframe(att, hide_index=True, column_config={
                "Profit change": st.column_config.NumberColumn("Profit change (₹)", format="localized"),
                "Margin change (pp)": st.column_config.NumberColumn(format="%+.2f"),
                "Orders change": st.column_config.NumberColumn(format="%+.0f")})

    if dims and not LV.is_baseline():
        ui.section("Where the scenario changes profit")
        sd = st.selectbox("Actual vs scenario profit by", dims, format_func=DIM_LABELS.get, key="sc_dim")
        ga = an.group_summary(fdf, sd)[[sd, "profit"]].assign(Result="Actual")
        gs = an.group_summary(scen, sd)[[sd, "profit"]].assign(Result="Scenario (est.)")
        fig = px.bar(pd.concat([ga, gs]), x=sd, y="profit", color="Result", barmode="group",
                     color_discrete_map={"Actual": ACCENT, "Scenario (est.)": SCEN},
                     labels={"profit": "Contribution profit ₹", sd: ""},
                     title=f"Contribution profit by {DIM_LABELS[sd].lower()}: actual vs scenario")
        chart(fig)

    ui.section("Compare saved scenarios", "Save the current lever settings and compare them side by side.")
    saved = st.session_state.setdefault("saved_scenarios", {})
    n1, n2 = st.columns([3, 1], vertical_alignment="bottom")
    name = n1.text_input("Scenario name", value=f"Scenario {len(saved) + 1}", key="sc_name", max_chars=40)
    if n2.button("💾 Save current scenario", disabled=LV.is_baseline(), width="stretch"):
        if name.strip():
            saved[name.strip()] = LV
        else:
            st.warning("Please enter a scenario name.")
    if saved:
        tbl = [{"Scenario": "Actual (historical)", "Profit (₹)": K["profit"], "Margin": K["margin"],
                "Net revenue (₹)": K["net_revenue"], "Return rate": K["return_rate"], "Orders": K["orders"]}]
        for nm, lv in saved.items():
            s = an.kpis(an.apply_scenario(fdf, lv))
            tbl.append({"Scenario": nm + " (est.)", "Profit (₹)": s["profit"], "Margin": s["margin"],
                        "Net revenue (₹)": s["net_revenue"], "Return rate": s["return_rate"], "Orders": s["orders"]})
        st.dataframe(pd.DataFrame(tbl).round({"Profit (₹)": 0, "Net revenue (₹)": 0, "Orders": 0}), hide_index=True, column_config={
            "Profit (₹)": st.column_config.NumberColumn(format="localized"),
            "Net revenue (₹)": st.column_config.NumberColumn(format="localized"),
            "Margin": st.column_config.NumberColumn(format="percent"),
            "Return rate": st.column_config.NumberColumn(format="percent"),
            "Orders": st.column_config.NumberColumn(format="localized")})
        st.caption("Saved scenarios are re-evaluated on the current filter selection.")
        if st.button("Clear saved scenarios"):
            st.session_state["saved_scenarios"] = {}
            st.rerun()

    with st.expander("How the scenario is calculated (assumptions)"):
        st.markdown("""
- **Order-level, expected-value model.** Every order is recalculated with all levers applied together, so
  interactions are captured and no benefit is counted twice.
- **Discount cap:** orders discounted above the cap are re-priced at the cap (gross × (1 − cap)). A share of those
  orders is assumed lost, equal to *assumption % × percentage points removed* (capped at 100%). Lost orders
  remove their revenue *and* their costs.
- **Returns avoided:** the selected share of returned orders become kept sales; return handling cost is avoided;
  the product cost was already incurred, so it is unchanged.
- **Late deliveries fixed:** improves the on-time rate and avoids the same share of returns whose reason mentions
  late delivery. No effect on demand or ratings is assumed.
- **Returned stock recovered:** a share of the product cost of the orders *still* returned is recovered.
- **Delivery / product cost reductions:** applied proportionally to all remaining orders.
- **Not modelled:** customer ratings, competitor reactions, long-term loyalty, and the cost of making the
  interventions themselves. Historical associations are **not** treated as causal effects.
""")

# --------------------------------------------------------------------------- #
# 6. Goal seek
# --------------------------------------------------------------------------- #
def apply_goal_result():
    lv: Levers = st.session_state.get("gs_apply")
    if lv is None:
        return
    up_ = lambda x: min(100.0, math.ceil(x * 100 * 2 - 1e-9) / 2)  # round up to 0.5 pp slider steps
    st.session_state["lv_cap_on"] = lv.discount_cap is not None
    if lv.discount_cap is not None:
        st.session_state["lv_cap"] = float(lv.discount_cap)
    st.session_state["lv_ret"] = up_(lv.return_reduction)
    st.session_state["lv_late"] = up_(lv.late_fix)
    st.session_state["lv_rec"] = up_(lv.recovery)
    st.session_state["lv_deliv"] = min(50.0, up_(lv.delivery_cost_reduction))
    st.session_state["lv_cost"] = min(30.0, up_(lv.product_cost_reduction))


with tabs[5]:
    ui.section("Goal seek: what would it take to reach a target?", "Set a target and the maximum feasible change for "
               "each lever. The search finds a combination that meets the target on the current filter selection, or "
               "shows that it cannot be met within those limits. Scope settings and the volume-loss assumption are "
               "taken from the What-if tab.")
    a, b = st.columns([1, 1.4])
    with a:
        with st.container(border=True, key="card_gs_in"):
            ui.panel_title(1, "Target", "What management wants to achieve")
            ttype = st.radio("Target type", ["Contribution margin (%)", "Contribution profit (₹)"], key="gs_type")
            if ttype.startswith("Contribution margin"):
                tval = st.number_input("Target margin (%)", -100.0, 99.0,
                                       float(round(K["margin"] * 100 + 5, 0)) if not math.isnan(K["margin"]) else 10.0,
                                       0.5, key="gs_tm")
                target_type, target = "margin", tval / 100
            else:
                tval = st.number_input("Target contribution profit (₹)", value=float(round(K["profit"] * 1.25 if K["profit"] > 0
                                                                                          else abs(K["profit"]) * 0.5, -3)),
                                       step=10000.0, key="gs_tp")
                target_type, target = "profit", tval
            ui.panel_title(2, "Intervention limits", "The maximum management considers feasible")
            lim = {
                "return_reduction": st.slider("Returns avoided: up to (%)", 0.0, 100.0, 30.0, 1.0, key="gs_l_ret") / 100,
                "late_fix": (st.slider("Late deliveries fixed: up to (%)", 0.0, 100.0, 50.0, 1.0, key="gs_l_late") / 100
                             if "late_w" in data.columns else 0.0),
                "recovery": st.slider("Returned stock recovered: up to (%)", 0.0, 100.0, 30.0, 1.0, key="gs_l_rec") / 100,
                "delivery_cost_reduction": st.slider("Delivery cost cut: up to (%)", 0.0, 50.0, 10.0, 1.0, key="gs_l_del") / 100,
                "product_cost_reduction": st.slider("Product cost cut: up to (%)", 0.0, 30.0, 5.0, 0.5, key="gs_l_cost") / 100,
            }
            use_cap = st.checkbox("Allow a discount cap", value=True, key="gs_cap")
            cap_floor = st.slider("Lowest discount cap allowed (%)", 0.0, max_disc, min(default_cap, max_disc), 0.5,
                                  key="gs_floor", disabled=not use_cap)
            run = st.button("🎯 Run goal seek", type="primary", width="stretch")

    base_lv = current_levers()
    gs_key = (fsig, target_type, round(target, 6), tuple(sorted(lim.items())), use_cap, cap_floor,
              base_lv.volume_loss_per_pp, base_lv.cap_scope, base_lv.return_scope)
    if run:
        if target_type == "margin" and target >= 1:
            st.session_state["gs_result"] = (gs_key, None)
        else:
            with st.spinner("Searching…"):
                res = an.goal_seek(fdf, replace(base_lv, discount_cap=None), target_type, target, lim,
                                   cap_floor if use_cap else None, use_cap)
            st.session_state["gs_result"] = (gs_key, res)
    with b:
        with st.container(border=True, key="card_gs_out"):
            ui.panel_title(3, "Result", "Hypothetical estimate under the stated assumptions")
            stored = st.session_state.get("gs_result")
            if not stored:
                st.info("Set the target and limits, then press **Run goal seek**.")
            elif stored[0] != gs_key:
                st.warning("Inputs or filters changed since the last run. Press **Run goal seek** again.")
            elif stored[1] is None:
                st.error("A margin target of 100% or more is impossible by definition.")
            else:
                res: an.GoalSeekResult = stored[1]
                st.markdown(f"**Actual:** profit {inr(K['profit'])}, margin {pct(K['margin'])}  ·  "
                            f"**Target:** {pct(target) if target_type == 'margin' else inr(target)}")
                if res.status == "already_met":
                    st.success(res.message)
                elif res.status == "achieved":
                    st.success("✅ **Achievable within the limits.** " + res.message)
                elif res.status == "unattainable":
                    st.error("⛔ **" + res.message + "**")
                else:
                    st.warning("⚠️ " + res.message)
                if res.levers is not None and res.status == "achieved":
                    lv = res.levers
                    plan = [("Discount cap", "none" if lv.discount_cap is None else f"max {lv.discount_cap:.1f}%")]
                    plan += [(an.LEVER_INFO[c][0], f"{getattr(lv, c):.1%}") for c in an.FastModel.CONT if lim.get(c, 0) > 0]
                    ui.group("Suggested combination")
                    st.dataframe(pd.DataFrame(plan, columns=["Lever", "Level"]), hide_index=True)
                    st.markdown(f"Estimated result: profit **{inr(res.profit)}**, margin **{pct(res.margin)}** (hypothetical).")
                    st.session_state["gs_apply"] = lv
                    st.button("➡️ Load this combination into the What-if tab", on_click=apply_goal_result,
                              help="Values are rounded up to the slider steps.")
                if res.best_possible_profit is not None:
                    bl = res.best_levers
                    st.markdown(f"**Best possible within these limits:** profit {inr(res.best_possible_profit)}, "
                                f"margin {pct(res.best_possible_margin)}"
                                + (f" (discount cap {'none' if bl.discount_cap is None else f'{bl.discount_cap:.1f}%'})" if bl else ""))
                if res.single_lever is not None and len(res.single_lever):
                    ui.group("Could one lever do it alone?")
                    st.dataframe(res.single_lever, hide_index=True)
                st.caption(f"Method: {res.method} For a fixed cap, profit depends linearly on each other lever, so the "
                           "best value always lies at a corner of the limits; checking all corners proves whether the "
                           "target is reachable. 'Not found' would mean the search was incomplete, not that the target is impossible.")

# --------------------------------------------------------------------------- #
# 7. Action priorities
# --------------------------------------------------------------------------- #
with tabs[6]:
    ui.section("Which interventions should management prioritise?", "Candidate actions are generated from the "
               "current data. Each is evaluated on its own against the actual results (estimates). Edit the level, ease "
               "and confidence to reflect management judgement.")
    vol = st.session_state.get("lv_vol", 1.0)
    cands = [("Cap all discounts", "discount_cap", default_cap, "max discount %", None, None)]
    if "Campaign" in dims:
        gc = an.group_summary(fdf, "Campaign").sort_values("margin")
        if len(gc) > 1:
            cands.append((f"Cap discounts in '{gc.iloc[0]['Campaign']}' only", "discount_cap", default_cap,
                          "max discount %", "Campaign", (gc.iloc[0]["Campaign"],)))
    if "Category" in dims and fdf["Returned"].any():
        gr = an.group_summary(fdf, "Category").sort_values("return_rate", ascending=False)
        cands.append((f"Reduce returns in '{gr.iloc[0]['Category']}'", "return_reduction", 25.0, "% returns avoided",
                      "Category", (gr.iloc[0]["Category"],)))
    cands.append(("Reduce returns everywhere", "return_reduction", 15.0, "% returns avoided", None, None))
    if "late_w" in fdf.columns:
        cands.append(("Improve on-time delivery", "late_fix", 30.0, "% late orders fixed", None, None))
    cands += [("Recover returned stock", "recovery", 30.0, "% cost recovered", None, None),
              ("Negotiate delivery rates", "delivery_cost_reduction", 10.0, "% cost cut", None, None),
              ("Negotiate supplier costs", "product_cost_reduction", 3.0, "% cost cut", None, None)]

    ui.group("1 · Adjust assumptions")
    ed_key = f"prio_editor_{len(cands)}"
    base_tbl = pd.DataFrame({"Intervention": [c[0] for c in cands], "Level": [c[2] for c in cands],
                             "Unit": [c[3] for c in cands], "Ease (1-5)": 3, "Confidence (1-5)": 3})
    edited = st.data_editor(base_tbl, hide_index=True, key=ed_key, disabled=["Intervention", "Unit"],
                            column_config={
                                "Level": st.column_config.NumberColumn(min_value=0.0, max_value=100.0, step=0.5),
                                "Ease (1-5)": st.column_config.NumberColumn(min_value=1, max_value=5, step=1),
                                "Confidence (1-5)": st.column_config.NumberColumn(min_value=1, max_value=5, step=1)})
    rows = []
    for (label, lever, _, unit, sdim, sval), (_, e) in zip(cands, edited.iterrows()):
        lvl = float(e["Level"]) if pd.notna(e["Level"]) else 0.0
        lvl = min(max(lvl, 0.0), 100.0)
        kw = dict(volume_loss_per_pp=vol)
        if lever == "discount_cap":
            kw.update(discount_cap=lvl, cap_scope=sval or (), cap_scope_dim=sdim)
        elif lever == "return_reduction":
            kw.update(return_reduction=lvl / 100, return_scope=sval or (), return_scope_dim=sdim)
        else:
            kw[lever] = lvl / 100
        s = an.kpis(an.apply_scenario(fdf, Levers(**kw)))
        ease = int(e["Ease (1-5)"]) if pd.notna(e["Ease (1-5)"]) else 3
        conf = int(e["Confidence (1-5)"]) if pd.notna(e["Confidence (1-5)"]) else 3
        rows.append({"Intervention": label, "Profit change (₹)": s["profit"] - K["profit"],
                     "Margin change (pp)": (s["margin"] - K["margin"]) * 100, "Orders change": s["orders"] - K["orders"],
                     "Ease": ease, "Confidence": conf})
    pr = pd.DataFrame(rows)
    pos = pr["Profit change (₹)"].clip(lower=0)
    pr["Priority score"] = (pos / pos.max() * 100 if pos.max() > 0 else 0) * (pr["Ease"] * pr["Confidence"]) / 25
    pr = pr.sort_values("Priority score", ascending=False)
    ui.group("2 · Ranked interventions")
    st.dataframe(pr.round({"Profit change (₹)": 0, "Orders change": 0}), hide_index=True, column_config={
        "Profit change (₹)": st.column_config.NumberColumn(format="localized"),
        "Margin change (pp)": st.column_config.NumberColumn(format="%+.2f"),
        "Orders change": st.column_config.NumberColumn(format="%+.0f"),
        "Priority score": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%.0f")})
    _pc = pr.sort_values("Priority score")
    fig = px.bar(_pc, x="Profit change (₹)", y="Intervention", orientation="h", color="Priority score",
                 color_continuous_scale=ui.BLUES, hover_data={"Ease": True, "Confidence": True,
                                                              "Margin change (pp)": ":+.2f"},
                 text=[inr(v) for v in _pc["Profit change (₹)"]],
                 title="Estimated profit impact of each intervention on its own (colour = priority score)")
    fig.update_traces(textposition="outside", textfont=dict(size=11, color="#3A4760"), cliponaxis=False)
    fig.update_yaxes(title_text="")
    fig.update_xaxes(tickprefix="₹", showgrid=True, gridcolor=ui.GRID)
    chart(fig, 120 + 42 * len(_pc))
    st.caption("Priority score = (profit impact relative to the best option) × ease × confidence ÷ 25. Effects are "
               "evaluated one at a time and are **not additive**: combine them in the What-if tab to see the joint "
               "effect with overlaps removed.")

# --------------------------------------------------------------------------- #
# 8. Definitions & data quality
# --------------------------------------------------------------------------- #
with tabs[7]:
    ui.section("Financial definitions", "How every figure in this app is calculated.")
    st.markdown("""
| Measure | Calculation |
|---|---|
| Gross sales | List price × units (`Gross_Sales_INR`) |
| Discounts | Gross sales − Net sales |
| Net sales | `Net_Sales_INR` – after discounts, before returns |
| Returned sales | Net sales of orders marked *Returned* (revenue refunded) |
| **Net revenue kept** | Net sales − Returned sales |
| Product cost (COGS) | `Unit_Cost_INR` × `Units` for **all** orders, including returned ones (returned stock is treated as written off, consistent with the source profit field) |
| Delivery cost | `Delivery_Cost_INR` (all orders) |
| Return handling cost | `Return_Handling_Cost_INR` (returned orders) |
| **Contribution profit** | Net revenue kept − Product cost − Delivery cost − Return handling cost |
| **Contribution margin** | Contribution profit ÷ **Net revenue kept** (denominator). "Margin on net sales" uses Net sales instead. |
| Return rate | Returned orders ÷ orders (by value: returned sales ÷ net sales) |
| Average discount | Total discounts ÷ total gross sales |
| On-time delivery | Orders with actual hours ≤ promised hours ÷ orders with known delivery times |
| Average rating | Mean of ratings given (unrated orders excluded, not imputed) |

Each cost is counted once; returned orders contribute no revenue but keep their product, delivery and handling costs.
Overheads (marketing, salaries, rent) are not in the data, so this is a *contribution* view, not net profit.
""")
    ui.section("Reconciliation (current selection)", "The profit bridge must add up exactly.")
    rec = pd.DataFrame([
        ("Gross sales", K["gross"]), ("− Discounts", -K["discount_amt"]), ("= Net sales", K["net_sales"]),
        ("− Returned sales", -K["returned_sales"]), ("= Net revenue kept", K["net_revenue"]),
        ("− Product cost", -K["cogs"]), ("− Delivery cost", -K["delivery"]),
        ("− Return handling", -K["return_handling"]), ("= Contribution profit", K["profit"])],
        columns=["Line", "₹"])
    st.dataframe(rec, hide_index=True, column_config={"₹": st.column_config.NumberColumn(format="localized")})
    chk = K["gross"] - K["discount_amt"] - K["returned_sales"] - K["cogs"] - K["delivery"] - K["return_handling"]
    st.write(f"Check: lines add up to {inr(chk)} vs reported profit {inr(K['profit'])} "
             f"→ difference {abs(chk - K['profit']):,.4f} ₹ {'✅' if abs(chk - K['profit']) < 0.01 else '❌'}")
    if report.profit_reconciled_share is not None:
        share = report.profit_reconciled_share
        (st.success if share > 0.99 else st.warning)(
            f"The file's own `Contribution_Profit_INR` matches the definition above for {share:.2%} of orders "
            f"(largest difference ₹{report.profit_max_abs_diff:,.2f}). The app always uses its own recalculated figure.")

    ui.section("Data quality", "What was checked and cleaned in the uploaded file (in memory only).")
    c = st.columns(3)
    c[0].metric("Rows in file", f"{report.rows_in:,}")
    c[1].metric("Valid rows used", f"{report.rows_out:,}")
    c[2].metric("Rows excluded", f"{report.rows_in - report.rows_out:,}")
    log = report.as_frame()
    if log.empty:
        st.success("No data-quality issues detected.")
    else:
        st.dataframe(log, hide_index=True)
    if report.missing_optional:
        st.caption("Optional columns not found (related features are hidden): " + ", ".join(report.missing_optional))
    st.caption("The uploaded file itself is never modified; cleaning happens on an in-memory copy for this session only.")

ui.footer()
