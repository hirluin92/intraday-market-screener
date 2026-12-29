"""Segnala massimi e minimi divergenti tra due fonti. Eseguire dopo verifica_diaria.py. Nessuna correzione automatica."""

from zipfile import ZipFile

import pandas as pd

from .storico_pubblico import archive, fresh
from .verifica_diaria import REF, report, validate


def check(sym, out):
    fresh(out, [sym + "-extremes.csv"])
    validate(sym, out)
    path = out / (sym + "-daily.zip")
    archive(path, *REF[sym][:2])
    with ZipFile(path) as z:
        daily = pd.read_csv(z.open(REF[sym][2]))
    if sym == "AAPL":
        daily = daily.rename(
            columns={
                "Price": "close",
                "Date": "date",
                "Open": "open",
                "High": "high",
                "Low": "low",
            }
        )
        daily.date = pd.to_datetime(daily.date, format="%m/%d/%Y").dt.strftime(
            "%Y-%m-%d"
        )
    daily = daily.set_index("date")
    days = pd.read_csv(out / (sym + "-sessions.csv"), index_col="session")
    full = days.index[days.gaps == 0]
    x = pd.read_csv(out / (sym + ".csv"))
    agg = x.groupby(x.timestamp.str[:10]).agg(
        {"open": "first", "close": "last", "low": "min", "high": "max"}
    )
    # Su AAPL normalizziamo entrambi i feed rispetto alla propria apertura per separare l'effetto rettifiche.
    if sym == "AAPL":
        agg = agg.div(agg.open, axis=0)
        daily = daily[["low", "high", "close", "open"]].div(daily.open, axis=0)
    z = agg.loc[full].join(
        daily[["low", "high"]].rename(columns={"low": "low_ref", "high": "high_ref"}),
        how="inner",
    )
    d = pd.concat([z.high / z.high_ref - 1, 1 - z.low / z.low_ref], axis=1).max(axis=1)
    w = (d[d > 0.005] * 10000).round(2).rename("outside_bp")
    w.to_csv(out / (sym + "-extremes.csv"))
    return {
        "sessions": len(z),
        "outside_over_50bp": len(w),
        "outside_over_100bp": int((w > 100).sum()),
        "worst_date": w.idxmax() if len(w) else None,
        "worst_bp": float(w.max()) if len(w) else None,
        "by_year": w.groupby(w.index.str[:4]).size().to_dict(),
    }


if __name__ == "__main__":
    report(check, "extremes.json")
