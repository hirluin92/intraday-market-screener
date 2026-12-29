"""Recupera i campioni pubblici usati nei due test di esecuzione. Nessun accesso al conto."""

import argparse
import hashlib
from pathlib import Path
from zipfile import ZipFile

import pandas as pd
import pandas_market_calendars as cal
import requests

DIGEST = {
    "frd_sample_stock_AAPL.zip": "ee34df56acb62c9ff53eba5fb9d8eee4756f4285e974945b95526bbd9e2ff91f",
    "frd_sample_stock_AMD.zip": "fa5b4036413b64216e009e121b42de812c407d35bffb89a56c22ee0cec22b2f1",
    "frd_sample_stock_AMZN.zip": "7f4d119c9f85c734026b4c66e468b0e48cfb5c5d01caddc5697ebc0fe71f5e83",
    "frd_sample_stock_META.zip": "b88352b83e0d4c1a9434f6460d7ea728958a2dc7fa611fd74846e6007ba644ab",
    "frd_sample_stock_NVDA.zip": "1ed527aa18c107d48909f5e4ddecead30458a31b369a3a3f8abef2e011ca4023",
    "frd_sample_stock_TSLA.zip": "f4ed8ea82fbb0e20149dd35b94eef807f6989a6754d43db2b70e9356e1d6b77b",
    "AAPL_2026-11-09_quotes.parquet": "3b83642ee152bbe408da169c080df8d808d0c97ba18ee8bb6325b61177d8e54b",
    "AAPL_2026-11-09_1min.parquet": "4c71b06b49a83c964db738632b9e6c96243e3c1df4f07558ab3618a252fe8c4d",
}


def get(folder, name, url):
    f = folder / name
    data = f.read_bytes() if f.exists() else None
    if data is None:
        res = requests.get(url, timeout=(10, 90))
        res.raise_for_status()
        data = res.content
    if hashlib.sha256(data).hexdigest() != DIGEST[name]:
        raise ValueError(
            f"{name} non è il campione dell'audit. Il fornitore potrebbe averlo aggiornato"
        )
    if not f.exists():
        f.write_bytes(data)
    return f


def sample(folder, quotes):
    folder.mkdir(parents=True, exist_ok=True)
    if quotes:
        for name in DIGEST:
            if name.endswith(".parquet"):
                get(folder, name, "https://stockdataarchive.com/samples/" + name)
        return
    sessions = cal.get_calendar("NYSE").schedule("2026-12-11", "2026-12-24")
    for step in (1, 5):
        grid = pd.DatetimeIndex(
            [
                t
                for start, end in zip(sessions.market_open, sessions.market_close)
                for t in pd.date_range(start, end, freq=f"{step}min", inclusive="left")
            ]
        )
        dest = folder / f"{step}m.csv"
        if dest.exists():
            raise FileExistsError(
                f"Cartella con CSV già presenti. Scegli una nuova cartella per la prova. {dest}"
            )
        frames = []
        for symbol in ("AAPL", "AMD", "AMZN", "META", "NVDA", "TSLA"):
            name = f"frd_sample_stock_{symbol}.zip"
            f = get(folder, name, "https://x01.frd-data.com/" + name)
            with ZipFile(f) as z:
                d = pd.read_csv(z.open(f"{symbol}_{step}min_sample.csv"))
            d.index = (
                pd.DatetimeIndex(d.pop("timestamp"))
                .tz_localize("America/New_York")
                .tz_convert("UTC")
            )
            if not d.index.is_unique:
                raise ValueError("Duplicati")
            frames.append(d.loc[grid].rename_axis("timestamp").assign(symbol=symbol))
        pd.concat(frames).reset_index()[
            ["timestamp", "symbol", "open", "high", "low", "close", "volume"]
        ].to_csv(dest, index=False)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--quotes", action="store_true")
    args = cli.parse_args()
    sample(args.out, args.quotes)
