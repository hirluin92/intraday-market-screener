"""Simulatore offline del ciclo 1. Quantità frazionarie su 1.000 USD per posizione."""
from pathlib import Path
import json, argparse
import numpy as np
import pandas as pd
if __package__:
    from . import prepara, strategie, relative, giornaliere
else:
    import prepara, strategie, relative, giornaliere

def first(sig, n):
    """Primo segnale con ingresso j+2 strettamente prima dell'ultima barra."""
    active=(sig!=0)&(np.arange(13)[None,:]+2<(n-1)[:,None])
    j=active.argmax(axis=1)
    side=np.where(active.any(axis=1),sig[np.arange(len(n)),j],0)
    return side,j+2

def costs(x,y,side):
    ratio=y/x
    gross=side*1000.0*(ratio-1)
    return gross, gross-.70-.10*(1+ratio),gross-2-.30*(1+ratio)

def choose(df):
    candidates=df.loc[df.idonea].sort_values(['score','symbol','regola'],ascending=[False,True,True])
    return candidates.drop_duplicates('symbol').head(10).index.to_list()

def priority(slots,signals,picks):
    win=np.full(len(slots[0]),-1,dtype=int)
    deadline=np.full_like(win,100)
    for k in picks:
        take=(signals[k]==1)&(slots[k]<deadline)
        win[take]=k
        deadline[take]=slots[k,take]
    return win

def evaluate(z,mask):
    return np.where(mask,z,0).sum(axis=-1)

def drawdown(net):
    cum=np.cumsum(net,axis=-1)
    return (np.maximum.accumulate(np.maximum(0.,cum),axis=-1)-cum).max(axis=-1)

def stats(t,side,g,net,stress,d):
    a=side==d
    data={}
    for phase,mask in [('svil',t.year<=2022),('ver',(t.year>=2023)&(t.year<=2024)),('fin',t.year>=2025)]:
        allow=a[:,mask]
        data[phase+'_n']=allow.sum(axis=1)
        data[phase+'_lordo']=evaluate(g[:,mask],allow)
        data[phase+'_netto']=evaluate(net[:,mask],allow)
        data[phase+'_stress']=evaluate(stress[:,mask],allow)
        data[phase+'_giorno']=data[phase+'_netto']/mask.sum()
    for year in (2025,2026):
        data['netto_'+str(year)]=evaluate(net,a&(t.year==year))
    z=np.where(a[:,mask],net[:,mask],0.)
    data['fin_media']=np.divide(data['fin_netto'],data['fin_n'],where=data['fin_n']>0,out=np.full(len(a),np.nan))
    data['fin_successi']=(z>0).sum(axis=1)
    data['fin_dd']=drawdown(z)
    data['fin_senza_3']=z.sum(axis=1)-np.partition(z,-3,axis=1)[:,-3:].sum(axis=1)
    data['score']=np.minimum(data['svil_giorno'],data['ver_giorno'])
    data['idonea']=(data['svil_n']>=40)&(data['ver_n']>=25)&(data['score']>0)
    data['filtri_finali']=(data['fin_n']>=50)&(data['netto_2025']>0)&(data['netto_2026']>0)&(data['fin_stress']>0)&(data['fin_senza_3']>0)
    return pd.DataFrame(data),np.column_stack([z[:,m].sum(axis=1) for m in month_masks(t[mask])])

def month_masks(t):
    m=t.to_period('M')
    assert len(m.unique())==24
    return [m==k for k in m.unique()]

def max_test(months,draws=50000,seed=20261229):
    norm=np.linalg.norm(months,axis=1,keepdims=True)
    x=np.divide(months,norm,where=norm>0,out=np.zeros_like(months,dtype=float))
    obs=x.sum(axis=1)
    rng=np.random.default_rng(seed)
    peaks=[]
    for i in range(0,draws,512):
        signs=2*rng.integers(0,2,(min(512,draws-i),x.shape[1]))-1.
        peaks.extend((signs@x.T).max(axis=1))
    idx=np.searchsorted(np.sort(peaks),obs-1e-12,side='left')
    return obs,(draws-idx+1)/(draws+1),np.asarray(peaks)

