"""Reprice fixed research profiles using the shared minute engine and book.

Run from the audit workspace after variants_original.py and after compiling
fills.so. The 2026 test uses only variants selected on pre-2026 signals. The
separate 2020–2026 RSI check is post hoc and does not constitute a holdout.
"""
import argparse
from decimal import Decimal
from pathlib import Path

import numpy as np
import pandas as pd

from app.core.constants.symbols import VALIDATED_SYMBOLS_YAHOO
from portfolios import book, measures
from replay_original import (FILL, NY, PRICES, SYMBOLS, WIDTH, Tape, filters, paths,
                             spy_regimes, times)
from variants_original import (FAMILIES, MAX_BARS_AFTER_ENTRY, MAX_BARS_ENTRY_SCAN,
                               SIGNAL_MIN_STRENGTH, variants)

OUT = Path("legacy")
SWEEP = {row[0]: row[1:] for row in variants.iter_execution_variants()}
HISTORY = [
    "retest|tighter|tp_1.0_2.0", "retest|tighter|tp_1.5_2.0", "retest|tighter|tp_1.5_2.5"
]
RSI = "rsi_divergence_bull"


def levels(row, bars, label):
    es, sp, _, t1, t2 = SWEEP[label]
    c = bars[row.i]
    plan = variants.build_trade_plan_v1_with_execution_variant(
        final_opportunity_label=variants.final_opportunity_label_from_score(row.final_score),
        final_opportunity_score=row.final_score, score_direction=row.score_direction,
        latest_pattern_direction=row.direction, pattern_timeframe_gate_label=row.quality_gate,
        volatility_regime=row.volatility_regime, market_regime=row.market_regime,
        candle_high=Decimal(str(c[0])), candle_low=Decimal(str(c[1])), candle_close=Decimal(str(c[2])),
        entry_strategy=es, stop_profile=sp, tp1_r_mult=t1, tp2_r_mult=t2)
    assert variants.trade_plan_eligible_for_simulation(plan)
    assert plan.trade_direction == row.trade_direction
    return (es, *(float(getattr(plan, key)) for key in PRICES))


def series(sym, tf, tape, chosen, regime):
    key = f"{sym}_{tf}"
    signals = pd.read_parquet(f"plans/{key}.parquet", filters=[
        ("mode", "==", "causal"), ("pattern_name", "in", list(FAMILIES[tf])),
        ("pattern_strength", ">=", SIGNAL_MIN_STRENGTH), ("eligible", "==", True)])
    now = signals[signals.known_timestamp.dt.year == 2026].copy()
    now["label"] = now.pattern_name.map(chosen)
    now["period"] = "2026"
    blocks = [now]
    if tf == "1h":
        history = signals[signals.pattern_name == RSI]
        blocks.extend(history.assign(label=name, period="all") for name in HISTORY)
    d = pd.concat(blocks, ignore_index=True)
    bars = pd.read_csv(f"bars/{key}.csv", usecols=["high", "low", "close"], dtype=str)
    bars = bars[["high", "low", "close"]].to_numpy()
    d[["entry_strategy", *PRICES]] = pd.DataFrame.from_records(
        levels(r, bars, r.label) for r in d.itertuples())
    d["scan"], d["hold"] = MAX_BARS_ENTRY_SCAN, MAX_BARS_AFTER_ENTRY
    filters(d, key, regime, bars[:, 2].astype(float))
    start = times(d.timestamp)
    known = times(d.known_timestamp)
    day = np.searchsorted(tape.start, known, side="right") - 1
    w = WIDTH[tf]
    active = np.minimum(tape.end[day], known+w)+1
    z = tape.end[day] - 1
    d["active"] = active
    d["hour"] = d.timestamp.dt.tz_convert(NY).dt.hour
    d["side"] = np.where(d.trade_direction == "long", 1, -1)
    prices = np.round(np.rint(d[PRICES].to_numpy()*tape.scale[day, None]/.01)*.01, 2)
    d[PRICES] = prices
    e, s, p, q = prices.T
    side = d.side.to_numpy()
    d["time_ok"] = (start >= tape.start[day]) & (active < z)
    d["ready"] = (d.time_ok & ((e-s)*side > 0) & ((p-e)*side > 0)
                  & ((q-p)*side >= 0) & (prices.min(axis=1) > 0))
    keep = d.ready.to_numpy()
    offset = day*390 - tape.start[day]
    x = np.column_stack([active+offset, z+offset, d.scan*w, d.hold*w, side, prices])[keep]
    frames = []
    for trail in [True, False]:
        out = paths(x, tape.m, trail)
        for col in (0, 1, 5):
            out[:, col] = np.where(out[:, col] < 0, -1, out[:, col] - offset[keep])
        temp = d.copy()
        temp.loc[keep, FILL] = out
        temp["trail"] = trail
        frames.append(temp)
    print(key, len(now), "test signals", int(d.ready.sum()), "ready incl. historical controls", flush=True)
    return pd.concat(frames, ignore_index=True)


def summarize(df, tf, name, label, rows):
    for trail in (True, False):
        family = df[df.trail == trail]
        scopes = {"all": pd.Series(True, index=family.index), "active": family.allowed}
        if tf == "1h":
            scopes["active_yahoo"] = family.allowed & family.symbol.isin(VALIDATED_SYMBOLS_YAHOO)
        for scope, mask in scopes.items():
            subset = family[mask]
            inputs = subset[subset.ready].copy()
            for col in ("fill", "end", "end1", "why1", "why2", "missing"):
                inputs[col] = inputs[col].astype("int64")
            t, submitted, rejected = book(inputs)
            metrics = measures(t, submitted, rejected)
            rows.append(dict(timeframe=tf, pattern_name=name, variant_label=label,
                             scope=scope, trail=trail, plans=len(family),
                             after_filters=len(subset), time_ok=int(subset.time_ok.sum()),
                             candidates=len(inputs), **metrics))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    args = parser.parse_args()
    chosen = pd.read_csv(OUT / "variants_selected_2026.csv")
    regime = spy_regimes(Path("."))
    assert regime is not None
    tests, controls = [], []
    for sym in SYMBOLS:
        tape = Tape(args.data, sym)
        for tf in FAMILIES:
            labels = chosen[chosen.timeframe == tf].set_index("pattern_name").variant_label
            part = series(sym, tf, tape, labels, regime)
            tests.append(part[part.period == "2026"])
            if tf == "1h":
                controls.append(part[part.period == "all"])
    def sorted_data(parts):
        return pd.concat(parts, ignore_index=True).sort_values(
            ["active", "pattern_strength", "symbol", "pattern_name"],
            ascending=[True, False, True, True], kind="stable", ignore_index=True)
    test = sorted_data(tests)
    rows = []
    for row in chosen.itertuples():
        cohort = test[(test.timeframe == row.timeframe) & (test.pattern_name == row.pattern_name)]
        assert len(cohort) == 2*row.sample
        summarize(cohort, row.timeframe, row.pattern_name, row.variant_label, rows)
    for tf in FAMILIES:
        summarize(test[test.timeframe == tf], tf, "ALL", "selected_by_pattern", rows)
    pd.DataFrame(rows).to_csv(OUT / "variants_intraday_2026.csv", index=False)
    history = sorted_data(controls)
    rows = []
    for label in HISTORY:
        summarize(history[history.label == label], "1h", RSI, label, rows)
    pd.DataFrame(rows).to_csv(OUT / "variants_intraday_rsi_2020_2026.csv", index=False)


if __name__ == "__main__":
    main()
