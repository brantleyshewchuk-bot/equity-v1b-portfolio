
import streamlit as st
import hmac,hashlib,time
st.set_page_config(page_title='Portfolio Management',layout='wide')
st.markdown('''<style>
.stApp {font-variant-numeric:tabular-nums;}
[data-testid="stMetric"] {background:#131d2b;border:1px solid #29384a;border-radius:12px;padding:16px 14px;}
[data-testid="stMetricLabel"] {font-size:.85rem;color:#a7b6c9;}
[data-testid="stMetricValue"] {font-size:clamp(1.2rem,2vw,2.05rem);}
[data-testid="stMainBlockContainer"] {padding-top:2.4rem;}
</style>''',unsafe_allow_html=True)
st.title('Portfolio Management')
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
# Only reached after existing password guard. No writer, market data or owner secret.
try:
    import pandas as pd
    import numpy as np
    import plotly.graph_objects as go
    from gkt_cloud_journal import read_cloud
    from gkt_lifecycle import validate
    password=st.secrets['DATABASE_READ_PASSWORD']
    rev,s,checksum=read_cloud(str(password),validate)
    del password
    if s['Mode']!='REAL_RELEASE_CANDIDATE': raise ValueError('Unexpected ledger mode')
except Exception:
    st.error('Portfolio storage is unavailable or failed integrity checks.'); st.stop()

# Presentation helpers only. The source ledger is never modified.
from decimal import Decimal, InvalidOperation
def number(v):
    try:
        n=float(v)
        return n if np.isfinite(n) else None
    except (ValueError,TypeError,OverflowError): return None
def dollars(v):
    n=number(v)
    return '—' if n is None else (f'-${abs(n):,.2f}' if n<0 else f'${n:,.2f}')
def percent(v, signed=False):
    n=number(v)
    return '—' if n is None else (f'{n:+.2f}%' if signed else f'{n:.2f}%')
def pct(v):
    n=number(v)
    return None if n is None else n*100
def frame(items):
    return pd.DataFrame(items if isinstance(items,list) else [])
def show_table(df,money=(),percent_cols=(),integer=(),key=None):
    df=df.copy()
    config={}
    for c in money:
        if c in df:
            df[c]=pd.to_numeric(df[c],errors='coerce')
            config[c]=st.column_config.NumberColumn(c,format='dollar')
    for c in percent_cols:
        if c in df:
            df[c]=pd.to_numeric(df[c],errors='coerce')
            config[c]=st.column_config.NumberColumn(c,format='%.2f%%')
    for c in integer:
        if c in df:
            df[c]=pd.to_numeric(df[c],errors='coerce')
            config[c]=st.column_config.NumberColumn(c,format='%d')
    st.dataframe(df,hide_index=True,use_container_width=True,column_config=config,key=key)
def chart_layout(fig, height=320):
    fig.update_layout(height=height,margin=dict(l=12,r=12,t=16,b=12),
        paper_bgcolor='rgba(0,0,0,0)',plot_bgcolor='rgba(0,0,0,0)',
        font=dict(color='#d9e4f2',size=12),legend=dict(orientation='h',y=1.06,x=0),
        hovermode='x unified',xaxis=dict(gridcolor='#253545'),yaxis=dict(gridcolor='#253545'))
    return fig
def donut(values,labels,colors,key):
    if sum(values)<=0: st.info('No funded allocation.'); return
    fig=go.Figure(go.Pie(labels=labels,values=values,hole=.70,sort=False,
        marker=dict(colors=colors,line=dict(color='#111b28',width=2)),
        textinfo='none',hovertemplate='%{label}: $%{value:,.2f} (%{percent})<extra></extra>'))
    chart_layout(fig,255)
    fig.update_layout(showlegend=False,hovermode='closest')
    st.plotly_chart(fig,use_container_width=True,key=key,config={'displayModeBar':False})
def metric_grid(items):
    cols=st.columns(len(items))
    for col,(label,val) in zip(cols,items): col.metric(label,val)
