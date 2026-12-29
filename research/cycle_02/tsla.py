"""Verifica di g_overnight su TSLA, con sole osservazioni storiche locali."""
from pathlib import Path
import argparse
import json

import numpy as np
import pandas as pd

CAMPIONI = ['quote_segnale', 'minuti_appaiati', 'minuti_segnale', 'minuti_senza_acquisto']
TAGLIE = ['frazioni', 'intere']
IMPORTI = ['lordo', 'sole_commissioni', 'netto', 'stress']


def leggi_fonti(root):
    cal = pd.read_csv(root / 'calendario.csv')
    cal = cal.loc[cal.date.str[:10].between('2025-01-01', '2026-12-28')].copy()
    cal['data'] = cal.date.str[:10]
    cal = cal.set_index('data')
    f = pd.read_csv(root / 'quotes' / 'fonti.csv', index_col='data')
    if not (cal.index.equals(f.index) and cal.index.is_unique and cal.index.is_monotonic_increasing):
        raise ValueError('Le date di riferimento devono coincidere con il calendario del periodo')
    if f.acquisto.dtype != bool or f.acquisto.sum() != 139:
        raise ValueError('Campione di acquisti diverso da quello fissato')
    for lato, riferimento, minuti in [('entra', 'market_open', 1), ('esce', 'market_close', -1)]:
        t = pd.to_datetime(cal[riferimento], utc=True) + pd.Timedelta(minutes=minuti)
        if not t.equals(pd.to_datetime(f[lato + '_utc'], utc=True)):
            raise ValueError('Orari dei riferimenti al minuto errati')
    if not np.all(np.isfinite(f[['entra', 'esce']]) & (f[['entra', 'esce']] > 0)):
        raise ValueError('Aperture al minuto mancanti o non positive')
    return f


def prima(record, data, lato, ora_utc):
    """Primo aggiornamento valido tra i primi dieci, senza paginazione."""
    inizio = pd.Timestamp(ora_utc) + pd.Timedelta(milliseconds=500)
    fine = inizio + pd.Timedelta(seconds=5)
    params = record['args']
    if (record['name'] != f'{data}_{lato}' or params['symbols'] != 'TSLA'
            or params['feed'] != 'sip' or params['sort'] != 'asc' or params['limit'] != 10
            or pd.Timestamp(params['start']) != inizio or pd.Timestamp(params['end']) != fine
            or len(record['quotes']) > 10):
        raise ValueError('Identità della richiesta incoerente')
    risultato = dict(data=data, lato=lato, minuto_utc=ora_utc, inizio_utc=params['start'],
                     fine_utc=params['end'], tentativi=record['attempt'], ricevute=len(record['quotes']),
                     altre_pagine=record['more'], indice=None, aggiornamento_utc=None,
                     ritardo_ms=np.nan, bid=np.nan, ask=np.nan, quantita_bid=np.nan, quantita_ask=np.nan,
                     spread_bp=np.nan, condizioni=None)
    precedente = None
    for i, q in enumerate(record['quotes'], 1):
        t = pd.Timestamp(q['t'])
        if precedente is not None and t < precedente:
            raise ValueError('Aggiornamenti non ordinati')
        precedente = t
        p = np.array([q.get(k, np.nan) for k in ('bp', 'ap', 'bs', 'as')], dtype=float)
        if (risultato['indice'] is not None or not inizio <= t <= fine
                or not (np.isfinite(p) & (p > 0)).all() or p[0] >= p[1]):
            continue
        risultato.update(indice=i, aggiornamento_utc=q['t'], ritardo_ms=(t-inizio).value/1e6,
                         bid=p[0], ask=p[1], quantita_bid=p[2], quantita_ask=p[3],
                         spread_bp=20000 * (p[1]-p[0]) / (p[0]+p[1]),
                         condizioni='|'.join(q.get('c', []) or []))
    return risultato


