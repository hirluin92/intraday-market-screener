"""Small deterministic tests. No account data or network access required."""
from decimal import Decimal
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

import plans_original as p


def fabricated_signal(mode, direction="bullish"):
    return dict(symbol="DEMO", timeframe="5m", timestamp=pd.Timestamp("2025-02-03T14:30:00Z"),
                i=0, known_i=0 if mode == "original" else p.SWING, mode=mode,
                pattern_name="double_bottom", pattern_strength=.8, direction=direction,
                candle_expansion="normal", volatility_regime="normal",
                market_regime="range", direction_bias="bullish")


def context(signal):
    return SimpleNamespace(**signal, exchange=p.ALPACA_VENUE_LABEL)


def prices():
    # The pivot is followed by a first target, then a later stop after confirmation.
    start = fabricated_signal("original")["timestamp"]
    values = [(101, 99), (104, 100)] + [(105, 102)] * (p.SWING-1) + [(100, 98)]
    return [p.Bar(start + pd.Timedelta(minutes=5*i), Decimal(h), Decimal(l), Decimal(100))
            for i, (h, l) in enumerate(values)]


def test_pivot_same_levels_different_availability():
    bars = prices()
    signals = [fabricated_signal(mode) for mode in p.MODES]
    tables = {(mode, "2025-02"): {} for mode in p.MODES}
    result = pd.DataFrame.from_records(p.evaluate(pd.DataFrame(signals), bars, tables, 3, 24, .0015),
                                       columns=p.EXTRA)
    for fields, actual in zip(signals, result.itertuples()):
        row = context(fields)
        expected = p.tp.compute_trade_plan_execution_from_pattern_row(
            row, bars[0], row, bars, row.known_i, {}, .0015)
        assert expected.entry_bar_index == actual.legacy_entry_i == row.known_i + 1
        assert expected.exit_bar_index == actual.legacy_exit_i
        assert expected.pnl_r == actual.legacy_pnl_r
    assert result.iloc[0].legacy_pnl_r > 0
    assert result.iloc[0].shifted_pnl_r == result.iloc[1].legacy_pnl_r < -1
    assert result.entry_price.nunique() == result.stop_loss.nunique() == 1


def test_conflicting_context_cannot_force_a_trade():
    bars = prices()
    rows = pd.DataFrame([fabricated_signal("causal", "bearish")])
    data, = p.evaluate(rows, bars, {("causal", "2025-02"): {}}, 3, 24, .0015)
    result = dict(zip(p.EXTRA, data))
    assert not result["eligible"]
    assert np.isnan(result["legacy_pnl_r"]) and np.isnan(result["shifted_pnl_r"])


def test_horizon_censoring_and_quality_clock():
    d = np.datetime64("2025-02-01T00:00")
    bars = np.arange(d - np.timedelta64(40, "m"), d + np.timedelta64(10, "m"))
    parts = [p.QualitySample(bars[:40], np.arange(40), np.full(40, "demo"),
                             np.zeros(40, dtype=bool), bars, np.arange(100, 150))]
    _, hist = p.month_scores(parts, "5m", d, "original", d)
    _, fixed = p.month_scores(parts, "5m", d, "causal", d)
    assert hist[0][4:6] == (40, 40)
    assert fixed[0][4:6] == (37, 35)
    before = fixed[0][-1]
    parts[0].close[40:] = 1
    _, changed = p.month_scores(parts, "5m", d, "causal", d)
    assert changed[0][-1] == before
    future = d + np.timedelta64(181, "D")
    assert p.month_scores(parts, "5m", d, "original", future) == ({}, [])
    assert p.month_scores(parts, "5m", d, "causal", future)[1] == fixed


def test_no_backdating_unconfirmed_bars():
    row = fabricated_signal("original")
    row["known_i"] = p.SWING
    with pytest.raises(ValueError):
        list(p.evaluate(pd.DataFrame([row]), prices(), {}, 3, 24, .0015))
