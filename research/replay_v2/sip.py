"""Archivio storico Alpaca SIP per lo studio. Soltanto GET su dati di mercato."""

from __future__ import annotations

import argparse
import csv
import getpass
import hashlib
import json
import math
import os
import re
import shutil
import sys
import tempfile
import time
import warnings
from collections import Counter
from contextlib import ExitStack
from datetime import date
from importlib.metadata import version
from itertools import groupby
from pathlib import Path

import pandas as pd
import pandas_market_calendars as cal
import requests

BASE = "https://data.alpaca.markets/v2/stocks/"
MINUTE = pd.Timedelta(minutes=1)
WIDTHS = (1, 5, 15)
BAR_HEADER = ["timestamp", "symbol", "open", "high", "low", "close", "volume"]
QUOTE_HEADER = [
    "timestamp",
    "symbol",
    "bid_price",
    "ask_price",
    "bid_size",
    "ask_size",
    "bid_exchange",
    "ask_exchange",
    "conditions",
    "tape",
    "valid",
]
UTC_TIME = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?(?:Z|\+00:00)")


class SIPError(Exception):
    """Errore di dati o di trasporto che impedisce di pubblicare l'archivio."""


def utc(t, *, nanos=False):
    if nanos:
        return t.strftime("%Y-%m-%dT%H:%M:%S") + f".{t.value % 1_000_000_000:09d}Z"
    return t.isoformat().replace("+00:00", "Z")


def timestamp(value):
    if not isinstance(value, str) or not UTC_TIME.fullmatch(value):
        raise SIPError("Timestamp UTC richiesto nel formato YYYY-MM-DDTHH:MM:SSZ.")
    try:
        return pd.Timestamp(value).tz_convert("UTC")
    except (ValueError, OverflowError):
        raise SIPError("Timestamp UTC non valido.") from None


def symbols(raw):
    names = [s.upper() for arg in raw for s in re.split(r"[,\s]+", arg.strip())]
    if not names or any(not re.fullmatch(r"[A-Z][A-Z0-9.-]{0,14}", s) for s in names):
        raise SIPError("Indicare ticker azionari USA, per esempio AAPL,AMD.")
    if len(set(names)) != len(names):
        raise SIPError("Ticker duplicato.")
    return sorted(names)


def sessions(start, end, quotes):
    if quotes:
        left, right = timestamp(start), timestamp(end)
        if not (left < right <= left + 15 * MINUTE) or left.date() != right.date():
            raise SIPError(
                "Le quote richiedono un'unica finestra di durata positiva fino a 15 minuti."
            )
        first = last = left.date()
    else:
        first, last = date.fromisoformat(start), date.fromisoformat(end)
        if start != first.isoformat() or end != last.isoformat() or first > last:
            raise SIPError("Usare date YYYY-MM-DD in ordine crescente.")
    schedule = cal.get_calendar("NYSE").schedule(first, last)
    if schedule.empty:
        raise SIPError("Nessuna seduta NYSE nell'intervallo.")
    periods = []
    for op, cl in zip(schedule.market_open, schedule.market_close):
        if quotes:
            if not (op <= left < right <= cl):
                raise SIPError("Finestra delle quote fuori dalla seduta regolare NYSE.")
            periods.append((left, right))
        else:
            periods.append((op, cl))
    if periods[-1][1] > pd.Timestamp.now(tz="UTC") - 15 * MINUTE:
        raise SIPError(
            "L'intervallo deve essere terminato da almeno 15 minuti per lo storico SIP."
        )
    return periods


