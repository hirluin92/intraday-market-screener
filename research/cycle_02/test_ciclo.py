import unittest
import numpy as np
import pandas as pd

if __package__:
    from . import ciclo as c
else:
    import ciclo as c

class Causalita(unittest.TestCase):
    def test_priorita(self):
        dates=pd.bdate_range('2025-01-02',periods=3)
        f=pd.DataFrame({'symbol':['A','B']*3,'data':dates.repeat(2),'inizio':['09:30']*5+['09:29'],
                        'ingresso':100.,'uscita':[np.nan,102.,99.,100.,101.,99.],'long':True})
        _,chosen=c.prioritize(f,['long'],['B','A'],dates)
        self.assertEqual(chosen.symbol.tolist(),['A','B','B'])
        self.assertTrue(np.isnan(chosen.netto.iloc[0]))

    def test_equivalenza_costi(self):
        np.testing.assert_allclose(c.pnl(100.,101.),(10.,9.099,7.397))

    def test_volumi(self):
        x=np.r_[np.full(20,40.),80.,200.]
        y=c.rolling_activity(x)
        self.assertTrue(np.isnan(y[:20]).all())
        self.assertEqual(y[20],2.)
        x[19]=np.nan
        self.assertTrue(np.isnan(c.rolling_activity(x)[20]))

    def test_ora_del_breakout(self):
        o=np.ones((5,62))*100.
        close=o.copy()
        close[0,5]=102.
        close[1,6:8]=[98.,102.]
        close[2,59]=102.
        close[3,60]=102.
        close[4,10]=102.
        good=np.ones_like(o,dtype=bool)
        good[4,8]=False
        good[0,12]=False
        side,slot,ok=c.first_break(o,o+1,o-1,close,good)
        np.testing.assert_equal(side,[1,-1,1,0,0])
        np.testing.assert_equal(slot[:3],[7,8,61])

    def test_futuro(self):
        d=pd.DataFrame({'open':np.full(30,101.),'close':np.linspace(99,100,30)})
        old=c.buy(d)
        before=c.regimes(d)
        d.loc[25:,'close']=999.
        pd.testing.assert_series_equal(old[:26],c.buy(d)[:26])
        pd.testing.assert_frame_equal(before[:26],c.regimes(d)[:26])
        self.assertTrue(old[25])
        self.assertFalse(c.buy(d)[26])

    def test_drawdown(self):
        t=pd.DataFrame({'netto':[-10.,12.,-15.,3.],'spy':1.,'lordo':2.,'stress':0.})
        r=c.stats(t)
        self.assertEqual((r['senza3'],r['dd']),(-15.,15.))
