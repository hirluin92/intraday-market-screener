"""Verifiche secondarie definite in satelliti.md. Nessuna selezione di regole."""
import argparse
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pandas as pd

AZIONI = ('AAPL', 'AMD', 'AMZN', 'NVDA', 'TSLA')
SETTORI = ('XLK', 'XLF', 'XLE', 'XLV', 'XLY', 'XLP', 'XLU', 'XLI', 'XLB', 'XLRE', 'XLC')
OHLCV = ['open', 'high', 'low', 'close', 'volume']
METRICHE = ['lordo', 'netto', 'stress']
FASI = {
    'sviluppo': (2020, 2022), 'verifica': (2023, 2024), 'confronto': (2025, 2026),
    '2025': (2025, 2025), '2026': (2026, 2026), 'totale': (2020, 2026),
}
CAMPI = ['data', 'variante', 'strumento', 'lato', 'decisione', 'ingresso', 'uscita',
         'prezzo_in', 'prezzo_out', *METRICHE]


def calendario(path):
    frame = pd.read_csv(path)
    d = pd.to_datetime(frame.date, utc=True)
    inizio = pd.to_datetime(frame.market_open, utc=True)
    fine = pd.to_datetime(frame.market_close, utc=True)
    durata = (fine - inizio) / pd.Timedelta(minutes=1)
    if (not d.is_monotonic_increasing or d.duplicated().any()
            or not durata.isin([390, 210]).all()
            or not (inizio.dt.tz_convert('America/New_York').dt.strftime('%H:%M') == '09:30').all()
            or not inizio.dt.normalize().equals(d)
            or str(d.iloc[0].date()) != '2020-01-02' or str(d.iloc[-1].date()) != '2026-12-28'):
        raise ValueError('Calendario di seduta inatteso')
    return pd.DataFrame({'inizio': inizio, 'intera': durata == 390, 'data': d.dt.strftime('%Y-%m-%d')})


def griglia(df, cal, minuti):
    """Solo le barre necessarie. Non si prolunga né interpola alcun prezzo."""
    if not df.index.is_unique:
        raise ValueError('Più barre con lo stesso orario')
    orari = pd.DatetimeIndex(cal.inizio.repeat(len(minuti))) + pd.to_timedelta(
        np.tile(minuti, len(cal)), unit='min')
    chiavi = df.reindex(orari)
    return {col: chiavi[col].to_numpy(dtype=float).reshape(len(cal), -1) for col in df.columns}


def leggi_azione(archivio, simbolo, cal):
    frames = []
    for cartella in ['clean', 'dicembre-riservato']:
        with archivio.open(f'{cartella}/{simbolo}.csv') as stream:
            df = pd.read_csv(stream, usecols=['timestamp', 'symbol', *OHLCV, 'vwap'])
        if not (df.pop('symbol') == simbolo).all():
            raise ValueError(f'Simbolo errato nel file di {simbolo}')
        df.index = pd.to_datetime(df.pop('timestamp'), utc=True, format='ISO8601')
        frames.append(df)
    # 0..59 per le decisioni, fino al 61 incluso per gli ingressi.
    return griglia(pd.concat(frames), cal, [*range(62), 329, 360, 389])


def leggi_settore(cartella, simbolo, cal, parziale):
    frames = []
    for anno in range(2020, 2027):
        path = cartella / f'{simbolo}_{anno}.csv'
        if not path.exists() and parziale:
            continue
        df = pd.read_csv(path, header=None, names=['timestamp', *OHLCV])
        df.index = pd.to_datetime(df.pop('timestamp'), utc=True)
        if not (df.index.year == anno).all():
            raise ValueError(f'Anno errato in {path}')
        frames.append(df)
    if not frames:
        return np.full((len(cal), 4), np.nan)
    bars = griglia(pd.concat(frames), cal, [0, 300, 360])
    return np.column_stack((bars['open'][:, 0], bars['close'][:, 1],
                            bars['open'][:, 2], bars['close'][:, 2]))


def calcola(ingresso, uscita, segno):
    rapporto = uscita / ingresso
    lordo = segno * 1000 * (rapporto - 1)
    scambiato = 1000 * (1 + rapporto)
    return lordo, lordo - .70 - .0001 * scambiato, lordo - 2 - .0003 * scambiato


def orario(minuti):
    h, m = divmod(570 + int(minuti), 60)
    return f'{h:02d}:{m:02d}'


def valido(x):
    return np.isfinite(x) & (x > 0)


