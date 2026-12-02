"""Portfolio uncertainty and cumulative demand calculations for planners."""

from __future__ import annotations

import numpy as np
import pandas as pd

Z90 = 1.2815515655446004
INDEPENDENT_SHARE = 0.5
FAMILY_REGION_SHARE = 0.3
GLOBAL_SHARE = 0.2


def aggregate_forecast(frame: pd.DataFrame) -> pd.DataFrame:
    """Aggregate calibrated row widths with explicit shared-shock assumptions.

    Summing row-level quantiles is invalid. This analytical Gaussian-factor model
    is a scenario approximation; the shared-shock weights are assumptions and
    portfolio coverage has not been independently validated.
    """
    columns = ["Date", "submission_units", "expected_units", "p10", "p50", "p90",
               "revenue_usd", "cumulative_p90"]
    if frame.empty:
        return pd.DataFrame(columns=columns)
    rows = frame.copy()
    rows["sigma"] = ((rows["p90"] - rows["p10"]).clip(lower=0) / (2 * Z90)).fillna(0)
    rows["sigma_squared"] = rows["sigma"] ** 2
    base = rows.groupby("Date", as_index=False)[
        ["submission_units", "expected_units", "revenue_usd", "sigma", "sigma_squared"]].sum()
    groups = rows.groupby(["Date", "Product_Family", "Region"], as_index=False)["sigma"].sum()
    group_sq = groups.assign(group_sigma_squared=groups["sigma"] ** 2).groupby("Date")["group_sigma_squared"].sum()
    base["group_sigma_squared"] = base["Date"].map(group_sq).fillna(0)
    variance = (INDEPENDENT_SHARE * base["sigma_squared"]
                + FAMILY_REGION_SHARE * base["group_sigma_squared"]
                + GLOBAL_SHARE * base["sigma"] ** 2)
    center = base["submission_units"].astype(float)
    width = Z90 * np.sqrt(variance)
    base["p10"] = np.maximum(0, center - width)
    base["p50"] = center
    base["p90"] = center + width

    # Family-region and global shocks persist over the lead-time window;
    # SKU-specific noise is independent between months.
    group_paths = groups.pivot_table(index="Date", columns=["Product_Family", "Region"],
                                     values="sigma", fill_value=0).sort_index().cumsum()
    cumulative_group_sq = group_paths.pow(2).sum(axis=1)
    base = base.sort_values("Date")
    cumulative_variance = (INDEPENDENT_SHARE * base["sigma_squared"].cumsum()
                           + FAMILY_REGION_SHARE * base["Date"].map(cumulative_group_sq).to_numpy()
                           + GLOBAL_SHARE * base["sigma"].cumsum() ** 2)
    base["cumulative_p90"] = base["submission_units"].cumsum() + Z90 * np.sqrt(cumulative_variance)
    return base[columns]
