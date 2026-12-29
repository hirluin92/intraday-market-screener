"""Barre al minuto delle copie pubbliche di ricerca SPY e AAPL."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pandas_market_calendars as cal
import requests

SOURCES = {
    "SPY": (
        "gratefuldata/intraday-stock-data-1-min-sp-500-200821",
        "8bd52867b248359db437f2fd809ac1faafc3f69449679aae9d499423487ccd5e",
        "2008-01-22",
        "2021-05-06",
        2,
    ),
    "AAPL": (
        "johnkd/aapl-historical-intraday-dataset",
        "174121e432cd05ec658f9c9d0e9251efef8c68627322c54723bc0b19c688ee70",
        "2010-01-04",
        "2019-12-31",
        0,
    ),
}


def digest(f):
    with open(f, "rb") as r:
        return hashlib.file_digest(r, "sha256").hexdigest()


def safe(out):
    repo = Path(__file__).resolve().parents[2]
    if out.resolve().is_relative_to(repo):
        raise ValueError("Scegli una cartella dati esterna al progetto.")


def archive(file, dataset, sha):
    safe(file)
    url = "https://www.kaggle.com/api/v1/datasets/download/" + dataset
    error = f"Fonte diversa dalla copia verificata per {dataset}. Download sospeso. Ricontrollare la versione su Kaggle prima di confrontare i risultati."
    if file.is_symlink():
        raise ValueError("Collegamento non ammesso")
    if not file.exists():
        print(f"Download di {dataset}", flush=True)
        try:
            r = requests.get(url, timeout=(10, 120))
            r.raise_for_status()
        except requests.RequestException:
            raise ValueError(
                f"Kaggle non disponibile per {dataset}. Verificare la connessione e l'accesso alla fonte."
            ) from None
        if hashlib.sha256(r.content).hexdigest() != sha:
            raise ValueError(error)
        with file.open("xb") as handle:
            handle.write(r.content)
    if digest(file) != sha:
        raise ValueError(error)
    return url


def fresh(out, names):
    safe(out)
    for name in names:
        if (out / name).exists() or (out / name).is_symlink():
            raise ValueError(
                f"Il file {name} esiste gia. Scegli una nuova cartella dati."
            )


def run(sym, out, reference):
    dataset, sha, start, end, offset = SOURCES[sym]
    fresh(out, [sym + suffix for suffix in (".csv", "-sessions.csv", "-quality.json")])
    out.mkdir(exist_ok=True, parents=True)
    file = out / (sym + ".zip")
    url = archive(file, dataset, sha)
    fields = ["date", "open", "high", "low", "close", "volume"]
    x = (
        pd.read_csv(file, usecols=fields)
        if sym == "SPY"
        else pd.read_csv(file, names=fields, header=None)
    )
    x.date = pd.to_datetime(
        x.date, format="%Y%m%d  %H:%M:%S" if sym == "SPY" else "%Y-%m-%d %H:%M:%S"
    )
    rows = len(x)
    x = x.drop_duplicates().sort_values("date")
    if x.date.duplicated().any():
        raise ValueError("Duplicati con valori diversi")
    t = x.pop("date") + pd.Timedelta(hours=offset)
    x.index = (
        pd.DatetimeIndex(t)
        .tz_localize("America/New_York")
        .tz_convert("UTC")
        .rename("timestamp")
    )
    schedule = cal.get_calendar("NYSE").schedule(start, end)
    grid = pd.DatetimeIndex(
        np.concatenate(
            [
                pd.date_range(op, cl, freq="1min", inclusive="left").to_numpy(
                    dtype="datetime64[ns]"
                )
                for op, cl in zip(schedule.market_open, schedule.market_close)
            ]
        ),
        tz="UTC",
    )
    d = x.loc[x.index.isin(grid)].copy()
    valid = (
        np.isfinite(d).all(axis=1)
        & (d.volume > 0)
        & (d.low > 0)
        & (d.low <= d[["open", "close"]].min(axis=1))
        & (d.high >= d[["open", "close"]].max(axis=1))
    )
    ok = d[valid].copy()
    ok.insert(0, "symbol", sym)
    csv = out / (sym + ".csv")
    ok.to_csv(csv, date_format="%Y-%m-%dT%H:%M:%SZ")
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
    counts.to_csv(out / (sym + "-sessions.csv"), date_format="%Y-%m-%d")
    h = {
        "dataset": "https://www.kaggle.com/datasets/" + dataset,
        "download_url": url,
        "source_sha256": sha,
        "csv_sha256": digest(csv),
        "calendar": "NYSE",
        "start": start,
        "end": end,
        "adjustment": (
            "Undocumented, no obvious dividend adjustment in comparison to daily close. Volume units undocumented."
            if sym == "SPY"
            else "Provider claims dividend and split adjustments. Not suitable for absolute order sizes without converting to then-traded units."
        ),
        "time_assumption": f"Minute start. Raw time +{offset}h as America/New_York, then UTC. Inferred from session boundaries. Not certified.",
        "source_rows": rows,
        "identical_duplicates": rows - len(x),
        "off_calendar": len(x) - len(d),
        "rejected_volume": int((d.volume <= 0).sum()),
        "rejected_total": len(d) - len(ok),
        "valid": len(ok),
        "expected": len(grid),
        "missing_minutes": len(grid) - len(ok),
        "sessions": len(schedule),
        "complete": int((counts.gaps == 0).sum()),
        "early_closes": int((counts.expected == 210).sum()),
        "complete_early_closes": int(
            ((counts.expected == 210) & (counts.gaps == 0)).sum()
        ),
        "first_minute_present": int(schedule.market_open.isin(ok.index).sum()),
        "last_minute_present": int(
            (schedule.market_close - pd.Timedelta(minutes=1)).isin(ok.index).sum()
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
    if sym == "SPY" and reference:
        q = ok[ok.index.isin(schedule.market_close - pd.Timedelta(minutes=1))].close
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
    text = json.dumps(h, indent=2, ensure_ascii=False)
    (out / (sym + "-quality.json")).write_text(text + "\n", encoding="utf-8")
    print(sym, len(ok), "barre valide e", len(grid) - len(ok), "minuti mancanti.")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--symbol", required=True, choices=SOURCES)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--spy-reference", type=Path)
    a = p.parse_args()
    try:
        run(a.symbol, a.out, a.spy_reference)
    except (ValueError, OSError) as exc:
        p.error(str(exc))
