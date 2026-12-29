"""Call the repository's /backtest/simulation handler offline on December 2026.

Supply every query via a private SQLite fixture holding Alpaca data only.
The local fixture uses the same SQLAlchemy ORM, omits unused columns' constraints
and replaces PostgreSQL-only storage types. No service is started and no external
database, brokerage or network is accessed. Results intentionally retain the
repository's historical timing, pricing, costs and portfolio accounting.
"""
from __future__ import annotations

import argparse
import asyncio
import inspect
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.v1.routes.backtest import get_backtest_simulation
from app.models.candle import Candle
from app.models.candle_context import CandleContext
from app.models.candle_feature import CandleFeature
from app.models.candle_indicator import CandleIndicator
from app.models.candle_pattern import CandlePattern
from app.services import pattern_backtest as pb
from plans_original import ALPACA_VENUE_LABEL, BASE, SYMBOLS

START = datetime(2026, 12, 1, tzinfo=UTC)
ASOF = datetime(2026, 12, 29, tzinfo=UTC)
END = ASOF - timedelta(microseconds=1)


class FixtureClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return ASOF.astimezone(tz) if tz else ASOF.replace(tzinfo=None)


class OfflineAdapter:
    def __init__(self, orm):
        self.orm = orm

    async def execute(self, stmt):
        return self.orm.execute(stmt)


def fixture(engine, root, tf):
    cutoff = ASOF - timedelta(days=pb._BACKTEST_WINDOW_DAYS)
    metadata = ["timestamp", "symbol", "provider", "exchange", "timeframe", "asset_type"]
    def attach(frame):
        frame = frame.copy()
        frame["provider"], frame["exchange"] = "alpaca", ALPACA_VENUE_LABEL
        frame["timeframe"] = tf
        frame["asset_type"] = frame.symbol.map(lambda s: "etf" if s == "SPY" else "stock")
        frame["timestamp"] = frame.timestamp.dt.strftime("%Y-%m-%d %H:%M:%S.%f")
        return frame

    parts = []
    for sym in SYMBOLS:
        frame = pd.read_parquet(root / "signals" / f"{sym}_{tf}.parquet",
                                columns=BASE, filters=[("mode", "==", "original")])
        parts.append(frame[frame.timestamp.between(cutoff, END)])
    all_rows = pd.concat(parts, ignore_index=True)
    # Only the final 5,000 signals preceding December are observable by the
    # historical quality query. Its SQL leaves ties unspecified.
    prior = all_rows[all_rows.timestamp < START].sort_values(
        "timestamp", ascending=False, kind="stable").head(pb.PATTERN_QUALITY_AGGREGATE_LIMIT)
    live = all_rows[all_rows.timestamp >= START]
    patterns = pd.concat([prior, live], ignore_index=True)
    patterns["id"] = patterns.index + 1
    patterns["candle_feature_id"] = patterns.symbol.map(
        {s: 1 + j*1_000_000 for j, s in enumerate(SYMBOLS)}) + patterns.i
    patterns["candle_context_id"] = patterns.candle_feature_id
    info = dict(timeframe=tf, detected=len(live), first_signal=live.timestamp.min(),
                last_signal=live.timestamp.max(), quality_n=len(prior),
                first_quality_signal=prior.timestamp.min(), last_quality_signal=prior.timestamp.max())
    since = prior.timestamp.min() - timedelta(days=2)
    bars = []
    horizons = {3: 0, 5: 0}
    for j, sym in enumerate(SYMBOLS):
        b = pd.read_csv(root / "bars" / f"{sym}_{tf}.csv")
        b.timestamp = pd.to_datetime(b.timestamp, utc=True)
        b["id"] = b.index + 1 + j*1_000_000
        bars.append(b[b.timestamp.between(since, END)])
        i = prior.loc[prior.symbol == sym, "i"].to_numpy()
        for h in horizons:
            horizons[h] += int((b.timestamp.iloc[i+h] >= START).sum())
    info.update({f"quality_cross_month_{h}": n for h, n in horizons.items()})
    b = attach(pd.concat(bars, ignore_index=True))
    pat = attach(patterns)
    ctx = pat.drop_duplicates("candle_feature_id").copy()
    ctx["id"] = ctx["candle_feature_id"]
    ft = ctx.copy()
    ft["candle_id"] = ft.id

    tables = [
        (Candle, b, ["id", "open", "high", "low", "close", "volume"]),
        (CandleFeature, ft, ["id", "candle_id"]),
        (CandleContext, ctx, ["id", "candle_feature_id", "market_regime", "volatility_regime",
                               "candle_expansion", "direction_bias"]),
        (CandlePattern, pat, ["id", "candle_feature_id", "candle_context_id",
                              "pattern_name", "pattern_strength", "direction"]),
        (CandleIndicator, None, []),
    ]
    with engine.begin() as conn:
        for cls, frame, cols in tables:
            name = cls.__tablename__
            definition = ", ".join(f'"{c.name}"' + (" INTEGER PRIMARY KEY" if c.name == "id" else "")
                                   for c in cls.__table__.columns)
            conn.exec_driver_sql(f'CREATE TABLE "{name}" ({definition})')
            if frame is not None:
                frame[cols + metadata].to_sql(name, conn, index=False, if_exists="append",
                                               chunksize=5000)
        conn.exec_driver_sql("CREATE INDEX lookup_ctx ON candle_contexts(candle_feature_id)")
        conn.exec_driver_sql("CREATE INDEX lookup_pat ON candle_patterns(candle_feature_id)")
    return info


