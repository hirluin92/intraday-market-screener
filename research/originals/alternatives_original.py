"""Offline instrumentation of research/scripts/analysis/alternative_strategies.py.

Use --repo <trusted checkout> --data <private SIP folder> from the replay directory.
The original SQL read is replaced by local regular-session Alpaca bars. The
instrumentation preserves the signal code and calls its actual batch simulator.
Trade-level captures stay local. The two minute-price scenarios are sensitivity
tests, not the original script's fills and not a portfolio.
"""
from pathlib import Path
import argparse
import datetime as dt
import gc
import numpy as np
import pandas as pd

CODES = ("S1", "S2", "S3a", "S3b", "S4", "S5", "S6")
SYMBOLS = ("AAPL", "AMD", "AMZN", "NVDA", "SPY", "TSLA")
NY = "America/New_York"
OUT = Path("legacy")


def inputs():
    data = pd.concat([pd.read_csv(Path("bars") / f"{s}_5m.csv") for s in SYMBOLS], ignore_index=True)
    data["ts_et"] = pd.to_datetime(data.timestamp, utc=True).dt.tz_convert(NY).dt.tz_localize(None)
    data = data[data.ts_et >= "2023-01-01"].sort_values(["symbol", "ts_et"]).reset_index(drop=True)
    if data.duplicated(["symbol", "ts_et"]).any():
        raise ValueError("duplicate bars")
    data["slot"] = np.arange(len(data))
    return data


def instrument(repo):
    path = repo / "research/scripts/analysis/alternative_strategies.py"
    source = path.read_text()
    # Discard database block and path mutations, retain imports and all rule code.
    header = source[source.index("import pandas"):source.index("# ── DB")]
    source = header + "\n" + source[source.index("df['ts_et']  = pd.to_datetime"):]
    if "psycopg" in source or "connect(" in source:
        raise ValueError("unexpected data adapter")
    params = [
        "'S1', day, all_idx, 24, None",
        "'S2', day, idx_arr, 24, None",
        "'S3a' if mode=='mr' else 'S3b', day, idx_arr, 12, None",
        "'S4', post_orb, [i], 0, None",
        "'S5', day, entry_i, 12, np.abs(imbalance[sig_i])",
        "'S6', day, idx_arr, 12, None",
    ]
    text = "result_r = sim_batch("
    if source.count(text) != len(params):
        raise ValueError("strategy script changed; check call sites")
    for args in params:
        source = source.replace(text, f"result_r = capture({args}, sim_batch, ", 1)
    # Index the S6 date search once; group membership and order are identical.
    expression = "sym_df[sym_df['date'] == date].sort_values('ts_et').reset_index(drop=True)"
    if source.count(expression) != 1:
        raise ValueError("unexpected S6 slice")
    source = source.replace("dates = sorted(daily_pivots[sym].keys())",
                            "by_date = sym_df.groupby('date')\n    dates = sorted(daily_pivots[sym].keys())")
    source = source.replace(expression, "by_date.get_group(date).sort_values('ts_et').reset_index(drop=True)")
    return compile(source, str(path), "exec")


def record(repo):
    data = inputs()
    captured = {code: [] for code in CODES}

    def capture(code, day, idx, horizon, intensity, simulate, highs, lows, entry, stop, tp, side):
        actual = simulate(highs, lows, entry, stop, tp, side)
        slot = day.slot.to_numpy()[idx]
        # Independent audit of timeouts, simultaneous touches and the sentinel
        # MAX_HOLD=24 when S4 queries a window longer than 24 bars.
        long = side[:, None] == 1
        stopped = np.where(long, lows <= stop[:, None], highs >= stop[:, None])
        targeted = np.where(long, highs >= tp[:, None], lows <= tp[:, None])
        s = np.where(stopped.any(1), stopped.argmax(1), np.inf)
        t = np.where(targeted.any(1), targeted.argmax(1), np.inf)
        check = np.where(s < t, -1., np.where(t < s, abs(tp-entry)/abs(entry-stop), 0.))
        captured[code].append(np.column_stack((
            slot, entry, stop, tp, side, np.full(len(slot), horizon), actual,
            np.isinf(s) & np.isinf(t), (s == t) & np.isfinite(s),
            abs(check-actual) > 1e-10,
            np.full(len(slot), np.nan) if intensity is None else intensity,
        )))
        return actual

    ns = dict(df=data, capture=capture)
    with np.errstate(divide="ignore", invalid="ignore"):
        exec(instrument(repo), ns)
    results = []
    for (name, ref), code in zip(ns["strategies"], CODES, strict=True):
        if not name.startswith(code):
            raise ValueError(name)
        if not captured[code]:
            continue
        a = pd.DataFrame(np.vstack(captured[code]), columns=[
            "slot", "entry", "stop", "target", "side", "hold", "original_r",
            "timeout", "ambiguous", "sentinel_error", "imbalance",
        ])
        take = data.iloc[a.slot.astype(int)].reset_index(drop=True)
        a["timestamp"] = take.timestamp
        a["symbol"] = take.symbol
        a["code"] = code
        a["year"] = take.ts_et.dt.year
        a["hour"] = take.ts_et.dt.hour
        a["slip"] = float(ns["SLIP_R"])
        np.testing.assert_array_equal(a.original_r, ref.r)
        np.testing.assert_array_equal(a.symbol, ref.symbol)
        np.testing.assert_array_equal(take.ts_et.dt.date, ref.date)
        np.testing.assert_array_equal(a.hour, ref.hour)
        np.testing.assert_allclose(a.entry, take.close)
        results.append(a)
    out = pd.concat(results, ignore_index=True)
    out.to_parquet(OUT / "alternative_signals.parquet", compression="zstd", index=False)


