"""Verifiche senza rete su dati didattici. Avvio: python -m unittest research.replay_v2.test_delay."""

import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pandas_market_calendars as cal

from research.replay_v2.engine import MINUTE, USD, Budget, Costs, Session, money

from .delay import VARIANTS, Leg, paired, plans, run, simulate


class DelayTests(unittest.TestCase):
    def setUp(self):
        start = datetime(2024, 7, 3, 13, 30, tzinfo=UTC)
        self.session = Session(start, start + 210 * MINUTE)
        self.arr = np.full((106, 4), 100 * USD, dtype=np.int64)
        self.arr[0, [0, 2]] = 99 * USD
        self.arr[30, [1, 3]] = money("100.01")
        self.cash = {k: Budget().cash for k in VARIANTS}

    def trade(self):
        return simulate(self.session, self.arr, self.cash, Costs())

    def test_times_and_levels(self):
        a, b, c = plans(self.session, self.arr)
        self.assertEqual(a.known, self.session.start + 30 * MINUTE)
        self.assertEqual(a.activate, self.session.start + 31 * MINUTE)
        self.assertEqual(c.known, self.session.start + 31 * MINUTE)
        self.assertEqual(b.activate, c.activate)
        self.assertEqual(c.activate, self.session.start + 32 * MINUTE)
        for key in ("limit", "stop", "tp1", "tp2", "expire", "flatten"):
            self.assertEqual(getattr(a, key), getattr(c, key))
        self.assertEqual(self.trade()["confirmed"], self.trade()["delayed"])

    def test_10_01_close_cannot_change_confirmation(self):
        before = plans(self.session, self.arr)
        self.arr[31, :] = [
            money("100.03"),
            money("100.1"),
            money("98.3"),
            money("98.7"),
        ]
        self.assertEqual(before, plans(self.session, self.arr))
        r = self.trade()
        self.assertEqual(r["baseline"].status, "stop")
        self.assertEqual(r["confirmed"].status, "timeout")

    def test_unchanged_10_00_excluded(self):
        self.arr[30, 3] = 100 * USD
        result = self.trade()
        self.assertEqual(result["confirmed"], Leg("filtered"))
        self.assertGreater(result["delayed"].qty, 0)
        self.arr[0, 0] = 100 * USD
        self.assertEqual(set(self.trade().values()), {Leg("absent")})

    def test_ceiling_cannot_move(self):
        self.arr[32, :] = 101 * USD
        result = self.trade()
        self.assertEqual(result["confirmed"].status, "over_cap")
        self.assertEqual(result["delayed"].status, "over_cap")

    def test_pairing(self):
        a = [Leg("stop", 1, net=-USD), Leg("timeout", 2, net=4 * USD), Leg("budget")]
        b = [
            Leg("filtered"),
            Leg("timeout", 2, net=7 * USD),
            Leg("timeout", 1, net=2 * USD),
        ]
        p = paired(a, b)
        self.assertEqual(p["net_delta_usd"], 6)
        self.assertEqual(p["lost_impact_usd"], 1)
        self.assertEqual(p["added_impact_usd"], 2)
        self.assertEqual(p["common_delta_usd"], 3)
        self.assertEqual(p["losses_avoided"], 1)

    def test_higher_entry_price_counts_as_cost(self):
        before = [Leg("timeout", 3, 10 * USD)]
        after = [Leg("timeout", 2, 11 * USD)]
        res = paired(before, after)
        self.assertEqual(res["common_entry_cost_usd"], 2)
        self.assertEqual(res["entry_cost_per_common_share_usd"], 1)
        self.assertEqual(res["common_qty_changed"], 1)

    def test_gap_exclusion_for_every_asset(self):
        month = cal.get_calendar("NYSE").schedule("2024-07-01", "2024-07-31")
        frames = []
        for start in month.market_open:
            f = pd.DataFrame(self.arr / USD, columns=["open", "high", "low", "close"])
            f["timestamp"] = pd.date_range(start, periods=106, freq="min")
            f["volume"] = 10000
            frames.append(f)
        merged = pd.concat(frames, ignore_index=True)
        with tempfile.TemporaryDirectory() as tmp:
            files = {k: Path(tmp) / f"{k}.csv" for k in ["A", "B"]}
            for k, file in files.items():
                source = merged.drop(30) if k == "A" else merged.drop(106)
                source.assign(symbol=k).to_csv(file, index=False)
            report = run(files, Path(tmp) / "results", "2024-07-01", "2024-07-31")
            self.assertEqual(report["excluded_for_all"], ["2024-07-01", "2024-07-02"])
            for s in files:
                v = report["results"][s]["base"]["variants"]
                self.assertEqual(v["baseline"]["trades"], len(month) - 2)
                self.assertEqual(v["confirmed"]["net_usd"], v["baseline"]["net_usd"])


if __name__ == "__main__":
    unittest.main()
