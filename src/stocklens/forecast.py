"""Baselines, cold-start routing, backtest metrics, and export policy."""

from __future__ import annotations

import re

import numpy as np
import pandas as pd

from stocklens.contracts import KEY_COLUMNS, SUBMISSION_COLUMNS, validate_submission


def _period(value: str) -> pd.Period:
    return pd.Period(value, freq="M")


def _recent(values: dict[str, float], cutoff: str, width: int = 6) -> float:
    months = [str(_period(cutoff) - step) for step in range(width)]
    available = [values[month] for month in months if month in values and np.isfinite(values[month])]
    return float(np.mean(available)) if available else float("nan")


def _seasonal(values: dict[str, float], target: str, recent: float) -> float:
    previous = str(_period(target) - 12)
    previous_two = str(_period(target) - 24)
    if previous in values and np.isfinite(values[previous]):
        return float(values[previous])
    if previous_two in values and np.isfinite(values[previous_two]):
        return float(values[previous_two])
    return recent


def _intermittent(values: dict[str, float], cutoff: str) -> float:
    last24 = [values.get(str(_period(cutoff) - step), np.nan) for step in range(24)]
    valid = np.asarray([value for value in last24 if np.isfinite(value)])
    if len(valid) == 0:
        return float("nan")
    positives = valid[valid > 0]
    return float(len(positives) / len(valid) * positives.mean()) if len(positives) else 0.0


def peer_levels(history: pd.DataFrame, cutoff: str) -> pd.DataFrame:
    recent_start = str(_period(cutoff) - 11)
    active = history.loc[
        history["Date"].between(recent_start, cutoff)
        & history["lifecycle_state"].eq("active")
        & history["model_target"].notna()
    ]
    pair = active.groupby(["SKU_ID", "Region", "Product_Family", "Size_Class",
                           "Powertrain_Application"], dropna=False, as_index=False)["model_target"].mean()
    return pair.rename(columns={"model_target": "peer_level"})


def _fallback_level(
    sku_id: str, region: str, info: pd.Series, levels: pd.DataFrame,
    own_values: dict[str, float], all_values: dict[tuple[str, str], dict[str, float]], cutoff: str,
) -> tuple[float, str]:
    own = _recent(own_values, cutoff, 12)
    if np.isfinite(own):
        return own, "own_recent"
    predecessor = str(info.get("Replaces_SKU", "") or "")
    if predecessor:
        pred = _recent(all_values.get((predecessor, region), {}), cutoff, 12)
        if np.isfinite(pred):
            return pred, "predecessor_same_region"
    family = info.get("Product_Family")
    application = info.get("Powertrain_Application")
    size = info.get("Size_Class")
    region_peers = levels.loc[(levels["Region"] == region) & (levels["Product_Family"] == family)
                              & (levels["SKU_ID"] != sku_id)]
    for mask, method in (
        ((region_peers["Size_Class"] == size) &
         (region_peers["Powertrain_Application"] == application), "peer_same_size_powertrain_region"),
        (region_peers["Powertrain_Application"] == application, "peer_same_powertrain_region"),
        (pd.Series(True, index=region_peers.index), "peer_family_region"),
    ):
        values = region_peers.loc[mask, "peer_level"]
        if not values.empty:
            return float(values.median()), method
    same_family = levels.loc[levels["Product_Family"] == family, "peer_level"]
    if not same_family.empty:
        return float(same_family.median()), "peer_family_other_region"
    return 0.0, "zero_fallback"