def position_view(report,signal):
    pos=frame(report.get('Positions',[]))
    if pos.empty: return pos
    ranking=frame(signal.get('Portfolio',[]))
    if 'Ticker' in ranking:
        for col in ('Rank','RS6','Target_Weight'):
            if col in ranking and col not in pos:
                pos=pos.merge(ranking[['Ticker',col]].drop_duplicates('Ticker'),on='Ticker',how='left',validate='many_to_one')
    if 'Actual_Weight' in pos: pos['Actual %']=pos.Actual_Weight.map(pct)
    if 'Target_Weight' in pos: pos['Target %']=pos.Target_Weight.map(pct)
    if {'Cost_Basis','Market_Value'}.issubset(pos):
        basis=pd.to_numeric(pos.Cost_Basis,errors='coerce')
        value=pd.to_numeric(pos.Market_Value,errors='coerce')
        pos['Unrealized return %']=100*(value/basis.where(basis>0)-1)
    names={'Ticker':'Ticker','Shares':'Shares','Rank':'Signal rank','RS6':'Signal RS6',
           'Market_Price':'Last raw mark','Cost_Basis':'Cost basis','Market_Value':'Market value',
           'Unrealized_PnL':'Unrealized P&L','Realized_PnL':'Realized P&L'}
    order=['Ticker','Rank','RS6','Shares','Market_Price','Market_Value','Target %','Actual %',
           'Cost_Basis','Unrealized_PnL','Realized_PnL','Unrealized return %']
    return pos[[c for c in order if c in pos]].rename(columns=names)
def history(p,t,capital,inception):
    names=['Practical','Theoretical','SPY']
    if not p or not t or not p.get('Daily_Log') or not t.get('Daily_Log'):
        return pd.DataFrame(columns=names,index=pd.DatetimeIndex([],name='Date'))
    a=frame(p['Daily_Log'])[['Date','NAV']].rename(columns={'NAV':'Practical'})
    b=frame(t['Daily_Log'])[['Date','NAV','Benchmark_NAV']].rename(columns={'NAV':'Theoretical','Benchmark_NAV':'SPY'})
    if a.Date.tolist()!=b.Date.tolist(): raise ValueError('Daily logs unsynchronized')
    h=a.merge(b,on='Date',validate='one_to_one')
    h['Date']=pd.to_datetime(h.Date,errors='raise')
    h=h.set_index('Date')[names].apply(pd.to_numeric,errors='raise').sort_index()
    if not np.isfinite(h.to_numpy()).all() or (h<=0).any().any(): raise ValueError('Invalid valuation')
    # The actual inception anchor, not a fabricated market valuation.
    base=pd.Timestamp(inception)
    if h.index.min()<=base: raise ValueError('Invalid daily valuation date')
    return pd.concat([pd.DataFrame([{k:capital for k in names}],index=pd.DatetimeIndex([base],name='Date')),h])
def risk_table(h):
    returns=h.pct_change().dropna()
    ans=[]
    for k in h.columns:
        r=returns[k]
        n=len(r)
        enough=n>=20
        vol=float(r.std(ddof=1)) if enough else None
        downside=float(np.sqrt(np.mean(np.minimum(r,0)**2))) if enough else None
        ans.append({'Series':k,'Sessions':n,'Return %':100*(h[k].iloc[-1]/h[k].iloc[0]-1),
                    'Max drawdown %':100*(h[k]/h[k].cummax()-1).min(),
                    'Annualized volatility %':None if vol is None else 100*vol*np.sqrt(252),
                    'Sharpe (0% RF)':None if not vol else float(r.mean()/vol*np.sqrt(252)),
                    'Sortino (0% hurdle)':None if not downside else float(r.mean()/downside*np.sqrt(252)),
                    'Tracking error %':float((r-returns.SPY).std(ddof=1)*np.sqrt(252)*100) if enough and k!='SPY' else None})
    return pd.DataFrame(ans)
