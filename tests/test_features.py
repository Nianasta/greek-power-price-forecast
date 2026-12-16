"""The day-ahead information set, and a check that the README quotes the saved scores."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]

from grprices.features import (
    FEATURE_COLUMNS,
    add_price_lags,
    design_matrix,
    residual_mw,
    split_by_delivery_day,
)


class FeatureTests(unittest.TestCase):
    def test_residual_is_load_minus_wind_minus_solar(self):
        self.assertEqual(residual_mw(1000, 250, 300), 450)
        self.assertEqual(residual_mw(4000, 2500, 3000), -1500)

    def test_feature_list_is_the_day_ahead_information_set(self):
        self.assertEqual(
            FEATURE_COLUMNS,
            [
                "residual_fc_gw",
                "price_lag_24",
                "price_lag_168",
                "hour_sin",
                "hour_cos",
                "weekday_sin",
                "weekday_cos",
            ],
        )

    def test_design_matrix_has_only_those_columns(self):
        index = pd.date_range("2026-06-01", periods=48, freq="h", tz="UTC")
        local = index.tz_convert("Europe/Athens")
        frame = pd.DataFrame(
            {
                "residual_fc_mw": np.linspace(1000, 5000, len(index)),
                "price_lag_24": np.linspace(40, 90, len(index)),
                "price_lag_168": np.linspace(30, 80, len(index)),
                "hour_local": local.hour,
                "weekday": local.day_of_week,
                # Present on purpose. The matrix must ignore it.
                "residual_mw": np.linspace(9000, 1000, len(index)),
                "price_eur_mwh": np.arange(len(index), dtype=float),
            }
        )
        matrix = design_matrix(frame)
        self.assertEqual(list(matrix.columns), FEATURE_COLUMNS)
        self.assertTrue(matrix.notna().all().all())
        self.assertTrue((matrix["residual_fc_gw"] < 10).all())

    def test_price_lag_is_the_earlier_price(self):
        index = pd.date_range("2026-01-01", periods=200, freq="h", tz="UTC")
        frame = pd.DataFrame(
            {"timestamp_utc": index, "price_eur_mwh": np.arange(len(index), dtype=float)}
        )
        out = add_price_lags(frame)
        self.assertTrue(pd.isna(out.loc[0, "price_lag_24"]))
        self.assertTrue(pd.isna(out.loc[167, "price_lag_168"]))
        self.assertEqual(out.loc[24, "price_lag_24"], 0.0)
        self.assertEqual(out.loc[168, "price_lag_168"], 0.0)
        self.assertEqual(out.loc[100, "price_lag_24"], 76.0)
        self.assertLess(out.loc[100, "price_lag_24"], out.loc[100, "price_eur_mwh"])

    def test_lag_stays_missing_when_that_hour_is_missing(self):
        index = pd.date_range("2026-03-29", periods=48, freq="h", tz="UTC").delete(10)
        frame = pd.DataFrame(
            {"timestamp_utc": index, "price_eur_mwh": np.arange(len(index), dtype=float)}
        )
        out = add_price_lags(frame)
        missing = pd.Timestamp("2026-03-29", tz="UTC") + pd.Timedelta(hours=10)
        target = missing + pd.Timedelta(hours=24)
        row = out.loc[out["timestamp_utc"] == target].iloc[0]
        self.assertTrue(pd.isna(row["price_lag_24"]))

    def test_split_is_chronological(self):
        days = pd.date_range("2026-01-01", periods=80, freq="D", tz="UTC")
        frame = pd.DataFrame(
            {
                "date_local": [stamp.date() for stamp in days],
                "timestamp_utc": days,
                "price_eur_mwh": 1.0,
            }
        )
        train, test = split_by_delivery_day(frame, test_days=42)
        self.assertEqual(test["date_local"].nunique(), 42)
        self.assertLess(train["date_local"].max(), test["date_local"].min())
        self.assertLess(train["timestamp_utc"].max(), test["timestamp_utc"].min())


class ReadmeTests(unittest.TestCase):
    def test_readme_quotes_the_held_out_scores(self):
        metrics = json.loads((ROOT / "outputs" / "metrics.json").read_text())
        # The README uses a typographic minus for negative mean errors.
        readme = (ROOT / "README.md").read_text().replace("−", "-")
        models = metrics["evaluation"]["models"]
        for name in ("previous_day", "previous_week", "linear", "gradient_boosting"):
            scores = models[name]["test"]
            for field in ("mae", "rmse", "mean_error"):
                self.assertIn(f"{scores[field]:.2f}", readme)


if __name__ == "__main__":
    unittest.main()
