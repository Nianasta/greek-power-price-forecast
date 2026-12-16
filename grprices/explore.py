"""Descriptive charts. Realized generation is allowed here and nowhere in the model."""

from __future__ import annotations

import numpy as np
import pandas as pd

from grprices.config import FIGURES, TIMEZONE
from grprices.style import COLORS, MONTHS, apply_style, format_day, save_figure

import matplotlib.pyplot as plt


def explore(hourly: pd.DataFrame, quarter: pd.DataFrame) -> dict:
    apply_style()
    priced = hourly.dropna(subset=["price_eur_mwh"]).copy()
    realized = _association(priced, "residual_mw")
    forecast = _association(priced, "residual_fc_mw")
    profiles = _profiles(priced)
    quarter_stats = _price_distribution(quarter["day_ahead_price_eur_mwh"])
    hourly_stats = _price_distribution(priced["price_eur_mwh"])
    monthly_prices = _monthly_prices(priced)
    nonpositive_months, nonpositive_hours = _nonpositive(quarter)
    residual_forecast_skill = _residual_forecast_skill(hourly)
    forecast_gaps = {
        "load": _level_gap(hourly, "load_fc_mw", "load_mw"),
        "wind": _level_gap(hourly, "wind_fc_mw", "wind_mw"),
        "solar": _level_gap(hourly, "solar_fc_mw", "solar_mw"),
    }
    same_hours = _same_hour_price_link(hourly)

    _plot_residual(priced, realized, forecast)
    _plot_daily(priced, profiles)
    _plot_weekly(priced)
    _plot_nonpositive(quarter_stats, nonpositive_months, nonpositive_hours)

    return {
        "quarter_hour_prices": quarter_stats,
        "hourly_prices": hourly_stats,
        "realized_residual": realized,
        "forecast_residual": forecast,
        "residual_forecast_skill": residual_forecast_skill,
        "forecast_gaps_mw": forecast_gaps,
        "price_vs_residual_same_hours": same_hours,
        "profiles": profiles,
        "monthly_prices": monthly_prices,
        "nonpositive_by_month": nonpositive_months,
        "nonpositive_by_hour": nonpositive_hours,
    }


def _price_distribution(series: pd.Series) -> dict:
    values = series.dropna().astype(float)
    minimum = float(values.min())
    maximum = float(values.max())
    return {
        "n": int(values.shape[0]),
        "mean": float(values.mean()),
        "median": float(values.median()),
        "std": float(values.std(ddof=1)),
        "min": minimum,
        "max": maximum,
        "p05": float(values.quantile(0.05)),
        "p25": float(values.quantile(0.25)),
        "p75": float(values.quantile(0.75)),
        "p95": float(values.quantile(0.95)),
        "p99": float(values.quantile(0.99)),
        "n_negative": int((values < 0).sum()),
        "n_zero": int((values == 0).sum()),
        "n_at_min": int(np.isclose(values, minimum).sum()),
        "n_at_max": int(np.isclose(values, maximum).sum()),
    }


def _association(frame: pd.DataFrame, column: str) -> dict:
    subset = frame.dropna(subset=[column, "price_eur_mwh"]).copy()
    subset["decile"] = pd.qcut(subset[column], 10, labels=False, duplicates="drop")
    bottom_id = int(subset["decile"].min())
    top_id = int(subset["decile"].max())
    bottom = subset.loc[subset["decile"] == bottom_id]
    top = subset.loc[subset["decile"] == top_id]
    return {
        "n": int(len(subset)),
        "pearson": float(subset[column].corr(subset["price_eur_mwh"], method="pearson")),
        "spearman": float(subset[column].corr(subset["price_eur_mwh"], method="spearman")),
        "bottom_decile_mean_price": float(bottom["price_eur_mwh"].mean()),
        "top_decile_mean_price": float(top["price_eur_mwh"].mean()),
        "bottom_decile_median_gw": float(bottom[column].median() / 1000.0),
        "top_decile_median_gw": float(top[column].median() / 1000.0),
    }


