"""Chronological, cash-limited intraday portfolios and pattern-level diagnostics."""
import argparse,inspect,re
from pathlib import Path
import numpy as np
import pandas as pd
from app.services.pattern_extraction import _run_detectors
from app.core.constants.patterns import (VALIDATED_PATTERNS_1H,VALIDATED_PATTERNS_5M,
        PATTERNS_BLOCKED_BY_SCOPE,PATTERNS_BLOCKED)
from app.core.constants.symbols import VALIDATED_SYMBOLS_YAHOO
from bars_original import SYMBOLS

CATALOG=sorted(re.findall(r'out.append\(\("([^"]+)"',inspect.getsource(_run_detectors)))
assert len(set(CATALOG))==len(CATALOG)==39
CUTOFF=pd.Timestamp('2026-07-01',tz='UTC')
DEC=pd.Timestamp('2026-12-01',tz='UTC')
CAPITAL=3000.
KEYS=['symbol','timeframe','pattern_name','driver','entry_strategy']
TRACE=['timestamp','known_timestamp','active','fill','end','end1','pattern_name','symbol',
       'timeframe','side','pattern_strength','entry_strategy','entry_price','stop_loss',
       'take_profit_1','take_profit_2','price','x1','x2','why1','why2','missing']
def read(tf,tag):
    def one(sym):
        frame=pd.read_parquet(f'paths/{sym}_{tf}{tag}.parquet')
        for k in KEYS:frame[k]=frame[k].astype('category')
        return frame
    d=pd.concat([one(s) for s in SYMBOLS],ignore_index=True)
    for k in KEYS:d[k]=d[k].astype('str').astype('category')
    return d.sort_values(['active','pattern_strength','symbol','pattern_name'],
            ascending=[True,False,True,True],kind='stable',ignore_index=True)

def book(d,risk_hour=False,cap=3):
    """Orders reserve a slot and cash until all exits or expiry. No same-minute reuse."""
    cash=CAPITAL
    pending={}
    selected=[]
    norders=0
    nreject=0
    cols=['active','symbol','entry_price','stop_loss','hour','fill','end','end1','side','price','x1','x2']
    for i,a,s,e,sl,h,fill,z,z1,side,price,x1,x2 in d[cols].itertuples(index=True,name=None):
        for k,(finish,amt) in list(pending.items()):
            if finish<a:
                cash+=amt
                del pending[k]
        if len(pending)>=cap or s in pending:continue
        risk=({11:9,12:15,13:15,14:15,15:22.5}.get(h,15) if risk_hour else 15)
        q=min(int((min(1000,cash-2.0)+1e-8)/e),int((risk+1e-8)/abs(e-sl)))
        if q<1:
            nreject+=1
            continue
        norders+=1
        amount=q*e+2.
        assert cash>=amount-1e-6
        cash-=amount
        if fill<0:
            pending[s]=(z,amount)
            continue
        q1=q//2 if q>=2 else q
        q2=q-q1
        gross=side*((x1-price)*q1+(x2-price)*q2)
        turnover=price*q+x1*q1+x2*q2
        orders=4 if q2 else 2
        fee=.35*orders+.0001*turnover
        net=gross-fee
        selected.append((i,q1,q2,gross,fee,net,gross-orders-.0003*turnover,
                         gross-.70-.0001*turnover,gross-.0015*price*q))
        pending[s]=(z if q2 else z1,amount+net)
    frame=pd.DataFrame.from_records(selected,columns=['index','q1','q2','gross','cost',
                     'net','stress','net_single_fee','net_15bp']).set_index('index')
    picks=d.loc[frame.index,TRACE].join(frame)
    one=picks.q2==0
    picks.loc[one,'end']=picks.loc[one,'end1']
    picks.loc[one,'x2']=np.nan
    picks.loc[one,'why2']=0
    assert (picks['end']>=picks['fill']).all() and (picks['fill']>=picks.active).all()
    assert abs(cash+sum(u[1] for u in pending.values())-CAPITAL-picks.net.sum())<1.e-5
    return picks,norders,nreject

