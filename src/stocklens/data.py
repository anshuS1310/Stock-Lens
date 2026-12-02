"""Source profiling, deterministic cleaning, and auditable demand recovery."""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from stocklens.contracts import KEY_COLUMNS, SOURCE_FILES

REGIONS = (
    "North America", "Europe", "Asia Pacific", "India", "Latin America", "Middle East & Africa"
)
REGION_ALIASES = {
    "na": "North America", "n america": "North America", "north america": "North America",
    "eu": "Europe", "europe": "Europe", "apac": "Asia Pacific",
    "asia pacific": "Asia Pacific", "india": "India", "latam": "Latin America",
    "latin america": "Latin America", "mea": "Middle East & Africa",
    "me a": "Middle East & Africa", "middle east and africa": "Middle East & Africa",
    "middle east africa": "Middle East & Africa",
}
CHANNEL_ALIASES = {
    "direct oem": "Direct OEM", "oem direct": "Direct OEM",
    "tier 1 distributor": "Tier-1 Distributor", "t1 distributor": "Tier-1 Distributor",
    "aftermarket": "Aftermarket", "after market": "Aftermarket", "export": "Export",
}
MONTHS = {name.lower(): number for number, name in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1
)}


def read_sources(data_dir: Path) -> dict[str, pd.DataFrame]:
    missing = [name for name in SOURCE_FILES if not (data_dir / name).is_file()]
    if missing:
        raise FileNotFoundError(f"Missing source files: {', '.join(missing)}")
    return {
        name: pd.read_csv(data_dir / name, dtype=str, keep_default_na=False, low_memory=False)
        for name in SOURCE_FILES
    }


def month(value: object) -> str | None:
    text = str(value).strip()
    patterns = (
        (r"(\d{4})[-/](\d{1,2})(?:[-/]\d{1,2})?", False),
        (r"(\d{1,2})[-/](\d{4})", True),
    )
    for pattern, first_is_month in patterns:
        match = re.fullmatch(pattern, text)
        if match:
            first, second = map(int, match.groups())
            year, number = (second, first) if first_is_month else (first, second)
            if 2010 <= year <= 2040 and 1 <= number <= 12:
                return f"{year:04d}-{number:02d}"
            return None
    match = re.fullmatch(r"([A-Za-z]{3})[- ](\d{4})", text)
    if match and match.group(1).lower() in MONTHS:
        return f"{int(match.group(2)):04d}-{MONTHS[match.group(1).lower()]:02d}"
    return None


def sku(value: object) -> str:
    compact = re.sub(r"[^A-Z0-9]", "", str(value).upper())
    match = re.fullmatch(r"([A-Z]+)(\d+)", compact)
    return f"{match.group(1)}-{int(match.group(2)):03d}" if match else compact


def label_key(value: object) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(value).lower()).split())


def region(value: object) -> str:
    original = str(value).strip()
    return REGION_ALIASES.get(label_key(original), original)


def channel(value: object) -> str:
    original = str(value).strip()
    return CHANNEL_ALIASES.get(label_key(original), original)


def mapped_months(series: pd.Series) -> pd.Series:
    mapping = {value: month(value) for value in series.unique()}
    return series.map(mapping)


