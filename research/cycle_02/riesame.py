"""Verifica sui 24 mesi precedenti e sensibilità alle parità, successiva alla selezione."""
import argparse
from collections import defaultdict
from pathlib import Path
import pandas as pd
import numpy as np
if __package__:
    from . import ciclo as c, audit2 as a
else:
    import ciclo as c, audit2 as a

def alternative(all_signals,universe,dates):
    rows=[]
    for rule in c.BREAK:
        events=all_signals[all_signals[rule]]
        for k in range(len(universe)):
            f=events.copy()
            f['ordine']=(f.priorita-k)%len(universe)
            winners=f.sort_values(['data','inizio','ordine']).drop_duplicates('data')
            for yr in [2023,2025]:
                z=winners[winners.data.dt.year.between(yr,yr+1)]
                rows.append(dict(conto=rule,rotazione=k,inizio_periodo=yr,**c.stats(z)))
    return pd.DataFrame(rows)

def run(root,out):
    dst=out/'antecedente'
    dst.mkdir(exist_ok=True,parents=True)
    group={s:g for g,ss in c.load_json(root/'nuovi.json').items() for s in ss.split()}
    universe=c.load_json(root/'minuti.json')
    dates,regular=a.calendario(root)
    spy=c.bars(root,'SPY',dates)
    first=c.minute(root,dst,group,universe,spy,first_year=2023)
    raw,earlier=c.prioritize(first,c.BREAK,universe,dates)
    raw.to_csv(dst/'segnali.csv',index=False)
    earlier.to_csv(dst/'operazioni.csv',index=False)
    indep=defaultdict(list)
    syms=a.aperture(root,dates,regular,indep,anno=2023)
    assert len(earlier)==len(indep)
    for r in earlier.itertuples():
        i=dates.get_loc(r.data)
        m,s,p,q=a.priorita(indep.pop((r.conto,i)),syms,i)
        assert s==r.symbol and r.inizio==f'{m//60:02d}:{m%60:02d}'
        a.confronta([p,q,*a.costi(p,q)],[r.ingresso,r.uscita,r.lordo,r.netto,r.stress],s)
    assert not indep
    print(len(earlier),'righe dei conti 2023–24 verificate')
    recent=pd.read_csv(out/'segnali_apertura.csv',parse_dates=['data'])
    all_signals=pd.concat([raw,recent],ignore_index=True)
    alt=alternative(all_signals,universe,dates)
    alt.to_csv(dst/'rotazioni.csv',index=False)
    recent_trades=pd.read_csv(out/'operazioni.csv',parse_dates=['data'])
    all_trades=pd.concat([earlier,recent_trades[recent_trades.conto.isin(c.BREAK)]],ignore_index=True)
    stats=[]
    for rule,sub in all_trades.groupby('conto'):
        for year in [2023,2024,2025,2026,'2023-24','2025-26','2023-26']:
            if isinstance(year,int):z=sub[sub.data.dt.year==year]
            elif year=='2023-24':z=sub[sub.data.dt.year<=2024]
            elif year=='2025-26':z=sub[sub.data.dt.year>=2025]
            else:z=sub
            stats.append(dict(conto=rule,periodo=year,**c.stats(z)))
            if year in ('2023-24','2025-26'):
                check=alt[(alt.conto==rule)&(alt.rotazione==0)&(alt.inizio_periodo==int(year[:4]))]
                a.confronta(check.netto.sum(),z.netto.sum(),rule)
    summary=pd.DataFrame(stats)
    summary.to_csv(dst/'quattro_anni.csv',index=False)
    print(summary[['conto','periodo','n','non_misurabili','netto','stress','senza3']].round(2).to_string(index=False))
    print(alt.groupby(['conto','inizio_periodo']).netto.agg(['min','median','max']).round(2))

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--root',type=Path,default=Path('.'))
    p.add_argument('--output',type=Path,default=Path('esiti'))
    args=p.parse_args()
    run(args.root,args.output)
