"""Verifiche sintetiche per check_spy. Nessun accesso di rete o a dati privati."""

import tempfile
import unittest
from pathlib import Path

import pandas as pd

from .check_spy import read, stats, volume_tests


class Checks(unittest.TestCase):
    def setUp(self):
        self.grid = pd.date_range("2024-07-03 13:30", periods=210, freq="min", tz="UTC")
        self.v = pd.DataFrame({"archive": 100.0, "sip": 100.0}, index=self.grid)

    def test_strict_vs_inclusive(self):
        self.v.loc[self.grid[5:10], "sip"] = 122
        self.v.loc[self.grid[10:15], "sip"] = 149
        rows, points = volume_tests(self.v, 5)
        self.assertEqual(rows[0]["tested"], 41)
        self.assertEqual(rows[0]["changed"], 1)
        self.assertEqual(points[0]["start_utc"], self.grid[10].isoformat())
        self.assertEqual(rows[1]["tested"], 23)
        self.assertEqual(rows[1]["changed"], 0)

    def test_ma_and_previous(self):
        # La media include la ventesima barra.
        self.v.loc[self.grid[95:100], "sip"] = 132
        rows, _ = volume_tests(self.v, 5)
        self.assertEqual(rows[1]["changed"], 0)  # 132 / 101,6
        self.assertEqual(rows[2]["changed"], 1)
        self.v.loc[self.grid[95:100], "sip"] = 133
        rows, _ = volume_tests(self.v, 5)
        self.assertEqual(rows[1]["changed"], 1)
        self.assertEqual(rows[1]["sip_only"], 1)
        self.assertEqual(rows[1]["archive_only"], 0)

    def test_gap_not_forward_filled(self):
        self.v.loc[self.grid[95], "sip"] = float("nan")
        rows, _ = volume_tests(self.v, 5)
        self.assertEqual(rows[0]["tested"], 39)
        self.assertEqual(rows[1]["tested"], 3)
        self.assertEqual(rows[2]["tested"], 3)

    def test_cent_exact(self):
        values = pd.DataFrame(
            {"open": [0, 10000, 0], "close": [9999, 0, 10001]}, index=self.grid[:3]
        )
        result = stats(values, self.v.iloc[:3])
        self.assertEqual(result["minutes_any_ge_cent"], 2)
        self.assertEqual(result["minutes_any_gt_cent"], 1)
        self.assertEqual(result["price_fields"], 6)

    def test_input_rejects_duplicate_and_off_grid(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "in.csv"
            df = pd.DataFrame(
                {
                    "timestamp": self.grid,
                    "symbol": "SPY",
                    "open": 534.03,
                    "high": 534.04,
                    "low": 534.00,
                    "close": 534.02,
                    "volume": 112.0,
                }
            )
            df.to_csv(f, index=False)
            prices, _ = read(f, self.grid)
            self.assertEqual(int((prices.high - prices.open).min()), 10000)
            self.assertRaises(ValueError, read, f, self.grid[1:])
            pd.concat([df, df.head(1)]).to_csv(f, index=False)
            self.assertRaises(ValueError, read, f, self.grid)


if __name__ == "__main__":
    unittest.main()
