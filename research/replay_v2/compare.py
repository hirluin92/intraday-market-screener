"""Confronto bloccato su un titolo per volta, selezione di una regola e test finale."""

import argparse
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd
import pandas_market_calendars as cal

from .engine import CENT, MINUTE, USD, Bar, Budget, Costs, Plan, Session, replay

RULES = ("cash", "daily", "positive", "negative", "breakout", "retest")
PRICES = ["open", "high", "low", "close"]
SCENARIOS = {"base": Costs(), "stress": Costs(USD, 3)}


def data(path, symbol):
    parts = []
    for chunk in pd.read_csv(
        path, chunksize=200_000, usecols=["timestamp", "symbol", *PRICES, "volume"]
    ):
        part = chunk[chunk.symbol == symbol].drop(columns="symbol")
        if not part.empty:
            parts.append(part)
    if not parts:
        raise ValueError(f"Nessun dato per {symbol}")
    df = pd.concat(parts, ignore_index=True)
    t = df.pop("timestamp")
    if not t.str.contains(r"(?:Z|[+-]00:00)$").all():
        raise ValueError("Richiesta data UTC esplicita, etichetta di apertura")
    df.index = pd.to_datetime(t, utc=True)
    if df.index.has_duplicates or not df.index.equals(df.index.floor("min")):
        raise ValueError("Timestamp duplicati o disallineati")
    if not np.isfinite(df.to_numpy(dtype=float)).all() or not (df > 0).all().all():
        raise ValueError("Prezzo o volume non finito, nullo o negativo")
    if (
        not (df.low <= df[["open", "close"]].min(axis=1)).all()
        or not (df.high >= df[["open", "close"]].max(axis=1)).all()
    ):
        raise ValueError("Prezzi incoerenti")
    return (df[PRICES].sort_index() * USD).round().astype("int64")


