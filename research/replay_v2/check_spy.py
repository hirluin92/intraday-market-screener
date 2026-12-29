"""Confronto fra lo storico SPY a 1 minuto e un secondo CSV nel formato replay_v2.

Esempio dalla radice del progetto con Python 3.11 e dipendenze di replay_v2:
    python -m research.replay_v2.check_spy --archive SPY2426.csv --sip clean/SPY.csv \
        --daily spy_daily.csv --out compare_spy
I CSV giornaliero e dopo la chiusura sono facoltativi per diagnosi a posteriori.
L’orario indica l’inizio di ogni minuto in UTC.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pandas_market_calendars as cal

from research.replay_v2 import compare as cmp
from research.replay_v2.engine import CENT, USD

BEGIN, END = "2024-03-11", "2026-03-13"
PROJECT = Path(cmp.__file__).resolve().parents[2]
LABELS = ["archive", "sip"]
PRICES = cmp.PRICES


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def read(path, expected):
    columns = ["timestamp", "symbol", *PRICES, "volume"]
    df = pd.read_csv(path, usecols=columns)
    df = df[df.symbol == "SPY"].drop(columns="symbol")
    raw = df.pop("timestamp")
    if not raw.str.contains(r"(?:Z|[+-]00:00)$").all():
        raise ValueError(f"{path}: indicare UTC")
    df.index = pd.to_datetime(raw, utc=True)
    df = df.sort_index().loc[BEGIN:END]
    if df.empty or df.index.has_duplicates or not df.index.isin(expected).all():
        raise ValueError(f"{path}: serie vuota, duplicati o minuti fuori seduta")
    if not np.isfinite(df.to_numpy()).all() or not (df > 0).all().all():
        raise ValueError(f"{path}: valori non positivi o mancanti")
    if (
        (df.low > df[["open", "close"]].min(axis=1))
        | (df.high < df[["open", "close"]].max(axis=1))
    ).any():
        raise ValueError(f"{path}: OHLC incoerenti")
    # Stessa rappresentazione intera di compare.data per evitare falsi scarti
    # su prezzi distanti esattamente un centesimo.
    return (df[PRICES] * USD).round().astype("int64"), df.volume.astype(float)


def stats(delta, v):
    maxdiff = delta.max(axis=1)
    pct = 100 * (v.sip / v.archive - 1)
    return {
        "common_minutes": len(v),
        "price_fields": int(delta.size),
        "price_fields_equal": int((delta == 0).sum().sum()),
        "price_fields_ge_cent": int((delta >= CENT).sum().sum()),
        "price_fields_gt_cent": int((delta > CENT).sum().sum()),
        "minutes_identical_ohlc": int((maxdiff == 0).sum()),
        "minutes_any_ge_cent": int((maxdiff >= CENT).sum()),
        "minutes_any_gt_cent": int((maxdiff > CENT).sum()),
        "minutes_any_ge_10c": int((maxdiff >= 10 * CENT).sum()),
        "minutes_close_ge_cent": int((delta.close >= CENT).sum()),
        "minutes_close_gt_cent": int((delta.close > CENT).sum()),
        "largest_difference_usd": float(maxdiff.max() / USD),
        "largest_difference_time": maxdiff.idxmax().isoformat(),
        "larger_volume_sip": int((pct > 0).sum()),
        "equal_volume": int((pct == 0).sum()),
        "smaller_volume_sip": int((pct < 0).sum()),
        "volume_pct_p05": float(pct.quantile(0.05)),
        "volume_pct_median": float(pct.median()),
        "volume_pct_p95": float(pct.quantile(0.95)),
        "total_volume_diff_pct": float(100 * (v.sip.sum() / v.archive.sum() - 1)),
    }


def volume_tests(volume, minutes):
    # Le aperture regolari sono multipli esatti di 15 e 5 minuti in UTC.
    # I buchi restano NaN sulla griglia. Mai saltarli, riempirli o anticiparli.
    sums = volume.groupby(volume.index.floor(f"{minutes}min")).sum(min_count=minutes)
    prev = (sums / sums.shift(1)).round(12)
    avg20 = (sums / sums.rolling(20, min_periods=20).mean()).round(8)
    complete_prev = prev.notna().all(axis=1)
    complete_avg = avg20.notna().all(axis=1)
    tests = [
        ("impulsive_bonus_prev_gt_1.22", prev > 1.22, complete_prev),
        ("rmc_ma20_ge_1.30", avg20 >= 1.30, complete_avg),
        (
            "nr7_prev_or_ma20_ge_1.20",
            (prev >= 1.20) | (avg20 >= 1.20),
            complete_avg & complete_prev,
        ),
    ]
    rows = []
    samples = []
    for label, flags, valid in tests:
        f = flags[valid]
        diff = f[f.archive != f.sip]
        rows.append(
            {
                "minutes": minutes,
                "test": label,
                "tested": len(f),
                "excluded": len(sums) - len(f),
                "pass_archive": int(f.archive.sum()),
                "pass_sip": int(f.sip.sum()),
                "archive_only": int(diff.archive.sum()),
                "sip_only": int(diff.sip.sum()),
                "changed": len(diff),
                "changed_pct": (100 * len(diff) / len(f)) if len(f) else None,
                "changed_sessions": len(diff.index.normalize().unique()),
            }
        )
        for t, row in diff.head(3).iterrows():
            samples.append(
                {
                    "minutes": minutes,
                    "test": label,
                    "start_utc": t.isoformat(),
                    **{f"pass_{k}": bool(row[k]) for k in LABELS},
                    **{f"vol_{k}": sums.loc[t, k] for k in LABELS},
                    **{f"vs_prev_{k}": prev.loc[t, k] for k in LABELS},
                    **{f"vs_ma20_{k}": avg20.loc[t, k] for k in LABELS},
                }
            )
    return rows, samples


def strategy(prices, out):
    # Sessioni identiche fra sorgenti, stessi parametri fissati nel protocollo.
    active = "positive"
    both = prices["archive"].index.intersection(prices["sip"].index)
    decisions = {}
    purchases = {}
    stats = {}
    sessions = {}
    for key in LABELS:
        groups, excluded, count = cmp.split_sessions(prices[key].loc[both], BEGIN, END)
        days = [d for split in groups.values() for d in split]
        sessions[key] = [d[0] for d in days]
        decisions[key] = {
            day
            for day, session, arr in days
            if cmp.plan(active, session, arr[:30]) is not None
        }
        buffer = io.StringIO()
        stats[key] = cmp.trial(
            days, [active], cmp.SCENARIOS["base"], "common", "base", csv.writer(buffer)
        )[active]
        purchases[key] = {
            ts[:10]: (ts, int(qty), float(px))
            for _, _, _, ts, event, qty, px, *_ in csv.reader(
                io.StringIO(buffer.getvalue())
            )
            if event == "buy"
        }
    if sessions["archive"] != sessions["sip"]:
        raise RuntimeError("Sedute disallineate")
    a, b = purchases.values()
    ca, cb = decisions.values()
    changed = sorted(
        (ca ^ cb) | {d for d in a.keys() | b.keys() if a.get(d) != b.get(d)}
    )
    with (out / "positive_entry_changes.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            [
                "date",
                "signal_archive",
                "signal_sip",
                "buy_archive_utc",
                "qty_archive",
                "px_archive",
                "buy_sip_utc",
                "qty_sip",
                "px_sip",
            ]
        )
        for d in changed:
            writer.writerow(
                [d, d in ca, d in cb, *a.get(d, ("", "", "")), *b.get(d, ("", "", ""))]
            )
    return {
        "rule": active,
        "costs": "base",
        "scheduled": count,
        "sessions": len(days),
        "excluded": excluded,
        "signals_archive": len(ca),
        "signals_sip": len(cb),
        "signals_changed": len(ca ^ cb),
        "entries_archive_only": len(a.keys() - b.keys()),
        "entries_sip_only": len(b.keys() - a.keys()),
        "same_day_changed_fill": sum(a[d] != b[d] for d in a.keys() & b.keys()),
        "same_day_changed_fill_price": sum(
            a[d][2] != b[d][2] for d in a.keys() & b.keys()
        ),
        "net_difference_usd": round(
            stats["sip"]["net_usd"] - stats["archive"]["net_usd"], 6
        ),
        **stats,
    }


def main(args):
    schedule = cal.get_calendar("NYSE").schedule(BEGIN, END)
    grid = cal.date_range(schedule, frequency="1min", closed="left", force_close=False)
    prices, volume = {}, pd.DataFrame(index=grid)
    inputs = {"sip": args.sip, "archive": args.archive}
    for key, path in inputs.items():
        prices[key], volume[key] = read(path, grid)
    present = volume.notna()
    present["common"] = present.all(axis=1)
    complete = present.groupby(present.index.normalize()).all()
    shared = volume.dropna()
    if shared.empty:
        raise ValueError("Nessun minuto in comune")
    diff = (prices["sip"].loc[shared.index] - prices["archive"].loc[shared.index]).abs()
    out = args.out
    out.mkdir(parents=True, exist_ok=False)
    summary = {
        "interval": [BEGIN, END],
        "expected_minutes": len(grid),
        "expected_sessions": len(schedule),
        "coverage": {
            k: {
                "present": int(present[k].sum()),
                "missing": int((~present[k]).sum()),
                "full_days": int(complete[k].sum()),
            }
            for k in present
        },
        "overlap": stats(diff, shared),
        "limits": [
            "I prezzi sono confrontati in milionesimi di dollaro, senza alcuna rettifica aggiunta.",
            "Lo scarto volume è (Alpaca SIP / archivio - 1) x 100. Le unità dell'archivio non sono certificate.",
            "Solo minuti comuni in seduta regolare. Per i filtri di volume servono blocchi completi e sequenziali.",
            "Come nelle serie del backend la media include la barra corrente e può attraversare la notte. Solo sedute regolari.",
            "Ogni confronto valuta una singola condizione sui volumi. Cambiare condizione non implica eseguire un ordine.",
            "Il test positive usa i prezzi. Confronto retrospettivo sugli stessi giorni con finestra 09:30–11:15 ET completa.",
            "Il valore dell'ultimo minuto e il dato giornaliero possono differire. Nessuna sostituzione nel test.",
        ],
    }
    for label, grouper in (
        ("year", shared.index.year),
        ("month", shared.index.strftime("%Y-%m")),
    ):
        periods = [
            {label: y, **stats(diff.loc[grp.index], grp)}
            for y, grp in shared.groupby(grouper)
        ]
        pd.DataFrame(periods).to_csv(
            out / f"{label}s.csv", index=False, float_format="%.6f"
        )
    # Confronto facoltativo di due periodi. Non modifica segnali o prezzi.
    if args.volume_break:
        eq = shared.sip == shared.archive
        boundary = pd.Timestamp(args.volume_break, tz="UTC")
        summary["observed_volume_break"] = {
            "first_date_second_part": str(boundary.date()),
            "through_previous_day": int((eq.index < boundary).sum()),
            "equal_through_previous_day": int(eq[eq.index < boundary].sum()),
            "from_boundary": int((eq.index >= boundary).sum()),
            "equal_from_boundary": int(eq[eq.index >= boundary].sum()),
            "note": "Confronto descrittivo su una data scelta manualmente.",
        }
    summary["price_gap_at_least_one_cent_by_field"] = {
        name: int((diff[name] >= CENT).sum()) for name in PRICES
    }
    extremes = diff.max(axis=1).nlargest(20)
    details = pd.concat(
        {k: df.loc[extremes.index] / USD for k, df in prices.items()}, axis=1
    )
    details.columns = ["_".join(c) for c in details.columns]
    details["max_abs_usd"] = extremes / USD
    details.to_csv(out / "largest_ohlc_gaps.csv", index_label="minute_start_utc")
    metrics = []
    examples = []
    for interval in (5, 15):
        rows, points = volume_tests(volume, interval)
        metrics.extend(rows)
        examples.extend(points)
    summary["volume_conditions"] = metrics
    pd.DataFrame(metrics).to_csv(
        out / "volume_conditions.csv", index=False, float_format="%.6f"
    )
    pd.DataFrame(
        examples,
        columns=[
            "minutes",
            "test",
            "start_utc",
            "pass_archive",
            "pass_sip",
            "vol_archive",
            "vol_sip",
            "vs_prev_archive",
            "vs_prev_sip",
            "vs_ma20_archive",
            "vs_ma20_sip",
        ],
    ).to_csv(out / "examples.csv", index=False, float_format="%.9f")
    closing = pd.DataFrame(index=schedule.index.strftime("%Y-%m-%d"))
    closing["last_minute_utc"] = (
        schedule.market_close - pd.Timedelta(minutes=1)
    ).to_list()
    for k in LABELS:
        closing[f"{k}_last"] = (
            prices[k].close.reindex(closing.last_minute_utc).to_numpy() / USD
        )
    if args.reference and args.reference.is_file():
        closing["daily_repository"] = pd.read_csv(args.reference, index_col="day").close
        inputs["reference"] = args.reference
    if args.daily and args.daily.is_file():
        daily = pd.read_csv(args.daily)
        # Barre giornaliere USA etichettate a mezzanotte ET (04:00 ou 05:00 UTC).
        daily.index = pd.to_datetime(daily["timestamp"], utc=True).dt.strftime(
            "%Y-%m-%d"
        )
        closing["daily_sip"] = daily.close
        inputs["daily"] = args.daily
    if args.post and args.post.is_file():
        day = "2025-04-09"
        post = pd.read_csv(args.post)
        post.index = pd.to_datetime(post.pop("timestamp"), utc=True)
        first = schedule.loc[day, "market_close"]
        if not post.index.equals(pd.date_range(first, periods=5, freq="min")):
            raise ValueError("Attesi cinque minuti dalle 16.00 ET del 9 aprile 2025")
        daily = closing.loc[day].get("daily_sip")
        summary["post_close_2025_04_09"] = {
            "first_bar_utc": first.isoformat(),
            "first_bar": {k: float(post.loc[first, k]) for k in [*PRICES, "volume"]},
            "daily_close_within_post_bar_range_utc": [
                t.isoformat()
                for t in post.index[(post.low <= daily) & (post.high >= daily)]
            ]
            if daily is not None and pd.notna(daily)
            else [],
            "note": "La presenza nel range non prova il prezzo d'asta né l'eseguibilità. Tutte le barre dalle 16.00 ET sono escluse dal test.",
        }
        inputs["post"] = args.post
    summary["sha256"] = {k: sha(f) for k, f in inputs.items()}
    for key in ("daily_repository", "daily_sip"):
        if key in closing:
            gap = (closing.sip_last - closing[key]).dropna().abs()
            if len(gap):
                summary[f"sip_last_vs_{key}"] = {
                    "sessions": len(gap),
                    "median_abs_usd": float(gap.median()),
                    "max_abs_usd": float(gap.max()),
                    "max_day": gap.idxmax(),
                }
    closing.to_csv(out / "closes.csv", index_label="session")
    spots = []
    for day in ("2024-07-03", "2025-04-09", "2025-06-03", "2026-03-06"):
        t = schedule.loc[day]
        section = shared.loc[t.market_open : t.market_close - pd.Timedelta(minutes=1)]
        row = {
            "date": day,
            "common_minutes": len(section),
            **{
                k: float(v) if not pd.isna(v) else None
                for k, v in closing.loc[day].drop("last_minute_utc").items()
            },
        }
        for k in LABELS:
            row[f"{k}_volume_common"] = float(section[k].sum())
            for j in (1, 2):
                v = volume[k].get(t.market_close - pd.Timedelta(minutes=j))
                row[f"{k}_volume_close_minus_{j}"] = (
                    float(v) if not pd.isna(v) else None
                )
        spots.append(row)
    summary["spot"] = spots
    summary["positive_common"] = strategy(prices, out)
    (out / "summary.json").write_text(
        json.dumps(summary, indent=2, allow_nan=False, ensure_ascii=False) + "\n"
    )
    print(json.dumps(summary, indent=2, allow_nan=False, ensure_ascii=False))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--volume-break", help="Data opzionale per il confronto sui volumi (YYYY-MM-DD)"
    )
    cli.add_argument("--archive", type=Path, required=True)
    cli.add_argument("--sip", type=Path, required=True)
    cli.add_argument("--daily", type=Path, default=None)
    cli.add_argument("--post", type=Path, default=None)
    cli.add_argument(
        "--reference", type=Path, default=PROJECT / "research/datasets/spy_1d.csv"
    )
    cli.add_argument("--out", type=Path, required=True)
    main(cli.parse_args())
