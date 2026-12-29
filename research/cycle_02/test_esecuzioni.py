"""Verifiche per il controllo aggiuntivo sulle rotture."""
import unittest
import pandas as pd
import numpy as np

if __package__:
    from .esecuzioni import prima, calcoli, riepilogo
else:
    from esecuzioni import prima, calcoli, riepilogo

DATA = '2026-03-16'
ORA = DATA + 'T13:39:00Z'


def esempio(*quotes):
    return dict(name=DATA+'_MU_entra', args=dict(symbols='MU', feed='sip', sort='asc',
                limit=10, start=DATA+'T13:39:00.500Z', end=DATA+'T13:39:05.500Z'),
                attempt=1, more=False, quotes=list(quotes))


def dati(ingresso, ask, bid):
    righe = pd.DataFrame([dict(data=DATA, symbol='MU', ingresso=ingresso, uscita=980,
                                gruppo=g) for g in ['orb_pre', 'trimestrali']])
    quote = pd.DataFrame([dict(data=DATA, symbol='MU', lato='entra', ask=ask, stato='ok'),
                          dict(data=DATA, symbol='MU', lato='esce', bid=bid,
                               stato='ok' if bid else 'senza_aggiornamenti')])
    return calcoli(righe, quote)


class TestEsecuzioni(unittest.TestCase):
    def test_intervallo_e_finestra_vuota(self):
        def scegli(*qs):
            return prima(esempio(*qs), DATA, 'MU', 'entra', ORA)

        def q(ts, bid=101.42, ask=101.44):
            return {'t': DATA+'T13:39:'+ts+'Z', 'bp': bid, 'ap': ask, 'bs': 1, 'as': 1}

        self.assertEqual(scegli()['stato'], 'senza_aggiornamenti')
        self.assertEqual(scegli(q('00.5', ask=100))['stato'], 'nessuna_valida')
        selezione = scegli(q('00.499999999'), q('00.50', ask=101.42), q('00.500000001'), q('01'))
        self.assertEqual(selezione['indice'], 3)
        self.assertEqual(selezione['ritardo_ms'], .000001)
        self.assertEqual(scegli(q('05.500000001'))['stato'], 'nessuna_valida')
        with self.assertRaises(ValueError):
            prima(esempio(), DATA, 'GM', 'entra', ORA)

    def test_quote_condivise_e_capitale(self):
        d = dati(999, 1001, 978)
        self.assertEqual(len(d), 8)
        self.assertEqual(d.appaiata.sum(), 4)
        self.assertEqual((d.stato == 'capitale_insufficiente').sum(), 2)
        self.assertTrue(d[d.taglia=='frazioni'].appaiata.all())
        self.assertTrue(np.allclose(d[(d.taglia=='intere') & (d.fonte=='minuti')].azioni, 1))

    def test_uscita_mancante_non_sostituita(self):
        d = dati(100, 100.01, None)
        self.assertFalse(d.appaiata.any())
        self.assertEqual((d.stato == 'quote_incomplete').sum(), 4)
        self.assertTrue(d[d.fonte=='quote'].netto.isna().all())
        self.assertTrue(d[d.fonte=='minuti'].netto.notna().all())

    def test_migliori_per_data_non_per_operazione(self):
        d = pd.DataFrame([dict(data=f'2025-01-0{giorno}', netto=x, stress=x-2, investito=1000,
                               lordo=x+1, sole_commissioni=x+.2, gruppo='trimestrali',
                               taglia='frazioni', fonte='quote', stato='ok', appaiata=True)
                          for giorno, x in [(2, 20), (2, -18), (3, 5), (6, 8), (7, 9)]])
        r = riepilogo(d).query("periodo=='2025-26' and confronto=='appaiate'").iloc[0]
        self.assertEqual(r.sedute, 4)
        self.assertEqual(r.operazioni, 5)
        self.assertEqual(r.netto_senza3, 2)
        self.assertEqual(r.stress_senza3, -2)


if __name__ == '__main__':
    unittest.main()