def baseline_forecasts(
    history: pd.DataFrame, keys: pd.DataFrame, master: pd.DataFrame, cutoff: str,
) -> pd.DataFrame:
    """Forecast exact requested keys using two baselines and intermittent routing."""
    keys = keys.copy()
    keys["SKU_ID"] = keys["SKU_ID"].astype(str)
    past = history.loc[history["Date"].le(cutoff)].copy()
    all_values = {
        pair: {date: float(value) for date, value in zip(group["Date"], group["model_target"])
               if pd.notna(value)}
        for pair, group in past.groupby(["SKU_ID", "Region"], sort=False)
    }
    levels = peer_levels(past, cutoff)
    master_lookup = master.set_index("SKU_ID")
    results: list[dict] = []
    for (sku_id, region), requested in keys.groupby(["SKU_ID", "Region"], sort=False):
        if sku_id not in master_lookup.index:
            raise ValueError(f"Test SKU {sku_id} is absent from the master")
        info = master_lookup.loc[sku_id]
        own_values = all_values.get((sku_id, region), {})
        fallback, fallback_method = _fallback_level(sku_id, region, info, levels,
                                                     own_values, all_values, cutoff)
        recent = _recent(own_values, cutoff)
        if not np.isfinite(recent):
            recent = fallback
        intermittent = _intermittent(own_values, cutoff)
        positive = np.asarray([value for value in own_values.values() if value > 0])
        zero_share = (sum(value == 0 for value in own_values.values()) /
                      max(len(own_values), 1))
        is_sparse = zero_share > 0.35 or (len(positive) > 0 and len(own_values) < 12)
        dates = sorted(requested["Date"].tolist())
        seasonal_path = dict(own_values)
        for date in dates:
            launch = info.get("Launch_Date")
            eol = info.get("EOL_Date")
            outside = (pd.notna(launch) and date < str(launch)) or (
                pd.notna(eol) and date > str(eol))
            seasonal = max(0.0, _seasonal(seasonal_path, date, recent))
            seasonal_path[date] = seasonal
            moving = max(0.0, recent)
            sparse = max(0.0, intermittent) if np.isfinite(intermittent) else moving
            if fallback_method != "own_recent" and len(own_values) < 6:
                # Cold starts take several months to reach the donor product's level.
                age = max(0, (_period(date) - _period(str(launch))).n) if pd.notna(launch) else 12
                ramp = min(1.0, max(0.0, (age + 1) / 6))
                seasonal = max(seasonal, fallback * ramp)
                moving = fallback * ramp
                sparse = fallback * ramp
            if outside:
                seasonal = moving = sparse = 0.0
            selected = sparse if is_sparse else 0.5 * seasonal + 0.5 * moving
            results.append({
                "Date": date, "SKU_ID": sku_id, "Region": region,
                "seasonal_naive": seasonal, "recent_average": moving,
                "intermittent": sparse, "baseline_expected": max(0.0, selected),
                "baseline_method": "intermittent" if is_sparse else "seasonal_recent_blend",
                "fallback_method": fallback_method,
                "intermittency_class": "intermittent" if is_sparse else "smooth",
                "history_months": len(own_values),
            })
    result = pd.DataFrame(results)
    return keys[KEY_COLUMNS].merge(result, on=KEY_COLUMNS, how="left", validate="one_to_one")


def price_path(tx: pd.DataFrame, forecast: pd.DataFrame, events: pd.DataFrame, cutoff: str) -> pd.Series:
    """Last clean SKU price plus mapped future January changes; no unknown increases."""
    latest = tx.loc[tx["Date"].le(cutoff) & tx["Unit_Price_USD"].gt(0)].copy()
    latest = latest.sort_values(["SKU_ID", "Date", "source_row"])
    base = latest.groupby("SKU_ID")["Unit_Price_USD"].last()
    changes: dict[str, float] = {}
    for row in events.itertuples(index=False):
        if row.Event_Type != "Price Change" or str(row.Start_Month) <= cutoff:
            continue
        match = re.search(r"about\s+(\d+(?:\.\d+)?)%", row.Description, flags=re.IGNORECASE)
        if match and str(row.Start_Month).endswith("-01"):
            changes[str(row.Start_Month)] = float(match.group(1)) / 100.0
    prices = []
    for row in forecast.itertuples(index=False):
        price = float(base.get(row.SKU_ID, np.nan))
        if not np.isfinite(price):
            price = float(latest.loc[latest["Product_Family"] == row.Product_Family,
                                     "Unit_Price_USD"].median()) if "Product_Family" in forecast else 0.0
        for january in sorted(changes):
            if january <= row.Date:
                price *= 1 + changes[january]
        prices.append(round(price, 2) if np.isfinite(price) else 0.0)
    return pd.Series(prices, index=forecast.index, name="forecast_unit_price_usd")


def price_diagnostics(tx: pd.DataFrame, events: pd.DataFrame, cutoff: str) -> dict:
    """Measure temporary surcharges and state future revenue assumptions."""
    measured = []
    for event in events.itertuples(index=False):
        if "surcharge" not in str(event.Description).lower() or event.Start_Month > cutoff:
            continue
        previous = str(_period(event.Start_Month) - 1)
        prices = tx.loc[tx["Date"].isin([previous, event.Start_Month]) & tx["Unit_Price_USD"].gt(0)]
        wide = prices.groupby(["SKU_ID", "Date"])["Unit_Price_USD"].median().unstack()
        if previous not in wide or event.Start_Month not in wide:
            continue
        ratios = (wide[event.Start_Month] / wide[previous] - 1).replace([np.inf, -np.inf], np.nan).dropna()
        measured.append({"event_id": event.Event_ID, "start": event.Start_Month,
                         "end": event.End_Month, "description": event.Description,
                         "sku_comparisons": len(ratios),
                         "median_price_change_pct": round(float(ratios.median() * 100), 3)})
    future_changes = []
    for event in events.itertuples(index=False):
        if event.Event_Type != "Price Change" or event.Start_Month <= cutoff:
            continue
        match = re.search(r"about\s+(\d+(?:\.\d+)?)%", event.Description, flags=re.IGNORECASE)
        if match and event.Start_Month.endswith("-01"):
            future_changes.append({"month": event.Start_Month,
                                   "assumed_change_pct": float(match.group(1)),
                                   "source_event_id": event.Event_ID,
                                   "precision": "approximate_event_assumption"})
    return {"historical_surcharges": measured, "future_january_changes": future_changes,
            "policy": "Last cleaned SKU price is held constant except for future January changes stated approximately in the event calendar. No other price increases are assumed."}


