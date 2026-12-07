# Profitability Decision-Support App

An interactive Streamlit application that helps management understand **why strong sales are not turning into
profit**, test interventions with what-if analysis, and find what it would take to hit a profit or margin target.

The app does **not** ship with any data. Users upload an order-level CSV file, which is processed in memory for
their session only.

> ⚠️ This is a public classroom application. Do not upload confidential, commercially sensitive or personal data.

## Features

| Tab | What it does |
|---|---|
| 📊 Overview | Key performance indicators (KPIs), a waterfall from gross sales to contribution profit, a weekly trend, and profit and margin by segment |
| 🔍 Profit drivers | Where each ₹100 of gross sales goes, margin and returns by discount depth, a margin heat-map, a discount vs. return-rate bubble chart, loss-making segment combinations |
| 🚚 Returns & delivery | Return reasons, return rate by segment, on-time delivery vs. rating, margin and returns |
| 💡 Management Insights | Findings written automatically from the uploaded (and filtered) data |
| 🧪 What-if scenarios | Decision levers (discount cap, returns, late deliveries, stock recovery, delivery and product cost), actual vs. scenario figures, each lever's contribution and how the levers overlap, saved scenario comparison |
| 🎯 Goal seek | Enter a target margin or profit and limits for each lever; get a combination that reaches it, or a proof that it cannot be reached within those limits |
| 🧭 Action priorities | Candidate interventions generated from the data, ranked by impact × ease × confidence (ease and confidence are editable) |
| 📘 Definitions & data quality | Metric formulas, a reconciliation check, the data-cleaning log and the assumptions |

Sidebar filters (date range, category, product, campaign, sales channel, city) update every tab.

## Input data

Column names are matched ignoring case, spaces and punctuation. The file name does not matter.

**Required:** `Units, Gross_Sales_INR, Net_Sales_INR, Unit_Cost_INR, Delivery_Cost_INR, Return_Handling_Cost_INR, Returned`

**Optional** (these unlock more analysis): `Order_ID, Order_Date, Order_Hour, City, Category, Product, Sales_Channel,
Campaign, List_Price_INR, Discount_Pct, Delivery_Distance_km, Promised_Delivery_Hours, Actual_Delivery_Hours,
Return_Reason, Customer_Rating, Contribution_Profit_INR`

`Returned` accepts Yes/No, True/False or 1/0. Rows with unusable financial values are excluded, and every cleaning
step is listed in the app. The uploaded file itself is never changed.

## Financial definitions

```
Gross sales           = List price × Units
Discounts             = Gross sales − Net sales
Net sales             = after discounts, before returns
Returned sales        = Net sales of returned orders (refunded)
Net revenue kept      = Net sales − Returned sales
Product cost (COGS)   = Unit cost × Units, for ALL orders (returned stock is written off)
Contribution profit   = Net revenue kept − COGS − Delivery cost − Return handling cost
Contribution margin   = Contribution profit ÷ Net revenue kept
```

When the file has a `Contribution_Profit_INR` column, the app checks it against this definition and reports the
match rate. Overheads are not in the data, so the app reports *contribution* profit, not net profit.

## What-if and goal-seek assumptions (summary)

* An expected-value model at order level. All levers are applied to the same order together, so their interactions
  are captured and no benefit is counted twice.
* Capping discounts re-prices affected orders. The share of orders lost per percentage point of discount removed is
  an **assumption** that the user sets.
* Avoided returns become kept sales. Their product cost is still incurred, and their handling cost is saved.
* Goal seek: when the discount cap is held fixed, profit changes in a straight line as any one other lever moves. So
  the best result within the limits is always found at a combination where each lever is either off or at its
  limit. The app checks every such combination for every allowed cap. This lets it say whether a target is
  reachable or **proven unreachable**. It reports "not found" only if the search had to be cut short.
* These figures are estimates based on historical associations. They are not causal effects and not guaranteed
  results.

## Run locally

Requires **Python 3.12** (developed and tested on 3.12.10).

```bash
# Windows
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m streamlit run app.py

# macOS / Linux
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m streamlit run app.py
```

Open http://localhost:8501 and upload a CSV in the sidebar.

### Tests

```bash
.venv\Scripts\python.exe tests\test_app.py        # Windows
.venv/bin/python tests/test_app.py                # macOS / Linux
```

The tests generate their own data in memory. They cover the reconciliation, the no-change baseline, the scenario
model, goal seek, data cleaning, invalid files, filters, the app interface through Streamlit's `AppTest`, and
session isolation. If a local `orders.csv` exists (it is git-ignored), extra checks run against it.

## Deploy (Streamlit Community Cloud)

1. Push this repository to GitHub. Keep datasets, `.venv/` and secrets out of it; `.gitignore` handles this.
2. At https://share.streamlit.io choose **Create app → Deploy a public app from GitHub**.
3. Select the repository, branch `main` and main file `app.py`.
4. Under **Advanced settings**, choose **Python 3.12**.
5. Deploy. No API keys or secrets are needed.

## Privacy

* Uploads are held only in the user's own Streamlit session (`st.session_state`). There is no shared cache, no
  writing to disk, no logging of contents and no external services.
* Removing or replacing the file clears all data and results that came from it.
* Browser error messages show only the error type (`.streamlit/config.toml`), so data values are not displayed.

## Project files

```
app.py                  Streamlit user interface
analytics.py            Data validation, cleaning, metrics, insights, scenario model, goal seek
tests/test_app.py       Automated tests (data generated in memory)
requirements.txt        Pinned dependencies
.streamlit/config.toml  Upload limit, error display and theme settings
```