@dataclass
class Audit:
    issues: list[dict] = field(default_factory=list)
    enabled: bool = True

    def add(
        self, source_file: str, source_row: object, issue_type: str, field_name: str,
        original: object, corrected: object, action: str, confidence: str = "high",
    ) -> None:
        if not self.enabled:
            return
        self.issues.append({
            "issue_id": len(self.issues) + 1, "source_file": source_file,
            "source_row": str(source_row), "issue_type": issue_type, "field": field_name,
            "original_value": "" if pd.isna(original) else str(original),
            "corrected_value": "" if pd.isna(corrected) else str(corrected),
            "action": action, "confidence": confidence,
        })

    def changes(
        self, frame: pd.DataFrame, source_file: str, old: pd.Series, new: pd.Series,
        field_name: str, issue_type: str, action: str, confidence: str = "high",
    ) -> None:
        if not self.enabled:
            return
        changed = old.fillna("<missing>").astype(str) != new.fillna("<missing>").astype(str)
        for idx in frame.index[changed]:
            self.add(source_file, frame.at[idx, "source_row"], issue_type, field_name,
                     old.at[idx], new.at[idx], action, confidence)

    def frame(self) -> pd.DataFrame:
        columns = ["issue_id", "source_file", "source_row", "issue_type", "field",
                   "original_value", "corrected_value", "action", "confidence"]
        return pd.DataFrame(self.issues, columns=columns)

    def summary(self) -> list[dict]:
        if not self.issues:
            return []
        frame = self.frame()
        counts = frame.groupby(["source_file", "issue_type", "action"], dropna=False).size()
        return [
            {"source_file": source, "issue_type": issue, "action": action,
             "affected_rows": int(count)}
            for (source, issue, action), count in counts.items()
        ]


def _customer_mapping(train: pd.Series, test: pd.Series) -> dict[str, str]:
    canonical = sorted(set(test.astype(str).str.strip()) - {""})
    exact = {label_key(name): name for name in canonical}
    result: dict[str, str] = {}
    for raw in train.astype(str).unique():
        cleaned = raw.strip()
        key = label_key(cleaned)
        if key in exact:
            result[raw] = exact[key]
            continue
        scores = sorted(((difflib.SequenceMatcher(None, key, label_key(name)).ratio(), name)
                         for name in canonical), reverse=True)
        result[raw] = scores[0][1] if scores and scores[0][0] >= 0.94 and (
            len(scores) == 1 or scores[0][0] - scores[1][0] >= 0.08
        ) else cleaned
    return result


def prepare_reference(raw: dict[str, pd.DataFrame], audit: Audit) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    master = raw["sku_master.csv"].copy()
    master["source_row"] = np.arange(2, len(master) + 2)
    old = master["SKU_ID"].copy()
    master["SKU_ID"] = old.map(sku)
    audit.changes(master, "sku_master.csv", old, master["SKU_ID"], "SKU_ID", "sku_format", "normalize")
    for field_name in ("Launch_Date", "EOL_Date"):
        old = master[field_name].copy()
        master[field_name] = mapped_months(old.replace("", pd.NA))
        audit.changes(master, "sku_master.csv", old.replace("", pd.NA), master[field_name],
                      field_name, "date_format", "normalize")
    old = master["Replaces_SKU"].copy()
    master["Replaces_SKU"] = old.map(lambda value: sku(value) if value.strip() else "")
    audit.changes(master, "sku_master.csv", old, master["Replaces_SKU"],
                  "Replaces_SKU", "sku_format", "normalize")
    master = master.drop_duplicates("SKU_ID", keep="first")

    test = raw["test.csv"].copy()
    test["source_row"] = np.arange(2, len(test) + 2)
    for field_name, transform in (("Date", month), ("SKU_ID", sku), ("Region", region),
                                   ("Sales_Channel", channel)):
        old = test[field_name].copy()
        test[field_name] = old.map(transform)
        audit.changes(test, "test.csv", old, test[field_name], field_name,
                      "label_or_date_format", "normalize")
    if test[KEY_COLUMNS].isna().any().any() or test.duplicated(KEY_COLUMNS).any():
        raise ValueError("Test keys are invalid or duplicated after normalization")

    events = raw["events_calendar.csv"].copy()
    events["source_row"] = np.arange(2, len(events) + 2)
    events["Start_Month"] = mapped_months(events["Start_Date"])
    events["End_Month"] = mapped_months(events["End_Date"].replace("", pd.NA))
    events["End_Month"] = events["End_Month"].fillna(events["Start_Month"])
    return master, test, events


