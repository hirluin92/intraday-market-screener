"""Reprice the backend's original levels on real minute bars, offline only.
No broker or order routing, no database, no network. Run from the data workspace.
"""
import argparse, ctypes
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import pandas as pd
import pandas_market_calendars as cal
from app.services.opportunity_validator import validate_opportunity
from app.services.opportunities import _price_stale_fields
from app.services.pattern_staleness import compute_pattern_staleness_fields
from app.core.constants.patterns import VALIDATED_PATTERNS_1H,VALIDATED_PATTERNS_5M
from bars_original import SYMBOLS, factor
from plans_original import spy_regimes

WIDTH={'5m':5,'15m':15,'1h':60}
NY='America/New_York'
FILL=['end','fill','price','x1','x2','end1','why1','why2','missing']
PRICES=['entry_price','stop_loss','take_profit_1','take_profit_2']

def times(v):
    return v.to_numpy(dtype='datetime64[m]').astype('int64')

def paths(x,m,trail=True):
    lib=ctypes.CDLL(str(Path(__file__).with_name('fills.so').resolve()))
    fn=lib.evaluate
    arr=np.ctypeslib.ndpointer(dtype=np.float64, ndim=2, flags='C_CONTIGUOUS')
    fn.argtypes=[ctypes.c_int,ctypes.c_int,arr,arr,arr,ctypes.c_int]
    x=np.ascontiguousarray(x,dtype='float64')
    m=np.ascontiguousarray(m,dtype='float64')
    assert x.shape==(len(x),9) and m.shape==(len(m),4)
    out=np.zeros_like(x)
    err=fn(len(x), len(m), m,x,out,int(trail))
    if err: raise ValueError(f'path error {err}')
    return out

class Tape:
    def __init__(self,root,sym):
        self.sym=sym
        s=cal.get_calendar("NYSE").schedule("2020-01-01","2026-12-28")
        self.start=times(s.market_open)
        self.end=times(s.market_close)
        self.scale=factor(sym,s.index.strftime('%Y-%m-%d'))
        self.t=np.arange(self.start[0],self.end[-1]+1)
        self.t=(self.start[:,None]+np.arange(390)).ravel()
        reserve=root/'dicembre-riservato'
        if not reserve.exists():reserve=root/'reserved'
        d=pd.concat([pd.read_csv(x/f'{sym}.csv',usecols=['timestamp','open','high','low','close'])
                     for x in (root/'clean',reserve)],ignore_index=True)
        ts=times(pd.to_datetime(d.timestamp,utc=True))
        day=np.searchsorted(self.start,ts,side='right')-1
        self.m=np.full((390*len(s),4),np.nan)
        self.m[day*390+ts-self.start[day]]=d[['open','high','low','close']].to_numpy()
        assert (ts<self.end[day]).all() and (np.diff(ts)>0).all()
        assert np.isfinite(self.m[np.arange(len(s))*390+self.end-self.start-1,0]).all()

def filters(df,key,regime,curr):
    # Reuse the production validator, not a second implementation of its rules.
    pos=pd.read_parquet(f'positions/{key}.parquet')
    tf=key.split('_')[1]
    sel=VALIDATED_PATTERNS_1H if tf=='1h' else VALIDATED_PATTERNS_5M if tf=='5m' else set()
    df['bucket']=df.pattern_name.isin(sel)
    df['validator']=False
    df['fresh']=False
    df['allowed']=False
    df['decision']='excluded'
    df['no_spy']=False
    part=df[df.bucket & df.eligible]
    results=[]
    for r in part.itertuples():
        p=float(pos.original.iat[r.i]) if r.known_i>r.i else float(pos.causal.iat[r.i])
        kwargs=dict(symbol=r.symbol,timeframe=tf,provider='alpaca',pattern_name=r.pattern_name,
                    direction=r.direction,timestamp=r.timestamp,pattern_strength=r.pattern_strength,
                    risk_pct=abs(r.entry_price-r.stop_loss)/r.entry_price*100,
                    ind=SimpleNamespace(price_position_in_range=p if np.isfinite(p) else None),
                    final_score=r.final_score,screener_score=r.screener_score,confluence_count=1)
        decision=validate_opportunity(regime_filter=regime,**kwargs)[0]
        none=validate_opportunity(regime_filter=None,**kwargs)[0]
        age=compute_pattern_staleness_fields(r.known_timestamp,r.timestamp,tf)[1]
        stale=_price_stale_fields(curr[r.known_i],r.entry_price,r.direction,1.,r.stop_loss)[0]
        fresh=not (age or stale)
        results.append((decision=='execute',fresh,decision=='execute' and fresh,
                        decision,none=='execute' and fresh))
    if results:
        for i,k in enumerate(['validator','fresh','allowed','decision','no_spy']):
            df.loc[part.index,k]=[r[i] for r in results]

