"""Origin-aware global demand models and rolling backtests."""

from __future__ import annotations

import lightgbm as lgb
import numpy as np
import pandas as pd

from stocklens.contracts import BACKTEST_ORIGINS, KEY_COLUMNS
from stocklens.data import (
    Audit,
    build_history,
    clean_macros,
    clean_transactions,
    resolve_master_dates,
)
from stocklens.forecast import baseline_forecasts

NUMERIC_FEATURES = [
    "horizon", "target_month", "target_year", "month_sin", "month_cos",
    "lag_1", "lag_3", "lag_6", "lag_12", "rolling_3", "rolling_6", "rolling_12",
    "rolling_std_12", "zero_share_12", "history_months", "recent_trend",
    "age_months", "months_to_eol", "future_january_price_change",
]
CATEGORICAL_FEATURES = ["SKU_ID", "Region", "Product_Family", "Size_Class", "Powertrain_Application"]
MACRO_COLUMNS = [
    "ISM_Manufacturing_PMI", "Auto_Production_YoY_Pct", "Vehicle_Inventory_Days",
    "Raw_Material_Cost_Index", "New_Vehicle_Orders_Index", "Industrial_Util_Rate_Pct",
    "Fuel_Price_Index", "EV_Adoption_Index",
]
FEATURES = NUMERIC_FEATURES + [f"macro_{name}" for name in MACRO_COLUMNS] + CATEGORICAL_FEATURES


def _ordinal(value: str) -> int:
    return int(value[:4]) * 12 + int(value[5:7])


def _month_before(origin: str, offset: int) -> str:
    return str(pd.Period(origin, freq="M") - offset)


def make_features(
    history: pd.DataFrame, keys: pd.DataFrame, master: pd.DataFrame,
    macros: pd.DataFrame, origin: str, final: bool = False,
) -> pd.DataFrame:
    """Direct-horizon features; every demand and macro value is at or before origin."""
    past = history.loc[history["Date"].le(origin), KEY_COLUMNS + ["model_target"]]
    wide = past.pivot_table(index=["SKU_ID", "Region"], columns="Date", values="model_target",
                            aggfunc="first", dropna=False)
    features = pd.DataFrame(index=wide.index)
    for lag in (1, 3, 6, 12):
        features[f"lag_{lag}"] = wide.get(_month_before(origin, lag - 1))
    for length in (3, 6, 12):
        columns = [_month_before(origin, step) for step in range(length)]
        window = wide.reindex(columns=columns)
        features[f"rolling_{length}"] = window.mean(axis=1)
        if length == 12:
            features["rolling_std_12"] = window.std(axis=1)
            features["zero_share_12"] = window.eq(0).sum(axis=1) / window.notna().sum(axis=1).clip(lower=1)
    features["history_months"] = wide.notna().sum(axis=1)
    features["recent_trend"] = features["rolling_3"] / features["rolling_12"].clip(lower=1)
    features = features.reset_index()
    result = keys[KEY_COLUMNS].merge(features, on=["SKU_ID", "Region"], how="left")
    result = result.merge(master[["SKU_ID", "Product_Family", "Size_Class",
                                  "Powertrain_Application", "Launch_Date", "EOL_Date"]],
                          on="SKU_ID", how="left", validate="many_to_one")
    result["horizon"] = result["Date"].map(_ordinal) - _ordinal(origin)
    result["target_month"] = result["Date"].str[-2:].astype(int)
    result["target_year"] = result["Date"].str[:4].astype(int)
    result["month_sin"] = np.sin(2 * np.pi * result["target_month"] / 12)
    result["month_cos"] = np.cos(2 * np.pi * result["target_month"] / 12)
    launch = result["Launch_Date"].map(lambda value: _ordinal(value) if isinstance(value, str) else np.nan)
    eol = result["EOL_Date"].map(lambda value: _ordinal(value) if isinstance(value, str) else np.nan)
    if not final:
        launch = launch.where(launch <= _ordinal(origin))
        eol = eol.where(eol <= _ordinal(origin))
    result["age_months"] = _ordinal(origin) - launch
    result["months_to_eol"] = eol - result["Date"].map(_ordinal)
    result["future_january_price_change"] = result["target_month"].eq(1).astype(int)
    latest_macro = macros.loc[macros["Date"].le(origin)].sort_values("Date").tail(1)
    for name in MACRO_COLUMNS:
        result[f"macro_{name}"] = (float(latest_macro[name].iloc[0])
                                    if not latest_macro.empty and name in latest_macro else np.nan)
    for name in CATEGORICAL_FEATURES:
        if name == "Region":
            categories = ["North America", "Europe", "Asia Pacific", "India", "Latin America",
                          "Middle East & Africa"]
        else:
            categories = sorted(set(master[name].dropna().astype(str))) if name in master else []
        result[name] = pd.Categorical(result[name], categories=categories)
    return result


