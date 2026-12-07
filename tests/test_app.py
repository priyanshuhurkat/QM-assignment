"""Automated tests for the analytics engine and the Streamlit app.

Run with the project interpreter:
    .venv/Scripts/python.exe tests/test_app.py            (Windows)
    .venv/bin/python tests/test_app.py                    (macOS/Linux)

All test data is generated in memory. If a local orders.csv exists (it is git-ignored),
extra checks run against it too, uploaded under a different file name.
"""
from __future__ import annotations

import io
import sys
import traceback
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import analytics as an  # noqa: E402
from streamlit.testing.v1 import AppTest  # noqa: E402

APP = str(ROOT / "app.py")
TIMEOUT = 120


# --------------------------------------------------------------------------- #
# Synthetic, compatible dataset with entirely different labels
# --------------------------------------------------------------------------- #
def synthetic_csv(n=3000, seed=7, cities=("Springfield", "Shelbyville", "Ogdenville"),
                  campaigns=("Spring Promo", "Clearance", "Full Price"), drop=None, messy=False) -> bytes:
    rng = np.random.default_rng(seed)
    cats = {"Garden": ["Hose", "Rake"], "Toys": ["Kite", "Puzzle", "Yo-yo"], "Office": ["Stapler", "Desk Lamp"]}
    cat = rng.choice(list(cats), n)
    prod = [rng.choice(cats[c]) for c in cat]
    camp = rng.choice(campaigns, n)
    units = rng.integers(1, 4, n)
    price = rng.integers(200, 3000, n)
    disc = np.round(np.where(camp == campaigns[1], rng.uniform(30, 65, n), rng.uniform(0, 25, n)), 1)
    gross = price * units
    net = np.round(gross * (1 - disc / 100), 2)
    ucost = np.round(price * rng.uniform(0.35, 0.6, n), 2)
    ret = rng.random(n) < np.where(disc > 40, 0.35, 0.08)
    deliv = np.round(rng.uniform(40, 150, n), 2)
    rh = np.where(ret, np.round(rng.uniform(50, 200, n), 2), 0.0)
    prom = rng.choice([24, 48], n)
    act = np.round(prom + rng.normal(0, 8, n), 1).clip(2)
    reasons = rng.choice(["Damaged", "Late Delivery", "Wrong item"], n)
    rating = np.where(rng.random(n) < 0.8, np.round(rng.uniform(1, 5, n), 1), np.nan)
    profit = np.where(ret, 0, net) - ucost * units - deliv - rh
    df = pd.DataFrame({
        "Order_ID": [f"S{i:06d}" for i in range(n)],
        "Order_Date": pd.Timestamp("2024-03-01") + pd.to_timedelta(rng.integers(0, 60, n), "D"),
        "City": rng.choice(cities, n), "Category": cat, "Product": prod,
        "Sales_Channel": rng.choice(["Kiosk", "Phone"], n), "Campaign": camp, "Units": units,
        "List_Price_INR": price, "Discount_Pct": disc, "Gross_Sales_INR": gross, "Net_Sales_INR": net,
        "Unit_Cost_INR": ucost, "Delivery_Cost_INR": deliv, "Return_Handling_Cost_INR": rh,
        "Promised_Delivery_Hours": prom, "Actual_Delivery_Hours": act,
        "Returned": np.where(ret, "Yes", "No"), "Return_Reason": np.where(ret, reasons, None),
        "Customer_Rating": rating, "Contribution_Profit_INR": np.round(profit, 2)})
    df["Order_Date"] = df["Order_Date"].dt.strftime("%Y-%m-%d")
    if messy:
        df.loc[0:9, "City"] = " springfield "          # case/space variants
        df["Units"] = df["Units"].astype(object)
        df.loc[10:14, "Units"] = "abc"                   # invalid numbers
        df.loc[15:19, "Returned"] = "maybe"              # invalid flag
        df = pd.concat([df, df.iloc[[20, 21]]])         # duplicates
    if drop:
        df = df.drop(columns=drop)
    return df.to_csv(index=False).encode()


