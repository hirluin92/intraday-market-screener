"""Verifica due archivi indipendenti di SPY, senza concatenarli. Nessun accesso al broker.
python spy_recente.py --out dati --reference research/datasets/spy_1d.csv
"""

import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pandas as pd
import pandas_market_calendars as cal
import requests

SOURCES = {
    "SPY2426": (
        "kaizhu256/spy-1min-ohlcv-over-2yr-2024-03-11-to-2026-03-13",
        "895af27824dac4be45ddddd5a2ed5da1a41515d774a8aaba986381babca7799e",
        "2024-03-11",
        "2026-03-13",
    ),
    "SPY2223": (
        "charafovic/spy-intraday-data",
        "6bb88bcaf4d987287ce24988ca63f1c25fc941456ed4d542667d64761ac2c369",
        "2022-09-30",
        "2023-09-29",
    ),
}


def build(key, out, reference=None):
    item, sha, start, end = SOURCES[key]
    file = out / (key + ".zip")
    url = "https://www.kaggle.com/api/v1/datasets/download/" + item
    if not file.exists():
        r = requests.get(url, timeout=(8, 90))
        r.raise_for_status()
        if hashlib.sha256(r.content).hexdigest() != sha:
            raise ValueError("Archivio inatteso")
        file.write_bytes(r.content)
    if hashlib.sha256(file.read_bytes()).hexdigest() != sha:
        raise ValueError("Archivio inatteso")
    if key == "SPY2426":
        with ZipFile(file) as z:
            bars = pd.read_csv(z.open("table_spy_intraday.csv"))
        times = pd.to_datetime(bars.iminu.astype(str), format="%Y%m%d%H%M%S", utc=True)
        if not times.dt.strftime("%Y%m%d").eq(bars.idte.astype(str)).all():
            raise ValueError("Date incoerenti")
        tz = "UTC"
        x = bars[["popn", "phgh", "plow", "pcls", "pvol"]].copy()
    else:
        x = pd.read_csv(file)
        tz = "America/New_York"
        times = (
            pd.to_datetime(x.pop("timestamp")).dt.tz_localize(tz).dt.tz_convert("UTC")
        )
    x.columns = ["open", "high", "low", "close", "volume"]
    x.index = pd.DatetimeIndex(times, name="timestamp")
    if not x.index.is_unique or not x.index.is_monotonic_increasing:
        raise ValueError("Barre duplicate o disordinate")
    sch = cal.get_calendar("NYSE").schedule(start, end)
    grid = pd.DatetimeIndex(
        [
            t
            for op, cl in zip(sch.market_open, sch.market_close)
            for t in pd.date_range(op, cl, freq="1min", inclusive="left")
        ]
    )
    d = x.loc[x.index.isin(grid)].copy()
    ok = d[
        np.isfinite(d).all(axis=1)
        & (d.low > 0)
        & (d.volume > 0)
        & (d.low <= d[["open", "close"]].min(axis=1))
        & (d.high >= d[["open", "close"]].max(axis=1))
    ].copy()
    ok.insert(0, "symbol", "SPY")
    csv = out / (key + ".csv")
    counts = (
        pd.DataFrame(
            {
                "expected": pd.Series(1, index=grid).groupby(grid.normalize()).sum(),
                "valid": ok.groupby(ok.index.normalize()).size(),
            }
        )
        .fillna(0)
        .astype(int)
    )
    counts["gaps"] = counts.expected - counts.valid
    counts.index.name = "session"
    counts.to_csv(out / (key + "-sessions.csv"), date_format="%Y-%m-%d")
    h = {
        "dataset": "https://www.kaggle.com/datasets/" + item,
        "download_url": url,
        "source_sha256": sha,
        "calendar": "NYSE",
        "start": start,
        "end": end,
        "adjustment": "Not certified. Never combine with other sources without checking adjustment, conditions, times and volume units.",
        "time_assumption": tz
        + " minute start inferred from session boundaries, output in UTC",
        "source_rows": len(x),
        "off_calendar": len(x) - len(d),
        "rejected_volume": int((d.volume <= 0).sum()),
        "rejected_total": len(d) - len(ok),
        "valid": len(ok),
        "expected": len(grid),
        "missing_minutes": len(grid) - len(ok),
        "sessions": len(sch),
        "complete": int((counts.gaps == 0).sum()),
        "early_closes": int((counts.expected == 210).sum()),
        "complete_early_closes": int(
            ((counts.expected == 210) & (counts.gaps == 0)).sum()
        ),
        "first_minute_present": int(sch.market_open.isin(ok.index).sum()),
        "last_minute_present": int(
            (sch.market_close - pd.Timedelta(minutes=1)).isin(ok.index).sum()
        ),
        "yearly": {
            str(k): {
                "sessions": len(g),
                "complete": int((g.gaps == 0).sum()),
                "valid": int(g.valid.sum()),
                "missing": int(g.gaps.sum()),
            }
            for k, g in counts.groupby(counts.index.year)
        },
    }
    if reference:
        q = ok[ok.index.isin(sch.market_close - pd.Timedelta(minutes=1))].close
        q.index = q.index.strftime("%Y-%m-%d")
        p = pd.read_csv(reference, index_col="day").close
        e = (p - q).dropna().abs()
        h["reference_close_diff_usd"] = {
            "description": "Last minute vs daily CSV, closing auction or vendor definitions may differ. No price substitution.",
            "days": len(e),
            "within_cent": int((e <= 0.01001).sum()),
            "median": round(float(e.median()), 5),
            "p95": round(float(e.quantile(0.95)), 5),
            "max": round(float(e.max()), 5),
            "max_day": str(e.idxmax()),
        }
    ok.to_csv(csv, date_format="%Y-%m-%dT%H:%M:%SZ")
    h["csv_sha256"] = hashlib.sha256(csv.read_bytes()).hexdigest()
    text = json.dumps(h, indent=2)
    (out / (key + "-quality.json")).write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--reference", type=Path)
    args = p.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    for k in SOURCES:
        build(k, args.out, args.reference)
