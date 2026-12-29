"""Verifiche senza rete di orologi, contabilità e ordine degli eventi."""

import unittest
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace

import numpy as np

from .compare import plan as make_plan
from .engine import (
    MINUTE,
    USD,
    Bar,
    Budget,
    Costs,
    Plan,
    Session,
    from_trade_plan,
    money,
    replay,
)

T = datetime(2026, 12, 24, 14, 30, tzinfo=UTC)
S = Session(T, T + 210 * MINUTE)
FREE = Costs(0, 0)
DEFAULT = Budget()
MID = (100, 100.25, 99.1, 100.1)


def order(kind="limit", **options):
    levels = {
        "known": T,
        "activate": T + MINUTE,
        "expire": T + 3 * MINUTE,
        "flatten": T + 4 * MINUTE,
        "mode": kind,
        "limit": money(100),
        "stop": money(99),
        "tp1": money(101),
        "tp2": money(102),
        "trigger": None,
    }
    levels.update(options)
    return Plan(**levels)


def bars(*rows):
    data = {}
    for i, row in enumerate(rows, 1):
        if row:
            t = T + i * MINUTE
            data[t] = Bar(t, *map(money, row))
    return data


def simulate(p, *rows, costs=FREE, quantity=2, budget=DEFAULT):
    return replay(p, S, bars(*rows), budget, costs, quantity=quantity)


