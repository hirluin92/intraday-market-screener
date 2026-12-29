"""Verifica indipendente degli archivi dopo il calcolo di motore.py.

Da studio/ eseguire python audit.py. Con --solo-esiti si omette la rilettura
delle barre sorgenti e si usa il benchmark già registrato. Occorrono comunque
gruppi.json, sedute.csv, calendario.csv ed esiti/. Nessuna scrittura su disco.
Si parte dagli eventi, comprese le osservazioni non eseguibili. Sono ricostruite
due regole di controllo sulle barre originali. Per la causalità dell'intero
catalogo si vedano anche i test specifici dei moduli di segnali.
"""
import argparse
import json
from pathlib import Path
import numpy as np
import pandas as pd

VOCI = ['lordo', 'netto', 'stress']
CAMPI = ['open', 'high', 'low', 'close', 'volume']


def verifica(cond, messaggio):
    if not cond:
        raise ValueError(messaggio)


def confronta(a, b, etichetta):
    a, b = np.asarray(a), np.asarray(b)
    if a.dtype.kind in "biuf" and b.dtype.kind in "biuf":
        np.testing.assert_allclose(a, b, atol=1e-8, rtol=1e-12, equal_nan=True, err_msg=etichetta)
    else:
        np.testing.assert_array_equal(a, b, err_msg=etichetta)


def controlla(tab, attesi, nome):
    for campo, valore in attesi.items():
        confronta(tab[campo], valore, nome + ' ' + campo)


def cash(ent, ex, direzione=1):
    q = 1000. / ent
    lordo = (ex - ent) * q * direzione
    scambiato = (ex + ent) * q
    return np.array([lordo, lordo - .7 - .0001 * scambiato, lordo - 2. - .0003 * scambiato])


def dd(z):
    cum = np.cumsum(np.pad(z, ((0, 0), (1, 0))), axis=1)
    return (np.maximum.accumulate(cum, axis=1) - cum).max(axis=1)


def valido(x):
    return (np.isfinite(x[CAMPI]).all(axis=1) & (x.volume > 0) & (x.low > 0)
            & x.open.between(x.low, x.high) & x.close.between(x.low, x.high))


def calendario(root, prova):
    giorni = pd.DatetimeIndex(pd.read_csv(root / 'sedute.csv', parse_dates=['date']).date)
    verifica(giorni.is_unique and giorni.is_monotonic_increasing and
             giorni[0].year == 2016 and giorni[-1] == pd.Timestamp('2026-12-28'), 'Date studio')
    if prova == 'giorno':
        return giorni, np.zeros(len(giorni), dtype=int)
    t = giorni[giorni.year >= 2020]
    cal = pd.read_csv(root / 'calendario.csv')
    a, b = [pd.to_datetime(cal[c], utc=True).dt.tz_convert('America/New_York').dt.tz_localize(None)
            for c in ('market_open', 'market_close')]
    confronta(a, t + pd.Timedelta('9h30min'), 'Orari aperture')
    verifica(b.isin(t + pd.Timedelta('13h')).where(b.dt.hour == 13,
             b.isin(t + pd.Timedelta('16h'))).all(), 'Orari chiusure')
    confronta(b.dt.normalize(), t, 'Date chiusure')
    return t, (b.dt.hour.to_numpy().astype(int) - 10) * 2


