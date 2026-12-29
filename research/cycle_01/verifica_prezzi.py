"""Confronta le barre SIP native a 30 minuti con quelle ricostruite da 30 barre da un minuto.

Uso: python verifica_prezzi.py [--root CARTELLA] [--parziale]
Nessuna interrogazione esterna. Occorrono calendario.csv, dati/ e chunks/.
I risultati esiti/riscontro_*.csv vengono ricostruiti a ogni esecuzione.

Per ogni orario atteso della seduta regolare si confrontano le due barre
strettamente sullo stesso timestamp UTC, se entrambe valide e univoche.
Nessun riempimento. Gli scarti percentuali sono 10.000 * (nativo/aggregato - 1).
Per rendimenti si usa invece 10.000 * (rendimento nativo - aggregato).
Gli scarti nei riepiloghi sono assoluti. Oltre 50 pb si conservano anche i segni
in riscontro_outlier.csv. Il volume è riportato a parte nei conteggi.
La voce ingresso_uscita prova tutte le possibili coppie di prezzi d'apertura
ammissibili dal piano, dal terzo intervallo della seduta al penultimo, con
uscita all'inizio dell'ultimo. È una verifica numerica, senza segnali o costi.
Le righe TUTTI sommano le barre e le sedute per simbolo, con denominatori
specifici per campo. La modalità parziale separa file assenti da barre mancanti.
"""
import argparse
from pathlib import Path
import numpy as np
import pandas as pd

SIMBOLI = 'SPY AAPL AMD AMZN NVDA TSLA'.split()
PREZZI = ['open', 'high', 'low', 'close']
CAMPI = PREZZI + ['volume']
ZONA = 'America/New_York'
DATA = '%Y-%m-%dT%H:%M:%SZ'


def orari(root):
    cal = pd.read_csv(root / 'calendario.csv')
    date = pd.DatetimeIndex(pd.to_datetime(cal.date, utc=True)).tz_localize(None)
    a, b = [pd.DatetimeIndex(pd.to_datetime(cal[c], utc=True)).tz_convert(ZONA)
            for c in ('market_open', 'market_close')]
    if (not date.is_unique or not date.is_monotonic_increasing or
            not (date == date.normalize()).all() or
            not (a.tz_localize(None) == date + pd.Timedelta('9h30min')).all() or
            not ((b.tz_localize(None) == date + pd.Timedelta('16h')) |
                 (b.tz_localize(None) == date + pd.Timedelta('13h'))).all()):
        raise ValueError('Calendario o conversione degli orari di New York non validi')
    # Generazione indipendente da prepara.py, inclusi cambi d'ora e sedute brevi.
    griglia = [pd.date_range(x, y, freq='30min', inclusive='left')
               for x, y in zip(a, b)]
    return griglia[0].append(griglia[1:]).tz_convert('UTC')


def leggi(path, nativa):
    if not path.exists():
        return None
    if nativa:
        x = pd.read_csv(path, header=None)
        x.columns = ['timestamp'] + CAMPI
    else:
        x = pd.read_csv(path, usecols=['timestamp'] + CAMPI)
    x.index = pd.DatetimeIndex(pd.to_datetime(x.pop('timestamp'), format=DATA, utc=True))
    if x.index.hasnans:
        raise ValueError(f'Timestamp mancante in {path}')
    return x[CAMPI].apply(pd.to_numeric, errors='coerce')


def allinea(x, griglia, s, anno, fonte, anomalie):
    r = pd.Series('file_assente', index=griglia)
    if x is None:
        return pd.DataFrame(np.nan, index=griglia, columns=CAMPI), r, 0, 0
    fuori = ~x.index.isin(griglia)
    for t in x.index[fuori]:
        anomalie.append((s, anno, fonte, t, 'fuori_calendario'))
    ordine = int((x.index[1:] < x.index[:-1]).sum())
    doppi = x.index.duplicated(keep=False)
    unico = x.loc[~doppi & ~fuori].reindex(griglia)
    valido = (np.isfinite(unico).all(axis=1) & (unico.low > 0) & (unico.volume > 0)
              & (unico.high >= unico[['open', 'close']].max(axis=1))
              & (unico.low <= unico[['open', 'close']].min(axis=1)))
    r[:] = 'mancante'
    r.loc[griglia.isin(x.index)] = 'invalida'
    r.loc[griglia.isin(x.index[doppi])] = 'duplicata'
    r.loc[valido] = 'ok'
    for t, motivo in r[r != 'ok'].items():
        anomalie.append((s, anno, fonte, t, motivo))
    return unico.where(valido), r, int(fuori.sum()), ordine


def scarti(n, a, griglia):
    j = pd.Series(griglia, index=griglia).groupby(griglia.normalize()).cumcount()
    fine = j.groupby(griglia.normalize()).transform('max')
    ammessi = (j >= 2) & (j < fine)
    # Si usa l'orario pianificato anche se il valore dell'ultima barra manca.
    uscita = pd.Series(griglia, index=griglia).groupby(griglia.normalize()).transform('max')
    def variazioni(x):
        y = x.copy()
        y['apertura_seduta'] = x.open.where(j == 0)
        y['prezzo_uscita'] = x.open.where(j == fine)
        y['rendimento_barra'] = x.close / x.open - 1
        y['ingresso_uscita'] = (x.open.reindex(uscita).to_numpy() / x.open - 1).where(ammessi)
        return y
    u, v = variazioni(n), variazioni(a)
    d = (u[CAMPI] / v[CAMPI] - 1) * 1e4
    for c in ('apertura_seduta', 'prezzo_uscita'):
        d[c] = d.open.where(u[c].notna())
    for c in ('rendimento_barra', 'ingresso_uscita'):
        d[c] = (u[c] - v[c]) * 1e4
    return d, u, v