def clean_transactions(
    raw: dict[str, pd.DataFrame], master: pd.DataFrame, test: pd.DataFrame,
    audit: Audit, cutoff: str | None = None,
) -> pd.DataFrame:
    tx = raw["train.csv"].copy()
    tx["source_row"] = np.arange(2, len(tx) + 2)
    old = tx["Date"].copy()
    tx["Date"] = mapped_months(old)
    audit.changes(tx, "train.csv", old, tx["Date"], "Date", "date_format", "normalize")
    invalid = tx["Date"].isna()
    for idx in tx.index[invalid]:
        audit.add("train.csv", tx.at[idx, "source_row"], "invalid_date", "Date",
                  old.at[idx], "", "exclude")
    tx = tx.loc[~invalid].copy()
    if cutoff:
        tx = tx.loc[tx["Date"] <= cutoff].copy()

    tx["loaded_at"] = pd.to_datetime(tx["Load_Timestamp"], errors="coerce")
    tx = tx.sort_values(["Record_ID", "loaded_at", "source_row"], kind="stable")
    duplicated = tx.duplicated("Record_ID", keep="last")
    for idx in tx.index[duplicated]:
        audit.add("train.csv", tx.at[idx, "source_row"], "duplicate_record_id",
                  "Record_ID", tx.at[idx, "Record_ID"], "", "remove")
    tx = tx.loc[~duplicated].sort_values("source_row").copy()

    for field_name, transform, issue in (("SKU_ID", sku, "sku_format"),
                                          ("Region", region, "region_label"),
                                          ("Sales_Channel", channel, "channel_label")):
        old = tx[field_name].copy()
        tx[field_name] = old.map(transform)
        audit.changes(tx, "train.csv", old, tx[field_name], field_name, issue, "normalize")
    old_customer = tx["Customer_Name"].copy()
    tx["Customer_Name"] = old_customer.map(_customer_mapping(old_customer, test["Customer_Name"]))
    audit.changes(tx, "train.csv", old_customer, tx["Customer_Name"],
                  "Customer_Name", "customer_label", "normalize", "medium")

    lookup = master.set_index("SKU_ID")
    valid_sku = tx["SKU_ID"].isin(lookup.index)
    for idx in tx.index[~valid_sku]:
        audit.add("train.csv", tx.at[idx, "source_row"], "unknown_sku", "SKU_ID",
                  tx.at[idx, "SKU_ID"], "", "exclude")
    tx = tx.loc[valid_sku].copy()
    for field_name in ("Product_Family", "Business_Unit", "SKU_Description"):
        canonical = tx["SKU_ID"].map(lookup[field_name])
        old = tx[field_name].copy()
        tx[field_name] = canonical
        audit.changes(tx, "train.csv", old, canonical, field_name,
                      "master_mismatch", "use_master", "medium")

    missing_region = tx["Region"].eq("")
    if missing_region.any():
        known = tx.loc[~missing_region].groupby(["SKU_ID", "Customer_Name"])["Region"].agg(
            lambda values: values.iloc[0] if values.nunique() == 1 else ""
        )
        inferred = pd.Series(tx.loc[missing_region].set_index(["SKU_ID", "Customer_Name"]).index.map(known),
                             index=tx.index[missing_region]).fillna("")
        for idx, value in inferred.items():
            if value:
                tx.at[idx, "Region"] = value
                audit.add("train.csv", tx.at[idx, "source_row"], "missing_region", "Region",
                          "", value, "infer_from_sku_customer", "medium")
    unknown_region = ~tx["Region"].isin(REGIONS)
    for idx in tx.index[unknown_region]:
        audit.add("train.csv", tx.at[idx, "source_row"], "unknown_region", "Region",
                  tx.at[idx, "Region"], "", "exclude")
    tx = tx.loc[~unknown_region].copy()

    for field_name in ("Units_Sold", "Unit_Price_USD", "Revenue_USD"):
        tx[f"original_{field_name}"] = tx[field_name]
        tx[field_name] = pd.to_numeric(tx[field_name], errors="coerce")
    for field_name in ("Units_Sold", "Unit_Price_USD"):
        bad = tx[field_name].notna() & (tx[field_name] < 0)
        for idx in tx.index[bad]:
            audit.add("train.csv", tx.at[idx, "source_row"], "negative_value", field_name,
                      tx.at[idx, field_name], "", "set_missing")
        tx.loc[bad, field_name] = np.nan

    price_ref = tx.loc[tx["Unit_Price_USD"].gt(0)].groupby(
        ["SKU_ID", tx["Date"].str[:4]])["Unit_Price_USD"].median()
    keys = pd.MultiIndex.from_arrays([tx["SKU_ID"], tx["Date"].str[:4]])
    tx["reference_price"] = price_ref.reindex(keys).to_numpy()
    missing_units = tx["Units_Sold"].isna() & tx["Unit_Price_USD"].gt(0) & tx["Revenue_USD"].ge(0)
    derived_units = np.rint(tx["Revenue_USD"] / tx["Unit_Price_USD"])
    recover = missing_units & (tx["Revenue_USD"] - derived_units * tx["Unit_Price_USD"]).abs().le(0.11)
    for idx in tx.index[recover]:
        audit.add("train.csv", tx.at[idx, "source_row"], "missing_units", "Units_Sold",
                  "", int(derived_units.at[idx]), "recover_from_revenue_price")
    tx.loc[recover, "Units_Sold"] = derived_units.loc[recover]

    # Revenue is the least reliable field when trusted units and SKU price agree.
    expected = tx["Units_Sold"] * tx["Unit_Price_USD"]
    mismatch = expected.notna() & tx["Revenue_USD"].notna() & (
        tx["Revenue_USD"] - expected).abs().gt(np.maximum(0.11, expected.abs() * 0.0001))
    normal_price = (tx["Unit_Price_USD"] / tx["reference_price"]).between(0.95, 1.05)
    fix_revenue = mismatch & normal_price
    for idx in tx.index[fix_revenue]:
        audit.add("train.csv", tx.at[idx, "source_row"], "revenue_mismatch", "Revenue_USD",
                  tx.at[idx, "Revenue_USD"], round(expected.at[idx], 2), "recompute", "medium")
    tx.loc[fix_revenue, "Revenue_USD"] = expected.loc[fix_revenue].round(2)
    tx["unresolved_revenue_mismatch"] = mismatch & ~fix_revenue
    missing_revenue = tx["Revenue_USD"].isna() & expected.notna()
    tx.loc[missing_revenue, "Revenue_USD"] = expected.loc[missing_revenue].round(2)
    for idx in tx.index[missing_revenue]:
        audit.add("train.csv", tx.at[idx, "source_row"], "missing_revenue", "Revenue_USD",
                  "", tx.at[idx, "Revenue_USD"], "calculate")
    return tx