class EngineTests(unittest.TestCase):
    def test_pre_entry_high_is_not_a_sale(self):
        r = simulate(order(), (101, 105, 99.8, 100), MID, MID, MID)
        self.assertEqual((r.status, r.pnl), ("timeout", 0))
        self.assertIn("deferred_target", r.warnings)

    def test_close_after_intraminute_buy_can_confirm_exit(self):
        r = simulate(order(), (101, 103, 99.9, 102.5), (98, 98, 98, 98), costs=Costs())
        self.assertEqual((r.status, r.pnl), ("tp2", money(1.95)))

    def test_apple_sequence_december_11(self):
        p = order(
            activate=T + MINUTE,
            expire=T + 6 * MINUTE,
            flatten=T + 6 * MINUTE,
            limit=money("340.38"),
            stop=money("340.04"),
            tp1=money("340.72"),
            tp2=money("341.06"),
        )
        # Prezzi sintetici con massimi prima del ritorno al livello.
        hi = (340.8, 340.9, 340.65, 340.66)
        lo = (340.47, 340.52, 340.30, 340.32)
        r = simulate(p, hi, hi, (340.66, 340.70, 340.48, 340.59), lo, lo, lo)
        self.assertEqual([x.event for x in r.fills], ["buy", "timeout"])
        self.assertEqual(r.fills[0].at, T + 4 * MINUTE)

    def test_gap_through_stop(self):
        r = simulate(order(), MID, (97, 98, 96, 97))
        self.assertEqual((r.status, r.pnl), ("gap_stop", -6 * USD))

    def test_immediate_invalid_below_stop(self):
        r = simulate(order("immediate"), (98, 98, 97, 97))
        self.assertEqual((r.status, r.fills), ("invalidated", ()))

    def test_timeout_marks_to_market(self):
        r = simulate(order(), MID, MID, MID, (99.2, 101, 98, 101))
        self.assertEqual((r.status, r.pnl), ("timeout", money("-1.6")))

    def test_no_fill_if_only_touch(self):
        r = simulate(order(), (101, 102, 100, 100), (101, 102, 100, 100), MID)
        self.assertEqual((r.status, r.fills), ("expired", ()))

    def test_expiry_is_exclusive(self):
        r = simulate(order(expire=T + 2 * MINUTE), (101, 102, 100.1, 100.5), MID)
        self.assertEqual(r.status, "expired")

    def test_stop_wins_if_path_unknown(self):
        r = simulate(order(), (100, 103, 98, 103))
        self.assertEqual(r.pnl, -2 * USD)
        self.assertIn("stop_and_target", r.warnings)

    def test_profit_at_open_then_stop_on_residual(self):
        r = simulate(order(), MID, (101.5, 102, 97, 98))
        self.assertEqual((r.pnl, r.shares), (0, 0))
        self.assertEqual([f.event for f in r.fills], ["buy", "tp1", "stop"])

    def test_odd_shares_and_fees(self):
        r = simulate(
            order(), (99.8, 103, 99.1, 102), quantity=5, costs=Costs(money(".35"), 0)
        )
        self.assertEqual([f.quantity for f in r.fills], [5, 2, 3])
        self.assertEqual(r.fees, money(1.05))
        self.assertEqual(r.pnl, money(7.95))

    def test_single_share(self):
        r = simulate(order(), (100, 103, 99.1, 102), quantity=1)
        self.assertEqual((r.status, r.pnl), ("tp1", USD))

    def test_no_early_breakout(self):
        p = order("stop_limit", trigger=money("99.95"))
        r = simulate(p, (99.2, 99.5, 99.1, 99.5), (99.5, 100, 99.1, 100), MID, MID)
        self.assertEqual(r.fills[0].at, T + 2 * MINUTE)
        self.assertEqual(r.fills[0].price, money("99.95"))

    def test_breakout_gap_over_cap(self):
        p = order("stop_limit", trigger=money("99.95"))
        r = simulate(p, (101, 102, 100.5, 101), (101, 103, 101, 103))
        self.assertEqual(r.status, "expired")

    def test_ioc_no_retry(self):
        r = simulate(order("immediate"), (101, 101, 99.8, 100), MID)
        self.assertEqual(r.status, "over_cap")

    def test_missing_bar_exposes_open_position(self):
        r = simulate(order(), MID, None, MID, MID)
        self.assertEqual((r.status, r.pnl, r.shares), ("missing", None, 2))
        self.assertEqual(r.cash, 2800 * USD)

    def test_no_cash_no_fill(self):
        self.assertEqual(
            simulate(order(), MID, budget=Budget(cash=99 * USD)).status, "budget"
        )

    def test_qty_capped_by_cash_not_risk(self):
        self.assertEqual(Budget(cash=300 * USD).size(order(), Costs()), 2)
        self.assertEqual(Budget(risk=2500000).size(order(), Costs()), 1)

    def test_buying_ahead_of_signal_is_impossible(self):
        with self.assertRaises(ValueError):
            order(activate=T)

    def test_half_session_close_is_exclusive(self):
        with self.assertRaises(ValueError):
            simulate(order(flatten=S.end), MID)

    def test_adapter_rejects_short_and_requires_explicit_cap(self):
        source = SimpleNamespace(
            trade_direction="long",
            entry_strategy="breakout",
            entry_price=Decimal(100),
            stop_loss=Decimal(99),
            take_profit_1=Decimal(101),
            take_profit_2=None,
        )
        times = {
            "known": T,
            "activate": T + MINUTE,
            "expire": T + 2 * MINUTE,
            "flatten": T + 3 * MINUTE,
        }
        with self.assertRaises(ValueError):
            from_trade_plan(source, **times)
        p = from_trade_plan(source, **times, cap=Decimal("100.05"))
        self.assertEqual((p.mode, p.trigger), ("stop_limit", 100 * USD))
        source.trade_direction = "short"
        with self.assertRaises(ValueError):
            from_trade_plan(source, **times, cap=Decimal("100.05"))

    def test_input_length_and_regimes(self):
        w = np.array([[100, 102, 99, 101]] * 30) * USD
        self.assertEqual(make_plan("positive", S, w).activate, T + 31 * MINUTE)
        self.assertIsNone(make_plan("negative", S, w))
        with self.assertRaises(ValueError):
            make_plan("positive", S, w[:-1])

    def test_old_extremes_cannot_change_existing_fill(self):
        a = bars(MID, MID, MID, MID)
        base = replay(order(), S, a, costs=FREE)
        a[T] = Bar(T, *map(money, (98, 150, 90, 130)))
        self.assertEqual(base, replay(order(), S, a, costs=FREE))


if __name__ == "__main__":
    unittest.main()
