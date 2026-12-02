# Decision log

This file records data and model decisions as they are made. Each entry needs the source evidence, alternatives considered, chosen action, and effect on outputs.

## Initial decisions

- The official export key is (`Date`, `SKU_ID`, `Region`), verified unique across 58,219 supplied test rows.
- The modeling target is unconstrained demand at SKU-region-month grain. Customer and channel from the test file are forecast labels.
- A repeated `Record_ID` keeps its latest `Load_Timestamp`; raw files remain immutable.
- Four backtest origins are 2022-12, 2023-09, 2024-06, and 2025-03.
- Source-hashed run manifests, not manually copied counts, support dashboard and report claims.

## Pending data decisions

- Choose the final submission method from the full rerun after anomaly caps and launch-date resolution.
- Review whether the low-recall, conservative stockout detector should be widened after a labelled ledger improvement.

## Evidence-based resolutions

- BSS-018 has sales in at least two regions in each of February–May 2025, despite a June 2025 launch in the catalogue. The pipeline moves its resolved launch to February once four consecutive credible months exist. Backtest folds make this decision independently using only transactions available at their origin.
- The temporary surcharge event EV-027 is described as 6%. The observed median July/June 2022 SKU price change is 6.0% across 530 comparable SKUs. The pipeline records this measurement. Actual cleaned prices supply historical revenue; future January increases are approximate event assumptions (4.5% in 2027 and 4.0% in 2028).
- The independent stockout detector requires a positive shipment, a six-month prior median of at least 10 units, a drop to at most 55% of that median, and additional supply-event evidence before an inferred correction is made. Only a drop to at most 40% with that event evidence is corrected, to 90% of the prior median. In the first measured run it detected 29.1% of 4,981 testable recorded stockouts and inferred 172 unrecorded months, adding 4,469 units. The 13,493 unlabeled drop candidates are an upper bound on false positives because the ledger is incomplete. Inferred months are downweighted for training and excluded from backtest scoring.
- A high one-off observation remains in the published demand history, while the model input is capped at three times the series median and receives a 0.25 training weight. This prevents a seasonal baseline from blindly repeating isolated spikes.
- On the first full run, simple rounding differed from unrounded total demand by 0.0011%; controlled rounding was therefore not used. The rerun records the new measured gap in its manifest.
- Filtered portfolio P10/P90 and cumulative procurement P90 use a transparent correlated-shock scenario with 20% global, 30% family-region, and 50% independent residual variance. These weights are assumptions, and portfolio coverage has not been independently validated.