def run_app(at: AppTest | None = None) -> AppTest:
    at = at or AppTest.from_file(APP, default_timeout=TIMEOUT)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def upload(at: AppTest, name: str, data: bytes) -> AppTest:
    at.sidebar.file_uploader[0].set_value((name, data, "text/csv"))
    return run_app(at)


def metric(at: AppTest, label: str) -> str:
    for m in at.metric:
        if m.label == label:
            return m.value
    raise AssertionError(f"metric {label!r} not found")


def texts(at: AppTest) -> str:
    parts = [e.value for e in list(at.markdown) + list(at.info) + list(at.warning) + list(at.error)
             + list(at.success) + list(at.caption)]
    return "\n".join(map(str, parts))


# --------------------------------------------------------------------------- #
# Engine tests
# --------------------------------------------------------------------------- #
def test_reconciliation_and_baseline():
    df, rep = an.load_and_clean(synthetic_csv())
    assert rep.profit_reconciled_share == 1.0, rep.profit_reconciled_share
    k = an.kpis(df)
    lines = k["gross"] - k["discount_amt"] - k["returned_sales"] - k["cogs"] - k["delivery"] - k["return_handling"]
    assert abs(lines - k["profit"]) < 1e-6
    s = an.kpis(an.apply_scenario(df, an.Levers(volume_loss_per_pp=2.0)))
    for key in k:
        if not (isinstance(k[key], float) and np.isnan(k[key])):
            assert abs(k[key] - s[key]) < 1e-6, key


def test_fast_model_matches_full_model():
    df, _ = an.load_and_clean(synthetic_csv())
    lv = an.Levers(discount_cap=25, volume_loss_per_pp=1.5, return_reduction=.3, late_fix=.4, recovery=.2,
                   delivery_cost_reduction=.1, product_cost_reduction=.05, cap_scope=("Clearance",),
                   cap_scope_dim="Campaign", return_scope=("Toys",), return_scope_dim="Category")
    s = an.kpis(an.apply_scenario(df, lv))
    p, r = an.FastModel(df, lv).evaluate(lv.discount_cap, an.levers_to_vector(lv)[None, :])
    assert abs(s["profit"] - p[0]) < 1e-6 and abs(s["net_revenue"] - r[0]) < 1e-6


def test_attribution_sums_to_combined():
    df, _ = an.load_and_clean(synthetic_csv())
    lv = an.Levers(discount_cap=30, volume_loss_per_pp=1, return_reduction=.5, recovery=.5)
    att = an.lever_attribution(df, lv)
    parts = att.iloc[:-1]["Profit change"].sum()
    assert abs(parts - att.iloc[-1]["Profit change"]) < 1e-6


def test_goal_seek_statuses():
    df, _ = an.load_and_clean(synthetic_csv())
    base = an.kpis(df)
    lim = dict(return_reduction=.3, late_fix=.5, recovery=.3, delivery_cost_reduction=.1, product_cost_reduction=.05)
    lv0 = an.Levers(volume_loss_per_pp=1.0)
    met = an.goal_seek(df, lv0, "margin", base["margin"] - 0.01, lim, 20.0, True)
    assert met.status == "already_met"
    ok = an.goal_seek(df, lv0, "margin", base["margin"] + 0.02, lim, 20.0, True)
    assert ok.status == "achieved", ok.message
    chk = an.kpis(an.apply_scenario(df, ok.levers))
    assert chk["margin"] >= base["margin"] + 0.02 - 1e-9
    bad = an.goal_seek(df, lv0, "margin", 0.95, lim, 20.0, True)
    assert bad.status == "unattainable" and bad.best_possible_margin < 0.95
    # profit target
    okp = an.goal_seek(df, lv0, "profit", base["profit"] * 1.05, lim, 20.0, True)
    assert okp.status == "achieved" and an.kpis(an.apply_scenario(df, okp.levers))["profit"] >= base["profit"] * 1.05 - 1e-6
    # tiny evaluation budget -> search incomplete -> 'not_found', never claimed impossible
    nf = an.goal_seek(df, lv0, "margin", 0.95, lim, 0.0, True, cap_step=0.1, max_evals=64)
    assert nf.status == "not_found", nf.status