def resolve_master_dates(master: pd.DataFrame, tx: pd.DataFrame, audit: Audit,
                         cutoff: str) -> pd.DataFrame:
    """Move a launch earlier only after four credible consecutive sales months.

    The caller supplies origin-filtered transactions, so a backtest cannot see a
    correction established after its forecast origin.
    """
    resolved = master.copy()
    positive = tx.loc[tx["Date"].le(cutoff) & tx["Units_Sold"].gt(0),
                      ["SKU_ID", "Date", "Region"]].drop_duplicates()
    if positive.empty:
        return resolved
    monthly = positive.groupby(["SKU_ID", "Date"], as_index=False)["Region"].nunique()
    for idx, item in resolved.iterrows():
        launch = item["Launch_Date"]
        if pd.isna(launch):
            continue
        months = monthly.loc[(monthly["SKU_ID"] == item["SKU_ID"])
                             & monthly["Date"].lt(launch), "Date"].sort_values().tolist()
        if len(months) < 4:
            continue
        first = months[0]
        expected = [str(pd.Period(first, freq="M") + step) for step in range(4)]
        if not set(expected).issubset(months):
            continue
        regions = positive.loc[(positive["SKU_ID"] == item["SKU_ID"])
                               & positive["Date"].isin(expected), "Region"].nunique()
        if regions < 2:
            continue
        resolved.at[idx, "Launch_Date"] = first
        audit.add("sku_master.csv", item["source_row"], "launch_date_conflict",
                  "Launch_Date", launch, first,
                  "resolve_from_four_consecutive_sales_months_multiple_regions", "high")
    return resolved


