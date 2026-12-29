import unittest
import numpy as np
import pandas as pd
if __package__:
    from . import motore as m
else:
    import motore as m

class TestConti(unittest.TestCase):
    def test_primo_segnale(self):
        a=np.zeros((4,13),dtype=np.int8)
        a[0,[0,3]]=[-1,1]
        a[1,10]=1
        a[2,3]=1
        a[3,4]=1
        side,slots=m.first(a,np.array([13,13,7,7]))
        np.testing.assert_array_equal(side,[-1,0,1,0])
        self.assertEqual(slots[0],2)
        self.assertEqual(slots[2],5)

    def test_lato_e_costi(self):
        g,b,s=m.costs(np.array([100.,100.,100.]),np.array([100.,101.,99.]),np.array([1,1,-1],dtype=np.int8))
        np.testing.assert_allclose(g,[0,10,10])
        np.testing.assert_allclose(b,[-.9,9.099,9.101])
        np.testing.assert_allclose(s,[-2.6,7.397,7.403])

    def test_scelta_unica(self):
        d=pd.DataFrame({'symbol':['C','A','A','B'],'regola':['a','b','a','c'],
                        'score':[20,10,10,100],'idonea':[True,True,True,False]})
        self.assertEqual(m.choose(d),[0,2])

    def test_ora_poi_graduatoria(self):
        s=np.array([[1,1,1,0],[-1,1,1,0]])
        b=np.array([[3,4,5,0],[2,4,6,0]],dtype=np.int8)
        np.testing.assert_array_equal(m.priority(b,s,[1,0]),[0,1,0,-1])
        np.testing.assert_array_equal(m.priority(b,s,[]),[-1]*4)

    def test_drawdown(self):
        self.assertEqual(m.drawdown(np.array([-10.,5.,12.,-2.,-7.])),10)

    def test_statistica_congiunta(self):
        y=np.array([[3,-1,2],[-2,1,-4],[0,0,0]],float)
        obs,p,peaks=m.max_test(y,draws=123,seed=8)
        signs=2*np.random.default_rng(8).integers(0,2,(123,3))-1
        manual=[max(sum(x*r)/np.linalg.norm(x) if x.any() else 0 for x in y) for r in signs]
        np.testing.assert_allclose(manual,peaks,atol=1e-12)
        for j in range(3):
            self.assertAlmostEqual(p[j],(1+sum(v>=obs[j]-1e-12 for v in manual))/124)

    def test_calendario_e_soglie(self):
        t=pd.bdate_range('2022-01-03','2026-12-28')
        side=np.ones((3,len(t)),dtype=np.int8)
        side[1,np.flatnonzero(t.year<=2022)[39:]]=0
        side[2,np.flatnonzero((t.year>=2023)&(t.year<=2024))[24:]]=0
        g=np.full(side.shape,2.)
        a,b=m.stats(t,side,g,g-1,g-.5,1)
        self.assertEqual(a.idonea.tolist(),[True,False,False])
        self.assertEqual(b.shape,(3,24))
        self.assertAlmostEqual(a.fin_netto[0],b[0].sum())
        self.assertEqual(a.fin_netto[0]-a.fin_senza_3[0],3)

if __name__=='__main__':
    unittest.main()