def reprice(frame, tape, delay):
    """First tradable open after the script's decision close, then 1-minute paths.

    Stops/targets and R units are the original plan. A gap beyond either level
    flattens immediately at the opening fill (zero gross, still charged slip).
    Use stop first on an ambiguous minute. Exit at the horizon open or session's
    final minute open. Exclude missing paths and inverted stops.
    """
    t = pd.to_datetime(frame.timestamp, utc=True).to_numpy(dtype="datetime64[m]").astype("int64")
    d = np.searchsorted(tape.start, t, side="right")-1
    a = d*390 + (t-tape.start[d]) + 5 + delay
    z = d*390 + tape.end[d]-tape.start[d]-1
    h = frame.hold.to_numpy(dtype=int)*5
    z = np.where(h == 0, z, np.minimum(z, a+h))
    side = frame.side.to_numpy()
    entry, stop, target = frame[["entry", "stop", "target"]].to_numpy().T * tape.scale[d]
    r = (entry-stop)*side
    valid = (a < z) & (r > 0) & ((target-entry)*side > 0)
    gross = np.full(len(frame), np.nan)
    fill = np.full(len(frame), np.nan)
    exit_minute = np.full(len(frame), -1)
    why = np.where(a >= z, "expired", "invalid").astype("<U12")
    for start in range(0, len(frame), 1024):
        ids = np.where(valid[start:start+1024])[0]+start
        if not len(ids):
            continue
        width = (z[ids]-a[ids]).max()+1
        grid = np.minimum(a[ids, None]+np.arange(width), z[ids, None])
        o, high, low, _ = tape.m[grid].transpose(2, 0, 1)
        is_long = side[ids, None] > 0
        st, tp = stop[ids, None], target[ids, None]
        hit_s = np.where(is_long, low <= st, high >= st)
        hit_t = np.where(is_long, high > tp, low < tp)
        liquidation = grid == z[ids, None]
        missing = ~np.isfinite(o)
        j = (hit_s | hit_t | liquidation | missing).argmax(1)
        loc = np.arange(len(ids)), j
        f = o[:, 0]
        open_px = o[loc]
        # At open a target already crossed is observable before any intrabar low.
        gap_win = side[ids]*(open_px-target[ids]) > 0
        gap_loss = side[ids]*(open_px-stop[ids]) <= 0
        flat = (j == 0) & (gap_win | gap_loss)
        lost = hit_s[loc] & ~gap_win
        px = np.where(liquidation[loc] | flat | gap_loss, open_px,
                      np.where(lost, stop[ids], target[ids]))
        code = np.select([missing[loc], liquidation[loc], flat, lost],
                         ["gap_data", "time", "gap_flat", "stop"], default="target")
        why[ids] = code
        fill[ids] = f
        gross[ids] = np.where(missing[loc], np.nan, side[ids]*(px-f)/r[ids])
        exit_minute[ids] = t[ids]+5+delay+j
    return pd.DataFrame(dict(gross=gross, why=why, fill_price=fill,
                             end_min=exit_minute, plan_risk=r,
                             active=t+5+delay), index=frame.index)


