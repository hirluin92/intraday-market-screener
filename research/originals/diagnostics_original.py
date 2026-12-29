"""Signal-level timing comparison and combined book, locked before interpreting outcomes."""
from pathlib import Path
import numpy as np
import pandas as pd
from portfolios import (VALIDATED_SYMBOLS_YAHOO,CUTOFF,DEC,SYMBOLS,
                        VALIDATED_PATTERNS_1H,VALIDATED_PATTERNS_5M,book,measures,log_trades)
from replay_original import filters,spy_regimes
from extract_original import PIVOTS
from plans_original import load_bars,tp

def same_session(keep, key):
    """Hold the backend rules fixed and isolate the effect of closing by session end."""
    bars=load_bars(Path('bars')/f'{key}.csv')
    dates=np.array([v.timestamp.date() for v in bars],dtype='datetime64[D]')
    outcomes=[]
    for r in keep.itertuples():
        def sim(scan,hold):
            return tp._simulate_one_with_timing(bars,r.known_i,r,cost_rate=r.cost_rate,
                max_bars_entry_scan=scan,max_bars_after_entry=hold)
        trade=sim(r.scan,r.hold)
        if trade is None:
            assert pd.isna(r.shifted_pnl_r)
            outcomes.append((False,False,False,np.nan))
            continue
        assert np.isclose(trade.pnl_r,r.shifted_pnl_r)
        later_day=dates[trade.entry_bar_index]!=dates[r.i]
        overnight=dates[trade.entry_bar_index]!=dates[trade.exit_bar_index]
        if later_day:
            outcomes.append((True,overnight,False,np.nan))
            continue
        end=np.searchsorted(dates,dates[r.i],side='right')
        t=sim(min(r.scan,end-1-r.known_i),min(r.hold,end-trade.entry_bar_index))
        assert t is not None and t.exit_bar_index<end
        timeout=t.outcome=='timeout'
        if timeout:
            risk=abs(r.entry_price-r.stop_loss)
            side=1 if r.trade_direction=='long' else -1
            pnl=(side*(float(bars[t.exit_bar_index].close)-r.entry_price)-r.cost_rate*r.entry_price)/risk
        else:pnl=t.pnl_r
        outcomes.append((False,overnight,timeout,pnl))
    if outcomes:
        keep[['later','overnight','timeout','session_r']]=pd.DataFrame(outcomes,index=keep.index)
    return keep