def orb(simbolo, b, cal, minuti):
    o, h, l, c, v, w = [b[k] for k in (*OHLCV, 'vwap')]
    intatta = (valido(o) & valido(h) & valido(l) & valido(c) & (h >= np.maximum(o, c))
               & (l <= np.minimum(o, c)))
    prefisso = np.logical_and.accumulate(intatta[:, :60], axis=1)
    limite_h = h[:, :minuti].max(axis=1, keepdims=True)
    limite_l = l[:, :minuti].min(axis=1, keepdims=True)
    dopo = c[:, minuti:60]
    direzioni = np.where(dopo > limite_h, 1, np.where(dopo < limite_l, -1, 0))
    direzioni *= prefisso[:, minuti:60]
    indice = np.arange(len(cal))
    prima = np.argmax(direzioni != 0, axis=1)
    segno = direzioni[indice, prima]
    j = minuti + prima
    prezzo_in = o[indice, j + 2]
    prezzo_out = o[:, -2]  # 15.30
    controvalore = np.where(valido(v[:, :minuti]) & valido(w[:, :minuti]),
                            v[:, :minuti] * w[:, :minuti], np.nan).sum(axis=1)
    mediana = pd.Series(controvalore).shift(1).rolling(20, min_periods=20).median().to_numpy()
    operazioni, copertura = [], []
    for filtro in [False, True]:
        variante = f'orb{minuti}' + ('_volume' if filtro else '')
        for i, giorno in enumerate(cal.data):
            if not cal.intera.iat[i]:
                stato = 'abbreviata'
            elif filtro and not valido(mediana[i]):
                stato = 'storico_volume_insufficiente'
            elif filtro and not valido(controvalore[i]):
                stato = 'volume_mancante'
            elif filtro and controvalore[i] < 1.5 * mediana[i]:
                stato = 'volume_sotto_soglia'
            elif not segno[i]:
                stato = 'nessuna_rottura' if prefisso[i, -1] else 'lacuna_prima_del_segnale'
            elif not valido(prezzo_in[i]) or not valido(prezzo_out[i]):
                stato = 'prezzi_esecuzione_mancanti'
            else:
                stato = 'long' if segno[i] > 0 else 'short'
                operazioni.append([giorno, variante, simbolo, stato, orario(j[i]+1),
                                    orario(j[i]+2), '15:30', prezzo_in[i], prezzo_out[i],
                                    *calcola(prezzo_in[i], prezzo_out[i], segno[i])])
            copertura.append([giorno, variante, simbolo, stato])
    return operazioni, copertura


def ultima(paniere, punti, cal):
    """Ordina con le sole prime due colonne. Valuta poi la coppia sugli ultimi due prezzi."""
    nomi = list(punti)
    n = len(nomi)
    if n < 5:
        raise ValueError('Caricare tutto il paniere anche se alcuni dati mancano')
    x = np.stack(list(punti.values()), axis=1)
    operazioni, copertura, confronti = [], [], []
    for i, giorno in enumerate(cal.data):
        if not cal.intera.iat[i]:
            stato = 'abbreviata'
        elif not valido(x[i, :, :2]).all():
            stato = 'classifica_incompleta'
        else:
            rend = x[i, :, 1] / x[i, :, 0] - 1
            ordine = np.argsort(rend)
            primi, ultimi = ordine[-2:][::-1], ordine[:2]
            if rend[ordine[1]] == rend[ordine[2]] or rend[ordine[-2]] == rend[ordine[-3]]:
                stato = 'parita_al_confine'
            elif not valido(x[i, np.r_[primi, ultimi], 2:]).all():
                stato = 'prezzi_esecuzione_mancanti'
            else:
                stato = 'confronto_completo'
                medie = []
                for gruppo, posizioni in [('primi2', primi), ('ultimi2', ultimi)]:
                    importi = []
                    for j in posizioni:
                        ingresso, uscita = x[i, j, 2:]
                        importi.append(calcola(ingresso, uscita, 1))
                        operazioni.append([giorno, gruppo, nomi[j], 'long', '15:00', '15:30',
                                            '16:00', ingresso, uscita, *importi[-1], paniere, rend[j]])
                    medie.append(np.mean(importi, axis=0))
                confronti.append([giorno, paniere, *(medie[0] - medie[1])])
        copertura.append([giorno, 'ultima', paniere, stato])
    return operazioni, copertura, confronti


def fasi(df):
    anno = df.data.str[:4].astype(int)
    for fase, (a, b) in FASI.items():
        yield fase, df.loc[anno.between(a, b)]


def riepilogo(df, chiavi):
    righe = []
    for fase, periodo in fasi(df):
        for valori, gruppo in periodo.groupby(chiavi, sort=True):
            righe.append([fase, *valori, gruppo.data.nunique(), len(gruppo),
                          *gruppo[METRICHE].sum(), *gruppo[METRICHE].mean()])
    return pd.DataFrame(righe, columns=['periodo', *chiavi, 'giorni', 'operazioni',
                        *[m+'_totale' for m in METRICHE], *[m+'_medio' for m in METRICHE]])