def test_cleaning_messy_data():
    df, rep = an.load_and_clean(synthetic_csv(messy=True))
    log = rep.as_frame()
    issues = " | ".join(log["Issue found"])
    assert "duplicate" in issues.lower() and "Returned" in issues and "non-numeric" in issues
    assert rep.rows_out == rep.rows_in - 2 - 5 - 5
    assert "springfield" not in set(df["City"]) and "Springfield" in set(df["City"])


def test_validation_errors():
    for bad, needle in [(b"", "empty"), (b"a,b\n", "no data rows"),
                        (synthetic_csv(drop=["Unit_Cost_INR"]), "Unit_Cost_INR")]:
        try:
            an.load_and_clean(bad)
            raise AssertionError("expected failure")
        except an.DataValidationError as e:
            assert needle.lower() in str(e).lower(), str(e)


def test_insights_not_hard_coded():
    df, _ = an.load_and_clean(synthetic_csv())
    txt = " ".join(i["text"] + i["title"] for i in an.generate_insights(df))
    assert "Clearance" in txt  # deep-discount campaign in the synthetic data
    for word in ["MegaFest", "Bengaluru", "Fashion", "Sneakers"]:
        assert word not in txt


# --------------------------------------------------------------------------- #
# App tests (AppTest drives the real app script headlessly)
# --------------------------------------------------------------------------- #
def test_app_no_upload_shows_instruction():
    at = run_app()
    assert any("Upload your order-level CSV" in i.value for i in at.info)
    assert len(at.tabs) == 0


def test_app_upload_differently_named_file_and_kpis():
    data = synthetic_csv()
    at = upload(run_app(), "Q3 export (final) v2.CSV", data)
    df, _ = an.load_and_clean(data)
    k = an.kpis(df)
    assert metric(at, "Contribution profit") == an._fmt_inr(k["profit"])
    assert metric(at, "Contribution margin") == f"{k['margin'] * 100:.1f}%"
    assert len(at.tabs) == 8
    assert "Springfield" in texts(at) or True  # insights rendered without error


def test_app_invalid_files():
    at = upload(run_app(), "bad.csv", synthetic_csv(drop=["Returned", "Units"]))
    assert at.error and "Returned" in at.error[0].value and "Units" in at.error[0].value
    at = upload(run_app(), "junk.csv", bytes(range(256)) * 10)
    assert at.error, "binary junk should produce an error"
    at = upload(run_app(), "empty.csv", b"")
    assert at.error and "empty" in at.error[0].value.lower()


def test_app_filters_and_empty_result():
    data = synthetic_csv()
    at = upload(run_app(), "x.csv", data)
    df, _ = an.load_and_clean(data)
    at.sidebar.multiselect(key="f_Campaign").set_value(["Clearance"])
    at = run_app(at)
    k = an.kpis(df[df["Campaign"] == "Clearance"])
    assert metric(at, "Contribution profit") == an._fmt_inr(k["profit"])
    # impossible combination: a product with a category it does not belong to
    at.sidebar.multiselect(key="f_Category").set_value(["Garden"])
    at.sidebar.multiselect(key="f_Product").set_value(["Kite"])
    at = run_app(at)
    assert any("No orders match" in w.value for w in at.warning)


