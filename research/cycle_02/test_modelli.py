"""Verifiche dei due modelli con dati esclusivamente sintetici."""
import unittest
import numpy as np
import pandas as pd
if __package__:
    from . import modelli as m
else:
    import modelli as m


def serie(n=120):
    rng = np.random.default_rng(842)
    giorno = rng.uniform(-.005, -.001, n)
    notte = rng.uniform(.002, .008, n)
    close = 100 * np.exp(np.cumsum(giorno + notte))
    o = close / np.exp(giorno)
    return pd.DataFrame(dict(open=o, high=o + .5, low=close - .3, close=close,
                             volume=rng.uniform(200, 400, n)), index=pd.bdate_range('2023-01-02', periods=n))


def esempi(symbol, n, anno, seed=4):
    rng = np.random.default_rng(seed)
    f = pd.DataFrame(rng.normal(size=(n, len(m.VAR))), columns=m.VAR)
    f['data'] = pd.bdate_range(f'{anno}-01-01', periods=n)
    f['symbol'] = symbol
    f['netto'] = rng.normal(size=n)
    return f


class TestModelli(unittest.TestCase):
    def test_segnale_e_obiettivo(self):
        x = serie()
        out = m.osservazioni(x, 'ABC', True)
        np.testing.assert_array_equal(out.data, x.index[21:])
        y = x.iloc[21:].close / x.iloc[21:].open
        np.testing.assert_allclose(out.netto, 1000. * (y - 1.) - .70 - .10 * (1. + y))
        self.assertAlmostEqual(out.iloc[0].notte20,
            np.log(x.open.iloc[1:21].to_numpy() / x.close.iloc[:20].to_numpy()).sum())
        self.assertAlmostEqual(out.iloc[0].giorno20,
            np.log(x.close.iloc[1:21] / x.open.iloc[1:21]).sum())

    def test_assenza_dati_futuri_e_prezzo_oggi(self):
        x = serie()
        intero = m.osservazioni(x, 'ABC', False)
        self.assertNotIn('netto', intero)
        for t in (21, 33, 75, 96):
            ora = x.iloc[:t + 1].copy()
            ora.iloc[t] = np.nan
            prima = m.osservazioni(ora, 'ABC', False)
            pd.testing.assert_frame_equal(prima, intero[intero.data <= x.index[t]])
            self.assertEqual(prima.data.iloc[-1], x.index[t])

    def test_lacuna_richiede_nuovo_storico(self):
        x = serie()
        x.iloc[30] = np.nan
        out = m.osservazioni(x, 'ABC', False)
        np.testing.assert_array_equal(out.data, x.index[21:31].append(x.index[52:]))

    def test_separazione_temporale_di_entrambi_i_periodi(self):
        for fine, inizio, ultimo in m.PERIODI:
            tr = esempi('ABC', 170, fine)
            extra = esempi('ABC', 170, inizio, 9)
            extra['netto'] = 1e6
            pr = esempi('XYZ', 10, inizio, 10)
            fuori = esempi('XYZ', 10, ultimo + 1, 11)
            atteso, parametri = m.stima_periodo(tr, pr, fine, inizio, ultimo)
            pr['netto'] = -1e6
            reale, valori = m.stima_periodo(pd.concat([tr, extra]), pd.concat([pr, fuori]), fine, inizio, ultimo)
            pd.testing.assert_frame_equal(atteso, reale)
            self.assertEqual(parametri, valori)
            self.assertEqual(valori['n_training'], len(tr))
            self.assertEqual(valori['ultima_data_training'], tr.data.iloc[-1])

    def test_stime_indipendenti(self):
        tr = esempi('ABC', 160, 2022)
        pr = esempi('XYZ', 9, 2023, 7)
        tr['ieri'] = pr['ieri'] = .7
        r, _ = m.stima_periodo(tr, pr, *m.PERIODI[0])
        x = tr[m.VAR].to_numpy()
        z = pr[m.VAR].to_numpy()
        media = np.mean(x, axis=0)
        sigma = x.std(axis=0)
        sigma[np.ptp(x, axis=0) == 0] = 1.
        x, z = (x - media) / sigma, (z - media) / sigma
        # Minimi quadrati aumentati con intercetta senza penalità.
        a = np.column_stack((np.ones(len(tr)), x))
        reg = np.diag([0.] + [np.sqrt(.1 * len(tr))] * x.shape[1])
        y = np.r_[tr.netto, np.zeros(len(reg))]
        b = np.linalg.lstsq(np.vstack([a, reg]), y, rcond=None)[0]
        np.testing.assert_allclose(r.ridge, b[0] + z @ b[1:], atol=1e-12)
        for i, v in enumerate(z):
            idx = np.argsort(((x - v) ** 2).sum(axis=1))[:100]
            self.assertAlmostEqual(r.vicini.iloc[i], tr.netto.iloc[idx].mean())

    def test_parita_vicini_e_dati_assenti(self):
        tr = esempi('ABC', 120, 2022)
        tr[m.VAR] = 0.
        pr = esempi('XYZ', 2, 2023, 11)
        pr.loc[0, 'notte20'] = np.nan
        r, _ = m.stima_periodo(tr.iloc[::-1], pr, *m.PERIODI[0])
        self.assertTrue(r.loc[0, ['ridge', 'vicini']].isna().all())
        self.assertAlmostEqual(r.vicini.iloc[1], tr.netto.iloc[:100].mean())
        self.assertAlmostEqual(r.ridge.iloc[1], tr.netto.mean())
        r, _ = m.stima_periodo(tr.head(90), pr, *m.PERIODI[0])
        self.assertTrue(r.vicini.isna().all())
        self.assertTrue(np.isfinite(r.ridge.iloc[1]))

    def test_blocco_sovrapposizioni(self):
        tr = esempi('ABC', 140, 2022)
        with self.assertRaises(ValueError):
            m.stima_periodo(tr, esempi('ABC', 5, 2023), *m.PERIODI[0])
        with self.assertRaises(ValueError):
            m.stima_periodo(tr, esempi('XYZ', 5, 2023), 2023, 2023, 2024)


if __name__ == '__main__':
    unittest.main()
