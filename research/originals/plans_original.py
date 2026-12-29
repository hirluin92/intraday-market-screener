"""Rebuild independent trade plans and score them with the project's own fill engine.

Run with the repository's backend on PYTHONPATH. Inputs are offline bars and the
detector's signals, per symbol. No API connection, credentials or orders.
'original' intentionally reproduces historical selection defects. 'causal'
scores only resolved outcomes before each month and starts the trade clock at
confirmation. Neither run models competition for portfolio capital or broker fills.
"""
from __future__ import annotations

import argparse
import csv
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
from typing import NamedTuple

import numpy as np
import pandas as pd

from app.core.constants.patterns import (
    PATTERNS_BEAR_REGIME_ONLY, PATTERNS_BLOCKED, PATTERNS_BLOCKED_BY_SCOPE,
)
from app.core.extract_scope import ALPACA_VENUE_LABEL
from app.services import pattern_backtest as pb, trade_plan_backtest as tp
from app.services.indicator_extraction import _calc_ema
from app.services.regime_filter_service import RegimeFilter

from extract_original import PIVOTS, SWING

SYMBOLS = ("SPY", "AAPL", "AMD", "AMZN", "NVDA", "TSLA")
MODES = ("original", "causal")
US_SESSION_PATTERNS = ("opening_range_breakout_bull", "opening_range_breakout_bear",
                       "vwap_bounce_bull", "vwap_bounce_bear")
BASE = ["symbol", "timeframe", "timestamp", "i", "known_i", "mode", "pattern_name",
        "pattern_strength", "direction", "candle_expansion", "volatility_regime",
        "market_regime", "direction_bias"]


class Bar(NamedTuple):
    timestamp: object
    high: Decimal
    low: Decimal
    close: Decimal


@dataclass(slots=True)
class QualitySample:
    time: np.ndarray
    i: np.ndarray
    name: np.ndarray
    short: np.ndarray
    bars: np.ndarray
    close: np.ndarray


def quality_samples(root: Path, symbols, tf, mode, suffix=""):
    """Compact arrays, one timeframe at a time. Timestamps are UTC minutes."""
    parts = []
    for sym in symbols:
        key = f"{sym}_{tf}"
        b = pd.read_csv(root / "bars" / f"{key}.csv", usecols=["timestamp", "close"],
                        converters={"close": float})
        t = pd.to_datetime(b.timestamp, utc=True).to_numpy(dtype="datetime64[m]")
        if (np.diff(t) <= np.timedelta64(0, "m")).any():
            raise ValueError(f"{key}: unordered or duplicate bars")
        cols = ["i", "known_i", "pattern_name", "direction"]
        df = pd.read_parquet(root / f"signals{suffix}" / f"{key}.parquet",
                             columns=cols, filters=[("mode", "==", mode)])
        df = df.sort_values("known_i", kind="stable")
        parts.append(QualitySample(t[df.known_i.to_numpy()], df.i.to_numpy(),
                                   df.pattern_name.to_numpy(), df.direction.eq("bearish").to_numpy(),
                                   t, b.close.to_numpy()))
    return parts


def month_scores(parts, tf, start, mode, asof):
    """Inputs to pattern_quality.compute_pattern_quality_score as in run_pattern_backtest.

    In legacy mode the 180-day lower bound depends on the system clock, not the
    requested end date, and forward candles can extend into the next month.
    Causal mode dates confirmed patterns at known_i and censors both forward
    horizons independently at the preceding month end. A tie at the 5000th row
    follows the input symbol and parquet order (SQL did not specify a tie-break).
    """
    cap = pb.PATTERN_QUALITY_AGGREGATE_LIMIT
    lower = (start if mode == "causal" else asof) - np.timedelta64(pb._BACKTEST_WINDOW_DAYS, "D")
    batches = []
    for s, sample in enumerate(parts):
        lo, hi = np.searchsorted(sample.time, [lower, start])
        lo = max(lo, hi - cap)
        if lo < hi:
            batches.append((s, lo, hi))
    if not batches:
        return {}, []
    stamps = np.concatenate([parts[s].time[lo:hi] for s, lo, hi in batches])
    index = np.argsort(-stamps.astype(np.int64), kind="stable")[:cap]
    owner = np.concatenate([np.full(hi-lo, s, dtype=np.int16) for s, lo, hi in batches])
    row = np.concatenate([np.arange(lo, hi) for _, lo, hi in batches])
    samples = defaultdict(lambda: {3: [], 5: []})
    for k in index:
        sample, r = parts[owner[k]], row[k]
        i, name = int(sample.i[r]), sample.name[r]
        direction = "bearish" if sample.short[r] else "bullish"
        for h in (3, 5):
            if i+h >= len(sample.bars) or (mode == "causal" and sample.bars[i+h] >= start):
                continue
            ret = pb._signed_return_pct(float(sample.close[i]), float(sample.close[i+h]), direction)
            samples[name][h].append(ret)
    lookup, audit = {}, []
    for name, horizons in samples.items():
        a, b = horizons[3], horizons[5]
        pq = pb.compute_pattern_quality_score(
            sample_size_3=len(a), sample_size_5=len(b), avg_return_3=pb._mean(a),
            avg_return_5=pb._mean(b), win_rate_3=pb._win_rate([x > 0 for x in a]),
            win_rate_5=pb._win_rate([x > 0 for x in b]))
        lookup[name, tf] = SimpleNamespace(pattern_quality_score=pq)
        audit.append((mode, tf, str(start)[:7], name, len(a), len(b), pq))
    return lookup, audit


