"""Offline diagnostic replay of three research studies in this repository.

Inputs in working directory: bars/<symbol>_<tf>.csv, plans/<symbol>_<tf>.parquet
from the replay scripts. Run with --repo <checkout>. No DB access or orders.
The MC replay deliberately retains synthetic runner P&L, overlapping trades
and monthly caps. It diagnoses the old analysis, not a portfolio forecast.
"""
import argparse
import importlib
from pathlib import Path
import sys

import numpy as np
import pandas as pd

NY = "America/New_York"
SYMBOLS = ("SPY", "AAPL", "AMD", "AMZN", "NVDA", "TSLA")


def bars(symbol, tf):
    d = pd.read_csv(f"bars/{symbol}_{tf}.csv")
    d["timestamp"] = pd.to_datetime(d.timestamp, utc=True)
    assert d.symbol.eq(symbol).all() and d.timestamp.is_monotonic_increasing and d.timestamp.is_unique
    return d


class Rows(list):
    """Cheap row lookups for the original iloc[k] loops over price records."""
    @property
    def iloc(self):
        return self


def archive_patterns(a, d):
    """Use all seven original detectors. Vectorize only the indicator lookups."""
    g = d.copy()
    g["rsi14"] = a._rsi(g.close)
    g["atr14"] = a._atr(g.high, g.low, g.close)
    g["macd"] = a._ema(g.close, 9) - a._ema(g.close, 20)
    g["vol_ratio"] = g.volume / g.volume.rolling(20).mean().replace(0, np.nan)
    g["vol_ratio_prev"] = g.volume / g.volume.shift().replace(0, np.nan)
    g["body"] = (g.close - g.open).abs()
    g["body_ratio"] = g.body / (g.high - g.low).replace(0, np.nan)
    g["is_bull"] = g.close > g.open
    g["is_swing_low"] = a._swing_low(g.low, a.SWING_WINDOW)
    g["is_swing_high"] = a._swing_high(g.high, a.SWING_WINDOW)
    g["last_swing_low"] = g.low.where(g.is_swing_low).ffill(limit=40)
    g["last_swing_high"] = g.high.where(g.is_swing_high).ffill(limit=40)
    lo = g.low.rolling(20).min()
    g["price_pos_range"] = (g.close - lo) / (g.high.rolling(20).max() - lo).replace(0, np.nan)
    rows = g.to_dict("records")
    valid = (g.index >= 45) & g.timestamp.dt.tz_convert(NY).dt.hour.ge(a.MIN_HOUR_ET)
    valid &= g.rsi14.notna() & g.atr14.notna()
    for i in np.flatnonzero(valid):
        r = rows[i]
        s = a._detect_engulfing_bullish_row(r, rows[i-1])
        if s is not None and s >= .45:
            yield i, "engulfing_bullish", "bullish", s
        for key, direction, suffix, double in [
                ("low", "bullish", "bull", "double_bottom"),
                ("high", "bearish", "bear", "double_top")]:
            if not r["is_swing_" + key]:
                continue
            prev = g.iloc[i-45:i]
            for label in ["rsi", "macd"]:
                fn = getattr(a, f"_detect_{label}_div_{suffix}_row")
                s = fn(r, prev)
                if s is not None and s >= .45:
                    yield i, f"{label}_divergence_{suffix}", direction, s
            s = getattr(a, f"_detect_{double}_row")(r, Rows(rows[i-45:i]))
            if s is not None and s >= .45:
                yield i, double, direction, s


def spy_regimes(a):
    # Same 50-hour EMA and last-of-day logic, substituting Alpaca for Yahoo.
    g = bars("SPY", "1h")
    trend = pd.Series(np.where(g.close > a._ema(g.close, 50), "bullish", "bearish"))
    return trend.groupby(g.timestamp.dt.tz_convert(NY).dt.date).last()


