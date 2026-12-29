"""Segnali tra strumenti, calcolati alla chiusura di ciascuna barra di 30 minuti.

Il simulatore applica il calendario di seduta, il ritardo e il limite di un
ingresso. Qui ogni direzione riguarda soltanto lo strumento da negoziare.
"""
import numpy as np


INDICI = ("SPY", "QQQ", "IWM", "DIA")
SETTORI = ("XLK", "XLF", "XLE", "XLV", "XLY", "XLP", "XLU", "XLI", "XLB", "XLRE", "XLC")
AZIONI = {"AMD": "XLK", "NVDA": "XLK", "AAPL": "XLK", "AMZN": "XLY", "TSLA": "XLY"}


def _rendimento(fine, inizio):
    ok = np.isfinite(fine) & (fine > 0) & np.isfinite(inizio) & (inizio > 0)
    return 100 * (np.divide(fine, inizio, out=np.full(fine.shape, np.nan), where=ok) - 1)


def _beta(x, y, finestra=40):
    """Residuo corrente su SPY e deviazione dei residui storici, in punti %."""
    errore = np.full_like(y, np.nan, dtype=float)
    sigma = errore.copy()
    if len(x) <= finestra:
        return errore, sigma
    # La finestra che finisce ieri viene usata per l'osservazione odierna.
    def storico(a):
        return np.lib.stride_tricks.sliding_window_view(a[:-1], finestra)

    xx, yy = storico(x), storico(y)
    mx, my = xx.mean(axis=1), yy.mean(axis=1)
    xx, yy = xx - mx[:, None], yy - my[:, None]
    ss = (xx * xx).sum(axis=1)
    b = np.divide((xx * yy).sum(axis=1), ss, out=np.full_like(ss, np.nan), where=ss > 1e-12)
    sigma[finestra:] = np.sqrt(((yy - b[:, None] * xx) ** 2).sum(axis=1) / (finestra - 2))
    errore[finestra:] = y[finestra:] - my - b * (x[finestra:] - mx)
    return errore, sigma


def _classifica(a, minimo, posti):
    """Mediana ed estremi per giorno. Pari merito ammessi solo se c'è posto per tutti."""
    n = np.isfinite(a).sum(axis=0)
    med = np.full(a.shape[1], np.nan)
    ok = n >= minimo
    med[ok] = np.nanmedian(a[:, ok], axis=0)
    # Per ogni titolo conta quanti, incluso il titolo stesso, lo eguagliano o superano.
    alti = (a[None, :, :] >= a[:, None, :]).sum(axis=1) <= posti
    bassi = (a[None, :, :] <= a[:, None, :]).sum(axis=1) <= posti
    validi = np.isfinite(a) & ok
    return med, alti & validi, bassi & validi


def _verso(lungo, corto):
    return np.where(lungo, 1, np.where(corto, -1, 0)).astype(np.int8)