from app.services.opportunities import _price_stale_fields
OUT=Path('results')
def paired():
    regime=spy_regimes(Path('.'))
    rows=[]; overall=[]
    for tf in ['1h','5m','15m']:
        matched=[]
        for sym in SYMBOLS:
            key=f'{sym}_{tf}'
            cols=['pattern_name','mode','i','eligible','ui_ok','legacy_pnl_r','shifted_pnl_r']
            x=pd.read_parquet(f'plans/{key}.parquet',columns=cols,filters=[('i','>=',50)])
            for (pattern,mode),g in x.groupby(['pattern_name','mode']):
                rows.append(dict(symbol=sym,tf=tf,pattern=pattern,mode=mode,signals=len(g),
                    plans=g.eligible.sum(),ui=g.ui_ok.sum(),fills=g.legacy_pnl_r.count(),
                    sum_r=g.legacy_pnl_r.sum(),win=(g.legacy_pnl_r>0).sum(),
                    shifted_fills=g.shifted_pnl_r.count(),shifted_sum_r=g.shifted_pnl_r.sum()))
            if tf=='15m':continue
            opts=VALIDATED_PATTERNS_5M if tf=='5m' else VALIDATED_PATTERNS_1H
            if tf=='1h' and sym not in VALIDATED_SYMBOLS_YAHOO: continue
            d=pd.read_parquet(f'plans/{key}.parquet',filters=[('i','>=',50),('mode','==','original'),
                ('pattern_name','in',list(opts)),('eligible','==',True)])
            c=pd.read_csv(f'bars/{key}.csv',usecols=['timestamp','close'])
            times=pd.to_datetime(c.timestamp,utc=True)
            d['known_i']=d.i+5*d.pattern_name.isin(PIVOTS)
            d['known_timestamp']=times.iloc[d.known_i.to_numpy()].to_numpy()
            d['known_timestamp']=pd.to_datetime(d.known_timestamp,utc=True)
            filters(d,key,regime,c.close.to_numpy())
            d['original_price_ok']=[not _price_stale_fields(c.close.iat[r.i],r.entry_price,
                r.direction,1.,r.stop_loss)[0] for r in d.itertuples()]
            keep=d[d.validator & d.original_price_ok]
            matched.append(same_session(keep.copy(),key))
        if not matched:continue
        t=pd.concat(matched,ignore_index=True)
        for period,b in [('all',t),('jul_dec',t[t.timestamp>=CUTOFF])]:
            for pattern,g in [('ALL',b),*((k,b[b.pattern_name==k]) for k in sorted(opts))]:
                a=g.legacy_pnl_r; v=g.shifted_pnl_r
                same=a.notna() & v.notna()
                overall.append(dict(tf=tf,period=period,pattern=pattern,plans=len(g),old=a.count(),
                     after=v.count(),both=same.sum(),old_avg=a.mean(),after_avg=v.mean(),
                     old_per_signal=a.fillna(0).mean(),after_per_signal=v.fillna(0).mean(),
                     old_only=(a.notna()&v.isna()).sum(),new_only=(v.notna()&a.isna()).sum(),
                     old_both=a[same].mean(),new_both=v[same].mean(),also_fresh=g.allowed.sum(),
                     deferred=g.later.sum(),overnight=g.overnight.sum(),session_n=g.session_r.count(),
                     session_timeouts=g.timeout.sum(),session_avg=g.session_r.mean(),
                     session_per_signal=g.session_r.fillna(0).mean()))
    pd.DataFrame(rows).to_csv(OUT/'motore_per_segnale.csv',index=False)
    pd.DataFrame(overall).to_csv(OUT/'filtri_a_piani_fissi.csv',index=False)

def combined():
    frames=[]
    for tf in ('5m','1h'):
        for sym in SYMBOLS:
            if tf=='1h' and sym not in VALIDATED_SYMBOLS_YAHOO:continue
            frames.append(pd.read_parquet(f'paths/{sym}_{tf}.parquet',filters=[('allowed','==',True)]))
    d=pd.concat(frames,ignore_index=True).sort_values(['active','pattern_strength','symbol','pattern_name'],
               ascending=[True,False,True,True],kind='stable',ignore_index=True)
    daily=pd.to_datetime(pd.read_csv('inputs/SPY.csv').date,utc=True)
    rows=[]
    for tf,u in [('5m',d[d.timeframe=='5m']),('1h',d[d.timeframe=='1h']),('insieme',d)]:
        names=sorted(VALIDATED_PATTERNS_5M if tf=='5m' else VALIDATED_PATTERNS_1H)
        for label,cut in [('all',daily.iloc[0]),('jul_dec',CUTOFF),('dec',DEC)]:
            for name in ['ALL']+(names if tf!='insieme' else []):
                v=u[u.timestamp.ge(cut)]
                if name!='ALL':v=v[v.pattern_name==name]
                tr,orders,rej=book(v)
                vals=measures(tr,orders,rej)
                # Keep the whole set of concurrent trades on the same day. Resample
                # calendar months together, never independent trades or instruments.
                s=tr.net.groupby(tr.timestamp.dt.normalize()).sum().reindex(daily[daily>=cut],fill_value=0)
                monthly=s.groupby(s.index.strftime('%Y-%m')).sum().to_numpy()
                if len(monthly)>1:
                    b=np.random.default_rng(42).choice(monthly,(5000,len(monthly))).sum(axis=1)
                    vals['resample_p05'],vals['resample_p95']=np.quantile(b,[.05,.95])
                rows.append(dict(tf=tf,period=label,pattern=name,candidates=len(v),**vals))
                if name=='ALL':
                    log_trades(tr,OUT/f'filtri_{tf}_{label}.parquet')
                    s.rename_axis('date').rename('net').to_csv(OUT/f'daily_{tf}_{label}.csv')
    pd.DataFrame(rows).to_csv(OUT/'filtri_operativi.csv',index=False)

if __name__=='__main__':
    OUT.mkdir(exist_ok=True)
    combined()
    paired()