class Source:
    """URL fisso, nessun redirect e nessun ripiego su un altro feed."""

    def __init__(self, http):
        self.http = http
        self.pages = 0
        self.retries = 0

    def request(self, kind, query):
        for attempt in range(5):
            try:
                response = self.http.get(
                    BASE + kind, params=query, timeout=(10, 90), allow_redirects=False
                )
            except requests.RequestException:
                code, headers = None, {}
            else:
                code, headers = response.status_code, response.headers
                if code == 200:
                    try:
                        return response.json()
                    except ValueError:
                        raise SIPError("Risposta JSON Alpaca illeggibile.") from None
                if code in (401, 403):
                    reason = (
                        "credenziali rifiutate" if code == 401 else "accesso SIP negato"
                    )
                    raise SIPError(
                        f"Alpaca HTTP {code}, {reason}. Verificare chiavi e autorizzazioni."
                    )
                if code not in (408, 429, 500, 502, 503, 504):
                    raise SIPError(
                        f"Alpaca HTTP {code}, verificare i parametri della richiesta."
                    )
            if attempt == 4:
                break
            wait = 2**attempt
            if code == 429:
                try:
                    wait = max(
                        wait,
                        float(headers.get("Retry-After", 0)),
                        float(headers.get("X-RateLimit-Reset", 0)) - time.time() + 1,
                    )
                except ValueError:
                    pass
            if not math.isfinite(wait) or wait > 120:
                raise SIPError(
                    "Alpaca HTTP 429, limite richieste. Riprovare più tardi."
                )
            self.retries += 1
            time.sleep(wait)
        err = f"HTTP {code}" if code else "errore di rete"
        raise SIPError(f"Alpaca {err} dopo cinque tentativi.")

    def events(self, kind, tickers, start, end):
        # L'API usa estremi inclusivi. Internamente tutte le finestre sono [start, end).
        query = {
            "symbols": ",".join(tickers),
            "feed": "sip",
            "asof": "-",
            "sort": "asc",
            "limit": 10000,
            "start": utc(start),
            "end": utc(
                end - (MINUTE if kind == "bars" else pd.Timedelta(1, unit="ns"))
            ),
        }
        if kind == "bars":
            query.update(timeframe="1Min", adjustment="raw")
        seen = set()
        while True:
            result = self.request(kind, query.copy())
            self.pages += 1
            if not isinstance(result, dict) or kind not in result:
                raise SIPError(f"Risposta Alpaca senza '{kind}'.")
            if result.get("feed", "sip") != "sip":
                raise SIPError("Il feed dichiarato nella risposta non è SIP.")
            data = result[kind] if result[kind] is not None else {}
            if not isinstance(data, dict):
                raise SIPError(f"Struttura '{kind}' inattesa.")
            for symbol, rows in data.items():
                if symbol not in tickers or not isinstance(rows, list):
                    raise SIPError("Ticker inatteso o elenco di record non valido.")
                for row in rows:
                    if not isinstance(row, dict):
                        raise SIPError(f"Record {symbol} non valido.")
                    yield symbol, timestamp(row.get("t")), row
            token = result.get("next_page_token")
            if token is None:
                return
            if not isinstance(token, str) or not token or token in seen:
                raise SIPError("Paginazione Alpaca non valida o ciclica.")
            seen.add(token)
            query["page_token"] = token


def numeric(row, fields, label):
    values = tuple(row.get(k) for k in fields)
    if any(type(x) not in (int, float) or not math.isfinite(x) for x in values):
        raise SIPError(f"{label} con numero mancante o non finito.")
    return values


def coverage(stats):
    for width in WIDTHS:
        expected = stats[f"expected_{width}m"]
        stats[f"coverage_{width}m_pct"] = (
            round(100.0 * stats[f"rows_{width}m"] / expected, 5) if expected else None
        )


def bars(source, names, op, cl, files):
    n = (cl - op) // MINUTE
    grid = [utc(op + i * MINUTE) for i in range(n)]
    slots = {name: [None] * n for name in names}
    outside = Counter()
    for symbol, ts, row in source.events("bars", names, op, cl):
        if ts.date() != op.date():
            raise SIPError(f"Data fuori richiesta per {symbol} {ts}.")
        if not op <= ts < cl:
            outside[symbol] += 1
            continue
        if ts.second or ts.microsecond or ts.nanosecond:
            raise SIPError(f"Barra non allineata al minuto per {symbol} {ts}.")
        i = (ts - op) // MINUTE
        if slots[symbol][i] is not None:
            raise SIPError(f"Barra 1m duplicata per {symbol} {ts}.")
        o, h, low, c, v = numeric(row, "ohlcv", "Barra " + symbol)
        if not (0 < low <= min(o, c) <= max(o, c) <= h and v >= 0):
            raise SIPError(f"OHLCV non valido per {symbol} {ts}.")
        slots[symbol][i] = (o, h, low, c, v)
    for symbol, values in slots.items():
        stats = {
            "symbol": symbol,
            "open_utc": utc(op),
            "close_utc": utc(cl),
            "outside_session": outside[symbol],
        }
        for width in WIDTHS:
            count = 0
            for i in range(0, n - width + 1, width):
                part = values[i : i + width]
                if None in part:
                    continue
                agg = (
                    part[0][0],
                    max(x[1] for x in part),
                    min(x[2] for x in part),
                    part[-1][3],
                    sum(x[4] for x in part),
                )
                files[f"{width}m.csv"].writerow((grid[i], symbol, *agg))
                count += 1
            stats[f"expected_{width}m"] = n // width
            stats[f"rows_{width}m"] = count
        stats["missing_1m"] = n - stats["rows_1m"]
        stats["first_gap_utc"] = grid[values.index(None)] if None in values else ""
        coverage(stats)
        for i, minute in enumerate(values):
            if minute is None:
                files["lacune.csv"].writerow((grid[i], symbol))
        yield stats


