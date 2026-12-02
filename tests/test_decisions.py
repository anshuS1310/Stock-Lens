import pandas as pd

from stocklens.data import Audit, resolve_master_dates
from stocklens.model import calibrate_ranges, select_method
from stocklens.planning import aggregate_forecast


def test_launch_correction_waits_for_four_credible_months():
    master = pd.DataFrame({"SKU_ID": ["BSS-018"], "Launch_Date": ["2025-06"], "source_row": [19]})
    tx = pd.DataFrame({
        "SKU_ID": ["BSS-018"] * 8,
        "Date": [month for month in ("2025-02", "2025-03", "2025-04", "2025-05") for _ in range(2)],
        "Region": ["Europe", "North America"] * 4,
        "Units_Sold": [10] * 8,
    })
    assert resolve_master_dates(master, tx, Audit(enabled=False), "2025-03").iloc[0]["Launch_Date"] == "2025-06"
    audit = Audit()
    resolved = resolve_master_dates(master, tx, audit, "2025-05")
    assert resolved.iloc[0]["Launch_Date"] == "2025-02"
    assert audit.summary()[0]["issue_type"] == "launch_date_conflict"


def test_calibrated_range_respects_resolved_lifecycle_and_selected_point():
    backtest = pd.DataFrame({
        "method": ["seasonal_naive"] * 4,
        "horizon": [1] * 4,
        "intermittency_class": ["smooth"] * 4,
        "actual_units": [8, 9, 10, 11],
        "forecast_units": [10] * 4,
    })
    forecast = pd.DataFrame({
        "Date": ["2026-11", "2026-11"], "Launch_Date": ["2027-01", "2020-01"],
        "EOL_Date": [None, None], "horizon": [1, 1],
        "intermittency_class": ["smooth", "smooth"],
        "point_units": [0.0, 100.0], "expected_units": [50.0, 10.0],
        "history_months": [48, 48],
    })
    result = calibrate_ranges(forecast, backtest, "seasonal_naive")
    assert result.loc[0, ["p10", "p50", "p90"]].eq(0).all()
    assert result.loc[1, "p50"] > 95


def test_portfolio_range_and_lead_time_do_not_sum_quantiles():
    frame = pd.DataFrame({
        "Date": ["2026-11", "2026-11", "2026-12", "2026-12"],
        "Product_Family": ["Brakes", "Brakes", "Brakes", "Brakes"],
        "Region": ["Europe", "Europe", "Europe", "Europe"],
        "submission_units": [100] * 4, "expected_units": [100.] * 4,
        "p10": [80.] * 4, "p50": [100.] * 4, "p90": [120.] * 4,
        "revenue_usd": [1000.] * 4,
    })
    monthly = aggregate_forecast(frame)
    assert monthly.loc[0, "p90"] < 240
    assert monthly.loc[1, "cumulative_p90"] != monthly["p90"].sum()
    assert monthly.loc[1, "cumulative_p90"] > 400


def test_global_model_cannot_hide_large_opposing_family_biases():
    origins = ("2023-09", "2024-06", "2025-03")
    scores = [
        {"origin": origin, "method": method, "wape": wape, "bias": 0.0}
        for origin in origins for method, wape in (("seasonal_naive", 0.4), ("global_mean", 0.2))
    ]
    backtest = pd.DataFrame([
        {"origin": origin, "method": "global_mean", "Product_Family": family,
         "actual_units": 100, "forecast_units": forecast}
        for origin in origins for family, forecast in (("A", 120), ("B", 80))
    ])
    assert select_method(scores, backtest)["selected_method"] == "seasonal_naive"
    backtest["forecast_units"] = [102, 98] * 3
    assert select_method(scores, backtest)["selected_method"] == "global_mean"