def _profiles(priced: pd.DataFrame) -> dict:
    weekday = priced["weekday"] < 5
    weekday_profile = _mean_by_hour(priced.loc[weekday])
    weekend_profile = _mean_by_hour(priced.loc[~weekday])
    return {
        "weekday_mean": float(priced.loc[weekday, "price_eur_mwh"].mean()),
        "weekend_mean": float(priced.loc[~weekday, "price_eur_mwh"].mean()),
        "weekday_peak_hour": int(weekday_profile.idxmax()),
        "weekday_peak_price": float(weekday_profile.max()),
        "weekday_trough_hour": int(weekday_profile.idxmin()),
        "weekday_trough_price": float(weekday_profile.min()),
        "weekend_peak_hour": int(weekend_profile.idxmax()),
        "weekend_peak_price": float(weekend_profile.max()),
        "weekend_trough_hour": int(weekend_profile.idxmin()),
        "weekend_trough_price": float(weekend_profile.min()),
        "weekday_by_hour": [float(weekday_profile.loc[hour]) for hour in range(24)],
        "weekend_by_hour": [float(weekend_profile.loc[hour]) for hour in range(24)],
    }


def _mean_by_hour(frame: pd.DataFrame) -> pd.Series:
    return frame.groupby("hour_local")["price_eur_mwh"].mean().reindex(range(24))


def _monthly_prices(priced: pd.DataFrame) -> list[dict]:
    working = priced.copy()
    working["month"] = pd.to_datetime(working["date_local"].astype(str)).dt.strftime("%Y-%m")
    rows = []
    for month, group in working.groupby("month"):
        rows.append(
            {
                "month": month,
                "n_hours": int(len(group)),
                "mean_price": float(group["price_eur_mwh"].mean()),
                "median_price": float(group["price_eur_mwh"].median()),
                "mean_residual_gw": (
                    float(group["residual_mw"].mean() / 1000.0)
                    if group["residual_mw"].notna().any()
                    else None
                ),
            }
        )
    return rows


def _nonpositive(quarter: pd.DataFrame) -> tuple[list[dict], list[dict]]:
    valid = quarter.dropna(subset=["day_ahead_price_eur_mwh"]).copy()
    local = valid["timestamp_utc"].dt.tz_convert(TIMEZONE)
    valid["month"] = local.dt.strftime("%Y-%m")
    valid["hour_local"] = local.dt.hour
    price = valid["day_ahead_price_eur_mwh"]
    valid["negative"] = price < 0
    valid["zero"] = price == 0
    monthly = []
    for month, group in valid.groupby("month"):
        monthly.append(
            {
                "month": month,
                "n": int(len(group)),
                "n_negative": int(group["negative"].sum()),
                "n_zero": int(group["zero"].sum()),
            }
        )
    by_hour = []
    for hour, group in valid.groupby("hour_local"):
        nonpositive = group["negative"] | group["zero"]
        by_hour.append(
            {
                "hour": int(hour),
                "n": int(len(group)),
                "share_nonpositive": float(nonpositive.mean()),
                "n_negative": int(group["negative"].sum()),
                "n_zero": int(group["zero"].sum()),
            }
        )
    return monthly, by_hour


def _residual_forecast_skill(hourly: pd.DataFrame) -> dict:
    return _level_gap(hourly, "residual_fc_mw", "residual_mw")


def _level_gap(hourly: pd.DataFrame, forecast_column: str, realized_column: str) -> dict:
    both = hourly.dropna(subset=[forecast_column, realized_column])
    error = both[forecast_column] - both[realized_column]
    return {
        "n": int(len(both)),
        "mae_mw": float(error.abs().mean()),
        "bias_mw": float(error.mean()),
        "pearson": float(both[forecast_column].corr(both[realized_column])),
    }


def _same_hour_price_link(hourly: pd.DataFrame) -> dict:
    both = hourly.dropna(subset=["price_eur_mwh", "residual_mw", "residual_fc_mw"])
    return {
        "n": int(len(both)),
        "pearson_realized": float(both["residual_mw"].corr(both["price_eur_mwh"])),
        "spearman_realized": float(both["residual_mw"].corr(both["price_eur_mwh"], method="spearman")),
        "pearson_forecast": float(both["residual_fc_mw"].corr(both["price_eur_mwh"])),
        "spearman_forecast": float(both["residual_fc_mw"].corr(both["price_eur_mwh"], method="spearman")),
    }