def account(label,t,k,meta,slots,op,ex,spy,spx,report):
    i=np.flatnonzero((k>=0)&(t.year>=2025))
    q=k[i]
    ent=op[q,i]
    out=ex[q,i]
    timed=slots[q,i].astype(np.int64)
    sp=spy[i,timed]
    sx=spx[i]
    trades=meta.iloc[q].reset_index(drop=True).copy()
    trades.insert(0,'data',t[i].strftime('%Y-%m-%d'))
    trades['inizio_NY']=[f'{(570+30*b)//60:02d}:{(570+30*b)%60:02d}' for b in timed]
    trades['ingresso']=ent
    trades['uscita']=out
    for name,u,v in [('',ent,out),('spy_',sp,sx)]:
        gross,net,st=costs(u,v,1)
        trades[name+'lordo']=gross
        trades[name+'netto']=net
        trades[name+'stress']=st
    trades['valida']=np.isfinite(ent)&np.isfinite(out)
    trades['cumulato']=trades.netto.fillna(0.).cumsum()
    trades.to_csv(report/f'conto_{label}.csv',index=False)
    days=t[t.year>=2025]
    pnl=trades.set_index('data')[['lordo','netto','stress','spy_netto']].reindex(days.strftime('%Y-%m-%d')).fillna(0)
    pnl.index=days
    monthly=pnl.groupby(days.to_period('M')).sum()
    monthly.to_csv(report/f'mesi_{label}.csv')
    z=pnl.netto.to_numpy()
    lo,hi=np.quantile(np.random.default_rng(20261230).choice(monthly.netto.to_numpy(),(20000,24)).sum(axis=1),[.025,.975])
    good=trades.valida.to_numpy()
    matched=np.isfinite(sp)&np.isfinite(sx)&good
    result=dict(prova=label,n=int(good.sum()),non_valutabili=int((~good).sum()),sedute=len(days),
                lordo=pnl.lordo.sum(),netto=z.sum(),stress=pnl.stress.sum(),dd=drawdown(z),
                meno3=z.sum()-np.sort(z)[-3:].sum(),positivi=int((z>0).sum()),mesi_positivi=int((monthly.netto>0).sum()),
                min_giorno=z.min(),max_giorno=z.max(),q025=lo,q975=hi,spy_abbinati=int(matched.sum()),
                spy_netto=trades.spy_netto[matched].sum(),conto_abbinato=trades.netto[matched].sum())
    for y in [2025,2026]:
        result['netto_'+str(y)]=z[days.year==y].sum()
        result['n_'+str(y)]=int(((t[i].year==y)&good).sum())
    return result

