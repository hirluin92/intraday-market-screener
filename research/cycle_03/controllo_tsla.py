"""Verifiche aggiuntive, scelte dopo aver visto i risultati del confronto principale."""
import json
from pathlib import Path
import argparse
import numpy as np
import pandas as pd
from figure import profit
from conti3 import correction,save

def first(d,date,side,start):
    args=d['args']
    end=start+pd.Timedelta(seconds=5)
    if (args['symbols']!='TSLA' or args['feed']!='sip' or args['limit']!=10 or args['sort']!='asc'
        or pd.Timestamp(args['start'])!=start or pd.Timestamp(args['end'])!=end
        or d['name']!=date+'_'+side or len(d['quotes'])>10):
        raise ValueError(f'Richiesta incoerente {date} {side}')
    last=start
    found=None
    for i,q in enumerate(d['quotes'],1):
        t=pd.Timestamp(q['t'])
        if not last<=t<=end:
            raise ValueError('Ordine temporale o intervallo delle quotazioni errato')
        last=t
        values=np.array([q.get(k,np.nan) for k in ('bp','ap','bs','as')],dtype=float)
        if found is None and np.isfinite(values).all() and (values>0).all() and q['bp']<q['ap']:
            found=[i,q['t'],*values]
    return [date,side,len(d['quotes']),d['more']]+(found or [None]*6)

def measure(x):
    out=[]
    for label,seg in [('totale',x),('con_ritorno',x[x.L_ritorno]),('senza_ritorno',x[~x.L_ritorno])]:
        for period in ['2023','2024','2025','2026','2023-24','2025-26','2023-26']:
            lo=int(period[:4])
            hi=(2000+int(period[-2:])) if '-' in period else lo
            a=seg[seg.year.between(lo,hi)]
            for size in ['frazioni','intere']:
                b=a.loc[a.ask.notna()&a.bid.notna()].copy()
                qty=1000/b.ask if size=='frazioni' else np.floor(1000/b.ask)
                value=qty*b.ask
                gross=qty*(b.bid-b.ask)
                turnover=qty*(b.ask+b.bid)
                net=(gross-.70-.0001*turnover)[qty>0]
                stress=(gross-2-.0003*turnover)[qty>0]
                out.append([label,period,size,len(a),len(net),int((net>0).sum()),net.mean(),value[qty>0].mean(),
                            b.L[qty>0].sum(),net.sum(),stress.sum(),net.sum()-net.nlargest(3).sum(),
                            stress.sum()-stress.nlargest(3).sum(),net[net>0].mean(),net[net<=0].mean()])
    return pd.DataFrame(out,columns=['campione','periodo','taglia','segnali','n','vincenti','media','esposizione',
        'barre_frazioni','netto','stress','senza3','stress_senza3','vincita_media','perdita_media'])

def extra(x,output):
    # La famiglia aggiuntiva comprende i tre sottogruppi per entrambi i lati e tutti i nove titoli.
    monthly=pd.read_csv(output/'mesi.csv').iloc[:,3:].to_numpy()
    cols=pd.period_range('2025-01','2026-12',freq='M').astype(str)
    out=[]
    extra_m=[]
    for s,g in x[(x.year>=2025)&x.valid].groupby('symbol'):
        for d in ['L','S']:
            for name,mask in [('senza_ritorno',g[d+'_rottura']&~g[d+'_ritorno']),
                              ('ritorno_senza_spy',g[d+'_ritorno']&~g[d+'_conferma']),
                              ('ritorno_con_spy',g[d+'_conferma'])]:
                a=g.loc[mask & g[d].notna()]
                v=a[d]
                stress=a[d+'stress']
                m=v.groupby(a.date.str[:7]).sum().reindex(cols,fill_value=0)
                extra_m.append(m.to_numpy())
                out.append([s,d,name,len(v),(v>0).sum(),v.sum(),stress.sum(),v.sum()-v.nlargest(3).sum(),
                            v[a.year==2025].sum(),v[a.year==2026].sum()])
    result=pd.DataFrame(out,columns=['titolo','lato','caso','n','vincenti','netto','stress','senza3','anno25','anno26'])
    result['p_esteso']=correction(np.vstack([monthly,np.array(extra_m)]))[len(monthly):]
    save(result,output/'sottogruppi.csv')

def run(root,output):
    x=pd.read_csv(output/'quadro.csv')
    extra(x,output)
    c=pd.read_csv(root/'calendario.csv')
    starts=dict(zip(c.date.str[:10],pd.to_datetime(c.market_open,utc=True)))
    z=x[(x.symbol=='TSLA')&x.L_rottura&(x.year>=2023)].copy()
    quotes={q['name']:q for q in map(json.loads,(root/'quote_TSLA.jsonl').read_text().splitlines())}
    rows=[]
    for d in z.date:
        for side,minutes in [('e',65),('u',360)]:
            start=starts[d]+pd.Timedelta(minutes=minutes,milliseconds=500)
            rows.append(first(quotes.pop(d+'_'+side),d,side,start))
    assert not quotes
    q=pd.DataFrame(rows,columns=['date','lato','ricevute','altre_pagine','indice','ora_utc','bid','ask','q_bid','q_ask'])
    save(q,output/'prezzi_TSLA.csv')
    z=z[['date','year','L_ritorno','L_conferma','entry','exit','L','Lstress']].copy()
    z['ask']=z.date.map(q[q.lato=='e'].set_index('date').ask)
    z['bid']=z.date.map(q[q.lato=='u'].set_index('date').bid)
    z['netto_quote']=profit(z.ask,z.bid)
    z['stress_quote']=profit(z.ask,z.bid,stress=True)
    save(z,output/'date_TSLA.csv')
    save(measure(z),output/'sintesi_TSLA.csv')
    print('Finestre TSLA e aggiornamenti utilizzabili',len(q),q.indice.count())

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--root',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    args=p.parse_args()
    run(args.root,args.output)
