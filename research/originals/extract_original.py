"""Offline replay of the backend's complete detector registry.

Run from repository root with PYTHONPATH=backend, using the backend environment
and pyarrow. CSVs must contain sorted regular-session candles named SYMBOL_TF.csv.
The full input is one chronological series, without scheduler or database limits.
'original' intentionally includes hindsight and is a diagnostic only. 'causal'
can be acted on *after* the close of known_i, never at the pivot's open or close.
"""
from __future__ import annotations

import argparse
import csv
from collections import namedtuple
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from time import monotonic
from types import SimpleNamespace as Row

import pyarrow as pa
import pyarrow.parquet as pq

from app.services import context_extraction as ctx
from app.services import feature_extraction as fe
from app.services import indicator_extraction as ind
from app.services import pattern_extraction as pt

Candle = namedtuple("Candle", "id timestamp open high low close volume symbol timeframe provider exchange asset_type market_metadata")
PIVOTS = {
    "double_bottom", "double_top", "rsi_divergence_bull", "rsi_divergence_bear",
    "macd_divergence_bull", "macd_divergence_bear",
}
SWING = ind._SWING_WINDOW
OHLCV = ["open", "high", "low", "close", "volume"]
LABELS = ["candle_expansion", "volatility_regime", "market_regime", "direction_bias"]
VALUES = ["rsi_14", "atr_14", "ema_9", "ema_20", "ema_50", "volume_ratio_vs_ma20"]
SCHEMA = pa.schema([
    ("symbol", pa.string()), ("timeframe", pa.string()), ("i", pa.int64()),
    ("timestamp", pa.timestamp("us", tz="UTC")), ("pattern_name", pa.string()),
    ("pattern_strength", pa.float64()), ("direction", pa.string()),
    ("mode", pa.string()), ("known_i", pa.int64()),
    *((name, pa.float64()) for name in OHLCV),
    *((name, pa.string()) for name in LABELS),
    *((name, pa.float64()) for name in VALUES),
])


def read(path):
    sym, tf = path.stem.rsplit("_", 1)
    rows = []
    with path.open(newline="") as src:
        for i, row in enumerate(csv.DictReader(src)):
            ts = datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00"))
            if ts.tzinfo is None or row["symbol"] != sym or (i and ts <= rows[-1].timestamp):
                raise ValueError(f"{path} row {i}: expected a single symbol, ordered UTC bars")
            vals = [float(row[k]) for k in OHLCV]
            if min(vals[:4]) <= 0 or vals[-1] < 0:
                raise ValueError(f"{path} row {i}: bad price or volume")
            rows.append(Candle(i, ts.astimezone(timezone.utc), *vals, sym, tf,
                               "alpaca", "ALPACA_US", "etf" if sym == "SPY" else "stock", None))
    return rows


def gap_flags(h, l, c):
    """Same as _calc_fair_value_gaps; discard filled gaps, which cannot re-enter."""
    up = [False] * len(c)
    down = up.copy()
    active = []
    for j in range(2, len(c)):
        hi, lo, close = h[j], l[j], c[j]
        active = [(bull, a, b) for bull, a, b in active
                  if (lo > a if bull else hi < b)]
        if lo > h[j-2] and (lo-h[j-2])/h[j-2]*100 >= ind._FVG_MIN_GAP_PCT:
            active.append((True, h[j-2], lo))
        if hi < l[j-2] and (l[j-2]-hi)/hi*100 >= ind._FVG_MIN_GAP_PCT:
            active.append((False, hi, l[j-2]))
        best = float("inf")
        for bull, a, b in active:
            if a <= close <= b:
                mid = (a+b)/2
                d = abs(close-mid)/mid*100
                if d < best:
                    best = d
                    up[j], down[j] = bull, not bull
    n = min(len(c), 1000)
    if (up[:n], down[:n]) != ind._calc_fair_value_gaps(h[:n], l[:n], c[:n])[:2]:
        raise AssertionError("gap implementation differs from backend")
    return up, down


