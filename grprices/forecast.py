"""Score a linear model and a small gradient-boosting model against two naive rules.

Both models see the same matrix (`FEATURE_COLUMNS`). Hyperparameters are fixed
in this file. They are not searched on the held-out weeks.
"""

from __future__ import annotations

import os
from datetime import timedelta

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import LinearRegression

from grprices.config import FIGURES, OUTPUTS, TEST_DAYS, TIMEZONE
from grprices.features import FEATURE_COLUMNS, design_matrix, modeling_frame, split_by_delivery_day
from grprices.style import COLORS, apply_style, format_day, save_figure

import matplotlib.pyplot as plt

GBM_PARAMS = {
    "loss": "squared_error",
    "learning_rate": 0.08,
    "max_iter": 250,
    "max_leaf_nodes": 16,
    "min_samples_leaf": 25,
    "l2_regularization": 0.1,
    "early_stopping": False,
    "random_state": 42,
}

MODEL_ORDER = ("previous_day", "previous_week", "linear", "gradient_boosting")
MODEL_LABELS = {
    "previous_day": "Previous day",
    "previous_week": "Previous week",
    "linear": "Linear regression",
    "gradient_boosting": "Gradient boosting",
}


def evaluate(hourly: pd.DataFrame) -> dict:
    apply_style()
    model_rows = modeling_frame(hourly)
    train, test = split_by_delivery_day(model_rows, TEST_DAYS)
    train_x = design_matrix(train)
    test_x = design_matrix(test)
    train_y = train["price_eur_mwh"].to_numpy(dtype=float)
    test_y = test["price_eur_mwh"].to_numpy(dtype=float)

    linear = LinearRegression()
    linear.fit(train_x, train_y)
    gbm = HistGradientBoostingRegressor(**GBM_PARAMS)
    gbm.fit(train_x, train_y)

    predictions = {
        "previous_day": {
            "train": train["price_lag_24"].to_numpy(dtype=float),
            "test": test["price_lag_24"].to_numpy(dtype=float),
        },
        "previous_week": {
            "train": train["price_lag_168"].to_numpy(dtype=float),
            "test": test["price_lag_168"].to_numpy(dtype=float),
        },
        "linear": {
            "train": linear.predict(train_x),
            "test": linear.predict(test_x),
        },
        "gradient_boosting": {
            "train": gbm.predict(train_x),
            "test": gbm.predict(test_x),
        },
    }

    models = {}
    for name in MODEL_ORDER:
        models[name] = {
            "label": MODEL_LABELS[name],
            "test": _scores(test_y, predictions[name]["test"]),
            "train_period": _scores(train_y, predictions[name]["train"]),
        }

    scored = test.copy()
    scored["yhat_previous_day"] = predictions["previous_day"]["test"]
    scored["yhat_previous_week"] = predictions["previous_week"]["test"]
    scored["yhat_linear"] = predictions["linear"]["test"]
    scored["yhat_gradient_boosting"] = predictions["gradient_boosting"]["test"]
    _write_predictions(scored)

    by_hour = _errors_by_hour(scored)
    by_quintile = _errors_by_quintile(scored)
    best_days, worst_days = _daily_extremes(scored)
    week = _sample_week(scored)
    comparison = _comparison(scored, models)

    _plot_error_bars(models, test)
    _plot_sample_week(scored, week)
    _plot_where(by_hour, by_quintile)

    return {
        "test_days_requested": TEST_DAYS,
        "train_start": str(train["date_local"].min()),
        "train_end": str(train["date_local"].max()),
        "test_start": str(test["date_local"].min()),
        "test_end": str(test["date_local"].max()),
        "n_train": int(len(train)),
        "n_test": int(len(test)),
        "n_train_days": int(train["date_local"].nunique()),
        "n_test_days": int(test["date_local"].nunique()),
        "features": list(FEATURE_COLUMNS),
        "gbm_params": GBM_PARAMS,
        "models": models,
        "linear_coefficients": {
            "intercept": float(linear.intercept_),
            "by_feature": {
                name: float(coef) for name, coef in zip(FEATURE_COLUMNS, linear.coef_, strict=True)
            },
        },
        "comparison": comparison,
        "by_hour": by_hour,
        "by_residual_quintile": by_quintile,
        "largest_daily_improvements": best_days,
        "largest_daily_deteriorations": worst_days,
        "sample_week": week,
    }


