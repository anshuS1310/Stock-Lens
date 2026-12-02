"""Versioned, reproducible StockLens pipeline entry point."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from stocklens.contracts import HISTORY_END, KEY_COLUMNS, SOURCE_FILES, Paths
from stocklens.data import (
    Audit,
    build_history,
    clean_macros,
    clean_transactions,
    prepare_reference,
    read_sources,
    resolve_master_dates,
)
from stocklens.drivers import analyze_drivers
from stocklens.forecast import baseline_forecasts, finalize_forecast, price_diagnostics
from stocklens.model import (
    calibrate_ranges,
    fit_models,
    predict_models,
    range_diagnostics,
    rolling_backtest,
    score_methods,
    select_method,
)


def _write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, default=str), encoding="utf-8")


def source_profile(raw: dict[str, pd.DataFrame], data_dir: Path) -> dict:
    result = {}
    for name in SOURCE_FILES:
        frame = raw[name]
        digest = hashlib.sha256()
        with (data_dir / name).open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        result[name] = {
            "rows": len(frame), "columns": list(frame.columns),
            "blank_by_column": {column: int(frame[column].astype(str).str.strip().eq("").sum())
                                for column in frame.columns},
            "sha256": digest.hexdigest(),
        }
    train = raw["train.csv"]
    test = raw["test.csv"]
    result["key_checks"] = {
        "test_rows": len(test),
        "test_unique_date_sku_region": int(test[["Date", "SKU_ID", "Region"]].drop_duplicates().shape[0]),
        "test_sku_region_pairs": int(test[["SKU_ID", "Region"]].drop_duplicates().shape[0]),
        "duplicate_record_id_extra_copies": int(train["Record_ID"].duplicated().sum()),
    }
    return result


def run_pipeline(root: Path, baseline_only: bool = False) -> Path:
    paths = Paths(root)
    print("[StockLens] Reading and profiling source files", flush=True)
    raw = read_sources(paths.data)
    profile = source_profile(raw, paths.data)
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    run_dir = paths.outputs / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    _write_json(run_dir / "source_profile.json", profile)
    audit = Audit()
    print("[StockLens] Cleaning transactions and reconstructing demand", flush=True)
    source_master, test, events = prepare_reference(raw, audit)
    tx = clean_transactions(raw, source_master, test, audit, cutoff=HISTORY_END)
    master = resolve_master_dates(source_master, tx, audit, HISTORY_END)
    macros = clean_macros(raw["macro_indicators.csv"], audit)
    history, anomalies, stockouts = build_history(
        tx, master, test, raw["inventory_stockouts.csv"], events, audit, HISTORY_END
    )
    _write_json(run_dir / "driver_results.json", analyze_drivers(history, macros))
    _write_json(run_dir / "price_diagnostics.json", price_diagnostics(tx, events, HISTORY_END))
    known = history["demand_state"].eq("logged_stockout") & history["stockout_drop_ratio"].notna()
    unlabeled = history["demand_state"].isin(["observed", "inferred_stockout"])
    _write_json(run_dir / "stockout_detection.json", {
        "known_recorded_cases_testable": int(known.sum()),
        "known_recorded_cases_flagged": int((known & history["stockout_candidate"]).sum()),
        "recorded_case_recall": (float((known & history["stockout_candidate"]).sum() / known.sum())
                                 if known.any() else None),
        "unlabeled_observed_months": int(unlabeled.sum()),
        "unlabeled_candidates": int((unlabeled & history["stockout_candidate"]).sum()),
        "inferred_stockout_months": int(history["demand_state"].eq("inferred_stockout").sum()),
        "inferred_units_added": round(float((history.loc[history["demand_state"].eq("inferred_stockout"), "demand_units"]
                                            - history.loc[history["demand_state"].eq("inferred_stockout"), "shipped_units"]).sum()), 1),
        "interpretation": "Recall is measured only on recorded stockouts with a usable prior median. Unlabeled candidate rate is an upper bound on false positives because the ledger is incomplete.",
    })
    future = test[["Date", "SKU_ID", "Region"]].copy()
    baseline = baseline_forecasts(history, future, master, HISTORY_END)
    backtest = pd.DataFrame()
    scores: list[dict] = []
    selection = {"selected_method": "baseline", "reason": "Provisional baseline run"}
    fold_status: list[dict] = []
    if not baseline_only:
        print("[StockLens] Rolling-origin backtests and model selection", flush=True)
        backtest, fold_status = rolling_backtest(raw, source_master, test, events, history)
        scores = score_methods(backtest)
        selection = select_method(scores, backtest)
        models = fit_models(history, master, macros.loc[macros["Date"].le(HISTORY_END)], HISTORY_END)
        print("[StockLens] Predicting all requested test keys", flush=True)
        modeled = predict_models(models, history, future, master, macros, HISTORY_END, final=True)
        baseline = baseline.merge(modeled, on=KEY_COLUMNS, how="left", validate="one_to_one")
        cold = baseline["history_months"].lt(6)
        baseline.loc[cold, "global_mean"] = baseline.loc[cold, "baseline_expected"]
        baseline.loc[cold, "global_median"] = baseline.loc[cold, "baseline_expected"]
        selected = selection["selected_method"]
        baseline["selected_point"] = baseline[
            {"baseline": "baseline_expected"}.get(selected, selected)
        ]
        baseline["selected_method"] = selected
        models[0].booster_.save_model(str(run_dir / "global_mean.txt"))
        models[1].booster_.save_model(str(run_dir / "global_median.txt"))
    forecast, submission, gate = finalize_forecast(test, baseline, master, tx, events, HISTORY_END)
    if not baseline_only:
        forecast["horizon"] = (forecast["Date"].str[:4].astype(int) * 12
                               + forecast["Date"].str[5:7].astype(int)) - (2026 * 12 + 10)
        forecast = calibrate_ranges(forecast, backtest, selection["selected_method"])
        _write_json(run_dir / "backtest_scores.json", scores)
        _write_json(run_dir / "model_selection.json", selection)
        _write_json(run_dir / "backtest_fold_status.json", fold_status)
        _write_json(run_dir / "range_diagnostics.json", range_diagnostics(backtest, selection["selected_method"]))

    frames = {
        "clean_transactions": tx, "clean_history": history,
        "clean_macros": macros, "sku_master": master, "test_keys": test,
        "events": events, "stockouts": stockouts,
        "quality_issues": audit.frame(), "anomaly_register": anomalies,
        "baseline_forecasts": baseline, "forecast": forecast,
    }
    if not baseline_only:
        frames["backtest_predictions"] = backtest
    for name, frame in frames.items():
        frame.to_parquet(run_dir / f"{name}.parquet", index=False)
    submission.to_csv(run_dir / "submission.csv", index=False)
    _write_json(run_dir / "quality_summary.json", {
        "issues": audit.summary(),
        "raw_rows": {name: data["rows"] for name, data in profile.items() if isinstance(data, dict) and "rows" in data},
        "clean_transaction_rows": len(tx),
        "clean_history_rows": len(history),
        "unresolved_revenue_mismatches": int(tx["unresolved_revenue_mismatch"].sum()),
    })
    manifest = {
        "run_id": run_id, "created_utc": datetime.now(UTC).isoformat(),
        "status": "baseline_complete" if baseline_only else "complete",
        "history_through": HISTORY_END,
        "source_hashes": {name: value["sha256"] for name, value in profile.items() if "sha256" in value},
        "artifacts": {name: f"{name}.parquet" for name in frames},
        "driver_results": "driver_results.json",
        "price_diagnostics": "price_diagnostics.json",
        "stockout_detection": "stockout_detection.json",
        **({"range_diagnostics": "range_diagnostics.json"} if not baseline_only else {}),
        "submission": "submission.csv", "validation": gate,
        "row_counts": {name: len(frame) for name, frame in frames.items()},
        "notes": ["Forecast is a baseline until rolling-origin model selection is complete."]
                 if baseline_only else [selection["reason"],
                                        "Backtest validation windows overlap; fold scores are not independent."],
        "model_selection": selection,
    }
    _write_json(run_dir / "manifest.json", manifest)
    _write_json(paths.outputs / "current_manifest.json", {"run_id": run_id,
                                                            "manifest": f"runs/{run_id}/manifest.json"})
    print("[StockLens] Validated run published", flush=True)
    return run_dir


def load_current_run(root: Path) -> tuple[Path, dict]:
    current = Paths(root).outputs / "current_manifest.json"
    if not current.is_file():
        raise FileNotFoundError("No completed pipeline run. Run `stocklens run` first.")
    pointer = json.loads(current.read_text(encoding="utf-8"))
    manifest_path = Paths(root).outputs / pointer["manifest"]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest["status"] not in ("baseline_complete", "complete") or not manifest["validation"]["valid"]:
        raise RuntimeError("Latest run is not validated")
    return manifest_path.parent, manifest