def prezzi(root, prova, nome, t, ultimo):
    if prova == 'giorno':
        adj, raw = [pd.read_csv(root / 'ref' / f'{nome}_{tipo}.csv', index_col='date',
                                parse_dates=['date']).reindex(t) for tipo in ['split', 'raw']]
        x = adj.loc[valido(raw) & valido(adj)].reindex(t)
        # Controllo degli acquisti e delle vendite dopo tre variazioni dello stesso segno.
        verso = np.sign(np.diff(x.close.to_numpy()))
        somma = verso[:-3] + verso[1:-2] + verso[2:-1]
        segnale = np.zeros(len(t), dtype=int)
        segnale[4:] = (somma == -3).astype(int) - (somma == 3).astype(int)
        return x[['open']].to_numpy(), x.close.to_numpy(), segnale, np.zeros(len(t), dtype=int)
    x = pd.concat([pd.read_csv(root / 'chunks' / f'{nome}_{y}.csv', names=['orario'] + CAMPI)
                   for y in t.year.unique()], ignore_index=True)
    data = pd.to_datetime(x.orario, utc=True).dt.tz_convert('America/New_York').dt.tz_localize(None)
    ix = t.get_indexer(data.dt.normalize())
    minuti = (data.dt.hour * 60 + data.dt.minute - 570).to_numpy()
    col = minuti // 30
    verifica(data.is_unique and data.is_monotonic_increasing and (ix >= 0).all()
             and (minuti % 30 == 0).all() and (col >= 0).all() and (col <= ultimo[ix]).all(),
             'Date sorgente ' + nome)
    op = np.full((len(t), 13), np.nan)
    op[ix, col] = x.open.where(valido(x))
    # Ricostruzione indipendente di orb30 in ordine cronologico, incluse sedute brevi.
    # Servono 21 sessioni complete precedenti per il riscaldamento. Non si
    # usano le barre successive alla decisione per fare dipendere il segnale.
    presenza = np.isfinite(op).sum(axis=1)
    intera = (presenza == ultimo + 1).astype(int)
    pronto = np.zeros(len(t), dtype=bool)
    pronto[21:] = np.convolve(intera[:-1], np.ones(21), mode='valid') == 21
    massimo = np.full(len(t), np.nan)
    minimo = np.full(len(t), np.nan)
    inizio = col == 0
    massimo[ix[inizio]] = x.high.to_numpy()[inizio]
    minimo[ix[inizio]] = x.low.to_numpy()[inizio]
    segnale = np.zeros(len(t), dtype=int)
    entrata = np.zeros(len(t), dtype=int)
    for i, j, chiusura in zip(ix, col, x.close.to_numpy()):
        if not pronto[i] or segnale[i] or j == 0 or j + 2 >= ultimo[i]:
            continue
        if chiusura > massimo[i] or chiusura < minimo[i]:
            if np.isfinite(op[i, :j+1]).all():
                segnale[i] = 1 if chiusura > massimo[i] else -1
                entrata[i] = j + 2
    return op, op[np.arange(len(t)), ultimo], segnale, entrata


def controlla_prezzi(root, out, prova, simboli, t, ultimo, ids, giorni, barra, ent, ex, regole, lati):
    base = pd.read_csv(out / f'sistematico_{prova}.csv').set_index('symbol')
    confronta(sorted(base.index), sorted(set(simboli)), 'Copertura sistematico')
    fine = t.year >= 2025
    codice, inverso = np.unique(simboli, return_inverse=True)
    righe = inverso[ids]
    for k, s in enumerate(codice):
        op, cl, segnale, entrata = prezzi(root, prova, s, t, ultimo)
        controllo = 'orb30' if prova == '30m' else 'g_inversione3'
        [id_controllo] = np.flatnonzero((simboli == s) & (regole == controllo))
        test = ids == id_controllo
        d = np.flatnonzero(segnale)
        confronta(giorni[test], d, 'Decisioni ' + s + ' ' + controllo)
        confronta(lati[test], segnale[d], 'Lati ' + s + ' ' + controllo)
        confronta(barra[test], entrata[d], 'Ritardi ' + s + ' ' + controllo)
        m = righe == k
        confronta(ent[m], op[giorni[m], barra[m]], 'Entrate ' + s)
        confronta(ex[m], cl[giorni[m]], 'Uscite ' + s)
        if s == 'SPY':
            spy = op, cl
        lordo = cash(op[fine, 2 if prova == '30m' else 0], cl[fine])
        confronta(base.loc[s, VOCI], np.nansum(lordo, axis=1), 'Sistematico ' + s)
        confronta(base.loc[s, 'n'], np.isfinite(lordo[0]).sum(), 'N sistematico ' + s)
    return spy