def _training_origins(history: pd.DataFrame, cutoff: str) -> list[str]:
    start = pd.Period("2020-12", freq="M")
    latest = pd.Period(cutoff, freq="M") - 19
    origins = []
    while start <= latest:
        origins.append(str(start))
        start += 4
    return origins


def training_examples(
    history: pd.DataFrame, master: pd.DataFrame, macros: pd.DataFrame, cutoff: str,
) -> tuple[pd.DataFrame, pd.Series, pd.Series]:
    examples = []
    for origin in _training_origins(history, cutoff):
        end = str(pd.Period(origin, freq="M") + 19)
        future = history.loc[
            history["Date"].gt(origin) & history["Date"].le(end)
            & history["training_eligible"] & history["model_target"].notna()
            & history["lifecycle_state"].eq("active"),
            KEY_COLUMNS + ["model_target", "training_weight"],
        ].copy()
        if future.empty:
            continue
        if len(future) > 45_000:
            future = future.sample(45_000, random_state=2401)
        features = make_features(history, future[KEY_COLUMNS], master, macros, origin)
        features["target"] = future["model_target"].to_numpy()
        features["weight"] = future["training_weight"].fillna(1).to_numpy()
        examples.append(features)
    if not examples:
        raise ValueError(f"No model training examples available by {cutoff}")
    training = pd.concat(examples, ignore_index=True)
    return training[FEATURES], training["target"].clip(lower=0), training["weight"]


def fit_models(
    history: pd.DataFrame, master: pd.DataFrame, macros: pd.DataFrame, cutoff: str,
) -> tuple[lgb.LGBMRegressor, lgb.LGBMRegressor]:
    x, target, weights = training_examples(history, master, macros, cutoff)
    common = {"n_estimators": 220, "learning_rate": 0.045, "num_leaves": 31, "max_depth": 8,
              "min_child_samples": 80, "colsample_bytree": 0.85, "subsample": 0.85,
              "random_state": 2401, "n_jobs": 2, "verbosity": -1}
    mean = lgb.LGBMRegressor(objective="poisson", **common)
    mean.fit(x, target, sample_weight=weights, categorical_feature=CATEGORICAL_FEATURES)
    median = lgb.LGBMRegressor(objective="quantile", alpha=0.5, **common)
    median.fit(x, target, sample_weight=weights, categorical_feature=CATEGORICAL_FEATURES)
    return mean, median


def predict_models(
    models: tuple[lgb.LGBMRegressor, lgb.LGBMRegressor], history: pd.DataFrame,
    keys: pd.DataFrame, master: pd.DataFrame, macros: pd.DataFrame, origin: str,
    final: bool = False,
) -> pd.DataFrame:
    features = make_features(history, keys, master, macros, origin, final=final)
    result = keys[KEY_COLUMNS].copy().reset_index(drop=True)
    result["global_mean"] = np.maximum(0, models[0].predict(features[FEATURES]))
    result["global_median"] = np.maximum(0, models[1].predict(features[FEATURES]))
    dates = result["Date"]
    info = master.set_index("SKU_ID")
    launch = result["SKU_ID"].map(info["Launch_Date"])
    eol = result["SKU_ID"].map(info["EOL_Date"])
    outside = (launch.notna() & dates.lt(launch)) | (eol.notna() & dates.gt(eol))
    result.loc[outside, ["global_mean", "global_median"]] = 0
    return result