def quotes(source, names, start, end, files):
    report = {
        s: {
            "symbol": s,
            "start_utc": utc(start),
            "end_exclusive_utc": utc(end),
            "events": 0,
            "valid": 0,
            "invalid": 0,
            "duplicates": 0,
            "first_utc": "",
            "last_utc": "",
        }
        for s in names
    }
    previous, seen = {}, {s: set() for s in names}
    for symbol, ts, row in source.events("quotes", names, start, end):
        if not start <= ts < end:
            raise SIPError(f"Quota fuori finestra per {symbol} {ts}.")
        if symbol in previous and ts < previous[symbol]:
            raise SIPError(f"Quote fuori ordine per {symbol} {ts}.")
        if previous.get(symbol) != ts:
            seen[symbol].clear()
            previous[symbol] = ts
        bid, ask, bs, az = numeric(row, ("bp", "ap", "bs", "as"), "Quota " + symbol)
        valid = int(0 < bid < ask and bs > 0 and az > 0)
        # Due aggiornamenti diversi possono condividere il timestamp SIP.
        if any(not isinstance(row.get(k, ""), str) for k in ("bx", "ax", "z")):
            raise SIPError(f"Metadati della quota non validi per {symbol} {ts}.")
        stamp = utc(ts, nanos=True)
        record = (
            stamp,
            symbol,
            bid,
            ask,
            bs,
            az,
            row.get("bx", ""),
            row.get("ax", ""),
            json.dumps(row.get("c", []), separators=(",", ":")),
            row.get("z", ""),
            valid,
        )
        stat = report[symbol]
        if record in seen[symbol]:
            stat["duplicates"] += 1
            continue
        seen[symbol].add(record)
        files["quotes.csv"].writerow(record)
        stat["events"] += 1
        stat["valid"] += valid
        stat["invalid"] += 1 - valid
        stat["first_utc"] = stat["first_utc"] or stamp
        stat["last_utc"] = stamp
    return report.values()


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def credentials(prompt):
    keys = [
        os.environ.get(k, "").strip()
        for k in ("APCA_API_KEY_ID", "APCA_API_SECRET_KEY")
    ]
    if not all(keys) and prompt:
        if not sys.stdin.isatty():
            raise SIPError(
                "Aprire una console interattiva per l'inserimento nascosto delle chiavi."
            )
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            try:
                keys = [
                    getpass.getpass(label + " (nascosta) > ").strip()
                    for label in ("API Key ID di Alpaca", "Secret Key di Alpaca")
                ]
            except (EOFError, getpass.GetPassWarning):
                raise SIPError(
                    "Impossibile leggere le chiavi in modo riservato."
                ) from None
    if not all(keys):
        raise SIPError(
            "Impostare APCA_API_KEY_ID e APCA_API_SECRET_KEY oppure usare --prompt."
        )
    if not all(re.fullmatch(r"[!-~]+", x) for x in keys):
        raise SIPError("Credenziali Alpaca malformate.")
    return {"APCA-API-KEY-ID": keys[0], "APCA-API-SECRET-KEY": keys[1]}


