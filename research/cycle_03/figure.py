"""I segnali leggono solo la prima ora. Nessuna funzione invia ordini."""
from pathlib import Path
import numpy as np
import pandas as pd

GROUPS={'A':['AAPL','AMD','AMZN','NVDA','TSLA'],'B':['ABNB','PLTR','SHOP','UBER']}
NAMES=['rottura','ritorno','conferma','falsa','vwap','bandiera','doppio']
RULES=[d+'_'+n for d in ['L','S'] for n in NAMES]
SLOTS=list(range(0,60,5))
BASIC=['r15','r30','r60','range','pos','dist','v15','v30']

def calendario(root):
    cal=pd.read_csv(Path(root)/'calendario.csv')
    dur=pd.to_datetime(cal.market_close)-pd.to_datetime(cal.market_open)
    dates=cal.loc[dur==pd.Timedelta(minutes=390),'date'].str[:10]
    assert dates.is_unique and dates.is_monotonic_increasing and dates.iloc[-1]=='2026-12-28'
    return pd.Index(dates,name='date')

def load(root,sym,dates):
    df=pd.read_csv(Path(root)/'barre'/(sym+'.csv'))
    assert not df.duplicated(['date','m']).any()
    assert df.date.isin(dates).all() and df.m.isin(SLOTS+[65,120,360]).all()
    early=df.loc[df.m<60]
    assert np.isfinite(early[['o','h','l','c','v','vw']].to_numpy()).all()
    assert (early[['o','h','l','c','v','vw']]>0).all().all() and (df.o>0).all()
    assert (early.h>=early[['o','c','l']].max(axis=1)).all()
    assert (early.l<=early[['o','c','h']].min(axis=1)).all()
    a=df.pivot(index='date',columns='m').reindex(dates)
    mat={k:a[k].reindex(columns=SLOTS).to_numpy(float) for k in ('o','h','l','c','v','vw')}
    prices=a.o.reindex(columns=[65,120,360]).set_axis(['entry','early','exit'],axis=1)
    return mat,prices

def basis(a):
    op=a['o'][:,0]
    h=a['h'].max(axis=1)
    l=a['l'].min(axis=1)
    c=a['c']
    v=a['v'].cumsum(axis=1)
    w=(a['vw']*a['v']).cumsum(axis=1)/v
    pos=np.divide(c[:,-1]-l,h-l,out=np.full_like(op,.5),where=h>l)
    b=np.column_stack([c[:,2]/op-1,c[:,5]/op-1,c[:,-1]/op-1,(h-l)/op,
                       pos,(c[:,-1]-w[:,-1])/op,v[:,2]/v[:,-1],v[:,5]/v[:,-1]])
    return b,w

def detect(a,w,spy,s):
    """Simmetria dei segni. La soglia di prezzo si riferisce sempre all'apertura positiva."""
    op=a['o'][:,0]
    h,l=(a['h'],a['l']) if s==1 else (-a['l'],-a['h'])
    c=a['c']*s
    w=w*s
    H=h[:,:3].max(axis=1)
    L=l[:,:3].min(axis=1)
    R=H-L
    last=c[:,-1]
    br=last>H
    ret=np.zeros(len(op),bool)
    for j in range(4,11):
        prior=c[:,3:j].max(axis=1)>H
        touch=(l[:,j]>=H-.2*R)&(l[:,j]<=H+.1*R)&(c[:,j]>H)
        ret|=prior&touch&(c[:,j+1:].max(axis=1)>h[:,j])&br
    conf=ret&(spy[:,2]*s>0)&(spy[:,5]*s>0)
    fake=(c[:,3:11].min(axis=1)<L)&(last>(H+L)/2)&(last<=H)
    vwap=(c[:,5]<=w[:,5]-.002*op)&(c[:,6:10]>w[:,6:10]).any(axis=1)
    vwap&=(c[:,10:]>w[:,10:]).all(axis=1)&(w[:,-1]>w[:,9])
    flag=(c[:,2]-s*op>=.005*op)&(h[:,3:6].max(axis=1)<=H)
    flag&=(l[:,3:6].min(axis=1)>(s*op+c[:,2])/2)&br
    ext=(l[:,1:-1]<l[:,:-2])&(l[:,1:-1]<l[:,2:])
    double=np.zeros(len(op),bool)
    for i in range(1,8):
        for j in range(i+3,11):
            peak=h[:,i+1:j].max(axis=1)
            double|=(ext[:,i-1]&ext[:,j-1]&(np.abs(l[:,i]-l[:,j])<=.0015*op)
                     &(peak>=np.maximum(l[:,i],l[:,j])+.003*op)&(last>peak))
    return np.column_stack([br,ret,conf,fake,vwap,flag,double])&(R[:,None]>0)

def profit(entry,exit_,side=1,stress=False):
    ratio=exit_/entry
    fee,slip=(2,.0003) if stress else (.70,.0001)
    return side*1000*(ratio-1)-fee-1000*slip*(1+ratio)

def frame(root):
    dates=calendario(root)
    sm,_=load(root,'SPY',dates)
    spy,_=basis(sm)
    frames=[]
    for group,syms in GROUPS.items():
        for k,sym in enumerate(syms):
            a,p=load(root,sym,dates)
            b,w=basis(a)
            x=pd.DataFrame(np.column_stack([b,spy]),index=dates,columns=BASIC+['spy_'+n for n in BASIC])
            x['valid']=x.notna().all(axis=1)
            flags=np.column_stack([detect(a,w,spy,d) for d in [1,-1]])
            x[RULES]=flags&x.valid.to_numpy()[:,None]
            x['symbol']=sym
            x['group']=group
            x['priority']=(k-np.arange(len(x)))%len(syms)
            x=x.join(p)
            for s,side in [('L',1),('S',-1)]:
                x[s]=profit(x.entry,x.exit,side)
                x[s+'stress']=profit(x.entry,x.exit,side,True)
                x[s+'early']=profit(x.entry,x.early,side)
            frames.append(x if group=='A' else x.loc['2023-01-01':])
    result=pd.concat(frames).reset_index()
    result['year']=result.date.str[:4].astype(int)
    return result