def archive_15m(a, sym, d, trend):
    """Original archive study, including its permissive fill rule, then wait five bars.
    The original SPY filter sees the close of the current day. Its effect can
    be isolated by subsequently using the most recent prior session instead.
    """
    dates = d.timestamp.dt.tz_convert(NY).dt.date.to_numpy()
    prior = trend.shift()
    prices = d.to_dict("records")
    for i, pattern, direction, score in archive_patterns(a, d):
        e, s, t1, t2, risk = a._compute_entry_stop_tp(prices[i], direction, pattern)
        for wait in ([0] if pattern == "engulfing_bullish" else [0, a.SWING_WINDOW]):
            start = i + wait + 1
            future = Rows(prices[start:start+a.MAX_BARS_ENTRY+a.MAX_BARS_HOLD])
            result = a._simulate_trade(e, s, t1, t2, direction, future)
            j = start + result["bars_to_entry"] - 1 if result["entry_filled"] else None
            yield dict(symbol=sym, pattern_name=pattern, direction=direction, i=i,
                       pattern_timestamp=prices[i]["timestamp"], delay=wait, strength=score,
                       within_universe=sym in a.SYMBOLS, entry_price=e, stop_price=s,
                       tp1_price=t1, tp2_price=t2, regime_eod=trend.get(dates[i], "unknown"),
                       regime_prior=prior.get(dates[i], "unknown"),
                       touched=j is not None and prices[j]["low"] <= e <= prices[j]["high"],
                       overnight_entry=j is not None and dates[j] != dates[i],
                       **result)


def analysis_15m(det, sim, sym, d):
    """Independent 02/03/04 scripts. Here swings are +/-2, not +/-5."""
    g = det.compute_indicators(d)
    hours = g.timestamp.dt.tz_convert(NY).dt.hour.to_numpy()
    # Restrict lookups to exactly the rows used by simulate_trade.
    for detector in det.DETECTORS:
        for pat in detector(g):
            i = pat["bar_index"]
            if hours[i] < sim.MIN_HOUR_ET:
                continue
            pat["timestamp"] = g.timestamp.iat[i]
            pat["atr14"] = g.atr14.iat[i]
            stop = i + 2 + sim.MAX_BARS_HOLDING
            window = d.iloc[i:stop].reset_index(drop=True)
            result = sim.simulate_trade(pat, window)
            yield dict(symbol=sym, i=i, within_universe=sym not in sim.SYMBOLS_BLOCKED,
                       pattern_timestamp=pat["timestamp"], pattern_name=pat["pattern_name"],
                       direction=pat["direction"], strength=pat["pattern_strength"], **result)


def describe_15m(df, version, metric):
    if df.empty:
        return
    df = df[df.within_universe & df.entry_filled]
    for label, group in [("ALL", df), *df.groupby("pattern_name")]:
        if group.empty:
            continue
        yield dict(study=version, pattern_name=label, n=len(group), mean_r=group[metric].mean(),
                   win=(group[metric] > 0).mean(), sum_r=group[metric].sum(),
                   untouched=int((~group.touched).sum()) if "touched" in group else np.nan,
                   overnight_entry=int(group.overnight_entry.sum()) if "overnight_entry" in group else np.nan)


def fifteen(out):
    a = importlib.import_module("research.scripts._archive.analyze_15m")
    det = importlib.import_module("research.scripts.analysis.02_patterns_15m")
    sim = importlib.import_module("research.scripts.analysis.03_val_15m")
    trend = spy_regimes(a)
    for sym in SYMBOLS:
        d = bars(sym, "15m")
        print("15m archive", sym, flush=True)
        if sym == SYMBOLS[0]:
            sample = d.head(480)
            ref = a.detect_patterns_for_symbol(a.compute_indicators(sample))
            exact = sorted((r["timestamp"], r["pattern_name"], r["direction"], r["strength"]) for r in ref)
            fast = sorted((d.timestamp.iat[i], p, side, s) for i, p, side, s in archive_patterns(a, sample))
            assert fast == exact
        pd.DataFrame(archive_15m(a, sym, d, trend)).to_parquet(out/f"archive_{sym}.parquet", index=False)
        print("15m analysis", sym, flush=True)
        pd.DataFrame(analysis_15m(det, sim, sym, d)).to_parquet(out/f"analysis_{sym}.parquet", index=False)
    summarize_fifteen(a, out)