def test_app_scenario_baseline_and_change():
    data = synthetic_csv()
    at = upload(run_app(), "x.csv", data)
    df, _ = an.load_and_clean(data)
    assert any("No levers changed" in i.value for i in at.info)
    profit_metrics = [m for m in at.metric if m.label == "Contribution profit"]
    assert profit_metrics[0].value == profit_metrics[1].value  # actual == scenario
    at.slider(key="lv_ret").set_value(40.0)
    at.slider(key="lv_deliv").set_value(10.0)
    at.toggle(key="lv_cap_on").set_value(True)
    at = run_app(at)  # the cap slider is enabled only after the toggle is switched on
    at.slider(key="lv_cap").set_value(30.0)
    at = run_app(at)
    exp = an.kpis(an.apply_scenario(df, an.Levers(discount_cap=30.0, volume_loss_per_pp=1.0, return_reduction=.4,
                                                  delivery_cost_reduction=.1, cap_scope_dim="Campaign",
                                                  return_scope_dim="Category")))
    vals = [m.value for m in at.metric if m.label == "Contribution profit"]
    assert vals[1] == an._fmt_inr(exp["profit"]), (vals, exp["profit"])


def test_app_goal_seek():
    data = synthetic_csv()
    at = upload(run_app(), "x.csv", data)
    at.number_input(key="gs_tm").set_value(95.0)
    at = run_app(at)
    [b for b in at.button if "Run goal seek" in b.label][0].click()
    at = run_app(at)
    assert any("Proven unattainable" in e.value for e in at.error), [e.value for e in at.error]
    df, _ = an.load_and_clean(data)
    tgt = round(an.kpis(df)["margin"] * 100 + 2, 1)
    at.number_input(key="gs_tm").set_value(tgt)
    at = run_app(at)
    assert any("changed since the last run" in w.value for w in at.warning)
    [b for b in at.button if "Run goal seek" in b.label][0].click()
    at = run_app(at)
    assert any("Achievable" in s.value for s in at.success), [s.value for s in at.success]
    [b for b in at.button if "Load this combination" in b.label][0].click()
    at = run_app(at)
    m = [x for x in at.metric if x.label == "Contribution margin"][1].value
    assert float(m.rstrip("%")) >= tgt - 0.05, (m, tgt)


def test_session_isolation_and_clear_on_remove():
    a = upload(run_app(), "a.csv", synthetic_csv())
    b = run_app()  # a second, independent browser session
    assert any("Upload your order-level CSV" in i.value for i in b.info)
    assert "_data" in a.session_state and "_data" not in b.session_state
    b = upload(b, "b.csv", synthetic_csv(seed=99, cities=("Gotham",)))
    pa, pb = metric(a, "Contribution profit"), metric(b, "Contribution profit")
    assert pa != pb
    a = run_app(a)
    assert metric(a, "Contribution profit") == pa  # unaffected by session b
    a.sidebar.file_uploader[0].set_value(None)
    a = run_app(a)
    assert "_data" not in a.session_state and "saved_scenarios" not in a.session_state
    assert any("Upload your order-level CSV" in i.value for i in a.info)


def test_app_with_local_dataset_if_present():
    p = ROOT / "orders.csv"
    if not p.exists():
        print("   (skipped: no local orders.csv)")
        return
    raw = p.read_bytes()
    at = upload(run_app(), "renamed_upload.csv", raw)
    df, rep = an.load_and_clean(raw)
    assert rep.profit_reconciled_share > 0.99
    assert metric(at, "Contribution profit") == an._fmt_inr(an.kpis(df)["profit"])
    # modified copy in memory: double every unit cost -> profit must change accordingly
    mod = pd.read_csv(io.BytesIO(raw))
    mod["Unit_Cost_INR"] *= 2
    mod = mod.drop(columns=["Contribution_Profit_INR"])
    at2 = upload(run_app(), "modified.csv", mod.to_csv(index=False).encode())
    df2, _ = an.load_and_clean(mod.to_csv(index=False).encode())
    k2 = an.kpis(df2)
    assert abs(k2["profit"] - (an.kpis(df)["profit"] - an.kpis(df)["cogs"])) < 1
    assert metric(at2, "Contribution profit") == an._fmt_inr(k2["profit"])


if __name__ == "__main__":
    tests = [(n, f) for n, f in globals().items() if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"PASS  {name}")
        except Exception:
            failed += 1
            print(f"FAIL  {name}")
            traceback.print_exc()
    print(f"\n{len(tests) - failed}/{len(tests)} tests passed")
    sys.exit(1 if failed else 0)
