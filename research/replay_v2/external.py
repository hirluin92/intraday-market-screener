"""Verifica temporale successiva sullo stesso ticker, senza una nuova selezione."""

import argparse
import csv
import hashlib
import json
from pathlib import Path

import pandas as pd

from .compare import RULES, SCENARIOS, data, split_sessions, trial


def verify(path, selection, out):
    saved = json.loads(selection.read_text(encoding="utf-8"))
    symbol = saved["symbol"]
    chosen = saved["winner"]
    active = saved["active_comparator"]
    if chosen not in RULES or active not in RULES[1:]:
        raise ValueError("Regola non riconosciuta")
    df = data(path, symbol)
    if df.index.min().date() <= pd.Timestamp(saved["last"]).date():
        raise ValueError(
            "La verifica richiede date successive a tutto lo storico originario"
        )
    groups, excluded, n = split_sessions(
        df, df.index.min().date(), df.index.max().date()
    )
    days = [d for period in groups.values() for d in period]
    specs = tuple(dict.fromkeys(("cash", "daily", chosen, active)))
    with path.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    result = {
        "symbol": symbol,
        "csv_sha256": digest,
        "previous_csv_sha256": saved["csv_sha256"],
        "previous_end": saved["last"],
        "sessions": n,
        "excluded": excluded,
        "winner": chosen,
        "active_comparator": active,
    }
    out.mkdir(parents=True, exist_ok=False)
    with (out / "fills.csv").open("w", newline="", encoding="utf-8") as file:
        w = csv.writer(file)
        w.writerow(
            [
                "period",
                "costs",
                "rule",
                "bar_open_utc",
                "event",
                "qty",
                "price",
                "fee",
                "flags",
            ]
        )
        result["final"] = {
            name: trial(days, specs, costs, "external", name, w)
            for name, costs in SCENARIOS.items()
        }
    (out / "summary.json").write_text(
        json.dumps(result, indent=2, allow_nan=False), encoding="utf-8"
    )
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--csv", type=Path, required=True)
    cli.add_argument("--selection", type=Path, required=True)
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    res = verify(args.csv, args.selection, args.out)
    print("Regola già selezionata", res["winner"])
    print("Confronto attivo", res["active_comparator"])
    print("Risultati in", args.out)