def archive_touch(a, df, same_day):
    """Require an actual cross of the planned price within the *original* scan.
    On the same-day sensitivity, liquidate a timeout at the last available close.
    This still uses OHLC, with stop priority on a tie, not broker executions.
    """
    for sym, subset in df[df.within_universe].groupby("symbol"):
        d = bars(sym, "15m")
        days = d.timestamp.dt.tz_convert(NY).dt.date.to_numpy()
        src = d.to_dict("records")
        for r in subset.itertuples(index=False):
            start = r.i + r.delay + 1
            j = next((k for k in range(start, min(start + a.MAX_BARS_ENTRY, len(d)))
                      if src[k]["low"] <= r.entry_price <= src[k]["high"]), None)
            if j is None or (same_day and days[j] != days[r.i]):
                continue
            future = Rows(src[j:j + a.MAX_BARS_HOLD])
            if same_day:
                future = Rows(bar for k, bar in enumerate(future, j) if days[k] == days[j])
            sim = a._simulate_trade(r.entry_price, r.stop_price, r.tp1_price, r.tp2_price,
                                    r.direction, future)
            assert sim["entry_filled"] and sim["bars_to_entry"] == 1
            pnl = sim["pnl_r"]
            if same_day and sim["outcome"] == "timeout":
                side = 1 if r.direction == "bullish" else -1
                pnl += side * (future[-1]["close"] - r.entry_price) / abs(r.entry_price - r.stop_price)
            yield dict(pattern_name=r.pattern_name, pnl_r=pnl, within_universe=True,
                       entry_filled=True, touched=True, overnight_entry=days[j] != days[r.i])


def summarize_fifteen(a, out):
    df = pd.concat([pd.read_parquet(out/f"archive_{s}.parquet") for s in SYMBOLS])
    m = pd.concat([pd.read_parquet(out/f"analysis_{s}.parquet") for s in SYMBOLS])
    rows = list(describe_15m(m, "analysis_original", "pnl_r_slip"))
    rows.extend(describe_15m(df[df.delay.eq(0)], "archive_all", "pnl_r"))
    piv = df[df.pattern_name.ne("engulfing_bullish")]
    for delay, regime, label in [
            (0, "regime_eod", "archive_step6_original"),
            (5, "regime_eod", "archive_step6_wait5"),
            (5, "regime_prior", "archive_step6_wait5_prior")]:
        x = piv[piv.delay.eq(delay) & (piv[regime].eq(piv.direction) | piv[regime].eq("unknown"))]
        rows.extend(describe_15m(x, label, "pnl_r"))
    prior = piv[piv.delay.eq(a.SWING_WINDOW) & piv.regime_prior.eq(piv.direction)]
    for same_day, label in [(False, "wait5_prior_touch"), (True, "wait5_prior_touch_day")]:
        strict = pd.DataFrame(archive_touch(a, prior, same_day))
        rows.extend(describe_15m(strict, label, "pnl_r"))
    pd.DataFrame(rows).to_csv(out/"studies_15m.csv", index=False)


def select_mc(mc, d, tf):
    ok = d.entry_filled.astype(str).str.lower().isin(["true", "1"])
    ok &= d.pattern_name.isin(mc.PATTERNS) & d.pattern_strength.fillna(0).ge(mc.MIN_STR)
    if tf == "5m":
        ok &= d.provider.eq("alpaca") & d.pattern_timestamp.dt.tz_convert(NY).dt.hour.isin(mc.HOURS_5M)
    else:
        ok &= d.provider.ne("ibkr")
    x = d[ok].copy()
    if x.empty:
        return x.assign(eff_r=np.nan, net_r=np.nan)
    x["eff_r"] = x.apply(mc.eff_r, axis=1)
    x["net_r"] = x.eff_r - mc.SLIP
    assert np.isfinite(x.net_r).all()
    return x


def mc_summary(d):
    k = d.bars_to_entry + d.bars_to_exit
    early = k <= 5
    return dict(n=len(d), unique_symbol_times=len(d.drop_duplicates(["symbol", "pattern_timestamp"])),
                first=d.pattern_timestamp.min(), last=d.pattern_timestamp.max(),
                mean_r=d.net_r.mean(), win=d.net_r.gt(0).mean(), sum_r=d.net_r.sum(),
                mean_before_flat_slip=d.eff_r.mean(), mean_backend_pnl_r=d.pnl_r.mean(),
                entries_before_confirmation=int(d.bars_to_entry.le(5).sum()),
                targets_by_confirmation=int((early & d.outcome.isin(["tp1", "tp2"])).sum()),
                stops_by_confirmation=int((early & d.outcome.eq("stop")).sum()),
                early_net_r=d.net_r[early].sum(), later_net_r=d.net_r[~early].sum())