def esegui(archivio, chunks, file_calendario, output, parziale=False):
    cal = calendario(file_calendario)
    rotture, copertura, titoli = [], [], {}
    with ZipFile(archivio) as zipfile:
        for s in ('SPY', *AZIONI):
            b = leggi_azione(zipfile, s, cal)
            for minuti in [5, 15]:
                trades, qa = orb(s, b, cal, minuti)
                rotture.extend(trades)
                copertura.extend(qa)
            if s in AZIONI:
                titoli[s] = np.column_stack((b['open'][:, 0], b['close'][:, -3],
                                             b['open'][:, -2], b['close'][:, -1]))
    settori = {s: leggi_settore(chunks, s, cal, parziale) for s in SETTORI}
    chiusure, confronti = [], []
    for nome, paniere in [('azioni', titoli), ('settori', settori)]:
        trades, qa, diff = ultima(nome, paniere, cal)
        chiusure.extend(trades)
        copertura.extend(qa)
        confronti.extend(diff)
    rotture = pd.DataFrame(rotture, columns=CAMPI)
    chiusure = pd.DataFrame(chiusure, columns=CAMPI + ['paniere', 'rendimento_alle_15'])
    confronti = pd.DataFrame(confronti, columns=['data', 'paniere', *METRICHE])
    verifica = pd.DataFrame(copertura, columns=['data', 'variante', 'strumento', 'stato'])
    assert len(verifica) == len(cal) * 26
    assert len(chiusure) == 4 * len(confronti)
    assert not rotture.duplicated(['data', 'strumento', 'variante']).any()
    assert not chiusure.duplicated(['data', 'paniere', 'strumento']).any()
    # Secondo calcolo dai prezzi delle singole operazioni, incluse le vendite.
    for registro in [rotture, chiusure]:
        azioni = 1000 / registro.prezzo_in
        valore = azioni * registro.prezzo_out
        lordo = (valore - 1000) * np.where(registro.lato == 'long', 1, -1)
        np.testing.assert_allclose(lordo, registro.lordo, atol=1e-10)
        np.testing.assert_allclose(lordo - .70 - .0001 * (1000 + valore), registro.netto, atol=1e-10)
        np.testing.assert_allclose(lordo - 2 - .0003 * (1000 + valore), registro.stress, atol=1e-10)
    # Il filtro deve poter escludere un'operazione senza spostarne il segnale.
    filtrate = rotture.loc[rotture.variante.str.endswith('_volume')].copy()
    filtrate.variante = filtrate.variante.str.replace('_volume', '')
    assert len(rotture.merge(filtrate)) == len(filtrate)
    aggregati = chiusure.groupby(['paniere', 'data', 'variante']).netto.mean().unstack()
    scarti = confronti.set_index(['paniere', 'data']).sort_index()
    np.testing.assert_allclose(aggregati.primi2 - aggregati.ultimi2, scarti.netto, atol=1e-10)
    output.mkdir(parents=True, exist_ok=True)

    def salva(df, nome):
        df.to_csv(output / (nome + '.csv'), index=False, float_format='%.10f')

    salva(verifica.loc[verifica.stato.isin(['lacuna_prima_del_segnale', 'volume_mancante',
          'prezzi_esecuzione_mancanti', 'parita_al_confine', 'classifica_incompleta'])],
          'esclusioni_dati')
    salva(rotture, 'operazioni_orb')
    salva(chiusure, 'operazioni_ultima')
    salva(confronti, 'confronto_ultima')
    salva(riepilogo(rotture, ['variante', 'strumento', 'lato']), 'riepilogo_orb')
    salva(riepilogo(rotture, ['variante', 'lato']), 'riepilogo_orb_insieme')
    salva(riepilogo(chiusure, ['paniere', 'variante']), 'riepilogo_ultima')
    salva(riepilogo(confronti, ['paniere']).drop(columns='operazioni'), 'riepilogo_scarti')
    salva(pd.concat([g.groupby(['variante', 'strumento', 'stato']).size()
          .rename('sedute').reset_index().assign(periodo=f) for f, g in fasi(verifica)]), 'copertura')
    print(f'{len(rotture)} operazioni ORB in totale tra le varianti e direzioni')
    print('Sedute appaiate per paniere', confronti.groupby('paniere').size().to_dict())
    if parziale:
        print('Prova tecnica, file annuali mancanti ammessi.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--zip', type=Path, default=Path('../Alpaca-SIP-2020-2026.zip'))
    parser.add_argument('--chunks', type=Path, default=Path('chunks'))
    parser.add_argument('--calendario', type=Path, default=Path('calendario.csv'))
    parser.add_argument('--output', type=Path, default=Path('esiti/satelliti'))
    parser.add_argument('--parziale', action='store_true')
    args = parser.parse_args()
    esegui(args.zip, args.chunks, args.calendario, args.output, args.parziale)