def causal_blocks(o, h, l, c):
    """Last output of _calc_order_blocks on every prefix, without quadratic rescans.

    The original threshold uses the *whole input* average body. Keep all eligible
    candidates alive independent of that threshold, filter on the current prefix
    average at selection time. Invalidation and nearest-block tie order are intact.
    """
    up = [False] * len(c)
    down = up.copy()
    strength = [None] * len(c)
    total = 0.0
    active = []
    for j, close in enumerate(c):
        total += abs(close-o[j])
        threshold = max(total/(j+1), 1e-12) * ind._OB_MIN_IMPULSE_RATIO
        active = [entry for entry in active if
                  (close >= entry[1] if entry[0] else close <= entry[2])]
        if j >= 2:
            impulse = abs(c[j-1]-o[j-1])
            bull = c[j-2] < o[j-2] and c[j-1] > o[j-1] and close > max(o[j], c[j-1])
            bear = c[j-2] > o[j-2] and c[j-1] < o[j-1] and close < min(o[j], c[j-1])
            if (bull or bear) and impulse > o[j-1]*ind._OB_MIN_BODY_PCT:
                active.append((bull, l[j-2], h[j-2], impulse))
        best = float("inf")
        for bull, a, b, body in active:
            if a <= close <= b and body > threshold:
                d = abs(close-(a+b)/2)/close*100
                if d < best:
                    best = d
                    up[j], down[j] = bull, not bull
                    strength[j] = min(1., body / (threshold+1e-12))
    for n in (31, 127, 391, 997):
        if n <= len(c):
            ref = ind._calc_order_blocks(o[:n], h[:n], l[:n], c[:n])
            if (up[n-1], down[n-1], strength[n-1]) != (ref[0][-1], ref[1][-1], ref[5][-1]):
                raise AssertionError(f"order blocks differ at {n}")
    return up, down, strength


def rounded(value, digits=8):
    return round(value, digits) if value is not None else None


def structure(h, l, c, sh, sl, delayed):
    if delayed:
        # A pivot at i becomes a usable level at i+SWING, at the original price.
        h = [0.] * SWING + h[:-SWING]
        l = [0.] * SWING + l[:-SWING]
        sh = [False] * SWING + sh[:-SWING]
        sl = [False] * SWING + sl[:-SWING]
    high, low, dh, dl, _, pos = ind._calc_structural_levels(c, h, l, sh, sl)
    fib = ind._calc_fibonacci_levels(c, high, low)
    return high, low, dh, dl, pos, *fib[3:]


def set_levels(row, j, levels, blocks, sh, sl):
    high, low, dh, dl, pos, f38, f50, f62 = levels
    row.last_swing_high = rounded(high[j], 12)
    row.last_swing_low = rounded(low[j], 12)
    row.is_swing_high = sh
    row.is_swing_low = sl
    row.dist_to_swing_high_pct = rounded(dh[j])
    row.dist_to_swing_low_pct = rounded(dl[j])
    row.price_position_in_range = rounded(pos[j])
    row.dist_to_fib_382_pct = rounded(f38[j])
    row.dist_to_fib_500_pct = rounded(f50[j])
    row.dist_to_fib_618_pct = rounded(f62[j])
    row.in_ob_bullish = blocks[0][j]
    row.in_ob_bearish = blocks[1][j]
    row.ob_strength = rounded(blocks[2][j], 4)


def returns(bars):
    yield None
    for i in range(1, len(bars)):
        prev = bars[i-1].close
        yield round((bars[i].close-prev)/prev*100, 12)


