"""Due filtri per g_overnight. Uso: python modelli.py --root . --output esiti"""
from pathlib import Path
import argparse
import json

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree


AZIONI = ('tecnologia', 'comunicazione', 'discrezionali', 'finanza', 'salute',
          'energia', 'difensivi', 'industria', 'materiali', 'servizi_pubblici',
          'immobiliare')
OHLCV = ['open', 'high', 'low', 'close', 'volume']
VAR = ['notte20', 'giorno20', 'movimento5', 'ieri', 'volatilita20', 'ampiezza',
       'volume_relativo']
LAMBDA = .10
K = 100
PERIODI = [(2022, 2023, 2024), (2024, 2025, 2026)]


def universi(gruppi, nuovi):
    prima = [s for categoria in AZIONI for s in gruppi[categoria].split()]
    dopo = [s for lista in nuovi.values() for s in lista.split()]
    if len(set(prima)) != 65 or len(prima) != 65 or len(set(dopo)) != 36 or len(dopo) != 36:
        raise ValueError('Attese 65 azioni di sviluppo e 36 nuove distinte')
    if set(dopo).intersection(' '.join(gruppi.values()).split()):
        raise ValueError('I nuovi titoli devono essere esclusi dalla rosa originale')
    return sorted(prima), sorted(dopo)


def osservazioni(df, simbolo, addestramento):
    """Le righe sono datate sulla seduta prevista per l'esecuzione."""
    if not df.index.is_unique or not df.index.is_monotonic_increasing:
        raise ValueError('Calendario non valido per ' + simbolo)
    x = df[OHLCV].astype(float)
    ok = (np.isfinite(x).all(axis=1) & (x.volume > 0) & (x.low > 0)
          & x.close.between(x.low, x.high) & x.open.between(x.low, x.high))
    x = x.where(ok)
    p = x.close.shift()
    notte, giorno = np.log(x.open / p), np.log(x.close / x.open)
    stima = pd.DataFrame({
        'notte20': notte.rolling(20).sum(),
        'giorno20': giorno.rolling(20).sum(),
        'movimento5': np.log(x.close / x.close.shift(5)),
        'ieri': giorno,
        'volatilita20': np.log(x.close / p).rolling(20).std(),
        'ampiezza': np.log(x.high / x.low),
        'volume_relativo': np.log(x.volume / x.volume.rolling(20).median()),
    }).shift(1)
    # Il filtro cronologico non controlla il prezzo della seduta di esecuzione.
    z = stima.loc[(stima.notte20 > 0) & (stima.giorno20 < 0)].copy()
    if addestramento:
        rapporto = x.close / x.open
        z['netto'] = 1000. * (rapporto - 1.) - .70 - .10 * (1. + rapporto)
    z.insert(0, 'symbol', simbolo)
    return z.rename_axis('data').reset_index()


def leggi(root, calendario, simboli, addestramento):
    blocchi = []
    for s in simboli:
        x = pd.read_csv(root / 'ref' / f'{s}_split.csv', parse_dates=['date'], index_col='date')
        if not x.index.is_unique or not x.index.is_monotonic_increasing or not x.index.isin(calendario).all():
            raise ValueError(f'Calendario sorgente non valido per {s}')
        if addestramento:
            # L'ultimo modello non usa neppure per etichette le sedute dal 2025.
            date = calendario[calendario.year <= max(fine for fine, _, _ in PERIODI)]
        else:
            date = calendario
        blocchi.append(osservazioni(x.reindex(date), s, addestramento))
    return pd.concat(blocchi, ignore_index=True).sort_values(['data', 'symbol'], ignore_index=True)


def vicinato(x, z):
    """Indici dei 100 vicini, con righe di x già in ordine data-simbolo."""
    if len(x) < K:
        return np.empty((len(z), 0), dtype=int)
    if len(x) == K:
        return np.tile(np.arange(K), (len(z), 1))
    dist, indici = cKDTree(x).query(z, k=K + 1)
    # Quando un pari merito supera il confine si ricalcola l'ordine completo
    # per quel solo vettore. L'ordinamento stabile assegna priorità alle prime righe.
    for i in np.flatnonzero(dist[:, K - 1] == dist[:, K]):
        d2 = ((x - z[i]) ** 2).sum(axis=1)
        indici[i, :K] = np.argsort(d2, kind='stable')[:K]
    return indici[:, :K]


def dimensione_mediana(valori, vicini):
    codici, _ = pd.factorize(valori)
    ordinati = np.sort(codici[vicini], axis=1)
    return float(np.median(1 + np.count_nonzero(np.diff(ordinati, axis=1), axis=1)))