def _scores(actual: np.ndarray, predicted: np.ndarray) -> dict:
    error = predicted - actual
    return {
        "n": int(actual.shape[0]),
        "mae": float(np.mean(np.abs(error))),
        "rmse": float(np.sqrt(np.mean(error**2))),
        "mean_error": float(np.mean(error)),
    }


def _comparison(scored: pd.DataFrame, models: dict) -> dict:
    actual = scored["price_eur_mwh"].to_numpy(dtype=float)
    gbm = np.abs(scored["yhat_gradient_boosting"].to_numpy(dtype=float) - actual)
    day = np.abs(scored["yhat_previous_day"].to_numpy(dtype=float) - actual)
    day_mae = models["previous_day"]["test"]["mae"]
    return {
        "gbm_mae_skill_vs_previous_day": float(1.0 - models["gradient_boosting"]["test"]["mae"] / day_mae),
        "linear_mae_skill_vs_previous_day": float(1.0 - models["linear"]["test"]["mae"] / day_mae),
        "gbm_mae_skill_vs_previous_week": float(
            1.0 - models["gradient_boosting"]["test"]["mae"] / models["previous_week"]["test"]["mae"]
        ),
        "share_hours_gbm_strictly_better_than_previous_day": float(np.mean(gbm < day)),
        "share_hours_gbm_strictly_worse_than_previous_day": float(np.mean(gbm > day)),
        "share_hours_gbm_tied_with_previous_day": float(np.mean(gbm == day)),
    }


def _errors_by_hour(scored: pd.DataFrame) -> list[dict]:
    rows = []
    for hour, group in scored.groupby("hour_local"):
        actual = group["price_eur_mwh"]
        mae_day = float((group["yhat_previous_day"] - actual).abs().mean())
        mae_week = float((group["yhat_previous_week"] - actual).abs().mean())
        mae_linear = float((group["yhat_linear"] - actual).abs().mean())
        mae_gbm = float((group["yhat_gradient_boosting"] - actual).abs().mean())
        rows.append(
            {
                "hour": int(hour),
                "n": int(len(group)),
                "mae_previous_day": mae_day,
                "mae_previous_week": mae_week,
                "mae_linear": mae_linear,
                "mae_gradient_boosting": mae_gbm,
                "mae_reduction_vs_previous_day": mae_day - mae_gbm,
            }
        )
    return rows


def _errors_by_quintile(scored: pd.DataFrame) -> list[dict]:
    working = scored.copy()
    working["quintile"] = pd.qcut(working["residual_fc_mw"], 5, labels=False, duplicates="drop")
    rows = []
    for quintile, group in working.groupby("quintile"):
        actual = group["price_eur_mwh"]
        mae_day = float((group["yhat_previous_day"] - actual).abs().mean())
        mae_linear = float((group["yhat_linear"] - actual).abs().mean())
        mae_gbm = float((group["yhat_gradient_boosting"] - actual).abs().mean())
        rows.append(
            {
                "quintile": int(quintile) + 1,
                "n": int(len(group)),
                "residual_fc_gw_min": float(group["residual_fc_mw"].min() / 1000.0),
                "residual_fc_gw_max": float(group["residual_fc_mw"].max() / 1000.0),
                "mean_price": float(actual.mean()),
                "mae_previous_day": mae_day,
                "mae_linear": mae_linear,
                "mae_gradient_boosting": mae_gbm,
                "mae_reduction_vs_previous_day": mae_day - mae_gbm,
            }
        )
    return rows


def _daily_extremes(scored: pd.DataFrame) -> tuple[list[dict], list[dict]]:
    rows = []
    for day, group in scored.groupby("date_local"):
        actual = group["price_eur_mwh"]
        mae_day = float((group["yhat_previous_day"] - actual).abs().mean())
        mae_gbm = float((group["yhat_gradient_boosting"] - actual).abs().mean())
        rows.append(
            {
                "date": str(day),
                "n": int(len(group)),
                "mean_price": float(actual.mean()),
                "max_price": float(actual.max()),
                "min_price": float(actual.min()),
                "mae_previous_day": mae_day,
                "mae_gradient_boosting": mae_gbm,
                "mae_reduction_vs_previous_day": mae_day - mae_gbm,
            }
        )
    daily = pd.DataFrame(rows)
    best = daily.nlargest(3, "mae_reduction_vs_previous_day")
    worst = daily.nsmallest(3, "mae_reduction_vs_previous_day")
    return _records(best), _records(worst)


def _records(frame: pd.DataFrame) -> list[dict]:
    records = frame.to_dict(orient="records")
    clean = []
    for record in records:
        clean.append({key: (float(value) if isinstance(value, (np.floating, float)) else value) for key, value in record.items()})
        clean[-1]["n"] = int(record["n"])
    return clean


