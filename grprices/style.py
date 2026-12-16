"""Shared chart style. Figures are meant to be read in the README."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

COLORS = {
    "actual": "#1C1C1C",
    "price": "#0F6E56",
    "residual": "#C4492C",
    "weekday": "#0F6E56",
    "weekend": "#C47B2B",
    "band": "#0F6E56",
    "negative": "#9B3A4A",
    "zero": "#C4A35A",
    "previous_day": "#8A8175",
    "previous_week": "#C47B2B",
    "linear": "#1F4E79",
    "gradient_boosting": "#0F6E56",
    "mae": "#0F6E56",
    "rmse": "#A9C3C0",
    "grid": "#E6E1D8",
    "muted": "#6E6A63",
}

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def apply_style() -> None:
    plt.rcParams.update(
        {
            "font.family": "DejaVu Sans",
            "font.size": 11,
            "axes.titlesize": 13,
            "axes.labelsize": 11,
            "axes.facecolor": "#FBFBF9",
            "axes.edgecolor": "#D9D3C9",
            "axes.labelcolor": "#222222",
            "axes.axisbelow": True,
            "axes.grid": True,
            "grid.color": COLORS["grid"],
            "grid.linewidth": 0.7,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "xtick.color": "#333333",
            "ytick.color": "#333333",
            "legend.frameon": False,
            "figure.facecolor": "white",
            "figure.dpi": 120,
            "savefig.dpi": 150,
            "savefig.bbox": "tight",
            "savefig.facecolor": "white",
        }
    )


def format_day(value) -> str:
    stamp = pd_timestamp(value)
    return f"{stamp.day} {MONTHS[stamp.month - 1]} {stamp.year}"


def pd_timestamp(value):
    import pandas as pd

    return pd.Timestamp(value)


def save_figure(fig, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path)
    plt.close(fig)
    print(f"Wrote {path}")
