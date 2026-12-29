"""Reproducible mechanical execution check on two local Stock Data Archive files."""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
from bisect import bisect_left
from collections import Counter
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP
from decimal import Decimal as D
from pathlib import Path

import pyarrow.parquet as pq

from .quotes import SECOND, ZERO, Plan, Quote, replay

SHA256 = {
    "1min": "4c71b06b49a83c964db738632b9e6c96243e3c1df4f07558ab3618a252fe8c4d",
    "quotes": "3b83642ee152bbe408da169c080df8d808d0c97ba18ee8bb6325b61177d8e54b",
}
START = int(datetime(2026, 11, 9, 14, 30, tzinfo=UTC).timestamp()) * SECOND
END = START + 390 * 60 * SECOND
WINDOW = 300 * SECOND


def read_sample(directory):
    def load(kind, columns):
        path = directory / f"AAPL_2026-11-09_{kind}.parquet"
        if hashlib.sha256(path.read_bytes()).hexdigest() != SHA256[kind]:
            raise ValueError(f"{path.name} diverso dal campione di riferimento")
        return pq.read_table(path, columns=columns)

    bars = load("1min", ["timestamp", "low", "close"])
    minutes = {
        r["timestamp"]: r for r in bars.to_pylist() if START <= r["timestamp"] < END
    }
    if set(minutes) != set(range(START, END, 60 * SECOND)):
        raise ValueError("Griglia dei minuti incompleta")
    table = load(
        "quotes",
        [
            "ts_sip",
            "bid_price",
            "ask_price",
            "bid_size",
            "ask_size",
            "ts_event",
            "conditions",
            "indicators",
        ],
    )
    ticks = []
    for batch in table.to_batches(max_chunksize=16_384):
        for ts, bid, ask, bs, qs, origin, cond, flags in zip(
            *(c.to_pylist() for c in batch.columns)
        ):
            if START <= ts < END:
                ticks.append(
                    Quote("AAPL", ts, bid, ask, bs, qs, origin, cond == flags == "1")
                )
    times = [q.time_ns for q in ticks]
    if any(b <= a for a, b in itertools.pairwise(times)):
        raise ValueError("Ordine dei messaggi non univoco")
    return minutes, ticks, times


def run(minutes, ticks, times, lag):
    statuses, reasons = Counter(), Counter()
    gross = fees = ZERO
    max_gap = 0
    partial = 0
    for start in range(START + WINDOW, END, WINDOW):
        # The only signal inputs are the five *previous* minute bars.
        previous = [minutes[t] for t in range(start - WINDOW, start, 60 * SECOND)]
        level = (
            (min(b["low"] for b in previous) + previous[-1]["close"]) / 2
        ).quantize(D(".01"), rounding=ROUND_HALF_UP)
        risk = (level / 1000).quantize(D(".01"), rounding=ROUND_HALF_UP)
        end = start + WINDOW
        plan = Plan(
            "AAPL",
            start,
            start + 60 * SECOND,
            end - 5 * SECOND,
            end,
            2,
            level,
            level - risk,
            level + risk,
            level + 2 * risk,
            latency_ns=lag * SECOND,
        )
        i, j = bisect_left(times, start), bisect_left(times, end)
        result = replay(plan, ticks[i:j])
        statuses[result.status] += 1
        reasons.update(f.leg for f in result.fills if f.leg != "entry")
        gross += result.gross if result.gross is not None else ZERO
        fees += result.fees
        max_gap = max(max_gap, result.max_silence_ns)
        if (
            result.fills
            and sum(f.quantity for f in result.fills if f.leg == "entry")
            < plan.quantity
        ):
            partial += 1

    return {
        "latency_s": lag,
        "plans": sum(statuses.values()),
        "status": dict(statuses),
        "partial_entries": partial,
        "exit_fills": dict(reasons),
        "gross_usd": None if statuses["open"] else float(gross),
        "fees_usd": float(fees),
        "net_usd": None if statuses["open"] else float(gross - fees),
        "max_silence_ms": round(max_gap / 1e6, 3),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--data", type=Path, required=True, help="Directory dei due file Parquet AAPL"
    )
    args = parser.parse_args()
    minutes, ticks, times = read_sample(args.data)
    results = [run(minutes, ticks, times, lag) for lag in (0, 1, 5)]
    print(
        json.dumps(
            {
                "symbol": "AAPL",
                "session": "2026-11-09",
                "minutes": len(minutes),
                "tick_count": len(ticks),
                "eligible_ticks": sum(q.usable(SECOND) for q in ticks),
                "sha256": SHA256,
                "scenarios": results,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