def aggregate(detail):
    # S5>3 was mentioned, but never actually run in the source script.
    extra = detail[(detail.code == "S5") & (detail.imbalance > 3)].assign(code="S5_gt3_sensitivity")
    df = pd.concat([detail, extra], ignore_index=True)
    records = []
    for label, selection in (("2023+", df.year >= 2023), ("2024+", df.year >= 2024),
                             ("jul_dec", df.timestamp >= "2026-07-01"),
                             ("dec", df.timestamp >= "2026-12-01"),
                             *((str(y), df.year == y) for y in range(2023, 2027))):
        period = df[selection]
        for code, a in period.groupby("code"):
            pieces = [("all", "all", a)]
            if label == "2024+":
                for column in ("symbol", "hour"):
                    pieces.extend((column, str(key), g) for key, g in a.groupby(column))
            for group, key, b in pieces:
                for mode in ("original", "next", "delay1"):
                    raw = b.original_r if mode == "original" else b[mode+"_gross"]
                    why = None if mode == "original" else b[mode+"_why"]
                    net = raw+b.slip
                    records.append(dict(period=label, code=code, group=group, key=key, mode=mode,
                        signals=len(b), n=raw.count(), gross_avg_r=raw.mean(), net_avg_r=net.mean(),
                        gross_win_pct=100*(raw.dropna()>0).mean(), net_win_pct=100*(net.dropna()>0).mean(),
                        original_timeouts=int(b.timeout.sum()), original_ambiguous=int(b.ambiguous.sum()),
                        sentinel_errors=int(b.sentinel_error.sum()),
                        **{reason: int((why == reason).sum()) if why is not None else 0
                           for reason in ("time", "expired", "invalid", "gap_data", "gap_flat", "stop", "target")}))
    tab = pd.DataFrame(records)
    tab.to_csv(OUT / "alternatives_summary.csv", index=False, float_format="%.8f")
    brief = tab[(tab.period == "2024+") & (tab.group == "all")]
    print(brief.to_string(index=False), flush=True)


def budget_scenario(detail):
    """USD diagnostic separate from script slippage. One entry, one exit.

    3000 USD initial cash. At most three open positions; no same-minute reuse,
    no pyramiding, 1000 USD notional and 15 USD planned risk per order. Quantity
    uses the last known close. A gap above remaining cash cancels the entry.
    Shorts reserve full notional. Borrow and partial executions are not modeled.
    """
    from collections import Counter
    if detail.delay1_why.eq("gap_data").any():
        raise ValueError("budget replay requires complete minute paths")
    data = detail[detail.delay1_gross.notna()].copy()
    data["basis"] = data.entry * data.delay1_plan_risk / (data.side*(data.entry-data.stop))
    data.sort_values(["delay1_active", "symbol"], inplace=True, kind="stable")
    summaries = []
    cols = ["symbol", "timestamp", "basis", "side", "delay1_active", "delay1_end_min",
            "delay1_plan_risk", "delay1_fill_price", "delay1_gross"]
    for period, date in (("2023+", "2023-01-01"), ("2024+", "2024-01-01"),
                         ("jul_dec", "2026-07-01"), ("dec", "2026-12-01")):
        for code, rows in data[data.timestamp >= date].groupby("code"):
            cash = 3000.
            reserved, daily = {}, Counter()
            trades = wins = rejects = 0
            gross = cost = 0.
            for sym, ts, basis, sign, a, end, risk, price, outcome in rows[cols].itertuples(index=False, name=None):
                for key, (last, release) in list(reserved.items()):
                    if last < a:
                        cash += release
                        del reserved[key]
                if len(reserved) >= 3 or sym in reserved:
                    continue
                q = min(int((min(1000., cash-2.)+1e-8)/basis), int((15.+1e-8)/risk))
                if q < 1 or q*price+2. > cash+1e-8:
                    rejects += 1
                    continue
                amount = q*price+2.
                cash -= amount
                pnl = q*risk*outcome
                fee = .70+.0001*(2*q*price+sign*pnl)
                reserved[sym] = (end, amount+pnl-fee)
                trades += 1
                wins += int(pnl > fee)
                gross += pnl
                cost += fee
                daily[ts[:10]] += pnl-fee
            equity = np.r_[3000., 3000.+np.cumsum(list(daily.values()))]
            peak = np.maximum.accumulate(equity)
            np.testing.assert_allclose(cash+sum(x[1] for x in reserved.values()), equity[-1], atol=1e-7)
            summaries.append(dict(period=period, code=code, trades=trades, wins=wins,
                gross_usd=gross, fees_usd=cost, net_usd=gross-cost, cash_rejects=rejects,
                daily_drawdown_pct=100*((peak-equity)/peak).max()))
    report = pd.DataFrame(summaries)
    report.to_csv(OUT / "alternatives_budget.csv", index=False, float_format="%.4f")
    print(report.to_string(index=False), flush=True)


def audit(data):
    from replay_original import Tape
    df = pd.read_parquet(OUT / "alternative_signals.parquet")
    pieces = []
    for sym, group in df.groupby("symbol"):
        tape = Tape(data, sym)
        pieces.append(pd.concat([group, reprice(group, tape, 0).add_prefix("next_"),
                                 reprice(group, tape, 1).add_prefix("delay1_")], axis=1))
        del tape
    detail = pd.concat(pieces, ignore_index=True)
    detail.to_parquet(OUT / "alternative_checks.parquet", compression="zstd", index=False)
    aggregate(detail)
    budget_scenario(detail)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--repo", type=Path, required=True)
    cli.add_argument("--data", type=Path, required=True)
    cli.add_argument("--reprice-only", action="store_true")
    args = cli.parse_args()
    OUT.mkdir(exist_ok=True)
    if not args.reprice_only:
        record(args.repo)
        gc.collect()
    audit(args.data)
