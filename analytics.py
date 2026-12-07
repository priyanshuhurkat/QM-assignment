"""Analytics engine for the Profitability Decision-Support app.

All functions are pure: they take a DataFrame (or bytes) and return results.
Nothing is cached globally, written to disk or sent anywhere, so uploaded data
stays inside the user's own Streamlit session.

Financial logic (per order)
---------------------------
Gross sales          = list price x units                (Gross_Sales_INR)
Discounts            = Gross sales - Net sales
Net sales (booked)   = Net_Sales_INR                     (after discounts, before returns)
Returned sales       = Net sales of orders flagged as returned (revenue reversed)
Net revenue (kept)   = Net sales - Returned sales
Product cost (COGS)  = Unit_Cost_INR x Units, for ALL orders, including returned ones
                       (the dataset treats returned stock as written off)
Delivery cost        = Delivery_Cost_INR
Return handling cost = Return_Handling_Cost_INR
Contribution profit  = Net revenue - COGS - Delivery cost - Return handling cost
Contribution margin  = Contribution profit / Net revenue (kept)

Each order is counted once and each cost appears in exactly one line, so the
waterfall Gross -> Profit adds up exactly.
"""
from __future__ import annotations

import io
import math
import re
from dataclasses import dataclass, field, replace
from itertools import product as iproduct

import numpy as np
import pandas as pd

# --------------------------------------------------------------------------- #
# Schema
# --------------------------------------------------------------------------- #
REQUIRED_COLUMNS = [
    "Units",
    "Gross_Sales_INR",
    "Net_Sales_INR",
    "Unit_Cost_INR",
    "Delivery_Cost_INR",
    "Return_Handling_Cost_INR",
    "Returned",
]
OPTIONAL_COLUMNS = [
    "Order_ID",
    "Order_Date",
    "Order_Hour",
    "City",
    "Category",
    "Product",
    "Sales_Channel",
    "Campaign",
    "List_Price_INR",
    "Discount_Pct",
    "Delivery_Distance_km",
    "Promised_Delivery_Hours",
    "Actual_Delivery_Hours",
    "Return_Reason",
    "Customer_Rating",
    "Contribution_Profit_INR",
]
DIMENSIONS = ["Category", "Product", "Campaign", "Sales_Channel", "City"]
DIM_LABELS = {
    "Category": "Category",
    "Product": "Product",
    "Campaign": "Campaign",
    "Sales_Channel": "Sales channel",
    "City": "City",
    "Discount_Band": "Discount band",
    "Delivery_Status": "Delivery status",
    "Return_Reason": "Return reason",
}

# Historic/alternative spellings of the same city. Applied only when present and
# always reported in the data-quality log. Extend if your data needs it.
CITY_ALIASES = {
    "bangalore": "Bengaluru",
    "bombay": "Mumbai",
    "calcutta": "Kolkata",
    "madras": "Chennai",
    "gurgaon": "Gurugram",
    "poona": "Pune",
}

TRUE_TOKENS = {"yes", "y", "true", "t", "1", "returned", "return"}
FALSE_TOKENS = {"no", "n", "false", "f", "0", "not returned", ""}

MAX_ROWS = 2_000_000
DISCOUNT_BANDS = [0, 10, 20, 30, 40, 50, 100]


class DataValidationError(Exception):
    """Raised when an uploaded file cannot be used; message is user-facing."""


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(name).strip().lower()).strip("_")


_CANONICAL = {_norm(c): c for c in REQUIRED_COLUMNS + OPTIONAL_COLUMNS}


# --------------------------------------------------------------------------- #
# Loading & cleaning
# --------------------------------------------------------------------------- #
@dataclass
class CleaningReport:
    rows_in: int = 0
    rows_out: int = 0
    log: list = field(default_factory=list)  # (issue, rows affected, action)
    missing_optional: list = field(default_factory=list)
    profit_reconciled_share: float | None = None
    profit_max_abs_diff: float | None = None

    def add(self, issue: str, rows: int, action: str) -> None:
        if rows:
            self.log.append((issue, int(rows), action))

    def as_frame(self) -> pd.DataFrame:
        return pd.DataFrame(self.log, columns=["Issue found", "Rows affected", "Action taken"])


def read_csv_bytes(data: bytes) -> pd.DataFrame:
    if not data or not data.strip():
        raise DataValidationError("The uploaded file is empty.")
    last_err = None
    for enc in ("utf-8-sig", "latin-1"):
        try:
            return pd.read_csv(io.BytesIO(data), encoding=enc, low_memory=False)
        except UnicodeDecodeError as e:  # try next encoding
            last_err = e
        except pd.errors.EmptyDataError:
            raise DataValidationError("The uploaded file contains no columns or rows.")
        except pd.errors.ParserError:
            raise DataValidationError(
                "The file could not be parsed as a CSV (inconsistent columns or delimiter). "
                "Please upload a comma-separated file with one header row."
            )
    raise DataValidationError(f"The file encoding could not be read ({type(last_err).__name__}).")


def _parse_bool(s: pd.Series) -> pd.Series:
    t = s.astype("string").str.strip().str.lower().fillna("")
    out = pd.Series(pd.NA, index=s.index, dtype="boolean")
    out[t.isin(TRUE_TOKENS)] = True
    out[t.isin(FALSE_TOKENS)] = False
    return out


def _clean_text(s: pd.Series) -> pd.Series:
    t = s.astype("string").str.strip().str.replace(r"\s+", " ", regex=True)
    t = t.mask(t.isna() | (t == "") | t.str.lower().isin(["nan", "none", "null", "na", "n/a"]))
    # unify values that differ only by letter case: keep the most frequent spelling
    key = t.str.lower()
    if t.notna().any():
        best = t.groupby(key).agg(lambda x: x.value_counts().index[0])
        t = key.map(best).astype("string")
    return t


