import pandas as pd
import pytest

from stocklens.contracts import KEY_COLUMNS, SUBMISSION_COLUMNS, validate_submission
from stocklens.data import month, region, sku
from stocklens.forecast import controlled_round


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("2019-01", "2019-01"), ("2019/01", "2019-01"),
        ("01-2019", "2019-01"), ("01/2019", "2019-01"),
        ("2019-01-01", "2019-01"), ("Jan 2019", "2019-01"),
        ("Jan-2019", "2019-01"),
    ],
)
def test_date_formats_share_one_month(raw, expected):
    assert month(raw) == expected


def test_reference_aliases_are_canonical():
    assert sku(" ptc_007 ") == "PTC-007"
    assert sku("HYD059") == "HYD-059"
    assert region("N. America") == "North America"
    assert region("APAC") == "Asia Pacific"
    assert region("ME&A") == "Middle East & Africa"


def test_submission_requires_same_ordered_keys_and_integer_units():
    test = pd.DataFrame({"Date": ["2026-11", "2026-12"], "SKU_ID": ["A-001"] * 2,
                         "Region": ["Europe"] * 2})
    good = test.assign(Units_Sold_Forecast=pd.Series([0, 2], dtype="int64"))[SUBMISSION_COLUMNS]
    assert validate_submission(good, test)["valid"]
    with pytest.raises(ValueError, match="order"):
        validate_submission(good.iloc[::-1].reset_index(drop=True), test)
    with pytest.raises(ValueError, match="non-null integers"):
        validate_submission(good.assign(Units_Sold_Forecast=[0.0, 2.0]), test)
    with pytest.raises(ValueError, match="negative"):
        validate_submission(good.assign(Units_Sold_Forecast=[0, -1]), test)


def test_controlled_round_preserves_month_family_region_target():
    frame = pd.DataFrame({
        "Date": ["2026-11"] * 4, "Product_Family": ["Brakes"] * 4,
        "Region": ["Europe"] * 4, "SKU_ID": [f"B-{i:03d}" for i in range(4)],
        "point_units": [0.3, 0.3, 0.3, 0.3],
    })
    result = controlled_round(frame, "point_units")
    assert result.sum() == round(frame["point_units"].sum())
    assert set(result) <= {0, 1}


def test_source_test_key_is_unique():
    source = pd.read_csv("data/test.csv", usecols=KEY_COLUMNS)
    assert not source.duplicated(KEY_COLUMNS).any()
