"""Rebuild split-normalized signal bars from the private SIP minute archive. No network."""
import argparse
from pathlib import Path
import numpy as np
import pandas as pd
import pandas_market_calendars as cal

SYMBOLS = ('SPY','AAPL','AMD','AMZN','NVDA','TSLA')
# Effective dates, new shares per old share. Validate against daily raw/split inputs if supplied.
CHANGES = {'AAPL':[('2020-08-31',4)],'TSLA':[('2020-08-31',5),('2022-08-25',3)],
           'NVDA':[('2021-07-20',4),('2024-06-10',10)],'AMZN':[('2022-06-06',20)]}
def factor(sym, days):
    f=np.ones(len(days),dtype=int)
    for date,ratio in CHANGES.get(sym,()):
        f[np.asarray(days)<date]*=ratio
    return f

def run(root, out, daily=None):
    out.mkdir(parents=True,exist_ok=True)
    sch=cal.get_calendar("NYSE").schedule("2020-01-01","2026-12-28")
    dates=sch.index.strftime('%Y-%m-%d').to_numpy()
    start=sch.market_open.to_numpy(dtype='datetime64[m]').astype('int64')
    n=(sch.market_close.to_numpy(dtype='datetime64[m]').astype('int64')-start)
    assert len(sch)==1756 and set(n)=={210,390}
    for sym in SYMBOLS:
        f=factor(sym,dates)
        if daily:
            ref=pd.read_csv(daily/(sym+'.csv')).set_index('date').loc[dates]
            assert ((ref.raw/ref.split-f).abs()<0.03).all()
        reserve=root/'dicembre-riservato'
        if not reserve.exists():reserve=root/'reserved'
        m=pd.concat([pd.read_csv(x/(sym+'.csv')) for x in [root/'clean',reserve]],ignore_index=True)
        ts=pd.to_datetime(m.timestamp,utc=True)
        t=ts.to_numpy(dtype='datetime64[m]').astype('int64')
        i=np.searchsorted(start,t,side='right')-1
        elapsed=t-start[i]
        assert (np.diff(t)>0).all() and (i>=0).all() and (elapsed>=0).all() and (elapsed<n[i]).all() and m.symbol.eq(sym).all()
        cols=['open','high','low','close']
        m[cols]=m[cols].to_numpy()/f[i,None]
        m.volume=m.volume*f[i]
        for width,name in [(60,'1h'),(15,'15m'),(5,'5m')]:
            key=start[i]+elapsed//width*width
            g=m.groupby(key)
            arr=g.agg({'timestamp':'first','symbol':'first','open':'first','high':'max','low':'min','close':'last','volume':'sum'})
            ri=np.searchsorted(start,arr.index,side='right')-1
            keep=g.size()==np.minimum(width,n[ri]+start[ri]-arr.index.to_numpy())
            path=out/f'{sym}_{name}.csv'
            arr.loc[keep].to_csv(path.with_suffix('.tmp'),index=False,float_format='%.10f')
            path.with_suffix('.tmp').replace(path)
            print(sym,name,int(keep.sum()),flush=True)
if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument('--data',type=Path,required=True)
    p.add_argument('--out',type=Path,default=Path('bars'))
    p.add_argument('--daily',type=Path)
    a=p.parse_args()
    run(a.data,a.out,a.daily)