def load_and_clean(data: bytes) -> tuple[pd.DataFrame, CleaningReport]:
    """Read uploaded CSV bytes, validate the schema, clean and add derived fields."""
    raw = read_csv_bytes(data)
    rep = CleaningReport(rows_in=len(raw))
    if raw.empty:
        raise DataValidationError("The file has a header but no data rows.")
    if len(raw) > MAX_ROWS:
        raise DataValidationError(f"The file has {len(raw):,} rows; the limit is {MAX_ROWS:,}.")

    # map column names case/space-insensitively to the canonical schema
    rename, seen = {}, set()
    for col in raw.columns:
        canon = _CANONICAL.get(_norm(col))
        if canon and canon not in seen:
            rename[col] = canon
            seen.add(canon)
    df = raw.rename(columns=rename)[list(rename.values())].copy()

    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise DataValidationError(
            "Required column(s) missing: " + ", ".join(missing) + ". "
            "Required columns are: " + ", ".join(REQUIRED_COLUMNS) + "."
        )
    rep.missing_optional = [c for c in OPTIONAL_COLUMNS if c not in df.columns]

    # exact duplicate rows
    dup = df.duplicated()
    rep.add("Exact duplicate rows", dup.sum(), "Removed (kept first occurrence)")
    df = df[~dup]
    if "Order_ID" in df.columns:
        rep.add("Order IDs appearing more than once (rows differ)", df["Order_ID"].duplicated(keep=False).sum(),
                "Kept; each row treated as a separate order line")

    # numeric required fields
    num_req = [c for c in REQUIRED_COLUMNS if c != "Returned"]
    for c in num_req:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    bad_num = df[num_req].isna().any(axis=1)
    rep.add("Missing or non-numeric values in required financial columns", bad_num.sum(), "Rows excluded")
    df = df[~bad_num]

    neg = (df[num_req] < 0).any(axis=1) | (df["Units"] <= 0) | (df["Gross_Sales_INR"] <= 0)
    rep.add("Negative amounts, zero units or zero gross sales", neg.sum(), "Rows excluded")
    df = df[~neg]

    over = df["Net_Sales_INR"] > df["Gross_Sales_INR"] * 1.001 + 1
    rep.add("Net sales larger than gross sales", over.sum(), "Rows excluded")
    df = df[~over]

    ret = _parse_bool(df["Returned"])
    rep.add("Unrecognised 'Returned' value (expected Yes/No)", ret.isna().sum(), "Rows excluded")
    df = df[ret.notna()].copy()
    df["Returned"] = ret[ret.notna()].astype(bool)

    if df.empty:
        raise DataValidationError("No valid rows remain after validation. Check the data-quality log columns.")

    # text dimensions
    for c in [d for d in DIMENSIONS if d in df.columns]:
        before = df[c].astype("string").str.strip()
        df[c] = _clean_text(df[c])
        rep.add(f"{c}: spelling differs only by case/spaces", ((before != df[c]) & before.notna() & df[c].notna()).sum(),
                "Standardised to most common spelling")
        miss = df[c].isna().sum()
        df[c] = df[c].fillna("Unknown")
        rep.add(f"{c}: missing value", miss, "Labelled 'Unknown'")
    if "City" in df.columns:
        low = df["City"].str.lower()
        hit = low.isin(CITY_ALIASES.keys())
        if hit.any():
            names = ", ".join(sorted(df.loc[hit, "City"].unique()))
            rep.add(f"City alias spellings ({names})", hit.sum(), "Merged into the current official city name")
            df.loc[hit, "City"] = low[hit].map(CITY_ALIASES)

    # dates
    if "Order_Date" in df.columns:
        d = pd.to_datetime(df["Order_Date"], errors="coerce", format="ISO8601")
        if d.isna().mean() > 0.5:
            d = pd.to_datetime(df["Order_Date"], errors="coerce", format="mixed", dayfirst=True)
        rep.add("Unreadable order date", d.isna().sum(), "Kept in totals; excluded from date filter and trend")
        df["Order_Date"] = d.dt.normalize()

    # optional numerics
    for c in ["Order_Hour", "List_Price_INR", "Discount_Pct", "Delivery_Distance_km",
              "Promised_Delivery_Hours", "Actual_Delivery_Hours", "Customer_Rating", "Contribution_Profit_INR"]:
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")
    for c in ["Promised_Delivery_Hours", "Actual_Delivery_Hours"]:
        if c in df.columns:
            bad = df[c] < 0
            rep.add(f"{c}: negative value", bad.sum(), "Set to missing")
            df.loc[bad, c] = np.nan
    if "Customer_Rating" in df.columns:
        bad = (df["Customer_Rating"] < 1) | (df["Customer_Rating"] > 5)
        rep.add("Customer rating outside 1-5", bad.sum(), "Set to missing")
        df.loc[bad, "Customer_Rating"] = np.nan
        rep.add("Customer rating not given", df["Customer_Rating"].isna().sum(),
                "Left blank (not imputed); averages use rated orders only")

    # Effective discount from the amounts (the stated % is rounded)
    eff = (1 - df["Net_Sales_INR"] / df["Gross_Sales_INR"]) * 100
    if "Discount_Pct" in df.columns:
        gap = (df["Discount_Pct"] - eff).abs() > 0.5
        rep.add("Stated discount % differs from amounts by >0.5 pp", gap.sum(),
                "Effective discount from Gross/Net amounts used")
    df["Discount_Pct"] = eff.clip(lower=0).round(4)

    # return reason consistency
    if "Return_Reason" in df.columns:
        rr = _clean_text(df["Return_Reason"])
        stray = (~df["Returned"]) & rr.notna()
        rep.add("Return reason on a non-returned order", stray.sum(), "Reason ignored")
        rr = rr.mask(~df["Returned"])
        nr = df["Returned"] & rr.isna()
        rep.add("Returned order without a reason", nr.sum(), "Labelled 'Not recorded'")
        rr = rr.mask(nr, "Not recorded")
        df["Return_Reason"] = rr

    df = add_derived(df)

    if "Contribution_Profit_INR" in df.columns:
        sup = df["Contribution_Profit_INR"]
        ok = sup.notna()
        diff = (df["profit"] - sup).abs()
        tol = np.maximum(1.0, 0.001 * sup.abs())
        rep.profit_reconciled_share = float((diff[ok] <= tol[ok]).mean()) if ok.any() else None
        rep.profit_max_abs_diff = float(diff[ok].max()) if ok.any() else None

    rep.rows_out = len(df)
    return df.reset_index(drop=True), rep


