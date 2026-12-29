"""Confronto esplorativo per singolo titolo, mai un conto condiviso.

Serve il pacchetto research.replay_v2 disponibile nel PYTHONPATH. Esempio:
python -m research.replay_v2.delay --input clean --out delay

La griglia comprende 106 barre consecutive dall'apertura. Si confrontano
le stesse sedute complete per tutti i titoli. Le esclusioni ex post possono
favorire le sedute tranquille. Il confronto non è un test indipendente delle
regole originali dello screener e non seleziona un vincitore.
"""

import argparse
import csv
import hashlib
import json
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from research.replay_v2.compare import SCENARIOS, data, plan, split_sessions
from research.replay_v2.engine import MINUTE, USD, Bar, Budget, replay

SYMBOLS = ("SPY", "AAPL", "AMD", "AMZN", "NVDA", "TSLA")
VARIANTS = ("baseline", "delayed", "confirmed")
PAIRS = (("baseline", "delayed"), ("delayed", "confirmed"), ("baseline", "confirmed"))


@dataclass(frozen=True, slots=True)
class Leg:
    status: str
    qty: int = 0
    entry: int = 0
    fee: int = 0
    net: int = 0
    flags: tuple = ()


def plans(session, rows):
    """Le colonne 0,1,2,3 corrispondono ad apertura, massimo, minimo, chiusura."""
    original = plan("positive", session, rows[:30])
    if original is None:
        return None, None, None
    # Il segnale base è noto alle 10.00. Solo l'orario d'invio cambia.
    later = replace(original, activate=original.activate + MINUTE)
    # Il minuto 10.00 termina alle 10.01. Si entra alle 10.02 al più presto.
    confirmed = None
    if int(rows[30, 3]) > int(rows[29, 3]):
        confirmed = replace(later, known=original.known + MINUTE)
    return original, later, confirmed


def simulate(session, rows, cash, costs):
    if rows.shape != (106, 4):
        raise ValueError("Griglia 09.30–11.15 incompleta")
    variants = plans(session, rows)
    if variants[0] is None:
        return {key: Leg("absent") for key in VARIANTS}
    bars = {}
    for j in range(31, 106):
        at = session.start + j * MINUTE
        bars[at] = Bar(at, *map(int, rows[j]))
    outcomes = {}
    for key, p in zip(VARIANTS, variants):
        if p is None:
            outcomes[key] = Leg("filtered")
            continue
        result = replay(p, session, bars, Budget(cash[key]), costs)
        if result.pnl is None or result.shares or result.cash != cash[key] + result.pnl:
            raise RuntimeError(f"Contabilità non chiusa sul piano {p}")
        entry = result.fills[0] if result.fills else None
        if entry and (entry.event != "buy" or entry.at != p.activate):
            raise RuntimeError("Ingresso diverso dall'istante ammesso")
        outcomes[key] = Leg(
            result.status,
            entry.quantity if entry else 0,
            entry.price if entry else 0,
            result.fees,
            result.pnl,
            result.warnings,
        )
    return outcomes