def measures(t,orders,rej):
    p=t.net
    dates=t.timestamp.dt.normalize()
    days=p.groupby(dates).sum()
    eq=np.r_[CAPITAL,CAPITAL+days.cumsum().to_numpy()]
    peak=np.maximum.accumulate(eq)
    months=days.groupby(days.index.strftime('%Y-%m')).sum()
    return dict(orders=orders,cash_reject=rej,trades=len(t),winners=(p>0).sum(),
          win_pct=100*(p>0).mean(),gross=t.gross.sum(),cost=t.cost.sum(),net=p.sum(),
          average=p.mean(),stress=t.stress.sum(),two_fees=t.net_single_fee.sum(),
          project_cost=t.net_15bp.sum(),max_drawdown_pct=100*((peak-eq)/peak).max(),
          days=len(days),positive_months=(months>0).sum(),months=len(months),
          positive_years=(days.groupby(days.index.year).sum()>0).sum(),
          last=t.timestamp.max(),gaps=(t.missing>0).sum(),
          **{f'y{y}':p[dates.dt.year.eq(y)].sum() for y in range(2020,2027)})

def log_trades(t,path):
    t=t.copy()
    for col in ['active','fill','end','end1']:
        t[col]=pd.to_datetime(t[col].to_numpy(dtype='int64'),unit='m',utc=True)
    t.to_parquet(path,compression='zstd',index=False)

def process(tf,tag):
    stem=tf+tag
    out=Path('results')
    out.mkdir(exist_ok=True)
    data=read(tf,tag)
    op=VALIDATED_PATTERNS_1H if tf=='1h' else VALIDATED_PATTERNS_5M if tf=='5m' else set()
    blocked=PATTERNS_BLOCKED_BY_SCOPE.get(('alpaca',tf),PATTERNS_BLOCKED)
    summary=[]; primary=[]
    def record(label,pattern,d,risk_hour=False,cap=3):
        for period,mask in [('all',None),('jul_dec',CUTOFF),('dec',DEC)]:
            if period=='dec' and label not in ('operativo','universo_1h','v6','operativo_no_trail'):continue
            u=d if mask is None else d[d.timestamp.ge(mask)]
            t,n,r=book(u,risk_hour,cap)
            summary.append(dict(tf=tf,version=tag or 'native',test=label,pattern=pattern,
                                period=period,whitelist=pattern in op,blocked=pattern in blocked,
                                candidates=len(u),**measures(t,n,r)))
            if label=='singolo':
                if period=='all':primary.append(t)
            elif label=='filtrato':
                pass
            elif len(t):
                log_trades(t,out/f'{stem}_{label}_{period}.parquet')
    if tag!='_static':
        names=CATALOG if not tag else sorted(set(data.pattern_name))
        for name in names:
            d=data[data.pattern_name==name]
            record('singolo',name,d)
            if not tag and name in op:
                record('filtrato',name,d[d.allowed])
        log_trades(pd.concat(primary,ignore_index=True),out/f'{stem}_singoli.parquet')
        del primary
        if not tag:
            record('interfaccia','ALL',data[data.ui_ok])
            if tf!='15m':
                record('v6','ALL',data[data.v6])
                record('operativo','ALL',data[data.allowed])
                record('prima_del_prezzo','ALL',data[data.validator])
                record('senza_spy','ALL',data[data.no_spy])
                record('scadenza_iniziale','ALL',data[data.allowed & data.within_scan])
                if tf=='1h':
                    record('universo_1h','ALL',data[data.allowed & data.symbol.isin(VALIDATED_SYMBOLS_YAHOO)])
                else:
                    record('rischio_orario','ALL',data[data.allowed],True,2)
                    for h in range(11,16):record(f'ora_{h}','ALL',data[data.allowed & data.hour.eq(h)])
    else:record('operativo_no_trail','ALL',data[data.allowed])
    result=pd.DataFrame(summary)
    result.to_csv(out/f'{stem}_summary.csv',index=False,float_format='%.7f')
    print(stem,len(data),len(result),flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--tf',nargs='+',default=['1h','5m','15m'])
    p.add_argument('--tags',nargs='+',default=['native','static','us'])
    a=p.parse_args()
    for tf in a.tf:
        for tag in a.tags:
            if tf=='15m' and tag=='static':continue
            process(tf,'' if tag=='native' else '_'+tag)
