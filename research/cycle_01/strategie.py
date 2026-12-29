"""Trentasei ipotesi intraday su singolo strumento, senza stima dei parametri.

Ogni valore è osservabile alla chiusura della corrispondente barra di 30 minuti.
Il motore esterno seleziona il primo evento negoziabile e gestisce gli ordini.
"""
import numpy as np
import pandas as pd


def _lag_day(x, k=1):
    """Sposta indietro la sorgente di k sedute, senza riporto circolare."""
    out = np.full_like(x, np.nan, dtype=float)
    out[k:] = x[:-k]
    return out


def _lag_bar(x, k=1):
    """Azzera la memoria intraday al cambio di seduta."""
    out = np.full_like(x, np.nan, dtype=float)
    out[:, k:] = x[:, :-k]
    return out


def _previous(x, k, stat, min_count=None):
    """Ogni riga utilizza [i-k, i), separatamente per ogni colonna."""
    window = pd.DataFrame(x).shift(1).rolling(k, min_periods=min_count)
    return getattr(window, stat)().to_numpy()


def signals(d):
    """Restituisce {id: matrice int8 di forma (sedute, 13)}.

    d contiene open, high, low, close, volume in ordine cronologico, già
    allineati all'orario di New York. Eventuali colonne dopo la chiusura
    anticipata restano NaN. Le chiavi dates e symbol sono metadati.
    """
    o, h, l, c, v = (np.asarray(d[k], dtype=float)
                     for k in ("open", "high", "low", "close", "volume"))
    if o.ndim != 2 or o.shape[1] != 13 or any(x.shape != o.shape for x in (h, l, c, v)):
        raise ValueError("Occorrono cinque matrici OHLCV di forma (n, 13)")
    j = np.arange(13)[None, :]
    valid = np.logical_and.reduce([np.isfinite(x) for x in (o, h, l, c, v)])
    valid &= (l > 0) & (v > 0) & (h >= np.maximum(o, c)) & (l <= np.minimum(o, c))
    # Una lacuna interrompe i segnali fino alla seduta successiva.
    missing_afternoon = np.all(np.isnan(c[:, 7:]), axis=1, keepdims=True)
    prefix = np.logical_and.accumulate(valid, axis=1)
    o, h, l, c, v = (np.where(prefix, x, np.nan) for x in (o, h, l, c, v))

    # Le grandezze dell'intera giornata entrano solo con ritardo >= 1 seduta.
    count = prefix.sum(axis=1, keepdims=True)
    whole = (count == 13) | ((count == 7) & missing_afternoon)
    day_o = np.where(whole, o[:, :1], np.nan)
    day_h = np.where(whole, np.fmax.reduce(h, axis=1, keepdims=True), np.nan)
    day_l = np.where(whole, np.fmin.reduce(l, axis=1, keepdims=True), np.nan)
    last = np.take_along_axis(c, np.maximum(count - 1, 0), axis=1)
    day_c = np.where(whole, last, np.nan)
    p, ph, pl, po = map(_lag_day, (day_c, day_h, day_l, day_o))
    tr = np.maximum(day_h, p) - np.minimum(day_l, p)
    a = _previous(tr, 20, "mean")
    eligible = prefix & (a > 0)
    out = {}

    def add(name, long, short, when=True):
        # Anche due segnali opposti simultanei producono zero.
        side = np.asarray(long, dtype=np.int8) - np.asarray(short, dtype=np.int8)
        out[name] = np.where(eligible & when, side, np.int8(0))

    # 1. Direzionalità e reazioni intraday
    start, hi0, lo0 = o[:, :1], h[:, :1], l[:, :1]
    hi1, lo1 = np.maximum(hi0, h[:, 1:2]), np.minimum(lo0, l[:, 1:2])
    displacement, body, width = c - start, c - o, h - l
    prev, prev2 = _lag_bar(c), _lag_bar(c, 2)
    b1, b2 = _lag_bar(body), _lag_bar(body, 2)
    add("impulso30", body >= .25*a, body <= -.25*a, j == 0)
    add("eccesso60", displacement <= -.50*a, displacement >= .50*a, j == 1)
    add("persistenza90",
        (body > 0) & (b1 > 0) & (b2 > 0) & (c > prev) & (prev > prev2),
        (body < 0) & (b1 < 0) & (b2 < 0) & (c < prev) & (prev < prev2),
        (j == 2) & (abs(displacement) >= .30*a))
    add("inversione90",
        (prev - start <= -.35*a) & (c >= (start + prev)/2),
        (prev - start >= .35*a) & (c <= (start + prev)/2), j == 2)
    path = np.cumsum(abs(c - np.where(j == 0, start, prev)), axis=1)
    add("deriva_mezzogiorno", displacement >= .40*a, displacement <= -.40*a,
        (j == 5) & (abs(displacement) >= .75*path))
    max_before = _lag_bar(np.maximum.accumulate(c, axis=1))
    min_before = _lag_bar(np.minimum.accumulate(c, axis=1))
    add("rientro_apertura",
        (min_before <= start - .30*a) & (prev < start) & (c >= start),
        (max_before >= start + .30*a) & (prev > start) & (c <= start))

    # 2. Scarti tra sedute
    gap, mid = start - p, (start + p)/2
    add("gap_spinta", (gap >= .25*a) & (c > start),
        (gap <= -.25*a) & (c < start), j == 0)
    add("gap_meta", (gap <= -.35*a) & (c >= mid) & (c < p),
        (gap >= .35*a) & (c <= mid) & (c > p), j == 0)
    add("gap_chiuso", (gap <= -.20*a) & (c >= p),
        (gap >= .20*a) & (c <= p))
    add("gap_difeso", (gap >= .20*a) & (lo1 > mid) & (c > hi0),
        (gap <= -.20*a) & (hi1 < mid) & (c < lo0), j == 1)
    add("gap_esterno", (start > ph) & (l <= ph) & (c > ph),
        (start < pl) & (h >= pl) & (c < pl), j == 0)
    add("gap_respinto", start < pl, start > ph,
        (j == 0) & (c > pl) & (c < ph))

    # 3. Intervalli di apertura e livelli storici
    add("orb30", c > hi0, c < lo0, j >= 1)
    add("orb60_stretto", c > hi1, c < lo1, (j >= 2) & (hi1 - lo1 <= .50*a))
    add("orb30_falso", prev < lo0, prev > hi0,
        (j >= 2) & (c > lo0) & (c < hi0))
    inside_open = (start >= pl) & (start <= ph)
    add("rottura_ieri", c > ph, c < pl, inside_open)
    add("ombra_ieri", l < pl, h > ph, inside_open & (c > pl) & (c < ph))
    add("canale20", c > _previous(day_h, 20, "max"),
        c < _previous(day_l, 20, "min"))

    # 4. Volume per fascia e prezzo tipico ponderato dalla prima barra
    vm = _previous(v, 20, "median", 15)
    spike = v >= 2*vm
    add("volume_impulso", body >= .15*a, body <= -.15*a, spike)
    add("volume_ombra", np.minimum(o, c) - l > .50*width,
        h - np.maximum(o, c) > .50*width, spike & (width >= .20*a))
    hour_v = v[:, :1] + v[:, 1:2]
    hour_vm = _previous(hour_v, 20, "median", 15)
    add("volume_ora", (c > start) & (c >= hi1 - .20*(hi1 - lo1)),
        (c < start) & (c <= lo1 + .20*(hi1 - lo1)),
        (j == 1) & (hour_v >= 1.5*hour_vm))
    vw = np.cumsum(((h+l+c)/3)*v, axis=1) / np.cumsum(v, axis=1)
    vw1, vw2 = _lag_bar(vw), _lag_bar(vw, 2)
    add("vwap_recupero", (prev <= vw1 - .10*a) & (c > vw),
        (prev >= vw1 + .10*a) & (c < vw))
    add("vwap_estremo", c <= vw - .40*a, c >= vw + .40*a, v < vm)
    add("vwap_test",
        (prev2 > vw2) & (prev > vw1) & (vw > vw1) & (l <= vw) & (c > vw),
        (prev2 < vw2) & (prev < vw1) & (vw < vw1) & (h >= vw) & (c < vw))

    # 5. Struttura delle sedute precedenti
    ma5, ma20 = (_previous(day_c, k, "mean") for k in (5, 20))
    ma20_before = _lag_day(ma20)
    add("medie_rientro",
        (ma5 > ma20) & (ma20 > ma20_before) & (start < ma5) & (c > ma5),
        (ma5 < ma20) & (ma20 < ma20_before) & (start > ma5) & (c < ma5))
    delta5 = p - _lag_day(day_c, 6)
    add("trend5", (delta5 >= a) & (body > 0),
        (delta5 <= -a) & (body < 0), j == 0)
    change = day_c - p
    add("inversione3", (_previous(change, 3, "max") < 0) & (body > 0),
        (_previous(change, 3, "min") > 0) & (body < 0), j == 0)
    add("forza_ieri", (p >= po + .50*a) & (p >= ph - .10*(ph - pl)),
        (p <= po - .50*a) & (p <= pl + .10*(ph - pl)),
        (j == 0) & (abs(gap) <= .10*a))
    add("interna", c > ph, c < pl, (ph < _lag_day(ph)) & (pl > _lag_day(pl)))
    previous_six = _previous(_lag_day(day_h - day_l), 6, "min")
    add("stretta7", displacement >= .35*a, displacement <= -.35*a,
        ph - pl < previous_six)

    # 6. Configurazioni di barre, regimi e deviazioni alla stessa ora
    w1 = _lag_bar(width)
    narrow = (w1 < _lag_bar(width, 2)) & (w1 < _lag_bar(width, 3)) & (w1 < _lag_bar(width, 4))
    add("stretta4", c > _lag_bar(h), c < _lag_bar(l), narrow)
    add("accelerazione", (body > b1) & (b1 > b2) & (b2 > 0),
        (body < b1) & (b1 < b2) & (b2 < 0), abs(body) >= .15*a)
    a5 = _previous(tr, 5, "mean")
    add("alta_volatilita", (displacement < 0) & (body > 0),
        (displacement > 0) & (body < 0),
        (j == 1) & (a5 >= 1.3*a) & (abs(displacement) >= .25*a))
    add("bassa_volatilita", c >= p + .30*a, c <= p - .30*a, a5 <= .80*a)
    prev_o = _lag_bar(o)
    add("inglobante",
        (b1 < 0) & (o <= prev) & (c > prev_o) & (prev <= start - .25*a),
        (b1 > 0) & (o >= prev) & (c < prev_o) & (prev >= start + .25*a))
    intraday = c/start - 1
    mu, sd = (_previous(intraday, 20, stat, 15) for stat in ("mean", "std"))
    add("anomalia_oraria", intraday < mu - 2*sd, intraday > mu + 2*sd, sd > 0)

    return out
