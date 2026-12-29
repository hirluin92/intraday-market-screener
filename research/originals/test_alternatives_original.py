"""Synthetic timing and data-integrity checks for the project research replay."""
import unittest
from types import SimpleNamespace
import numpy as np
import pandas as pd

from alternatives_original import reprice


class ResearchPrices(unittest.TestCase):
    def setUp(self):
        day = pd.Timestamp("2024-06-03 13:30Z")
        self.start = int(day.timestamp()/60)
        self.tape = SimpleNamespace(
            start=np.array([self.start]), end=np.array([self.start+390]),
            scale=np.array([1.]), m=np.tile([100., 100.1, 99.9, 100.], (390, 1)))
        self.events = pd.DataFrame([dict(timestamp=day, entry=100., side=1.,
                                          stop=99., target=102., hold=1)])

    def test_fill_cannot_see_previous_minute_target(self):
        self.tape.m[5] = [100.1, 103., 100., 102.]
        self.tape.m[6] = [100.3, 100.5, 100., 100.2]
        self.tape.m[11] = [100.6, 105., 90., 100.]
        immediate = reprice(self.events, self.tape, 0).iloc[0]
        delayed = reprice(self.events, self.tape, 1).iloc[0]
        self.assertEqual(immediate.why, "target")
        self.assertAlmostEqual(immediate.gross, 1.9)
        self.assertEqual(delayed.why, "time")
        self.assertEqual(delayed.end_min, self.start+11)
        self.assertAlmostEqual(delayed.gross, .3)

    def test_stop_precedes_target_when_ambiguous(self):
        self.tape.m[6] = [100., 103., 98., 101.]
        result = reprice(self.events, self.tape, 1).iloc[0]
        self.assertEqual((result.why, result.gross), ("stop", -1.))

    def test_gap_stop_after_short_fill(self):
        self.events = self.events.assign(side=-1., stop=101., target=98.)
        self.tape.m[7] = [101.4, 101.8, 100., 100.1]
        result = reprice(self.events, self.tape, 1).iloc[0]
        self.assertEqual(result.why, "stop")
        self.assertAlmostEqual(result.gross, -1.4)

    def test_missing_minute_invalidates_path(self):
        self.tape.m[7] = np.nan
        result = reprice(self.events, self.tape, 1).iloc[0]
        self.assertEqual(result.why, "gap_data")
        self.assertTrue(np.isnan(result.gross))

    def test_no_session_remaining(self):
        self.tape.end[0] = self.start+5
        result = reprice(self.events, self.tape, 0).iloc[0]
        self.assertEqual(result.why, "expired")
        self.assertTrue(np.isnan(result.gross))

    def test_stop_on_wrong_side_is_rejected(self):
        result = reprice(self.events.assign(stop=100.50), self.tape, 0).iloc[0]
        self.assertEqual(result.why, "invalid")
        self.assertTrue(np.isnan(result.gross))


if __name__ == "__main__":
    unittest.main()
