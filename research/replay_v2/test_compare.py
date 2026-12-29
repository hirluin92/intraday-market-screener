"""Invarianti dei periodi di confronto e della contabilità, dati inventati."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd
import pandas_market_calendars as cal

from .compare import data, run, split_sessions
from .external import verify


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        support = TemporaryDirectory()
        self.addCleanup(support.cleanup)
        self.tmp = Path(support.name)
        self.csv = self.tmp / "input.csv"
        schedule = cal.get_calendar("NYSE").schedule("2024-01-02", "2024-01-31")
        self.starts = schedule.market_open.to_list()
        t = pd.DatetimeIndex(
            [
                stamp
                for start in self.starts
                for stamp in pd.date_range(start, periods=106, freq="min")
            ]
        )
        self.df = pd.DataFrame(
            {
                "timestamp": t,
                "symbol": "TEST",
                "open": 100.0,
                "low": 99.95,
                "high": 100.05,
                "close": 100.03,
                "volume": 10,
            }
        )
        self.df.to_csv(self.csv, index=False)

    def test_change_tail_does_not_change_selection(self):
        original = run(self.csv, "TEST", self.tmp / "a")
        mask = self.df.timestamp >= self.starts[-3]
        self.df.loc[mask, "high"] = 104.0
        self.df.to_csv(self.csv, index=False)
        changed = run(self.csv, "TEST", self.tmp / "b")
        self.assertEqual(original["selection"], changed["selection"])
        self.assertEqual(original["winner"], changed["winner"])
        self.assertNotEqual(original["final"], changed["final"])

    def test_duplicate_rejected(self):
        pd.concat([self.df, self.df.iloc[:1]]).to_csv(self.csv, index=False)
        with self.assertRaises(ValueError):
            data(self.csv, "TEST")

    def test_gap_reported_without_forward_fill(self):
        df = data(self.csv, "TEST").drop(
            [self.starts[0], self.starts[1] + pd.Timedelta(minutes=40)]
        )
        _, gaps, _ = split_sessions(df, "2024-01-02", "2024-01-31")
        self.assertEqual(gaps["opening_gap"], ["2024-01-02"])
        self.assertEqual(gaps["replay_gap"], ["2024-01-03"])

    def test_fees_and_cash_reconcile(self):
        out = self.tmp / "a"
        res = run(self.csv, "TEST", out)
        period = res["final"]["base"]
        self.assertEqual(period["cash"]["net_usd"], 0)
        fills = pd.read_csv(out / "fills.csv")
        x = fills.query("period=='final' and costs=='base' and rule=='daily'")
        self.assertEqual(
            x.loc[x.event == "buy", "qty"].sum(), x.loc[x.event != "buy", "qty"].sum()
        )
        flow = (x.qty * x.price).where(x.event != "buy", -x.qty * x.price) - x.fee
        self.assertAlmostEqual(flow.sum(), period["daily"]["net_usd"], 5)
        sealed = json.loads((out / "selection.json").read_text())
        self.assertNotIn("final", sealed)

    def test_external_overlapping_sample_fails(self):
        run(self.csv, "TEST", self.tmp / "a")
        with self.assertRaises(ValueError):
            verify(self.csv, self.tmp / "a" / "selection.json", self.tmp / "b")
