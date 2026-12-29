"""Verifica autonoma delle 14 figure e dei risultati per data e titolo.

Usa solo la libreria standard. Non legge le selezioni dei conti, le stime dei
modelli o il modulo di calcolo. Non scrive né corregge i risultati controllati.
"""
import argparse
import csv
import math
from collections import Counter
from datetime import datetime, timedelta
from itertools import combinations
from pathlib import Path
from typing import NamedTuple

GRUPPI = {'A': ('AAPL', 'AMD', 'AMZN', 'NVDA', 'TSLA'),
          'B': ('ABNB', 'PLTR', 'SHOP', 'UBER')}
FIGURE = ('rottura', 'ritorno', 'conferma', 'falsa', 'vwap', 'bandiera', 'doppio')
ORA = tuple(range(0, 60, 5))
PREZZI = {65: 'entry', 120: 'early', 360: 'exit'}


class Barra(NamedTuple):
    o: float
    h: float
    l: float
    c: float
    v: float
    vw: float


def date_intere(root):
    date = []
    with (root / 'calendario.csv').open(encoding='utf-8-sig', newline='') as f:
        for r in csv.DictReader(f):
            t0 = datetime.fromisoformat(r['market_open'])
            t1 = datetime.fromisoformat(r['market_close'])
            if t1 - t0 == timedelta(hours=6, minutes=30):
                if t0.date().isoformat() != r['date'][:10]:
                    raise ValueError(f'Data difforme nel calendario, {t0}')
                date.append(t0.date().isoformat())
    if not date or date != sorted(set(date)) or date[0] != '2020-01-02' or date[-1] != '2026-12-28':
        raise ValueError('Estremi, ordine o unicità del calendario errati')
    return date


def leggi(root, titolo, date):
    archivio = {d: {} for d in date}
    with (root / 'barre' / f'{titolo}.csv').open(encoding='utf-8-sig', newline='') as f:
        for r in csv.DictReader(f):
            d, m, o = r['date'], int(r['m']), float(r['o'])
            if (d not in archivio or m in archivio[d] or not math.isfinite(o) or o <= 0):
                raise ValueError(f'{titolo} {d} {m} chiave o apertura non valida')
            if m in PREZZI:
                archivio[d][m] = o
            elif m in ORA:
                b = Barra(*(float(r[k]) for k in Barra._fields))
                if (not all(math.isfinite(x) and x > 0 for x in b)
                        or not b.l <= b.c <= b.h or not b.l <= b.o <= b.h):
                    raise ValueError(f'{titolo} {d} {m} barra non valida')
                archivio[d][m] = b
            else:
                raise ValueError(f'{titolo} {d} {m} orario inatteso')
    return archivio


def prima_ora(giorno):
    if any(m not in giorno for m in ORA):
        return None
    barre = [giorno[m] for m in ORA]
    vol = scambi = 0.
    w = []
    for b in barre:
        vol += b.v
        scambi += b.v * b.vw
        w.append(scambi / vol)
    return barre, w


def segnali(prima, indice, acquisto):
    """Controllo scalare su prezzi originali, con confronti invertiti per le vendite."""
    if prima is None or indice is None:
        return (False,) * len(FIGURE)
    b, w = prima
    spy, ws = indice
    massimo = max(x.h for x in b[:3])
    minimo = min(x.l for x in b[:3])
    amp = massimo - minimo
    if amp <= 0:
        return (False,) * len(FIGURE)
    o = b[0].o
    ultimo = b[11].c
    oltre = (lambda x, y: x > y) if acquisto else (lambda x, y: x < y)
    estremo = (lambda x: x.h) if acquisto else (lambda x: x.l)
    opposto = (lambda x: x.l) if acquisto else (lambda x: x.h)
    soglia, altra = (massimo, minimo) if acquisto else (minimo, massimo)
    rottura = oltre(ultimo, soglia)

    # La prima rottura deve precedere il test, e la conferma deve seguirlo.
    ritorno = False
    if rottura:
        prima_rottura = next(i for i in range(3, 12) if oltre(b[i].c, soglia))
        for j in range(prima_rottura + 1, 11):
            tocco = (massimo - .2*amp <= b[j].l <= massimo + .1*amp if acquisto
                     else minimo - .1*amp <= b[j].h <= minimo + .2*amp)
            if (tocco and oltre(b[j].c, soglia)
                    and any(oltre(x.c, estremo(b[j])) for x in b[j+1:])):
                ritorno = True
                break
    conferma = (ritorno and oltre(spy[11].c, spy[0].o) and oltre(spy[11].c, ws[11]))
    falsa = (any(oltre(altra, x.c) for x in b[3:11])
             and oltre(ultimo, (massimo + minimo) / 2) and not rottura)

    scarto = b[5].c <= w[5] - .002*o if acquisto else b[5].c >= w[5] + .002*o
    recupero = (scarto and any(oltre(b[k].c, w[k]) for k in range(6, 10))
                and oltre(b[10].c, w[10]) and oltre(ultimo, w[11]) and oltre(w[11], w[9]))
    spinta = b[2].c - o if acquisto else o - b[2].c
    livello = (o + b[2].c) / 2
    bandiera = (rottura and spinta >= .005*o
                and all(not oltre(estremo(x), soglia) and oltre(opposto(x), livello)
                        for x in b[3:6]))

    locali = [k for k in range(1, 11) if all(oltre(opposto(b[j]), opposto(b[k]))
                                             for j in (k-1, k+1))]
    doppio = False
    for i, j in combinations(locali, 2):
        u, v = opposto(b[i]), opposto(b[j])
        if j - i < 3 or abs(u - v) > .0015*o:
            continue
        if acquisto:
            punta = max(x.h for x in b[i+1:j])
            distanza = punta >= max(u, v) + .003*o
        else:
            punta = min(x.l for x in b[i+1:j])
            distanza = punta <= min(u, v) - .003*o
        if distanza and oltre(ultimo, punta):
            doppio = True
            break
    return rottura, ritorno, conferma, falsa, recupero, bandiera, doppio


