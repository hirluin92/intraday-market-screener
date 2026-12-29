"""Small deterministic tests without market or account access."""

import unittest
from dataclasses import replace
from decimal import Decimal as D
from pathlib import Path
from tempfile import TemporaryDirectory

from research.replay_v2.quotes import Plan, Quote, replay, sip_quotes

PLAN = Plan(
    "ABC", 0, 20, 40, 50, 5, D(100), D(99), D(101), D(102), latency_ns=4, max_age_ns=2
)


def quote(time, bid="99.9", ask="100", bs=50, qs=50, origin=None):
    return Quote("ABC", time, D(bid), D(ask), bs, qs, origin)


class QuotesTest(unittest.TestCase):
    def test_fill_occurs_after_signal_latency_and_before_expiry(self):
        r = replay(PLAN, [quote(3), quote(4), quote(40, "99.5", "99.6")])
        self.assertEqual(
            [(f.time_ns, f.leg) for f in r.fills], [(4, "entry"), (40, "time")]
        )
        self.assertEqual(r.net, D("-3.20"))
        self.assertEqual(replay(PLAN, [quote(20)]).fills, ())

    def test_target_before_entry_does_not_count(self):
        r = replay(PLAN, [quote(5, "105", "106"), quote(10), quote(40)])
        self.assertEqual(r.fills[-1].leg, "time")
        self.assertEqual(r.net, D("-1.20"))

    def test_partial_buy_fee_once_and_stop_latches_through_recovery(self):
        r = replay(
            PLAN,
            [
                quote(4, qs=2),
                quote(5, qs=2),
                quote(6, qs=4),
                quote(7, "97", "98", bs=2),
                quote(8, "97", "98", bs=2),
                quote(9, "103", "104"),
            ],
        )
        self.assertEqual(
            [(f.leg, f.quantity) for f in r.fills],
            [("entry", 2), ("entry", 2), ("stop", 2), ("stop", 2)],
        )
        self.assertEqual(r.fees, D(".70"))
        self.assertEqual(r.remaining, 0)
        self.assertEqual(r.net, D("-.70"))

    def test_targets_share_same_bid_size_and_cannot_reuse_it(self):
        r = replay(
            PLAN,
            [
                quote(4),
                quote(5, "102", "103", bs=3),
                quote(6, "102", "103", bs=3),
                quote(8, "102", "103", bs=5),
            ],
        )
        self.assertEqual(
            [(f.time_ns, f.quantity) for f in r.fills], [(4, 5), (5, 2), (5, 1), (8, 2)]
        )
        self.assertEqual(r.fees, D("1.05"))
        self.assertEqual(r.net, D("8.95"))

    def test_two_targets_and_gap(self):
        r = replay(PLAN, [quote(5), quote(6, "101", "102"), quote(7, "97", "98")])
        self.assertEqual(r.gross, D(-7))
        self.assertEqual(r.net, D("-8.05"))

    def test_stop_limit_needs_crossing_and_cap(self):
        plan = replace(PLAN, kind="stop_limit", trigger=D("99.95"))
        r = replay(
            plan,
            [
                quote(4),
                quote(5, "99.8", "99.9"),
                quote(6, "100.1", "100.2"),
                quote(7),
                quote(8, "101", "102"),
            ],
        )
        self.assertEqual(r.fills[0].time_ns, 7)
        self.assertEqual(r.remaining, 3)
        self.assertIsNone(r.net)
        self.assertIsNone(r.gross)
        self.assertEqual(r.status, "open")

    def test_limit_cap(self):
        r = replay(PLAN, [quote(4, "100", "100.01"), quote(5, "99.5", "99.6")])
        self.assertEqual(r.fills[0].price, D("99.6"))

    def test_ioc_unfilled_remainder_cancelled(self):
        r = replay(
            replace(PLAN, kind="ioc"),
            [quote(4, qs=1), quote(5), quote(6, "101", "102")],
        )
        self.assertEqual([f.quantity for f in r.fills], [1, 1])
        self.assertEqual(r.status, "closed")

    def test_single_target(self):
        r = replay(replace(PLAN, target2=None), [quote(4), quote(5, "101", "102")])
        self.assertEqual(r.net, D("4.30"))

    def test_bad_data_not_a_fill(self):
        r = replay(
            PLAN,
            [
                quote(4, origin=1),
                quote(5, origin=6),
                quote(6, "101"),
                quote(7, "100"),
                quote(8, qs=0),
                quote(9, ask="NaN"),
            ],
        )
        self.assertEqual(r.status, "no_quote")
        self.assertEqual(r.rejected_quotes, 6)
        self.assertEqual(r.fills, ())

    def test_missing_close_no_fake_pnl(self):
        r = replay(PLAN, [quote(4), quote(50)])
        self.assertEqual(r.status, "open")
        self.assertIsNone(r.net)
        self.assertEqual(r.remaining, 5)

    def test_invalidated_does_not_enter(self):
        r = replay(PLAN, [quote(4, "98", "98.1"), quote(5)])
        self.assertEqual(r.status, "invalidated")
        self.assertEqual(r.fees, 0)

    def test_mixed_symbols_or_bad_clock(self):
        for tick in (quote(3), quote(4), replace(quote(6), symbol="XYZ")):
            with self.assertRaises(ValueError):
                replay(PLAN, [quote(4), tick])

    def test_sip_conversion_whole_shares_and_timestamp_ties(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "quotes.csv"
            path.write_text(
                "timestamp,symbol,bid_price,ask_price,bid_size,ask_size,conditions,valid\n"
                "2026-01-02T15:00:00.000000001Z,ABC,99,100,2.0,1.0,[],1\n"
                "2026-01-02T15:00:00.000000002Z,ABC,99,100,1,1,[],1\n"
                "2026-01-02T15:00:00.000000002Z,ABC,99,100,2,1,[],1\n",
                encoding="utf-8",
            )
            a, b = list(
                sip_quotes(path, "ABC", shares_per_unit=10, accepted_conditions={()})
            )
            self.assertEqual(a.bid_qty, 20)
            self.assertTrue(a.tradable)
            self.assertFalse(b.tradable)
            self.assertEqual(b.time_ns - a.time_ns, 1)

    def test_validation(self):
        for changes in (
            {"limit": D("NaN")},
            {"quantity": 0},
            {"kind": "stop_limit"},
            {"end_ns": 40},
            {"fee_per_order": D("-.01")},
        ):
            with self.assertRaises(ValueError):
                replace(PLAN, **changes)


if __name__ == "__main__":
    unittest.main()
