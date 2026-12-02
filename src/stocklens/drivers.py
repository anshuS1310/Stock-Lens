"""Descriptive, historical-only macro and powertrain diagnostics."""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

from stocklens.model import MACRO_COLUMNS


def _correlation(left: pd.Series, right: pd.Series) -> tuple[float | None, int]:
    joined = pd.concat([left, right], axis=1).replace([np.inf, -np.inf], np.nan).dropna()
    if len(joined) < 18 or joined.iloc[:, 0].nunique() < 4 or joined.iloc[:, 1].nunique() < 4:
        return None, len(joined)
    value = float(spearmanr(joined.iloc[:, 0], joined.iloc[:, 1]).statistic)
    return (round(value, 3) if np.isfinite(value) else None), len(joined)


def analyze_drivers(history: pd.DataFrame, macros: pd.DataFrame) -> dict:
    """Compare macro lead/lag associations across two historical regimes.

    This uses only observed historical indicator values and never claims causality.
    """
    eligible = history.loc[
        history["Date"].le("2026-10") & history["lifecycle_state"].eq("active")
        & history["demand_units"].notna()
    ].copy()
    macro = macros.loc[macros["Date"].le("2026-10")].drop_duplicates("Date", keep="last")
    macro = macro.set_index("Date").sort_index()
    family_month = eligible.groupby(["Product_Family", "Date"], as_index=False)["demand_units"].sum()
    rows = []
    for family, group in family_month.groupby("Product_Family"):
        series = group.set_index("Date")["demand_units"].sort_index()
        demand_change = series.diff(12)
        for indicator in MACRO_COLUMNS:
            if indicator not in macro:
                continue
            signal = macro[indicator].diff(12)
            candidates = []
            for lag in range(7):
                shifted = signal.shift(lag)
                correlation, count = _correlation(demand_change, shifted)
                if correlation is not None:
                    candidates.append((lag, correlation, count))
            if not candidates:
                continue
            lag, overall, count = max(candidates, key=lambda item: abs(item[1]))
            shifted = signal.shift(lag)
            early, early_n = _correlation(demand_change.loc[:"2022-12"], shifted.loc[:"2022-12"])
            recent, recent_n = _correlation(demand_change.loc["2023-01":], shifted.loc["2023-01":])
            stable = (early is not None and recent is not None and early * recent > 0
                      and abs(early - recent) <= 0.25)
            rows.append({
                "family": family, "indicator": indicator, "best_lag_months": lag,
                "spearman_r": overall, "observations": count,
                "early_r": early, "early_observations": early_n,
                "recent_r": recent, "recent_observations": recent_n,
                "stable": stable,
            })
    rows.sort(key=lambda row: abs(row["spearman_r"]), reverse=True)

    application = eligible.groupby(["Date", "Powertrain_Application"], as_index=False)["demand_units"].sum()
    comparison = []
    recent_total = application.loc[application["Date"].between("2025-11", "2026-10"), "demand_units"].sum()
    prior_total = application.loc[application["Date"].between("2024-11", "2025-10"), "demand_units"].sum()
    for name in sorted(application["Powertrain_Application"].dropna().unique()):
        part = application.loc[application["Powertrain_Application"].eq(name)]
        recent_units = float(part.loc[part["Date"].between("2025-11", "2026-10"), "demand_units"].sum())
        prior_units = float(part.loc[part["Date"].between("2024-11", "2025-10"), "demand_units"].sum())
        comparison.append({
            "application": name, "recent_units": round(recent_units),
            "prior_units": round(prior_units),
            "growth_pct": round((recent_units / prior_units - 1) * 100, 1) if prior_units > 0 else None,
            "recent_share_pct": round(float(recent_units / recent_total * 100), 1) if recent_total > 0 else None,
            "prior_share_pct": round(float(prior_units / prior_total * 100), 1) if prior_total > 0 else None,
        })
    ev_index = macro.get("EV_Adoption_Index", pd.Series(dtype=float))
    ev_recent = ev_index.loc["2025-11":"2026-10"].mean()
    ev_prior = ev_index.loc["2024-11":"2025-10"].mean()
    return {
        "status": "ready", "method": "Spearman correlation of year-over-year level changes, lags 0–6 months",
        "lag_rows": rows, "powertrain": comparison,
        "ev_adoption_index": {
            "recent_mean": round(float(ev_recent), 2) if pd.notna(ev_recent) else None,
            "prior_mean": round(float(ev_prior), 2) if pd.notna(ev_prior) else None,
        },
        "caveat": "Associations are descriptive, not causal. The early and recent windows overlap neither in time nor observations, but short series remain unstable.",
    }
