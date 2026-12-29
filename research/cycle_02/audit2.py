"""Verifica autonoma dei dieci conti del ciclo 2, senza importare il simulatore.

Da ciclo2/ eseguire python audit2.py --root . --output esiti. Si leggono i dati
di origine e le previsioni già stimate. Si ricostruiscono segnali, graduatorie,
priorità di ingresso, conti, cassa, risultati per periodo e correzione congiunta.
I coefficienti e le stime dei due modelli hanno controlli propri in test_modelli.
Non vengono scritti file e non vengono eseguite interrogazioni esterne.
"""
import argparse
from collections import defaultdict
from io import BytesIO
import json
from pathlib import Path
import numpy as np
import pandas as pd

GIORNO = ('notte', 'settore', 'trend', 'volatilita', 'ridge', 'vicini')
APERTURA = ('orb', 'orb_volume', 'orb_pre', 'orb_due')
CONTI = GIORNO + APERTURA
VALORI = ('lordo', 'netto', 'stress')
PREZZI = ['open', 'high', 'low', 'close', 'volume']


def verifica(ok, msg):
    if not ok:
        raise ValueError(msg)


def confronta(a, b, msg):
    np.testing.assert_allclose(a, b, atol=1e-8, rtol=1e-12, equal_nan=True, err_msg=msg)


def costi(entrata, uscita):
    q = 1000. / entrata
    scambio = (entrata + uscita) * q
    pnl = (uscita - entrata) * q
    return (pnl, pnl - .7 - .0001 * scambio, pnl - 2. - .0003 * scambio)


def validi(x):
    return ((x.low > 0) & (x.volume > 0) & x.open.between(x.low, x.high)
            & x.close.between(x.low, x.high) & np.isfinite(x[PREZZI]).all(axis=1))


def serie(root, simbolo, t):
    x = pd.read_csv(root / 'ref' / f'{simbolo}_split.csv', index_col='date', parse_dates=['date'])
    verifica(x.index.is_unique and x.index.isin(t).all(), 'Calendario di ' + simbolo)
    x = x.reindex(t)
    return x.loc[validi(x)].reindex(t)


def finestre(o, c):
    # Le righe di log(O/P) e log(C/O) da 1 a 20 qualificano il giorno 21.
    # L'ultimo giorno disponibile è escluso da entrambe le finestre decisionali.
    notte = np.log(o[1:-1] / c[:-2])
    giorno = np.log(c[1:-1] / o[1:-1])
    log_cc = np.log(c[1:-1] / c[:-2])
    return tuple(np.lib.stride_tricks.sliding_window_view(u, 20) for u in (notte, giorno, log_cc))


def segnale(o, c):
    notte, giorno, _ = finestre(o, c)
    return 21 + np.flatnonzero((notte.sum(axis=1) > 0) & (giorno.sum(axis=1) < 0))


def settori(root, out, t, vecchi, nuovi):
    esiti = pd.read_csv(out / 'ranghi.csv').set_index(['fino', 'gruppo'])
    verifica(esiti.index.is_unique and len(esiti) == 12, 'Ranghi settoriali')
    medie = {2022: {}, 2024: {}}
    for gruppo in nuovi:
        profitti = {2022: [], 2024: []}
        for s in vecchi[gruppo].split():
            # I vecchi simboli non producono alcuna posizione in questi conti.
            x = serie(root, s, t).loc[:'2024-12-31']
            o, c = x.open.to_numpy(), x.close.to_numpy()
            indici = segnale(o, c)
            for fine, dati in profitti.items():
                k = indici[x.index.year[indici] <= fine]
                netti = costi(o[k], c[k])[1]
                dati.extend(netti[np.isfinite(netti)])
        for fine, dati in profitti.items():
            verifica(len(dati) > 0, 'Settore senza osservazioni ' + gruppo)
            medie[fine][gruppo] = sum(dati) / len(dati)
            r = esiti.loc[(fine, gruppo), :]
            confronta([r.n, r.somma, r.media], [len(dati), sum(dati), medie[fine][gruppo]],
                      f'Media settore {gruppo} {fine}')
    ordinati = {f: sorted(v, key=lambda g: (-v[g], g)) for f, v in medie.items()}
    for fine, ordine in ordinati.items():
        for i, g in enumerate(ordine, 1):
            verifica(esiti.loc[(fine, g), 'rango'] == i, f'Rango settore {g} {fine}')
    return {f: v[:2] for f, v in ordinati.items()}


