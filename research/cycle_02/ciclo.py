"""Trasferimento storico su nuovi titoli. Usa solo file privati, senza rete."""
import argparse
import json
from pathlib import Path
import numpy as np
import pandas as pd

DAY = ['notte','settore','trend','volatilita','ridge','vicini']
BREAK = ['orb','orb_volume','orb_pre','orb_due']
NAMES = DAY + BREAK
OHLCV = ['open','high','low','close','volume']

def load_json(p):
    return json.loads(p.read_text(encoding='utf-8'))

def valid(x):
    return ((x.volume>0)&(x.low>0)&(x.low<=x.open)&(x.low<=x.close)&(x.high>=x.open)&(x.high>=x.close)&np.isfinite(x[OHLCV]).all(axis=1))

def bars(root, s, dates, adjustment='split'):
    t=pd.read_csv(root/'ref'/f'{s}_{adjustment}.csv',index_col='date',parse_dates=['date'])
    if not (t.index.is_unique and t.index.is_monotonic_increasing and t.index.isin(dates).all()):
        raise ValueError(f'Calendario inatteso per {s}')
    return t.where(valid(t)).reindex(dates)

def pnl(x,y):
    r=y/x
    g=1000.*(r-1)
    return g,g-.70-.10*(1+r),g-2.-.30*(1+r)

def buy(d):
    noche=np.log(d.open/d.close.shift()).rolling(20).sum()
    dia=np.log(d.close/d.open).rolling(20).sum()
    return ((noche>0)&(dia<0)).shift(1,fill_value=False)

def regimes(spy):
    v=np.log(spy.close/spy.close.shift()).shift(1)
    score=v.rolling(20).sum()/v.abs().rolling(20).sum()
    vol=v.rolling(20).std()*np.sqrt(252)
    return pd.DataFrame(dict(direzione=np.select([score>=.25,score<=-.25],['salita','discesa'],'laterale'),
                        fascia_vol=np.where(vol>=.20,'alta','bassa'),indice_trend=score,volatilita_spy=vol),index=spy.index)

def daily(root,out,dates,group,old,spy):
    rows=[]
    for sector in sorted(set(group.values())):
        for s in old[sector].split():
            d=bars(root,s,dates)
            p=pnl(d.open,d.close)[1]
            for y in [2022,2024]:
                z=p[buy(d)&(dates.year<=y)].dropna()
                rows.append([y,sector,len(z),z.sum()])
    ranks=pd.DataFrame(rows,columns=['fino','gruppo','n','somma']).groupby(['fino','gruppo'],as_index=False).sum()
    ranks['media']=ranks.somma/ranks.n
    ranks=ranks.sort_values(['fino','media','gruppo'],ascending=[True,False,True])
    ranks['rango']=ranks.groupby('fino').cumcount()+1
    ranks.to_csv(out/'ranghi.csv',index=False)
    opp=[]
    for s,g in group.items():
        d=bars(root,s,dates)
        raw=bars(root,s,dates,'raw')
        ok=buy(d)&(dates.year>=2023)
        rows=pd.DataFrame(dict(symbol=s,gruppo=g,ingresso=d.open,uscita=d.close,
                           netto_grezzo=pnl(raw.open,raw.close)[1],spy=pnl(spy.open,spy.close)[1]))
        opp.append(rows.loc[ok].rename_axis('data').reset_index())
    a=pd.concat(opp,ignore_index=True)
    preds=pd.read_csv(out/'previsioni.csv',parse_dates=['data'])
    a=a.merge(preds,on=['data','symbol'],how='outer',indicator=True,validate='one_to_one')
    if not a['_merge'].eq('both').all():raise ValueError('Previsioni e segnali disallineati')
    a=a.drop(columns='_merge').join(regimes(spy),on='data')
    a['notte']=True
    a['settore']=False
    for until in [2022,2024]:
        keep=ranks.loc[(ranks.rango<=2)&(ranks.fino==until),'gruppo']
        a.loc[a.data.dt.year.between(until+1,until+2),'settore']=a.gruppo.isin(keep)
    a['trend']=a.direzione=='salita'
    a['volatilita']=a.fascia_vol=='alta'
    for k in ['ridge','vicini']:
        a[k+'_stima']=a[k]
        a[k]=a[k]>0.
    a['inizio']='09:30'
    a['fine']=np.where(a.data.isin(early_closes(root)),'13:00','16:00')
    return a