def checkpoint(folder, spec, layout, periods, source):
    """Costruisce un mese in un'unica operazione. La ripresa verifica identità e impronte."""
    meta = folder / "manifest.json"
    files = [*layout, "qualita.csv"]
    if folder.exists() or folder.is_symlink():
        if folder.is_symlink() or not meta.is_file() or meta.is_symlink():
            raise SIPError(
                f"Cartella mensile incompleta o non sicura. Controllare {folder}."
            )
        doc = json.loads(meta.read_text(encoding="utf-8"))
        if not isinstance(doc, dict) or doc.get("spec") != spec:
            raise SIPError(f"Parametri del mese non corrispondenti in {folder}.")
        if (
            not isinstance(doc.get("sha256"), dict)
            or doc.get("sessions") != len(periods)
            or not isinstance(doc.get("totals"), dict)
            or set(doc["totals"]) != set(spec["symbols"])
            or not {"generated_utc", "pages", "retries"}.issubset(doc)
        ):
            raise SIPError(f"Manifesto del mese non valido in {folder}.")
        for filename in files:
            p = folder / filename
            if (
                not p.is_file()
                or p.is_symlink()
                or digest(p) != doc.get("sha256", {}).get(filename)
            ):
                raise SIPError(
                    f"File mancante o modificato. Spostare {folder} e ripetere."
                )
        with (folder / "qualita.csv").open(newline="", encoding="utf-8") as f:
            names = spec["symbols"]
            stats = {name: Counter() for name in names}
            entries = list(csv.DictReader(f))
            if len(entries) != len(periods) * len(names):
                raise SIPError(f"Conteggi giornalieri incompleti in {folder}.")
            for row in entries:
                if row.get("symbol") not in stats:
                    raise SIPError(f"Simbolo sconosciuto in {folder}.")
                stats[row["symbol"]].update(
                    {k: int(v) for k, v in row.items() if v.isdigit()}
                )
        if stats != doc["totals"]:
            raise SIPError(f"Riepiloghi mensili incoerenti in {folder}.")
        return doc
    pages, retries = source.pages, source.retries
    names, is_quotes = spec["symbols"], spec["kind"] == "quotes"
    totals = {s: Counter() for s in names}
    with tempfile.TemporaryDirectory(
        dir=folder.parent, prefix=".in-corso-"
    ) as directory:
        path = Path(directory) / "dati"
        path.mkdir(mode=0o700)
        with ExitStack() as stack:

            def writer(name):
                return csv.writer(
                    stack.enter_context(
                        (path / name).open("w", newline="", encoding="utf-8")
                    )
                )

            sinks = {name: writer(name) for name in layout}
            for name, header in layout.items():
                sinks[name].writerow(header)
            quality = writer("qualita.csv")
            for i, (start, end) in enumerate(periods):
                try:
                    rows = (quotes if is_quotes else bars)(
                        source, names, start, end, sinks
                    )
                    for j, row in enumerate(rows):
                        if i == j == 0:
                            quality.writerow(row.keys())
                        quality.writerow(row.values())
                        totals[row["symbol"]].update(
                            {k: v for k, v in row.items() if isinstance(v, int)}
                        )
                except SIPError as exc:
                    raise SIPError(f"{start.date()} — {exc}") from None
        check = "valid" if is_quotes else "rows_1m"
        if not sum(count[check] for count in totals.values()):
            raise SIPError(
                f"Nessun dato valido per {periods[0][0].date()} e le sedute del blocco."
            )
        doc = {
            "spec": spec,
            "generated_utc": utc(pd.Timestamp.now(tz="UTC")),
            "totals": totals,
            "sessions": len(periods),
            "pages": source.pages - pages,
            "retries": source.retries - retries,
            "sha256": {name: digest(path / name) for name in files},
        }
        (path / meta.name).write_text(
            json.dumps(doc, indent=2) + "\n", encoding="utf-8"
        )
        path.rename(folder)
    return doc


def publish(target, layout, chunks, manifest):
    """Concatena in ordine di mese. Mai pubblicare un insieme interrotto."""
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".sip-") as directory:
        path = Path(directory) / "dati"
        path.mkdir(mode=0o700)
        for name in [*layout, "qualita.csv"]:
            with (path / name).open("wb") as out:
                header = None
                for folder in chunks:
                    with (folder / name).open("rb") as infile:
                        line = infile.readline()
                        if header is None:
                            header = line
                            out.write(header)
                        elif line != header:
                            raise SIPError(f"Colonne incoerenti in {name}.")
                        shutil.copyfileobj(infile, out)
        manifest["sha256"] = {p.name: digest(p) for p in sorted(path.iterdir())}
        (path / "manifest.json").write_text(
            json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
        )
        if target.exists() or target.is_symlink():
            raise SIPError("Cartella di destinazione già esistente.")
        path.rename(target)


