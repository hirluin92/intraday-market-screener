"""Offline sequencing checks. Compile fills.cpp as fills.so before running this file.

The fixtures here are deliberately synthetic edge cases, never performance data.
"""
import contextlib
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

from replay_original import (
    FILL, _price_stale_fields, compute_pattern_staleness_fields,
    paths, prepare, validate_opportunity,
)

# Long 100 limit / 99 stop / 101 and 102 targets. Last minute open = deadline.
FLAT = (100., 100.3, 99.8, 100.)
MISS = (100.3, 100.5, 100.2, 100.4)
EMPTY = (np.nan,)*4


def order(bars, *, start=0, scan=4, hold=10, trail=False, short=False):
    side = -1 if short else 1
    levels = [100., 100.-side, 100.+side, 100.+2*side]
    request = [start, len(bars)-1, scan, hold, side, *levels]
    row = paths([request], bars, trail)[0]
    return SimpleNamespace(**dict(zip(FILL, row)))


class MinutePaths(unittest.TestCase):
    def test_limit_must_trade_through(self):
        r = order([(100.4, 101, 100, 100.5), MISS, FLAT, FLAT], scan=2)
        self.assertEqual((r.fill, r.end), (-1, 1))

    def test_ignore_all_prices_before_activation(self):
        r = order([(100, 150, 40, 100), MISS, FLAT, FLAT], start=1)
        self.assertEqual((r.fill, r.end, r.why2), (2, 3, 3))

    def test_marketable_limit_gets_open_price(self):
        r = order([(99.7, 100.2, 99.6, 100), FLAT])
        self.assertEqual((r.price, r.x2), (99.7, 100.))

    def test_stop_first_when_both_levels_hit(self):
        r = order([(100, 103, 98, 102.2), FLAT])
        self.assertEqual((r.why1, r.why2, r.x1, r.x2), (2, 2, 99, 99))

    def test_stop_gap_uses_worse_open(self):
        r = order([FLAT, (97.2, 100, 97, 99.5), FLAT])
        self.assertEqual((r.end, r.why2, r.x2), (1, 2, 97.2))

    def test_pre_fill_high_cannot_take_profit(self):
        r = order([(101, 103, 99.8, 100.4), FLAT])
        self.assertEqual((r.price, r.x1, r.x2, r.why1), (100, 100, 100, 3))

    def test_close_proves_target_after_intraminute_fill(self):
        r = order([(101, 103, 99.8, 102.4), FLAT])
        self.assertEqual((r.end, r.why2, r.x1, r.x2), (0, 1, 101, 102))

    def test_first_target_then_stop(self):
        r = order([FLAT, (100, 101.5, 99.8, 101), (101, 101, 98, 99), FLAT])
        self.assertEqual((r.end1, r.end, r.why1, r.why2, r.x1, r.x2), (1, 2, 1, 2, 101, 99))

    def test_short_sign_and_gap(self):
        r = order([(100.1, 100.3, 98.8, 99), (102, 102.1, 98, 99), FLAT], short=True)
        self.assertEqual((r.price, r.x1, r.x2, r.why1, r.why2), (100.1, 99, 102, 1, 2))

    def test_trailing_stop_effective_next_minute(self):
        minute = (100, 100.9, 99.4, 100.6)
        bars = [minute, (100.3, 100.4, 99.9, 100.2), (100.2, 100.3, 99.8, 100)]
        r = order(bars, trail=True)
        self.assertEqual((r.end, r.x2, r.why2), (1, 100, 4))
        r = order(bars, trail=False)
        self.assertEqual((r.end, r.x2, r.why2), (2, 100.2, 3))

    def test_hold_counts_from_fill_and_liquidation_uses_open_only(self):
        r = order([MISS, MISS, FLAT, (100.55, 110., 50., 98.), FLAT], hold=1)
        self.assertEqual((r.fill, r.end, r.why2, r.x2), (2, 3, 3, 100.55))

    def test_timeout_no_new_position_on_liquidation_bar(self):
        self.assertEqual(order([MISS, MISS, FLAT]).fill, -1)

    def test_missing_bar_not_interpolated(self):
        r = order([EMPTY, FLAT, EMPTY, (100.2, 100.3, 99.9, 100.2), FLAT], hold=1)
        self.assertEqual((r.fill, r.end, r.missing, r.why2, r.x2), (1, 3, 2, 3, 100.2))

    def test_malformed_levels_rejected(self):
        with self.assertRaises(ValueError):
            paths([[0, 1, 1, 1, 1, 100, 101, 102, 103]], [FLAT, FLAT])


