"""Read-only local API serving the latest validated StockLens run."""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Annotated

import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.middleware.cors import CORSMiddleware

from stocklens.contracts import HISTORY_END
from stocklens.drivers import analyze_drivers
from stocklens.pipeline import load_current_run
from stocklens.planning import aggregate_forecast

app = FastAPI(title="StockLens API", version="0.1.0")


def _allowed_origins() -> list[str]:
    configured = os.environ.get("STOCKLENS_ALLOWED_ORIGINS", "")
    origins = [item.strip().rstrip("/") for item in configured.split(",") if item.strip()]
    return origins or ["http://localhost:3000", "http://127.0.0.1:3000"]


app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins(),
    allow_credentials=False, allow_methods=["GET"], allow_headers=["*"],
)


def _run() -> tuple[Path, dict]:
    root = Path(os.environ.get("STOCKLENS_ROOT", Path.cwd()))
    try:
        return load_current_run(root)
    except (FileNotFoundError, RuntimeError) as exc:
        raise HTTPException(503, str(exc)) from exc


@lru_cache(maxsize=32)
def _frame(run_directory: str, name: str) -> pd.DataFrame:
    path = Path(run_directory) / f"{name}.parquet"
    if not path.is_file():
        return pd.DataFrame()
    return pd.read_parquet(path)


def _data(name: str) -> pd.DataFrame:
    directory, _ = _run()
    return _frame(str(directory), name)


def _clean(value: object) -> object:
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        return None if not np.isfinite(value) else float(value)
    if isinstance(value, float):
        return None if not np.isfinite(value) else value
    if isinstance(value, (pd.Timestamp,)):
        return value.isoformat()
    if pd.isna(value):
        return None
    return value


def _records(frame: pd.DataFrame, limit: int | None = None) -> list[dict]:
    if limit is not None:
        frame = frame.head(limit)
    return [{key: _clean(value) for key, value in row.items()} for row in frame.to_dict("records")]


def _filter(
    frame: pd.DataFrame, family: str | None = None, sku: str | None = None,
    region: str | None = None, channel: str | None = None, customer: str | None = None,
) -> pd.DataFrame:
    filters = {"Product_Family": family, "SKU_ID": sku, "Region": region,
               "Sales_Channel": channel, "Customer_Name": customer}
    for column, value in filters.items():
        if value and column in frame.columns:
            frame = frame.loc[frame[column] == value]
    return frame


def _history(
    family: str | None, sku: str | None, region: str | None,
    channel: str | None, customer: str | None,
) -> tuple[pd.DataFrame, str]:
    if channel or customer:
        tx = _filter(_data("clean_transactions"), family, sku, region, channel, customer)
        if tx.empty:
            return pd.DataFrame(columns=["Date", "demand_units", "shipped_units", "revenue_usd"]), "shipments"
        monthly = tx.groupby("Date", as_index=False).agg(
            shipped_units=("Units_Sold", "sum"), revenue_usd=("Revenue_USD", "sum"))
        monthly["demand_units"] = monthly["shipped_units"]
        return monthly, "shipments_customer_or_channel_scope"
    frame = _filter(_data("clean_history"), family, sku, region)
    active = frame.loc[frame["lifecycle_state"] == "active"]
    if active.empty:
        return pd.DataFrame(columns=["Date", "demand_units", "shipped_units", "revenue_usd"]), "unconstrained_demand"
    monthly = active.groupby("Date", as_index=False)[["demand_units", "shipped_units", "revenue_usd"]].sum(min_count=1)
    return monthly, "unconstrained_demand"


@app.get("/api/health")
def health() -> dict:
    _, manifest = _run()
    return {"ok": True, "run_id": manifest["run_id"], "status": manifest["status"]}


@app.get("/api/manifest")
def manifest() -> dict:
    return _run()[1]