async def run_one(root, tf):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    info = fixture(engine, root, tf)
    defaults = {k: v.default.default for k, v in inspect.signature(
        get_backtest_simulation).parameters.items() if k != "session"}
    # UI preset 'Tutti i pattern', Alpaca, explicit custom period, trades included.
    defaults.update(provider="alpaca", timeframe=tf, date_from=START.date().isoformat(),
                    date_to=END.date().isoformat(), include_trades=True)
    with Session(engine) as ds, patch.object(pb, "datetime", FixtureClock):
        result = await get_backtest_simulation(**defaults, session=OfflineAdapter(ds))
    engine.dispose()
    trades = pd.DataFrame([t.model_dump() for t in result.trades])
    if not trades.empty:
        trades.to_csv(root / "ui" / f"trades_{tf}.csv", index=False)
        info["net_wins"] = int((trades.pnl_r > 0).sum())
        info["exit_after_signal_day"] = int((trades.timestamp.dt.date != trades.exit_timestamp.dt.date).sum())
    info.update({name: getattr(result, name) for name in (
        "initial_capital", "final_capital", "total_return_pct", "total_trades", "skipped_trades",
        "max_drawdown_pct", "expectancy_r", "profit_factor", "win_rate", "regime_filter_active",
        "trades_skipped_by_capital", "max_concurrent_positions", "quality_lookup_dt_to")})
    info["row_cap"] = defaults["pattern_row_limit"]
    assert info["total_trades"] + info["skipped_trades"] == min(info["detected"], info["row_cap"])
    print(info, flush=True)
    return info


def audit_trade_times(root, tf):
    """Match the actual API result to independently evaluated rows, restoring entry times.

    The API returns the signal candle's timestamp, not the timestamp of entry.
    Time columns are starts of candles, in UTC, not the instant of an actual fill.
    """
    df = pd.read_csv(root / "ui" / f"trades_{tf}.csv")
    df["timestamp"] = pd.to_datetime(df.timestamp, utc=True)
    df["exit_timestamp"] = pd.to_datetime(df.exit_timestamp, utc=True)
    parts = []
    for sym in df.symbol.unique():
        key = f"{sym}_{tf}"
        b = pd.read_csv(root / "bars" / f"{key}.csv", usecols=["timestamp"])
        bars = pd.to_datetime(b.timestamp, utc=True)
        cols = ["timestamp", "i", "symbol", "pattern_name", "legacy_entry_i", "legacy_exit_i",
                "legacy_pnl_r", "legacy_outcome", "ui_ok", "scan", "hold"]
        plans = pd.read_parquet(root / "plans" / f"{key}.parquet",
                                columns=cols, filters=[("mode", "==", "original"),
                                                       ("timestamp", ">=", START)])
        plans = plans[plans.ui_ok & plans.legacy_entry_i.notna()].copy()
        plans["entry_timestamp"] = bars.iloc[plans.legacy_entry_i.to_numpy(dtype=int)].array
        plans["exit_timestamp"] = bars.iloc[plans.legacy_exit_i.to_numpy(dtype=int)].array
        parts.append(plans)
    joint = df.merge(pd.concat(parts), on=["timestamp", "symbol", "pattern_name", "exit_timestamp"],
                     how="left", validate="one_to_one")
    assert np.allclose(joint.pnl_r, joint.legacy_pnl_r, rtol=0, atol=1e-10)
    assert (joint.entry_timestamp > joint.timestamp).all()
    joint["overnight"] = joint.entry_timestamp.dt.date != joint.exit_timestamp.dt.date
    joint["entry_delay_bars"] = joint.legacy_entry_i - joint.i
    joint.to_csv(root / "ui" / f"matched_{tf}.csv", index=False)
    return dict(timeframe=tf, matched=len(joint), overnight=int(joint.overnight.sum()),
                deferred_to_another_day=int((joint.timestamp.dt.date != joint.entry_timestamp.dt.date).sum()),
                same_bar_exits=int(joint.legacy_exit_i.eq(joint.legacy_entry_i).sum()),
                timeouts=int(joint.legacy_outcome.eq("timeout").sum()),
                gross_wins_net_loss=int((joint.outcome.eq("win") & joint.pnl_r.le(0)).sum()))


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--timeframes", nargs="+", default=("1h", "15m", "5m"))
    parser.add_argument("--audit-only", action="store_true",
                        help="After building all plans and running this script, match trades and entry bars")
    args = parser.parse_args()
    (args.root / "ui").mkdir(exist_ok=True)
    if args.audit_only:
        extras = pd.DataFrame([audit_trade_times(args.root, tf) for tf in args.timeframes])
        extras.to_csv(args.root / "ui" / "entry_audit.csv", index=False)
        print(extras.to_string(index=False))
        return
    results = [await run_one(args.root, tf) for tf in args.timeframes]
    pd.DataFrame(results).to_csv(args.root / "ui" / "december.csv", index=False)


if __name__ == "__main__":
    asyncio.run(main())
