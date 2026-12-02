import pandas as pd

from stocklens.model import make_features


def test_future_macro_changes_cannot_change_origin_features():
    history = pd.DataFrame({
        "Date": ["2022-11", "2022-12"], "SKU_ID": ["BSS-001"] * 2,
        "Region": ["Europe"] * 2, "model_target": [12.0, 14.0],
    })
    keys = pd.DataFrame({"Date": ["2023-01"], "SKU_ID": ["BSS-001"], "Region": ["Europe"]})
    master = pd.DataFrame({
        "SKU_ID": ["BSS-001"], "Product_Family": ["Brakes"], "Size_Class": ["Compact"],
        "Powertrain_Application": ["Universal"], "Launch_Date": ["2019-01"], "EOL_Date": [None],
    })
    macro = pd.DataFrame({"Date": ["2022-12", "2023-01"],
                          "ISM_Manufacturing_PMI": [50.0, 40.0]})
    original = make_features(history, keys, master, macro, "2022-12")
    macro.loc[1, "ISM_Manufacturing_PMI"] = 500.0
    changed = make_features(history, keys, master, macro, "2022-12")
    assert original["macro_ISM_Manufacturing_PMI"].iloc[0] == 50.0
    assert changed["macro_ISM_Manufacturing_PMI"].iloc[0] == 50.0
    assert original["lag_1"].iloc[0] == changed["lag_1"].iloc[0] == 14.0