def interval(net):
    """Intervallo indicativo per la differenza media giornaliera, in USD.

    Blocchi circolari di cinque sedute con reinserimento, 5.000 repliche.
    Include i giorni senza scambi. Nessuna correzione per i test multipli.
    """
    series = np.array(net, dtype=np.int64)
    n = len(series)
    rng = np.random.default_rng(42)
    reps = []
    for _ in range(50):
        starts = rng.integers(n, size=(100, (n + 4) // 5, 1))
        idx = ((starts + np.arange(5)) % n).reshape(100, -1)[:, :n]
        reps.extend(series[idx].mean(axis=1) / USD)
    return np.quantile(reps, [0.025, 0.975]).round(6).tolist()


def summarize(legs):
    statuses = Counter(x.status for x in legs)
    rejected = Counter(x.status for x in legs if not x.qty and x.status != "absent")
    gross = sum(x.net + x.fee for x in legs)
    fees = sum(x.fee for x in legs)
    trades = sum(x.qty > 0 for x in legs)
    return {
        "signals": len(legs) - statuses["absent"],
        "trades": trades,
        "net_per_trade_usd": round((gross - fees) / (USD * trades), 6)
        if trades
        else None,
        "no_fill_on_signal": sum(rejected.values()),
        "rejected": dict(rejected),
        "wins": sum(x.net > 0 for x in legs),
        "statuses": dict(statuses),
        "warnings": dict(Counter(flag for x in legs for flag in x.flags)),
        "gross_after_slippage_usd": gross / USD,
        "fees_usd": fees / USD,
        "net_usd": (gross - fees) / USD,
    }


def paired(before, after):
    """Separa gli effetti senza stimare un prezzo per gli ordini non eseguiti."""
    if len(before) != len(after):
        raise ValueError("Orizzonti non appaiati")
    common, lost, gained, deltas = [], [], [], []
    for a, b in zip(before, after):
        deltas.append(b.net - a.net)
        if a.qty and b.qty:
            common.append((a, b))
        elif a.qty:
            lost.append((a, b))
        elif b.qty:
            gained.append((a, b))
    same = sum(b.net - a.net for a, b in common)
    missed = sum(a.net for a, _ in lost)
    added = sum(b.net for _, b in gained)
    price_cost = sum((b.entry - a.entry) * min(a.qty, b.qty) for a, b in common)
    entry_shares = sum(min(a.qty, b.qty) for a, b in common)
    if sum(deltas) != same - missed + added:
        raise RuntimeError("Differenze non riconciliate")
    return {
        "common_trades": len(common),
        "common_qty_changed": sum(a.qty != b.qty for a, b in common),
        "common_entry_shares": entry_shares,
        "common_entry_cost_usd": price_cost / USD,
        "entry_cost_per_common_share_usd": round(price_cost / (USD * entry_shares), 6)
        if entry_shares
        else None,
        "common_before_usd": sum(a.net for a, _ in common) / USD,
        "common_after_usd": sum(b.net for _, b in common) / USD,
        "common_delta_usd": same / USD,
        "lost_trades": len(lost),
        "lost_by_status": dict(Counter(b.status for _, b in lost)),
        "wins_forgone": sum(a.net > 0 for a, _ in lost),
        "losses_avoided": sum(a.net < 0 for a, _ in lost),
        "lost_impact_usd": -missed / USD,
        "added_trades": len(gained),
        "added_from_status": dict(Counter(a.status for a, _ in gained)),
        "added_impact_usd": added / USD,
        "net_delta_usd": sum(deltas) / USD,
        "delta_per_session_usd": round(sum(deltas) / (len(deltas) * USD), 6),
        "paired_ci95_per_session_usd": interval(deltas),
    }


def prepare(files, start, end):
    sessions, gaps, fingerprints = {}, {}, {}
    for symbol, path in files.items():
        with path.open("rb") as f:
            fingerprints[symbol] = hashlib.file_digest(f, "sha256").hexdigest()
        groups, gaps[symbol], count = split_sessions(data(path, symbol), start, end)
        sessions[symbol] = {
            day: (session, rows.copy())
            for segment in groups.values()
            for day, session, rows in segment
        }
        del groups
    dates = sorted(set.intersection(*(set(s) for s in sessions.values())))
    if not dates:
        raise ValueError("Nessuna seduta operativa comune")
    excluded = sorted(
        {d for missing in gaps.values() for values in missing.values() for d in values}
    )
    if count != len(dates) + len(excluded):
        raise RuntimeError("Sedute mancanti non riconciliate")
    return (
        dates,
        sessions,
        {
            "start": start,
            "end": end,
            "scheduled": count,
            "common_sessions": len(dates),
            "excluded_for_all": excluded,
            "gaps_per_symbol": gaps,
            "csv_sha256": fingerprints,
            "first_used": dates[0],
            "last_used": dates[-1],
        },
    )


def run(files, out, start, end):
    dates, sessions, report = prepare(files, start, end)
    out.mkdir(exist_ok=False, parents=True)
    daily, totals, contrasts, years = [], [], [], []
    report["protocol"] = {
        "scope": "Confronto esplorativo indipendente per titolo. Regole di prova diverse dallo screener originario.",
        "eligibility": "Intersezione delle sedute complete 09.30–11.15 incluse, fuso New York. Selezione ex post, nessun minuto interpolato.",
        "baseline": "Chiusura 09.59 maggiore dell'apertura 09.30. Ingresso immediato tentato alle 10.01.",
        "delayed": "Stesso segnale. Ingresso tentato alle 10.02 senza ricalcolare i livelli.",
        "confirmed": "Come delayed, richiede anche chiusura 10.00 maggiore della chiusura 09.59. Conferma nota alle 10.01.",
        "budget": "3.000 USD per variante, scenario e titolo, senza azzeramento annuale. Massimo 1.000 USD per posizione e 15 USD di rischio pianificato. Azioni intere.",
        "timing": "Un solo tentativo d'ingresso. Scadenza 10.30, uscita entro l'apertura 11.15. Stesse uscite e tetto per tutte le varianti.",
        "delta": "Secondo metodo meno primo, al netto dei costi. Per le giornate senza eseguiti il profitto è zero. Impatto degli eseguiti persi uguale al loro netto cambiato di segno.",
        "entry_cost": "Confronto a quantità comune. Prezzo pagato dal secondo metodo meno il primo per le azioni acquistate in entrambi i casi. Valore positivo se il secondo metodo paga di più. È già compreso nel netto.",
        "ci95": "Differenze giornaliere appaiate. Percentili 2,5 e 97,5 su 5.000 repliche a blocchi circolari di cinque sedute, senza correzione per confronti multipli.",
        "costs": {
            k: {"fee_per_fill_usd": v.fee / USD, "adverse_bps_per_side": v.adverse_bps}
            for k, v in SCENARIOS.items()
        },
    }
    report["results"] = {}
    for symbol, grid in sessions.items():
        report["results"][symbol] = {}
        for scenario, costs in SCENARIOS.items():
            ident = {"symbol": symbol, "scenario": scenario}
            cash = {k: Budget().cash for k in VARIANTS}
            legs = {k: [] for k in VARIANTS}
            for day in dates:
                session, rows = grid[day]
                res = simulate(session, rows, cash, costs)
                line = {**ident, "date": day}
                for key, leg in res.items():
                    cash[key] += leg.net
                    legs[key].append(leg)
                    line.update(
                        {
                            key + "_status": leg.status,
                            key + "_qty": leg.qty,
                            key + "_entry": leg.entry / USD if leg.qty else "",
                            key + "_fee": leg.fee / USD,
                            key + "_net": leg.net / USD,
                        }
                    )
                daily.append(line)
            summary = {k: summarize(v) for k, v in legs.items()}
            for key, val in summary.items():
                if round(val["net_usd"] * USD) != cash[key] - Budget().cash:
                    raise RuntimeError("Saldo errato")
                totals.append(
                    {
                        **ident,
                        "variant": key,
                        "sessions": len(dates),
                        **{k: v for k, v in val.items() if not isinstance(v, dict)},
                        **{
                            k: val["rejected"].get(k, 0)
                            for k in ("filtered", "budget", "over_cap", "invalidated")
                        },
                    }
                )
                for year in sorted({d[:4] for d in dates}):
                    subset = [
                        x for x, day in zip(legs[key], dates) if day.startswith(year)
                    ]
                    years.append(
                        {
                            **ident,
                            "variant": key,
                            "year": year,
                            "sessions": len(subset),
                            "trades": sum(x.qty > 0 for x in subset),
                            "net_usd": sum(x.net for x in subset) / USD,
                        }
                    )
            diffs = {}
            for a, b in PAIRS:
                diff = paired(legs[a], legs[b])
                diffs[f"{b}_minus_{a}"] = diff
                low, high = diff["paired_ci95_per_session_usd"]
                contrasts.append(
                    {
                        **ident,
                        "before": a,
                        "after": b,
                        **{
                            k: v
                            for k, v in diff.items()
                            if not isinstance(v, (dict, list))
                        },
                        "ci95_low_usd_day": low,
                        "ci95_high_usd_day": high,
                    }
                )
            report["results"][symbol][scenario] = {
                "variants": summary,
                "differences": diffs,
            }
    for name, values in (
        ("daily", daily),
        ("variants", totals),
        ("differences", contrasts),
        ("annual", years),
    ):
        with (out / f"{name}.csv").open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=values[0].keys())
            writer.writeheader()
            writer.writerows(values)
    (out / "summary.json").write_text(
        json.dumps(report, indent=2, allow_nan=False, ensure_ascii=False),
        encoding="utf-8",
    )
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--input", type=Path, required=True)
    cli.add_argument("--symbols", nargs="+", choices=SYMBOLS, default=SYMBOLS)
    cli.add_argument("--start", default="2020-01-01")
    cli.add_argument("--end", default="2026-11-30")
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    if len(set(args.symbols)) != len(args.symbols):
        cli.error("Titoli duplicati")
    files = {s: args.input / (s + ".csv") for s in args.symbols}
    if any(not f.is_file() for f in files.values()):
        cli.error(
            "Manca almeno un file tra " + ", ".join(str(f) for f in files.values())
        )
    report = run(files, args.out, args.start, args.end)
    print("Sedute comuni", report["common_sessions"], "su", report["scheduled"])
    for symbol, result in report["results"].items():
        print(
            symbol,
            {k: round(v["net_usd"], 2) for k, v in result["base"]["variants"].items()},
        )