def quality_tables(root, symbols, tf, asof, suffix=""):
    tables, audit = {}, []
    for mode in MODES:
        parts = quality_samples(root, symbols, tf, mode, suffix)
        dates = [s.time for s in parts if len(s.time)]
        if not dates:
            raise ValueError(f"No {mode} signals for {tf}")
        first = min(t[0] for t in dates).astype("datetime64[M]")
        last = max(t[-1] for t in dates).astype("datetime64[M]")
        for m in np.arange(first, last + np.timedelta64(1, "M")):
            table, rows = month_scores(parts, tf, m.astype("datetime64[m]"), mode, asof)
            tables[mode, str(m)] = table
            audit.extend(rows)
    pd.DataFrame(audit, columns=["mode", "timeframe", "month", "pattern_name", "n3",
                                 "n5", "quality_score"]).to_csv(
        root / f"plans{suffix}" / f"quality_{tf}.csv", index=False)
    return tables


def spy_regimes(root):
    """Optional sensitivity using prior completed daily SPY from Alpaca, not Yahoo."""
    path = root / "inputs" / "SPY.csv"
    if not path.exists():
        return None
    d = pd.read_csv(path, usecols=["date", "split"]).sort_values("date")
    prices = d.split.tolist()
    indicators = []
    for date, p, ema in zip(d.date, prices, _calc_ema(prices, 50)):
        delta = round((p-ema)/ema*100, 8) if ema else None
        indicators.append(SimpleNamespace(timestamp=pd.Timestamp(date, tz="UTC"),
                                          price_vs_ema50_pct=delta))
    return RegimeFilter(indicators)


def load_bars(path):
    with path.open(newline="") as stream:
        return [Bar(pd.Timestamp(r["timestamp"]), Decimal(r["high"]),
                    Decimal(r["low"]), Decimal(r["close"])) for r in csv.DictReader(stream)]


@lru_cache(maxsize=16384)
def score_fields(market, vol, expansion, bias, direction, strength, pq):
    """Expose the ranking inputs and outputs used inside the unmodified plan engine."""
    scored = tp.score_snapshot(SimpleNamespace(market_regime=market, volatility_regime=vol,
                                                candle_expansion=expansion, direction_bias=bias))
    label = tp.pattern_quality_label_from_score(pq) if pq is not None else "unknown"
    base = tp.compute_final_opportunity_score(
        screener_score=scored.screener_score, score_direction=scored.score_direction,
        latest_pattern_direction=direction, latest_pattern_strength=strength,
        pattern_quality_score=pq, pattern_quality_label=label)
    final, _, gate, _ = tp.apply_pattern_timeframe_policy(
        has_pattern=True, pattern_quality_score=pq, _pattern_quality_label=label,
        base_final_opportunity_score=base)
    return scored.screener_score, scored.score_direction, gate, final


EXTRA = ["screener_score", "score_direction", "quality_gate", "final_score",
         "quality_score", "trade_direction", "entry_strategy", "entry_price",
         "stop_loss", "take_profit_1", "take_profit_2", "eligible", "legacy_pnl_r",
         "legacy_entry_i", "legacy_exit_i", "legacy_outcome", "shifted_pnl_r"]


