"""Verifiche locali su dati fittizi. Eseguire con python test_strategie.py."""
import unittest
import numpy as np

if __package__:
    from .strategie import signals
else:
    from strategie import signals


KEYS = ("open", "high", "low", "close", "volume")


def flat(n=23):
    """Storico piatto con true range 2 e mediana di volume 100."""
    d = {k: np.full((n, 13), x, dtype=float)
         for k, x in zip(KEYS, (100, 101, 99, 100, 100))}
    d["high"][-1:] = 100.2
    d["low"][-1:] = 99.8
    d["dates"] = np.datetime64("2010-01-01") + np.arange(n)
    d["symbol"] = "FITTIZIO"
    return d


def random_days(n=90):
    rng = np.random.default_rng(42)
    d = flat(n)
    scale = rng.lognormal(0, .60, size=(n, 1))
    steps = rng.normal(0, .25, (n, 13)) * scale
    gap = rng.normal(0, .65, (n, 1)) * scale
    start = 100 + np.cumsum(gap + steps.sum(axis=1, keepdims=True), axis=0) - steps.sum(axis=1, keepdims=True)
    d["close"] = start + np.cumsum(steps, axis=1)
    d["open"] = np.concatenate((start, d["close"][:, :-1]), axis=1)
    d["high"] = np.maximum(d["open"], d["close"]) + rng.uniform(0, .22, (n, 13))
    d["low"] = np.minimum(d["open"], d["close"]) - rng.uniform(0, .22, (n, 13))
    d["volume"] = rng.lognormal(6, .75, (n, 13))
    for k in KEYS:
        d[k][::23, 7:] = np.nan
    return d


def bar(d, j, o, h, l, c, v=100):
    for k, x in zip(KEYS, (o, h, l, c, v)):
        d[k][-1, j] = x


class TestSegnali(unittest.TestCase):
    def test_formato_riscaldamento_e_integrita(self):
        for n in (0, 1, 21, 22, 90):
            d = random_days(n)
            before = {k: d[k].copy() for k in KEYS}
            s = signals(d)
            self.assertEqual(len(s), 36)
            for k, x in s.items():
                self.assertRegex(k, r"^[a-z][a-z0-9_]*$")
                self.assertEqual(x.shape, (n, 13))
                self.assertEqual(x.dtype, np.int8)
                self.assertTrue(np.all(np.isin(x, [-1, 0, 1])))
                self.assertFalse(x[:21].any())
                self.assertFalse(x[::23, 7:].any())
            for k in KEYS:
                np.testing.assert_array_equal(before[k], d[k])
        d = flat(22)
        bar(d, 0, 100, 100.6, 99.8, 100.5)
        self.assertEqual(signals(d)["impulso30"][-1, 0], 1)

    def test_invarianza_prefissi(self):
        d = random_days()
        full = signals(d)
        # Anche alla barra 6 di una seduta ordinaria la sua durata futura
        # non deve avere alcun effetto. La seduta 46 è già abbreviata.
        for day in (21, 46, 61, 88):
            for j in range(13):
                cut = {k: (v[:day+1].copy() if k != "symbol" else v) for k, v in d.items()}
                for k in KEYS:
                    cut[k][-1, j+1:] = np.nan
                for name, result in signals(cut).items():
                    self.assertTrue(np.array_equal(result[:-1], full[name][:day]), (name, day, j))
                    self.assertTrue(np.array_equal(result[-1, :j+1], full[name][day, :j+1]), (name, day, j))
                    self.assertFalse(result[-1, j+1:].any())

    def test_seduta_abbreviata_precedente(self):
        d = flat()
        for k in KEYS:
            d[k][-2, 7:] = np.nan
        d["close"][-2, 6] = 100.9
        bar(d, 0, 100, 100.1, 99.8, 99.9)
        self.assertEqual(signals(d)["gap_spinta"][-1, 0], -1)

    def test_lacuna_a_meta_giornata(self):
        d = flat()
        d["volume"][-1, 4] = np.nan
        bar(d, 5, 100, 102, 99.9, 101.9)
        for x in signals(d).values():
            self.assertFalse(x[-1, 4:].any())

    def test_apertura_e_falsa_rottura(self):
        d = flat()
        bar(d, 1, 100, 100.9, 99.9, 100.8)
        bar(d, 2, 100.8, 100.9, 99.8, 100)
        s = signals(d)
        np.testing.assert_array_equal(s["orb30"][-1, :3], [0, 1, 0])
        np.testing.assert_array_equal(s["orb30_falso"][-1, :3], [0, 0, -1])
        self.assertEqual(s["inversione90"][-1, 2], -1)
        self.assertEqual(s["rientro_apertura"][-1, 2], -1)

    def test_gap_distinti(self):
        d = flat()
        bar(d, 0, 100.8, 101, 100.1, 100.2)
        bar(d, 1, 100.2, 100.4, 99.8, 99.9)
        s = signals(d)
        np.testing.assert_array_equal(s["gap_meta"][-1, :2], [-1, 0])
        np.testing.assert_array_equal(s["gap_chiuso"][-1, :2], [0, -1])
        self.assertEqual(s["gap_spinta"][-1, 0], 0)

    def test_volume_stessa_fascia(self):
        d = flat()
        d["volume"][:-1, 3] = 200
        bar(d, 3, 100, 100.5, 99.9, 100.4, 390)
        self.assertEqual(signals(d)["volume_impulso"][-1, 3], 0)
        d["volume"][-1, 3] = 400
        self.assertEqual(signals(d)["volume_impulso"][-1, 3], 1)

    def test_vwap_giornaliero_e_volumi(self):
        d = flat()
        bar(d, 3, 100, 101.2, 99.9, 101, 20)
        self.assertEqual(signals(d)["vwap_estremo"][-1, 3], -1)
        d["volume"][-1, 3] = 120
        self.assertEqual(signals(d)["vwap_estremo"][-1, 3], 0)

    def test_due_ombre_opposte(self):
        d = flat()
        bar(d, 0, 100, 102, 98, 100)
        self.assertEqual(signals(d)["ombra_ieri"][-1, 0], 0)

    def test_formato_errato(self):
        d = flat()
        d["volume"] = d["volume"][:, :-1]
        with self.assertRaises(ValueError):
            signals(d)


if __name__ == "__main__":
    unittest.main()