def statistiche(t, n, ids, giorni, lati, importi, lato):
    ok = np.isfinite(importi[0])
    attivo = (lati == lato) & ok
    anno = t.year.to_numpy()
    def somma(mask, x=None):
        return np.bincount(ids[mask], weights=None if x is None else x[mask], minlength=n)
    stats = {'segnali_non_valutabili': somma((lati == lato) & ~ok)}
    for pref, periodo in [('svil', anno < 2023), ('ver', (anno == 2023) | (anno == 2024)),
                          ('fin', anno > 2024)]:
        m = attivo & periodo[giorni]
        stats[pref + '_n'] = somma(m)
        for campo, x in zip(VOCI, importi):
            stats[pref + '_' + campo] = somma(m, x)
        stats[pref + '_giorno'] = stats[pref + '_netto'] / periodo.sum()
    finale = anno >= 2025
    m = attivo & finale[giorni]
    z = np.zeros((n, finale.sum()))
    z[ids[m], giorni[m] - (~finale).sum()] = importi[1, m]
    for y in [2025, 2026]:
        stats['netto_' + str(y)] = z[:, anno[finale] == y].sum(axis=1)
    stats['fin_successi'] = (z > 0).sum(axis=1)
    stats['fin_dd'] = dd(z)
    stats['fin_senza_3'] = np.sort(z, axis=1)[:, :-3].sum(axis=1)
    stats['fin_media'] = stats['fin_netto'] / np.where(stats['fin_n'] > 0, stats['fin_n'], np.nan)
    if lato == 1:
        stats['score'] = np.minimum(stats['svil_giorno'], stats['ver_giorno'])
        stats['idonea'] = ((stats['svil_n'] >= 40) & (stats['ver_n'] >= 25)
                           & (stats['svil_netto'] > 0) & (stats['ver_netto'] > 0))
        stats['filtri_finali'] = ((stats['fin_n'] >= 50) & (stats['netto_2025'] > 0)
                                  & (stats['netto_2026'] > 0) & (stats['fin_stress'] > 0)
                                  & (stats['fin_senza_3'] > 0))
    mesi = pd.DataFrame(z.T, index=t[finale]).groupby(t[finale].to_period('M')).sum()
    return stats, mesi.T.to_numpy()


def graduatoria(simboli, regole, valori):
    # La scelta usa solo statistiche delle prime due fasi.
    ordine = sorted(np.flatnonzero(valori['idonea']),
                    key=lambda i: (-valori['score'][i], simboli[i], regole[i]))
    pos = np.zeros(len(simboli), dtype=int)
    visti = set()
    for i in ordine:
        if simboli[i] not in visti:
            visti.add(simboli[i])
            pos[i] = len(visti)
            if len(visti) == 10:
                break
    return pos


def conto(out, prova, t, meta, pos, ids, giorni, barra, lati, ent, ex, importi, spy):
    finale = t.year >= 2025
    date = t[finale]
    segnali = np.flatnonzero((lati == 1) & (pos[ids] > 0) & finale[giorni])
    # Nessun controllo di prezzo prima della scelta. Una lacuna non libera il posto.
    vincitori = {}
    for i in sorted(segnali, key=lambda x: (giorni[x], barra[x], pos[ids[x]])):
        vincitori.setdefault(giorni[i], i)
    ix = np.array(list(vincitori.values()), dtype=int)
    d, b = giorni[ix], barra[ix]
    tab = pd.read_csv(out / f'conto_{prova}.csv')
    for col in ['prova', 'symbol', 'gruppo', 'regola']:
        confronta(tab[col], meta[col].to_numpy()[ids[ix]], col)
    ora = pd.to_timedelta(570 + 30 * b, unit='min')
    ok = np.isfinite(importi[0, ix])
    prev = importi[:, ix]
    controlla(tab, dict(data=t[d].strftime('%Y-%m-%d'), inizio_NY=(t[d] + ora).strftime('%H:%M'),
                        ingresso=ent[ix], uscita=ex[ix], valida=ok,
                        cumulato=np.nancumsum(prev[1]), **dict(zip(VOCI, prev))), 'Conto')
    if spy is not None:
        sp = cash(spy[0][d, b], spy[1][d])
        controlla(tab, dict(zip(['spy_' + c for c in VOCI], sp)), 'SPY')
    else:
        sp = tab[['spy_' + c for c in VOCI]].to_numpy().T
    match = ok & np.isfinite(sp[1])
    flusso = np.zeros((4, len(date)))
    flusso[:, date.get_indexer(t[d])] = np.nan_to_num(np.vstack((prev, sp[1])))
    mesi = date.to_period('M')
    m = np.stack([flusso[:, mesi == mese].sum(axis=1) for mese in mesi.unique()])
    pub = pd.read_csv(out / f'mesi_{prova}.csv', index_col=0)
    confronta(pub.index, mesi.unique().astype(str), 'Mesi ' + prova)
    confronta(pub[VOCI + ['spy_netto']], m, 'Totali mensili ' + prova)
    sorte = np.random.default_rng(20261230).integers(0, 24, size=(20000, 24))
    lo, hi = np.percentile(m[sorte, 1].sum(axis=1), [2.5, 97.5])
    z = flusso[1]
    attesi = dict(n=ok.sum(), non_valutabili=(~ok).sum(), sedute=len(date),
                  **dict(zip(VOCI, flusso[:3].sum(axis=1))), dd=dd(z[None, :])[0],
                  meno3=np.sort(z)[:-3].sum(), positivi=(z > 0).sum(), mesi_positivi=(m[:, 1] > 0).sum(),
                  min_giorno=z.min(), max_giorno=z.max(), q025=lo, q975=hi, spy_abbinati=match.sum(),
                  spy_netto=sp[1, match].sum(), conto_abbinato=prev[1, match].sum())
    for y in [2025, 2026]:
        attesi['netto_' + str(y)] = z[date.year == y].sum()
        attesi['n_' + str(y)] = (ok & (t[d].year == y)).sum()
    return attesi