def evaluate(rows, bars, tables, scan, hold, cost):
    months = [c.timestamp.isoformat()[:7] for c in bars]
    for r in rows.itertuples(index=False):
        if not (0 <= r.i <= r.known_i < len(bars)) or r.timestamp != bars[r.i].timestamp:
            raise ValueError(f"Signal-bar mismatch: {r.symbol} {r.timestamp} {r.i} {r.known_i}")
        if r.mode == "original" and r.i != r.known_i:
            raise ValueError("Original mode must reproduce the historical timestamp")
        table = tables[r.mode, months[r.known_i]]
        ctx = SimpleNamespace(exchange=ALPACA_VENUE_LABEL, symbol=r.symbol, timeframe=r.timeframe,
                              timestamp=r.timestamp, market_regime=r.market_regime,
                              volatility_regime=r.volatility_regime, candle_expansion=r.candle_expansion,
                              direction_bias=r.direction_bias)
        plan = tp.build_trade_plan_v1_for_stored_pattern(r, bars[r.i], ctx, table)
        eligible = tp.trade_plan_eligible_for_simulation(plan)
        result = tp._simulate_one_with_timing(
            bars, r.known_i, plan, cost_rate=cost, max_bars_entry_scan=scan,
            max_bars_after_entry=hold) if eligible else None
        pq, _ = tp._pattern_quality_pair(table, r.pattern_name, r.timeframe)
        scores = score_fields(r.market_regime, r.volatility_regime, r.candle_expansion,
                              r.direction_bias, r.direction, r.pattern_strength, pq)
        prices = (plan.entry_price, plan.stop_loss, plan.take_profit_1, plan.take_profit_2)
        levels = tuple(float(x) if x is not None else np.nan for x in prices)
        legacy = ((result.pnl_r, result.entry_bar_index, result.exit_bar_index, result.outcome)
                  if result else (np.nan, None, None, None))
        # Isolate the confirmation delay without changing the historical sample,
        # context, execution logic, prices, quality score or sizing.
        shifted = result
        if eligible and r.mode == "original" and r.pattern_name in PIVOTS:
            shifted = tp._simulate_one_with_timing(
                bars, r.i + SWING, plan, cost_rate=cost, max_bars_entry_scan=scan,
                max_bars_after_entry=hold)
        yield (*scores, pq, plan.trade_direction, plan.entry_strategy, *levels, eligible, *legacy,
               shifted.pnl_r if shifted else np.nan)


def run_symbol(root, sym, tf, tables, regime, cost, suffix=""):
    key = f"{sym}_{tf}"
    bars = load_bars(root / "bars" / f"{key}.csv")
    signals = pd.read_parquet(root / f"signals{suffix}" / f"{key}.parquet", columns=BASE).reset_index(drop=True)
    if suffix == "_us":
        # Separate sensitivity. Keep the 5,000-row quality sample on all detectors.
        signals = signals[signals.pattern_name.isin(US_SESSION_PATTERNS)].reset_index(drop=True)
    if not (signals.symbol.eq(sym) & signals.timeframe.eq(tf) & signals["mode"].isin(MODES)).all():
        raise ValueError(f"Unexpected series or mode in {key}")
    scan = tp.MAX_BARS_ENTRY_SCAN_BY_TF.get(tf, tp.MAX_BARS_ENTRY_SCAN)
    hold = tp.MAX_BARS_HOLDING_BY_TF.get(tf, tp.MAX_BARS_AFTER_ENTRY)
    values = pd.DataFrame.from_records(evaluate(signals, bars, tables, scan, hold, cost),
                                       columns=EXTRA)
    out = pd.concat([signals, values], axis=1)
    out["known_timestamp"] = pd.DatetimeIndex([b.timestamp for b in bars]).take(out.known_i)
    out["scan"], out["hold"], out["cost_rate"] = scan, hold, cost
    blocked = PATTERNS_BLOCKED_BY_SCOPE.get(("alpaca", tf), PATTERNS_BLOCKED)
    out["blocked"] = out.pattern_name.isin(blocked)
    # The simulation endpoint skips the Yahoo SPY filter if that series is absent.
    # These are per-signal flags before its portfolio slots and SQL row cap.
    out["ui_ok"] = out.eligible & ~out.blocked
    out["override"] = False  # no forced plans for rejected signals
    if regime is not None:
        days = out.known_timestamp.dt.normalize()
        labels = {d: regime.get_regime_label(d) for d in days.unique()}
        out["spy_regime"] = days.map(labels)
        out["spy_ok"] = ~out.pattern_name.isin(PATTERNS_BEAR_REGIME_ONLY) | out.spy_regime.eq("bearish")
    for col in ["legacy_entry_i", "legacy_exit_i"]:
        out[col] = out[col].astype("Int32")
    path = root / f"plans{suffix}" / f"{key}.parquet"
    out.to_parquet(path.with_suffix(".tmp"), index=False, compression="zstd")
    path.with_suffix(".tmp").replace(path)
    print(key, len(out), int(out.eligible.sum()), int(out.ui_ok.sum()),
          int(out.legacy_pnl_r.notna().sum()), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--symbols", nargs="+", default=SYMBOLS)
    parser.add_argument("--timeframes", nargs="+", default=("1h", "15m", "5m"))
    parser.add_argument("--asof", default="2026-12-29", help="UTC date for original's wall-clock cutoff")
    parser.add_argument("--cost", type=float, default=tp.BACKTEST_TOTAL_COST_RATE_DEFAULT)
    parser.add_argument("--us-session", action="store_true",
                        help="Analyze US-session ORB and VWAP from signals_us/ separately")
    a = parser.parse_args()
    suffix = "_us" if a.us_session else ""
    (a.root / f"plans{suffix}").mkdir(exist_ok=True)
    regime = spy_regimes(a.root)
    for tf in a.timeframes:
        tables = quality_tables(a.root, a.symbols, tf, np.datetime64(a.asof, "m"), suffix)
        for sym in a.symbols:
            run_symbol(a.root, sym, tf, tables, regime, a.cost, suffix)


if __name__ == "__main__":
    main()
