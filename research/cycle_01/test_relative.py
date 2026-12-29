"""Verifiche sintetiche. Eseguire con python -m unittest test_relative da questa cartella."""
import unittest

import numpy as np

if __package__:
    from .relative import AZIONI, INDICI, SETTORI, signals
else:
    from relative import AZIONI, INDICI, SETTORI, signals


CAMPI = ("open", "high", "low", "close", "volume")
UNIVERSO = (*INDICI, *SETTORI, *AZIONI, "TLT", "GLD")


def dati(n, simboli=UNIVERSO):
    p = {}
    for s in simboli:
        p[s] = {k: np.full((n, 13), 100.0) for k in CAMPI}
        p[s].update(symbol=s, dates=np.arange(n).astype("datetime64[D]"))
    return p


class TestRelative(unittest.TestCase):
    def test_struttura(self):
        z = signals(dati(45))
        self.assertEqual(len(z), 14)
        self.assertEqual(sum(map(len, z.values())), 122)
        for nome, gruppo in z.items():
            self.assertRegex(nome, r"^rel_[a-z_]+$")
            for m in gruppo.values():
                self.assertEqual(m.shape, (45, 13))
                self.assertEqual(m.dtype, np.int8)
                self.assertFalse(m.any())

    def test_direzioni(self):
        for verso in (-1, 1):
            p = dati(2)

            def imposta(simboli, j, variazione):
                for s in simboli:
                    p[s]["close"][1, j] += verso * variazione

            p["AMD"]["close"][0, 12] += verso * 1.20
            imposta(["AMD"], 0, 0.40)
            for s, val in {"SPY": -0.50, "DIA": 0.40, "QQQ": 0.80, "IWM": 0.50,
                           "XLK": -1, "NVDA": 1.25, "TLT": 0.50}.items():
                imposta([s], 1, val)
            imposta(["SPY"], 2, -0.30)
            imposta(["XLK"], 2, 0.15)
            imposta(["NVDA"], 2, -0.25)
            imposta(["AMD"], 2, -2.0)
            imposta(["TLT", "GLD"], 2, 0.40)
            imposta(["XLY", "XLI", "XLF", "XLB"], 2, 0.60)
            imposta(["XLV", "XLP", "XLU"], 2, -0.40)
            imposta(["SPY"], 3, -0.10)
            imposta(SETTORI, 3, 0.30)
            imposta(["AMD"], 3, -1.50)
            imposta(AZIONI, 4, 0.50)
            imposta(["XLK"], 5, 0.60)
            z = signals(p)
            attesi = (
                ("gap_divergente", "AMD", 0, 1),
                ("contro_spy", "NVDA", 1, 1),
                ("settore_guida", "XLK", 1, -1),
                ("ritardo_indici", "SPY", 1, 1),
                ("tassi_crescita", "XLK", 1, 1),
                ("rientro_spy", "NVDA", 2, -1),
                ("scia_settore", "NVDA", 2, 1),
                ("ciclici_difensivi", "QQQ", 2, 1),
                ("doppio_rifugio", "GLD", 2, 1),
                ("diffusione_settori", "SPY", 3, 1),
                ("estremi_azioni", "AMD", 3, 1),
                ("diffusione_azioni", "QQQ", 4, 1),
                ("rotazione_settori", "XLK", 5, 1),
            )
            for nome, s, j, lato in attesi:
                self.assertEqual(z["rel_" + nome][s][1, j], lato * verso, nome)

    def test_beta_storico(self):
        for verso in (-1, 1):
            p = dati(41, ("SPY", "AMD"))
            x = np.linspace(-1, 1, 41)
            p["SPY"]["close"][:, 3] += x
            p["AMD"]["close"][:, 3] += 0.3 + 2 * x
            p["AMD"]["close"][40, 3] += 0.23 * verso
            m = signals(p)["rel_impulso_beta"]["AMD"]
            self.assertFalse(m[:40].any())
            self.assertEqual(m[40, 3], verso)
            p["AMD"]["close"][15, 3] = np.nan
            self.assertFalse(signals(p)["rel_impulso_beta"]["AMD"].any())

    def test_prefisso(self):
        rng = np.random.default_rng(411)
        p = dati(51)
        for d in p.values():
            c = d["close"]
            c[:] += np.cumsum(rng.normal(scale=0.5, size=c.shape), axis=1)
            d["open"][:, 1:] = c[:, :-1]
            d["high"][:] = np.maximum(d["open"], c)
            d["low"][:] = np.minimum(d["open"], c)
            for k in CAMPI:
                d[k][44, 7:] = np.nan
        z = signals(p)
        for i in (44, 45):
            for j in range(13):
                # Mantiene soltanto le giornate terminate e il prefisso oggi osservato.
                q = dati(i + 1)
                for s in q:
                    for k in CAMPI:
                        q[s][k][:] = p[s][k][:i + 1]
                        q[s][k][i, j+1:] = np.nan
                y = signals(q)
                self.assertEqual(y.keys(), z.keys())
                for nome, gruppo in z.items():
                    self.assertEqual(y[nome].keys(), gruppo.keys())
                    for s, m in gruppo.items():
                        self.assertTrue(np.array_equal(m.ravel()[:13*i+j+1],
                                                       y[nome][s].ravel()[:13*i+j+1]), (nome, s, i, j))
        for gruppo in z.values():
            for m in gruppo.values():
                self.assertTrue(np.isin(m, [-1, 0, 1]).all())
                self.assertFalse(m[:, 6:].any())
        self.assertFalse(any(m[45].any() for m in z["rel_gap_divergente"].values()))

    def test_dati_incompleti(self):
        self.assertEqual(signals({}), {})
        self.assertEqual(signals(dati(2, ["SPY"])), {})
        self.assertEqual(set(signals(dati(2, SETTORI))), {"rel_rotazione_settori"})
        p = dati(2)
        p["SPY"]["close"][:, 1] = 100.5
        p["XLK"]["close"][:, 1] = p["XLI"]["close"][:, 1] = 101.0
        self.assertFalse(signals(p)["rel_settore_guida"]["XLK"].any())
        for s in SETTORI[:4]:
            p[s]["close"][:, 1] = np.nan
        self.assertFalse(signals(p)["rel_settore_guida"]["XLI"].any())
        p["AMD"]["dates"] += np.timedelta64(1, "D")
        with self.assertRaises(ValueError):
            signals(p)


if __name__ == "__main__":
    unittest.main()