def prepare(key,tape,regime,us=False,delay=1):
    tf=key.split('_')[1]; w=WIDTH[tf]
    src='plans_us' if us else 'plans'
    src=Path(src)/f'{key}.parquet'
    if not src.exists(): raise FileNotFoundError(src)
    d=pd.read_parquet(src,filters=[('mode','==','causal'),('i','>=',50)])
    if not len(d):return
    curr=pd.read_csv(f'bars/{key}.csv',usecols=['close']).close.to_numpy()
    filters(d,key,regime,curr)
    t0=times(d.timestamp); t1=times(d.known_timestamp)
    day=np.searchsorted(tape.start,t1,side='right')-1
    decision=np.minimum(tape.end[day],t1+w)
    a=decision+delay
    z=tape.end[day]-1
    same_day=t0>=tape.start[day]
    d['same_day']=same_day
    d['time_ok']=same_day & (a<z)
    d['within_scan']=d.time_ok & (a<t0+(1+d.scan)*w)
    d['active']=a
    d['side']=np.where(d.trade_direction=='long',1,-1)
    d['hour']=d.timestamp.dt.tz_convert(NY).dt.hour
    d['v6']=d.pattern_name.isin(VALIDATED_PATTERNS_5M) & d.pattern_strength.ge(.6) & (
        (tf=='1h') | ((tf=='5m') & d.hour.between(11,15)))
    d['driver']='us' if us else 'native'
    # Convert the adjusted plans back to unadjusted tradable prices.
    prices=np.round(np.rint(d[PRICES].to_numpy()*tape.scale[day,None]/.01)*.01,2)
    d[PRICES]=prices
    e,s,p,q=prices.T
    side=d.side.to_numpy()
    d['levels']=((e-s)*side>0)&((p-e)*side>0)&((q-p)*side>=0)&(prices.min(axis=1)>0)
    d['ready']=d.eligible & d.time_ok & d.levels
    audit=d.groupby(['driver','symbol','timeframe','pattern_name']).agg(
        signals=('i','size'),plans=('eligible','sum'),ui=('ui_ok','sum'),
        execute=('validator','sum'),fresh_execute=('allowed','sum'),ready=('ready','sum'))
    audit.to_csv(f'paths/{key}{"_us" if us else ""}_audit.csv')
    idx=d.ready.to_numpy()
    u=d.loc[idx,['driver','symbol','timeframe','pattern_name','timestamp','known_timestamp',
         'active','side',*PRICES,'pattern_strength','ui_ok','v6','allowed','validator','no_spy',
         'within_scan','bucket','hour','entry_strategy','final_score']].reset_index(drop=True)
    offsets=day*390-tape.start[day]
    x=np.column_stack([a+offsets,z+offsets,d.scan*w,d.hold*w,side,prices])[idx]
    def run(trail):
        y=paths(x,tape.m,trail)
        for k in (0,1,5):
            y[:,k]=np.where(y[:,k]<0,-1,y[:,k]-offsets[idx])
        return pd.DataFrame(y,columns=FILL)
    out=pd.concat([u,run(True)],axis=1)
    for k in ['end','fill','end1','why1','why2','missing']:out[k]=out[k].astype('int32')
    path=Path(f'paths/{key}{"_us" if us else ""}.parquet')
    out.to_parquet(path.with_suffix('.tmp'),index=False,compression='zstd')
    path.with_suffix('.tmp').replace(path)
    if not us and u.bucket.any():
        b=pd.concat([u,run(False)],axis=1)
        b[b.bucket].to_parquet(f'paths/{key}_static.parquet',index=False)
    print(path,len(d),len(out),int(out.allowed.sum()),int((out.allowed & out.fill.ge(0)).sum()),flush=True)
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--data',required=True,type=Path)
    p.add_argument('--tf',nargs='+',default=list(WIDTH))
    p.add_argument('--symbols',nargs='+',default=SYMBOLS)
    p.add_argument('--us',action='store_true')
    a=p.parse_args()
    Path('paths').mkdir(exist_ok=True)
    regime=spy_regimes(Path('.'))
    assert regime is not None, 'Supply inputs/SPY.csv with date and split close for each session'
    for sym in a.symbols:
        tape=Tape(a.data,sym)
        for tf in a.tf:prepare(f'{sym}_{tf}',tape,regime,a.us)
