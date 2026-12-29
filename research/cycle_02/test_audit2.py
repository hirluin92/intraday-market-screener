"""Verifiche sintetiche dei controlli indipendenti del ciclo 2."""
import unittest
import numpy as np
if __package__:
    from . import audit2 as a
else:
    import audit2 as a


class TestAudit2(unittest.TestCase):
    def test_notte(self):
        c = 100. * np.exp(.002 * np.arange(60))
        o = c * 1.003
        o[40] = np.nan
        # Il giorno del buco è ancora candidato. La seduta successiva non lo è.
        np.testing.assert_array_equal(a.segnale(o, c), np.arange(21, 41))

    def test_prima_rottura_e_ritardo(self):
        o, h, l, c = [np.full(62, x) for x in (100., 101., 99., 100.)]
        c[5] = 102.
        self.assertEqual(a.rottura(o, h, l, c), 7)
        c[5] = 100.
        c[59] = 102.
        self.assertEqual(a.rottura(o, h, l, c), 61)
        c[7] = 98.
        self.assertIsNone(a.rottura(o, h, l, c))
        c[7] = np.nan
        self.assertIsNone(a.rottura(o, h, l, c))
        c[7] = c[59] = 100.
        c[60] = 102.
        self.assertIsNone(a.rottura(o, h, l, c))

    def test_rotazione_anche_senza_prezzi(self):
        universo = ['A', 'B', 'C', 'D']
        scelte = [(580, 'A', 1., 1.), (580, 'C', np.nan, np.nan), (581, 'B', 1., 1.)]
        for i, atteso in enumerate(['A', 'C', 'C', 'A', 'A']):
            self.assertEqual(a.priorita(scelte, universo, i)[1], atteso)

    def test_costi_per_lato(self):
        np.testing.assert_allclose(a.costi(100., 120.), (200., 199.08, 197.34))
        np.testing.assert_allclose(a.costi(100., 100.), (0., -.9, -2.6))

    def test_segni_comuni(self):
        x = np.zeros((10, 24))
        x[0, 0] = 1.
        x[1, 0] = -1.
        # Ogni simulazione ha un massimo esattamente pari a uno.
        stat, p = a.simultaneo(x)
        np.testing.assert_array_equal(p, np.ones(10))
        np.testing.assert_array_equal(stat, [1., -1.] + [0.] * 8)


if __name__ == '__main__':
    unittest.main()