def giornaliere(root, out, t, candidati):
    vecchi = json.loads((root / 'gruppi.json').read_text())
    nuovi = json.loads((root / 'nuovi.json').read_text())
    gruppo = {s:g for g, elenco in nuovi.items() for s in elenco.split()}
    simboli = sorted(gruppo)
    verifica(len(simboli) == 36 and not set(simboli).intersection(' '.join(vecchi.values()).split()),
             'Universo di trasferimento sovrapposto o incompleto')
    graduatoria = settori(root, out, t, vecchi, nuovi)
    spy = serie(root, 'SPY', t)
    _, _, cc = finestre(spy.open.to_numpy(), spy.close.to_numpy())
    # Si evita la divisione nel confronto della forza del trend.
    abs_sum = np.abs(cc).sum(axis=1)
    trend = (abs_sum > 0) & (cc.sum(axis=1) >= .25 * abs_sum)
    vol = np.std(cc, axis=1, ddof=1) * np.sqrt(252) >= .20
    stime = pd.read_csv(out / 'previsioni.csv', parse_dates=['data'])
    verifica(not stime.duplicated(['symbol', 'data']).any(), 'Previsioni duplicate')
    previsioni = {(r.symbol, r.data): (r.ridge, r.vicini) for r in stime.itertuples()}
    for s in simboli:
        x = serie(root, s, t)
        o, c = x.open.to_numpy(), x.close.to_numpy()
        for i in segnale(o, c):
            if t[i].year < 2023:
                continue
            verifica((s, t[i]) in previsioni, f'Segnale privo di previsione {s} {t[i]}')
            ridge, vicini = previsioni.pop((s, t[i]))
            gruppi = graduatoria[2022 if t[i].year < 2025 else 2024]
            filtri = [True, gruppo[s] in gruppi, trend[i - 21], vol[i - 21], ridge > 0, vicini > 0]
            for nome, lascia in zip(GIORNO, filtri):
                if lascia:
                    candidati[nome, i].append((570, s, o[i], c[i]))
    verifica(not previsioni, 'Previsioni prive di segnale')
    print('Primi due settori per fine addestramento', graduatoria)
    return simboli


def priorita(scelte, universo, i):
    # Si ruota l'universo anche nei giorni privi di segnali. Non si consultano i prezzi.
    turno = i % len(universo)
    ordine = universo[turno:] + universo[:turno]
    return min(scelte, key=lambda x: (x[0], ordine.index(x[1])))


def rottura(o, h, l, c):
    """Minuti da 0 = 09.30 in ora locale. Restituisce l'indice dell'ingresso."""
    if not np.isfinite(h[:5]).all() or not np.isfinite(l[:5]).all():
        return None
    tetto, fondo = np.max(h[:5]), np.min(l[:5])
    for j in range(5, 60):   # Ultima chiusura utilizzabile alle 10.30.
        if not np.isfinite(c[j]) or c[j] < fondo:
            return None
        if c[j] > tetto:
            return j + 2
    return None


def calendario(root):
    t = pd.DatetimeIndex(pd.read_csv(root / 'sedute.csv', parse_dates=['date']).date)
    verifica(t.is_unique and t.is_monotonic_increasing and t[0] == pd.Timestamp('2016-01-04')
             and t[-1] == pd.Timestamp('2026-12-28'), 'Calendario incompleto')
    cal = pd.read_csv(root / 'calendario.csv')
    a, b = [pd.DatetimeIndex(pd.to_datetime(cal[c], utc=True)).tz_convert('America/New_York')
            .tz_localize(None) for c in ('market_open','market_close')]
    np.testing.assert_array_equal(a, t[t.year >= 2020] + pd.Timedelta('9h30min'))
    np.testing.assert_array_equal(a.normalize(), b.normalize())
    verifica(b.hour.isin([13, 16]).all() and (b.minute == 0).all(), 'Chiusure diverse dalle attese')
    return t, set(b[b.hour == 16].normalize())


def minuti(root, s, date):
    files = [root / 'minutes' / f'{s}_{i}.csv' for i in range(0, len(date), 10)]
    contenuto = b'\n'.join(f.read_bytes().strip() for f in files)
    x = pd.read_csv(BytesIO(contenuto), names=['utc', *PREZZI, 'vwap'])
    data = pd.DatetimeIndex(pd.to_datetime(x.utc, utc=True)).tz_convert('America/New_York').tz_localize(None)
    ix = date.get_indexer(data.normalize())
    col = (data.hour * 60 + data.minute - 240).to_numpy()
    verifica(data.is_unique and data.is_monotonic_increasing and (ix >= 0).all()
             and (col >= 0).all() and (col < 720).all() and (data.second == 0).all(), 'Orario ' + s)
    mat = np.full((5, len(date), 720), np.nan)
    ok = validi(x)
    for k, campo in enumerate(PREZZI[:4]):
        mat[k, ix, col] = x[campo].where(ok)
    mat[4, ix, col] = (x.vwap * x.volume).where(ok & np.isfinite(x.vwap) & (x.vwap > 0))
    return mat


