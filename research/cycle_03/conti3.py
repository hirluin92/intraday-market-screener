"""Confronti cronologici e valutazione delle sequenze."""
import argparse
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from figure import frame, GROUPS, RULES, BASIC

EXTRA=['personale','alberi','alberi_figure']
PERIODS={'2020-22':(2020,2022),'2023-24':(2023,2024),'2025':(2025,2025),
         '2026':(2026,2026),'2025-26':(2025,2026)}

def save(x,path):
    x.to_csv(path,index=False,float_format='%.10f',lineterminator='\n')

def models(x):
    logs=[]
    for f in EXTRA[1:]:
        x['stima_'+f]=np.nan
    x['scelta']=''
    x['personale']=False
    base=BASIC+['spy_'+n for n in BASIC]
    for year in range(2023,2027):
        past=x[x.valid&(x.year<year)&x.L.notna()]
        now=x.valid&(x.year==year)
        train=past.loc[past.group=='A']
        for f,cols in zip(EXTRA[1:],[base,base+RULES]):
            m=HistGradientBoostingRegressor(learning_rate=.05,max_iter=60,max_leaf_nodes=7,
                min_samples_leaf=50,l2_regularization=10,early_stopping=False,random_state=20261229)
            m.fit(train[cols].to_numpy(dtype=float),train.L)
            x.loc[now,'stima_'+f]=m.predict(x.loc[now,cols].to_numpy(dtype=float))
        for sym,d in past.groupby('symbol'):
            if d.year.nunique()<2:
                continue
            opts=[]
            for rule in RULES[:7]:
                v=d.loc[d[rule],'L']
                if len(v)>=40 and v.mean()>0:
                    opts.append((rule,len(v),v.mean()))
            if opts:
                chosen,count,avg=max(opts,key=lambda q:q[2])
                logs.append([year,sym,chosen,count,avg])
                mask=now&(x.symbol==sym)
                x.loc[mask,'scelta']=chosen
                x.loc[mask,'personale']=x.loc[mask,chosen]
        assert train.year.max()<year
    for f in EXTRA[1:]:
        x[f]=x['stima_'+f]>1
    return pd.DataFrame(logs,columns=['anno','titolo','scelta','n_passato','media_passato'])

def choose(g,rule):
    keys=['date','priority']
    if rule in EXTRA[1:]:
        keys.insert(1,'stima_'+rule)
    return g.loc[g[rule]].sort_values(keys,ascending=[not k.startswith('stima_') for k in keys]).drop_duplicates('date')

def data_valid(g,r):
    if r in EXTRA[1:]:
        return g['stima_'+r].notna()
    if r=='personale':
        return (g.year>=2023) & ((g.group=='A')|(g.year>=2025))
    return g.valid

def simulation(x):
    # La prima selezione precede ogni filtro sui prezzi futuri.
    ledger=[]
    records=[]
    for group,syms in GROUPS.items():
        g=x[(x.group==group)&x.valid]
        for rule in RULES+EXTRA:
            side='S' if rule.startswith('S_') else 'L'
            base=g[data_valid(g,rule)]
            selected=choose(base,rule)
            for sym in ['CONTO']+(syms if rule in RULES else []):
                ref=base if sym=='CONTO' else base[base.symbol==sym]
                if not len(ref):
                    continue
                a=selected.copy() if sym=='CONTO' else ref[ref[rule]].copy()
                a['gruppo']=group
                a['regola']=rule
                a['serie']=sym
                a['netto']=a[side]
                a['stress']=a[side+'stress']
                a['ore1130']=a[side+'early']
                a['previsione']=a['stima_'+rule] if rule in EXTRA[1:] else np.nan
                ledger.append(a[['gruppo','regola','serie','date','symbol','entry','early','exit','netto','stress','ore1130','scelta','previsione']])
                for period,(start,end) in PERIODS.items():
                    r=ref[ref.year.between(start,end)]
                    if r.empty:
                        continue
                    sub=a[a.year.between(start,end)]
                    b=sub.dropna(subset=['netto'])
                    v=b.netto
                    control=r.loc[~r[rule]].groupby('symbol')[side].mean()
                    match=b.symbol.map(control)
                    diff=(v-match).mean() if match.notna().all() else np.nan
                    assert not b.date.duplicated().any()
                    eq=np.r_[0,v.to_numpy().cumsum()]
                    records.append(dict(gruppo=group,regola=rule,serie=sym,periodo=period,n=len(b),
                        mancanti=len(sub)-len(b),vincenti=(v>0).sum(),quota=(v>0).mean() if len(v) else np.nan,
                        netto=v.sum(),media=v.mean(),vincita_media=v[v>0].mean(),perdita_media=v[v<=0].mean(),
                        stress=b.stress.sum(),senza3=v.sum()-v.nlargest(3).sum() if len(v)>3 else np.nan,
                        calo=(np.maximum.accumulate(eq)-eq).max(),senza_figura=match.mean(),delta=diff,
                        n_1130=b.ore1130.count(),netto_1130=b.ore1130.sum()))
    return pd.concat(ledger,ignore_index=True),pd.DataFrame(records)

