"""Confronto fra aperture al minuto e prezzi esposti. Nessuna chiamata al broker."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

if __package__:
    from .tsla import importi, calo, TAGLIE, IMPORTI
else:
    from tsla import importi, calo, TAGLIE, IMPORTI

CHIAVI = ['data', 'symbol']
CAMPI = CHIAVI + ['inizio', 'fine', 'ingresso', 'uscita']


def campioni(root, output):
    base = output if all((output / fn).exists() for fn in
                         ['operazioni.csv', 'segnali_apertura.csv']) else root / 'esiti'
    conto = pd.read_csv(base / 'operazioni.csv').query("conto == 'orb_pre'")
    date_eventi = pd.read_csv(root / 'events/trimestrali.csv', usecols=CHIAVI)
    seg = pd.read_csv(base / 'segnali_apertura.csv')
    eventi = seg[seg.orb].merge(date_eventi, on=CHIAVI, validate='one_to_one')
    if len(conto) != 159 or len(eventi) != 39 or len(date_eventi) != 64 or conto.data.duplicated().any():
        raise ValueError('Le osservazioni differiscono dallo studio iniziale')
    righe = pd.concat([conto[CAMPI].assign(gruppo='orb_pre'),
                       eventi[CAMPI].assign(gruppo='trimestrali')], ignore_index=True)
    distinte = righe[CAMPI].drop_duplicates().sort_values(CHIAVI).reset_index(drop=True)
    if distinte.duplicated(CHIAVI).any() or not distinte.fine.eq('15:30').all():
        raise ValueError('Dati duplicati o discordanti')
    for nome in ['inizio', 'fine']:
        t = pd.to_datetime(distinte.data + ' ' + distinte[nome]).dt.tz_localize('America/New_York')
        distinte[nome+'_utc'] = t.dt.tz_convert('UTC').dt.strftime('%Y-%m-%dT%H:%M:%SZ')
    fonti = pd.read_csv(root / 'book/fonti.csv')
    pd.testing.assert_frame_equal(distinte, fonti, check_exact=False, rtol=0, atol=1e-10)
    return righe, distinte


def prima(record, data, symbol, lato, ora_utc):
    """Primo aggiornamento valido sullo stesso ticker, nel tempo prefissato."""
    t0 = pd.Timestamp(ora_utc) + pd.Timedelta(milliseconds=500)
    t1 = t0 + pd.Timedelta(seconds=5)
    params = record['args']
    if (record['name'] != f'{data}_{symbol}_{lato}' or params['symbols'] != symbol
            or params['feed'] != 'sip' or params['sort'] != 'asc' or params['limit'] != 10
            or pd.Timestamp(params['start']) != t0 or pd.Timestamp(params['end']) != t1
            or len(record['quotes']) > 10):
        raise ValueError('Identità della finestra incoerente')
    risultato = dict(data=data, symbol=symbol, lato=lato, minuto_utc=ora_utc,
                     inizio_utc=params['start'], fine_utc=params['end'], tentativi=record['attempt'],
                     ricevute=len(record['quotes']), altre_pagine=record['more'], indice=None,
                     aggiornamento_utc=None, ritardo_ms=np.nan, bid=np.nan, ask=np.nan,
                     quantita_bid=np.nan, quantita_ask=np.nan, spread_bp=np.nan, condizioni=None,
                     stato='senza_aggiornamenti' if not record['quotes'] else 'nessuna_valida')
    precedente = None
    for i, q in enumerate(record['quotes'], 1):
        t = pd.Timestamp(q['t'])
        if precedente is not None and t < precedente:
            raise ValueError('Aggiornamenti non ordinati')
        precedente = t
        p = np.array([q.get(k, np.nan) for k in ('bp', 'ap', 'bs', 'as')], dtype=float)
        if (risultato['indice'] is not None or not t0 <= t <= t1
                or not (np.isfinite(p) & (p > 0)).all() or p[0] >= p[1]):
            continue
        risultato.update(indice=i, aggiornamento_utc=q['t'], ritardo_ms=(t-t0).value/1e6,
                         bid=p[0], ask=p[1], quantita_bid=p[2], quantita_ask=p[3],
                         spread_bp=20000 * (p[1]-p[0]) / (p[0]+p[1]),
                         condizioni='|'.join(q.get('c', []) or []), stato='ok')
    return risultato


def leggi_quotazioni(root, distinte):
    record = []
    for r in distinte.itertuples():
        for lato, t, apertura in [('entra', r.inizio_utc, r.ingresso), ('esce', r.fine_utc, r.uscita)]:
            file = root / 'book' / f'{r.data}_{r.symbol}_{lato}.json'
            dati = json.loads(file.read_text(encoding='utf-8'))
            x = prima(dati, r.data, r.symbol, lato, t)
            x['apertura_minuto'] = apertura
            x['scarto_avverso_bp'] = 1e4 * ((x['ask']/apertura - 1) if lato == 'entra'
                                          else (1 - x['bid']/apertura))
            record.append(x)
    return pd.DataFrame(record)


def calcoli(righe, quote):
    pos = righe.copy()
    for lato, prezzo in [('entra', 'ask'), ('esce', 'bid')]:
        lato_df = quote.loc[quote.lato == lato, CHIAVI + [prezzo, 'stato']]
        pos = pos.merge(lato_df.rename(columns={'stato': 'stato_'+lato}), on=CHIAVI, validate='many_to_one')
    if len(pos) != len(righe):
        raise ValueError('Una finestra non è stata archiviata')
    risultati = []
    for r in pos.itertuples():
        for taglia in TAGLIE:
            qok = r.stato_entra == r.stato_esce == 'ok'
            min_ok = taglia == 'frazioni' or r.ingresso <= 1000
            ask_ok = taglia == 'frazioni' or r.ask <= 1000
            appaiata = qok and min_ok and ask_ok
            prezzi = [('minuti', r.ingresso, r.uscita, min_ok),
                      ('quote', r.ask, r.bid, qok and ask_ok)]
            for fonte, ingresso, uscita, fattibile in prezzi:
                if fattibile:
                    stato = 'ok'
                    importo = importi(ingresso, uscita, taglia)
                else:
                    stato = 'quote_incomplete' if fonte == 'quote' and not qok else 'capitale_insufficiente'
                    importo = dict(taglia=taglia, ingresso=ingresso, uscita=uscita, azioni=0, investito=0,
                                   **{k: np.nan for k in IMPORTI})
                risultati.append(dict(gruppo=r.gruppo, data=r.data, symbol=r.symbol, fonte=fonte,
                                       appaiata=appaiata, stato=stato, **importo))
    return pd.DataFrame(risultati)


def riepilogo(dettaglio):
    risultati = []
    for anno in ['2025', '2026', '2025-26']:
        p = dettaglio if anno == '2025-26' else dettaglio[dettaglio.data.str.startswith(anno)]
        for (gruppo, taglia, fonte), df in p.groupby(['gruppo','taglia','fonte']):
            for tipo in ['disponibili', 'appaiate']:
                g = df[(df.stato == 'ok') & ((tipo == 'disponibili') | df.appaiata)]
                r = dict(periodo=anno, gruppo=gruppo, taglia=taglia, fonte=fonte, confronto=tipo,
                         segnali=len(df), quote_incomplete=(df.stato == 'quote_incomplete').sum(),
                         capitale_insufficiente=(df.stato == 'capitale_insufficiente').sum(),
                         operazioni=len(g), sedute=g.data.nunique(), investito_medio=g.investito.mean(),
                         positivi=(g.netto > 0).sum())
                for k in IMPORTI:
                    r[k] = g[k].sum(min_count=1)
                    r[k+'_medio'] = g[k].mean()
                for k in ['netto', 'stress']:
                    giorni = g.groupby('data', sort=True)[k].sum()
                    r[k+'_senza3'] = giorni.sum(min_count=1) - giorni.nlargest(3).sum()
                    r['calo_massimo_'+k] = calo(giorni) if len(giorni) else np.nan
                risultati.append(r)
    return pd.DataFrame(risultati)


def esegui(root, output):
    righe, distinte = campioni(root, output)
    quote = leggi_quotazioni(root, distinte)
    dettaglio = calcoli(righe, quote)
    ok = dettaglio[dettaglio.stato == 'ok']
    assert (ok.investito <= 1000 + 1e-10).all()
    np.testing.assert_allclose(ok.netto, ok.azioni * (.9999*ok.uscita-1.0001*ok.ingresso)-.70, atol=1e-10)
    np.testing.assert_allclose(ok.stress, ok.azioni * (.9997*ok.uscita-1.0003*ok.ingresso)-2, atol=1e-10)
    app = dettaglio[dettaglio.appaiata]
    assert app.groupby(['gruppo','data','symbol','taglia']).fonte.nunique().eq(2).all()
    sintesi = riepilogo(dettaglio)
    output.mkdir(parents=True, exist_ok=True)
    for titolo, tabella in [('quote', quote), ('finestre_mancanti', quote[quote.stato != 'ok']),
                            ('operazioni', dettaglio), ('riepilogo', sintesi)]:
        tabella.to_csv(output / f'book_{titolo}.csv', index=False, float_format='%.10f')
    print(quote.groupby(['lato','stato']).size())
    print(sintesi.query("confronto == 'appaiate'")[['periodo','gruppo','taglia','fonte','operazioni',
          'sedute','netto','netto_medio','stress','netto_senza3','stress_senza3']].round(2).to_string(index=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path('.'))
    parser.add_argument('--output', type=Path, default=Path('esiti'))
    args = parser.parse_args()
    esegui(args.root, args.output)