def early_closes(root):
    d=pd.read_csv(root/'calendario.csv')
    return pd.to_datetime(d.loc[(pd.to_datetime(d.market_close)-pd.to_datetime(d.market_open))<pd.Timedelta('6h'),'date'],utc=True).dt.tz_localize(None)

def first_break(o,h,l,c,ok):
    intact=np.logical_and.accumulate(ok[:,:60],axis=1)
    upper=h[:,:5].max(axis=1,keepdims=True)
    lower=l[:,:5].min(axis=1,keepdims=True)
    b=c[:,5:60]
    side=np.where(b>upper,1,np.where(b<lower,-1,0))*intact[:,5:60]
    j=np.argmax(side!=0,axis=1)
    direction=side[np.arange(len(o)),j]
    return direction,j+7,intact[:,-1]

def minute_source(root,s,cal):
    labels=['t']+OHLCV+['vw']
    frames=[]
    for i in range(0,len(cal),10):
        d=pd.read_csv(root/'minutes'/f'{s}_{i}.csv',names=labels)
        if not d.t.str[:10].isin(cal.data.iloc[i:i+10].dt.strftime('%Y-%m-%d')).all():
            raise ValueError(f'Intervallo inatteso {s} {i}')
        frames.append(d)
    m=pd.concat(frames,ignore_index=True)
    m.index=pd.DatetimeIndex(pd.to_datetime(m.pop('t'),utc=True))
    assert m.index.is_monotonic_increasing and m.index.is_unique and (m.index==m.index.floor('min')).all()
    return m

def rolling_activity(x):
    x=pd.Series(x,dtype=float)
    return (x/x.shift(1).rolling(20,min_periods=20).median()).to_numpy()

def minute(root,out,group,universe,spy,first_year=2025):
    cal=pd.read_csv(root/'calendario.csv')
    cal['data']=pd.to_datetime(cal.date.str[:10])
    cal=cal[(cal.data>=pd.Timestamp(first_year-1,11,18))&(cal.data.dt.year<=first_year+1)].reset_index(drop=True)
    src=root if first_year==2025 else root/'antecedente'
    days=pd.DatetimeIndex(cal.data)
    t0=pd.DatetimeIndex(pd.to_datetime(cal.market_open,utc=True))
    t1=pd.DatetimeIndex(pd.to_datetime(cal.market_close,utc=True))
    times=t0.repeat(62)+pd.to_timedelta(np.tile(np.arange(62),len(t0)),unit='min')
    test=(days.year>=first_year)&((t1-t0)==pd.Timedelta(minutes=390))
    bench=pd.read_csv(src/'spy_minuti.csv',parse_dates=['timestamp'],index_col='timestamp')['open']
    opp=[]; qc=[]
    for s in universe:
        m=minute_source(src,s,cal)
        eligible=valid(m)&(m.vw>0)&np.isfinite(m.vw)
        start=t0[days.get_indexer(m.index.normalize().tz_localize(None))]
        before=(m.index>=start-pd.Timedelta(minutes=330))&(m.index<start)
        pre=(m.volume*m.vw)[before&eligible]
        g=pre.groupby(pre.index.tz_localize(None).normalize())
        n=g.count().reindex(days,fill_value=0)
        pv=rolling_activity(g.sum().reindex(days).where(n>=5))
        b=m.reindex(times)
        o,h,l,c,v,w=[b[k].to_numpy().reshape(-1,62) for k in OHLCV+['vw']]
        good=valid(b).to_numpy().reshape(-1,62)
        d,j,intact=first_break(o,h,l,c,good)
        turnover=np.where(good[:,:5]&(w[:,:5]>0),v[:,:5]*w[:,:5],np.nan).sum(axis=1)
        vr=rolling_activity(turnover)
        entry=t0+pd.to_timedelta(j,unit='min')
        end=t1-pd.Timedelta(minutes=30)
        ask=m.open.reindex(entry).to_numpy()
        exit_px=m.open.reindex(end).to_numpy()
        ab=bench.reindex(entry).to_numpy()
        xy=bench.reindex(end).to_numpy()
        frame=pd.DataFrame(dict(data=days,symbol=s,gruppo=group[s],ingresso=ask,uscita=exit_px,spy=pnl(ab,xy)[1],
                          inizio=entry.tz_convert('America/New_York').strftime('%H:%M'),fine='15:30',orb=True,
                          rapporto_5=vr,rapporto_pre=pv,barre_pre=n.to_numpy(),orb_volume=vr>=1.5,orb_pre=pv>=2,
                          orb_due=(vr>=1.5)&(pv>=2)))
        q=frame[['data','symbol','rapporto_5','rapporto_pre','barre_pre']].copy()
        q['barre_entro_1032']=good.sum(axis=1)
        q['primosegno']=d
        q['finestra_incompleta']=(d==0)&~intact
        q['uscita_presente']=np.isfinite(exit_px)
        qc.append(q[test])
        opp.append(frame[test&(d==1)])
    pd.concat(qc,ignore_index=True).to_csv(out/'copertura_minuti.csv',index=False)
    return pd.concat(opp,ignore_index=True).join(regimes(spy),on='data')

