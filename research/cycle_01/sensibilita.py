"""Verifica esplorativa, successiva ai risultati, dello scarto tra notte e giorno.

Conserva i segnali g_overnight già prodotti dal motore, evita ottimizzazioni
sulle finestre e confronta sempre date appaiate. I minuti sono in orario NY.
"""
from pathlib import Path
import argparse
import zipfile
import numpy as np
import pandas as pd
if __package__:
    from .prepara import FAST
else:
    from prepara import FAST

def run(root,output,archive):
    cal=pd.read_csv(root/'calendario.csv')
    op=pd.DatetimeIndex(pd.to_datetime(cal.market_open,utc=True))
    cl=pd.DatetimeIndex(pd.to_datetime(cal.market_close,utc=True))
    days=op.normalize().tz_localize(None)
    arr=np.load(output/'eventi_giorno.npz',allow_pickle=False)
    ids=arr['id_prova']
    s=arr['symbol'][ids]
    day=pd.DatetimeIndex(arr['calendario'][arr['giorno']])
    keep=(arr['regola'][ids]=='g_overnight')&(arr['lato']==1)&(day.year>=2020)
    ev=pd.DataFrame({'symbol':s[keep],'data':day[keep],'inizio':arr['ingresso'][keep],'fine':arr['uscita'][keep]})
    rows=[]
    with zipfile.ZipFile(archive) as z:
        for sym in FAST:
            m=pd.concat([pd.read_csv(z.open(f'{folder}/{sym}.csv'),usecols=['timestamp','open']) for folder in ('clean','dicembre-riservato')])
            px=m.set_index(pd.to_datetime(m.timestamp,utc=True)).open
            panel=pd.DataFrame({'entra':px.reindex(op+pd.Timedelta(minutes=1)).to_numpy(),
                                'esce':px.reindex(cl-pd.Timedelta(minutes=1)).to_numpy()},index=days)
            sub=ev[ev.symbol==sym].set_index('data').join(panel)
            sub['valida']=sub.notna().all(axis=1)
            for tag,entry,exit in [('giorno','inizio','fine'),('minuti','entra','esce')]:
                ratio=sub[exit]/sub[entry]
                sub[tag]=1000*(ratio-1)-.70-.10*(1+ratio)
                sub[tag+'_stress']=1000*(ratio-1)-2-.30*(1+ratio)
            rows.append(sub.reset_index())
    a=pd.concat(rows)
    a.to_csv(output/'orari_notte_giorno.csv',index=False)
    out=[]
    years=a.data.dt.year
    for name,q in [('svil_2020_22',years<=2022),('ver_2023_24',years.between(2023,2024)),('fin_2025_26',years>=2025),('2025',years==2025),('2026',years==2026)]:
        for sym,sub in a[q].groupby('symbol'):
            b=sub[sub.valida]
            out.append([sym,name,len(b),len(sub)-len(b),b.giorno.sum(),b.minuti.sum(),b.minuti_stress.sum(),
                        b.minuti.sum()-b.minuti.nlargest(3).sum()])
    pd.DataFrame(out,columns=['symbol','periodo','operazioni','omesse','netto_giorno','netto_minuti','stress_minuti','minuti_senza3']).to_csv(output/'sensibilita_orari.csv',index=False)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--root',type=Path,default=Path('.'))
    p.add_argument('--output',type=Path,default=Path('esiti'))
    p.add_argument('--zip',type=Path,default=Path('../Alpaca-SIP-2020-2026.zip'))
    a=p.parse_args()
    run(a.root,a.output,a.zip)
