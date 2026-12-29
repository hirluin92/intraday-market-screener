"""Confronto indipendente su un titolo per volta, senza scaricare dati né inviare ordini.

Eseguire con Python 3.11+ e radice del progetto nel PYTHONPATH. Esempio:
python -m research.replay_v2.panel --input clean --output tests6

Ogni CSV deve chiamarsi come il ticker, ad esempio SPY.csv. Il formato atteso è
quello di research.replay_v2.compare.data. Le colonne ulteriori vengono ignorate.
La riproduzione integrale richiede il calendario e le versioni nel protocollo.
"""

import argparse
import csv
import hashlib
import json
import platform
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from research.replay_v2 import compare as c
from research.replay_v2 import engine as e

FIRST = "2020-01-01"
LAST = "2026-11-30"
FOLLOW_UP = "2026-03-16"
SYMBOLS = ("SPY", "AAPL", "AMD", "AMZN", "NVDA", "TSLA")
SCENARIOS = {**c.SCENARIOS, "zero": e.Costs(0, 0)}
HEADER = [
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


def save_json(path, obj):
    path.write_text(
        json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def save_csv(path, rows):
    if not rows:
        raise ValueError(f"Tabella vuota {path.name}")
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def protocol(first, last, follow):
    sched = c.cal.get_calendar("NYSE").schedule(first, last)
    n = len(sched)
    if n < 10:
        raise ValueError("Periodo troppo breve")
    limits = (0, 3 * n // 5, 4 * n // 5, n)
    periods = {}
    for label, a, b in zip(("development", "selection", "final"), limits, limits[1:]):
        periods[label] = {
            "start": str(sched.index[a].date()),
            "end": str(sched.index[b - 1].date()),
            "scheduled": b - a,
        }
    if follow is not None:
        if not (
            date.fromisoformat("2026-03-13")
            < date.fromisoformat(follow)
            <= date.fromisoformat(last)
            and follow >= first
        ):
            raise ValueError(
                "La prova separata su SPY deve essere successiva al 13 marzo 2026"
            )
        periods["external"] = {
            "start": follow,
            "end": last,
            "scheduled": len(sched.loc[follow:]),
        }
    return {
        "first": first,
        "last": last,
        "periods": periods,
        "rules": list(c.RULES),
        "external_rules": ["cash", "daily", "positive"] if follow else [],
        "selector": "max net_usd in selection/base, ties in listed order",
        "active_comparator": "same selector without cash",
        "scenarios": {
            k: {"fee_usd_per_fill": v.fee / e.USD, "adverse_bps": v.adverse_bps}
            for k, v in SCENARIOS.items()
        },
        "independent_balance_per_rule_period_scenario_symbol_usd": e.Budget().cash
        / e.USD,
        "max_position_usd": e.Budget().notional / e.USD,
        "risk_usd": e.Budget().risk / e.USD,
        "python": platform.python_version(),
        "numpy": c.np.__version__,
        "pandas": c.pd.__version__,
        "pandas_market_calendars": c.cal.__version__,
        "code_sha256": {
            Path(p).name: sha(Path(p)) for p in (c.__file__, e.__file__, __file__)
        },
    }


def reference_fill(record, session, arr):
    """Scomporre il costo sulle stesse operazioni. Non cambia né soglie né quantità."""
    bps = SCENARIOS[record["costs"]].adverse_bps
    event = record["event"]
    at = datetime.fromisoformat(record["bar_open_utc"])
    minute = (at - session.start) // e.MINUTE
    plan = c.plan(record["rule"], session, arr[:30])
    if (
        not plan
        or not plan.activate <= at <= plan.flatten
        or (event == "buy" and at >= plan.expire)
    ):
        raise ValueError(f"Eseguito fuori piano {at}")
    op = int(arr[minute, 0])
    if event == "buy":
        if "assumed_trigger_fill" in record["flags"].split("|"):
            ref = plan.trigger
        elif e.upward(op, bps) <= plan.limit:
            ref = op
        else:
            if plan.mode == "immediate":
                raise ValueError("Acquisto immediato sopra il tetto")
            return plan.limit, plan.limit
        return ref, e.upward(ref, bps)
    if event in ("tp1", "tp2"):
        limit = getattr(plan, event)
        return limit, limit
    if event in ("stop", "gap_stop", "timeout"):
        ref = plan.stop if event == "stop" else op
        return ref, e.downward(ref, bps)
    raise ValueError(f"Esito inatteso {event}")


def verify_ledger(rows, output, groups):
    """Controllo indipendente degli eseguiti in milionesimi, incluse quantità e commissioni."""
    schedule = {
        day: (session, arr) for group in groups.values() for day, session, arr in group
    }
    raw, penalty, order_count = (defaultdict(int) for _ in range(3))
    cashflow, fees, buys, open_qty = (defaultdict(int) for _ in range(4))
    with (output / "fills.csv").open(encoding="utf-8", newline="") as fp:
        for r in csv.DictReader(fp):
            key = r["period"], r["costs"], r["rule"]
            daykey = key + (r["bar_open_utc"][:10],)
            commission = e.money(r["fee"])
            quantity = int(r["qty"])
            if commission != SCENARIOS[r["costs"]].fee or quantity < 1:
                raise ValueError("Costo o quantità non coerente")
            if r["event"] == "buy":
                if open_qty[daykey]:
                    raise ValueError("Sovrapposizione sul titolo")
                buys[key] += 1
            else:
                quantity = -quantity
            open_qty[daykey] += quantity
            if open_qty[daykey] < 0:
                raise ValueError("Vendita eccedente")
            ref, price = reference_fill(r, *schedule[daykey[-1]])
            if price != e.money(r["price"]):
                raise ValueError("Prezzo non riconciliato")
            order_count[key] += 1
            raw[key] -= quantity * ref
            penalty[key] += quantity * (price - ref)
            cashflow[daykey] -= quantity * price + commission
            fees[key] += commission
    if any(open_qty.values()):
        raise ValueError("Posizione ancora aperta")
    pnl = defaultdict(list)
    for k, v in cashflow.items():
        pnl[k[:3]].append(v)
    for row in rows:
        key = row["period"], row["costs"], row["rule"]
        checks = [
            buys[key] == row["trades"],
            len(pnl[key]) == buys[key],
            sum(x > 0 for x in pnl[key]) == row["winning_trades"],
            sum(pnl[key]) == e.money(row["net_usd"]),
            fees[key] == e.money(row["fees_usd"]),
            raw[key] - penalty[key] - fees[key] == sum(pnl[key]),
            penalty[key] >= 0,
        ]
        row.update(
            orders=order_count[key],
            same_fills_gross_usd=raw[key] / e.USD,
            price_penalty_usd=penalty[key] / e.USD,
        )
        if not all(checks):
            raise ValueError(f"Eseguiti incoerenti {key}")


def flatten(result, periods, external=False):
    items = []
    selected = result.get("winner")
    active = result["active_comparator"]

    def add(phase, scenario, records):
        for name, r in records.items():
            n = r["trades"]
            items.append(
                {
                    "symbol": result["symbol"],
                    "period": phase,
                    "costs": scenario,
                    "rule": name,
                    "selected": int(name == selected),
                    "active": int(name == active),
                    "first_included": r["start"],
                    "last_included": r["end"],
                    "sessions": r["sessions"],
                    "excluded": periods[phase]["scheduled"] - r["sessions"],
                    "trades": n,
                    "winning_trades": r["winning_trades"],
                    "win_pct": round(r["winning_trades"] * 100 / n, 4) if n else None,
                    "before_fees_usd": round(r["net_usd"] + r["fees_usd"], 6),
                    "fees_usd": r["fees_usd"],
                    "net_usd": r["net_usd"],
                    "net_vs_cash_usd": r["net_usd"],
                    "beats_cash": int(r["net_usd"] > 0),
                    "net_per_trade_usd": round(r["net_usd"] / n, 6) if n else None,
                    "net_day_usd": r["net_day_usd"],
                    "low95_day_usd": r["daily_ci95"][0],
                    "high95_day_usd": r["daily_ci95"][1],
                    "max_dd_pct": r["max_dd_pct"],
                    "blocked_budget": r["statuses"].get("budget", 0),
                    "ambiguous_stop_target": r["warnings"].get("stop_and_target", 0),
                    "ambiguous_breakout_stop": r["warnings"].get(
                        "uncertain_stop_order", 0
                    ),
                    "assumed_breakouts": r["warnings"].get("assumed_trigger_fill", 0),
                }
            )

    if not external:
        for phase in ("development", "selection"):
            add(phase, "base", result[phase])
    for costs, values in result["final"].items():
        add("external" if external else "final", costs, values)
    return items


def evaluate(df, source_sha, ticker, output, proto, external=False):
    first = proto["periods"]["external"]["start"] if external else proto["first"]
    last = proto["last"]
    groups, excluded, count = c.split_sessions(df, first, last)
    output.mkdir(parents=True, exist_ok=False)
    result = {
        "symbol": ticker,
        "csv_sha256": source_sha,
        "first": first,
        "last": last,
        "sessions": count,
        "excluded": excluded,
        "tested_rules": proto["external_rules"] if external else proto["rules"],
    }
    with (output / "fills.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(HEADER)
        if external:
            holdout = [d for days in groups.values() for d in days]
            if ticker != "SPY" or holdout[0][0] < FOLLOW_UP:
                raise ValueError(
                    "Periodo o simbolo non ammesso per la prova successiva"
                )
            result.update(active_comparator="positive")
            tested = tuple(result["tested_rules"])
            phase = "external"
        else:
            for phase in ("development", "selection"):
                result[phase] = c.trial(
                    groups[phase], c.RULES, SCENARIOS["base"], phase, "base", writer
                )

            def score(name):
                return result["selection"][name]["net_usd"]

            winner = max(c.RULES, key=score)
            active = max(c.RULES[1:], key=score)
            result.update(winner=winner, active_comparator=active)
            tested = tuple(dict.fromkeys(("cash", "daily", winner, active)))
            holdout, phase = groups["final"], "final"
        # Bloccare i nomi prima di osservare il periodo di prova.
        save_json(output / ("fixed.json" if external else "selection.json"), result)
        result["final"] = {
            name: c.trial(holdout, tested, costs, phase, name, writer)
            for name, costs in SCENARIOS.items()
        }
    tab = flatten(result, proto["periods"], external)
    verify_ledger(tab, output, groups)
    save_json(output / "summary.json", result)
    return tab


def compact(tab, external=False):
    final = "external" if external else "final"
    summary = []
    for ticker in dict.fromkeys(r["symbol"] for r in tab):
        rows = [r for r in tab if r["symbol"] == ticker]
        active = next(r["rule"] for r in rows if r["active"])
        winner = next((r["rule"] for r in rows if r["selected"]), None)

        def row(costs, rule=active, phase=final, lookup=rows):
            return next(
                r
                for r in lookup
                if r["costs"] == costs and r["period"] == phase and r["rule"] == rule
            )

        b, z, s = row("base"), row("zero"), row("stress")
        summary.append(
            {
                "symbol": ticker,
                "selected": winner,
                "active": active,
                "sessions": b["sessions"],
                "excluded": b["excluded"],
                "dev_active_net": None
                if external
                else row("base", active, "development")["net_usd"],
                "selection_active_net": None
                if external
                else row("base", active, "selection")["net_usd"],
                "zero_net": z["net_usd"],
                "zero_trades": z["trades"],
                "trades": b["trades"],
                "win_pct": b["win_pct"],
                "orders": b["orders"],
                "same_fills_gross": b["same_fills_gross_usd"],
                "price_penalty": b["price_penalty_usd"],
                "before_fees": b["before_fees_usd"],
                "fees": b["fees_usd"],
                "net": b["net_usd"],
                "max_dd_pct": b["max_dd_pct"],
                "low95_day": b["low95_day_usd"],
                "high95_day": b["high95_day_usd"],
                "stress_net": s["net_usd"],
                "stress_trades": s["trades"],
                "beats_cash": int(b["net_usd"] > 0),
                "positive_under_stress": int(s["net_usd"] > 0),
                "selected_net": None if external else row("base", winner)["net_usd"],
                "selected_stress": None
                if external
                else row("stress", winner)["net_usd"],
            }
        )
    return summary


def run(source, destination, symbols=SYMBOLS, first=FIRST, last=LAST, follow=FOLLOW_UP):
    if (
        len(set(symbols)) != len(symbols)
        or not symbols
        or not set(symbols) <= set(SYMBOLS)
    ):
        raise ValueError("Elenco simboli non valido")
    if "SPY" not in symbols:
        follow = None
    if c.RULES != ("cash", "daily", "positive", "negative", "breakout", "retest"):
        raise ValueError("Regole diverse dal protocollo")
    if destination.exists():
        raise FileExistsError(
            f"Utilizzare una destinazione nuova, {destination} esiste"
        )
    destination.parent.mkdir(exist_ok=True, parents=True)
    spec = protocol(first, last, follow)
    inputs = {t: source / (t + ".csv") for t in symbols}
    spec["input_sha256"] = {t: sha(p) for t, p in inputs.items()}
    with TemporaryDirectory(dir=destination.parent) as tmp:
        base = Path(tmp) / "results"
        base.mkdir()
        save_json(base / "protocol.json", spec)
        combined, ext = [], []
        for ticker, path in inputs.items():
            digest = spec["input_sha256"][ticker]
            df = c.data(path, ticker)
            if sha(path) != digest:
                raise ValueError("Il file è cambiato durante la lettura")
            combined.extend(evaluate(df, digest, ticker, base / ticker, spec))
            if ticker == "SPY" and follow:
                ext = evaluate(
                    df.loc[follow:last],
                    digest,
                    ticker,
                    base / "SPY_external",
                    spec,
                    True,
                )
            del df
            print("Confermato", ticker, flush=True)
        for label, tab, external in [
            ("holdout", combined, False),
            ("external", ext, True),
        ]:
            if not tab:
                continue
            summary = compact(tab, external)
            save_csv(base / (label + ".csv"), summary)
            save_csv(base / (label + "_all.csv"), tab)
            save_json(base / (label + ".json"), summary)
        base.rename(destination)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--input", type=Path, required=True)
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument(
        "--symbols", type=lambda x: tuple(x.upper().split(",")), default=SYMBOLS
    )
    cli.add_argument("--start", default=FIRST)
    cli.add_argument("--end", default=LAST)
    cli.add_argument("--skip-external", action="store_true")
    a = cli.parse_args()
    run(
        a.input,
        a.output,
        a.symbols,
        a.start,
        a.end,
        None if a.skip_external else FOLLOW_UP,
    )
