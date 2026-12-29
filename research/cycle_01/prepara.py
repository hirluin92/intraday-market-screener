"""Normalizza i dati privati del primo ciclo. Tutti gli orari dei file sono UTC."""
from pathlib import Path
import argparse, json, zipfile
import pandas as pd
import numpy as np

FAST = 'SPY AAPL AMD AMZN NVDA TSLA'.split()
COLS = ['open','high','low','close','volume']

def calendar(root):
    cal=pd.read_csv(root/'calendario.csv')
    dates=pd.DatetimeIndex(pd.to_datetime(cal.date,utc=True)).tz_localize(None)
    t0=pd.DatetimeIndex(pd.to_datetime(cal.market_open,utc=True))
    t1=pd.DatetimeIndex(pd.to_datetime(cal.market_close,utc=True))
    n=np.asarray((t1-t0)/pd.Timedelta(minutes=30),int)
    assert np.isin(n,[7,13]).all() and dates.is_unique and dates.is_monotonic_increasing
    j=np.arange(13)[None,:]<n[:,None]
    times=t0.repeat(n)+pd.to_timedelta(30*np.nonzero(j)[1],unit='min')
    return dates,n,j,times

def check(df):
    return (np.isfinite(df[COLS]).all(axis=1)&(df.low>0)&(df.volume>0)&
            (df.low<=df[['open','close']].min(axis=1))&(df.high>=df[['open','close']].max(axis=1)))

def daily(root,syms,report):
    dates=pd.DatetimeIndex(pd.read_csv(root/'sedute.csv',parse_dates=['date']).date)
    assert dates.is_unique and dates.is_monotonic_increasing
    panel,qa,gaps={},[],[]
    for s in syms:
        fs=[]
        for ad in ['split','raw']:
            df=pd.read_csv(root/'ref'/f'{s}_{ad}.csv',parse_dates=['date'],index_col='date')
            assert df.index.is_unique and df.index.is_monotonic_increasing and df.index.isin(dates).all(),s
            fs.append(df.reindex(dates))
        adj,raw=fs
        valid=check(adj)&check(raw)
        for t in dates[~valid & (dates>=adj.first_valid_index())]:
            gaps.append((s,t.date(),'missing' if pd.isna(adj.loc[t,'open']) else 'invalid'))
        panel[s]=adj.where(valid)
        # Anche minime differenze nei prezzi rettificati si riflettono nei rendimenti.
        diff=1e4*(adj.close/adj.open-raw.close/raw.open).abs()
        qa.append([s,str(adj.first_valid_index().date()),int(valid.sum()),int((dates<adj.first_valid_index()).sum()),int(((dates>=adj.first_valid_index())&~valid).sum()),diff[valid].max(),int((diff[valid]>10).sum())])
    pd.DataFrame(qa,columns=['symbol','inizio','valide','prima_dell_inizio','mancanti_o_invalide','max_scarto_bp_raw_split','oltre_10bp']).to_csv(report/'copertura_giorni.csv',index=False)
    pd.DataFrame(gaps,columns=['symbol','data','motivo']).to_csv(report/'buchi_giorni.csv',index=False)
    return dates,panel

def aggregate(root,archive):
    dates,n,_,times=calendar(root)
    out=root/'dati'
    out.mkdir(exist_ok=True)
    with zipfile.ZipFile(archive) as z:
        for s in FAST:
            m=pd.concat([pd.read_csv(z.open(d+'/'+s+'.csv'),usecols=['timestamp','symbol']+COLS) for d in ['clean','dicembre-riservato']],ignore_index=True)
            ts=pd.DatetimeIndex(pd.to_datetime(m.timestamp,utc=True))
            assert ts.is_unique and ts.is_monotonic_increasing and (ts==ts.floor('min')).all() and m.symbol.eq(s).all()
            assert ts.floor('30min').isin(times).all()
            assert check(m).all()
            g=m.groupby(ts.floor('30min'))
            df=g.agg(dict(open='first',high='max',low='min',close='last',volume='sum'))
            df=df.loc[g.size()==30].copy()
            rf=[pd.read_csv(root/'ref'/f'{s}_{ad}.csv',parse_dates=['date'],index_col='date').close.reindex(dates) for ad in ('raw','split')]
            ratio=rf[0]/rf[1]
            assert ((ratio-ratio.round()).abs()<.03).all() and (ratio.round()>=1).all()
            f=ratio.round().reindex(df.index.normalize().tz_localize(None)).to_numpy()
            df[COLS[:4]]=df[COLS[:4]].div(f,axis=0)
            df['volume']*=f
            df.to_csv(out/f'{s}.csv',date_format='%Y-%m-%dT%H:%M:%SZ',index_label='timestamp',float_format='%.10f')
            print(s,len(df),len(times)-len(df),flush=True)

def intra(root,syms,report,day):
    dates,n,mask,times=calendar(root)
    panel,qa,gaps={ },[],[]
    for s in syms:
        x=pd.concat([pd.read_csv(root/'chunks'/f'{s}_{year}.csv',names=['timestamp']+COLS) for year in sorted(set(dates.year))])
        x.index=pd.DatetimeIndex(pd.to_datetime(x.pop('timestamp'),utc=True))
        assert x.index.is_unique and x.index.is_monotonic_increasing and x.index.isin(times).all(),s
        x=x.reindex(times)
        valid=check(x)
        for t in times[~valid]:
            gaps.append((s,t.isoformat(),'missing' if pd.isna(x.loc[t,'open']) else 'invalid'))
        x=x.where(valid)
        rec=dict(dates=dates.to_numpy(),symbol=s)
        for key in COLS:
            a=np.full(mask.shape,np.nan)
            a[mask]=x[key]
            rec[key]=a
        panel[s]=rec
        dc=day[s].reindex(dates)
        odiff=abs(rec['open'][:,0]/dc.open.to_numpy()-1)*10000
        cdiff=abs(rec['close'][np.arange(len(n)),n-1]/dc.close.to_numpy()-1)*10000
        qa.append([s,len(times),int(valid.sum()),int((~valid).sum()),int((np.isfinite(rec['open']).sum(axis=1)!=n).sum()),float(np.nanmax(odiff)),float(np.nanmax(cdiff)),int((odiff>50).sum()),int((cdiff>50).sum())])
    pd.DataFrame(qa,columns=['symbol','attese','valide','mancanti_o_invalide','sedute_lacunose','max_open_bp','max_close_bp','open_oltre_50bp','close_oltre_50bp']).to_csv(report/'copertura_30m.csv',index=False)
    pd.DataFrame(gaps,columns=['symbol','timestamp','motivo']).to_csv(report/'buchi_30m.csv',index=False)
    return dates,n,panel

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--root',type=Path,default=Path('.'))
    p.add_argument('--archivio',type=Path,required=True)
    args=p.parse_args()
    aggregate(args.root,args.archivio)