def correction(m,draws=50000):
    norm=np.linalg.norm(m,axis=1,keepdims=True)
    z=np.divide(m,norm,out=np.zeros_like(m),where=norm>0)
    obs=z.sum(axis=1)
    rng=np.random.default_rng(20261229)
    peaks=[]
    for i in range(0,draws,1000):
        signs=rng.choice([-1.,1.],size=(m.shape[1],min(draws-i,1000)))
        peaks.extend((z@signs).max(axis=0))
    return np.array([(1+np.sum(peaks>=s-1e-12))/(1+draws) for s in obs])

def final(ledger,stats):
    keys=['gruppo','regola','serie']
    f=stats.set_index(keys)
    result=f[f.periodo=='2025-26'].copy()
    for year in ('2025','2026'):
        result['netto_'+year]=f.loc[f.periodo==year,'netto']
    sub=ledger[ledger.date>='2025-01-01'].copy()
    sub['mese']=sub.date.str[:7]
    months=pd.period_range('2025-01','2026-12',freq='M').astype(str)
    m=sub.groupby(keys+['mese']).netto.sum().unstack().reindex(index=result.index,columns=months).fillna(0.)
    assert np.allclose(m.sum(axis=1),result.netto)
    result['p_corretto']=correction(m.to_numpy())
    result['economico']=((result.n>=50)&(result.netto_2025>0)&(result.netto_2026>0)&
                           (result.stress>0)&(result.senza3>0)&(result.delta>0))
    result['supera']=result.economico&(result.p_corretto<.05)
    return result.reset_index(),m.reset_index()

def contrasts(x):
    rows=[]
    for group,g in x[x.valid & (x.year>=2025)].groupby('group'):
        for d in ['L','S']:
            for name,mask in [('rottura_senza_ritorno',g[d+'_rottura']&~g[d+'_ritorno']),
                              ('ritorno_senza_spy',g[d+'_ritorno']&~g[d+'_conferma']),
                              ('ritorno_con_spy',g[d+'_conferma'])]:
                for sym in ['TUTTI']+GROUPS[group]:
                    v=g.loc[mask if sym=='TUTTI' else mask&(g.symbol==sym),d].dropna()
                    rows.append((group,d,name,sym,len(v),int((v>0).sum()),v.mean(),v.median()))
    return pd.DataFrame(rows,columns=['gruppo','lato','caso','titolo','n','vincenti','media','mediana'])

def run(root,output):
    output.mkdir(exist_ok=True,parents=True)
    x=frame(root)
    logs=models(x)
    save(logs,output/'selezioni_annuali.csv')
    save(x,output/'quadro.csv')
    ledger,stats=simulation(x)
    result,months=final(ledger,stats)
    for name,obj in [('operazioni',ledger),('periodi',stats),('confronto',result),('mesi',months),('conferma_spy',contrasts(x))]:
        save(obj,output/(name+'.csv'))
    print('Totale verifiche, filtri economici superati e conferme',len(result),result.economico.sum(),result.supera.sum())

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--root',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    args=p.parse_args()
    run(args.root,args.output)
