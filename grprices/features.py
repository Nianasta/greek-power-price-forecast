"""Features that are known before the day-ahead auction.

The Greek day-ahead auction for delivery day D closes at 12:00 CET on D-1.
`FEATURE_COLUMNS` is the whole information set used by both models:

* forecast residual load for delivery day D (load − onshore wind − solar)
* the price 24 hours earlier and 168 hours earlier
* hour of day and weekday, encoded on a circle so that hour 23 sits next to
  hour 0 and Sunday sits next to Monday

Realized load and generation are deliberately absent. A 24-hour lag of
realized generation is also absent: at noon on D-1 the afternoon of delivery
day D-1 has not happened yet.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

FEATURE_COLUMNS = [
    "residual_fc_gw",
    "price_lag_24",
    "price_lag_168",
    "hour_sin",
    "hour_cos",
    "weekday_sin",
    "weekday_cos",
]


def residual_mw(load, wind, solar):
    """Dispatchable residual: demand left after onshore wind and solar."""
    return load - wind - solar


def add_price_lags(df: pd.DataFrame) -> pd.DataFrame:
    """Attach the price 24h and 168h earlier, matched on the clock time.

    A missing hour stays missing. Shifting by row number would silently borrow
    the neighbouring hour across daylight-saving gaps.
    """
    if df["timestamp_utc"].duplicated().any():
        raise ValueError("timestamp_utc values must be unique before lags are added")
    out = df.sort_values("timestamp_utc").copy()
    price = pd.Series(
        out["price_eur_mwh"].to_numpy(dtype=float),
        index=pd.DatetimeIndex(out["timestamp_utc"]),
    )
    for name, hours in (("price_lag_24", 24), ("price_lag_168", 168)):
        shifted = price.copy()
        shifted.index = price.index + pd.Timedelta(hours=hours)
        out[name] = shifted.reindex(price.index).to_numpy()
    return out.reset_index(drop=True)


def design_matrix(df: pd.DataFrame) -> pd.DataFrame:
    """Build the model matrix. Residual load is in GW so the linear
    coefficient reads as EUR/MWh per GW.
    """
    hour = df["hour_local"].to_numpy(dtype=float)
    weekday = df["weekday"].to_numpy(dtype=float)
    frame = pd.DataFrame(
        {
            "residual_fc_gw": df["residual_fc_mw"].to_numpy(dtype=float) / 1000.0,
            "price_lag_24": df["price_lag_24"].to_numpy(dtype=float),
            "price_lag_168": df["price_lag_168"].to_numpy(dtype=float),
            "hour_sin": np.sin(2.0 * np.pi * hour / 24.0),
            "hour_cos": np.cos(2.0 * np.pi * hour / 24.0),
            "weekday_sin": np.sin(2.0 * np.pi * weekday / 7.0),
            "weekday_cos": np.cos(2.0 * np.pi * weekday / 7.0),
        }
    )
    return frame.loc[:, FEATURE_COLUMNS]


def modeling_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Rows on which every model and both baselines can be scored."""
    out = df.copy()
    features = design_matrix(out)
    for column in FEATURE_COLUMNS:
        out[column] = features[column].to_numpy()
    needed = FEATURE_COLUMNS + [
        "price_eur_mwh",
        "date_local",
        "timestamp_utc",
        "hour_local",
        "residual_fc_mw",
        "price_lag_24",
        "price_lag_168",
    ]
    out = out.dropna(subset=needed).sort_values("timestamp_utc")
    if out["timestamp_utc"].duplicated().any():
        raise ValueError("Duplicate timestamps in the modeling frame")
    return out.reset_index(drop=True)


def split_by_delivery_day(df: pd.DataFrame, test_days: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Hold out the last `test_days` local delivery days. No shuffle."""
    if test_days < 1:
        raise ValueError("test_days must be positive")
    dates = sorted(df["date_local"].unique())
    if len(dates) <= test_days:
        raise ValueError(f"Need more than {test_days} delivery days, found {len(dates)}")
    test_dates = set(dates[-test_days:])
    test_mask = df["date_local"].isin(test_dates)
    train = df.loc[~test_mask].copy()
    test = df.loc[test_mask].copy()
    if train.empty or test.empty:
        raise ValueError("Empty train or test split")
    if train["timestamp_utc"].max() >= test["timestamp_utc"].min():
        raise AssertionError("Train period overlaps the test period")
    return train.reset_index(drop=True), test.reset_index(drop=True)