def signals(bars, benchmark=None, lookback=50):
    tf = bars[0].timeframe
    o, h, l, c, v = [[getattr(bar, field) for bar in bars] for field in OHLCV]
    ema9, ema20, ema50 = (ind._calc_ema(c, period) for period in (9, 20, 50))
    rsi, atr = ind._calc_rsi(c, 14), ind._calc_atr(h, l, c, 14)
    vol = ind._calc_volume_ma(v, 20)
    sh, sl = ind._calc_swing_points(h, l, window=SWING)
    levels = structure(h, l, c, sh, sl, False)
    confirmed = structure(h, l, c, sh, sl, True)
    provider = "alpaca" if benchmark is None else "yahoo_finance"
    vw, dvw, _, _, oh, ol, doh, dol = ind._calc_vwap_and_session_levels(bars, provider, tf)
    rs = [None] * len(c)
    if benchmark is not None and bars[0].symbol != "SPY":
        spy = dict(zip((b.timestamp for b in benchmark), returns(benchmark)))
        aligned = [spy.get(b.timestamp) for b in bars]
        rs = ind._calc_relative_strength(list(returns(bars)), aligned)[2]
    cvd = ind._calc_cvd(o, h, l, c, v, vol)[3]
    gap_up, gap_down = gap_flags(h, l, c)
    raw = ind._calc_order_blocks(o, h, l, c)
    blocks = raw[0], raw[1], raw[5]
    del raw
    past_blocks = causal_blocks(o, h, l, c)
    if (blocks[0][-1], blocks[1][-1]) != (past_blocks[0][-1], past_blocks[1][-1]):
        raise AssertionError("last prefix must equal full series")
    prev = None
    features, history, causal_history = [], [], []
    k = pt._PREV_FEATURES_LOOKBACK
    for i, bar in enumerate(bars):
        computed = fe._compute_features_for_candle(bar, bars[i-1] if i else None)
        if computed is None:
            raise ValueError(f"invalid candle {bar}")
        # Match the SQL Numeric columns before converting to detector floats.
        for key in ("close_position_in_range", "pct_return_1", "volume_ratio_vs_prev",
                    "lower_wick", "upper_wick", "range_size", "body_size"):
            if computed[key] is not None:
                unit = Decimal("1e-8" if key == "close_position_in_range" else "1e-12")
                computed[key] = float(computed[key].quantize(unit, rounding=ROUND_HALF_UP))
        feat = Row(**computed)
        context = Row(**ctx._classify_context(feat, (features+[feat])[-lookback:], timeframe=tf))
        row = Row(
            rsi_14=rounded(rsi[i]), atr_14=rounded(atr[i], 12), ema_9=rounded(ema9[i], 12),
            ema_20=rounded(ema20[i], 12), ema_50=rounded(ema50[i], 12),
            price_vs_ema20_pct=rounded((c[i]-ema20[i])/ema20[i]*100) if ema20[i] else None,
            price_vs_ema50_pct=rounded((c[i]-ema50[i])/ema50[i]*100) if ema50[i] else None,
            volume_ratio_vs_ma20=rounded(v[i]/vol[i]) if vol[i] and vol[i] > 0 else None,
            vwap=rounded(vw[i], 12), price_vs_vwap_pct=rounded(dvw[i]),
            opening_range_high=rounded(oh[i], 12), opening_range_low=rounded(ol[i], 12),
            price_vs_or_high_pct=rounded(doh[i]), price_vs_or_low_pct=rounded(dol[i]),
            in_fvg_bullish=gap_up[i], in_fvg_bearish=gap_down[i],
            cvd_trend=cvd[i], rs_signal=rs[i],
        )
        causal = Row(**vars(row))
        set_levels(row, i, levels, blocks, sh[i], sl[i])
        set_levels(causal, i, confirmed, past_blocks, False, False)
        original = pt._run_detectors(feat, context, prev, features[-k:], row, history)
        current = pt._run_detectors(feat, context, prev, features[-k:], causal, causal_history)
        # Only these six detectors require a pivot on the signal bar. They read
        # pivot information up through i and no global order-block statistics.
        current.extend(x for x in original if x[0] in PIVOTS)
        if original or current:
            tail = (*bar[2:7], *(getattr(context, key) for key in LABELS),
                    *(getattr(row, key) for key in VALUES))
            for mode, matches in (("original", original), ("causal", current)):
                for name, strength, direction in matches:
                    known = i + SWING if mode == "causal" and name in PIVOTS else i
                    if known >= len(bars):
                        raise AssertionError("unconfirmed pivot")
                    yield (bar.symbol, tf, i, bar.timestamp, name, round(strength, 8),
                           direction, mode, known, *tail)
        prev = context
        features = (features+[feat])[-max(lookback, k):]
        history = (history+[row])[-k:]
        causal_history = (causal_history+[causal])[-k:]


def extract(path, output, us_session=False, lookback=50):
    started = monotonic()
    bars = read(path)
    spy = read(path.with_name(f"SPY_{bars[0].timeframe}.csv")) if us_session else None
    output.mkdir(parents=True, exist_ok=True)
    dst = output / f"{path.stem}.parquet"
    partial = dst.with_suffix(".tmp")
    batch, n = [], 0
    with pq.ParquetWriter(partial, SCHEMA, compression="zstd") as writer:
        for record in signals(bars, spy, lookback):
            batch.append(record)
            n += 1
            if len(batch) == 8192:
                writer.write_table(pa.Table.from_arrays(list(zip(*batch)), schema=SCHEMA))
                batch.clear()
        if batch:
            writer.write_table(pa.Table.from_arrays(list(zip(*batch)), schema=SCHEMA))
    partial.replace(dst)
    print(f"{path.stem}: {len(bars)} bars, {n} detections (both modes), {monotonic()-started:.1f}s", flush=True)


def position_lookup(path, output):
    """Emit the backend's price_position_in_range indexed by CSV row (0-based)."""
    bars = read(path)
    h, l, c = [[getattr(bar, field) for bar in bars] for field in ("high", "low", "close")]
    sh, sl = ind._calc_swing_points(h, l, window=SWING)
    table = pa.table({
        mode: pa.array((rounded(v) for v in structure(h, l, c, sh, sl, delayed)[4]), type=pa.float64())
        for mode, delayed in (("original", False), ("causal", True))
    })
    output.mkdir(parents=True, exist_ok=True)
    dst = output / f"{path.stem}.parquet"
    partial = dst.with_suffix(".tmp")
    pq.write_table(table, partial, compression="zstd")
    partial.replace(dst)
    print(f"{path.stem}: {len(bars)} price positions", flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("files", nargs="+", type=Path)
    cli.add_argument("--output", required=True, type=Path)
    cli.add_argument("--lookback", type=int, default=50)
    cli.add_argument("--us-session", action="store_true", help="Diagnostic only: use backend US session and SPY logic on the same Alpaca inputs")
    cli.add_argument("--positions", action="store_true", help="Write position lookups only")
    args = cli.parse_args()
    for path in args.files:
        if args.positions:
            position_lookup(path, args.output)
        else:
            extract(path, args.output, args.us_session, args.lookback)
