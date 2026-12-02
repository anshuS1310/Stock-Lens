# StockLens

StockLens is a local demand forecasting and planning control tower. It cleans the supplied sales, catalogue, macro, event, and stockout files; builds monthly unconstrained demand; compares forecasts at four rolling origins; exports one prediction for every supplied test key; and serves an interactive dashboard.

## Requirements

- Python 3.12 and [uv](https://docs.astral.sh/uv/)
- Node.js 24 and [pnpm](https://pnpm.io/installation) 11
- Roughly 8 GB RAM and several GB of free disk space for dependencies, model training, and run artifacts
- The seven supplied CSVs in `data/` with their original filenames

No API keys, cloud account, database, or paid service is required. Source CSVs are read locally and are never overwritten.

## Run on Windows PowerShell

From the repository root:

```powershell
uv sync --extra dev
pnpm --dir apps/web install --frozen-lockfile
uv run stocklens profile
uv run stocklens run
```

The full run fits two LightGBM models at each of four backtest origins and once on all available history. On a laptop it can take several minutes. For a faster working dashboard while the full run is pending, use `uv run stocklens run --baseline-only`. A later full run atomically becomes the dashboard's current validated run.

In two PowerShell windows, start the API and web app:

```powershell
uv run stocklens serve --root . --host 127.0.0.1 --port 8000
```

```powershell
pnpm --dir apps/web dev
```

Open [http://localhost:3000](http://localhost:3000). Run both commands from the repository root. The default API URL is `http://127.0.0.1:8000`; set `NEXT_PUBLIC_STOCKLENS_API_URL` before starting the web app if needed.

## Outputs and checks

Each run writes `outputs/runs/<UTC run id>/` with source hashes, cleaning and anomaly registers, histories, macro and driver diagnostics, backtest predictions, final forecast, model files, and `submission.csv`. `outputs/current_manifest.json` points to the most recent run only after the submission validation gate passes. The CSV retains the exact order and keys of `data/test.csv`, has 58,219 rows for the provided dataset, and contains non-negative integer predictions.

```powershell
uv run pytest -q
pnpm --dir apps/web lint
pnpm --dir apps/web build
```

## Reading the numbers

- `submission_units` is the selected, rounded point forecast. `expected_units` is the global mean model output used as an additional planning reference. The selected method is published in `model_selection.json` and the run manifest.
- Historical `demand_units` equals shipments except where a valid stockout ledger row supplies requested units or a conservative, supply-event-backed correction is made. Inferred stockouts are excluded from backtest scoring.
- Row-level P10/P50/P90 bands use residuals from the selected method's backtests. Filtered portfolio bands and the procurement worksheet use an explicit correlated-shock scenario rather than summing row quantiles. Their coverage is not independently validated; the assumptions appear in the API and dashboard.
- Customer and channel filters show shipment history at those grains. The forecast remains at SKU-region-month grain and uses customer/channel labels supplied by `test.csv`.
- Future revenue uses the last cleaned SKU price plus approximate January changes stated in the event calendar. No unstated price increases are added.
- Validation windows overlap, so the four backtest scores are not independent evidence. Macro associations are descriptive and do not establish causality.

See the [data contract](docs/data-contract.md), [decision log](docs/decision-log.md), and [model card](docs/model-card.md) for definitions, resolution rules, validation, and limitations.

## GitHub and deployment

The repository is prepared for GitHub and a split deployment: the Next.js dashboard can run on Vercel, while the Python API and generated validated artifacts run in the Docker image built by Render. See [deployment.md](docs/deployment.md) for the exact upload commands, environment variables, and platform settings. No API keys are required for the application itself.
