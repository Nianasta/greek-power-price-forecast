"""Paths, the sample window, and the day-ahead split.

The window is fixed so a later re-download does not silently grow the sample
and change the numbers in the README.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_RAW = ROOT / "data" / "raw"
DATA_PROCESSED = ROOT / "data" / "processed"
OUTPUTS = ROOT / "outputs"
FIGURES = OUTPUTS / "figures"

API_BASE = "https://api.energy-charts.info"
COUNTRY = "gr"
BIDDING_ZONE = "GR"
TIMEZONE = "Europe/Athens"

# Inclusive local days requested from the API.
START_DAY = "2025-12-16"
END_DAY = "2026-12-16"

# Held-out evaluation: the most recent six weeks of delivery days.
TEST_DAYS = 42

USER_AGENT = "greek-day-ahead-prices/1.0 (educational portfolio analysis)"
