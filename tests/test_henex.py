"""The HEnEx clearing price is one value per period, on the Athens clock."""

from __future__ import annotations

import io
import unittest
from datetime import datetime

import pandas as pd

from grprices.henex import clearing_prices, parse_results_workbook


class HenexTests(unittest.TestCase):
    def test_repeated_asset_rows_collapse_to_one_price(self):
        records = pd.DataFrame(
            {
                "delivery_mtu": ["2026-01-02 00:00:00", "2026-01-02 00:00:00", "2026-01-02 00:15:00"],
                "sort": [1, 1, 2],
                "mcp": [10.5, 10.5, 11],
            }
        )
        out = clearing_prices(records)
        self.assertEqual(list(out["day_ahead_price_eur_mwh"]), [10.5, 11.0])
        self.assertEqual(out["timestamp"].iloc[0], "2026-01-02T01:00:00+02:00")
        self.assertEqual(out["timestamp"].iloc[1], "2026-01-02T01:15:00+02:00")

    def test_disagreeing_clearing_prices_are_rejected(self):
        records = pd.DataFrame(
            {
                "delivery_mtu": ["2026-01-02 00:00:00", "2026-01-02 00:00:00"],
                "sort": [1, 1],
                "mcp": [10.0, 12.0],
            }
        )
        with self.assertRaises(RuntimeError):
            clearing_prices(records)

    def test_spring_forward_lands_on_the_athens_clock(self):
        records = pd.DataFrame(
            {
                "delivery_mtu": [
                    "2026-03-29 01:30:00",
                    "2026-03-29 01:45:00",
                    "2026-03-29 03:00:00",
                    "2026-03-29 03:15:00",
                ],
                "sort": [1, 2, 3, 4],
                "mcp": [1, 2, 3, 4],
            }
        )
        out = clearing_prices(records)
        self.assertEqual(
            list(out["timestamp"]),
            [
                "2026-03-29T02:30:00+02:00",
                "2026-03-29T02:45:00+02:00",
                "2026-03-29T04:00:00+03:00",
                "2026-03-29T04:15:00+03:00",
            ],
        )

    def test_fall_back_repeats_the_athens_hour(self):
        records = pd.DataFrame(
            {
                "delivery_mtu": [
                    "2026-10-25 01:45:00",
                    "2026-10-25 02:00:00",
                    "2026-10-25 02:15:00",
                    "2026-10-25 02:30:00",
                    "2026-10-25 02:45:00",
                    "2026-10-25 02:00:00",
                    "2026-10-25 02:15:00",
                    "2026-10-25 02:30:00",
                    "2026-10-25 02:45:00",
                    "2026-10-25 03:00:00",
                ],
                "sort": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10],
                "mcp": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10],
            }
        )
        out = clearing_prices(records)
        self.assertEqual(out["timestamp"].iloc[0], "2026-10-25T02:45:00+03:00")
        self.assertEqual(out["timestamp"].iloc[1], "2026-10-25T03:00:00+03:00")
        self.assertEqual(out["timestamp"].iloc[4], "2026-10-25T03:45:00+03:00")
        self.assertEqual(out["timestamp"].iloc[5], "2026-10-25T03:00:00+02:00")
        self.assertEqual(out["timestamp"].iloc[9], "2026-10-25T04:00:00+02:00")

    def test_workbook_uses_the_mcp_column(self):
        from openpyxl import Workbook

        book = Workbook()
        sheet = book.active
        sheet.append(
            [
                "TARGET",
                "BIDDING_ZONE_DESCR",
                "SIDE_DESCR",
                "DDAY",
                "ASSET_DESCR",
                "CLASSIFICATION",
                "DELIVERY_MTU",
                "DELIVERY_DURATION",
                "SORT",
                "MCP",
                "TOTAL_TRADES",
                "PUB_TIME",
                "VER",
            ]
        )
        published = datetime(2026, 1, 1, 14, 0)
        for asset in ("GR-AL", "LOAD"):
            sheet.append(
                [
                    "DAM",
                    "Mainland Greece",
                    "Buy",
                    "20260102",
                    asset,
                    "Exports",
                    datetime(2026, 1, 2, 0, 0),
                    15,
                    1,
                    10.5,
                    1,
                    published,
                    1,
                ]
            )
        sheet.append(
            [
                "DAM",
                "Mainland Greece",
                "Buy",
                "20260102",
                "GR-AL",
                "Exports",
                datetime(2026, 1, 2, 0, 15),
                15,
                2,
                11,
                1,
                published,
                1,
            ]
        )
        buffer = io.BytesIO()
        book.save(buffer)
        out = parse_results_workbook(buffer.getvalue())
        self.assertEqual(list(out["day_ahead_price_eur_mwh"]), [10.5, 11.0])
        self.assertEqual(out["timestamp"].iloc[0], "2026-01-02T01:00:00+02:00")


if __name__ == "__main__":
    unittest.main()
