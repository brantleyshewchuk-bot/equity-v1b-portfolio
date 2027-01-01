
import re
import pandas as pd
from portfolio_ledger_v1 import need,clone,enc,digest
from gkq_release_candidate import preview_initial,transition,preview_next_signal,utc
from operational_workflow_v1 import exchange_calendar,monthly_signal_session
import practical_portfolio_v1 as practical
GATES={'History_Adoption','Methodology_Limitations','Execution_Convention','Corporate_Action_Workflow','Incremental_Data_Adoption','Subcent_Accounting','Parallel_Lifecycle','Production_Persistence','Membership_Adoption','Private_Access','Paper_Activation'}
def genesis(plan):
    return {'Mode':plan['Mode'],'Plan':clone(plan),'Plan_SHA256':digest(plan),'Actual_Funded_Capital_USD':0,'Forward_Testing_Activated':False,'Operational_Universe_Adopted':False,'Approval_SHA256':None,'Practical':None,'Theoretical':None,'Simulation_Metadata':None,'Last_Recorded_At':None,'Monthly_Reviews':[]}
def validate(s):
    p=s['Plan']; sig=p['Signal']; need(s['Plan_SHA256']==digest(p),'Plan fingerprint mismatch')
    need(s['Mode']==p['Mode'] and s['Mode'] in ('REAL_RELEASE_CANDIDATE','SYNTHETIC_REHEARSAL'),'Wrong mode')
    need(p['Capital']==100000 and sum(p['Sleeves'].values())==100000 and p['Sleeves']['Equities']==100000,'Invalid capital plan')
    need(len(sig['Targets'])==10 and len(set(sig['Targets']))==10 and set(sig['Targets']).issubset(sig['Membership']),'Invalid targets')
    need((s['Practical'] is None)==(s['Theoretical'] is None)==(s['Simulation_Metadata'] is None),'Account state mismatch')
    if s['Practical'] is not None:
        practical.validate_state(s['Practical'])
        need([v['Date'] for v in s['Practical']['Daily_Log']]==[v['Date'] for v in s['Theoretical']['Daily_Log']],'Unsynchronized daily logs')
    if s['Mode']=='SYNTHETIC_REHEARSAL':
        need(all(re.fullmatch(r'TEST[0-9]+',x) for x in sig['Membership']),'Non-synthetic symbol')
        need(s['Actual_Funded_Capital_USD']==0 and not s['Forward_Testing_Activated'] and not s['Operational_Universe_Adopted'],'Synthetic activation')
    elif s['Forward_Testing_Activated']:
        need(s['Actual_Funded_Capital_USD']==100000 and s['Operational_Universe_Adopted'] and s['Practical'] is not None and s['Approval_SHA256'],'Missing release evidence')
    else:
        need(s['Actual_Funded_Capital_USD']==0 and not s['Operational_Universe_Adopted'] and s['Practical'] is None,'Unapproved funding')
    return True
def inner(s):
    return dict(clone(s['Simulation_Metadata']),Practical=clone(s['Practical']),Theoretical=clone(s['Theoretical']))
def store(s,x):
    s['Practical']=x['Practical']; s['Theoretical']=x['Theoretical']
    s['Simulation_Metadata']={k:v for k,v in x.items() if k not in ('Practical','Theoretical')}
    return s
def make_reducer(approval=None,pinned_approval_sha=None,verified_event_digests=None):
    # A later authorized release must provide both the approval document and its
    # independently pinned hash. The app has no writable credentials or controls.
    approved=clone(approval) if approval is not None else None
    trusted=dict(verified_event_digests or {})
    def reduce(s,e):
        validate(s); s=clone(s); real=s['Mode']=='REAL_RELEASE_CANDIDATE'
        need(set(e)=={'Id','Type','Date','Recorded_At','Data'},'Invalid event envelope')
        at=utc(e['Recorded_At']); date=e['Date']; kind=e['Type']; d=e['Data']
        need(str(pd.Timestamp(date).date())==date and date>=s['Plan']['Inception_Date'],'Invalid event date')
        need(s['Last_Recorded_At'] is None or at>=utc(s['Last_Recorded_At']),'Recording time reversed')
        if real:
            need(approved is not None and pinned_approval_sha==digest(approved) and approved.get('Mode')=='PAPER_ONLY' and approved.get('Plan_SHA256')==s['Plan_SHA256'],'Operational writer locked')
            need(set(approved.get('Gate_Decisions',{}))==GATES and all(v is True for v in approved['Gate_Decisions'].values()),'Release decisions incomplete')
            need(utc(approved['Approved_At'])<=at<=pd.Timestamp.now(tz='UTC'),'Invalid release timestamp')
            need(trusted.get(e['Id'])==digest(e),'Event not independently authorized')
            if s['Forward_Testing_Activated']: need(s['Approval_SHA256']==pinned_approval_sha,'Release changed')
        if kind=='INITIALIZE':
            need(s['Practical'] is None and d=={},'Duplicate initialization')
            plan=s['Plan']
            need(date==plan['Inception_Date'],'Wrong planned inception date')
            need(at>=utc(plan['Earliest_Funding_At']) and at<exchange_calendar().session_open(plan['Signal']['Execution_Date']),'Funding outside authorized window')
            x=preview_initial(plan['Signal'],plan['Benchmark_Reference'],plan['Signal']['Signal_Date'])
            s=store(s,x)
            if real:
                s['Actual_Funded_Capital_USD']=100000; s['Forward_Testing_Activated']=True; s['Operational_Universe_Adopted']=True; s['Approval_SHA256']=pinned_approval_sha
        else:
            need(s['Practical'] is not None,'Portfolio not initialized')
            x=inner(s)
            if kind=='NEXT_SIGNAL':
                prices={t:pd.DataFrame(records) for t,records in d['Histories'].items()}
                x=preview_next_signal(x,prices,d['Members'],date,d['Membership_Effective'],d['Membership_Available'],d['Price_Available'],e['Recorded_At'])
            elif kind=='MONTHLY_REVIEW':
                need(d=={} and x['Last_Valuation']==date,'Finalized valuation required')
                need(date==str(pd.Timestamp(monthly_signal_session(int(date[:4]),int(date[5:7]))).date()),'Not monthly cutoff')
                need(not s['Monthly_Reviews'] or s['Monthly_Reviews'][-1]['Date']<date,'Duplicate or stale review')
                s['Monthly_Reviews'].append({'Date':date,'Practical':clone(x['Practical']['Daily_Log'][-1]),'Theoretical':clone(x['Theoretical']['Daily_Log'][-1])})
            else:
                need(kind in ('REBALANCE','VALUATION','DIVIDEND_EX','DIVIDEND_PAY','SPLIT'),'Unsupported event')
                if kind in ('REBALANCE','VALUATION'): need(utc(d['Recorded_At'])==at,'Recording timestamp mismatch')
                if kind=='VALUATION' and x['Last_Valuation'] is None: need(date==s['Plan']['Signal']['Execution_Date'],'First valuation must be execution session')
                x=transition(x,{'Id':e['Id'],'Type':kind,'Date':date,'Data':d})
            s=store(s,x)
        s['Last_Recorded_At']=e['Recorded_At']; validate(s); return s
    return reduce