def plot_history(h,key,as_return=False,drawdown=False):
    if h.empty:
        st.info('Awaiting first finalized daily valuation. No market performance has been recorded.')
        return
    fig=go.Figure()
    for name,color in [('Practical','#38d6a1'),('Theoretical','#69a8ff'),('SPY','#a4b2c6')]:
        y=h[name]
        if drawdown: y=(y/y.cummax()-1)*100
        elif as_return: y=(y/y.iloc[0]-1)*100
        fig.add_trace(go.Scatter(x=h.index,y=y,mode='lines+markers' if len(y)<10 else 'lines',
            name=name,line=dict(color=color,width=2.5),hovertemplate='%{y:,.2f}<extra>%{fullData.name}</extra>'))
    chart_layout(fig)
    fig.update_yaxes(ticksuffix='%' if as_return or drawdown else '',tickprefix='' if as_return or drawdown else '$')
    st.plotly_chart(fig,use_container_width=True,key=key,config={'displaylogo':False})

plan=s['Plan']; funded=s['Actual_Funded_Capital_USD']; active=s['Forward_Testing_Activated']
p=s.get('Practical') or {}; t=s.get('Theoretical') or {}
meta=s.get('Simulation_Metadata') or {}
report=meta.get('Last_Report') or {}
events=meta.get('Review_Events',[])
signal=meta.get('Signal') or plan['Signal']
valuation_events=[e for e in events if e['Type'] in ('VALUATION','REBALANCE')]
report_event=valuation_events[-1] if valuation_events else None
stale=bool(report and (not report_event or (events and events[-1]['Id']!=report_event['Id'])))
# An action after the most recent pricing snapshot can change cash/shares.
# Never label an old report as current; live cash is from the practical ledger.
report_date=report_event['Date'] if report_event else None
cash=number(p.get('Cash')) if active else 0
initial_cash_only=active and not report and not p.get('Positions') and not events
nav=number(report.get('NAV')) if report and not stale else (cash if initial_cash_only else None)
invested=number(report.get('Equity_Value')) if report and not stale else (0 if initial_cash_only else None)
receivables=number(report.get('Dividend_Receivables')) if report and not stale else (0 if initial_cash_only else None)
h=history(p,t,plan['Capital'],plan['Inception_Date'])
totalret=(nav/funded-1)*100 if nav is not None and funded else None
positions=position_view(report,signal)
sleeves=plan['Sleeves']
order=['Equities','Crypto','Metals','Defensive']
colors=['#38d6a1','#f5ab56','#a4b2c6','#69a8ff']
st.caption('H100 Persistence  /  Paper only  /  No brokerage connection')
head,buttons=st.columns([4,1])
with head:
    st.subheader('Master portfolio')
    st.caption(('Active paper ledger' if active else 'Awaiting authorization')+'  ·  Ledger revision '+str(rev))
with buttons:
    st.button('Refresh data',key='refresh')
metric_grid([('Master NAV',dollars(nav)),('Total return',percent(totalret,True)),('Available cash',dollars(cash)),('Invested capital',dollars(invested))])
st.caption(('Accounting snapshot: '+str(report_date) if report_date else 'Inception: '+plan['Inception_Date'])+
           '  ·  Funded paper capital: '+dollars(funded)+'  ·  Positions: '+str(len(p.get('Positions',{}))))