def _plot_residual(priced: pd.DataFrame, realized: dict, forecast: dict) -> None:
    panels = (
        ("residual_mw", "Realized residual", realized, ""),
        ("residual_fc_mw", "Forecast residual", forecast, ""),
    )
    fig, axes = plt.subplots(
        1, 2, figsize=(11.4, 5.3), sharex=True, sharey=True, constrained_layout=True
    )
    y_values = priced["price_eur_mwh"].dropna().to_numpy()
    y_low, y_high = np.nanquantile(y_values, [0.005, 0.995])
    y_pad = 0.06 * (y_high - y_low)
    collections = []
    x_values = []
    for ax, (column, title, stats, _note) in zip(axes, panels):
        subset = priced.dropna(subset=[column, "price_eur_mwh"])
        x = subset[column].to_numpy() / 1000.0
        y = subset["price_eur_mwh"].to_numpy()
        x_values.append(x)
        collection = ax.hexbin(
            x, y, gridsize=32, cmap="YlGnBu", mincnt=1, linewidths=0, edgecolors="none"
        )
        collections.append(collection)
        _median_line(ax, x, y)
        ax.axhline(0, color="#D5D0C8", linewidth=0.8, zorder=1)
        ax.set_title(title, loc="left", pad=8)
        ax.text(
            0.03,
            0.97,
            f"Pearson {stats['pearson']:.2f}\nSpearman {stats['spearman']:.2f}\n{stats['n']:,} hours",
            transform=ax.transAxes,
            va="top",
            ha="left",
            fontsize=9,
            bbox={"boxstyle": "round,pad=0.35", "facecolor": "white", "edgecolor": "#E0DBD4", "alpha": 0.94},
        )
        ax.set_xlabel("Residual load (GW)")
    axes[0].set_ylabel("Hourly mean day-ahead price (EUR/MWh)")
    axes[0].set_ylim(y_low - y_pad, y_high + y_pad)
    x_low, x_high = np.nanquantile(np.concatenate(x_values), [0.005, 0.995])
    x_pad = 0.05 * (x_high - x_low)
    axes[0].set_xlim(x_low - x_pad, x_high + x_pad)
    vmax = max(collection.get_array().max() for collection in collections)
    for collection in collections:
        collection.set_clim(1, vmax)
    fig.colorbar(collections[1], ax=axes, fraction=0.03, pad=0.02, label="Hours in bin")
    start = format_day(priced["date_local"].min())
    end = format_day(priced["date_local"].max())
    fig.suptitle(
        "Day-ahead price against residual load",
        x=0.01,
        ha="left",
        fontsize=14,
    )
    fig.text(
        0.01,
        -0.04,
        "Residual load = load − onshore wind − solar. Full sample, "
        f"{start} to {end}. Colour is the number of hours in each bin; the line is the median price. "
        "Axes omit the outer 0.5% of each margin so the cloud stays readable; correlations use every hour. "
        "Prices: HEnEx EL-DAM. Load, wind and solar: Fraunhofer ISE Energy-Charts, CC BY 4.0.",
        ha="left",
        va="top",
        fontsize=7.5,
        color=COLORS["muted"],
    )
    save_figure(fig, FIGURES / "01_residual_load_vs_price.png")


def _median_line(ax, x: np.ndarray, y: np.ndarray) -> None:
    frame = pd.DataFrame({"x": x, "y": y}).dropna()
    frame["bin"] = pd.qcut(frame["x"], 12, duplicates="drop")
    grouped = frame.groupby("bin", observed=True).agg(x=("x", "median"), y=("y", "median"))
    ax.plot(
        grouped["x"],
        grouped["y"],
        color=COLORS["residual"],
        marker="o",
        markersize=4.2,
        linewidth=1.8,
        label="Median in each bin",
        zorder=3,
    )


def _plot_daily(priced: pd.DataFrame, profiles: dict) -> None:
    fig, ax = plt.subplots(figsize=(9.6, 5.1), constrained_layout=True)
    all_hours = priced.groupby("hour_local")["price_eur_mwh"]
    band = all_hours.quantile([0.25, 0.75]).unstack()
    hours = np.arange(24)
    ax.fill_between(
        hours,
        band[0.25],
        band[0.75],
        color=COLORS["band"],
        alpha=0.12,
        label="All days, 25th–75th percentile",
        zorder=1,
    )
    ax.plot(hours, profiles["weekday_by_hour"], color=COLORS["weekday"], linewidth=2.1, label="Weekday mean", zorder=3)
    ax.plot(hours, profiles["weekend_by_hour"], color=COLORS["weekend"], linewidth=2.1, label="Weekend mean", zorder=3)
    ax.set_xlim(0, 23)
    ax.set_xticks(range(0, 24, 2))
    ax.set_xlabel("Hour of day, Europe/Athens")
    ax.set_ylabel("Day-ahead price (EUR/MWh)")
    ax.set_title("Average price by hour of day", loc="left")
    peak = profiles["weekday_peak_hour"]
    ax.legend(loc="upper left")
    start = format_day(priced["date_local"].min())
    end = format_day(priced["date_local"].max())
    fig.text(
        0.01,
        -0.03,
        f"Full sample, {start} to {end}. Weekday mean peaks at {peak:02d}:00 "
        f"({profiles['weekday_peak_price']:.0f} EUR/MWh). Source: HEnEx EL-DAM market clearing price.",
        ha="left",
        va="top",
        fontsize=7.5,
        color=COLORS["muted"],
    )
    save_figure(fig, FIGURES / "02_daily_price_profile.png")


