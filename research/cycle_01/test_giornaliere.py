"""Verifiche sintetiche, senza lettura dei prezzi di mercato."""
import json
from pathlib import Path
import unittest

import numpy as np
import pandas as pd

if __package__:
    from .giornaliere import signals, _residuo
else:
    from giornaliere import signals, _residuo


GRUPPI = json.loads(Path(__file__).with_name("gruppi.json").read_text())
NOMI = [s for membri in GRUPPI.values() for s in membri.split()]
GRUPPO = {"tecnologia": "AAPL AMD NVDA MSFT INTC", "settore": GRUPPI["settore"]}


def campione(nomi, n=333):
    rng = np.random.default_rng(907)
    date = pd.bdate_range("2001-01-03", periods=n)
    panel = {}
    for s in nomi:
        c = 100. * np.exp(rng.normal(0, .018, n).cumsum())
        o = c * np.exp(rng.normal(0, .013, n))
        panel[s] = pd.DataFrame({
            "open": o, "high": np.maximum(o, c) + rng.uniform(.01, 1, n),
            "low": np.minimum(o, c) - rng.uniform(.01, 1, n),
            "close": c, "volume": rng.uniform(100, 400, n)}, index=date)
    return panel


def fisso(n=100):
    return pd.DataFrame(dict(open=100., high=101., low=99., close=100., volume=100),
                        index=pd.bdate_range("2020-01-02", periods=n))


class TestGiornaliere(unittest.TestCase):
    def test_numero_e_dominio(self):
        out = signals(campione(NOMI, 260), GRUPPI)
        self.assertEqual(len(out), 2272)
        self.assertEqual(len({k for _, k in out}), 26)
        self.assertEqual({x.shape for x in out.values()}, {(260,)})
        self.assertTrue(all(x.dtype == np.int8 for x in out.values()))
        self.assertTrue(np.isin(np.stack(list(out.values())), [-1, 0, 1]).all())
        self.assertTrue(all(x[0] == 0 for x in out.values()))

    def test_prefix_e_assenza_dati_futuri(self):
        nomi = ["SPY", *GRUPPO["settore"].split(), *GRUPPO["tecnologia"].split()]
        panel = campione(nomi)
        out = signals(panel, GRUPPO)
        t = 281
        # Anche la riga di esecuzione è oscurata e il futuro è eliminato.
        troncato = {s: frame.iloc[:t + 1].copy() for s, frame in panel.items()}
        for frame in troncato.values():
            frame.iloc[t] = np.nan
        prima = signals(troncato, GRUPPO)
        self.assertEqual(out.keys(), prima.keys())
        self.assertEqual(len({k for _, k in out}), 26)
        for k in out:
            np.testing.assert_array_equal(prima[k], out[k][:t + 1], err_msg=str(k))

    def test_lag_gap_e_volume(self):
        f = fisso()
        f.iloc[21] = [101, 103, 100.5, 102, 200]
        f.iloc[22] = [100, 104, 99, 103, 100]
        f.iloc[23] = [101, 102, 98, 99, 200]
        out = signals({"A": f}, {})
        for nome in ("g_gap_tiene", "g_volume"):
            np.testing.assert_array_equal(out["A", nome][21:25], [0, 1, 0, -1])
        self.assertEqual(out["A", "g_gap_fallito"][23], 1)
        f.iloc[20] = np.nan
        self.assertEqual(signals({"A": f}, {})["A", "g_volume"][22], 0)

    def test_settimana_e_ferie(self):
        f = fisso().drop(index=fisso().index[[4, 33]])
        lunedi = f.index[f.index.dayofweek == 0]
        f.loc[lunedi[:12], "close"] = 101.
        f.loc[lunedi[12], "close"] = 99.
        out = signals({"A": f}, {})["A", "g_settimana"]
        self.assertEqual(out[f.index.get_loc(lunedi[11])], 0)
        self.assertEqual(out[f.index.get_loc(lunedi[12])], 1)
        self.assertTrue((out[f.index.dayofweek != 0] == 0).all())

    def test_graduatoria_e_ampiezza(self):
        panel = {s: fisso() for s in GRUPPO["tecnologia"].split()}
        for s in panel:
            panel[s].iloc[25] = [100, 105, 99, 101, 100]
        panel["AAPL"].iloc[25] = [100, 101, 98, 99, 100]
        panel["AMD"].iloc[25] = [100, 105, 98, 103, 100]
        panel["MSFT"].iloc[25] = [100, 105, 98, 103, 100]
        out = signals(panel, GRUPPO)
        self.assertEqual(out["AAPL", "g_ampiezza_settore"][26], 1)
        self.assertEqual(out["AMD", "g_titolo_guida"][26], 0)
        self.assertEqual(out["MSFT", "g_titolo_guida"][26], 0)
        panel["AMD"].iloc[25] = [100, 105, 98, 104, 100]
        self.assertEqual(signals(panel, GRUPPO)["AMD", "g_titolo_guida"][26], 1)
        panel["NVDA"].iloc[25] = np.nan
        out = signals(panel, GRUPPO)
        self.assertEqual(out["AAPL", "g_ampiezza_settore"][26], 0)
        self.assertEqual(out["AMD", "g_titolo_guida"][26], 0)

    def test_regressione(self):
        panel = campione(["SPY", "AAPL", "AMD"])
        r = pd.DataFrame({s: f.close / f.close.shift() - 1 for s, f in panel.items()})
        res, sigma = _residuo(r, ["AMD", "AAPL"])
        self.assertTrue(res.iloc[:61].isna().all().all())
        for s in ("AMD", "AAPL"):
            for i in [61, 110, 150]:
                hist = r.iloc[i - 60:i]
                X = np.column_stack((np.ones(60), hist.SPY))
                y = hist[s].to_numpy()
                a, b = np.linalg.lstsq(X, y, rcond=None)[0]
                self.assertAlmostEqual(r[s].iat[i] - (a + b * r.SPY.iat[i]), res[s].iat[i])
                self.assertAlmostEqual(np.std(y - X @ [a, b], ddof=2), sigma[s].iat[i])

    def test_calendario_non_allineato(self):
        f = fisso()
        with self.assertRaises(ValueError):
            signals({"A": f, "B": f.iloc[1:]}, {})
        with self.assertRaises(ValueError):
            signals({"A": f.iloc[::-1]}, {})


if __name__ == "__main__":
    unittest.main()
