"""Confronta aperture e chiusure delle giornate complete con una seconda pubblicazione."""

import argparse
import io
import json
from pathlib import Path
from zipfile import ZipFile

import pandas as pd

from .storico_pubblico import archive, digest, fresh

REF = {
    "SPY": (
        "guillemservera/sp500-nasdaq-spy-qqq-ohlcv-data",
        "77f947b109deb88b9f6412baf1f1e558264a8305e52015b185bd6853c58ce605",
        "SPY.csv",
    ),
    "AAPL": (
        "shiivvvaam/apple-stock-market-historical-data-1980-2024",
        "efc2c8ab9420d0c693cbae72bfd5c698583a172014ee8b88229d4825624acd84",
        "AAPL(80-24) Final.csv",
    ),
}


def validate(sym, out):
    info = json.loads((out / (sym + "-quality.json")).read_text(encoding="utf-8"))
    if digest(out / (sym + ".csv")) != info["csv_sha256"]:
        raise ValueError("CSV al minuto modificato.")


def compare(sym, out):
    validate(sym, out)
    name, sha, csv = REF[sym]
    f = out / (sym + "-daily.zip")
    url = archive(f, name, sha)
    with ZipFile(f) as z:
        ref = pd.read_csv(io.BytesIO(z.read(csv)))
    if sym == "AAPL":
        ref = ref.rename(columns={"Price": "close", "Date": "date", "Open": "open"})
        ref.date = pd.to_datetime(ref.date, format="%m/%d/%Y").dt.strftime("%Y-%m-%d")
    ref = ref.set_index("date")
    days = pd.read_csv(out / (sym + "-sessions.csv"), index_col="session")
    full = days.index[days.gaps == 0]
    x = pd.read_csv(out / (sym + ".csv"), usecols=["timestamp", "open", "close"])
    sessions = x.groupby(x.timestamp.str.slice(0, 10)).agg(
        {"open": "first", "close": "last"}
    )
    if not sessions.index.is_unique or not ref.index.is_unique:
        raise ValueError("Date duplicate")
    z = sessions.loc[full].join(ref[["close", "open"]].add_suffix("_ref"), how="inner")
    d = (1e4 * ((z.close / z.open) - (z.close_ref / z.open_ref))).abs()
    stats = {
        "url": url,
        "sha256": sha,
        "full_sessions": len(full),
        "compared": len(z),
        "absolute_diff_intraday_return_bp_median": round(float(d.median()), 3),
        "absolute_diff_intraday_return_bp_p95": round(float(d.quantile(0.95)), 3),
        "absolute_diff_intraday_return_bp_max": round(float(d.max()), 3),
        "max_day": str(d.idxmax()),
        "intraday_return_corr": round(
            float((z.close / z.open).corr(z.close_ref / z.open_ref)), 6
        ),
    }
    if sym == "SPY":
        for k in ["open", "close"]:
            abs_diff = (z[k] - z[k + "_ref"]).abs()
            stats[k + "_diff_median_usd"] = round(float(abs_diff.median()), 5)
            stats[k + "_diff_p95_usd"] = round(float(abs_diff.quantile(0.95)), 5)
    return stats


def report(callback, name):
    cli = argparse.ArgumentParser()
    cli.add_argument("--out", type=Path, required=True)
    root = cli.parse_args().out
    try:
        fresh(root, [name])
        results = {sym: callback(sym, root) for sym in REF}
        text = json.dumps(results, indent=2, allow_nan=False)
        (root / name).write_text(text + "\n", encoding="utf-8")
        print(text)
    except (ValueError, OSError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    report(compare, "daily-check.json")
