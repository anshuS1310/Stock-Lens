# StockLens data contract

## Source grain

- `train.csv`: raw transaction record identified by `Record_ID`; `Date` is authoritative.
- `test.csv`: exactly one requested forecast per (`Date`, `SKU_ID`, `Region`).
- `sku_master.csv`: one product per `SKU_ID` after identifier normalization.
- `inventory_stockouts.csv`: observed supply shortfall per month, SKU, and region.
- `macro_indicators.csv`: one indicator row per month after cleaning.
- `events_calendar.csv`: dated events with scope and free-text description.

## Published grain

| Artifact | Key | Required fields |
| --- | --- | --- |
| `clean_transactions.parquet` | `Record_ID` | Date, SKU_ID, Region, Customer_Name, Sales_Channel, Units_Sold, Unit_Price_USD, Revenue_USD, source_row, original values |
| `clean_history.parquet` | Date, SKU_ID, Region | Product_Family, shipped_units, demand_units, model_target, demand_state, correction_confidence, lifecycle_state, score_eligible, training_eligible |
| `quality_issues.parquet` | issue_id | source_file, source_row, issue_type, field, original_value, corrected_value, action, confidence |
| `quality_summary.json` | source_file, issue_type | affected_rows, before_count, after_count, action |
| `anomaly_register.parquet` | anomaly_id | Date, SKU_ID, Region, observed_units, expected_units, adjusted_units, anomaly_type, evidence, action, confidence |
| `backtest_predictions.parquet` | origin, Date, SKU_ID, Region, method | horizon, actual_units, forecast_units, score_eligible, exclusion_reason, Product_Family, intermittency_class |
| `forecast.parquet` | Date, SKU_ID, Region | Customer_Name, Sales_Channel, Product_Family, submission_units, expected_units, p10, p50, p90, revenue_usd, method |
| `submission.csv` | Date, SKU_ID, Region | Units_Sold_Forecast; exactly the test key set, non-negative integers |

The run also publishes `driver_results.json`, `price_diagnostics.json`, and `stockout_detection.json`. The forecast API calculates filtered portfolio bands and cumulative P90 from the bottom-level forecast; these scenario bands are not sums of row-level quantiles.

Every published run also includes `manifest.json` with source hashes, parameters, output paths, row counts, and gate results. The API opens the latest successful manifest only.

## Dashboard dependencies

- Overview: clean_history, forecast, test metadata.
- Data health: quality_summary and quality_issues; global source scope.
- Demand explorer: clean_transactions, clean_history, sku_master.
- Anomaly monitor: anomaly_register and clean_history.
- Forecast and accuracy: forecast and backtest_predictions at key and horizon grain.
- Driver, lifecycle, stockout, and procurement views: driver_results, sku_master, stockout_summary, forecast.

## Non-negotiable rules

1. A recorded zero is never converted to a missing value. A missing row is never silently assumed to be zero.
2. Customer and channel are attached to the forecast from test metadata; the model target is combined SKU-region demand.
3. Forecasts before a resolved launch or after a resolved EOL are zero. Resolved dates outrank lifecycle labels.
4. Backtest features and inferred historical demand are computed only from information available by each origin.
5. Dashboard point totals are sums of the selected bottom-level forecast column, with clear distinction between submission and expected units if they differ.
