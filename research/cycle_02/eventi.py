"""Statistiche descrittive degli eventi, mantenute fuori dalla selezione."""
import argparse
from pathlib import Path
import numpy as np
import pandas as pd
import re

def run(root,out):
    labels=[]
    cal=pd.read_csv(root/'calendario.csv',parse_dates=['market_open','market_close'])
    opens=cal.set_index(cal.date.str[:10]).market_open
    prev=cal.set_index(cal.date.str[:10]).market_close.shift()
    for cat in ['trimestrali','altre']:
        df=pd.read_csv(root/'events'/f'{cat}.csv')
        for r in df.itertuples():
            mt=re.search(r'(\d{2}:\d{2}(?::\d{2})?) ET',r.prova)
            if mt is None:raise ValueError(r.prova)
            when=pd.Timestamp(r.pubblicazione+' '+mt[1],tz='America/New_York')
            if not prev[r.data]<when<opens[r.data]:raise ValueError((r.data,when))
        labels.append(df.assign(evento=cat))
    e=pd.concat(labels,ignore_index=True)
    keys=['data','symbol']
    assert not e.duplicated(keys).any()
    assert len(labels[0])==64 and labels[0].groupby('symbol').size().eq(8).all()
    q=pd.read_csv(out/'copertura_minuti.csv')
    s=pd.read_csv(out/'segnali_apertura.csv')
    x=q.merge(e,on=keys,how='left',validate='one_to_one')
    assert x.evento.notna().sum()==len(e)
    x['evento']=x.evento.fillna('senza_etichetta')
    x=x.merge(s[keys+['netto','stress','inizio','ingresso','uscita','spy']],on=keys,how='left',validate='one_to_one')
    x[x.evento!='senza_etichetta'].to_csv(out/'sedute_eventi.csv',index=False)
    summaries=[]
    for typ,part in x.groupby('evento'):
        for name,keep in [('orb',part.index.notna()),('orb_volume',part.rapporto_5>=1.5),
                        ('orb_pre',part.rapporto_pre>=2),('orb_due',(part.rapporto_5>=1.5)&(part.rapporto_pre>=2))]:
            h=part[keep&(part.primosegno==1)]
            a=h.dropna(subset=['netto'])
            summaries.append(dict(evento=typ,strategia=name,sedute_titolo=len(part),
                giorni_calendario=part.data.nunique(),pre_noto=part.rapporto_pre.count(),
                passano_filtro=int(keep.sum()),segnali=len(h),n=len(a),giorni_operativi=a.data.nunique(),
                media=a.netto.mean(),mediana=a.netto.median(),stress_medio=a.stress.mean(),
                media_spy=a.spy.mean(),positivi=(a.netto>0).sum()))
    pd.DataFrame(summaries).to_csv(out/'risultati_eventi.csv',index=False)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--root',type=Path,default=Path('.'))
    p.add_argument('--output',type=Path,default=Path('esiti'))
    a=p.parse_args()
    run(a.root,a.output)
