"""Segnali giornalieri riferiti alla data di esecuzione. Vedi giornaliere.md."""
import numpy as np
import pandas as pd


SETTORI = {
    "tecnologia": "XLK", "comunicazione": "XLC", "discrezionali": "XLY",
    "finanza": "XLF", "salute": "XLV", "energia": "XLE", "difensivi": "XLP",
    "industria": "XLI", "materiali": "XLB", "servizi_pubblici": "XLU",
    "immobiliare": "XLRE",
}


def _prezzi(panel):
    date = next(iter(panel.values())).index
    if not (isinstance(date, pd.DatetimeIndex) and date.is_monotonic_increasing
            and date.is_unique and not date.hasnans and date.normalize().is_unique):
        raise ValueError("Il calendario richiede una riga per seduta, in ordine crescente")
    if any(not date.equals(t.index) for t in panel.values()):
        raise ValueError("Allineare tutti i simboli al calendario prima del calcolo")
    dati = [pd.DataFrame({s: t[k] for s, t in panel.items()}, dtype=float)
            for k in ("open", "high", "low", "close", "volume")]
    o, h, l, c, v = dati
    ok = ((l > 0) & (v > 0) & (h >= o) & (h >= c) & (l <= o) & (l <= c)
          & np.isfinite(h) & np.isfinite(v))
    return [x.where(ok) for x in dati]


def _posizioni(r, posti):
    """I pari merito occupano tutti i loro posti. Serve la rosa completa."""
    intero = r.notna().all(axis=1)
    alto = r.rank(axis=1, ascending=False, method="max") <= posti
    basso = r.rank(axis=1, ascending=True, method="max") <= posti
    return ((alto & (r > 0)).mul(intero, axis=0),
            (basso & (r < 0)).mul(intero, axis=0))


def _residuo(r, altri):
    """Retta su 60 coppie precedenti. Lo scarto è noto alla chiusura."""
    x, y = r["SPY"], r[altri]
    mx, my = x.shift().rolling(60).mean(), y.shift().rolling(60).mean()
    vx, vy = x.shift().rolling(60).var(), y.shift().rolling(60).var()
    cov = y.shift().rolling(60).cov(x.shift())
    beta = cov.div(vx.where(vx > 1e-16), axis=0)
    residuo = y - my - beta.mul(x - mx, axis=0)
    var = (vy - beta * cov) * (59 / 58)
    return residuo, np.sqrt(var.where(var > 1e-16))


