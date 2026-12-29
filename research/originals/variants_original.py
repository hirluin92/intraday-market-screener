"""Research-only sweep of the backend's execution variants.

Unlike /backtest/simulation, trade_plan_variant_backtest uses fixed 20/48-bar
windows on every timeframe and may hold across sessions. This diagnostic keeps
those mechanics, including timeout handling. It substitutes causal screening and
the first executable bar (known_i+1) and expands the historical sample. Each
signal is evaluated independently; the aggregate is not an equity curve.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from pathlib import Path

import pandas as pd

from app.core.constants.patterns import VALIDATED_PATTERNS_1H, VALIDATED_PATTERNS_5M
from app.core.constants.risk import SIGNAL_MIN_STRENGTH
from app.services import trade_plan_variant_backtest as variants
from app.services.trade_plan_backtest import MAX_BARS_AFTER_ENTRY, MAX_BARS_ENTRY_SCAN
from plans_original import SYMBOLS, load_bars

FAMILIES = {"1h": VALIDATED_PATTERNS_1H, "5m": VALIDATED_PATTERNS_5M}
COLUMNS = ["known_timestamp", "i", "known_i", "pattern_name", "direction",
           "final_score", "score_direction", "quality_gate", "volatility_regime", "market_regime"]
COUNTERS = ["sample", "entered", "net_wins", "stop", "tp1", "tp2", "timeout",
            "sum_r", "positive_r", "negative_r_abs", "train_sample", "train_entered", "train_sum_r"]
KEYS = ["timeframe", "pattern_name", "variant_label"]


def run_series(root, symbol, tf, variants_list, cost):
    key = f"{symbol}_{tf}"
    filters = [("mode", "==", "causal"), ("pattern_name", "in", list(FAMILIES[tf])),
               ("pattern_strength", ">=", SIGNAL_MIN_STRENGTH), ("eligible", "==", True)]
    signals = pd.read_parquet(root / "plans" / f"{key}.parquet",
                              columns=COLUMNS, filters=filters)
    bars = load_bars(root / "bars" / f"{key}.csv")
    acc = defaultdict(lambda: [0]*len(COUNTERS))
    for row in signals.itertuples(index=False):
        signal = bars[row.i]
        assert row.known_timestamp == bars[row.known_i].timestamp
        year = row.known_timestamp.year
        # The full entry + holding window must precede 2026 to qualify for selection.
        end = row.known_i + MAX_BARS_ENTRY_SCAN + MAX_BARS_AFTER_ENTRY - 1
        train = end < len(bars) and bars[end].timestamp.year < 2026
        label = variants.final_opportunity_label_from_score(row.final_score)
        for name, es, sp, _, t1, t2 in variants_list:
            plan = variants.build_trade_plan_v1_with_execution_variant(
                final_opportunity_label=label, final_opportunity_score=row.final_score,
                score_direction=row.score_direction, latest_pattern_direction=row.direction,
                pattern_timeframe_gate_label=row.quality_gate,
                volatility_regime=row.volatility_regime, market_regime=row.market_regime,
                candle_high=signal.high, candle_low=signal.low, candle_close=signal.close,
                entry_strategy=es, stop_profile=sp, tp1_r_mult=t1, tp2_r_mult=t2)
            if not variants.trade_plan_eligible_for_simulation(plan):
                continue
            entered, outcome, r = variants.simulate_trade_plan_forward(
                bars, row.known_i, plan, cost_rate=cost)
            bucket = acc[row.pattern_name, year, name]
            bucket[0] += 1
            if train:
                bucket[10] += 1
            if entered:
                bucket[1] += 1
                bucket[2] += int(r > 0)
                bucket[{"stop": 3, "tp1": 4, "tp2": 5, "timeout": 6}[outcome]] += 1
                bucket[7] += r
                bucket[8] += max(0., r)
                bucket[9] += max(0., -r)
                if train:
                    bucket[11] += 1
                    bucket[12] += r
    print(key, len(signals), "eligible", len(variants_list)*len(signals), "tests", flush=True)
    asset = "etf" if symbol == "SPY" else "stock"
    return [(tf, pn, name, symbol, asset, year, *vals) for (pn, year, name), vals in acc.items()]


def aggregate(frame, extra=()):
    stats = frame.groupby([*KEYS, *extra], as_index=False)[COUNTERS].sum()
    assert stats.entered.eq(stats.stop + stats.tp1 + stats.tp2 + stats.timeout).all()
    stats["avg_r"] = stats.sum_r / stats.entered.where(stats.entered > 0)
    stats["expectancy_r"] = stats.sum_r / stats["sample"]
    stats["train_expectancy_r"] = stats.train_sum_r / stats.train_sample.where(stats.train_sample > 0)
    stats["cost_rate"] = variants.BACKTEST_TOTAL_COST_RATE_DEFAULT
    stats["scan"], stats["hold"] = MAX_BARS_ENTRY_SCAN, MAX_BARS_AFTER_ENTRY
    return stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    args = parser.parse_args()
    save = args.root / "legacy"
    save.mkdir(exist_ok=True)
    variants_list = variants.iter_execution_variants()
    records = []
    for tf in FAMILIES:
        for symbol in SYMBOLS:
            records.extend(run_series(args.root, symbol, tf, variants_list,
                                      variants.BACKTEST_TOTAL_COST_RATE_DEFAULT))
    data = pd.DataFrame(records, columns=KEYS + ["symbol", "asset", "year"] + COUNTERS)
    annual = aggregate(data, ["year"])
    totals = aggregate(data)
    for name, table in [("variants", totals), ("variants_by_year", annual),
                        ("variants_by_asset", aggregate(data, ["asset"]))]:
        table.to_csv(save / f"{name}.csv", index=False)
    # Diagnostic only. Rank by R per eligible signal incl. misses. Require 30 fills
    # before the split. Report every complete 2026 cohort, including poor outcomes.
    rank = totals[totals.train_entered >= variants.PATTERN_QUALITY_MIN_SAMPLE].sort_values(
        ["train_expectancy_r", "variant_label"], ascending=[False, True])
    chosen = rank.drop_duplicates(["timeframe", "pattern_name"])
    tests = annual[annual.year == 2026].drop(columns=[c for c in annual if c.startswith("train_")])
    selected = chosen[KEYS + [c for c in chosen if c.startswith("train_")]]
    selected = selected.merge(tests, on=KEYS, how="left", validate="one_to_one")
    selected.to_csv(save / "variants_selected_2026.csv", index=False)
    print("Selected profiles, tested on 2026 signals", flush=True)
    print(selected[KEYS + ["train_expectancy_r", "entered", "sum_r", "expectancy_r"]].to_string(index=False))


if __name__ == "__main__":
    main()
