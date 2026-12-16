"""Run the download, the charts, and the held-out evaluation."""

from __future__ import annotations

import argparse
import json
import platform
from datetime import date, datetime, timezone

import matplotlib
import numpy as np
import pandas as pd
import sklearn

from grprices import __version__
from grprices.config import OUTPUTS
from grprices.download import download
from grprices.explore import explore
from grprices.forecast import evaluate
from grprices.prepare import build_hourly


def run(refresh: bool = False) -> dict:
    meta = download(refresh=refresh)
    hourly, quarter, quality = build_hourly()
    description = explore(hourly, quarter)
    evaluation = evaluate(hourly)
    payload = {
        "project_version": __version__,
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "versions": {
            "python": platform.python_version(),
            "pandas": pd.__version__,
            "numpy": np.__version__,
            "matplotlib": matplotlib.__version__,
            "scikit-learn": sklearn.__version__,
        },
        "source": _source_summary(meta),
        "quality": quality,
        "description": description,
        "evaluation": evaluation,
    }
    OUTPUTS.mkdir(parents=True, exist_ok=True)
    path = OUTPUTS / "metrics.json"
    path.write_text(json.dumps(_json_ready(payload), indent=2) + "\n")
    print(f"Wrote {path}")
    _print_summary(payload)
    return payload


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Download Greek day-ahead data, draw the charts, and score the forecast."
    )
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="Download again even if data/raw already exists.",
    )
    args = parser.parse_args(argv)
    run(refresh=args.refresh)


def _source_summary(meta: dict) -> dict:
    fundamentals = meta["fundamentals"]
    by_name = {item["name"]: item for item in fundamentals["requests"]}
    return {
        "retrieved_at_utc": meta.get("retrieved_at_utc"),
        "start_day": meta.get("start_day"),
        "end_day": meta.get("end_day"),
        "price": meta["prices"],
        "fundamentals_provider": fundamentals.get("provider"),
        "fundamentals_url": fundamentals.get("provider_url"),
        "fundamentals_retrieved_at_utc": fundamentals.get("retrieved_at_utc"),
        "public_power": _request_brief(by_name["public_power"]),
        "forecasts": [
            _request_brief(by_name[name])
            for name in ("forecast_load", "forecast_solar", "forecast_wind_onshore")
        ],
    }


def _request_brief(item: dict) -> dict:
    return {
        "name": item["name"],
        "url": item["url"],
        "resolution": item.get("resolution"),
        "unit": item.get("unit"),
        "timezone": item.get("timezone"),
        "bidding_zone": item.get("bidding_zone"),
        "country": item.get("country"),
        "license": item.get("license"),
        "available_from": item.get("available_from"),
        "available_until": item.get("available_until"),
        "n_rows": item.get("n_rows"),
    }


def _print_summary(payload: dict) -> None:
    price = payload["source"]["price"]
    quarter = payload["description"]["quarter_hour_prices"]
    realized = payload["description"]["realized_residual"]
    forecast = payload["description"]["forecast_residual"]
    evaluation = payload["evaluation"]
    print("\nGreek day-ahead prices")
    print(f"  zone {price['bidding_zone']}  {price['available_from']}  →  {price['available_until']}")
    print(f"  resolution {price['resolution']}  rows {price['n_rows']}")
    print(
        f"  quarter-hour mean {quarter['mean']:.2f}  median {quarter['median']:.2f}  "
        f"min {quarter['min']:.2f}  max {quarter['max']:.2f}"
    )
    print(
        f"  negative {quarter['n_negative']}  zero {quarter['n_zero']}  "
        f"at minimum {quarter['n_at_min']}"
    )
    print(
        f"  residual correlation  realized pearson {realized['pearson']:.3f}  "
        f"forecast pearson {forecast['pearson']:.3f}"
    )
    print(
        f"  test {evaluation['test_start']} → {evaluation['test_end']}  "
        f"n_test {evaluation['n_test']}  n_train {evaluation['n_train']}"
    )
    print(f"  {'model':<22} {'MAE':>8} {'RMSE':>8} {'bias':>8}")
    for name, row in evaluation["models"].items():
        test = row["test"]
        print(f"  {row['label']:<22} {test['mae']:8.2f} {test['rmse']:8.2f} {test['mean_error']:8.2f}")
    coef = evaluation["linear_coefficients"]
    print(f"  linear intercept {coef['intercept']:.2f}")
    for name, value in coef["by_feature"].items():
        print(f"    {name:<16} {value:8.3f}")
    comparison = evaluation["comparison"]
    print(
        "  GBM skill vs previous day "
        f"{comparison['gbm_mae_skill_vs_previous_day']:.3f}  "
        f"better on {100 * comparison['share_hours_gbm_strictly_better_than_previous_day']:.1f}% of hours"
    )
    week = evaluation["sample_week"]
    print(f"  sample week {week['start']} → {week['end']}  MAE {week['mae']}")


def _json_ready(value):
    if isinstance(value, dict):
        return {str(key): _json_ready(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_ready(item) for item in value]
    if isinstance(value, np.ndarray):
        return _json_ready(value.tolist())
    if isinstance(value, (np.floating, float)):
        value = float(value)
        if np.isnan(value) or np.isinf(value):
            return None
        return value
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.bool_, bool)):
        return bool(value)
    if isinstance(value, (pd.Timestamp, datetime, date)):
        return value.isoformat()
    if value is None or isinstance(value, (str, int)):
        return value
    return str(value)