def _sample_week(scored: pd.DataFrame) -> dict:
    dates = set(scored["date_local"])
    sundays = [day for day in dates if day.weekday() == 6]
    if sundays:
        sunday = max(sundays)
        monday = sunday - timedelta(days=6)
        days = [monday + timedelta(days=offset) for offset in range(7)]
        if not all(day in dates for day in days):
            days = sorted(dates)[-7:]
    else:
        days = sorted(dates)[-7:]
    week = scored.loc[scored["date_local"].isin(days)]
    actual = week["price_eur_mwh"]
    maes = {
        "previous_day": float((week["yhat_previous_day"] - actual).abs().mean()),
        "previous_week": float((week["yhat_previous_week"] - actual).abs().mean()),
        "linear": float((week["yhat_linear"] - actual).abs().mean()),
        "gradient_boosting": float((week["yhat_gradient_boosting"] - actual).abs().mean()),
    }
    return {
        "start": str(min(days)),
        "end": str(max(days)),
        "n": int(len(week)),
        "mae": maes,
    }


def _write_predictions(scored: pd.DataFrame) -> None:
    columns = [
        "timestamp_utc",
        "timestamp_local",
        "date_local",
        "hour_local",
        "price_eur_mwh",
        "residual_fc_mw",
        "yhat_previous_day",
        "yhat_previous_week",
        "yhat_linear",
        "yhat_gradient_boosting",
    ]
    output = scored[columns].copy()
    output["timestamp_utc"] = output["timestamp_utc"].dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    output["timestamp_local"] = output["timestamp_local"].dt.strftime("%Y-%m-%dT%H:%M:%S%z")
    output["date_local"] = output["date_local"].astype(str)
    OUTPUTS.mkdir(parents=True, exist_ok=True)
    path = OUTPUTS / "predictions_test.csv"
    output.to_csv(path, index=False)
    print(f"Wrote {path}")


def _plot_error_bars(models: dict, test: pd.DataFrame) -> None:
    fig, ax = plt.subplots(figsize=(9.2, 4.8), constrained_layout=True)
    labels = [MODEL_LABELS[name] for name in MODEL_ORDER]
    mae = [models[name]["test"]["mae"] for name in MODEL_ORDER]
    rmse = [models[name]["test"]["rmse"] for name in MODEL_ORDER]
    y = np.arange(len(labels))
    ax.barh(y + 0.17, mae, height=0.32, color=COLORS["mae"], label="MAE")
    ax.barh(y - 0.17, rmse, height=0.32, color=COLORS["rmse"], label="RMSE")
    span = max(rmse + mae)
    for index, (mae_value, rmse_value) in enumerate(zip(mae, rmse)):
        ax.text(mae_value + span * 0.015, index + 0.17, f"{mae_value:.1f}", va="center", fontsize=8.5, color="#0F6E56")
        ax.text(rmse_value + span * 0.015, index - 0.17, f"{rmse_value:.1f}", va="center", fontsize=8.5, color="#5E746F")
    ax.set_yticks(y)
    ax.set_yticklabels(labels)
    ax.invert_yaxis()
    ax.set_xlim(0, span * 1.18)
    ax.set_xlabel("EUR/MWh on the held-out delivery days")
    ax.set_title("Held-out error", loc="left")
    ax.legend(loc="lower right")
    fig.text(
        0.0,
        -0.04,
        f"Test delivery days, {format_day(test['date_local'].min())} to "
        f"{format_day(test['date_local'].max())} ({len(test)} hours). Lower is better. "
        "Mean error is in the results table; it is not drawn here. Prices: HEnEx EL-DAM.",
        ha="left",
        va="top",
        fontsize=7.5,
        color=COLORS["muted"],
    )
    save_figure(fig, FIGURES / "05_test_errors.png")