def add_derived(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    ret = df["Returned"].astype(bool)
    df["gross"] = df["Gross_Sales_INR"].astype(float)
    df["net_sales"] = df["Net_Sales_INR"].astype(float)
    df["discount_amt"] = df["gross"] - df["net_sales"]
    df["returned_sales"] = np.where(ret, df["net_sales"], 0.0)
    df["net_revenue"] = df["net_sales"] - df["returned_sales"]
    df["cogs"] = df["Unit_Cost_INR"].astype(float) * df["Units"].astype(float)
    df["delivery"] = df["Delivery_Cost_INR"].astype(float)
    df["return_handling"] = df["Return_Handling_Cost_INR"].astype(float)
    df["recovery"] = 0.0
    df["profit"] = df["net_revenue"] - df["cogs"] - df["delivery"] - df["return_handling"]
    df["w"] = 1.0
    df["ret_w"] = ret.astype(float)
    if {"Promised_Delivery_Hours", "Actual_Delivery_Hours"} <= set(df.columns):
        df["delay_hours"] = df["Actual_Delivery_Hours"] - df["Promised_Delivery_Hours"]
        late = df["delay_hours"] > 0
        df["late_w"] = np.where(df["delay_hours"].isna(), np.nan, late.astype(float))
        df["Delivery_Status"] = np.select(
            [df["delay_hours"].isna(), df["delay_hours"] <= 0, df["delay_hours"] <= 6, df["delay_hours"] <= 12],
            ["Unknown", "On time", "Late 0-6 h", "Late 6-12 h"], "Late >12 h")
    df["Discount_Band"] = pd.cut(df["Discount_Pct"], DISCOUNT_BANDS, include_lowest=True, right=True,
                                 labels=[f"{a}-{b}%" if b < 100 else f">{a}%"
                                         for a, b in zip(DISCOUNT_BANDS[:-1], DISCOUNT_BANDS[1:])]).astype(str)
    return df


def available_dimensions(df: pd.DataFrame) -> list[str]:
    return [d for d in DIMENSIONS if d in df.columns]


# --------------------------------------------------------------------------- #
# KPIs and group summaries (work for both actual and scenario frames)
# --------------------------------------------------------------------------- #
FIN_COLS = ["gross", "discount_amt", "net_sales", "returned_sales", "net_revenue", "cogs", "recovery",
            "delivery", "return_handling", "profit"]


def _safe_div(a, b):
    return float(a) / float(b) if b not in (0, 0.0) and not pd.isna(b) else float("nan")


def kpis(df: pd.DataFrame) -> dict:
    s = df[FIN_COLS].sum()
    orders = df["w"].sum()
    k = {c: float(s[c]) for c in FIN_COLS}
    k.update(
        orders=float(orders),
        units=float((df["Units"] * df["w"]).sum()),
        margin=_safe_div(s["profit"], s["net_revenue"]),
        margin_on_net_sales=_safe_div(s["profit"], s["net_sales"]),
        avg_discount_pct=_safe_div(s["discount_amt"], s["gross"]) * 100,
        return_rate=_safe_div(df["ret_w"].sum(), orders),
        return_rate_value=_safe_div(s["returned_sales"], s["net_sales"]),
        profit_per_order=_safe_div(s["profit"], orders),
        loss_order_share=_safe_div((df["w"] * (df["profit"] < 0)).sum(), orders),
    )
    if "late_w" in df.columns:
        known = df["late_w"].notna()
        k["on_time_rate"] = 1 - _safe_div((df.loc[known, "late_w"] * df.loc[known, "w"]).sum(), df.loc[known, "w"].sum())
        k["avg_delay_hours"] = float(df["delay_hours"].mean())
    if "Customer_Rating" in df.columns:
        k["avg_rating"] = float(df["Customer_Rating"].mean()) if df["Customer_Rating"].notna().any() else float("nan")
        k["rating_coverage"] = float(df["Customer_Rating"].notna().mean())
    return k


def group_summary(df: pd.DataFrame, by) -> pd.DataFrame:
    by = [by] if isinstance(by, str) else list(by)
    g = df.groupby(by, observed=True, dropna=False)
    out = g[FIN_COLS].sum()
    out["orders"] = g["w"].sum()
    out["returned_orders"] = g["ret_w"].sum()
    out["loss_orders"] = (df["w"] * (df["profit"] < 0)).groupby([df[b] for b in by]).sum()
    if "late_w" in df.columns:
        out["late_orders"] = g["late_w"].sum()
        out["known_delivery"] = g["late_w"].count()
    if "Customer_Rating" in df.columns:
        out["avg_rating"] = g["Customer_Rating"].mean()
    out["margin"] = out["profit"] / out["net_revenue"].replace(0, np.nan)
    out["return_rate"] = out["returned_orders"] / out["orders"]
    out["avg_discount_pct"] = out["discount_amt"] / out["gross"] * 100
    out["loss_order_share"] = out["loss_orders"] / out["orders"]
    out["profit_share"] = out["profit"] / df["profit"].sum() if df["profit"].sum() else np.nan
    out["net_sales_share"] = out["net_sales"] / df["net_sales"].sum()
    if "late_w" in df.columns:
        out["on_time_rate"] = 1 - out["late_orders"] / out["known_delivery"].replace(0, np.nan)
    return out.reset_index()


def per_100_gross(df: pd.DataFrame, by: str) -> pd.DataFrame:
    """Where each Rs 100 of gross sales goes, by segment (reveals the driver mix)."""
    g = group_summary(df, by)
    cols = {"discount_amt": "Discounts", "returned_sales": "Returned sales", "cogs": "Product cost",
            "delivery": "Delivery cost", "return_handling": "Return handling", "profit": "Contribution profit"}
    out = pd.DataFrame({by: g[by]})
    for c, lab in cols.items():
        out[lab] = g[c] / g["gross"] * 100
    return out


# --------------------------------------------------------------------------- #
# Management insights (all generated from the data)
# --------------------------------------------------------------------------- #
def _fmt_inr(x: float) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "n/a"
    a = abs(x)
    sign = "-" if x < 0 else ""
    if a >= 1e7:
        return f"{sign}₹{a / 1e7:,.2f} Cr"
    if a >= 1e5:
        return f"{sign}₹{a / 1e5:,.2f} L"
    return f"{sign}₹{a:,.0f}"


def generate_insights(df: pd.DataFrame, min_share: float = 0.02) -> list[dict]:
    """Return a ranked list of findings: {title, text, tone} with tone in bad/good/info."""
    k = kpis(df)
    ins = []
    if k["orders"] == 0:
        return ins
    gross = k["gross"]

    # 1. Where the money goes
    leak = {
        "discounts": k["discount_amt"],
        "returned sales (refunded revenue)": k["returned_sales"],
        "product cost written off on returned items": float(df.loc[df["Returned"], "cogs"].sum()),
        "delivery cost": k["delivery"],
        "return handling cost": k["return_handling"],
    }
    top = sorted(leak.items(), key=lambda x: -x[1])
    ins.append(dict(
        tone="bad" if k["margin"] < 0.15 else "info",
        title="Where sales value is lost",
        text=(f"Of {_fmt_inr(gross)} gross sales, only {_fmt_inr(k['profit'])} "
              f"({k['profit'] / gross:.1%}) is left as contribution profit, a margin of {k['margin']:.1%} on "
              f"kept revenue. The biggest leakages after normal product cost are {top[0][0]} "
              f"({_fmt_inr(top[0][1])}, {top[0][1] / gross:.1%} of gross) and {top[1][0]} "
              f"({_fmt_inr(top[1][1])}). {k['loss_order_share']:.1%} of orders lose money."),
    ))

    # 2. Discount depth
    b = group_summary(df, "Discount_Band")
    b = b[b["orders"] >= max(30, min_share * k["orders"])]
    if len(b) >= 2:
        lo, hi = b.iloc[0], b.iloc[-1]
        worst = b.sort_values("margin").iloc[0]
        ins.append(dict(
            tone="bad" if worst["margin"] < k["margin"] - 0.05 else "info",
            title="Discount depth and profitability",
            text=(f"Orders discounted {lo['Discount_Band']} earn a {lo['margin']:.1%} margin, while orders "
                  f"discounted {hi['Discount_Band']} earn {hi['margin']:.1%} (return rate {lo['return_rate']:.1%} "
                  f"vs {hi['return_rate']:.1%}). The weakest band is {worst['Discount_Band']} "
                  f"({worst['margin']:.1%} margin, {worst['loss_order_share']:.0%} of its orders loss-making). "
                  "Deep discounts are associated with lower margins and more returns; this is an association, "
                  "not proof that the discount caused the returns."),
        ))

    # 3. Each dimension: worst vs best segment
    for dim in available_dimensions(df):
        g = group_summary(df, dim)
        g = g[g["orders"] >= max(30, min_share * k["orders"])]
        if len(g) < 2:
            continue
        g = g.sort_values("margin")
        w, bst = g.iloc[0], g.iloc[-1]
        spread = bst["margin"] - w["margin"]
        if spread < 0.03:
            ins.append(dict(tone="info", title=f"{DIM_LABELS[dim]}: little difference",
                            text=(f"Margins across {DIM_LABELS[dim].lower()} values range only from {w['margin']:.1%} "
                                  f"to {bst['margin']:.1%}; {DIM_LABELS[dim].lower()} is not a major profit driver.")))
            continue
        losers = g[g["profit"] < 0]
        extra = ""
        if len(losers):
            extra = (f" Loss-making: {', '.join(losers[dim].astype(str))} "
                     f"(combined {_fmt_inr(losers['profit'].sum())}).")
        ins.append(dict(
            tone="bad" if (w["margin"] < 0.05 or len(losers)) else "info",
            title=f"{DIM_LABELS[dim]}: widest gap {w[dim]} vs {bst[dim]}",
            text=(f"{w[dim]} has the lowest margin ({w['margin']:.1%}; avg discount {w['avg_discount_pct']:.1f}%, "
                  f"return rate {w['return_rate']:.1%}, product cost {w['cogs'] / w['net_sales']:.0%} of net sales) "
                  f"against {bst[dim]} at {bst['margin']:.1%} (discount {bst['avg_discount_pct']:.1f}%, return rate "
                  f"{bst['return_rate']:.1%}, product cost {bst['cogs'] / bst['net_sales']:.0%} of net sales). "
                  f"{w[dim]} provides {w['net_sales_share']:.1%} of net sales but {w['profit_share']:.1%} of profit."
                  + extra),
            spread=spread,
        ))

    # 4. Worst two-way hotspots
    hs = hotspots(df, top_n=3)
    if len(hs):
        parts = [f"{r['Segment']} ({_fmt_inr(r['Profit'])}, margin {r['Margin']:.1%}, main issue: {r['Likely driver']})"
                 for _, r in hs.iterrows()]
        ins.append(dict(tone="bad", title="Biggest loss-making segment combinations",
                        text="; ".join(parts) + "."))

    # 5. Returns
    if "Return_Reason" in df.columns and df["Returned"].any():
        r = df[df["Returned"]].groupby("Return_Reason").agg(n=("w", "size"), loss=("profit", "sum")).sort_values("n", ascending=False)
        ret_cost = float(df.loc[df["Returned"], "profit"].sum())
        n_ret = r["n"].sum()
        top_reasons = ", ".join(f"{i} ({v / n_ret:.0%})" for i, v in r["n"].head(3).items())
        ins.append(dict(
            tone="bad" if k["return_rate"] > 0.08 else "info",
            title="Cost of returns",
            text=(f"{k['return_rate']:.1%} of orders are returned. Returned orders produce a combined contribution of "
                  f"{_fmt_inr(ret_cost)} because the revenue is refunded while product, delivery and handling costs "
                  f"remain. Top reasons: {top_reasons}."),
        ))

    # 6. Delivery and satisfaction
    if "late_w" in df.columns and df["late_w"].notna().any():
        known = df[df["late_w"].notna()]
        late, ontime = known[known["late_w"] == 1], known[known["late_w"] == 0]
        txt = f"{k['on_time_rate']:.1%} of orders arrive within the promised time."
        if "Customer_Rating" in df.columns and len(late) and len(ontime):
            txt += (f" Average rating is {ontime['Customer_Rating'].mean():.2f} for on-time orders vs "
                    f"{late['Customer_Rating'].mean():.2f} for late ones")
            txt += (f", and return rates are {ontime['Returned'].mean():.1%} vs {late['Returned'].mean():.1%}."
                    if len(late) else ".")
        ins.append(dict(tone="bad" if k["on_time_rate"] < 0.8 else "info",
                        title="Delivery performance and customer satisfaction", text=txt))

    # 7. Trend
    if "Order_Date" in df.columns and df["Order_Date"].notna().sum() > 0:
        wk = df.dropna(subset=["Order_Date"]).set_index("Order_Date").resample("W")[["net_revenue", "profit"]].sum()
        wk = wk[wk["net_revenue"] > 0]
        if len(wk) >= 3:
            m = wk["profit"] / wk["net_revenue"]
            ins.append(dict(tone="info", title="Weekly margin range",
                            text=(f"Weekly contribution margin ranged from {m.min():.1%} (week of "
                                  f"{m.idxmin():%d %b %Y}) to {m.max():.1%} (week of {m.idxmax():%d %b %Y}).")))
    return ins


def driver_label(row: pd.Series, base: dict) -> str:
    """Describe the most abnormal driver of a segment relative to the overall average."""
    cands = {
        "deep discounts": row["avg_discount_pct"] / max(base["avg_discount_pct"], 1e-9) - 1,
        "high returns": row["return_rate"] / max(base["return_rate"], 1e-9) - 1,
    }
    if "on_time_rate" in row and not pd.isna(row.get("on_time_rate")) and base.get("on_time_rate"):
        cands["late deliveries"] = (1 - row["on_time_rate"]) / max(1 - base["on_time_rate"], 1e-9) - 1
    cost_ratio = row["cogs"] / row["net_sales"] if row["net_sales"] else np.nan
    base_ratio = base["cogs"] / base["net_sales"] if base["net_sales"] else np.nan
    cands["high product cost vs price"] = cost_ratio / base_ratio - 1 if base_ratio else 0
    hits = [k for k, v in sorted(cands.items(), key=lambda x: -x[1]) if v > 0.15]
    return " + ".join(hits) if hits else "no single standout driver"


def hotspots(df: pd.DataFrame, top_n: int = 10, min_orders: int = 30) -> pd.DataFrame:
    """Two-dimension segment combinations with the largest losses (or lowest profit)."""
    dims = available_dimensions(df)
    base = kpis(df)
    rows = []
    for i, a in enumerate(dims):
        for bdim in dims[i + 1:]:
            if {a, bdim} == {"Category", "Product"}:
                continue  # product already implies category
            g = group_summary(df, [a, bdim])
            g = g[g["orders"] >= min_orders]
            for _, r in g.iterrows():
                rows.append({
                    "Segment": f"{DIM_LABELS[a]}={r[a]} & {DIM_LABELS[bdim]}={r[bdim]}",
                    "Orders": int(r["orders"]), "Net sales": r["net_sales"], "Profit": r["profit"],
                    "Margin": r["margin"], "Avg discount %": r["avg_discount_pct"],
                    "Return rate": r["return_rate"], "Likely driver": driver_label(r, base),
                })
    if not rows:
        return pd.DataFrame(columns=["Segment", "Orders", "Net sales", "Profit", "Margin", "Avg discount %",
                                     "Return rate", "Likely driver"])
    out = pd.DataFrame(rows).sort_values("Profit")
    return out[out["Profit"] < 0].head(top_n).reset_index(drop=True)


# --------------------------------------------------------------------------- #
# What-if scenario model
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Levers:
    """Decision variables (interventions) and assumptions for a scenario.

    All fractions are 0-1. ``discount_cap`` is a maximum discount % (None = no cap).
    """
    discount_cap: float | None = None
    cap_scope: tuple = ()               # values of cap_scope_dim the cap applies to (empty = all)
    cap_scope_dim: str | None = None
    volume_loss_per_pp: float = 0.0     # ASSUMPTION: % of affected orders lost per pp of discount removed
    return_reduction: float = 0.0       # share of returns avoided (in scope)
    return_scope: tuple = ()
    return_scope_dim: str | None = None
    late_fix: float = 0.0               # share of late deliveries made on time
    recovery: float = 0.0               # share of product cost recovered from returned stock
    delivery_cost_reduction: float = 0.0
    product_cost_reduction: float = 0.0

    def is_baseline(self) -> bool:
        return (self.discount_cap is None and self.return_reduction == 0 and self.late_fix == 0
                and self.recovery == 0 and self.delivery_cost_reduction == 0 and self.product_cost_reduction == 0)


LEVER_INFO = {
    "discount_cap": ("Cap maximum discount", "Limits the deepest discounts (optionally only in selected campaigns)."),
    "return_reduction": ("Reduce returns", "Avoid a share of returns (e.g. better size guides, product photos, quality checks)."),
    "late_fix": ("Fix late deliveries", "Make a share of late deliveries on time; removes the same share of returns whose stated reason is late delivery."),
    "recovery": ("Recover returned stock", "Resell/refurbish returned items to recover a share of their product cost."),
    "delivery_cost_reduction": ("Cut delivery cost", "Lower cost per delivery (route density, carrier renegotiation)."),
    "product_cost_reduction": ("Cut product cost", "Lower unit purchase cost (supplier negotiation)."),
}


def _scope_mask(df: pd.DataFrame, dim: str | None, values: tuple) -> np.ndarray:
    if not dim or dim not in df.columns or not values:
        return np.ones(len(df), dtype=bool)
    return df[dim].isin(values).to_numpy()


def _late_reason_mask(df: pd.DataFrame) -> np.ndarray:
    if "Return_Reason" not in df.columns:
        return np.zeros(len(df), dtype=bool)
    return (df["Return_Reason"].fillna("").str.lower().str.contains("late|delay")).to_numpy()


def apply_scenario(df: pd.DataFrame, lv: Levers) -> pd.DataFrame:
    """Return an order-level frame of *expected* scenario values (same columns as actual data).

    Expected-value model: each order keeps a probability of still being placed (w) and of
    still being returned (ret_w). All interventions are applied jointly to the same order,
    so interactions are captured and nothing is counted twice.
    """
    out = df.copy()
    d = df["Discount_Pct"].to_numpy(float)
    gross = df["gross"].to_numpy(float)
    net = df["net_sales"].to_numpy(float)
    ret = df["Returned"].to_numpy(bool).astype(float)

    # 1. discount cap -> higher price per order, possibly fewer orders (assumption)
    if lv.discount_cap is not None:
        scope = _scope_mask(df, lv.cap_scope_dim, lv.cap_scope)
        new_d = np.where(scope, np.minimum(d, lv.discount_cap), d)
    else:
        new_d = d
    removed_pp = d - new_d
    w = np.clip(1 - lv.volume_loss_per_pp / 100 * removed_pp, 0, 1)
    net_new = np.where(removed_pp > 0, gross * (1 - new_d / 100), net)

    # 2. returns: general reduction (in scope) and late-delivery-driven returns
    rscope = _scope_mask(df, lv.return_scope_dim, lv.return_scope)
    keep_ret = (1 - lv.return_reduction * rscope) * (1 - lv.late_fix * _late_reason_mask(df))
    p_ret = ret * keep_ret  # probability the order is still returned

    cogs = df["cogs"].to_numpy(float) * (1 - lv.product_cost_reduction)
    out["w"] = w
    out["gross"] = w * gross
    out["net_sales"] = w * net_new
    out["discount_amt"] = out["gross"] - out["net_sales"]
    out["returned_sales"] = w * net_new * p_ret
    out["net_revenue"] = out["net_sales"] - out["returned_sales"]
    out["cogs"] = w * cogs
    out["recovery"] = w * cogs * p_ret * lv.recovery
    out["delivery"] = w * df["delivery"].to_numpy(float) * (1 - lv.delivery_cost_reduction)
    out["return_handling"] = w * df["return_handling"].to_numpy(float) * keep_ret
    out["profit"] = (out["net_revenue"] - out["cogs"] + out["recovery"] - out["delivery"]
                     - out["return_handling"])
    out["ret_w"] = w * p_ret
    if "late_w" in df.columns:
        out["late_w"] = df["late_w"] * (1 - lv.late_fix)
    out["Discount_Pct"] = new_d
    return out


class FastModel:
    """Vectorised evaluator of total profit and net revenue for many lever combinations."""

    CONT = ["return_reduction", "late_fix", "recovery", "delivery_cost_reduction", "product_cost_reduction"]

    def __init__(self, df: pd.DataFrame, assumptions: Levers):
        self.a = assumptions
        self.d = df["Discount_Pct"].to_numpy(float)
        self.gross = df["gross"].to_numpy(float)
        self.net = df["net_sales"].to_numpy(float)
        self.ret = df["Returned"].to_numpy(bool).astype(float)
        self.cogs = df["cogs"].to_numpy(float)
        self.deliv = df["delivery"].to_numpy(float)
        self.rh = df["return_handling"].to_numpy(float)
        self.cap_scope = _scope_mask(df, assumptions.cap_scope_dim, assumptions.cap_scope)
        self.rscope = _scope_mask(df, assumptions.return_scope_dim, assumptions.return_scope).astype(float)
        self.late_reason = _late_reason_mask(df).astype(float)
        self.max_disc_in_scope = float(self.d[self.cap_scope].max()) if self.cap_scope.any() else 0.0
        self._cap_cache: dict = {}

    def _cap_arrays(self, cap):
        key = None if cap is None else round(float(cap), 6)
        if key not in self._cap_cache:
            if cap is None:
                w, net_new = np.ones_like(self.d), self.net
            else:
                new_d = np.where(self.cap_scope, np.minimum(self.d, cap), self.d)
                rem = self.d - new_d
                w = np.clip(1 - self.a.volume_loss_per_pp / 100 * rem, 0, 1)
                net_new = np.where(rem > 0, self.gross * (1 - new_d / 100), self.net)
            self._cap_cache[key] = (w, net_new)
            if len(self._cap_cache) > 400:
                self._cap_cache.pop(next(iter(self._cap_cache)))
        return self._cap_cache[key]

    def evaluate(self, cap, X: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """X: (n_combos, 5) continuous lever values in CONT order. Returns (profit, net_revenue)."""
        X = np.atleast_2d(np.asarray(X, float))
        w, net_new = self._cap_arrays(cap)
        rr, lf, rec, dr, pr = (X[:, i:i + 1] for i in range(5))
        keep_ret = (1 - rr * self.rscope) * (1 - lf * self.late_reason)          # (m, n)
        p_ret = self.ret * keep_ret
        wnet = w * net_new
        rev = (wnet * (1 - p_ret)).sum(axis=1)
        wc = (w * self.cogs) * (1 - pr)                                            # (m, n)
        cogs_net = (wc * (1 - p_ret * rec)).sum(axis=1)
        deliv = (w * self.deliv).sum() * (1 - dr[:, 0])
        rh = (w * self.rh * keep_ret).sum(axis=1)
        return rev - cogs_net - deliv - rh, rev


def levers_to_vector(lv: Levers) -> np.ndarray:
    return np.array([getattr(lv, c) for c in FastModel.CONT], float)


# --------------------------------------------------------------------------- #
# Goal seek
# --------------------------------------------------------------------------- #
@dataclass
class GoalSeekResult:
    status: str                 # "already_met" | "achieved" | "unattainable" | "not_found"
    message: str
    levers: Levers | None = None
    profit: float | None = None
    margin: float | None = None
    best_possible_profit: float | None = None
    best_possible_margin: float | None = None
    best_levers: Levers | None = None
    method: str = ""
    single_lever: pd.DataFrame | None = None


def goal_seek(df: pd.DataFrame, assumptions: Levers, target_type: str, target: float,
              limits: dict, cap_floor: float | None, include_cap: bool,
              cap_step: float = 0.5, max_evals: int = 50_000) -> GoalSeekResult:
    """Find intervention levels that reach a profit (INR) or margin (fraction) target.

    Decision space: each included continuous lever x_j in [0, limit_j]; the discount cap in
    {no cap} U {cap_floor, cap_floor+step, ..., current max discount} (if included).

    Method
    1. Equal-effort path: all included levers move together from 0% to 100% of their limits
       (201 steps); the first point meeting the target is the least-effort uniform plan.
    2. Feasibility check: for a fixed cap, total profit and (profit - m x revenue) are
       multilinear in the continuous levers (each appears with power 1), so their maximum
       over the box of limits lies at a corner. Checking every corner for every allowed cap
       gives the exact best achievable value within the limits, proving (un)attainability.
    """
    fm = FastModel(df, assumptions)
    cont = FastModel.CONT
    L = np.array([float(limits.get(c, 0.0)) for c in cont])

    def score(p, r):
        return p - target if target_type == "profit" else p - target * r

    def margin_of(p, r):
        return np.where(r != 0, p / np.where(r != 0, r, 1), np.nan)

    base_p, base_r = fm.evaluate(None, np.zeros((1, 5)))
    if score(base_p, base_r)[0] >= 0:
        return GoalSeekResult("already_met", "The target is already met by the actual (filtered) results; no intervention needed.",
                              levers=replace(assumptions), profit=float(base_p[0]),
                              margin=float(margin_of(base_p, base_r)[0]), method="Baseline check")

    cap_start = fm.max_disc_in_scope
    if include_cap and cap_floor is not None and cap_floor < cap_start:
        caps = [None] + list(np.arange(cap_floor, cap_start, cap_step))
    else:
        include_cap = False
        caps = [None]

    def mk(cap, x):
        return replace(assumptions, discount_cap=None if cap is None else float(cap),
                       **{c: float(v) for c, v in zip(cont, x)})

    # 1. equal-effort path
    ts = np.linspace(0, 1, 201)
    path_hit = None
    for t in ts:
        cap = None
        if include_cap:
            raw = cap_start - t * (cap_start - cap_floor)
            cap = None if t == 0 else max(cap_floor, math.floor(raw / cap_step) * cap_step)
        x = t * L
        p, r = fm.evaluate(cap, x[None, :])
        if score(p, r)[0] >= 0:
            path_hit = (t, cap, x, float(p[0]), float(r[0]))
            break

    # 2. exhaustive corner x cap search (exact maximum within limits)
    active = [i for i in range(5) if L[i] > 0]
    corners = np.zeros((2 ** len(active), 5))
    for row, bits in enumerate(iproduct([0, 1], repeat=len(active))):
        for j, i in enumerate(active):
            corners[row, i] = bits[j] * L[i]
    n_evals = len(corners) * len(caps)
    exhaustive = n_evals <= max_evals
    if not exhaustive:  # sample caps to respect the evaluation budget
        keep = max(2, max_evals // len(corners))
        idx = np.unique(np.linspace(0, len(caps) - 1, keep).round().astype(int))
        caps = [caps[i] for i in idx]

    best = (-np.inf, None, None, None, None)
    feasible = []
    for cap in caps:
        p, r = fm.evaluate(cap, corners)
        s = score(p, r)
        j = int(np.argmax(s))
        if s[j] > best[0]:
            best = (float(s[j]), cap, corners[j].copy(), float(p[j]), float(r[j]))
        for jj in np.where(s >= 0)[0]:
            effort = (corners[jj][active] / L[active]).mean() if active else 0
            cap_eff = 0 if cap is None else (cap_start - cap) / max(cap_start - (cap_floor or 0), 1e-9)
            feasible.append((effort + cap_eff, cap, corners[jj].copy(), float(p[jj]), float(r[jj])))

    best_lv = mk(best[1], best[2])
    best_m = float(margin_of(np.array([best[3]]), np.array([best[4]]))[0])
    single = _single_lever_table(fm, assumptions, score, margin_of, L, include_cap, cap_floor, cap_start, cap_step)

    method = ("Equal-effort path (201 steps) + exhaustive check of every lever-limit corner"
              f" for {len(caps)} discount-cap setting(s) ({len(corners) * len(caps):,} evaluations).")
    if path_hit:
        t, cap, x, p, r = path_hit
        return GoalSeekResult("achieved", f"Target reachable with all selected levers at {t:.1%} of their limits.",
                              levers=mk(cap, x), profit=p, margin=float(p / r) if r else float("nan"),
                              best_possible_profit=best[3], best_possible_margin=best_m, best_levers=best_lv,
                              method=method, single_lever=single)
    if feasible:
        feasible.sort(key=lambda z: z[0])
        _, cap, x, p, r = feasible[0]
        return GoalSeekResult("achieved",
                              "Target reachable, but not by moving all levers evenly; the lowest-effort combination "
                              "found uses some levers at their limit and others not at all.",
                              levers=mk(cap, x), profit=p, margin=float(p / r) if r else float("nan"),
                              best_possible_profit=best[3], best_possible_margin=best_m, best_levers=best_lv,
                              method=method, single_lever=single)
    if exhaustive:
        return GoalSeekResult("unattainable",
                              "Proven unattainable within the selected limits: even the best possible combination "
                              "falls short (every corner of the limits was checked, which is where the maximum lies).",
                              best_possible_profit=best[3], best_possible_margin=best_m, best_levers=best_lv,
                              method=method, single_lever=single)
    return GoalSeekResult("not_found",
                          "No solution found by the search, but this is NOT proof that the target is impossible: "
                          "the number of discount-cap settings exceeded the evaluation budget, so only a sample was checked.",
                          best_possible_profit=best[3], best_possible_margin=best_m, best_levers=best_lv,
                          method=method, single_lever=single)


def _single_lever_table(fm, assumptions, score, margin_of, L, include_cap, cap_floor, cap_start, cap_step):
    """For each lever alone (others at zero): minimum level that reaches the target.

    Continuous levers enter profit linearly when the others are fixed, so the required level
    is solved exactly; the discount cap is scanned over its whole grid.
    """
    rows = []
    zero = np.zeros((1, 5))
    s0 = score(*fm.evaluate(None, zero))[0]
    for i, c in enumerate(FastModel.CONT):
        if L[i] <= 0:
            continue
        x = zero.copy()
        x[0, i] = L[i]
        sL = score(*fm.evaluate(None, x))[0]
        if sL >= 0:
            need = L[i] * (-s0) / (sL - s0) if sL != s0 else 0.0
            rows.append((LEVER_INFO[c][0], f"{need:.1%}", "Reachable alone"))
        else:
            rows.append((LEVER_INFO[c][0], f"> {L[i]:.0%} limit", "Proven not reachable alone"))
    if include_cap and cap_floor is not None:
        hit = None
        for cap in np.arange(cap_floor, cap_start, cap_step)[::-1]:
            if score(*fm.evaluate(float(cap), zero))[0] >= 0:
                hit = cap
                break
        rows.append((LEVER_INFO["discount_cap"][0],
                     f"cap at {hit:.1f}%" if hit is not None else f"not even at {cap_floor:.1f}%",
                     "Reachable alone" if hit is not None else "Proven not reachable alone (full grid checked)"))
    return pd.DataFrame(rows, columns=["Lever (used alone)", "Level needed", "Result"])


# --------------------------------------------------------------------------- #
# Lever-by-lever attribution
# --------------------------------------------------------------------------- #
def lever_attribution(df: pd.DataFrame, lv: Levers) -> pd.DataFrame:
    """Profit impact of each lever on its own vs. all together (interaction shown separately)."""
    base = kpis(df)
    zero = replace(lv, discount_cap=None, return_reduction=0.0, late_fix=0.0, recovery=0.0,
                   delivery_cost_reduction=0.0, product_cost_reduction=0.0)
    rows = []
    for name in ["discount_cap"] + FastModel.CONT:
        val = getattr(lv, name)
        if (name == "discount_cap" and val is None) or (name != "discount_cap" and val == 0):
            continue
        k = kpis(apply_scenario(df, replace(zero, **{name: val})))
        rows.append({"Intervention": LEVER_INFO[name][0], "Profit change": k["profit"] - base["profit"],
                     "Margin change (pp)": (k["margin"] - base["margin"]) * 100,
                     "Orders change": k["orders"] - base["orders"]})
    out = pd.DataFrame(rows, columns=["Intervention", "Profit change", "Margin change (pp)", "Orders change"])
    if len(out):
        comb = kpis(apply_scenario(df, lv))
        inter = (comb["profit"] - base["profit"]) - out["Profit change"].sum()
        out = pd.concat([out, pd.DataFrame([
            {"Intervention": "Interaction between levers", "Profit change": inter,
             "Margin change (pp)": np.nan, "Orders change": np.nan},
            {"Intervention": "All selected levers together", "Profit change": comb["profit"] - base["profit"],
             "Margin change (pp)": (comb["margin"] - base["margin"]) * 100,
             "Orders change": comb["orders"] - base["orders"]}])], ignore_index=True)
    return out