def prioritize(a,ids,universe,dates):
    """Si ordina prima di utilizzare i prezzi dei minuti futuri."""
    a=a.copy()
    order={s:j for j,s in enumerate(sorted(universe))}
    a['priorita']=(a.symbol.map(order)-dates.get_indexer(a.data))%len(order)
    a=a.sort_values(['data','inizio','priorita'])
    assert not a.duplicated(['symbol','data']).any()
    a['lordo'],a['netto'],a['stress']=pnl(a.ingresso,a.uscita)
    chosen=[]
    for name in ids:
        take=a.loc[a[name]].drop_duplicates('data').copy()
        take.insert(0,'conto',name)
        chosen.append(take)
    return a,pd.concat(chosen,ignore_index=True)

def stats(x):
    v=x.netto.dropna().to_numpy()
    c=np.cumsum(np.r_[0.,v])
    matched=x.dropna(subset=['spy','netto'])
    return dict(n=len(v),non_misurabili=len(x)-len(v),lordo=x.lordo.sum(),netto=v.sum(),stress=x.stress.sum(),
                senza3=np.sort(v)[:-3].sum(),dd=(np.maximum.accumulate(c)-c).max(),
                media=v.mean() if len(v) else np.nan,positivi=int((v>0).sum()),gg_spy=len(matched),
                spy=matched.spy.sum(),differenza_spy=(matched.netto-matched.spy).sum(),
                peggiore=min(v,default=np.nan),migliore=max(v,default=np.nan))

