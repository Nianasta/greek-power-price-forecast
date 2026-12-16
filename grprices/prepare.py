"""Turn the saved API extracts into one hourly table.

Prices are published every 15 minutes. Load, wind and solar are hourly, so
the forecast is built on the hourly mean of the quarter-hour price. That mean
is the average of the quarter-hours that were actually published.
"""

from __future__ import annotations

import pandas as pd

from grprices.config import DATA_PROCESSED, END_DAY, START_DAY, TIMEZONE
from grprices.download import FORECAST_SPECS, POWER_CSV, PRICE_CSV
from grprices.features import add_price_lags, residual_mw

HOURLY_CSV = DATA_PROCESSED / "hourly.csv"


def build_hourly() -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    quarter = _read_time(PRICE_CSV)
    quality: dict = {
        "n_quarter_hour_rows": int(len(quarter)),
        "n_null_prices": int(quarter["day_ahead_price_eur_mwh"].isna().sum()),
    }
    quality["odd_price_days"] = _odd_price_days(quarter)

    prices = _hourly_mean(
        quarter.dropna(subset=["day_ahead_price_eur_mwh"]),
        ["day_ahead_price_eur_mwh"],
        counts={"n_quarter_hours": "day_ahead_price_eur_mwh"},
    ).rename(columns={"day_ahead_price_eur_mwh": "price_eur_mwh"})

    power = _read_time(POWER_CSV)
    power = _hourly_mean(
        power,
        ["load_mw", "wind_onshore_mw", "solar_mw", "residual_load_mw"],
    ).rename(columns={"wind_onshore_mw": "wind_mw", "residual_load_mw": "residual_api_mw"})

    merged = prices.merge(power, on="timestamp_utc", how="outer")
    for _production_type, path, column in FORECAST_SPECS:
        forecast = _hourly_mean(_read_time(path), [column])
        target = {
            "load_forecast_mw": "load_fc_mw",
            "solar_forecast_mw": "solar_fc_mw",
            "wind_onshore_forecast_mw": "wind_fc_mw",
        }[column]
        forecast = forecast.rename(columns={column: target})
        merged = merged.merge(forecast, on="timestamp_utc", how="outer")

    merged = merged.sort_values("timestamp_utc")
    if merged["timestamp_utc"].duplicated().any():
        raise RuntimeError("Hourly table has duplicate timestamps after the merge")

    merged["residual_mw"] = residual_mw(merged["load_mw"], merged["wind_mw"], merged["solar_mw"])
    merged["residual_fc_mw"] = residual_mw(
        merged["load_fc_mw"], merged["wind_fc_mw"], merged["solar_fc_mw"]
    )
    local = merged["timestamp_utc"].dt.tz_convert(TIMEZONE)
    merged["timestamp_local"] = local
    merged["date_local"] = local.dt.date
    merged["hour_local"] = local.dt.hour.astype(int)
    merged["weekday"] = local.dt.day_of_week.astype(int)

    both = merged.dropna(subset=["residual_mw", "residual_api_mw"])
    if both.empty:
        max_diff = None
    else:
        max_diff = float((both["residual_mw"] - both["residual_api_mw"]).abs().max())
    quality["residual_vs_api_max_abs_mw"] = max_diff
    quality["n_hourly_rows"] = int(len(merged))
    quality["n_hours_with_price"] = int(merged["price_eur_mwh"].notna().sum())
    quality["n_hours_with_realized"] = int(merged["residual_mw"].notna().sum())
    quality["n_hours_with_forecast"] = int(merged["residual_fc_mw"].notna().sum())
    priced = merged.dropna(subset=["price_eur_mwh"])
    quality["quarter_hour_count_distribution"] = {
        str(int(key)): int(value)
        for key, value in priced["n_quarter_hours"].value_counts().sort_index().items()
    }
    quality["days_whose_priced_hour_count_is_not_24"] = _priced_hour_counts(merged)
    quality["missing_local_days"] = _missing_local_days(quarter)

    lagged = add_price_lags(merged)
    _assert_lags(lagged)

    DATA_PROCESSED.mkdir(parents=True, exist_ok=True)
    save = lagged.copy()
    save["timestamp_utc"] = save["timestamp_utc"].dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    save["timestamp_local"] = save["timestamp_local"].dt.strftime("%Y-%m-%dT%H:%M:%S%z")
    save["date_local"] = save["date_local"].astype(str)
    column_order = [
        "timestamp_utc",
        "timestamp_local",
        "date_local",
        "hour_local",
        "weekday",
        "price_eur_mwh",
        "n_quarter_hours",
        "load_mw",
        "wind_mw",
        "solar_mw",
        "residual_mw",
        "residual_api_mw",
        "load_fc_mw",
        "wind_fc_mw",
        "solar_fc_mw",
        "residual_fc_mw",
        "price_lag_24",
        "price_lag_168",
    ]
    save[column_order].to_csv(HOURLY_CSV, index=False)
    print(f"Wrote {HOURLY_CSV} ({len(save)} hours)")
    if max_diff is not None and max_diff > 0.2:
        print(
            "Note: own residual (load − wind − solar) differs from the API residual "
            f"by up to {max_diff:.2f} MW. The project uses its own definition."
        )
    return lagged, quarter, quality