def importi(ingresso, uscita, taglia):
    if taglia not in TAGLIE or not (np.isfinite([ingresso, uscita]) & (np.array([ingresso, uscita]) > 0)).all():
        raise ValueError('Prezzi o taglia non validi')
    q = 1000 / ingresso
    if taglia == 'intere':
        q = int(q)
    if q <= 0:
        raise ValueError('Controvalore insufficiente per una posizione')
    lordo = q * (uscita - ingresso)
    scambiato = q * (ingresso + uscita)
    return dict(taglia=taglia, ingresso=ingresso, uscita=uscita, azioni=q, investito=q*ingresso,
                lordo=lordo, sole_commissioni=lordo-.7,
                netto=lordo-.7-.0001*scambiato, stress=lordo-2-.0003*scambiato)


def calo(serie):
    x = np.r_[0., np.cumsum(np.asarray(serie))]
    return np.max(np.maximum.accumulate(x)-x)


def riepilogo(dettaglio):
    righe = []
    for anno in ['2025', '2026', '2025-26']:
        p = dettaglio if anno == '2025-26' else dettaglio[dettaglio.data.str.startswith(anno)]
        for (campione, taglia), g in p.groupby(['campione', 'taglia']):
            g = g.sort_values('data')
            r = dict(periodo=anno, campione=campione, taglia=taglia, operazioni=len(g),
                     investito_medio=g.investito.mean(), positivi=(g.netto > 0).sum())
            for k in IMPORTI:
                r[k] = g[k].sum()
                r[k+'_medio'] = g[k].mean()
            for k in ['netto', 'stress']:
                r[k+'_senza3'] = g[k].sum() - g[k].nlargest(3).sum()
                r['calo_massimo_'+k] = calo(g[k])
            righe.append(r)
    return pd.DataFrame(righe)


def esegui(root, output):
    f = leggi_fonti(root)
    quotazioni, ordini = [], []
    for giorno, r in f.iterrows():
        prove = {'minuti_segnale' if r.acquisto else 'minuti_senza_acquisto': (r.entra, r.esce)}
        if r.acquisto:
            righe = []
            for lato in ['entra', 'esce']:
                file = root / 'quotes' / f'{giorno}_{lato}.json'
                req = json.loads(file.read_text(encoding='utf-8'))
                esito = prima(req, giorno, lato, r[lato+'_utc'])
                esito['apertura_minuto'] = r[lato]
                esito['scarto_avverso_bp'] = 1e4 * ((esito['ask']/r.entra-1) if lato == 'entra'
                                                   else (1-esito['bid']/r.esce))
                righe.append(esito)
            quotazioni.extend(righe)
            if all(x['indice'] is not None for x in righe):
                prove['quote_segnale'] = (righe[0]['ask'], righe[1]['bid'])
                prove['minuti_appaiati'] = (r.entra, r.esce)
        for campione, (ingresso, uscita) in prove.items():
            for taglia in TAGLIE:
                ordini.append(dict(data=giorno, campione=campione, **importi(ingresso, uscita, taglia)))
    aggiornamenti = pd.DataFrame(quotazioni)
    dettaglio = pd.DataFrame(ordini)
    assert not dettaglio.duplicated(['campione','data','taglia']).any()
    assert (dettaglio.investito <= 1000 + 1e-10).all()
    np.testing.assert_allclose(dettaglio.netto, dettaglio.azioni *
        (.9999*dettaglio.uscita-1.0001*dettaglio.ingresso)-.70, atol=1e-10)
    np.testing.assert_allclose(dettaglio.stress, dettaglio.azioni *
        (.9997*dettaglio.uscita-1.0003*dettaglio.ingresso)-2, atol=1e-10)
    sintesi = riepilogo(dettaglio)
    output.mkdir(parents=True, exist_ok=True)
    for titolo, tabella in [('quote', aggiornamenti), ('operazioni', dettaglio), ('riepilogo', sintesi)]:
        tabella.to_csv(output / f'tsla_{titolo}.csv', index=False, float_format='%.10f')
    print(aggiornamenti.groupby('lato').indice.count())
    print(sintesi[['periodo', 'campione', 'taglia', 'operazioni', 'sole_commissioni', 'netto',
                   'netto_medio','stress','netto_senza3','calo_massimo_netto']].round(2).to_string(index=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path('.'))
    parser.add_argument('--output', type=Path, default=Path('esiti'))
    args = parser.parse_args()
    esegui(args.root, args.output)
