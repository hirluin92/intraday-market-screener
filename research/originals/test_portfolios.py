"""Small reproducible cash, concurrency and side accounting checks."""
import pandas as pd
import pytest
from portfolios import TRACE,book

def orders(items):
    return pd.DataFrame([{**dict.fromkeys(TRACE,0), 'symbol':sym,'active':a,'hour':11,
        'fill':a if x else -1,'end':b,'end1':b,'entry_price':100,'stop_loss':99,'price':100,
        'side':side,'x1':x,'x2':x} for sym,a,b,x,side in items])

def test_pending_and_same_minute_block():
    d=orders([('A',1,5,0,1),('A',2,3,200,1),('A',5,5,101,1),('A',6,10,101,1)])
    t,n,_=book(d)
    assert n==2 and t.index.tolist()==[3] and t.gross.iat[0]==10

def test_slots_and_cash_reserved():
    d=orders([(i,0,1,101,1) for i in 'ABCD'])
    t,n,_=book(d)
    assert n==3 and t.symbol.tolist()==list('ABC')
    assert (t.q1+t.q2).tolist()==[10,10,9]

def test_split_costs_short():
    d=orders([('A',1,2,99,-1)])
    t,n,_=book(d)
    assert t.net.iat[0]==pytest.approx(10-4*.35-1990*.0001)

def test_one_share_one_target():
    d=orders([('A',1,2,611,1)])
    d['entry_price']=d['price']=610
    d['stop_loss']=607
    d['x2']=617
    t,n,_=book(d)
    assert t.q2.iat[0]==0 and t.net.iat[0]==pytest.approx(1-.7-.1221)

def test_impossible_price():
    d=orders([('A',1,2,1610,1)])
    d['entry_price']=d['price']=1510
    d['stop_loss']=1509
    t,n,r=book(d)
    assert t.empty and n==0 and r==1

@pytest.mark.parametrize('spread',[-4.,0.,4.])
def test_engulfing_is_never_execute_under_default_regime(spread):
    from app.services.regime_filter_service import RegimeFilter
    from app.services.opportunity_validator import validate_opportunity
    from types import SimpleNamespace
    prior=SimpleNamespace(timestamp=pd.Timestamp('2026-03-10',tz='UTC'),price_vs_ema50_pct=spread)
    decision,_=validate_opportunity(
        symbol='AMD',timeframe='1h',provider='yahoo_finance',pattern_name='engulfing_bullish',
        timestamp=pd.Timestamp('2026-03-11T15:30Z'),direction='bullish',pattern_strength=.7,
        confluence_count=2,final_score=95.,screener_score=11,risk_pct=1.,regime_filter=RegimeFilter([prior]))
    assert decision=='monitor'