def clean_macros(raw: pd.DataFrame, audit: Audit, cutoff: str | None = None) -> pd.DataFrame:
    frame = raw.copy()
    frame["source_row"] = np.arange(2, len(frame) + 2)
    old = frame["Date"].copy()
    frame["Date"] = mapped_months(old)
    audit.changes(frame, "macro_indicators.csv", old, frame["Date"],
                  "Date", "date_format", "normalize")
    duplicate = frame.duplicated("Date", keep="last")
    for idx in frame.index[duplicate]:
        audit.add("macro_indicators.csv", frame.at[idx, "source_row"],
                  "duplicate_month", "Date", frame.at[idx, "Date"], "", "keep_latest_row")
    frame = frame.loc[~duplicate & frame["Date"].notna()].copy()
    if cutoff:
        frame = frame.loc[frame["Date"] <= cutoff].copy()
    numeric = [column for column in frame if column not in ("Date", "Year", "Month", "source_row")]
    for column in numeric:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
        frame[column] = frame[column].interpolate(limit_direction="both")
    return frame.sort_values("Date")


def build_history(
    tx: pd.DataFrame, master: pd.DataFrame, test: pd.DataFrame,
    stockouts: pd.DataFrame, events: pd.DataFrame, audit: Audit, cutoff: str,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    grouped = tx.groupby(KEY_COLUMNS, as_index=False).agg(
        shipped_units=("Units_Sold", lambda values: values.sum(min_count=1)),
        revenue_usd=("Revenue_USD", lambda values: values.sum(min_count=1)),
        missing_transaction_units=("Units_Sold", lambda values: int(values.isna().sum())),
        transaction_count=("Record_ID", "size"),
    )
    stock = stockouts.copy()
    stock["source_row"] = np.arange(2, len(stock) + 2)
    stock["Date"] = mapped_months(stock["Date"])
    stock["SKU_ID"] = stock["SKU_ID"].map(sku)
    stock["Region"] = stock["Region"].map(region)
    for name in ("Requested_Units", "Carried_In_Units", "Shipped_Units", "Backordered_Units",
                 "Lost_Units", "Fill_Rate_Pct", "Stockout_Days"):
        stock[name] = pd.to_numeric(stock[name], errors="coerce")
    stock = stock.loc[stock["Date"].le(cutoff) & stock["Date"].notna()].copy()
    ledger = stock["Requested_Units"] + stock["Carried_In_Units"] - stock["Shipped_Units"] - stock["Backordered_Units"]
    stock["ledger_valid"] = (ledger - stock["Lost_Units"]).abs().le(1)
    merged = grouped.merge(stock[KEY_COLUMNS + ["Requested_Units", "Shipped_Units", "Lost_Units",
                                                 "Backordered_Units", "ledger_valid", "Reason"]],
                           on=KEY_COLUMNS, how="left", validate="one_to_one")
    mismatch = merged["ledger_valid"].fillna(False) & merged["shipped_units"].notna() & (
        merged["shipped_units"] - merged["Shipped_Units"]).abs().gt(1)
    for row in merged.loc[mismatch, KEY_COLUMNS + ["shipped_units", "Shipped_Units"]].itertuples(index=False):
        audit.add("inventory_stockouts.csv", "|".join(map(str, row[:3])), "shipment_mismatch",
                  "Shipped_Units", row[4], row[3], "flag_for_review", "medium")
    merged["demand_units"] = merged["shipped_units"]
    logged = merged["ledger_valid"].fillna(False) & merged["Requested_Units"].notna()
    merged.loc[logged, "demand_units"] = merged.loc[logged, "Requested_Units"]
    merged["demand_state"] = np.where(logged, "logged_stockout", "observed")
    merged["correction_confidence"] = np.where(logged, "high", "observed")
    merged["score_eligible"] = merged["demand_units"].notna() & ~mismatch

    pairs = pd.concat([grouped[["SKU_ID", "Region"]], test[["SKU_ID", "Region"]]],
                      ignore_index=True).drop_duplicates()
    months = pd.DataFrame({"Date": pd.period_range("2019-01", cutoff, freq="M").astype(str)})
    grid = pairs.merge(months, how="cross").merge(merged, on=KEY_COLUMNS, how="left", validate="one_to_one")
    master_view = master[["SKU_ID", "Product_Family", "Business_Unit", "Size_Class",
                          "Powertrain_Application", "Launch_Date", "EOL_Date", "Replaces_SKU",
                          "Lifecycle_Status"]].copy()
    grid = grid.merge(master_view, on="SKU_ID", how="left", validate="many_to_one")
    grid["lifecycle_state"] = np.select(
        [grid["Launch_Date"].notna() & grid["Date"].lt(grid["Launch_Date"]),
         grid["EOL_Date"].notna() & grid["Date"].gt(grid["EOL_Date"])],
        ["pre_launch", "post_eol"], default="active")
    absent = grid["demand_state"].isna() & grid["lifecycle_state"].eq("active")
    observed = grid["demand_state"].notna()
    first = grid.loc[observed].groupby(["SKU_ID", "Region"])["Date"].min()
    last = grid.loc[observed].groupby(["SKU_ID", "Region"])["Date"].max()
    pair_key = pd.MultiIndex.from_frame(grid[["SKU_ID", "Region"]])
    grid["first_observed"] = first.reindex(pair_key).to_numpy()
    grid["last_observed"] = last.reindex(pair_key).to_numpy()
    inside = absent & grid["Date"].ge(grid["first_observed"].fillna("9999")) & grid["Date"].le(grid["last_observed"].fillna("0000"))
    # Sparse pairs with an established ordering gap can have legitimate no-order months.
    pair_stats = grid.loc[observed].groupby(["SKU_ID", "Region"]).agg(
        observed_months=("Date", "size"), zero_share=("demand_units", lambda x: float(x.eq(0).mean()))
    )
    sparse = pair_stats["zero_share"].gt(0.25) | pair_stats["observed_months"].lt(18)
    grid["sparse_pair"] = sparse.reindex(pair_key).fillna(False).to_numpy()
    inferred_zero = inside & grid["sparse_pair"]
    grid.loc[inferred_zero, "demand_units"] = 0.0
    grid.loc[inferred_zero, "demand_state"] = "inferred_cycle_zero"
    grid.loc[absent & ~inferred_zero, "demand_state"] = "unknown_missing"
    grid.loc[grid["lifecycle_state"].ne("active") & grid["demand_state"].eq("unknown_missing"), "demand_state"] = "outside_lifecycle"
    grid["demand_units"] = grid["demand_units"].clip(lower=0)
    grid["shipped_units"] = grid["shipped_units"].clip(lower=0)
    grid["score_eligible"] = grid["score_eligible"].fillna(False)

    # The ledger is incomplete, so an independent drop detector uses only past
    # months and supply-event evidence. Recorded zeros stay literal zeros.
    grid = grid.sort_values(["SKU_ID", "Region", "Date"]).reset_index(drop=True)
    prior = grid["demand_units"].where(grid["demand_state"].isin(
        ["observed", "logged_stockout", "inferred_cycle_zero"]))
    grid["prior_six_median"] = prior.groupby([grid["SKU_ID"], grid["Region"]]).transform(
        lambda values: values.shift(1).rolling(6, min_periods=4).median())
    supply = np.zeros(len(grid), dtype=bool)
    for event in events.loc[events["Event_Type"].eq("Supply Constraint")].itertuples(index=False):
        mask = grid["Date"].between(event.Start_Month, event.End_Month)
        if event.Scope_Type == "Region":
            mask &= grid["Region"].eq(event.Scope_Value)
        elif event.Scope_Type == "Product_Family":
            mask &= grid["Product_Family"].eq(event.Scope_Value)
        elif event.Scope_Type == "SKU":
            mask &= grid["SKU_ID"].eq(sku(event.Scope_Value))
        elif event.Scope_Type != "Global":
            continue
        supply |= mask.to_numpy()
    grid["supply_event_evidence"] = supply
    detectable = (grid["lifecycle_state"].eq("active") & grid["shipped_units"].gt(0)
                  & grid["prior_six_median"].ge(10))
    grid["stockout_drop_ratio"] = grid["shipped_units"] / grid["prior_six_median"].replace(0, np.nan)
    grid["stockout_candidate"] = detectable & grid["stockout_drop_ratio"].le(0.55)
    inferred = (grid["stockout_candidate"] & grid["supply_event_evidence"]
                & grid["stockout_drop_ratio"].le(0.4)
                & grid["demand_state"].eq("observed"))
    grid.loc[inferred, "demand_units"] = np.maximum(
        grid.loc[inferred, "shipped_units"], grid.loc[inferred, "prior_six_median"] * 0.9)
    grid.loc[inferred, "demand_state"] = "inferred_stockout"
    grid.loc[inferred, "correction_confidence"] = "medium"
    grid.loc[inferred, "score_eligible"] = False

    # Historical one-off outliers remain in the chart but are excluded from model fitting.
    observed_positive = grid["demand_units"].gt(0) & grid["demand_state"].isin(["observed", "logged_stockout"])
    medians = grid.loc[observed_positive].groupby(["SKU_ID", "Region"])["demand_units"].median()
    grid["series_median"] = medians.reindex(pair_key).to_numpy()
    high = observed_positive & grid["series_median"].gt(0) & grid["demand_units"].gt(
        np.maximum(grid["series_median"] * 5, grid["series_median"] + 100))
    grid["model_target"] = grid["demand_units"]
    grid.loc[high, "model_target"] = np.minimum(
        grid.loc[high, "demand_units"], grid.loc[high, "series_median"] * 3)
    anomalies = grid.loc[high, KEY_COLUMNS + ["shipped_units", "model_target", "series_median"]].copy()
    anomalies = anomalies.rename(columns={"shipped_units": "observed_units", "series_median": "expected_units",
                                  "model_target": "adjusted_units"})
    anomalies["anomaly_type"] = "high_one_off_candidate"
    anomalies["evidence"] = "More than five times the series median and at least 100 units above it"
    anomalies["action"] = "retain_observation_cap_model_input"
    anomalies["confidence"] = "low"
    drops = grid.loc[grid["stockout_candidate"] & grid["demand_state"].ne("logged_stockout"),
                     KEY_COLUMNS + ["shipped_units", "prior_six_median", "demand_units",
                                    "supply_event_evidence"]].copy()
    drops = drops.rename(columns={"shipped_units": "observed_units",
                                  "prior_six_median": "expected_units", "demand_units": "adjusted_units"})
    drops["anomaly_type"] = np.where(drops.index.isin(grid.index[inferred]),
                                      "inferred_stockout", "sudden_drop_candidate")
    drops["evidence"] = np.where(drops["supply_event_evidence"],
                                  "Sudden drop with known supply constraint",
                                  "Sudden drop without independent supply evidence")
    drops["action"] = np.where(drops["anomaly_type"].eq("inferred_stockout"),
                                "recover_conservative_demand", "retain_observation_review")
    drops["confidence"] = np.where(drops["anomaly_type"].eq("inferred_stockout"),
                                    "medium", "low")
    anomalies = pd.concat([anomalies, drops.drop(columns="supply_event_evidence")],
                          ignore_index=True)
    anomalies.insert(0, "anomaly_id", np.arange(1, len(anomalies) + 1))
    grid["training_weight"] = np.where(high, 0.25, np.where(inferred, 0.5, 1.0))
    grid["training_eligible"] = grid["score_eligible"] | inferred
    return grid, anomalies, stock