def plan(rule, session, window):
    """Solo i valori disponibili alla chiusura del trentesimo minuto."""
    if len(window) != 30:
        raise ValueError("Necessari trenta minuti chiusi")
    op = int(window[0, 0])
    close = int(window[-1, 3])
    if (
        rule == "cash"
        or (rule == "positive" and close <= op)
        or (rule == "negative" and close >= op)
    ):
        return None
    if rule not in RULES:
        raise ValueError("Regola sconosciuta")
    mode = "immediate"
    trigger = None
    ref = ((close + CENT // 2) // CENT) * CENT
    if rule == "breakout":
        mode = "stop_limit"
        trigger = (int(window[:, 1].max()) // CENT + 1) * CENT
        ref = trigger
    if rule == "retest":
        mode = "limit"
        ref = ((int(window[:, 2].min()) + close + CENT) // (2 * CENT)) * CENT
    if ref < 2 * CENT:
        return None
    cap = ref if mode == "limit" else ref + ((ref * 10) // (10000 * CENT)) * CENT
    risk = max(CENT, (ref * 60 + 5000 * CENT) // (10000 * CENT) * CENT)
    t = session.start
    return Plan(
        t + 30 * MINUTE,
        t + 31 * MINUTE,
        t + 60 * MINUTE,
        t + 105 * MINUTE,
        mode,
        cap,
        ref - risk,
        ref + risk,
        ref + 2 * risk,
        trigger,
    )


def split_sessions(df, first, last):
    schedule = cal.get_calendar("NYSE").schedule(first, last)
    if len(schedule) < 10:
        raise ValueError("Servono almeno 10 sedute per dividere i periodi")
    groups = {"development": [], "selection": [], "final": []}
    skipped = {"opening_gap": [], "replay_gap": [], "too_short": []}
    n = len(schedule)
    for i, (day, row) in enumerate(schedule.iterrows()):
        start = row.market_open.to_pydatetime()
        end = row.market_close.to_pydatetime()
        label = str(day.date())
        if end <= start + 105 * MINUTE:
            skipped["too_short"].append(label)
            continue
        lo, hi = df.index.searchsorted([start, start + 106 * MINUTE])
        if hi - lo != 106:
            bucket = (
                "opening_gap"
                if df.index.searchsorted(start + 30 * MINUTE) - lo != 30
                else "replay_gap"
            )
            skipped[bucket].append(label)
            continue
        group = (
            "development"
            if i < 3 * n // 5
            else "selection"
            if i < 4 * n // 5
            else "final"
        )
        groups[group].append((label, Session(start, end), df.iloc[lo:hi].to_numpy()))
    if any(not period for period in groups.values()):
        raise ValueError("Almeno un periodo è interamente mancante")
    return groups, skipped, n


def interval(net):
    # Intervallo esplorativo a blocchi circolari di cinque sedute sui profitti
    # giornalieri netti di una regola fissata. Mantiene i giorni piatti.
    n = len(net)
    rng = np.random.default_rng(42)
    idx = rng.integers(n, size=(5000, (n + 4) // 5, 1))
    arr = ((idx + np.arange(5)) % n).reshape(5000, -1)[:, :n]
    return np.quantile(net[arr].mean(axis=1), [0.025, 0.975]).round(4).tolist()


def trial(days, rules, costs, segment, scenario, writer):
    stats = {
        r: {
            "balance": 3000 * USD,
            "peak": 3000 * USD,
            "dd": 0.0,
            "fees": 0,
            "events": Counter(),
            "flags": Counter(),
            "net": [],
            "closed": 0,
            "wins": 0,
        }
        for r in rules
    }
    for day, session, arr in days:
        bars = {}
        for j in range(31, 106):
            t = session.start + j * MINUTE
            bars[t] = Bar(t, *map(int, arr[j]))
        for rule in rules:
            s = stats[rule]
            p = plan(rule, session, arr[:30])
            pnl = 0
            status = "flat"
            if p is not None:
                result = replay(p, session, bars, Budget(s["balance"]), costs)
                if result.pnl is None or result.shares:
                    raise RuntimeError(f"Esito aperto {day} {rule}")
                pnl = result.pnl
                s["fees"] += result.fees
                s["balance"] = result.cash
                status = result.status
                s["flags"].update(result.warnings)
                if result.fills:
                    s["closed"] += 1
                    s["wins"] += int(pnl > 0)
                    for f in result.fills:
                        writer.writerow(
                            [
                                segment,
                                scenario,
                                rule,
                                f.at.isoformat(),
                                f.event,
                                f.quantity,
                                f.price / USD,
                                f.commission / USD,
                                "|".join(result.warnings),
                            ]
                        )
                for mark in result.marks:
                    s["peak"] = max(s["peak"], mark)
                    s["dd"] = max(s["dd"], 1 - mark / s["peak"])
            s["net"].append(pnl / USD)
            s["events"][status] += 1
    out = {}
    for rule, s in stats.items():
        v = np.array(s["net"])
        out[rule] = {
            "start": days[0][0],
            "end": days[-1][0],
            "sessions": len(days),
            "trades": s["closed"],
            "winning_trades": s["wins"],
            "statuses": dict(s["events"]),
            "warnings": dict(s["flags"]),
            "gross_before_fees_usd": round(v.sum() + s["fees"] / USD, 4),
            "fees_usd": round(s["fees"] / USD, 4),
            "net_usd": round(float(v.sum()), 6),
            "net_day_usd": round(float(v.mean()), 5),
            "max_dd_pct": round(s["dd"] * 100, 4),
            "daily_ci95": interval(v),
        }
    return out


def run(path, symbol, out, *, first=None, last=None):
    df = data(path, symbol)
    first = first or str(df.index.min().date())
    last = last or str(df.index.max().date())
    groups, skipped, n = split_sessions(df, first, last)
    out.mkdir(parents=True, exist_ok=False)
    with path.open("rb") as file:
        sha = hashlib.file_digest(file, "sha256").hexdigest()
    result = {
        "symbol": symbol,
        "csv_sha256": sha,
        "first": first,
        "last": last,
        "sessions": n,
        "excluded": skipped,
        "tested_rules": RULES,
    }
    with (out / "fills.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(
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
        for label in ("development", "selection"):
            result[label] = trial(
                groups[label], RULES, SCENARIOS["base"], label, "base", writer
            )
        selection = result["selection"]
        winner = max(RULES, key=lambda rule: selection[rule]["net_usd"])
        active = max(RULES[1:], key=lambda rule: selection[rule]["net_usd"])
        result.update(winner=winner, active_comparator=active)
        # Sigillare la scelta prima di simulare la coda.
        (out / "selection.json").write_text(
            json.dumps(result, indent=2), encoding="utf-8"
        )
        final = tuple(dict.fromkeys(("cash", "daily", winner, active)))
        result["final"] = {
            name: trial(groups["final"], final, costs, "final", name, writer)
            for name, costs in SCENARIOS.items()
        }
    (out / "summary.json").write_text(
        json.dumps(result, indent=2, allow_nan=False), encoding="utf-8"
    )
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--csv", type=Path, required=True)
    cli.add_argument("--symbol", required=True)
    cli.add_argument("--start", help="Prima seduta inclusa YYYY-MM-DD")
    cli.add_argument("--end", help="Ultima seduta inclusa YYYY-MM-DD")
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    res = run(args.csv, args.symbol, args.out, first=args.start, last=args.end)
    print("Regola scelta", res["winner"])
    print("Confronto attivo", res["active_comparator"])
    print("Risultati e singoli eseguiti simulati in", args.out)