def report_mc(mc, study, both, samples, sims):
    split = {}
    for tf, d in both.items():
        cutoff = mc.OOS_1H_FROM if tf == "1h" else mc.OOS_5M_FROM
        cap = mc.SLOT_CAP_1H if tf == "1h" else mc.SLOT_CAP_5M
        for period, group in [("all", d), ("v6_oos", d[d.pattern_timestamp.ge(cutoff)])]:
            split[tf, period] = mc.build_monthly_blocks(group, slot_cap=cap)
            ordered = group.sort_values("pattern_timestamp")
            limited = ordered.groupby(ordered.pattern_timestamp.dt.strftime("%Y-%m")).head(cap)
            if len(group):
                np.testing.assert_allclose(limited.net_r, np.concatenate(split[tf, period]))
            for selection, population in [("all", group), ("capped", limited)]:
                for pattern, x in [("ALL", population), *population.groupby("pattern_name")]:
                    samples.append(dict(study=study, timeframe=tf, period=period, selection=selection,
                                        pattern_name=pattern, **mc_summary(x)))
    for period in ["all", "v6_oos"]:
        one, five = split["1h", period], split["5m", period]
        if not one or not five:
            continue
        combo = np.array([mc.RISK_1H * a.sum() + mc.RISK_5M * b.sum() for a in one for b in five])
        sim = mc.run_mc_v6_blocks(one, five, mc.RISK_1H, mc.RISK_5M)
        sims.append(dict(study=study, period=period, months_1h=len(one), months_5m=len(five),
                         positive_pairs=int((combo > 0).sum()), pairs=len(combo), scenarios=mc.N_SIM,
                         initial=mc.CAPITAL, **sim))


def study_frames(mc, sym, tf):
    from plans_original import SWING, tp, load_bars

    key = f"{sym}_{tf}"
    src = pd.read_parquet(Path("plans") / f"{key}.parquet",
                          filters=[("pattern_name", "in", list(mc.PATTERNS)), ("eligible", "=", True)])
    src = src[src.pattern_strength.ge(mc.MIN_STR)].copy()
    if tf == "5m":
        src = src[src.timestamp.dt.tz_convert(NY).dt.hour.isin(mc.HOURS_5M)]
    src["provider"] = "alpaca"
    src["entry_filled"] = src.legacy_pnl_r.notna()
    src["bars_to_entry"] = src.legacy_entry_i - src.i
    src["bars_to_exit"] = src.legacy_exit_i - src.legacy_entry_i
    src.rename(columns=dict(timestamp="pattern_timestamp", legacy_pnl_r="pnl_r", legacy_outcome="outcome",
                            stop_loss="stop_price", take_profit_1="tp1_price", take_profit_2="tp2_price"),
               inplace=True)
    old = src[src["mode"].eq("original")].copy()
    causal = src[src["mode"].eq("causal")].copy()
    candles = load_bars(Path("bars") / f"{key}.csv")
    delayed = []
    for plan in old.rename(columns=dict(stop_price="stop_loss", tp1_price="take_profit_1",
                                        tp2_price="take_profit_2")).itertuples(index=False):
        result = tp._simulate_one_with_timing(
            candles, plan.i + SWING, plan, cost_rate=plan.cost_rate,
            max_bars_entry_scan=plan.scan, max_bars_after_entry=plan.hold)
        if result is None:
            delayed.append((False, np.nan, None, np.nan, np.nan))
        else:
            assert result.entry_bar_index > plan.i + SWING
            delayed.append((True, result.pnl_r, result.outcome, result.entry_bar_index - plan.i,
                            result.exit_bar_index - result.entry_bar_index))
    frozen = old.copy()
    cols = ["entry_filled", "pnl_r", "outcome", "bars_to_entry", "bars_to_exit"]
    frozen[cols] = pd.DataFrame(delayed, index=old.index, columns=cols)
    np.testing.assert_allclose(frozen.pnl_r, old.shifted_pnl_r, equal_nan=True, atol=1e-8)
    for name, df in [("sip_original", old), ("sip_wait5", frozen), ("sip_causal", causal)]:
        yield name, df