def indicatori(s, anno, d):
    for campo, z in d.items():
        z = z.dropna().abs()
        yield dict(symbol=s, anno=anno, campo=campo, coppie=len(z),
                   media_bp=z.mean(), mediana_bp=z.median(), p95_bp=z.quantile(.95),
                   p99_bp=z.quantile(.99), massimo_bp=z.max(),
                   **{f'oltre_{k}bp': int((z > k + 1e-8).sum()) for k in (1, 10, 50)})


def verifica(root, parziale=False):
    griglia = orari(root)
    periodi = {y: griglia[griglia.year == y] for y in griglia.year.unique()}
    diffs, conteggi, anomalie, estremi, assenti = {}, [], [], [], []
    for s in SIMBOLI:
        file_a = root / 'dati' / f'{s}.csv'
        aggregato = leggi(file_a, False)
        if aggregato is None:
            assenti.append(file_a)
        elif not aggregato.index.year.isin(periodi).all():
            raise ValueError(f'Anno fuori calendario in {file_a}')
        for anno, ts in periodi.items():
            file_n = root / 'chunks' / f'{s}_{anno}.csv'
            nativo = leggi(file_n, True)
            if nativo is None:
                assenti.append(file_n)
            annuo = None if aggregato is None else aggregato.loc[aggregato.index.year == anno]
            n, rn, fn, on = allinea(nativo, ts, s, anno, 'nativa', anomalie)
            a, ra, fa, oa = allinea(annuo, ts, s, anno, 'aggregata', anomalie)
            coppie = rn.eq('ok') & ra.eq('ok')
            row = dict(symbol=s, anno=anno, attese=len(ts), abbinate=int(coppie.sum()),
                       sedute_simbolo=ts.normalize().nunique(),
                       sedute_non_abbinate=ts[~coppie].normalize().nunique())
            for f, r, fuori, ordine in [('nativa', rn, fn, on), ('aggregata', ra, fa, oa)]:
                row[f+'_fuori_calendario'] = fuori
                row[f+'_inversioni_ordine'] = ordine
                for motivo in ('file_assente','ok','mancante','invalida','duplicata'):
                    row[f+'_'+motivo] = int(r.eq(motivo).sum())
            d, u, v = scarti(n, a, ts)
            if not d.open.notna().equals(coppie):
                raise ValueError(f'Disallineamento {s} {anno}')
            diffs[s, anno] = d
            massimo = d[PREZZI].abs().max(axis=1)
            for k in (1, 10, 50):
                row[f'barre_ohlc_oltre_{k}bp'] = int((massimo > k + 1e-8).sum())
            conteggi.append(row)
            # Niente duplicati per apertura_seduta e prezzo_uscita, già nella voce open.
            for c in CAMPI + ['rendimento_barra', 'ingresso_uscita']:
                for t in ts[d[c].abs() > 50 + 1e-8]:
                    estremi.append((s, t, t.tz_convert(ZONA).strftime('%H:%M'), c,
                                    u.at[t, c], v.at[t, c], d.at[t, c]))
    if assenti and not parziale:
        raise FileNotFoundError(f'{len(assenti)} file mancanti, tra cui {assenti[0]}. '
                                'Usare --parziale soltanto durante la raccolta.')
    t = pd.DataFrame(conteggi)
    valori = list(t.columns[2:])
    per_simbolo = t.groupby('symbol', as_index=False)[valori].sum().assign(anno='TUTTO')
    totale = dict(symbol='TUTTI', anno='TUTTO', **t[valori].sum().to_dict())
    cop = pd.concat([t, per_simbolo, pd.DataFrame([totale])], ignore_index=True)
    stats = []
    for (s, anno), d in diffs.items():
        stats.extend(indicatori(s, anno, d))
    for s in SIMBOLI:
        stats.extend(indicatori(s, 'TUTTO', pd.concat([diffs[s, y] for y in periodi])))
    stats.extend(indicatori('TUTTI', 'TUTTO', pd.concat(diffs.values())))
    fuori = pd.DataFrame(estremi, columns=['symbol', 'timestamp_utc', 'ora_NY', 'campo',
                                           'nativa', 'aggregata', 'scarto_bp'])
    mancanti = pd.DataFrame(anomalie, columns=['symbol','anno','fonte','timestamp_utc','motivo'])
    output = root / 'esiti'
    output.mkdir(exist_ok=True)
    for nome, df in [('copertura', cop), ('scarti', pd.DataFrame(stats)),
                     ('outlier', fuori), ('lacune', mancanti)]:
        df.to_csv(output / f'riscontro_{nome}.csv', index=False, date_format=DATA,
                  float_format='%.10g')
    print(f"File assenti {len(assenti)}. Coppie valide {totale['abbinate']}/{totale['attese']}. "
          f"Barre con scarti OHLC oltre 50 pb {totale['barre_ohlc_oltre_50bp']}.")
    return cop, pd.DataFrame(stats), fuori, mancanti


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, default=Path(__file__).resolve().parent)
    p.add_argument('--parziale', action='store_true')
    a = p.parse_args()
    verifica(a.root, a.parziale)