class Freshness(unittest.TestCase):
    def test_five_minute_age_boundary(self):
        t = pd.Timestamp("2024-03-11T14:00Z")
        self.assertEqual(compute_pattern_staleness_fields(t+pd.Timedelta(minutes=40), t, "5m"), (8, False))
        self.assertEqual(compute_pattern_staleness_fields(t+pd.Timedelta(minutes=45), t, "5m"), (9, True))

    def test_stale_price_stop_or_runaway(self):
        for direction, stop, boundary, runaway in (
            ("bullish", 98., 101., 101.01), ("bearish", 102., 99., 98.99),
        ):
            self.assertFalse(_price_stale_fields(boundary, 100., direction, 1., stop)[0])
            self.assertTrue(_price_stale_fields(runaway, 100., direction, 1., stop)[0])
            self.assertTrue(_price_stale_fields(stop, 100., direction, 1., stop)[0])

    def test_us_universe_distinguishes_1h_and_5m(self):
        base = dict(pattern_name="double_bottom", direction="bullish", regime_filter=None,
                    timestamp=pd.Timestamp("2026-03-02 20:00Z"), pattern_strength=.65,
                    confluence_count=1, final_score=70, screener_score=50, risk_pct=.7)
        for provider, tf, allowed in (("yahoo_finance", "1h", {"AMD", "NVDA", "TSLA"}),
                                      ("alpaca", "5m", {"AMD", "NVDA", "TSLA", "AMZN"})):
            admitted = {s for s in ("AMD", "NVDA", "TSLA", "SPY", "AAPL", "AMZN")
                        if validate_opportunity(symbol=s, timeframe=tf,
                                                provider=provider, **base)[0] == "execute"}
            self.assertEqual(admitted, allowed)


class EndToEnd(unittest.TestCase):
    def test_confirm_then_wait_and_reject_overnight_or_late_entry(self):
        # A pivot on bar 50 is confirmed on bar 55. Trading is possible only
        # after its close (+5m) and the configured one-minute reaction delay.
        day = pd.Timestamp("2024-07-03 13:30Z")
        t0 = int(day.timestamp()/60)
        m = np.tile(np.array(FLAT), (390, 1))
        m[110:130] = [100, 103, 98, 101]
        tape = SimpleNamespace(start=np.array([t0]), end=np.array([t0+210]),
                               scale=np.array([1.]), m=m)
        template = dict(symbol="AMD", timeframe="5m", mode="causal", i=50, known_i=55,
                        pattern_name="double_bottom", direction="bullish", trade_direction="long",
                        entry_price=100., stop_loss=99., take_profit_1=101., take_profit_2=102.,
                        eligible=True, ui_ok=True, final_score=80., screener_score=70.,
                        entry_strategy="limit", scan=8, hold=4, pattern_strength=.65)
        plans = pd.DataFrame([
            dict(template, timestamp=day+pd.Timedelta(minutes=pivot),
                 known_timestamp=day+pd.Timedelta(minutes=confirmed))
            for pivot, confirmed in ((100, 125), (-1440, 10), (180, 205))
        ])
        with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp):
            for d in ("positions", "plans", "bars", "paths"):
                Path(d).mkdir()
            plans.to_parquet("plans/AMD_5m.parquet")
            pd.DataFrame({"original": [0.]*56, "causal": [0.]*56}).to_parquet("positions/AMD_5m.parquet")
            pd.DataFrame({"close": [100.]*56}).to_csv("bars/AMD_5m.csv", index=False)
            prepare("AMD_5m", tape, None)
            out = pd.read_parquet("paths/AMD_5m.parquet")
        self.assertEqual(len(out), 1)
        self.assertEqual(out.active.iat[0], t0+131)
        self.assertEqual(out["fill"].iat[0], t0+131)
        self.assertEqual(out.end.iat[0], t0+151)
        self.assertEqual(out.why2.iat[0], 3)


if __name__ == "__main__":
    unittest.main()
