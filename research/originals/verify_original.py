"""Cross-check replay against the four unmodified backend extractors on real slices.

A fresh in-memory SQLite database per slice implements the storage boundary only.
No broker session or network is used. DDL and bulk INSERT are adapted locally
because production tables use PostgreSQL JSONB and Timescale composite keys.
"""
import argparse
import asyncio
from collections import Counter
from datetime import timezone
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from extract_original import PIVOTS, SWING, ctx, fe, ind, pt, read, signals


class LocalStore:
    def __init__(self):
        self.engine = create_engine("sqlite://")
        self.db = Session(self.engine)
        self.counts = Counter()
        for cls in (fe.Candle, fe.CandleFeature, ind.CandleIndicator, pt.CandleContext, pt.CandlePattern):
            table = cls.__table__
            columns = ", ".join(f'"{c.name}" ' + ("TEXT" if c.name == "market_metadata" else str(c.type))
                                for c in table.columns)
            self.db.connection().exec_driver_sql(f'CREATE TABLE "{table.name}" ({columns})')

    async def execute(self, stmt):
        if not stmt.is_insert:
            return self.db.execute(stmt)
        # Each slice is inserted only once, so upsert and insert are equivalent.
        table = stmt.table
        out = []
        for record in stmt._multi_values[0]:
            self.counts[table.name] += 1
            row = {getattr(k, "name", k): v for k, v in record.items()}
            row["id"] = self.counts[table.name]
            out.append(row)
        return self.db.connection().execute(table.insert(), out)

    async def commit(self):
        self.db.commit()

    def close(self):
        self.db.close()
        self.engine.dispose()


async def run_backend(bars):
    store = LocalStore()
    try:
        store.db.execute(fe.Candle.__table__.insert(), [bar._asdict() for bar in bars])
        await store.commit()
        base = dict(symbol=bars[0].symbol, timeframe=bars[0].timeframe, provider="alpaca",
                    exchange="ALPACA_US", limit=len(bars))
        await fe.extract_features(store, fe.FeatureExtractRequest(**base))
        await ind.extract_indicators(store, ind.IndicatorExtractRequest(**base))
        await ctx.extract_context(store, ctx.ContextExtractRequest(**base, lookback=50))
        await pt.extract_patterns(store, pt.PatternExtractRequest(**base))
        index = {bar.timestamp: i for i, bar in enumerate(bars)}
        return [(index[row.timestamp.replace(tzinfo=timezone.utc)], row.pattern_name,
                 float(row.pattern_strength), row.direction)
                for row in store.db.scalars(select(pt.CandlePattern))]
    finally:
        store.close()


def compare(observed, expected, label):
    a, b = Counter(observed), Counter(expected)
    if a != b:
        raise AssertionError(f"{label} excess {list((a-b).items())[:3]}, missing {list((b-a).items())[:3]}")
    return len(observed)


async def verify(path, n):
    bars = read(path)[-n:]
    data = list(signals(bars))
    snapshot = [(r[2], *r[4:7]) for r in data if r[7] == "original" and r[2] >= 50]
    ref = await run_backend(bars)
    count = compare(snapshot, [r for r in ref if r[0] >= 50], "historical")
    pivots = [r[8] for r in data if r[7] == "causal" and r[4] in PIVOTS and r[2] >= 50]
    cuts = {n-1, n//2, *(pivots[-1:])}
    checked = 0
    for end in sorted(cuts):
        prefix = ref if end == n-1 else await run_backend(bars[:end+1])
        online = [r for r in prefix if r[0] == end or (r[0] == end-SWING and r[1] in PIVOTS)]
        actual = [(r[2], *r[4:7]) for r in data if r[7] == "causal" and r[8] == end]
        checked += compare(actual, online, f"causal bar {end}")
        if any(r[1] in PIVOTS and r[0] > end-SWING for r in prefix):
            raise AssertionError("an unconfirmed pivot appeared on the last bars")
        earlier = [r for r in signals(bars[:end+1]) if r[7] == "causal"]
        compare(earlier, [r for r in data if r[7] == "causal" and r[8] <= end], "prefix stability")
    print(f"{path.stem}: historical={count}, causal={checked}, cuts={len(cuts)}", flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("files", nargs="+", type=Path)
    cli.add_argument("--bars", type=int, default=500)
    args = cli.parse_args()
    for path in args.files:
        asyncio.run(verify(path, args.bars))