def stima_periodo(sviluppo, nuovi, fine, inizio, ultimo):
    if not fine < inizio <= ultimo or set(sviluppo.symbol) & set(nuovi.symbol):
        raise ValueError('Periodi o universi sovrapposti')
    tr = sviluppo.loc[sviluppo.data.dt.year <= fine].sort_values(['data', 'symbol'])
    pr = nuovi.loc[nuovi.data.dt.year.between(inizio, ultimo)].sort_values(['data', 'symbol'])
    if tr.duplicated(['data', 'symbol']).any() or pr.duplicated(['data', 'symbol']).any():
        raise ValueError('Segnali duplicati per la stessa data e lo stesso simbolo')
    validi = np.isfinite(tr[VAR + ['netto']].to_numpy()).all(axis=1)
    segnali = len(tr)
    tr = tr.loc[validi]
    usa = np.isfinite(pr[VAR].to_numpy()).all(axis=1)
    risultato = pr[['data', 'symbol']].copy()
    risultato['ridge'] = np.nan
    risultato['vicini'] = np.nan
    diagnosi = dict(fine_training=fine, anno_inizio=inizio, anno_fine=ultimo,
                    segnali_training=segnali, n_training=len(tr),
                    prima_data_training=tr.data.min(), ultima_data_training=tr.data.max(),
                    titoli_training=tr.symbol.nunique(), sedute_training=tr.data.nunique(),
                    segnali_nuovi=len(pr), titoli_nuovi=pr.symbol.nunique(),
                    variabili_incomplete=int((~usa).sum()), lambda_ridge=LAMBDA, k=K,
                    n_ridge=0, n_vicini=0, mediana_date_vicini=np.nan,
                    mediana_titoli_vicini=np.nan)
    if tr.empty:
        return risultato, diagnosi
    x = tr[VAR].to_numpy(float)
    y = tr.netto.to_numpy(float)
    media, scala = x.mean(axis=0), x.std(axis=0)
    scala[np.ptp(x, axis=0) == 0] = 1.
    x = (x - media) / scala
    z = (pr.loc[usa, VAR].to_numpy(float) - media) / scala
    # Penalizzazione sul quadrato dei coefficienti, con MSE e intercetta libera.
    beta = np.linalg.solve(x.T @ x + LAMBDA * len(tr) * np.eye(len(VAR)), x.T @ (y - y.mean()))
    risultato.loc[usa, 'ridge'] = y.mean() + z @ beta
    diagnosi['n_ridge'] = len(z)
    diagnosi['intercetta'] = y.mean()
    for i, nome in enumerate(VAR):
        diagnosi['media_' + nome] = media[i]
        diagnosi['scala_' + nome] = scala[i]
        diagnosi['beta_' + nome] = beta[i]
    if len(z) and len(x) >= K:
        ix = vicinato(x, z)
        risultato.loc[usa, 'vicini'] = y[ix].mean(axis=1)
        diagnosi['n_vicini'] = len(z)
        diagnosi['mediana_date_vicini'] = dimensione_mediana(tr.data, ix)
        diagnosi['mediana_titoli_vicini'] = dimensione_mediana(tr.symbol, ix)
    return risultato, diagnosi


def run(root, output):
    gruppi = json.loads((root / 'gruppi.json').read_text())
    nuovi = json.loads((root / 'nuovi.json').read_text())
    vecchi, futuri = universi(gruppi, nuovi)
    calendario = pd.DatetimeIndex(pd.read_csv(root / 'sedute.csv', parse_dates=['date']).date)
    if (not calendario.is_unique or not calendario.is_monotonic_increasing or calendario.hasnans
            or calendario[0].year != 2016 or calendario[-1] != pd.Timestamp('2026-12-28')):
        raise ValueError('Il calendario di studio atteso è 2016–28 dicembre 2026')
    sviluppo = leggi(root, calendario, vecchi, True)
    applicazione = leggi(root, calendario, futuri, False)
    previsioni, diagnosi = zip(*(stima_periodo(sviluppo, applicazione, *p) for p in PERIODI))
    finale = pd.concat(previsioni, ignore_index=True)
    attesi = applicazione[applicazione.data.dt.year >= 2023][['data', 'symbol']].reset_index(drop=True)
    pd.testing.assert_frame_equal(finale[['data', 'symbol']], attesi)
    output.mkdir(exist_ok=True, parents=True)
    finale.to_csv(output / 'previsioni.csv', index=False, date_format='%Y-%m-%d', na_rep='NaN')
    dettagli = pd.DataFrame(diagnosi)
    dettagli.to_csv(output / 'diagnosi_modelli.csv', index=False, date_format='%Y-%m-%d', na_rep='NaN')
    print(dettagli[['fine_training', 'n_training', 'titoli_training', 'titoli_nuovi',
                    'segnali_nuovi', 'n_ridge', 'n_vicini']].to_string(index=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path('.'))
    parser.add_argument('--output', type=Path, default=Path('esiti'))
    args = parser.parse_args()
    run(args.root, args.output)
