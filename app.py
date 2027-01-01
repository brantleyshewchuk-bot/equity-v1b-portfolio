
import streamlit as st
import hmac,hashlib,time
st.set_page_config(page_title='Equity Portfolio',layout='wide')
st.title('Equity Portfolio')
try:
    secret=str(st.secrets['APP_PASSWORD'])
    if len(secret)<20: raise ValueError()
except Exception:
    st.info('Access has not been configured.'); st.stop()
pin=hashlib.sha256(secret.encode()).hexdigest()
def check():
    guess=st.session_state.pop('gkt_password','')
    t=time.time()
    if t<st.session_state.get('blocked_until',0): return
    if hmac.compare_digest(str(guess).encode(),secret.encode()):
        st.session_state.auth_until=t+1800; st.session_state.auth_pin=pin; st.session_state.failures=0
    else:
        st.session_state.failures=st.session_state.get('failures',0)+1
        if st.session_state.failures>=5:
            st.session_state.blocked_until=t+60; st.session_state.failures=0
        st.session_state.auth_error=True
if st.session_state.get('auth_pin')!=pin or time.time()>=st.session_state.get('auth_until',0):
    if st.session_state.pop('auth_error',False): st.error('Access denied.')
    with st.form('unlock',clear_on_submit=True):
        st.text_input('Password',type='password',key='gkt_password')
        st.form_submit_button('Unlock',on_click=check)
    st.stop()
if st.button('Lock dashboard'):
    st.session_state.clear(); st.rerun()
# Never load private plan or connect before authentication. No shared data cache.
try:
    dsn=st.secrets['DATABASE_READ_PASSWORD']
except Exception:
    st.info('Authenticated. Durable database is not configured yet.'); st.stop()
try:
    import pandas as pd
    from gkt_cloud_journal import read_cloud
    from gkt_lifecycle import validate
    rev,s,checksum=read_cloud(str(dsn),validate)
    if s['Mode']!='REAL_RELEASE_CANDIDATE': raise ValueError()
except Exception:
    st.error('Portfolio storage is unavailable or failed integrity checks.'); st.stop()
plan=s['Plan']; funded=s['Actual_Funded_Capital_USD']
st.caption('Hypothetical paper portfolio • no brokerage connection')
a,b,c=st.columns(3)
a.metric('Planned capital',f"${plan['Capital']:,.2f}")
b.metric('Funded paper capital',f"${funded:,.2f}")
c.metric('Ledger revision',rev)
st.caption('Operational status: '+('Active paper ledger' if s['Forward_Testing_Activated'] else 'Awaiting authorization'))
tabs=st.tabs(['Master portfolio','Signal','Holdings','Performance','Readiness'])
with tabs[0]:
    st.dataframe([{'Sleeve':k,'Target USD':v,'Target %':v/plan['Capital']*100,'Funded sleeve USD':v if funded else 0} for k,v in plan['Sleeves'].items()],hide_index=True)
with tabs[1]:
    st.caption(f"Initial signal: {plan['Signal']['Signal_Date']} | initial execution: {plan['Signal']['Execution_Date']}")
    st.dataframe(plan['Signal']['Portfolio'],hide_index=True)
    if s['Simulation_Metadata']:
        st.subheader('Current signal'); st.dataframe(s['Simulation_Metadata']['Signal']['Portfolio'],hide_index=True)
with tabs[2]:
    meta=s.get('Simulation_Metadata') or {}; report=meta.get('Last_Report') or {}
    if report:
        cols=st.columns(3)
        for box,key in zip(cols,['NAV','Cash','Dividend_Receivables']): box.metric(key.replace('_',' '),f"${float(report[key]):,.2f}")
        p=pd.DataFrame(report['Positions'])
        if not p.empty:
            p['Actual allocation (%)']=pd.to_numeric(p['Actual_Weight'])*100
            st.dataframe(p,hide_index=True)
        st.dataframe([{'Accounting':k,'USD':report[k]} for k in ['Realized_PnL','Unrealized_PnL','Total_Modeled_Costs','Dividend_Income_Recognized','Dividends_Received'] if k in report],hide_index=True)
    else: st.info('No simulated execution has been recorded.')
with tabs[3]:
    p=s.get('Practical'); t=s.get('Theoretical')
    if p and t and p['Daily_Log']:
        x=pd.DataFrame(p['Daily_Log'])[['Date','NAV']].rename(columns={'NAV':'Practical'})
        y=pd.DataFrame(t['Daily_Log'])[['Date','NAV','Benchmark_NAV']].rename(columns={'NAV':'Theoretical','Benchmark_NAV':'SPY'})
        z=x.merge(y,on='Date',validate='one_to_one').set_index('Date').astype(float)
        st.line_chart(z); st.dataframe(z)
        v=pd.concat([pd.DataFrame([{k:plan['Capital'] for k in z.columns}]),z.reset_index(drop=True)],ignore_index=True)
        returns=v.pct_change().dropna()
        st.dataframe([{'Series':k,'Total return (%)':100*(v[k].iloc[-1]/plan['Capital']-1),'Max drawdown (%)':100*(v[k]/v[k].cummax()-1).min(),'Annualized volatility (%)':100*returns[k].std(ddof=1)*252**.5 if len(returns)>1 else None} for k in v],hide_index=True)
        st.dataframe(s['Monthly_Reviews'],hide_index=True)
    else: st.info('No finalized daily valuations.')
with tabs[4]:
    st.caption('The website is password-gated, not platform-private. This dashboard uses read-only database access.')
    st.write('Data adoption and funding require the separately authorized writer.')
    st.write('Journal hash chain and state checks verified through revision',rev)
    st.write('Pre-launch activation gates recorded:',plan['Open_Activation_Gates'])
    st.write('Initial signal reviewed before execution:',plan.get('Original_Signal_Recorded_At','Unavailable'))
