"""Verifica dei 199 obiettivi anticipati dell'audit d93d8f1.

Dalla radice del progetto, con le dipendenze backend installate:
python -m research.replay_v2.regression --csv DIRECTORY

Servono 1m.csv e 5m.csv dei sei campioni FirstRate Data dell'11–24 dicembre
2026, solo sessione ordinaria, timestamp di apertura UTC. La verifica confronta
sequenze di prezzi, senza calcolare profitti. La V2 attende un minuto dalla chiusura del segnale. In tutti i 199 casi
il primo minuto possibile di acquisto è comunque successivo al primo minuto.
"""

import argparse
import hashlib
import json
import os
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pandas_market_calendars as cal

from .engine import MINUTE, Bar, Budget, Costs, Plan, Session, money, replay

# SHA-256 delle righe di anomalie.csv dell'audit, senza intestazione, campi
# uniti da | e righe ordinate lessicograficamente e separate da LF.
REFERENCE = "653d356983c8f3a2ce56cc1740bb6dedacdf434ed946e8457b6360bf9f8ba985"


def check(path, legacy):
    def read(n):
        d = pd.read_csv(path / f"{n}m.csv")
        d.timestamp = pd.to_datetime(d.timestamp, utc=True)
        if d.duplicated(["symbol", "timestamp"]).any():
            raise ValueError("Duplicati")
        d = d.sort_values("timestamp")
        return dict(tuple(d.groupby(["symbol", d.timestamp.dt.date])))

    one, five = read(1), read(5)
    schedule = cal.get_calendar("NYSE").schedule("2026-12-11", "2026-12-24")
    expected = {
        (symbol, day.date())
        for symbol in ["AAPL", "AMD", "AMZN", "META", "NVDA", "TSLA"]
        for day in schedule.index
    }
    if set(one) != expected or set(five) != expected:
        raise ValueError(
            "Il campione deve comprendere tutti i 60 giorni-titolo originali"
        )
    keys, counts, statuses = [], Counter(), Counter()
    for symbol, day in sorted(expected):
        session = schedule.loc[str(day)]
        start, end = session.market_open, session.market_close
        minutes, bars = one[symbol, day], five[symbol, day]
        grid = pd.date_range(start, end, freq="min", inclusive="left")
        if not (
            pd.DatetimeIndex(minutes.timestamp).equals(grid)
            and pd.DatetimeIndex(bars.timestamp).equals(grid[::5])
        ):
            raise ValueError(f"Griglia incompleta {symbol} {day}")
        candles = list(bars.itertuples())
        rows = list(minutes.itertuples())
        for i, prev in enumerate(candles[:-1]):
            # Riproduce esattamente l'arrotondamento float del test originale.
            entry = round((prev.low + prev.close) / 2, 2)
            step = Decimal(str(max(0.01, round(0.001 * entry, 2))))
            level = Decimal(str(entry))
            order = SimpleNamespace(
                trade_direction="long",
                entry_price=level,
                stop_loss=level - step,
                take_profit_1=level + step,
                take_profit_2=level + 2 * step,
            )
            counts["plans"] += 1
            old = legacy(
                candles, i, order, max_bars_entry_scan=1, max_bars_after_entry=1
            )
            if old is None or old.outcome not in {"tp1", "tp2"}:
                continue
            counts["legacy_wins"] += 1
            target = float(
                order.take_profit_2 if old.outcome == "tp2" else order.take_profit_1
            )
            block = rows[(i + 1) * 5 : (i + 2) * 5]
            first = next(j for j, b in enumerate(block) if b.low <= entry)
            last = max(j for j, b in enumerate(block) if b.high >= target)
            if last >= first:
                continue
            visible = any(b.high >= float(order.take_profit_1) for b in block[first:])
            at = block[0].timestamp
            limit = at + 5 * MINUTE
            keys.append(
                "|".join(
                    (
                        symbol,
                        at.isoformat(),
                        old.outcome,
                        block[last]
                        .timestamp.tz_convert("America/New_York")
                        .isoformat(),
                        block[first]
                        .timestamp.tz_convert("America/New_York")
                        .isoformat(),
                        str(visible),
                    )
                )
            )
            counts["legacy_premature"] += 1
            counts["no_tp1_after_possible_entry"] += int(not visible)

            # La prima barra contiene già un massimo irraggiungibile, ma
            # nessuna opportunità di acquisto sul limite in questi 199 casi.
            if first < 1:
                raise AssertionError("Minuto di ingresso inatteso")
            plan = Plan(
                at,
                at + MINUTE,
                limit,
                limit,
                "limit",
                money(level),
                money(order.stop_loss),
                money(order.take_profit_1),
                money(order.take_profit_2),
            )
            terminal = limit == end
            counts["last_window"] += int(terminal)
            # Niente prezzi inventati se la finestra termina con la seduta.
            window = block if terminal else block + [rows[(i + 2) * 5]]
            stream = {
                b.timestamp: Bar(
                    b.timestamp,
                    money(b.open),
                    money(b.high),
                    money(b.low),
                    money(b.close),
                )
                for b in window
            }
            result = replay(
                plan,
                Session(start, end),
                stream,
                Budget(money(10000), money(10000), money(100)),
                Costs(0, 0),
                quantity=2,
                observe_to_close=terminal,
            )
            if result.status == "budget" or (
                result.status == "missing" and not terminal
            ):
                raise AssertionError(f"Prova incompleta {symbol} {at}")
            statuses[result.status] += 1
            counts["unpriced_terminal_exit"] += int(result.status == "missing")
            buys = [f for f in result.fills if f.event == "buy"]
            counts["entered"] += int(bool(buys))
            if buys and (buys[0].at < block[first].timestamp or buys[0].quantity != 2):
                raise AssertionError(f"Acquisto incoerente {symbol} {at}")
            for fill in result.fills:
                if fill.event not in ("tp1", "tp2"):
                    continue
                if not buys or fill.at < buys[0].at or fill.at >= limit:
                    raise AssertionError(f"Target fuori finestra {symbol} {at}")
                if fill.event == old.outcome or not visible:
                    raise AssertionError(f"Target prematuro riprodotto {symbol} {at}")
                counts["other_tp1_fills"] += 1

    digest = hashlib.sha256("\n".join(sorted(keys)).encode()).hexdigest()
    if digest != REFERENCE or len(keys) != 199 or counts["plans"] != 4404:
        raise AssertionError(
            f"Campione differente dall'audit originale, impronta {digest}"
        )
    return {
        "counts": counts,
        "statuses": statuses,
        "premature_target_repeated": 0,
        "reference_sha256": digest,
        "checked_all_five_minutes": len(keys),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, required=True)
    opt = parser.parse_args()

    def offline(event, args):
        if event in {
            "socket.connect",
            "socket.sendto",
            "socket.bind",
            "socket.getaddrinfo",
        }:
            raise RuntimeError("Verifica senza rete")

    sys.addaudithook(offline)
    for var in (
        "TWS_ENABLED",
        "IBKR_ENABLED",
        "IBKR_AUTO_EXECUTE",
        "EOD_CLOSE_ENABLED",
        "PIPELINE_SCHEDULER_ENABLED",
    ):
        os.environ[var] = "false"
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
    from app.services.trade_plan_backtest import _simulate_one_with_timing

    print(json.dumps(check(opt.csv, _simulate_one_with_timing), indent=2))


if __name__ == "__main__":
    main()
