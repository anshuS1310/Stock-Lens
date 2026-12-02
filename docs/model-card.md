# StockLens model card

## Purpose and unit of prediction

The system predicts unconstrained monthly unit demand for each (`Date`, `SKU_ID`, `Region`) key in the supplied November 2026–May 2028 test file. It is designed to inform production and inventory planning. It does not forecast customer-level demand, actual constrained shipments, or causal effects of economic indicators.

## Inputs and training boundary

Training uses transactions through October 2026, a product catalogue, recorded stockouts, macro indicators available by each forecast origin, and dated events. The raw files remain immutable. Duplicate records, label variants, missing quantities, price/revenue mismatches, and lifecycle conflicts are handled by auditable rules. Recorded zeros stay zero; unknown missing rows remain explicit. Observed demand is retained for display; isolated high points are capped in `model_target` so the seasonal method does not mechanically repeat a one-off order.

At each backtest origin, transactions and demand reconstruction are rerun with that origin as the cutoff. Products launched after the origin are excluded from its scored validation set because the current catalogue cannot prove they were known then. Future launch and EOL dates are hidden from features. This avoids using present-day catalogue knowledge to score a historical decision.

## Candidate methods and selection

The candidates are seasonal naïve, six-month recent average, an intermittent-demand estimate, a routed blend, a LightGBM Poisson mean, and a LightGBM median. The global models use direct-horizon lags, rolling demand statistics, calendar, SKU, region, family, size, powertrain, lifecycle, and the latest origin-known macro values. Each model is fit on data available at its origin.

Four fixed origins are December 2022, September 2023, June 2024, and March 2025, each evaluated over as much of a 19-month horizon as the historical data allows. Selection uses the later three origins. A global model must beat the best baseline by at least one WAPE percentage point on average, win at least two origins, keep average signed bias within 5%, and keep each family's absolute aggregate bias within 8%. The exact selected method, scores, and reason are in the current run's `model_selection.json`, `backtest_scores.json`, and `manifest.json`. The first origin is diagnostic rather than decisive.

## Forecast and uncertainty

`submission_units` is the selected point method after non-negative integer rounding. `expected_units` remains the global mean as a separate planning reference. Resolved launch/EOL dates force zero outside a product's valid window. Cold starts first use a predecessor in the same region, then same-family peers matched by size and powertrain in the region, and then progressively broader family peers.

Row-level P10/P50/P90 use residual quantiles by horizon and intermittency class from the selected method's backtests. A separate `range_diagnostics.json` checks nominal 80% P10–P90 coverage using residuals known by each evaluated origin. Filtered portfolio ranges and the cumulative procurement P90 use an analytical correlated-shock scenario with 20% global, 30% family-region, and 50% independent residual variance. Those weights are explicit assumptions; portfolio coverage is not independently validated.

## Limitations

- Four 19-month validation windows overlap; their scores are not four independent replications.
- The stockout ledger is incomplete. The independent detector is conservative, and its unlabeled candidate rate is an upper bound on false positives. Inferred stockout months are downweighted for training and excluded from scoring.
- Customer and channel filters show shipment history. The forecast uses the single assignment label per test key and cannot allocate expected demand among customers.
- Future price increases are approximate event assumptions. Revenue is submitted units times the documented SKU price path.
- Macro lead/lag associations are descriptive. A large correlation, especially across economic regime changes, does not establish a causal driver.

Re-run `uv run stocklens run` from the repository root to reproduce all model outputs and validation gates from the supplied source files and locked dependencies.