def acquire(args):
    kind = "quotes" if args.quotes else "bars"
    names = symbols(args.symbols)
    target = args.out
    if target.exists() or target.is_symlink():
        raise SIPError(
            "La destinazione esiste già. Indicare una nuova cartella con --out."
        )
    if args.quotes and args.allow_gaps:
        raise SIPError("--allow-gaps vale solo per le barre.")
    periods = sessions(args.start, args.end, args.quotes)
    root = Path(__file__).resolve().parents[2]
    if (root / "research" / "replay_v2").is_dir() and target.resolve().is_relative_to(
        root
    ):
        raise SIPError(
            "Salvare i dati fuori dal progetto per evitare di includerli in Git."
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    cache = target.parent / ".sip-cache"
    if cache.is_symlink() or target.name == cache.name:
        raise SIPError("Percorso mensile non valido.")
    cache.mkdir(mode=0o700, exist_ok=True)
    layout = (
        {"quotes.csv": QUOTE_HEADER}
        if args.quotes
        else {f"{w}m.csv": BAR_HEADER for w in WIDTHS}
    )
    if not args.quotes:
        layout["lacune.csv"] = ["timestamp", "symbol"]
    totals = {s: Counter() for s in names}
    spec = {
        "kind": kind,
        "endpoint": BASE + kind,
        "feed": "sip",
        "asof": "-",
        "calendar": "NYSE",
        "symbols": names,
        "versions": {
            p: version(p) for p in ("pandas", "pandas_market_calendars", "requests")
        },
        "script_sha256": digest(Path(__file__)),
    }
    if args.quotes:
        spec.update(interval="[start,end)", timestamp="SIP UTC", sizes="raw")
    else:
        spec.update(
            interval="inclusive session dates",
            timestamp="bar open UTC",
            timeframe="1Min",
            adjustment="raw",
            complete_windows_minutes=list(WIDTHS),
        )
    chunks, summary = [], []
    with requests.Session() as http:
        source = Source(http)
        authenticated = False
        for month, batch in groupby(periods, key=lambda p: p[0].strftime("%Y-%m")):
            days = list(batch)
            batch_spec = dict(spec, periods=[[utc(t), utc(u)] for t, u in days])
            key = hashlib.sha256(
                json.dumps(batch_spec, sort_keys=True).encode()
            ).hexdigest()[:20]
            folder = cache / f"{month}-{key}"
            prior = folder.exists()
            if not prior and not authenticated:
                http.headers.update(credentials(args.prompt))
                authenticated = True
            print(month, "verifica locale" if prior else "scaricamento SIP", flush=True)
            doc = checkpoint(folder, batch_spec, layout, days, source)
            for s in names:
                totals[s].update(doc["totals"][s])
            summary.append(
                {
                    "folder": folder.name,
                    "cache_hit": prior,
                    "generated_utc": doc["generated_utc"],
                    "pages": doc["pages"],
                    "retries": doc["retries"],
                    "sha256": digest(folder / "manifest.json"),
                }
            )
            chunks.append(folder)
    check = "valid" if args.quotes else "rows_1m"
    absent = [s for s in names if not totals[s][check]]
    if absent:
        raise SIPError(
            "Nessun dato valido nell'intervallo per " + ", ".join(absent) + "."
        )
    if args.quotes:
        status = (
            "quotes_with_flags"
            if any(v["duplicates"] or v["invalid"] for v in totals.values())
            else "quotes"
        )
    else:
        missing = sum(v["missing_1m"] for v in totals.values())
        status = "gaps" if missing else "complete"
        for count in totals.values():
            coverage(count)
        if missing and not args.allow_gaps:
            raise SIPError(
                f"{missing} minuti mancanti. Archivio non pubblicato. "
                f"Controllare i qualita.csv in {cache}. Per il solo esame con lacune usare --allow-gaps."
            )
    manifest = dict(
        spec,
        status=status,
        generated_utc=utc(pd.Timestamp.now(tz="UTC")),
        sessions=len(periods),
        start=args.start,
        end=args.end,
        totals=totals,
        pages=source.pages,
        retries=source.retries,
        chunks=summary,
    )
    publish(target, layout, chunks, manifest)
    return manifest


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--start",
        required=True,
        help="Data inclusa, oppure istante UTC iniziale per le quote",
    )
    cli.add_argument(
        "--end",
        required=True,
        help="Data inclusa, oppure istante UTC escluso per le quote",
    )
    cli.add_argument(
        "--symbols", required=True, nargs="+", help="Ticker separati da spazi o virgole"
    )
    cli.add_argument(
        "--out", required=True, type=Path, help="Nuova cartella di destinazione"
    )
    cli.add_argument(
        "--quotes",
        action="store_true",
        help="Solo bid/ask per una finestra UTC fino a 15 minuti",
    )
    cli.add_argument(
        "--prompt", action="store_true", help="Chiedi le chiavi in console se assenti"
    )
    cli.add_argument(
        "--allow-gaps",
        action="store_true",
        help="Pubblica anche barre con copertura parziale",
    )
    args = cli.parse_args(argv)
    try:
        manifest = acquire(args)
    except (SIPError, OSError, ValueError, OverflowError) as exc:
        print(f"Errore SIP — {exc}", file=sys.stderr)
        return 1
    print(f"{args.out} — {manifest['status']}. Verificare qualita.csv e manifest.json.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