def _plot_weekly(priced: pd.DataFrame) -> None:
    working = priced.copy()
    working["hour_of_week"] = working["weekday"] * 24 + working["hour_local"]
    profile = working.groupby("hour_of_week")["price_eur_mwh"].mean().reindex(range(168))
    fig, ax = plt.subplots(figsize=(10.4, 4.8), constrained_layout=True)
    ax.plot(profile.index, profile.values, color=COLORS["price"], linewidth=1.7)
    for day in range(1, 7):
        ax.axvline(day * 24, color="#E4DFD6", linewidth=0.8, zorder=0)
    ax.set_xlim(0, 167)
    ax.set_xticks([day * 24 + 12 for day in range(7)])
    ax.set_xticklabels(["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"])
    ax.set_ylabel("Mean day-ahead price (EUR/MWh)")
    ax.set_xlabel("Day of week, Europe/Athens")
    ax.set_title("Average price across the week", loc="left")
    start = format_day(priced["date_local"].min())
    end = format_day(priced["date_local"].max())
    fig.text(
        0.0,
        -0.04,
        f"Mean of the hourly price at each clock hour, {start} to {end}. "
        "Source: HEnEx EL-DAM market clearing price, Mainland Greece.",
        ha="left",
        va="top",
        fontsize=7.5,
        color=COLORS["muted"],
    )
    save_figure(fig, FIGURES / "03_weekly_price_profile.png")


def _plot_nonpositive(stats: dict, monthly: list[dict], by_hour: list[dict]) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(11.4, 5.1), constrained_layout=True, gridspec_kw={"width_ratios": [1.35, 1]})
    months = [row["month"] for row in monthly]
    x = np.arange(len(months))
    width = 0.42
    axes[0].bar(
        x - width / 2,
        [row["n_negative"] for row in monthly],
        width=width,
        color=COLORS["negative"],
        label="Negative",
    )
    axes[0].bar(
        x + width / 2,
        [row["n_zero"] for row in monthly],
        width=width,
        color=COLORS["zero"],
        label="Exact zero",
    )
    axes[0].set_xticks(x)
    axes[0].set_xticklabels([_month_label(month) for month in months])
    axes[0].set_ylabel("Quarter-hours")
    axes[0].set_title("By month", loc="left")
    axes[0].legend(loc="upper right")

    hours = [row["hour"] for row in by_hour]
    share = [100.0 * row["share_nonpositive"] for row in by_hour]
    axes[1].bar(hours, share, color="#9B3A4A", width=0.86)
    axes[1].set_xlim(-0.5, 23.5)
    axes[1].set_xticks(range(0, 24, 3))
    axes[1].set_xlabel("Hour of day, Europe/Athens")
    axes[1].set_ylabel("Share of quarter-hours (%)")
    axes[1].set_title("By hour of day", loc="left")

    n = stats["n"]
    n_neg = stats["n_negative"]
    n_zero = stats["n_zero"]
    fig.suptitle("Quarter-hours with a zero or negative price", x=0.01, ha="left", fontsize=14)
    fig.text(
        0.01,
        -0.04,
        f"{n_neg:,} negative and {n_zero:,} exact zeros, out of {n:,} priced quarter-hours "
        f"({100.0 * (n_neg + n_zero) / n:.1f}%). "
        "Source: HEnEx EL-DAM, 15-minute market clearing price, Mainland Greece.",
        ha="left",
        va="top",
        fontsize=7.5,
        color=COLORS["muted"],
    )
    save_figure(fig, FIGURES / "04_nonpositive_prices.png")


def _month_label(month: str) -> str:
    year, month_number = month.split("-")
    return f"{MONTHS[int(month_number) - 1]}\n{year[2:]}"
