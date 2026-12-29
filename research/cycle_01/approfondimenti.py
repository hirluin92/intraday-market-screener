"""Verifiche descrittive aggiunte dopo i primi risultati. Nessuna riselezione."""
from pathlib import Path
import numpy as np
import pandas as pd
import argparse

def orb_singolo(report):
    """Primo acquisto disponibile. A parità di orario, ordine alfabetico."""
    sat=report/'satelliti'
    events=pd.read_csv(sat/'operazioni_orb.csv')
    longs=events[events.lato=='long'].sort_values(['variante','data','ingresso','strumento'])
    filtered=longs.drop_duplicates(['variante','data']).copy()
    filtered.to_csv(sat/'orb_primo_segnale.csv',index=False)
    rows=[]
    for rule,g in filtered.groupby('variante'):
        yrs=g.data.str[:4].astype(int)
        for period,mask in zip(['sviluppo','verifica','confronto','2025','2026','totale'],[yrs<=2022,yrs.between(2023,2024),yrs>=2025,yrs==2025,yrs==2026,yrs>0]):
            sub=g[mask]
            z=sub.netto.to_numpy()
            curve=np.cumsum(z)
            rows.append([rule,period,len(z),sub.lordo.sum(),z.sum(),sub.stress.sum(),z.sum()-sum(sorted(z)[-3:]),
                       (np.maximum.accumulate(np.maximum(0,curve))-curve).max(),z.mean(),z.min(),z.max()])
    pd.DataFrame(rows,columns=['variante','periodo','n','lordo','netto','stress','senza3','dd','media','min','max']).to_csv(sat/'orb_conto.csv',index=False)

def group_summary(report):
    data=pd.read_csv(report/'tutte.csv')
    data['netto_medio_svil']=data.svil_netto/data.svil_n.replace(0,np.nan)
    data['netto_medio_ver']=data.ver_netto/data.ver_n.replace(0,np.nan)
    data['stress_medio']=data.fin_stress/data.fin_n.replace(0,np.nan)
    for name,ids in [('categorie',['prova','gruppo']),('categorie_regola',['prova','gruppo','regola'])]:
        per=data[data.fin_n>=50].groupby(ids)
        out=per.agg(combinazioni=('fin_n','size'),simboli=('symbol','nunique'),netto_medio_mediano=('fin_media','median'),
                    quota_netto_positivo=('fin_media',lambda m:(m>0).mean()),stress_medio_mediano=('stress_medio','median'),
                    quota_stress_positivo=('stress_medio',lambda m:(m>0).mean()),superano_filtri_economici=('filtri_finali','sum'))
        out.to_csv(report/(name+'.csv'))

def daily_raw(root,report):
    df=pd.read_csv(report/'conto_giorno.csv')
    raw={s:pd.read_csv(root/'ref'/f'{s}_raw.csv',index_col='date') for s in df.symbol.unique()}
    ratios=np.array([raw[r.symbol].at[r.data,'close']/raw[r.symbol].at[r.data,'open'] for r in df.itertuples()])
    df['netto_grezzo']=1000*(ratios-1)-.70-.10*(1+ratios)
    df['differenza']=df.netto_grezzo-df.netto
    df.to_csv(report/'confronto_grezzi.csv',index=False)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--root',type=Path,default=Path('.'))
    p.add_argument('--output',type=Path,default=Path('esiti'))
    a=p.parse_args()
    orb_singolo(a.output)
    group_summary(a.output)
    daily_raw(a.root,a.output)