def esperimento(root, out, prova, meta, gruppo, completo):
    t, ultimo = calendario(root, prova)
    n = len(meta)
    verifica(n == (914 if prova == '30m' else 2272), 'Numero di combinazioni ' + prova)
    with np.load(out / f'eventi_{prova}.npz', allow_pickle=False) as archivio:
        confronta(archivio['calendario'], t.to_numpy(dtype='datetime64[D]'), 'Calendario ' + prova)
        simboli, regole = archivio['symbol'], archivio['regola']
        ids, giorni, barra, lati = [archivio[k].astype(int) for k in ('id_prova','giorno','barra','lato')]
        ent, ex = archivio['ingresso'], archivio['uscita']
    verifica(len(set(zip(simboli, regole))) == n, 'Combinazione duplicata')
    verifica(len(set(simboli)) == (22 if prova == '30m' else 94), 'Numero di strumenti')
    campi = dict(symbol=simboli, regola=regole, gruppo=[gruppo[s] for s in simboli])
    controlla(meta, campi, 'Metadati')
    verifica(((ids >= 0) & (ids < n)).all() and ((giorni >= 0) & (giorni < len(t))).all(),
             'Indici eventi')
    verifica(np.isin(lati, [-1, 1]).all(), 'Lati')
    verifica(np.unique(ids * len(t) + giorni).size == len(ids), 'Più eventi per giorno e regola')
    if prova == '30m':
        verifica(((barra >= 2) & (barra < ultimo[giorni])).all(), 'Finestra intraday')
    else:
        verifica((barra == 0).all(), 'Ingresso giornaliero')
    for prezzi_eventi in (ent, ex):
        verifica((np.isnan(prezzi_eventi) | (np.isfinite(prezzi_eventi) & (prezzi_eventi > 0))).all(),
                 'Prezzo non ammissibile')
    spy = controlla_prezzi(root, out, prova, simboli, t, ultimo, ids, giorni, barra, ent, ex, regole, lati) if completo else None
    importi = cash(ent, ex, lati)
    short = pd.read_csv(out / f'short_{prova}.csv')
    controlla(short, campi, 'Metadati short')
    controlla(short, statistiche(t, n, ids, giorni, lati, importi, -1)[0], 'Short ' + prova)
    valori, mese = statistiche(t, n, ids, giorni, lati, importi, 1)
    pos = graduatoria(simboli, regole, valori)
    controlla(meta, {**valori, 'posizione':pos}, 'Acquisti ' + prova)
    attesi = conto(out, prova, t, meta, pos, ids, giorni, barra, lati, ent, ex, importi, spy)
    riassunto = pd.read_csv(out / 'conti.csv').set_index('prova')
    controlla(riassunto.loc[prova], attesi, 'Saldo ' + prova)
    print(f"{prova} | {n} combinazioni, {len(ids)} eventi, {int(valori['idonea'].sum())} idonee, "
          f"{int(pos.max())} selezionate, {attesi['n']} eseguiti, netto USD {attesi['netto']:.2f}", flush=True)
    return mese


