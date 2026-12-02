"""Stable schemas and validation for StockLens outputs."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

SUBMISSION_COLUMNS = ["Date", "SKU_ID", "Region", "Units_Sold_Forecast"]
KEY_COLUMNS = ["Date", "SKU_ID", "Region"]
FORECAST_START = "2026-11"
FORECAST_END = "2028-05"
HISTORY_END = "2026-10"
BACKTEST_ORIGINS = ("2022-12", "2023-09", "2024-06", "2025-03")
SOURCE_FILES = (
    "train.csv",
    "test.csv",
    "macro_indicators.csv",
    "sku_master.csv",
    "events_calendar.csv",
    "inventory_stockouts.csv",
    "sample_submission.csv",
)


@dataclass(frozen=True)
class Paths:
    root: Path

    @property
    def data(self) -> Path:
        return self.root / "data"

    @property
    def outputs(self) -> Path:
        return self.root / "outputs"


def validate_submission(submission: pd.DataFrame, test: pd.DataFrame) -> dict[str, int | bool]:
    """Enforce exact row and key equivalence, including source ordering."""
    if list(submission.columns) != SUBMISSION_COLUMNS:
        raise ValueError(f"Submission columns must be {SUBMISSION_COLUMNS}")
    if len(submission) != len(test):
        raise ValueError(f"Submission has {len(submission)} rows; test has {len(test)}")
    if submission.duplicated(KEY_COLUMNS).any():
        raise ValueError("Submission has duplicate Date-SKU-Region keys")
    if test.duplicated(KEY_COLUMNS).any():
        raise ValueError("Test has duplicate Date-SKU-Region keys")
    left = pd.MultiIndex.from_frame(submission[KEY_COLUMNS])
    right = pd.MultiIndex.from_frame(test[KEY_COLUMNS])
    if not left.equals(right):
        if set(left) != set(right):
            raise ValueError("Submission key set differs from test key set")
        raise ValueError("Submission key order differs from test row order")
    units = submission["Units_Sold_Forecast"]
    if units.isna().any() or not pd.api.types.is_integer_dtype(units.dtype):
        raise ValueError("Submission units must be non-null integers")
    if (units < 0).any():
        raise ValueError("Submission units cannot be negative")
    return {"rows": len(submission), "unique_keys": len(left), "valid": True}