if stale: st.warning('A later ledger event exists. Last priced holdings and NAV are historical snapshots; current NAV is unavailable until reconciled.')
if not active: st.info('Not funded; no paper activity authorized.')
tabs=st.tabs(['Overview','Equities & signal','Performance & risk','Activity','Other assets','Readiness'])
with tabs[0]:
    left,right=st.columns([1.55,1])
    with left:
        st.subheader('Portfolio performance')
        plot_history(h,'overview_nav')
        if h.empty and initial_cash_only: st.caption('Inception cash: '+dollars(cash)+'; benchmark anchor is the prior approved signal close.')
    with right:
        st.subheader('Actual exposure')
        if nav is not None and all(v is not None for v in (cash,invested,receivables)) and min(cash,invested,receivables)>=0:
            donut([cash,invested,receivables],['Cash','Equities invested','Dividend receivables'],['#69a8ff','#38d6a1','#f5ab56'],'actual_exposure')
            show_table(pd.DataFrame([{'Exposure':k,'USD':v,'NAV %':100*v/nav if nav else None}
                for k,v in [('Cash',cash),('Equities invested',invested),('Dividend receivables',receivables)]]),money=['USD'],percent_cols=['NAV %'],key='exposure_table')
        else: st.info('Awaiting reconciled pricing snapshot.')
    st.divider()
    left,right=st.columns([1,1.5])
    with left:
        st.subheader('Target sleeve allocation')
        donut([sleeves[k] for k in order],order,colors,'target_sleeves')
    with right:
        st.subheader('Capital allocation')
        show_table(pd.DataFrame([{'Sleeve':k,'Target USD':sleeves[k],'Target %':100*sleeves[k]/plan['Capital'],
               'Initial funded USD':sleeves[k] if funded else 0} for k in order]),money=['Target USD','Initial funded USD'],percent_cols=['Target %'],key='sleeves')
        st.caption('Targets and initial funding are not current market values. Other sleeves are unallocated.')
    st.subheader('Operational timeline')
    metric_grid([('Signal date',signal['Signal_Date']),('Scheduled execution',signal['Execution_Date']),('Last daily valuation',str(meta.get('Last_Valuation') or 'Pending'))])
    st.caption('Pending execution' if signal.get('Targets') else 'No pending targets in latest signal.')
with tabs[1]:
    st.subheader('Current equity holdings')
    if positions.empty:
        st.info('No simulated purchases have been recorded.' if not p.get('Positions') else 'No priced position report available.')
    else:
        st.caption('Last report: '+str(report_date)+' · Signal rank is from the recorded signal, not a live ranking.')
        show_table(positions,money=['Last raw mark','Market value','Cost basis','Unrealized P&L','Realized P&L'],
            percent_cols=['Target %','Actual %','Unrealized return %'],integer=['Shares','Signal rank'],key='holdings')
        if stale:
            st.caption('Current ledger quantities (unpriced)')
            show_table(pd.DataFrame([{'Ticker':k,'Shares':v.get('Shares')} for k,v in p.get('Positions',{}).items()]),integer=['Shares'],key='unpriced')
        if 'Market value' in positions:
            q=positions.sort_values('Market value' if pd.api.types.is_numeric_dtype(positions['Market value']) else 'Ticker')
            fig=go.Figure(go.Bar(x=pd.to_numeric(q['Market value'],errors='coerce'),y=q.Ticker,orientation='h',marker_color='#38d6a1'))
            chart_layout(fig,max(280,len(q)*30+60)); fig.update_xaxes(tickprefix='$')
            st.plotly_chart(fig,use_container_width=True,key='holding_exposure',config={'displayModeBar':False})
    st.divider()
    st.subheader('Latest recorded H100 signal')
    st.caption('Signal: '+signal['Signal_Date']+' · Scheduled execution: '+signal['Execution_Date']+
               ' · '+('Awaiting execution' if signal.get('Targets') else 'No pending targets'))
    source=frame(signal.get('Portfolio',[]))
    if not source.empty:
        if 'Target_Weight' in source: source['Target %']=source.Target_Weight.map(pct)
        columns=['Ticker','Rank','RS6','Target %','Signal_Raw_Close_Reference_Only','Target_Budget_USD']
        display=source[[k for k in columns if k in source]].rename(columns={'Rank':'Rank','Signal_Raw_Close_Reference_Only':'Signal reference only','Target_Budget_USD':'Target budget USD'})
        show_table(display,money=['Signal reference only','Target budget USD'],percent_cols=['Target %'],integer=['Rank'],key='signal')
        st.caption('Signal reference prices are not fills. Target weights do not change based on execution-day price movement.')
    st.caption('Company names, sector and individual price charts require verified metadata/history not provided by this ledger.')