def controllo_multiplo(out, meta, mesi):
    tab = pd.read_csv(out / 'netti_mensili.csv')
    for c in ('symbol', 'regola', 'prova'):
        confronta(tab[c], meta[c], c)
    confronta(tab[pd.period_range('2025-01','2026-12',freq='M').astype(str)], mesi, '24 mesi')
    scala = np.sqrt((mesi ** 2).sum(axis=1))
    scala[scala == 0] = 1.
    osservata = mesi.sum(axis=1) / scala
    confronta(meta.statistica, osservata, 'Statistica')
    segni = np.random.default_rng(20261229).integers(0, 2, (50000, 24)) * 2. - 1.
    # Riduzione per blocchi di regole, per ogni simulazione. Ricalcola tutti i massimi.
    picchi = np.full(50000, -np.inf)
    for i in range(0, len(mesi), 64):
        f = slice(i, i + 64)
        prodotti = np.einsum('ij,kj->ik', segni, mesi[f])
        picchi = np.maximum(picchi, (prodotti / scala[f]).max(axis=1))
    confronta(np.load(out / 'massimi.npy', allow_pickle=False), picchi, 'Massimi')
    p = np.array([(1 + (picchi >= x - 1e-12).sum()) / 50001 for x in osservata])
    confronta(meta.p_corretto, p, 'p corretto')
    confronta(meta.supera_tutto, meta.idonea & meta.filtri_finali & (p <= .05), 'Filtri congiunti')
    print(f"Massimi ricalcolati per 50.000 simulazioni su {len(meta)} combinazioni. "
          f"Superamenti complessivi {int(meta.supera_tutto.sum())}.")


def riepiloghi(out, meta):
    scelte = meta[meta.posizione > 0].sort_values(['prova', 'posizione']).reset_index(drop=True)
    pd.testing.assert_frame_equal(pd.read_csv(out / 'selezione.csv'), scelte)
    tab = meta.assign(totale=1, scelta=meta.posizione > 0, con_50=meta.fin_n >= 50,
                      positivo=meta.fin_netto > 0, positivo_50=(meta.fin_n >= 50) & (meta.fin_netto > 0),
                      dopo_filtri=meta.idonea & meta.filtri_finali, p05=meta.p_corretto <= .05)
    colonne = ['totale','idonea','scelta','con_50','positivo','positivo_50','filtri_finali',
               'dopo_filtri','p05','supera_tutto']
    for nome, raggruppa in [('prova', []), ('gruppo', ['gruppo']), ('strumento', ['symbol']),
                             ('regola', ['regola'])]:
        chiavi = ['prova'] + raggruppa
        attesi = tab.groupby(chiavi)[colonne].sum().sort_index()
        dati = pd.read_csv(out / f'per_{nome}.csv').set_index(chiavi)[colonne].sort_index()
        pd.testing.assert_frame_equal(dati, attesi, check_dtype=False)


def run(root, out, completo=True):
    gruppi = json.loads((root / 'gruppi.json').read_text())
    mappa = {s:g for g, elenco in gruppi.items() for s in elenco.split()}
    meta = pd.read_csv(out / 'tutte.csv')
    blocchi = []
    verifica(len(meta) == 3186, 'Totale delle combinazioni')
    for prova in ['30m', 'giorno']:
        blocchi.append(esperimento(root, out, prova, meta.loc[meta.prova == prova], mappa, completo))
    controllo_multiplo(out, meta, np.vstack(blocchi))
    riepiloghi(out, meta)
    print('Verifica superata. ' + ('Prezzi degli eventi confrontati con le barre sorgenti.' if completo else
                                   'Modalità ridotta senza confronto dei prezzi con le barre sorgenti.'))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument('--output', type=Path, help='Cartella degli esiti, predefinita ROOT/esiti')
    parser.add_argument('--solo-esiti', action='store_true', help='Omette la rilettura di ref/ e chunks/')
    arg = parser.parse_args()
    run(arg.root, arg.output or arg.root / 'esiti', not arg.solo_esiti)