@app.get("/api/filters")
def filters(family: str | None = None, region: str | None = None) -> dict:
    test = _data("test_keys")
    master = _data("sku_master")
    keys = _filter(test, family, None, region)
    history = _filter(_data("clean_transactions"), family, None, region)
    return {
        "families": sorted(master["Product_Family"].dropna().unique().tolist()),
        "skus": _records(keys[["SKU_ID", "SKU_Description", "Product_Family"]]
                         .drop_duplicates().sort_values("SKU_ID")),
        "regions": sorted(test["Region"].dropna().unique().tolist()),
        "channels": sorted(set(keys["Sales_Channel"].dropna()) | set(history["Sales_Channel"].dropna())),
        "customers": sorted(set(keys["Customer_Name"].dropna()) | set(history["Customer_Name"].dropna())),
    }


@app.get("/api/overview")
def overview(
    family: str | None = None, sku: str | None = None, region: str | None = None,
    channel: str | None = None, customer: str | None = None,
) -> dict:
    history, history_measure = _history(family, sku, region, channel, customer)
    forecast = _filter(_data("forecast"), family, sku, region, channel, customer)
    monthly_forecast = aggregate_forecast(forecast)
    prior_start = str(pd.Period(HISTORY_END, freq="M") - 18)
    last_history = history.loc[history["Date"].between(prior_start, HISTORY_END)]
    previous_units = float(last_history["demand_units"].sum()) if not last_history.empty else 0.0
    total = float(forecast["submission_units"].sum()) if not forecast.empty else 0.0
    change = (total / previous_units - 1) * 100 if previous_units > 0 else None
    mix = {}
    for dimension, column in (("family", "Product_Family"), ("region", "Region"),
                              ("channel", "Sales_Channel")):
        mix[dimension] = (_records(forecast.groupby(column, as_index=False)["submission_units"].sum()
                                   .sort_values("submission_units", ascending=False))
                          if not forecast.empty else [])
    assigned = (not forecast.empty) or not customer
    return {
        "headline": {
            "submission_units": int(total),
            "expected_units": round(float(forecast["expected_units"].sum()), 1),
            "forecast_revenue_usd": round(float(forecast["revenue_usd"].sum()), 2),
            "previous_19_month_units": round(previous_units, 1),
            "change_pct": round(change, 1) if change is not None else None,
            "forecast_rows": len(forecast),
        },
        "history_measure": history_measure,
        "history": _records(history.sort_values("Date")),
        "forecast": _records(monthly_forecast.sort_values("Date")),
        "mix": mix,
        "message": None if assigned else "No forecast keys are assigned to this customer in the test period.",
    }


@app.get("/api/data-health")
def data_health() -> dict:
    directory, _ = _run()
    summary = json.loads((directory / "quality_summary.json").read_text(encoding="utf-8"))
    issues = _data("quality_issues")
    return {"scope": "global_source_quality", **summary,
            "issue_count": len(issues), "examples": _records(issues.tail(50))}


@app.get("/api/pricing")
def pricing() -> dict:
    directory, _ = _run()
    path = directory / "price_diagnostics.json"
    if not path.is_file():
        return {"policy": "Revenue uses the last cleaned SKU price and documented future January event assumptions."}
    return json.loads(path.read_text(encoding="utf-8"))


@app.get("/api/demand")
def demand(
    family: str | None = None, sku: str | None = None, region: str | None = None,
    channel: str | None = None, customer: str | None = None,
) -> dict:
    history, measure = _history(family, sku, region, channel, customer)
    if history.empty:
        return {"series": [], "measure": measure, "zero_months": 0, "seasonality": [],
                "message": "No historical observations match these filters."}
    history = history.sort_values("Date")
    history["calendar_month"] = history["Date"].str[-2:]
    seasonality = history.groupby("calendar_month", as_index=False)["demand_units"].mean()
    return {"series": _records(history.drop(columns="calendar_month")), "measure": measure,
            "zero_months": int(history["demand_units"].eq(0).sum()),
            "seasonality": _records(seasonality), "message": None,
            "limited_history": len(history) < 12}