def _read_time(path) -> pd.DataFrame:
    frame = pd.read_csv(path)
    frame["timestamp_utc"] = pd.to_datetime(frame["timestamp"], utc=True)
    return frame.drop(columns=["timestamp"])


def _hourly_mean(frame: pd.DataFrame, columns: list[str], counts: dict | None = None) -> pd.DataFrame:
    working = frame.copy()
    working["timestamp_utc"] = working["timestamp_utc"].dt.floor("h")
    if not counts:
        return working.groupby("timestamp_utc", as_index=False)[columns].mean()
    named = {column: (column, "mean") for column in columns}
    named.update({name: (source, "size") for name, source in counts.items()})
    return working.groupby("timestamp_utc", as_index=False).agg(**named)


def _priced_hour_counts(hourly: pd.DataFrame) -> list[dict]:
    """Local days that do not have 24 priced hours.

    A 23-hour or 25-hour day is the daylight-saving transition. Anything else
    is a hole in the price file.
    """
    counts = hourly.dropna(subset=["price_eur_mwh"]).groupby("date_local").size()
    rows = []
    for day, count in counts.items():
        if int(count) != 24:
            rows.append({"date": str(day), "n_priced_hours": int(count)})
    return rows


def _missing_local_days(quarter: pd.DataFrame) -> list[str]:
    """Requested local days that have no priced quarter-hour at all."""
    local = quarter["timestamp_utc"].dt.tz_convert(TIMEZONE)
    priced = quarter["day_ahead_price_eur_mwh"].notna()
    observed = set(local.loc[priced].dt.date)
    expected = pd.date_range(START_DAY, END_DAY, freq="D")
    return [stamp.date().isoformat() for stamp in expected if stamp.date() not in observed]


def _odd_price_days(quarter: pd.DataFrame) -> list[dict]:
    """Days whose priced quarter-hour count is not a normal, 23h, or 25h day."""
    local_date = quarter["timestamp_utc"].dt.tz_convert(TIMEZONE).dt.date
    priced = quarter["day_ahead_price_eur_mwh"].notna()
    counts = priced.groupby(local_date).sum()
    odd = []
    for day, count in counts.items():
        if int(count) not in (92, 96, 100):
            odd.append({"date": str(day), "n_priced_quarter_hours": int(count)})
    return odd


def _assert_lags(frame: pd.DataFrame) -> None:
    price = pd.Series(
        frame["price_eur_mwh"].to_numpy(dtype=float),
        index=pd.DatetimeIndex(frame["timestamp_utc"]),
    )
    shifted = price.copy()
    shifted.index = price.index + pd.Timedelta(hours=24)
    expected = shifted.reindex(price.index).to_numpy()
    actual = frame["price_lag_24"].to_numpy(dtype=float)
    both = pd.notna(expected) & pd.notna(actual)
    if not (abs(expected[both] - actual[both]) < 1e-6).all():
        raise AssertionError("price_lag_24 does not match the price 24 hours earlier")