def aperture(root, t, intere, candidati, anno=2025):
    simboli = sorted(json.loads((root / 'minuti.json').read_text()))
    verifica(len(set(simboli)) == len(simboli) == 8, 'Attesi otto titoli per le aperture')
    inizio = t.get_loc(f'{anno-1}-11-18')
    date = t[(t>=t[inizio]) & (t.year<=anno+1)]
    src = root if anno==2025 else root/'antecedente'
    for s in simboli:
        op, high, low, close, denaro = minuti(src, s, date)
        # 04.00 -> colonna 0, 09.30 -> 330, 15.30 -> 690.
        pre = np.nansum(denaro[:, :330], axis=1)
        pre[np.isfinite(denaro[:, :330]).sum(axis=1) < 5] = np.nan
        cinque = denaro[:, 330:335].sum(axis=1)
        for j, data in enumerate(date):
            if data.year < anno or data not in intere:
                continue
            verifica(j >= 20, 'Storico insufficiente per le mediane')
            k = rottura(op[j, 330:], high[j, 330:], low[j, 330:], close[j, 330:])
            if k is None:
                continue
            vol = cinque[j] >= 1.5 * np.median(cinque[j - 20:j])
            prem = pre[j] >= 2. * np.median(pre[j - 20:j])
            for nome, lascia in zip(APERTURA, [True, vol, prem, vol and prem]):
                if lascia:
                    candidati[nome, inizio + j].append((570 + k, s, op[j, 330 + k], op[j, 690]))
    return simboli


def ricostruisci(root, out):
    t, intere = calendario(root)
    candidati = defaultdict(list)
    in_giornata = giornaliere(root, out, t, candidati)
    su_apertura = aperture(root, t, intere, candidati)
    risultati = []
    for (nome, i), scelte in sorted(candidati.items()):
        universo = in_giornata if nome in GIORNO else su_apertura
        m, s, ent, ex = priorita(scelte, universo, i)
        spese = costi(ent, ex)
        risultati.append([nome, t[i], s, f'{m // 60:02d}:{m % 60:02d}', ent, ex, *spese])
    tab = pd.DataFrame(risultati, columns=['conto', 'data', 'symbol', 'inizio',
                                          'ingresso', 'uscita', *VALORI])
    # Confronti indipendenti sugli stessi ingressi, senza ricalcolare la selezione.
    spy = serie(root, 'SPY', t)
    minuti_spy = pd.read_csv(root / 'spy_minuti.csv')
    indice = pd.DatetimeIndex(pd.to_datetime(minuti_spy.timestamp, utc=True)).tz_convert('America/New_York')
    prezzi = pd.Series(minuti_spy.open.to_numpy(), index=indice.tz_localize(None))
    verifica(prezzi.index.is_unique, 'Minuti SPY duplicati')
    giorno = tab.conto.isin(GIORNO)
    tab['fine'] = np.where(giorno, np.where(tab.data.isin(intere), '16:00', '13:00'), '15:30')
    date = pd.DatetimeIndex(tab.loc[giorno, 'data'])
    tab.loc[giorno, 'spy'] = costi(spy.open.loc[date].to_numpy(), spy.close.loc[date].to_numpy())[1]
    date = pd.DatetimeIndex(tab.loc[~giorno, 'data'])
    entrate = date + pd.to_timedelta(tab.loc[~giorno, 'inizio'].to_numpy() + ':00')
    uscite = date + pd.Timedelta('15h30min')
    tab.loc[~giorno, 'spy'] = costi(prezzi.reindex(entrate).to_numpy(), prezzi.reindex(uscite).to_numpy())[1]
    for s in in_giornata:
        x = pd.read_csv(root / 'ref' / f'{s}_raw.csv', index_col='date', parse_dates=['date'])
        mask = giorno & (tab.symbol == s)
        dati = x.reindex(tab.loc[mask, 'data'])
        tab.loc[mask, 'netto_grezzo'] = costi(dati.open.to_numpy(), dati.close.to_numpy())[1]
    return t, tab


def operazioni(out, registro):
    pubblicate = pd.read_csv(out / 'operazioni.csv', parse_dates=['data'])
    chiavi = ['conto', 'data']
    verifica(not pubblicate.duplicated(chiavi).any(), 'Più posizioni per lo stesso conto e giorno')
    attese = registro.set_index(chiavi).sort_index()
    viste = pubblicate.set_index(chiavi).sort_index()
    extra, omesse = viste.index.difference(attese.index), attese.index.difference(viste.index)
    verifica(not len(extra) and not len(omesse),
             f'Operazioni inattese {len(extra)} {list(extra[:4])}, omesse {len(omesse)} {list(omesse[:4])}')
    for col in ('symbol', 'inizio', 'fine'):
        errore = viste[col] != attese[col]
        verifica(not errore.any(), f'Difformità di {col}: {list(viste[errore].index[:4])}')
    for col in ('ingresso', 'uscita', 'spy', 'netto_grezzo', *VALORI):
        confronta(viste[col], attese[col], 'Registro ' + col)
    print(f'{len(attese)} righe verificate per giorno, conto, orario, strumento, prezzi e costi.')