def simulate(label,t,panel,groups,report,n=None):
    """Calcolo a matrici, nessuna somma fra posizioni in concorrenza per il capitale."""
    intra=n is not None
    symbols=list(panel)
    sy2id={s:j for j,s in enumerate(symbols)}
    if intra:
        entries=np.stack([panel[s]['open'] for s in symbols])
        exits=entries[:,np.arange(len(t)),n-1]
        orders={(s,key):first(sig,n) for s,d in panel.items() for key,sig in strategie.signals(d).items()}
        for rule,block in relative.signals(panel).items():
            for s,sig in block.items():
                orders[s,rule]=first(sig,n)
    else:
        entries=np.stack([panel[s].open.to_numpy() for s in symbols])[:,:,None]
        exits=np.stack([panel[s].close.to_numpy() for s in symbols])
        orders={k:(side,np.zeros(len(t),dtype=np.int8)) for k,side in giornaliere.signals(panel,groups).items()}
    assert len(orders)==(914 if intra else 2272),len(orders)
    meta=pd.DataFrame(orders.keys(),columns=['symbol','regola'])
    meta.insert(0,'prova',label)
    meta.insert(2,'gruppo',meta.symbol.map({s:g for g,ss in groups.items() for s in ss.split()}))
    ids=np.array([sy2id[s] for s in meta.symbol])
    signals=np.array([a for a,_ in orders.values()],dtype=np.int8)
    slots=np.array([b for _,b in orders.values()],dtype=np.int8)
    op=entries[ids[:,None],np.arange(len(t)),slots]
    ex=exits[ids]
    valid=np.isfinite(op)&np.isfinite(ex)
    side=np.where(valid,signals,0)
    g,net,st=costs(op,ex,side)
    main,monthly=stats(t,side,g,net,st,1)
    short,_=stats(t,side,g,net,st,-1)
    for df,d in [(main,1),(short,-1)]:
        df['segnali_non_valutabili']=((signals==d)&~valid).sum(axis=1)
    main=pd.concat([meta,main],axis=1)
    pd.concat([meta,short],axis=1).drop(columns=['idonea','filtri_finali','score']).to_csv(report/f'short_{label}.csv',index=False)
    picks=choose(main)
    main['posizione']=0
    main.loc[picks,'posizione']=np.arange(1,1+len(picks))
    winner=priority(slots,signals,picks)
    spy=sy2id['SPY']
    result=account(label,t,winner,meta,slots,op,ex,entries[spy],exits[spy],report)
    day=t.year>=2025
    gross,base,stress=costs(entries[:,day,2 if intra else 0],exits[:,day],1)
    pd.DataFrame(dict(symbol=symbols,n=np.isfinite(base).sum(axis=1),lordo=np.nansum(gross,axis=1),
                      netto=np.nansum(base,axis=1),stress=np.nansum(stress,axis=1))).to_csv(report/f'sistematico_{label}.csv',index=False)
    # Archivio compatto delle operazioni. Gli indici sono locali a ciascuna prova.
    i,j=np.nonzero(signals)
    np.savez_compressed(report/f'eventi_{label}.npz',id_prova=i.astype('int16'),giorno=j.astype('int16'),
                        lato=signals[i,j],barra=slots[i,j],ingresso=op[i,j],uscita=ex[i,j],
                        calendario=t.to_numpy(dtype='datetime64[D]'),symbol=meta.symbol.to_numpy(dtype=str),
                        regola=meta.regola.to_numpy(dtype=str))
    return main,monthly,result

def run(root,report):
    report.mkdir(exist_ok=True,parents=True)
    groups=json.loads((root/'gruppi.json').read_text())
    syms=' '.join(groups.values()).split()
    assert len(set(syms))==len(syms)==94
    td,day=prepara.daily(root,syms,report)
    ti,n,panel=prepara.intra(root,syms[:17]+prepara.FAST[1:],report,day)
    assert (ti==td[td.year>=2020]).all()
    results=[simulate('30m',ti,panel,groups,report,n), simulate('giorno',td,day,groups,report)]
    main=pd.concat([r[0] for r in results],ignore_index=True)
    months=np.vstack([r[1] for r in results])
    main['statistica'],main['p_corretto'],peaks=max_test(months)
    main['supera_tutto']=main.idonea&main.filtri_finali&(main.p_corretto<=.05)
    main.to_csv(report/'tutte.csv',index=False)
    np.save(report/'massimi.npy',peaks)
    pd.concat([main[['prova','symbol','regola']],pd.DataFrame(months,columns=pd.period_range('2025-01','2026-12',freq='M'))],axis=1).to_csv(report/'netti_mensili.csv',index=False)
    main[main.posizione>0].sort_values(['prova','posizione']).to_csv(report/'selezione.csv',index=False)
    counts=main.assign(scelta=main.posizione>0,positivo=main.fin_netto>0,con_50=main.fin_n>=50,
                       positivo_50=(main.fin_netto>0)&(main.fin_n>=50),dopo_filtri=main.idonea&main.filtri_finali,
                       p05=main.p_corretto<=.05,totale=1)
    for name,keys in [('prova',[]),('gruppo',['gruppo']),('strumento',['symbol']),('regola',['regola'])]:
        counts.groupby(['prova']+keys)[['totale','idonea','scelta','con_50','positivo','positivo_50','filtri_finali','dopo_filtri','p05','supera_tutto']].sum().to_csv(report/f'per_{name}.csv')
    accounts=pd.DataFrame([r[2] for r in results])
    accounts.to_csv(report/'conti.csv',index=False)
    print(accounts.T.to_string())
    print((report/'per_prova.csv').read_text())

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--root',type=Path,default=Path('.'))
    p.add_argument('--output',type=Path,default=Path('esiti'))
    a=p.parse_args()
    run(a.root,a.output)