def signals(panel, gruppi):
    """Restituisce {(simbolo, id_regola): vettore int8 con un valore per seduta}.

    La riga t dipende dalle barre fino a t-1 e dal giorno della settimana di t.
    Il simulatore verifica i prezzi per l'esecuzione, separatamente.
    """
    if not panel:
        return {}
    o, h, l, c, v = _prezzi(panel)
    out = {}

    def add(nome, acquisto, vendita, calendario=False):
        lato = (acquisto.astype("int8") - vendita.astype("int8"))
        if calendario:
            # La ricorrenza è già espressa sulle date di esecuzione.
            lato = lato.where(c.shift().notna(), 0)
        else:
            lato = lato.where(c[lato.columns].notna(), 0).shift(1, fill_value=0)
        for simbolo in lato:
            out[simbolo, nome] = lato[simbolo].to_numpy(dtype=np.int8, copy=True)

    p = c.shift()
    tr = np.maximum(h, p) - np.minimum(l, p)
    atr = tr.shift().rolling(20).mean()
    atr = atr.where(atr > 0)
    body, width = c - o, h - l
    r = c / p - 1
    r5, r20 = c / c.shift(5) - 1, c / c.shift(20) - 1
    m20, m50 = c.rolling(20).mean(), c.rolling(50).mean()
    m100, m200 = c.rolling(100).mean(), c.rolling(200).mean()

    add("g_trend50", (c > m50) & (m50 > m50.shift(10)),
        (c < m50) & (m50 < m50.shift(10)))
    add("g_momentum_12_1", c.shift(21) > c.shift(252), c.shift(21) < c.shift(252))
    add("g_canale20", c > h.shift().rolling(20).max(), c < l.shift().rolling(20).min())
    add("g_spinta5", c - c.shift(5) >= 1.5 * atr, c - c.shift(5) <= -1.5 * atr)
    add("g_pullback", (m20 > m100) & (p >= m20.shift()) & (c < m20),
        (m20 < m100) & (p <= m20.shift()) & (c > m20))
    d = c - p
    denom = d.abs().rolling(2).sum()
    rsi = 100 * d.clip(lower=0).rolling(2).sum() / denom.where(denom > 0)
    add("g_rsi2", (c > m200) & (rsi < 10), (c < m200) & (rsi > 90))
    add("g_inversione3", d.rolling(3).max() < 0, d.rolling(3).min() > 0)
    hist = r.shift().rolling(60)
    mu, sd = hist.mean(), hist.std()
    add("g_eccesso", r < mu - 2 * sd, r > mu + 2 * sd)
    hi, lo = h.shift().rolling(10).max(), l.shift().rolling(10).min()
    add("g_falsa_rottura", (l < lo) & (c > lo) & (h <= hi),
        (h > hi) & (c < hi) & (l >= lo))
    sd20 = c.rolling(20).std()
    add("g_banda20", c < m20 - 2 * sd20, c > m20 + 2 * sd20)
    add("g_gap_tiene", (o - p >= .35 * atr) & (l > p) & (body > 0),
        (o - p <= -.35 * atr) & (h < p) & (body < 0))
    add("g_gap_fallito", (o - p <= -.35 * atr) & (c > p),
        (o - p >= .35 * atr) & (c < p))
    add("g_coda", (width >= .70 * atr) & (np.minimum(o, c) - l >= .60 * width),
        (width >= .70 * atr) & (h - np.maximum(o, c) >= .60 * width))
    ampio = width >= 1.5 * atr
    add("g_espansione", ampio & (body > 0) & (h - c <= .20 * width),
        ampio & (body < 0) & (c - l <= .20 * width))
    stretto = (width > 0) & (width < width.shift().rolling(6).min())
    add("g_stretta7", stretto & (h - c <= width / 3), stretto & (c - l <= width / 3))
    interna = (h.shift() < h.shift(2)) & (l.shift() > l.shift(2))
    add("g_interna", interna & (c > h.shift()), interna & (c < l.shift()))
    volume = v >= 1.5 * v.shift().rolling(20).median()
    add("g_volume", volume & (body >= .30 * atr), volume & (body <= -.30 * atr))
    notte, giorno = (np.log(x).rolling(20).sum() for x in (o / p, c / o))
    add("g_overnight", (notte > 0) & (giorno < 0), (notte < 0) & (giorno > 0))

    def frequenza(segno):
        a = segno.astype(float).where(body.notna())
        conteggio = a.rolling(20).sum()
        # Lo shift è interno al gruppo del giorno della settimana.
        sett = a.groupby(a.index.dayofweek).transform(lambda x: x.shift().rolling(12).sum())
        return conteggio, sett

    su, su_sett = frequenza(body > 0)
    giu, giu_sett = frequenza(body < 0)
    add("g_inerzia", su >= 13, giu >= 13)
    add("g_settimana", su_sett >= 8, giu_sett >= 8, calendario=True)

    if "SPY" in panel and len(panel) > 1:
        altri = [s for s in panel if s != "SPY"]
        add("g_divergenza_spy", (r[altri] >= .005).mul(r["SPY"] <= -.005, axis=0),
            (r[altri] <= -.005).mul(r["SPY"] >= .005, axis=0))
        res, sigma = _residuo(r, altri)
        add("g_residuo_spy", res > 1.5 * sigma, res < -1.5 * sigma)

    etf = gruppi.get("settore", "").split()
    if len(etf) >= 6 and set(etf).issubset(panel):
        add("g_leader_settori", *_posizioni(r20[etf], 3))
    for gruppo, benchmark in SETTORI.items():
        nomi = gruppi.get(gruppo, "").split()
        presenti = [s for s in nomi if s in panel]
        if presenti and benchmark in panel:
            base = r5[benchmark]
            scarto = r5[presenti].sub(base, axis=0)
            add("g_ritardo_settore", (scarto <= -.02).mul(base >= .01, axis=0),
                (scarto >= .02).mul(base <= -.01, axis=0))
        if len(nomi) < 2 or not set(nomi).issubset(panel):
            continue
        add("g_titolo_guida", *_posizioni(r20[nomi], 1))
        z = r[nomi]
        validi = z.notna().all(axis=1)
        soglia = .75 * (len(nomi) - 1)
        # Nel caso di acquisto il titolo scende ed è già escluso dal conto dei rialzi.
        add("g_ampiezza_settore",
            (z < 0).mul(validi & ((z > 0).sum(axis=1) >= soglia), axis=0),
            (z > 0).mul(validi & ((z < 0).sum(axis=1) >= soglia), axis=0))
    return out
