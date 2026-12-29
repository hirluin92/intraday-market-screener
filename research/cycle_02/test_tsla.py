"""Verifiche sintetiche per orari, quotazioni, costi e aggregazione."""
import unittest
import pandas as pd

if __package__:
    from .tsla import calo, importi, prima, riepilogo
else:
    from tsla import calo, importi, prima, riepilogo


DATA = '2025-11-28'
ORA = DATA + 'T17:59:00Z'  # Seduta ridotta a New York.


def q(secondi='00.500000001', bid=260.50, ask=260.54, bs=1, az=2):
    return {'t': DATA + 'T17:59:' + secondi + 'Z', 'bp': bid, 'ap': ask, 'bs': bs, 'as': az, 'c': ['R']}


def richiesta(*aggiornamenti):
    return dict(name=DATA+'_esce', args=dict(symbols='TSLA', feed='sip', sort='asc',
                limit=10, start=DATA+'T17:59:00.500Z', end=DATA+'T17:59:05.500Z'),
                attempt=1, more=False, quotes=list(aggiornamenti))


class TestTsla(unittest.TestCase):
    def controlla(self, *aggiornamenti):
        return prima(richiesta(*aggiornamenti), DATA, 'esce', ORA)

    def test_intervallo_e_nanosecondi(self):
        r = self.controlla(q('00.499999999'), q('00.500000001'), q('00.600', bid=260.52))
        self.assertEqual(r['indice'], 2)
        self.assertEqual(r['bid'], 260.5)
        self.assertEqual(r['ritardo_ms'], .000001)
        self.assertIsNone(self.controlla(q('05.500000001'))['indice'])
        self.assertEqual(self.controlla(q('05.500'))['ritardo_ms'], 5000.)

    def test_prezzi_e_quantita(self):
        r = self.controlla(q(bid=0), q(bs=0), q(az=0), q(ask=260.50), q(bid=265), q(ask=None), q())
        self.assertEqual(r['indice'], 7)
        self.assertIsNone(self.controlla()['indice'])

    def test_seduta_breve(self):
        r = self.controlla(q('00.500'))
        self.assertEqual(r['ritardo_ms'], 0)
        with self.assertRaises(ValueError):
            prima(richiesta(q()), DATA, 'esce', DATA+'T20:59:00Z')

    def test_ordinamento_limite_e_fonte(self):
        with self.assertRaises(ValueError):
            self.controlla(q('01'), q('00.9'))
        with self.assertRaises(ValueError):
            self.controlla(*([q()] * 11))
        req = richiesta(q())
        req['args']['feed'] = 'iex'
        with self.assertRaises(ValueError):
            prima(req, DATA, 'esce', ORA)

    def test_quantita_e_costi(self):
        r = importi(400, 404, 'frazioni')
        self.assertEqual(r['azioni'], 2.5)
        self.assertAlmostEqual(r['lordo'], 10)
        self.assertAlmostEqual(r['sole_commissioni'], 9.3)
        self.assertAlmostEqual(r['netto'], 9.099)
        self.assertAlmostEqual(r['stress'], 7.397)
        r = importi(400, 404, 'intere')
        self.assertEqual(r['azioni'], 2)
        self.assertEqual(r['investito'], 800)
        self.assertAlmostEqual(r['netto'], 8 - .70 - .1608)
        self.assertAlmostEqual(r['stress'], 8 - 2 - .4824)
        with self.assertRaises(ValueError):
            importi(1001, 1002, 'intere')

    def test_calo_e_periodi(self):
        self.assertEqual(calo([-4, 10, -5, -2, 6]), 7.)
        self.assertEqual(calo([-4, 10, -3]), 4.)
        giorni = ['2025-01-03', '2025-01-06', '2026-01-02', '2026-01-05']
        ordini = pd.DataFrame([dict(data=d, campione='quote_segnale', **importi(100, 100+i, 'intere'))
                               for i, d in enumerate(giorni)])
        r = riepilogo(ordini).set_index('periodo')
        self.assertEqual(r.loc['2025-26', 'operazioni'], 4)
        self.assertAlmostEqual(r.loc['2025-26', 'netto_senza3'], -.9)
        self.assertAlmostEqual(r.loc['2025-26', 'stress'], r.loc['2025', 'stress'] + r.loc['2026', 'stress'])


if __name__ == '__main__':
    unittest.main()