@app.get("/api/anomalies")
def anomalies(
    family: str | None = None, sku: str | None = None, region: str | None = None,
    channel: str | None = None, customer: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> dict:
    frame = _data("anomaly_register")
    if family and not frame.empty:
        master = _data("sku_master")[["SKU_ID", "Product_Family"]]
        frame = frame.merge(master, on="SKU_ID", how="left")
    frame = _filter(frame, family, sku, region)
    if (channel or customer) and not frame.empty:
        tx_keys = _filter(_data("clean_transactions"), family, sku, region, channel, customer)
        tx_keys = tx_keys[["Date", "SKU_ID", "Region"]].drop_duplicates()
        frame = frame.merge(tx_keys, on=["Date", "SKU_ID", "Region"], how="inner")
    return {"total": len(frame), "rows": _records(frame.sort_values("Date", ascending=False), limit)}


@app.get("/api/forecast")
def forecast(
    family: str | None = None, sku: str | None = None, region: str | None = None,
    channel: str | None = None, customer: str | None = None,
) -> dict:
    frame = _filter(_data("forecast"), family, sku, region, channel, customer)
    if frame.empty:
        return {"rows": [], "monthly": [], "total": 0,
                "message": "No forecast keys match these filters or customer assignment."}
    monthly = aggregate_forecast(frame)
    return {"rows": _records(frame.sort_values(["Date", "SKU_ID"]).head(100)),
            "monthly": _records(monthly.sort_values("Date")),
            "total": int(frame["submission_units"].sum()), "message": None,
            "row_count": len(frame),
            "range_method": "Approximate correlated portfolio interval; global 20%, family-region 30%, independent 50% residual variance. Portfolio coverage is not independently validated."}


@app.get("/api/accuracy")
def accuracy(
    family: str | None = None, sku: str | None = None, region: str | None = None,
    channel: str | None = None, customer: str | None = None,
) -> dict:
    _, manifest_info = _run()
    frame = _data("backtest_predictions")
    if frame.empty:
        return {"status": "pending", "message": "Rolling-origin backtests are being prepared.",
                "rows": [], "summary": []}
    frame = _filter(frame, family, sku, region)
    if channel or customer:
        assignments = _filter(_data("test_keys"), family, sku, region, channel, customer)
        pairs = assignments[["SKU_ID", "Region"]].drop_duplicates()
        frame = frame.merge(pairs, on=["SKU_ID", "Region"], how="inner")
    scored = frame.loc[frame["score_eligible"] & frame["actual_units"].notna()]
    summaries = []
    for (origin, method), group in scored.groupby(["origin", "method"]):
        actual = group["actual_units"].sum()
        summaries.append({"origin": origin, "method": method, "rows": len(group),
                          "wape": float((group["actual_units"] - group["forecast_units"]).abs().sum()
                                        / max(actual, 1)),
                          "bias": float((group["forecast_units"] - group["actual_units"]).sum()
                                        / max(actual, 1))})
    chosen = manifest_info.get("model_selection", {}).get("selected_method", "baseline")
    selected = scored.loc[scored["method"].eq(chosen)]
    directory, _ = _run()
    range_path = directory / "range_diagnostics.json"
    range_report = json.loads(range_path.read_text(encoding="utf-8")) if range_path.exists() else None
    breakdowns = {}
    for name, column in (("family", "Product_Family"), ("region", "Region"),
                         ("horizon", "horizon")):
        details = []
        for label, group in selected.groupby(column):
            actual = group["actual_units"].sum()
            details.append({"label": _clean(label), "rows": len(group),
                            "wape": float((group["actual_units"] - group["forecast_units"]).abs().sum()
                                          / max(actual, 1)),
                            "bias": float((group["forecast_units"] - group["actual_units"]).sum()
                                          / max(actual, 1))})
        breakdowns[name] = details
    return {"status": "ready", "rows": _records(scored.head(200)), "summary": summaries,
            "scored_rows": len(scored), "total_rows": len(frame),
            "selected_method": chosen, "breakdowns": breakdowns,
            "range_diagnostics": range_report,
            "caveat": "Validation windows overlap, so fold scores are not independent evidence."}


@app.get("/api/export/forecast")
def export_forecast(family: str | None = None, sku: str | None = None,
                    region: str | None = None, channel: str | None = None,
                    customer: str | None = None) -> Response:
    frame = _filter(_data("forecast"), family, sku, region, channel, customer)
    columns = ["Date", "SKU_ID", "Region", "Customer_Name", "Sales_Channel",
               "Product_Family", "submission_units", "expected_units", "p10", "p50", "p90",
               "forecast_unit_price_usd", "revenue_usd", "method"]
    return Response(
        content=frame.reindex(columns=columns).to_csv(index=False),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="stocklens_forecast_filtered.csv"'},
    )


@app.get("/api/lifecycle")
def lifecycle(family: str | None = None, region: str | None = None,
              channel: str | None = None, customer: str | None = None) -> dict:
    master = _filter(_data("sku_master"), family)
    selected = master.loc[master["Lifecycle_Status"].ne("Active")]
    if region or channel or customer:
        keys = _filter(_data("test_keys"), family, None, region, channel, customer)["SKU_ID"].unique()
        selected = selected.loc[selected["SKU_ID"].isin(keys)]
    return {"rows": _records(selected[["SKU_ID", "Product_Family", "Lifecycle_Status",
                                       "Launch_Date", "EOL_Date", "Replaces_SKU"]].head(100))}


@app.get("/api/stockouts")
def stockouts(family: str | None = None, sku: str | None = None, region: str | None = None,
              channel: str | None = None, customer: str | None = None) -> dict:
    directory, _ = _run()
    frame = _data("stockouts")
    if family:
        frame = frame.merge(_data("sku_master")[["SKU_ID", "Product_Family"]], on="SKU_ID", how="left")
    frame = _filter(frame, family, sku, region)
    if (channel or customer) and not frame.empty:
        tx_keys = _filter(_data("clean_transactions"), family, sku, region, channel, customer)
        frame = frame.merge(tx_keys[["Date", "SKU_ID", "Region"]].drop_duplicates(),
                            on=["Date", "SKU_ID", "Region"], how="inner")
    inferred = _filter(_data("clean_history"), family, sku, region)
    inferred = inferred.loc[inferred["demand_state"].eq("inferred_stockout")]
    if (channel or customer) and not inferred.empty:
        tx_keys = _filter(_data("clean_transactions"), family, sku, region, channel, customer)
        inferred = inferred.merge(tx_keys[["Date", "SKU_ID", "Region"]].drop_duplicates(),
                                  on=["Date", "SKU_ID", "Region"], how="inner")
    detection_path = directory / "stockout_detection.json"
    detection = json.loads(detection_path.read_text(encoding="utf-8")) if detection_path.exists() else None
    return {"rows": _records(frame.sort_values("Date", ascending=False), 100),
            "count": len(frame),
            "requested_units": float(frame["Requested_Units"].sum()) if not frame.empty else 0,
            "lost_units": float(frame["Lost_Units"].sum()) if not frame.empty else 0,
            "inferred_count": len(inferred),
            "inferred_units_added": round(float((inferred["demand_units"] - inferred["shipped_units"]).sum()), 1),
            "inferred_rows": _records(inferred.reindex(columns=["Date", "SKU_ID", "Region", "shipped_units",
                                                        "demand_units", "prior_six_median"]).head(100)),
            "global_detection": detection}


@app.get("/api/drivers")
def drivers(family: str | None = None, sku: str | None = None, region: str | None = None,
            channel: str | None = None, customer: str | None = None) -> dict:
    directory, _ = _run()
    path = directory / "driver_results.json"
    if not any((family, sku, region, channel, customer)) and path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    if channel or customer:
        tx = _filter(_data("clean_transactions"), family, sku, region, channel, customer)
        if tx.empty:
            return {"status": "empty", "message": "No historical shipments match these filters."}
        master = _data("sku_master")[["SKU_ID", "Powertrain_Application"]]
        history = tx.merge(master, on="SKU_ID", how="left", validate="many_to_one")
        history["demand_units"] = history["Units_Sold"]
        history["lifecycle_state"] = "active"
        scope = "Historical shipments for the selected customer or channel"
    else:
        history = _filter(_data("clean_history"), family, sku, region)
        scope = "Stockout-adjusted demand for the selected products and regions"
    if history.empty:
        return {"status": "empty", "message": "No historical demand matches these filters."}
    result = analyze_drivers(history, _data("clean_macros"))
    result["scope"] = scope
    return result