with tabs[2]:
    st.subheader('Performance and risk')
    opt=st.radio('Chart view',['Portfolio value','Cumulative return','Drawdown'],horizontal=True,key='perf_view')
    plot_history(h,'perf_chart',as_return=opt=='Cumulative return',drawdown=opt=='Drawdown')
    if not h.empty:
        show_table(risk_table(h),percent_cols=['Return %','Max drawdown %','Annualized volatility %','Tracking error %'],integer=['Sessions'],key='risk')
        st.caption('Risk ratios and annualized volatility require at least 20 daily returns. Sharpe and Sortino use an explicitly labeled 0% annual risk-free/hurdle assumption for descriptive comparison only; 252 sessions/year. The inception anchor is included in drawdown.')
        st.subheader('Monthly returns')
        month_rows=[]
        prev=h.iloc[0]
        finalized={str(x['Date'])[:7] for x in s.get('Monthly_Reviews',[])}
        for month,group in h.iloc[1:].groupby(h.iloc[1:].index.to_period('M')):
            last=group.iloc[-1]
            month_rows.append({'Month':str(month),'Status':'Reviewed' if str(month) in finalized else 'Not yet reviewed',
                **{k+' %':100*(last[k]/prev[k]-1) for k in h.columns}})
            prev=last
        show_table(pd.DataFrame(month_rows),percent_cols=['Practical %','Theoretical %','SPY %'],key='monthly')
        st.subheader('Valuation history')
        show_table(h.reset_index(),money=['Practical','Theoretical','SPY'],key='history')
    else: st.caption('Returns, volatility, drawdown and risk ratios are unavailable until qualifying valuations are recorded.')
with tabs[3]:
    st.subheader('Transaction accounting')
    if report:
        metric_grid([('Realized P&L',dollars(report.get('Realized_PnL'))),('Unrealized P&L',dollars(report.get('Unrealized_PnL'))),('Modeled costs',dollars(report.get('Total_Modeled_Costs')))])
        metric_grid([('Dividend income recognized',dollars(report.get('Dividend_Income_Recognized'))),('Dividends received',dollars(report.get('Dividends_Received'))),('Dividend receivables',dollars(report.get('Dividend_Receivables')))])
        st.caption('Accounting amounts as of the last priced report: '+str(report_date))
    else: st.info('No transaction accounting report yet.')
    st.subheader('Verified operational events')
    if events:
        show_table(frame(events).drop(columns=['Payload_SHA256'],errors='ignore'),key='events')
    else: st.caption('No execution, valuation or corporate-action events recorded.')
    st.subheader('Recorded trade details')
    found=False
    # Show only explicitly stored records; never infer a fill from a signal or valuation.
    for name in ('Trade_Log','Trades','Trade_History','Execution_Log','Transaction_Log','Transactions','Rebalance_Log','Order_Log','Trade_Ledger'):
        log=p.get(name)
        if isinstance(log,list) and log and all(isinstance(row,dict) for row in log):
            found=True
            with st.expander(name.replace('_',' '),expanded=True):
                try: show_table(pd.json_normalize(log, max_level=1),key='trade_'+name)
                except Exception: st.json(log)
    if not found: st.caption('No per-trade records exposed through the available practical ledger fields.')
with tabs[4]:
    st.subheader('Future asset sleeves')
    for k in ('Crypto','Metals','Defensive'):
        with st.container(border=True):
            st.markdown('**'+k+'**')
            metric_grid([('Target capital',dollars(sleeves[k])),('Target allocation',percent(100*sleeves[k]/plan['Capital']))])
            st.caption('Not integrated; no capital transfer, positions or performance imported.')
    st.caption('The existing Bitcoin application is separate and unchanged.')
with tabs[5]:
    st.subheader('Ledger and data integrity')
    metric_grid([('Ledger revision',str(rev)),('Planned capital',dollars(plan['Capital'])),('Funded paper capital',dollars(funded))])
    st.write('Operational universe adopted:',bool(s['Operational_Universe_Adopted']))
    st.write('Reviewed signal membership:',len(signal['Membership']))
    st.write('Last event recorded (UTC):',s.get('Last_Recorded_At'))
    st.write('Original signal recorded:',plan.get('Original_Signal_Recorded_At','Unavailable'))
    st.caption('Journal hash chain and state validation completed by the existing read-only reader.')
    st.code(checksum,language=None)
    st.info('This password-gated public dashboard cannot submit trades or append events. Full historical parity, corporate-action feed and managed disaster recovery remain uncertified.')
    st.caption('Dashboard V2 is a reporting interface. The frozen strategy, execution rules and ledger are unchanged.')
