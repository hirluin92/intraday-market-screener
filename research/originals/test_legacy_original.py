"""Small offline regression tests. Put the checkout root on PYTHONPATH."""
import numpy as np
import pandas as pd
import pytest

import legacy_original as legacy
from research.scripts.monte_carlo import monte_carlo_v6 as mc


def signal(**overrides):
    record = dict(symbol="DEMO", i=100, entry_filled=True, pattern_name="double_bottom",
                  pattern_strength=.60, provider="alpaca",
                  pattern_timestamp=pd.Timestamp("2025-01-03T16:00:00Z"),
                  entry_price=100, stop_price=99, tp1_price=102, tp2_price=103.5,
                  outcome="tp1", pnl_r=1.85, bars_to_entry=1, bars_to_exit=4)
    return {**record, **overrides}


def test_v6_filter_and_reward_conventions():
    sample = pd.DataFrame([
        signal(), signal(outcome="tp2"), signal(provider="yahoo_finance"),
        signal(provider="ibkr"), signal(entry_filled=False), signal(pattern_strength=.599),
        signal(pattern_name="engulfing_bullish"),
        signal(pattern_timestamp=pd.Timestamp("2025-01-03T15:59:00Z")),
        signal(outcome="stop", bars_to_exit=5), signal(outcome="timeout", pnl_r=-.4),
    ])
    five = legacy.select_mc(mc, sample, "5m")
    assert list(five.index) == [0, 1, 8, 9]
    np.testing.assert_allclose(five.net_r, [1.1, 2.6, -1.15, -.55])
    assert legacy.mc_summary(five)["targets_by_confirmation"] == 2
    assert legacy.mc_summary(five)["stops_by_confirmation"] == 0
    assert list(legacy.select_mc(mc, sample, "1h").index) == [0, 1, 2, 7, 8, 9]
    assert legacy.select_mc(mc, sample.iloc[3:4], "5m").empty


def test_identical_denominator_includes_missing_fills():
    old = pd.DataFrame([signal(), signal(i=101, entry_filled=False)])
    delayed = pd.DataFrame([signal(entry_filled=False), signal(i=101, outcome="stop")])
    result = next(legacy.compare_mc(mc, "5m", old, delayed))
    assert result["candidates"] == 2 and result["both_n"] == 0
    assert result["old_r_per_signal"] == pytest.approx(.55)
    assert result["wait_r_per_signal"] == pytest.approx(-.575)


def test_archive_price_must_be_reached_and_overnight_is_separate(monkeypatch):
    from research.scripts._archive import analyze_15m as archive
    quotes = pd.DataFrame({
        "timestamp": pd.to_datetime(["2025-01-03T20:30Z", "2025-01-03T20:45Z",
                                    "2025-01-06T14:30Z"], utc=True),
        "high": [100, 103, 101], "low": [98, 102, 99.5], "close": [100, 102, 101],
    })
    monkeypatch.setattr(legacy, "bars", lambda *args: quotes)
    plan = pd.DataFrame([signal(i=0, delay=0, within_universe=True, direction="bullish")])
    old = archive._simulate_trade(100, 99, 102, 103.5, "bullish", quotes.iloc[1:])
    assert old["entry_filled"] and old["bars_to_entry"] == 1
    assert not list(legacy.archive_touch(archive, plan, same_day=True))
    delayed = list(legacy.archive_touch(archive, plan, same_day=False))
    assert len(delayed) == 1 and delayed[0]["overnight_entry"]


def test_archive_fast_path_matches_original():
    from research.scripts._archive import analyze_15m as archive
    rng = np.random.default_rng(42)
    n = 420
    close = 100 + rng.standard_normal(n).cumsum()
    start = close + rng.standard_normal(n)
    quotes = pd.DataFrame({
        "timestamp": pd.date_range("2025-01-03 17:00", periods=n, freq="15min", tz="UTC"),
        "symbol": "DEMO", "high": np.maximum(start, close) + .1,
        "low": np.minimum(start, close) - .1, "open": start, "close": close,
        "volume": rng.integers(10, 1000, n),
    })
    original = archive.detect_patterns_for_symbol(archive.compute_indicators(quotes))
    expected = sorted((p["timestamp"], p["pattern_name"], p["direction"], p["strength"]) for p in original)
    optimized = sorted((quotes.timestamp.iat[i], p, d, s)
                       for i, p, d, s in legacy.archive_patterns(archive, quotes))
    assert expected and optimized == expected