def riepilogo(z):
    netto = z.netto.dropna().to_numpy()
    culmine = saldo = perdita = 0.
    for valore in netto:
        saldo += valore
        culmine = max(culmine, saldo)
        perdita = max(perdita, culmine - saldo)
    confronto = z.loc[z.netto.notna() & z.spy.notna()]
    return dict(n=len(netto), lordo=z.lordo.sum(), netto=saldo, stress=z.stress.sum(),
                senza3=np.sort(z.netto.fillna(0.).to_numpy())[:-3].sum(), dd=perdita,
                non_misurabili=int(z.symbol.notna().sum()) - len(netto),
                gg_spy=len(confronto), spy=confronto.spy.sum(),
                differenza_spy=(confronto.netto - confronto.spy).sum(),
                media=z.netto.mean(), positivi=(netto > 0).sum(),
                peggiore=z.netto.min(), migliore=z.netto.max())


def simultaneo(mesi):
    verifica(mesi.shape == (10, 24), 'Attesi dieci conti e 24 mesi')
    scala = np.sqrt((mesi ** 2).sum(axis=1))
    scala[scala == 0] = 1.
    originale = mesi.sum(axis=1) / scala
    rng = np.random.default_rng(20261229)
    segni = 2 * rng.integers(0, 2, size=(50000, 24)) - 1
    massimi = np.full(len(segni), -np.inf)
    for m, norma in zip(mesi, scala):
        valori = np.einsum('ij,j->i', segni, m) / norma
        massimi = np.maximum(massimi, valori)
    p = [(1 + np.count_nonzero(massimi >= s - 1e-12)) / 50001 for s in originale]
    return originale, np.asarray(p)


def conti(out, registro, t):
    riepiloghi = pd.read_csv(out / 'conti.csv', dtype={'periodo': str}).set_index(['conto', 'periodo'])
    verifica(riepiloghi.index.is_unique, 'Riepiloghi ripetuti')
    controllo = pd.read_csv(out / 'controllo.csv').set_index('conto')
    verifica(controllo.index.is_unique and set(controllo.index) == set(CONTI), 'Conti da verificare')
    mensili, filtri = [], {}
    for nome in CONTI:
        giorni = registro.loc[registro.conto == nome].set_index('data').reindex(t)
        periodi = {'finale':t.year >= 2025, '2025':t.year == 2025, '2026':t.year == 2026}
        if nome in GIORNO:
            periodi['intermedio'] = (t.year == 2023) | (t.year == 2024)
        saldi = {}
        for periodo, mask in periodi.items():
            riga = riepiloghi.loc[(nome, periodo), :]
            saldi[periodo] = riepilogo(giorni.loc[mask])
            confronta(controllo.at[nome, periodo], saldi[periodo]['netto'], f'{nome} netto {periodo}')
            for k, atteso in saldi[periodo].items():
                if k == 'lordo' and k not in riga:
                    continue
                confronta(riga[k], atteso, f'{nome} {periodo} {k}')
        z = giorni.loc[periodi['finale'], 'netto'].fillna(0.)
        m = z.groupby(z.index.strftime('%Y-%m')).sum()
        mensili.append(m.to_numpy())
        f = saldi['finale']
        filtri[nome] = (f['n'] >= 50 and saldi['2025']['netto'] > 0 and saldi['2026']['netto'] > 0
                        and f['stress'] > 0 and f['senza3'] > 0
                        and (nome not in GIORNO or saldi['intermedio']['netto'] > 0))
    statistica, p = simultaneo(np.array(mensili))
    ok = 0
    for i, nome in enumerate(CONTI):
        riga = controllo.loc[nome]
        confronta(riga.p_corretto, p[i], nome + ' p corretto')
        if 'statistica' in riga:
            confronta(riga.statistica, statistica[i], nome + ' statistica')
        supera = filtri[nome] and p[i] <= .05
        ok += int(supera)
        verifica(riga.economici == filtri[nome], nome + ' criteri economici')
        verifica(riga.supera == supera, nome + ' criterio complessivo')
    print(f'Confermati i riepiloghi dei dieci conti e i valori p con 50.000 simulazioni. '
          f'Conti che soddisfano insieme i criteri economici e statistici {ok}.')


def run(root, out):
    t, registro = ricostruisci(root, out)
    operazioni(out, registro)
    conti(out, registro, t)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, default=Path('.'))
    p.add_argument('--output', type=Path, default=Path('esiti'))
    a = p.parse_args()
    run(a.root, a.output)