def compare_mc(mc, tf, old, frozen):
    # A missing fill earns zero. Retain the same pre-entry denominator on both sides.
    assert old[["symbol", "i", "pattern_name"]].equals(frozen[["symbol", "i", "pattern_name"]])
    for frame, tag in [(old, "old"), (frozen, "wait")]:
        fills = select_mc(mc, frame, tf)
        old[tag + "_r"] = fills.net_r.reindex(old.index, fill_value=0)
        old[tag + "_filled"] = frame.entry_filled
    for pattern, x in [("ALL", old), *old.groupby("pattern_name")]:
        paired = x[x.old_filled & x.wait_filled]
        yield dict(timeframe=tf, pattern_name=pattern, candidates=len(x),
                   old_n=x.old_filled.sum(), wait_n=x.wait_filled.sum(), both_n=len(paired),
                   old_r_per_signal=x.old_r.mean(), wait_r_per_signal=x.wait_r.mean(),
                   old_r_both=paired.old_r.mean(), wait_r_both=paired.wait_r.mean(),
                   delta_r_per_signal=(x.wait_r-x.old_r).mean())


def replay_mc(mc, out):
    data = {"sip_original": {}, "sip_wait5": {}, "sip_causal": {}}
    pairs, yearly = [], []
    for tf in ["1h", "5m"]:
        tables = {name: [] for name in data}
        for sym in SYMBOLS:
            print("MC", sym, tf, flush=True)
            for name, df in study_frames(mc, sym, tf):
                tables[name].append(df)
        frames = {name: pd.concat(parts, ignore_index=True) for name, parts in tables.items()}
        pairs.extend(compare_mc(mc, tf, frames["sip_original"], frames["sip_wait5"]))
        for name, frame in frames.items():
            x = select_mc(mc, frame, tf)
            data[name][tf] = x
            for year, year_df in x.groupby(x.pattern_timestamp.dt.year):
                for pattern, group in [("ALL", year_df), *year_df.groupby("pattern_name")]:
                    yearly.append(dict(study=name, timeframe=tf, year=year, pattern_name=pattern,
                                       **mc_summary(group)))
            x[["symbol", "pattern_name", "pattern_timestamp", "i", "bars_to_entry", "bars_to_exit",
               "outcome", "entry_price", "stop_price", "tp1_price", "tp2_price", "eff_r",
               "pnl_r", "net_r"]].to_parquet(out/f"{name}_{tf}.parquet", index=False)
    pd.DataFrame(yearly).to_csv(out/"v6_yearly.csv", index=False)
    pd.DataFrame(pairs).to_csv(out/"v6_paired.csv", index=False)
    return data


def monte_carlo(repo, out, archived_only):
    mc = importlib.import_module("research.scripts.monte_carlo.monte_carlo_v6")
    samples, sims, both = [], [], {}
    for tf, file in [("1h", "val_1h_production_2026.csv"), ("5m", "val_5m_v2.csv")]:
        d = pd.read_csv(repo/"research"/"datasets"/file)
        d["pattern_timestamp"] = pd.to_datetime(d.pattern_timestamp, utc=True)
        both[tf] = select_mc(mc, d, tf)
    report_mc(mc, "project_csv", both, samples, sims)
    if not archived_only:
        sys.path.insert(0, str((repo/"backend").resolve()))
        replay = replay_mc(mc, out)
        for study, data in replay.items():
            report_mc(mc, study, data, samples, sims)
    pd.DataFrame(samples).to_csv(out/"v6_signals.csv", index=False)
    pd.DataFrame(sims).to_csv(out/"v6_simulations.csv", index=False)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo", type=Path, default=Path.cwd())
    p.add_argument("--out", type=Path, default=Path("legacy"))
    p.add_argument("--study", choices=("all", "15m", "mc", "archive"), default="all")
    args = p.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    sys.path.insert(0, str(args.repo.resolve()))
    if args.study in {"all", "15m"}:
        fifteen(args.out)
    if args.study in {"all", "mc", "archive"}:
        monte_carlo(args.repo, args.out, args.study == "archive")


if __name__ == "__main__":
    main()