def compare(trades,dates,out):
    summaries=[]
    for name in NAMES:
        a=trades[trades.conto==name]
        for period,mask in [('intermedio',a.data.dt.year<2025),('finale',a.data.dt.year>=2025),
                            ('2025',a.data.dt.year==2025),('2026',a.data.dt.year==2026)]:
            if name in BREAK and period=='intermedio':continue
            summaries.append(dict(conto=name,periodo=period,**stats(a[mask])))
    z=pd.DataFrame(summaries)
    z.to_csv(out/'conti.csv',index=False)
    acc=trades.pivot(index='data',columns='conto',values='netto').reindex(index=dates[dates.year>=2025],columns=NAMES).fillna(0.)
    acc.to_csv(out/'giorni.csv')
    months=acc.groupby(acc.index.to_period('M')).sum()
    months.to_csv(out/'mesi.csv')
    x=months.to_numpy()
    assert x.shape==(24,10)
    norm=np.linalg.norm(x,axis=0)
    xm=x/np.where(norm==0,1,norm)
    stat=xm.sum(axis=0)
    flips=np.random.default_rng(20261229).integers(0,2,(50000,24))*2.-1
    perm=flips@xm
    res=pd.DataFrame(dict(conto=NAMES,statistica=stat,p_corretto=(1+(perm.max(axis=1)[:,None]>=stat-1e-12).sum(axis=0))/50001))
    for label in ('intermedio','2025','2026','finale'):
        res[label]=res.conto.map(z[z.periodo==label].set_index('conto').netto)
    fin=z[z.periodo=='finale'].set_index('conto').loc[NAMES].reset_index()
    res['economici']=(fin.n>=50)&(fin.stress>0)&(fin.senza3>0)&(res['2025']>0)&(res['2026']>0)&((res.intermedio>0)|res.conto.isin(BREAK))
    res['supera']=res.economici&(res.p_corretto<=.05)
    res.to_csv(out/'controllo.csv',index=False)
    rng=np.random.default_rng(20261230)
    offsets=rng.integers(0,24,(20000,24))
    dist=x[offsets].sum(axis=1)
    for k,ref in enumerate([0]*6+[6]*4):
        res.loc[k,'netto_q025'],res.loc[k,'netto_q975']=np.quantile(dist[:,k],[.025,.975])
        res.loc[k,'delta_base']=x[:,k].sum()-x[:,ref].sum()
        res.loc[k,'delta_q025'],res.loc[k,'delta_q975']=np.quantile(dist[:,k]-dist[:,ref],[.025,.975])
    res.to_csv(out/'incertezza.csv',index=False)
    print(res[['conto','intermedio','2025','2026','finale','economici','p_corretto','supera']].round(3).to_string(index=False))

def diagnostics(days,opening,out):
    for raw,ids,frame in [(days,DAY,'giorno'),(opening,BREAK,'apertura')]:
        raw.to_csv(out/f'segnali_{frame}.csv',index=False)
        for key in ['gruppo','symbol','direzione','fascia_vol']:
            rows=[]
            for name in ids:
                for label,a in raw[raw[name]&(raw.data.dt.year>=2025)].groupby(key):
                    rows.append(dict(regola=name,**{key:label},date_distinte=a.data.nunique(),n=a.netto.count(),
                             media=a.netto.mean(),media_stress=a.stress.mean(),media_spy=a.spy.mean(),percentuale_positivi=100*a.netto.gt(0).mean()))
            pd.DataFrame(rows).to_csv(out/f'{frame}_{key}.csv',index=False)
    rows=[]
    for k in ['ridge','vicini']:
        for period,mask in [('intermedio',days.data.dt.year<=2024),('finale',days.data.dt.year>=2025)]:
            for tag,m in [('accettati',days[k]),('scartati',~days[k])]:
                d=days[mask&m]
                rows.append(dict(modello=k,periodo=period,sottoinsieme=tag,n=len(d),stima=d[k+'_stima'].mean(),realizzato=d.netto.mean()))
    pd.DataFrame(rows).to_csv(out/'qualita_previsioni.csv',index=False)

def run(root,out):
    out.mkdir(exist_ok=True,parents=True)
    group={s:g for g,ss in load_json(root/'nuovi.json').items() for s in ss.split()}
    old=load_json(root/'gruppi.json')
    universe=load_json(root/'minuti.json')
    assert len(group)==36 and len(universe)==8 and set(group).isdisjoint(' '.join(old.values()).split())
    dates=pd.DatetimeIndex(pd.read_csv(root/'sedute.csv',parse_dates=['date']).date)
    spy=bars(root,'SPY',dates)
    day=daily(root,out,dates,group,old,spy)
    opening=minute(root,out,group,universe,spy)
    a,b=prioritize(day,DAY,group,dates)
    c,d=prioritize(opening,BREAK,universe,dates)
    trades=pd.concat([b,d],ignore_index=True)
    assert not trades.duplicated(['data','conto']).any()
    trades.to_csv(out/'operazioni.csv',index=False)
    diagnostics(a,c,out)
    compare(trades,dates,out)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--root',type=Path,default=Path('.'))
    p.add_argument('--output',type=Path,default=Path('esiti'))
    a=p.parse_args()
    run(a.root,a.output)