def netto(entrata, uscita, acquisto, stress):
    if entrata is None or uscita is None:
        return None
    quote = 1000 / entrata
    movimento = uscita - entrata if acquisto else entrata - uscita
    fisso, aliquota = (2., .0003) if stress else (.70, .0001)
    return quote * movimento - fisso - aliquota * (1000 + quote * uscita)


def controlla(root, file_quadro):
    date = date_intere(root)
    spy = {d: prima_ora(g) for d, g in leggi(root, 'SPY', date).items()}
    registro = {}
    for r in csv.DictReader(file_quadro):
        chiave = (r['symbol'], r['date'])
        if chiave in registro:
            raise ValueError(f'Riga ripetuta nel quadro {chiave}')
        registro[chiave] = r
    conteggi = Counter()
    for gruppo, titoli in GRUPPI.items():
        for simbolo in titoli:
            fonte = leggi(root, simbolo, date)
            for i, d in enumerate(date):
                if gruppo == 'B' and d < '2023-01-01':
                    continue
                r = registro.pop((simbolo, d), None)
                if r is None:
                    raise ValueError(f'Riga mancante nel quadro {simbolo} {d}')
                giorno = fonte[d]
                prima = prima_ora(giorno)
                valido = prima is not None and spy[d] is not None
                ordine = titoli[i % len(titoli):] + titoli[:i % len(titoli)]
                atteso = {'valid': valido, 'group': gruppo, 'year': d[:4],
                           'priority': ordine.index(simbolo)}
                cifre = {nome: giorno.get(m) for m, nome in PREZZI.items()}
                for lato in ['L', 'S']:
                    acquisto = lato == 'L'
                    flags = segnali(prima, spy[d], acquisto)
                    for nome, flag in zip(FIGURE, flags):
                        atteso[lato + '_' + nome] = flag
                        conteggi['segnali'] += int(flag)
                        conteggi['flag'] += 1
                    for suffisso, m, stress in (('', 360, False), ('stress', 360, True),
                                                ('early', 120, False)):
                        val = netto(giorno.get(65), giorno.get(m), acquisto, stress)
                        cifre[lato+suffisso] = val
                        conteggi['netti'] += int(val is not None)
                for k, v in atteso.items():
                    if r[k] != str(v):
                        raise ValueError(f'{simbolo} {d} {k} atteso {v}, trovato {r[k]}')
                for k, v in cifre.items():
                    ok = (r[k] == '' if v is None else
                          r[k] != '' and math.isclose(float(r[k]), v, rel_tol=0, abs_tol=1e-6))
                    if not ok:
                        raise ValueError(f'{simbolo} {d} {k} atteso {v}, trovato {r[k]}')
                conteggi['righe'] += 1
                conteggi['incomplete'] += int(not valido)
    if registro:
        raise ValueError(f'Righe inattese nel quadro, prima chiave {next(iter(registro))}')
    return dict(conteggi)


def run(root, output):
    with (output / 'quadro.csv').open(encoding='utf-8-sig', newline='') as f:
        c = controlla(root, f)
    print('Verifica indipendente delle figure riuscita.', c)


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--root', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    run(args.root, args.output)