def rolling_backtest(
    raw: dict[str, pd.DataFrame], master: pd.DataFrame, test: pd.DataFrame,
    events: pd.DataFrame, full_history: pd.DataFrame,
) -> tuple[pd.DataFrame, list[dict]]:
    predictions = []
    fold_summaries = []
    for origin in BACKTEST_ORIGINS:
        print(f"[StockLens] Backtest origin {origin}", flush=True)
        audit = Audit(enabled=False)
        tx = clean_transactions(raw, master, test, audit, cutoff=origin)
        fold_master = resolve_master_dates(master, tx, audit, origin)
        unavailable = fold_master.loc[fold_master["Launch_Date"].notna()
                                      & fold_master["Launch_Date"].gt(origin), "SKU_ID"]
        fold_master.loc[fold_master["Launch_Date"].gt(origin), "Launch_Date"] = pd.NA
        fold_master.loc[fold_master["EOL_Date"].gt(origin), "EOL_Date"] = pd.NA
        history, _, _ = build_history(tx, fold_master, test, raw["inventory_stockouts.csv"],
                                      events, audit, origin)
        macros = clean_macros(raw["macro_indicators.csv"], audit, cutoff=origin)
        end = str(pd.Period(origin, freq="M") + 19)
        actual = full_history.loc[
            full_history["Date"].gt(origin) & full_history["Date"].le(end)
            & full_history["score_eligible"] & full_history["demand_units"].notna()
            & full_history["lifecycle_state"].eq("active")
            & ~full_history["SKU_ID"].isin(unavailable),
            KEY_COLUMNS + ["demand_units", "Product_Family"],
        ].copy()
        keys = actual[KEY_COLUMNS]
        baseline = baseline_forecasts(history, keys, fold_master, origin)
        baseline = baseline.merge(actual, on=KEY_COLUMNS, how="left")
        baseline["horizon"] = baseline["Date"].map(_ordinal) - _ordinal(origin)
        for name, column in (("seasonal_naive", "seasonal_naive"),
                             ("recent_average", "recent_average"),
                             ("intermittent", "intermittent"),
                             ("baseline", "baseline_expected")):
            part = baseline[KEY_COLUMNS + ["demand_units", "Product_Family", "horizon",
                                            "intermittency_class", column]].copy()
            part = part.rename(columns={"demand_units": "actual_units", column: "forecast_units"})
            part["method"] = name
            part["origin"] = origin
            part["score_eligible"] = True
            part["exclusion_reason"] = ""
            predictions.append(part)
        try:
            models = fit_models(history, fold_master, macros, origin)
            modeled = predict_models(models, history, keys, fold_master, macros, origin)
            modeled = modeled.merge(baseline[KEY_COLUMNS + ["demand_units", "Product_Family",
                                                           "horizon", "intermittency_class"]], on=KEY_COLUMNS)
            for name in ("global_mean", "global_median"):
                part = modeled[KEY_COLUMNS + ["demand_units", "Product_Family", "horizon",
                                                  "intermittency_class", name]].copy()
                part = part.rename(columns={"demand_units": "actual_units", name: "forecast_units"})
                part["method"] = name
                part["origin"] = origin
                part["score_eligible"] = True
                part["exclusion_reason"] = ""
                predictions.append(part)
            fold_summaries.append({"origin": origin, "model": "trained", "examples": len(keys),
                                   "unavailable_future_launch_skus": len(unavailable)})
        except ValueError as exc:
            fold_summaries.append({"origin": origin, "model": "unavailable", "reason": str(exc)})
    all_predictions = pd.concat(predictions, ignore_index=True)
    return all_predictions, fold_summaries


def score_methods(backtest: pd.DataFrame) -> list[dict]:
    scores = []
    for (origin, method), group in backtest.groupby(["origin", "method"]):
        actual = group["actual_units"].sum()
        scores.append({"origin": origin, "method": method, "rows": len(group),
                       "wape": float((group["actual_units"] - group["forecast_units"]).abs().sum()
                                     / max(actual, 1)),
                       "bias": float((group["forecast_units"] - group["actual_units"]).sum()
                                     / max(actual, 1))})
    return scores


def select_method(scores: list[dict], backtest: pd.DataFrame | None = None) -> dict:
    table = pd.DataFrame(scores)
    later = table.loc[table["origin"].isin(BACKTEST_ORIGINS[1:])]
    best_baseline = later.loc[later["method"].isin(["baseline", "seasonal_naive", "recent_average", "intermittent"])]
    baseline_name = best_baseline.groupby("method")["wape"].mean().idxmin()
    baseline_mean = float(best_baseline.loc[best_baseline["method"] == baseline_name, "wape"].mean())
    selected = baseline_name
    reason = "Best baseline on the later three origins"
    mean_rows = later.loc[later["method"] == "global_mean"]
    family_biases = {"global_mean": None, "global_median": None}
    if backtest is not None and not backtest.empty:
        for method in family_biases:
            model_rows = backtest.loc[backtest["origin"].isin(BACKTEST_ORIGINS[1:])
                                      & backtest["method"].eq(method)]
            if not model_rows.empty:
                by_family = model_rows.groupby("Product_Family")[
                    ["forecast_units", "actual_units"]].sum()
                family_biases[method] = float(((by_family["forecast_units"] - by_family["actual_units"])
                                               / by_family["actual_units"].clip(lower=1)).abs().max())
    if len(mean_rows) == 3:
        mean_wape = float(mean_rows["wape"].mean())
        wins = sum(mean_rows.set_index("origin")["wape"] < best_baseline.loc[
            best_baseline["method"] == baseline_name].set_index("origin")["wape"])
        if (baseline_mean - mean_wape >= 0.01 and wins >= 2
            and abs(float(mean_rows["bias"].mean())) <= 0.05
            and (family_biases["global_mean"] is None or family_biases["global_mean"] <= 0.08)):
            selected = "global_mean"
            reason = "Global mean improved later-origin WAPE by at least one point with acceptable bias"
            median_rows = later.loc[later["method"] == "global_median"]
            if len(median_rows) == 3 and (
                mean_wape - float(median_rows["wape"].mean()) >= 0.01
                and sum(median_rows.set_index("origin")["wape"] < mean_rows.set_index("origin")["wape"]) >= 2
                and abs(float(median_rows["bias"].mean())) <= 0.05
                and (family_biases["global_median"] is None or family_biases["global_median"] <= 0.08)
            ):
                selected = "global_median"
                reason = "Median point improved WAPE with acceptable bias; expected demand remains separate"
    return {"selected_method": selected, "reason": reason,
            "baseline_reference": baseline_name, "baseline_later_wape": baseline_mean,
            "global_mean_max_abs_family_bias": family_biases["global_mean"],
            "global_median_max_abs_family_bias": family_biases["global_median"],
            "global_mean_family_bias_limit": 0.08}


