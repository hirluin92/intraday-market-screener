"""Controlli sintetici sulle due prove secondarie."""
import unittest
import numpy as np
import pandas as pd

if __package__:
    from .satelliti import AZIONI, OHLCV, calcola, griglia, orb, ultima
else:
    from satelliti import AZIONI, OHLCV, calcola, griglia, orb, ultima


def sedute(n):
    dates = pd.bdate_range('2020-03-06', periods=n, tz='America/New_York')
    return pd.DataFrame({'data': dates.strftime('%Y-%m-%d'), 'intera': np.ones(n, dtype=bool),
                         'inizio': (dates + pd.Timedelta('9h30min')).tz_convert('UTC')})


def barre(n=1):
    b = {k: np.full((n, 65), 100.) for k in [*OHLCV, 'vwap']}
    b['high'] += 1
    b['low'] -= 1
    return b


def paniere():
    return {s: np.array([[100., 100. + i, 100., 100. + i]]) for i, s in enumerate(AZIONI)}


class TestSatelliti(unittest.TestCase):
    def test_costi_per_lato_e_controvalore(self):
        np.testing.assert_allclose(calcola(100, 101, 1), [10., 9.099, 7.397])
        np.testing.assert_allclose(calcola(100, 99, -1), [10., 9.101, 7.403])
        np.testing.assert_allclose(calcola(100, 100, -1), [0., -.9, -2.6])

    def test_ora_legale_e_buchi(self):
        cal = sedute(2)
        blocchi = pd.DataFrame({'open': [1., 2.]}, index=pd.to_datetime(
            ['2020-03-06T14:30:00Z', '2020-03-09T13:30:00Z'], utc=True))
        np.testing.assert_allclose(griglia(blocchi, cal, [0, 360])['open'],
                                   [[1., np.nan], [2., np.nan]])
        with self.assertRaises(ValueError):
            griglia(pd.concat([blocchi, blocchi]), cal, [0])

    def test_prima_rottura_e_ritardo(self):
        for m in [5, 15]:
            b = barre()
            b['low'][0, m] = b['close'][0, m] = 98
            b['high'][0, m + 1] = b['close'][0, m + 1] = 104
            b['open'][0, m + 2] = 97
            b['open'][0, -2] = 95
            eseguiti, _ = orb('SPY', b, sedute(1), m)
            self.assertEqual(len(eseguiti), 1)
            self.assertEqual(eseguiti[0][3:9], ['short', f'09:{31+m}', f'09:{32+m}', '15:30', 97., 95.])

    def test_volumi_storici_e_assenza_dati_futuri(self):
        b = barre(22)
        b['high'][:, 5] = b['close'][:, 5] = 102
        b['volume'][19:21, :5] = 150
        b['volume'][21, :5] = 149
        cal = sedute(22)
        cal.loc[18, 'intera'] = False
        eseguiti, _ = orb('SPY', b, cal, 5)
        self.assertEqual([x[0] for x in eseguiti if x[1] == 'orb5_volume'], [cal.data[20]])
        self.assertEqual(sum(x[1] == 'orb5' for x in eseguiti), 21)
        b['volume'][17, 0] = np.nan
        eseguiti, _ = orb('SPY', b, cal, 5)
        self.assertFalse(any(x[1] == 'orb5_volume' for x in eseguiti))

    def test_intervallo_di_decisione_e_pareggio(self):
        b = barre(2)
        b['close'][:, 5:59] = 101
        b['high'][0, 59] = b['close'][0, 59] = 102
        b['high'][1, 60] = b['close'][1, 60] = 102
        eseguiti, _ = orb('SPY', b, sedute(2), 5)
        self.assertEqual(len(eseguiti), 1)
        self.assertEqual(eseguiti[0][4:6], ['10:30', '10:31'])

    def test_perdita_prezzi_utilizzati(self):
        b = barre(4)
        b['high'][:, [5, 12]] = b['close'][:, [5, 12]] = 102
        b['close'][0, 3] = np.nan
        b['open'][1, 7] = np.nan
        b['open'][2, -2] = np.nan
        b['close'][3, 10] = np.nan
        cal = sedute(4)
        trades, qc = orb('SPY', b, cal, 5)
        self.assertEqual([t[0] for t in trades], [cal.data[3]])
        self.assertEqual([t[-1] for t in qc[:3]],
                         ['lacuna_prima_del_segnale', *['prezzi_esecuzione_mancanti'] * 2])

    def test_classifica_causale_e_scarti(self):
        p = paniere()
        trades, _, diff = ultima('azioni', p, sedute(1))
        self.assertEqual([t[2] for t in trades], [AZIONI[4], AZIONI[3], AZIONI[0], AZIONI[1]])
        np.testing.assert_allclose(diff[0][2:], [30, 29.997, 29.991])
        p[AZIONI[0]][0, -1] = 160
        p[AZIONI[2]][0, -1] = np.nan
        nuovi, _, _ = ultima('azioni', p, sedute(1))
        self.assertEqual([t[:8] for t in trades], [t[:8] for t in nuovi])

    def test_parita_mezza_seduta_o_paniere_incompleto(self):
        for k, stato in enumerate(['parita_al_confine', 'abbreviata', 'classifica_incompleta',
                                  'prezzi_esecuzione_mancanti']):
            p, cal = paniere(), sedute(1)
            if k == 0:
                p[AZIONI[2]][0, 1] = 101
            elif k == 1:
                cal.loc[0, 'intera'] = False
            elif k == 2:
                p[AZIONI[2]][0, 1] = np.nan
            else:
                p[AZIONI[0]][0, 2] = np.nan
            trades, qc, diff = ultima('azioni', p, cal)
            self.assertEqual(qc[0][-1], stato)
            self.assertFalse(trades or diff)


if __name__ == '__main__':
    unittest.main()