def signals(panel):
    """Restituisce solo i confronti applicabili ai simboli presenti."""
    if not panel:
        return {}
    date = np.asarray(next(iter(panel.values()))["dates"])
    if date.ndim != 1 or np.isnat(date).any() or np.any(date[1:] <= date[:-1]):
        raise ValueError("Le sedute devono essere distinte e in ordine crescente")
    forma = (len(date), 13)
    r, gap = {}, {}
    for s, d in panel.items():
        o, c = np.asarray(d["open"], dtype=float), np.asarray(d["close"], dtype=float)
        if o.shape != forma or c.shape != forma or not np.array_equal(date, d["dates"]):
            raise ValueError(f"{s} non allineato al calendario comune di 13 barre")
        # Rendimento dall'apertura. La colonna j è disponibile solo a fine barra j.
        r[s] = _rendimento(c[:, :6], o[:, :1]).T
        gap[s] = np.full(len(date), np.nan)
        gap[s][1:] = _rendimento(o[1:, 0], c[:-1, 12])

    out = {}

    def registra(nome, s, j, lato):
        gruppo = out.setdefault("rel_" + nome, {})
        if s not in gruppo:
            gruppo[s] = np.zeros(forma, dtype=np.int8)
        gruppo[s][:, j] = np.where(np.isfinite(r[s][j]), lato, 0)

    indici = [s for s in INDICI if s in r]
    settori = [s for s in SETTORI if s in r]
    azioni = [s for s in AZIONI if s in r]
    if "SPY" in r:
        m = r["SPY"]
        for s in indici[1:] + settori + azioni:
            a = r[s]
            registra("contro_spy", s, 1, _verso(
                (a[1] >= 0.25) & (m[1] <= -0.25), (a[1] <= -0.25) & (m[1] >= 0.25)))

            delta = a - m
            iniziale = np.abs(delta[1])
            proiezione = np.sign(delta[1]) * delta
            for j in range(2, 6):
                incrocio = ((iniziale >= 0.60) & (proiezione[j-1] > iniziale / 2)
                            & (proiezione[j] <= iniziale / 2) & (proiezione[j] > 0))
                registra("rientro_spy", s, j, np.where(incrocio, -np.sign(delta[1]), 0))

            err, sd = _beta(m[3], a[3])
            soglia = 1.5 * np.maximum(sd, 0.15)
            registra("impulso_beta", s, 3, _verso(err >= soglia, err <= -soglia))

            g = gap[s] - gap["SPY"]
            resta = np.abs(delta[0]) < np.abs(g)
            registra("gap_divergente", s, 0, _verso(
                resta & (g <= -0.75) & (delta[0] >= 0.25),
                resta & (g >= 0.75) & (delta[0] <= -0.25)))

        for s in azioni:
            if AZIONI[s] in r:
                etf = r[AZIONI[s]][2]
                vicino = np.abs(r[s][2] - m[2]) <= 0.20
                registra("scia_settore", s, 2, _verso(
                    vicino & (etf > 0) & (etf - m[2] >= 0.35),
                    vicino & (etf < 0) & (etf - m[2] <= -0.35)))

    if len(settori) >= 8:
        prima = np.stack([r[s][1] for s in settori])
        dopo = np.stack([r[s][5] for s in settori])
        med1, top1, fondo1 = _classifica(prima, 8, 1)
        med5, top5, fondo5 = _classifica(dopo, 8, 2)
        for i, s in enumerate(settori):
            if "SPY" in r:
                registra("settore_guida", s, 1, _verso(
                    top1[i] & (prima[i] - med1 >= 0.35) & (prima[i] >= 0.4) & (m[1] > 0),
                    fondo1[i] & (prima[i] - med1 <= -0.35) & (prima[i] <= -0.4) & (m[1] < 0)))
            registra("rotazione_settori", s, 5, _verso(
                (prima[i] < med1) & top5[i] & (dopo[i] - med5 >= 0.25),
                (prima[i] > med1) & fondo5[i] & (dopo[i] - med5 <= -0.25)))

        if "SPY" in r:
            v = np.stack([r[s][3] for s in settori])
            n = np.isfinite(v).sum(axis=0)
            registra("diffusione_settori", "SPY", 3, _verso(
                (n >= 8) & (m[3] <= -0.05) & ((v > 0).sum(axis=0) >= 0.60 * n),
                (n >= 8) & (m[3] >= 0.05) & ((v < 0).sum(axis=0) >= 0.60 * n)))

    def media(nomi, minimo):
        presenti = [r[s][2] for s in nomi if s in r]
        if len(presenti) < minimo:
            return None
        n = np.isfinite(presenti).sum(axis=0)
        return np.divide(np.nansum(presenti, axis=0), n, out=np.full(n.shape, np.nan), where=n >= minimo)

    cic, dif = media(("XLY", "XLI", "XLF", "XLB"), 3), media(("XLV", "XLP", "XLU"), 2)
    if cic is not None and dif is not None:
        for s in indici:
            piatto = np.abs(r[s][2]) <= 0.25
            registra("ciclici_difensivi", s, 2, _verso(
                piatto & (cic - dif >= 0.30), piatto & (cic - dif <= -0.30)))

    if len(indici) == 4:
        for s in indici:
            altri = np.stack([r[t][1] for t in indici if t != s])
            minimo, massimo = altri.min(axis=0), altri.max(axis=0)
            registra("ritardo_indici", s, 1, _verso(
                (minimo >= 0.20) & (minimo - r[s][1] >= 0.25),
                (massimo <= -0.20) & (massimo - r[s][1] <= -0.25)))

    if len(azioni) >= 4:
        a = np.stack([r[s][3] for s in azioni])
        med, primo, ultimo = _classifica(a, 4, 1)
        for i, s in enumerate(azioni):
            variazione = r[s][3] - r[s][2]
            registra("estremi_azioni", s, 3, _verso(
                ultimo[i] & (a[i] - med <= -1) & (variazione >= 0.20),
                primo[i] & (a[i] - med >= 1) & (variazione <= -0.20)))
        if "QQQ" in r:
            v = np.stack([r[s][4] for s in azioni])
            piatto = np.abs(r["QQQ"][4]) <= 0.25
            registra("diffusione_azioni", "QQQ", 4, _verso(
                piatto & ((v >= 0.20).sum(axis=0) >= 4), piatto & ((v <= -0.20).sum(axis=0) >= 4)))

    if {"QQQ", "DIA", "TLT"} <= r.keys():
        vantaggio = r["QQQ"][1] - r["DIA"][1]
        for s in ("QQQ", "XLK"):
            if s in r:
                registra("tassi_crescita", s, 1, _verso(
                    (r["TLT"][1] >= 0.20) & (vantaggio >= 0.20),
                    (r["TLT"][1] <= -0.20) & (vantaggio <= -0.20)))

    if {"GLD", "TLT", "SPY"} <= r.keys():
        for s in ("TLT", "GLD"):
            registra("doppio_rifugio", s, 2, _verso(
                (r["GLD"][2] >= 0.20) & (r["TLT"][2] >= 0.20) & (m[2] <= -0.20),
                (r["GLD"][2] <= -0.20) & (r["TLT"][2] <= -0.20) & (m[2] >= 0.20)))
    return out