def _plot_sample_week(scored: pd.DataFrame, week_meta: dict) -> None:
    start = pd.to_datetime(week_meta["start"]).date()
    end = pd.to_datetime(week_meta["end"]).date()
    week = scored.loc[(scored["date_local"] >= start) & (scored["date_local"] <= end)].copy()
    x = week["timestamp_local"].dt.tz_convert(TIMEZONE).dt.tz_localize(None)
    fig, ax = plt.subplots(figsize=(10.6, 5.0), constrained_layout=True)
    ax.axhline(0, color="#D5D0C8", linewidth=0.8, zorder=0)
    ax.plot(x, week["price_eur_mwh"], color=COLORS["actual"], linewidth=2.0, label="Actual", zorder=4)
    ax.plot(x, week["yhat_gradient_boosting"], color=COLORS["gradient_boosting"], linewidth=1.7, label="Gradient boosting", zorder=3)
    ax.plot(x, week["yhat_linear"], color=COLORS["linear"], linewidth=1.25, label="Linear regression", zorder=2)
    ax.plot(
        x,
        week["yhat_previous_day"],
        color=COLORS["previous_day"],
        linewidth=1.15,
        linestyle="--",
        label="Previous day",
        zorder=1,
    )
    midnight = pd.to_datetime(week_meta["start"])
    ticks = [midnight + pd.Timedelta(days=offset) for offset in range(7)]
    ax.set_xticks(ticks)
    ax.set_xticklabels([f"{stamp.strftime('%a')}\n{stamp.day} {stamp.strftime('%b')}" for stamp in ticks])
    ax.set_xlim(x.min(), x.max())
    ax.set_ylabel("Day-ahead price (EUR/MWh)")
    ax.set_title("Actual and forecast price, one held-out week", loc="left", pad=28)
    ax.legend(
        loc="lower center",
        bbox_to_anchor=(0.5, 1.0),
        ncol=4,
        frameon=False,
        fontsize=9,
        borderaxespad=0.2,
    )
    mae = week_meta["mae"]
    fig.text(
        0.0,
        -0.06,
        f"{format_day(week_meta['start'])} to {format_day(week_meta['end'])}, the last full Monday–Sunday in the test set. "
        f"MAE that week: gradient boosting {mae['gradient_boosting']:.1f}, "
        f"linear {mae['linear']:.1f}, previous day {mae['previous_day']:.1f} EUR/MWh.",
        ha="left",
        va="top",
        fontsize=7.5,
        color=COLORS["muted"],
    )
    save_figure(fig, FIGURES / "06_sample_week.png")


def _plot_where(by_hour: list[dict], by_quintile: list[dict]) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(11.4, 5.0), constrained_layout=True)
    hours = [row["hour"] for row in by_hour]
    axes[0].plot(hours, [row["mae_previous_day"] for row in by_hour], color=COLORS["previous_day"], linewidth=1.8, linestyle="--", label="Previous day")
    axes[0].plot(hours, [row["mae_linear"] for row in by_hour], color=COLORS["linear"], linewidth=1.7, label="Linear regression")
    axes[0].plot(hours, [row["mae_gradient_boosting"] for row in by_hour], color=COLORS["gradient_boosting"], linewidth=2.0, label="Gradient boosting")
    axes[0].set_xlim(0, 23)
    axes[0].set_xticks(range(0, 24, 3))
    axes[0].set_xlabel("Hour of day, Europe/Athens")
    axes[0].set_ylabel("MAE (EUR/MWh)")
    axes[0].set_title("By hour of day", loc="left")
    axes[0].legend(loc="upper left", fontsize=8.5)

    x = np.arange(len(by_quintile))
    width = 0.26
    axes[1].bar(x - width, [row["mae_previous_day"] for row in by_quintile], width=width, color=COLORS["previous_day"], label="Previous day")
    axes[1].bar(x, [row["mae_linear"] for row in by_quintile], width=width, color=COLORS["linear"], label="Linear regression")
    axes[1].bar(x + width, [row["mae_gradient_boosting"] for row in by_quintile], width=width, color=COLORS["gradient_boosting"], label="Gradient boosting")
    axes[1].set_xticks(x)
    axes[1].set_xticklabels(
        [f"Q{row['quintile']}\n{row['residual_fc_gw_min']:.1f}–{row['residual_fc_gw_max']:.1f}" for row in by_quintile]
    )
    axes[1].set_xlabel("Forecast residual load (GW), test-set quintiles")
    axes[1].set_ylabel("MAE (EUR/MWh)")
    axes[1].set_title("By forecast residual load", loc="left")
    axes[1].legend(loc="upper left", fontsize=8.5)
    fig.suptitle("Where the model is closer than copying yesterday", x=0.01, ha="left", fontsize=14)
    fig.text(
        0.01,
        -0.05,
        "Held-out delivery days only. A lower bar or line is a smaller absolute error. "
        "Quintile ranges are the forecast of residual load, not the realized value.",
        ha="left",
        va="top",
        fontsize=7.5,
        color=COLORS["muted"],
    )
    save_figure(fig, FIGURES / "07_where_the_model_helps.png")