def controlled_round(forecast: pd.DataFrame, value_column: str) -> pd.Series:
    """Largest-remainder integer rounding within month-family-region groups."""
    values = forecast[value_column].fillna(0).clip(lower=0).to_numpy(dtype=float)
    floors = np.floor(values).astype(np.int64)
    result = floors.copy()
    groups = forecast.groupby(["Date", "Product_Family", "Region"], sort=False).indices
    for indexes in groups.values():
        indexes = np.asarray(indexes, dtype=int)
        needed = int(np.rint(values[indexes].sum())) - int(floors[indexes].sum())
        if needed <= 0:
            continue
        fractions = values[indexes] - floors[indexes]
        order = np.lexsort((forecast.iloc[indexes]["SKU_ID"].to_numpy(), -fractions))
        result[indexes[order[:needed]]] += 1
    return pd.Series(result, index=forecast.index)


def finalize_forecast(
    test: pd.DataFrame, baseline: pd.DataFrame, master: pd.DataFrame,
    tx: pd.DataFrame, events: pd.DataFrame, cutoff: str,
) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    forecast = test[KEY_COLUMNS + ["Customer_Name", "Sales_Channel"]].merge(
        baseline, on=KEY_COLUMNS, how="left", validate="one_to_one")
    forecast = forecast.merge(master[["SKU_ID", "Product_Family", "Business_Unit",
                                      "Powertrain_Application", "Launch_Date", "EOL_Date"]],
                              on="SKU_ID", how="left", validate="many_to_one")
    forecast["expected_units"] = forecast.get("global_mean", forecast["baseline_expected"]).fillna(forecast["baseline_expected"]).fillna(0).clip(lower=0)
    forecast["point_units"] = forecast.get("selected_point", forecast["baseline_expected"]).fillna(forecast["baseline_expected"]).fillna(0).clip(lower=0)
    forecast["p50"] = forecast.get("global_median", forecast["point_units"]).fillna(forecast["point_units"]).fillna(0).clip(lower=0)
    forecast["p10"] = np.maximum(0, forecast["expected_units"] * 0.65)
    forecast["p90"] = forecast["expected_units"] * 1.45
    forecast["method"] = forecast.get("selected_method", forecast["baseline_method"]).fillna("zero_fallback")
    simple = np.rint(forecast["point_units"].to_numpy()).astype(np.int64)
    controlled = controlled_round(forecast, "point_units")
    total = max(float(forecast["point_units"].sum()), 1)
    difference = abs(int(simple.sum()) - float(forecast["point_units"].sum())) / total
    forecast["submission_units"] = controlled if difference > 0.001 else simple
    forecast["forecast_unit_price_usd"] = price_path(tx, forecast, events, cutoff)
    forecast["revenue_usd"] = (forecast["submission_units"] * forecast["forecast_unit_price_usd"]).round(2)
    submission = forecast[KEY_COLUMNS + ["submission_units"]].rename(
        columns={"submission_units": "Units_Sold_Forecast"})[SUBMISSION_COLUMNS]
    gate = validate_submission(submission, test)
    outside = ((forecast["Launch_Date"].notna() & forecast["Date"].lt(forecast["Launch_Date"]))
               | (forecast["EOL_Date"].notna() & forecast["Date"].gt(forecast["EOL_Date"])))
    if forecast.loc[outside, "submission_units"].ne(0).any():
        raise ValueError("Forecast contains non-zero units outside resolved lifecycle dates")
    gate.update({"simple_rounding_relative_gap": round(difference, 6),
                 "controlled_rounding_used": difference > 0.001,
                 "outside_lifecycle_rows": int(outside.sum()),
                 "nonzero_outside_lifecycle": 0})
    return forecast, submission, gate


def metrics(actual: pd.Series, predicted: pd.Series) -> dict[str, float | int]:
    valid = actual.notna() & predicted.notna()
    a = actual.loc[valid].to_numpy(dtype=float)
    p = predicted.loc[valid].to_numpy(dtype=float)
    denominator = max(float(a.sum()), 1.0)
    return {"rows": len(a), "wape": round(float(np.abs(a - p).sum() / denominator), 6),
            "bias": round(float((p - a).sum() / denominator), 6)}