def calibrate_ranges(
    forecast: pd.DataFrame, backtest: pd.DataFrame, selected_method: str,
) -> pd.DataFrame:
    errors = backtest.loc[backtest["method"] == selected_method].copy()
    errors["residual"] = errors["actual_units"] - errors["forecast_units"]
    by_group = errors.groupby(["horizon", "intermittency_class"])["residual"].quantile([0.1, 0.5, 0.9]).unstack()
    global_quantiles = errors["residual"].quantile([0.1, 0.5, 0.9])
    result = forecast.copy()
    for quantile, column in ((0.1, "p10"), (0.5, "p50"), (0.9, "p90")):
        keys = pd.MultiIndex.from_frame(result[["horizon", "intermittency_class"]])
        offsets = by_group[quantile].reindex(keys).to_numpy()
        offsets = np.where(np.isfinite(offsets), offsets, global_quantiles[quantile])
        result[column] = np.maximum(0, result["point_units"].to_numpy() + offsets)
    cold = result["history_months"].fillna(0).lt(12)
    result.loc[cold, "p10"] *= 0.7
    result.loc[cold, "p90"] *= 1.35
    result["p10"] = np.minimum(result["p10"], result["p50"])
    result["p90"] = np.maximum(result["p90"], result["p50"])
    outside = ((result["Launch_Date"].notna() & result["Date"].lt(result["Launch_Date"]))
               | (result["EOL_Date"].notna() & result["Date"].gt(result["EOL_Date"])))
    result.loc[outside, ["p10", "p50", "p90"]] = 0.0
    return result


def range_diagnostics(backtest: pd.DataFrame, selected_method: str) -> dict:
    """Check interval coverage using residuals known by each later origin."""
    selected = backtest.loc[backtest["method"].eq(selected_method)].copy()
    selected["residual"] = selected["actual_units"] - selected["forecast_units"]
    folds = []
    for origin in sorted(selected["origin"].unique()):
        calibration = selected.loc[selected["origin"].lt(origin) & selected["Date"].le(origin)]
        holdout = selected.loc[selected["origin"].eq(origin)]
        if len(calibration) < 100 or holdout.empty:
            continue
        quantiles = calibration.groupby(["horizon", "intermittency_class"])["residual"].quantile(
            [0.1, 0.9]).unstack()
        global_q = calibration["residual"].quantile([0.1, 0.9])
        keys = pd.MultiIndex.from_frame(holdout[["horizon", "intermittency_class"]])
        lower_offset = quantiles[0.1].reindex(keys).fillna(global_q[0.1]).to_numpy()
        upper_offset = quantiles[0.9].reindex(keys).fillna(global_q[0.9]).to_numpy()
        lower = np.maximum(0, holdout["forecast_units"].to_numpy() + lower_offset)
        upper = np.maximum(lower, holdout["forecast_units"].to_numpy() + upper_offset)
        actual = holdout["actual_units"].to_numpy()
        folds.append({"origin": origin, "calibration_rows": len(calibration),
                      "validation_rows": len(holdout),
                      "p10_p90_coverage": round(float(((actual >= lower) & (actual <= upper)).mean()), 4),
                      "average_width_units": round(float((upper - lower).mean()), 2)})
    return {"selected_method": selected_method, "nominal_coverage": 0.8,
            "folds": folds,
            "caveat": "This checks the residual calibration before final cold-start widening and lifecycle clipping. Historical target windows overlap. Calibration uses only residuals known by each evaluated origin, but the folds are still not independent."}
