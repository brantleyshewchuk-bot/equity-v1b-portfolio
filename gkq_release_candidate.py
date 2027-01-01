
from decimal import Decimal
import pandas as pd
import numpy as np

import practical_portfolio_v1 as practical
import paper_portfolio_v1 as theoretical

from h100_engine_v1 import (
    build_aligned_price_panel,
    rank_h100_universe,
    select_h100_portfolio
)

from operational_workflow_v1 import (
    exchange_calendar,
    monthly_signal_session,
    next_execution_session
)

from portfolio_ledger_v1 import (
    clone,
    native,
    need,
    digest
)


def day(x):

    return pd.Timestamp(x).date().isoformat()


def utc(x):

    t=pd.Timestamp(x)

    need(
        not pd.isna(t)
        and t.tzinfo is not None,
        'Timezone required'
    )

    return t.tz_convert('UTC')


def positive(x):

    return np.isfinite(float(x)) and float(x)>0


def synthetic(t):

    return (
        isinstance(t,str)
        and t.startswith('TEST')
        and t[4:].isdigit()
    )


def open_operational_writer(*args,**kwargs):

    raise RuntimeError(
        'LOCKED: actual adoption, funding and '
        'production release are unauthorized'
    )


def review_signal(
    prices,
    members,
    signal_date,
    membership_effective,
    member_available,
    price_available,
    created,
    previous=(),
    mode='REAL_REVIEW_ONLY'
):

    # Availability values are evidence inputs.
    # They are not self-authenticating certificates.

    s=day(signal_date)

    cal=exchange_calendar()

    e=day(
        next_execution_session(s)
    )

    need(
        mode in (
            'REAL_REVIEW_ONLY',
            'SYNTHETIC_REHEARSAL'
        ),
        'Unknown review mode'
    )

    need(
        s==day(
            monthly_signal_session(
                int(s[:4]),
                int(s[5:7])
            )
        ),
        'Not month end'
    )

    need(
        day(membership_effective)<=s
        and utc(member_available)<=utc(created),
        'Membership not available'
    )

    need(
        cal.session_close(s)
        <=utc(price_available)
        <=utc(created)
        <cal.session_open(e),
        'Invalid cutoff/availability timing'
    )

    if mode=='REAL_REVIEW_ONLY':

        need(
            utc(created)<=pd.Timestamp.now(tz='UTC'),
            'Future real evidence'
        )

    else:

        need(
            all(
                synthetic(t)
                for t in members
            ),
            'Real ticker in rehearsal'
        )

    need(
        len(members)==len(set(members))
        and 'SPY' not in members,
        'Invalid membership'
    )

    need(
        set(prices)==set(members)|{'SPY'},
        'Member price inventory incomplete'
    )

    clean={}

    for ticker,frame in prices.items():

        f=frame[[
            'Date',
            'Adjusted_Close'
        ]].copy()

        f.Date=pd.to_datetime(
            f.Date,
            errors='raise'
        )

        f.Adjusted_Close=pd.to_numeric(
            f.Adjusted_Close,
            errors='raise'
        )

        need(
            not f.Date.isna().any()
            and not f.Date.duplicated().any()
            and f.Date.max()<=pd.Timestamp(s),
            'Future or duplicate prices'
        )

        need(
            np.isfinite(f.Adjusted_Close).all()
            and (f.Adjusted_Close>0).all(),
            'Invalid prices'
        )

        clean[ticker]=f.sort_values('Date')

    need(
        clean['SPY'].Date.max()==pd.Timestamp(s),
        'Missing benchmark cutoff'
    )

    aligned=build_aligned_price_panel(
        clean
    )

    eligibility,rank=rank_h100_universe(
        aligned,
        members,
        pd.Timestamp(s)
    )

    selection=select_h100_portfolio(
        rank,
        members,
        previous_holdings=previous
    )

    chosen=pd.DataFrame(
        selection['Portfolio']
    )

    need(
        len(chosen)==10
        and chosen.Ticker.is_unique
        and np.allclose(
            chosen.Target_Weight,
            .1,
            rtol=0,
            atol=1e-12
        ),
        'Frozen target mismatch'
    )

    return {
        'Mode':mode,
        'Signal_Date':s,
        'Execution_Date':e,
        'Targets':chosen.Ticker.tolist(),
        'Membership':list(members),
        'Portfolio':native(chosen.to_dict('records')),
        'Evidence_Digest':digest(
            s,
            list(members),
            {
                t:native(f.to_dict('records'))
                for t,f in clean.items()
            },
            membership_effective,
            member_available,
            price_available,
            created
        ),
        'Operationally_Adopted':False,
        'Forward_Testing_Activated':False
    }


def preview_initial(
    signal,
    benchmark_price,
    benchmark_price_date
):

    need(
        signal['Operationally_Adopted'] is False
        and signal['Forward_Testing_Activated'] is False,
        'Active state forbidden'
    )

    need(
        positive(benchmark_price),
        'Invalid inception benchmark'
    )

    need(
        day(benchmark_price_date)==signal['Signal_Date'],
        'Benchmark inception convention requires review'
    )

    return {
        'Mode':signal['Mode'],
        'Actual_Funded_Capital_USD':0,
        'Forward_Testing_Activated':False,
        'Operational_Universe_Adopted':False,
        'Signal':clone(signal),
        'Practical':practical.initialize_practical_account(
            100000,
            signal['Signal_Date']
        ),
        'Theoretical':theoretical.initialize_account(
            100000,
            signal['Signal_Date'],
            float(benchmark_price)
        ),
        'Last_Valuation':None,
        'Review_Events':[]
    }


def preview_next_signal(
    state,
    prices,
    members,
    signal_date,
    membership_effective,
    member_available,
    price_available,
    created
):

    need(
        state['Actual_Funded_Capital_USD']==0
        and state['Forward_Testing_Activated'] is False
        and state['Operational_Universe_Adopted'] is False,
        'Active portfolio forbidden'
    )

    need(
        not state['Signal']['Targets']
        and state['Last_Valuation']==day(signal_date),
        'Prior execution or month-end valuation unresolved'
    )

    updated=clone(state)

    updated['Signal']=review_signal(
        prices,
        members,
        signal_date,
        membership_effective,
        member_available,
        price_available,
        created,
        previous=list(
            state['Practical']['Positions']
        ),
        mode=state['Mode']
    )

    return updated


def transition(state,event):

    # This candidate returns isolated review states only.
    # It cannot persist or fund an actual portfolio.

    need(
        state['Actual_Funded_Capital_USD']==0
        and state['Forward_Testing_Activated'] is False
        and state['Operational_Universe_Adopted'] is False,
        'Active portfolio forbidden'
    )

    need(
        state['Mode'] in (
            'REAL_REVIEW_ONLY',
            'SYNTHETIC_REHEARSAL'
        ),
        'Invalid review state'
    )

    s=clone(state)

    p=s['Practical']
    t=s['Theoretical']

    k=event['Type']
    date=day(event['Date'])
    eid=event['Id']
    d=event['Data']

    cal=exchange_calendar()

    need(
        eid not in [
            x['Id']
            for x in s['Review_Events']
        ],
        'Duplicate event'
    )

    if s['Review_Events']:

        need(
            date>=s['Review_Events'][-1]['Date'],
            'Out-of-order event'
        )

    if k in (
        'REBALANCE',
        'DIVIDEND_EX',
        'DIVIDEND_PAY',
        'SPLIT'
    ):

        need(
            s['Last_Valuation'] is None
            or date>s['Last_Valuation'],
            'Same-day valuation already finalized'
        )

    if k in ('REBALANCE','VALUATION'):

        need(
            cal.is_session(date)
            and day(d['Price_Date'])==date,
            'Missing scheduled-session price'
        )

        need(
            cal.session_close(date)
            <=utc(d['Available_At'])
            <=utc(d['Recorded_At']),
            'Unfinalized closing price'
        )

        if s['Mode']=='REAL_REVIEW_ONLY':

            need(
                utc(d['Recorded_At'])
                <=pd.Timestamp.now(tz='UTC'),
                'Future real price evidence'
            )

        raw=d['Raw']
        adj=d['Adjusted']

        need(
            all(
                positive(v)
                for v in list(raw.values())+list(adj.values())
            ),
            'Invalid execution or valuation mark'
        )

        allowed=(
            set(s['Signal']['Membership'])
            |set(p['Positions'])
            |set(t['Positions'])
        )

        need(
            set(raw).issubset(allowed)
            and set(adj).issubset(allowed),
            'Unreviewed price symbol'
        )

        if k=='REBALANCE':

            sig=s['Signal']

            need(
                date==sig['Execution_Date']
                and sig['Targets'],
                'No scheduled reviewed signal'
            )

            targets=sig['Targets']

            need(
                set(targets).union(p['Positions']).issubset(raw)
                and set(targets).union(t['Positions']).issubset(adj),
                'Missing execution mark'
            )

            p,_=practical.simulate_whole_share_rebalance(
                p,
                targets,
                raw,
                sig['Signal_Date'],
                date,
                eid,
                charge_initial_entry=True
            )

            t,_=theoretical.simulate_rebalance(
                t,
                {
                    x:.1
                    for x in targets
                },
                adj,
                sig['Signal_Date'],
                date,
                date,
                cost_rate=.0025,
                charge_initial_entry=True
            )

            s['Signal']['Targets']=[]

            report=practical.portfolio_valuation(
                p,
                raw
            )

        else:

            need(
                not s['Signal']['Targets']
                or date<s['Signal']['Execution_Date'],
                'Unresolved scheduled execution'
            )

            if s['Last_Valuation'] is not None:

                need(
                    day(
                        cal.next_session(
                            pd.Timestamp(
                                s['Last_Valuation']
                            )
                        )
                    )==date,
                    'Missing daily valuation session'
                )

            need(
                day(d['Benchmark_Price_Date'])==date
                and positive(d['Benchmark_Price']),
                'Benchmark mark unavailable'
            )

            report=practical.portfolio_valuation(
                p,
                raw
            )

            p,_=practical.record_practical_valuation(
                p,
                date,
                raw
            )

            t,_=theoretical.record_daily_valuation(
                t,
                date,
                adj,
                float(d['Benchmark_Price'])
            )

            s['Last_Valuation']=date

        need(
            report['Accounting_Reconciled'] is True,
            'Accounting failure'
        )

        s['Last_Report']=native(report)

    elif k=='DIVIDEND_EX':

        need(
            d.get('Confirmed') is True
            and d.get('Evidence_SHA256'),
            'Missing action evidence'
        )

        p=practical.recognize_cash_dividend(
            p,
            d['Ticker'],
            d['Per_Share'],
            date,
            d['Payment_Date'],
            eid,
            entitlement_confirmed=True
        )

    elif k=='DIVIDEND_PAY':

        need(
            d.get('Confirmed') is True
            and d.get('Evidence_SHA256'),
            'Missing payment evidence'
        )

        p=practical.receive_cash_dividend(
            p,
            d['Entitlement_Id'],
            date,
            eid
        )

    elif k=='SPLIT':

        need(
            d.get('Confirmed') is True
            and d.get('Evidence_SHA256'),
            'Missing split evidence'
        )

        p=practical.apply_stock_split(
            p,
            d['Ticker'],
            d['Numerator'],
            d['Denominator'],
            date,
            eid,
            corporate_action_confirmed=True
        )

    else:

        raise ValueError(
            'Unsupported review event; operational writer locked'
        )

    practical.validate_state(p)

    s['Practical']=p

    s['Theoretical']=t

    s['Review_Events'].append({
        'Id':eid,
        'Type':k,
        'Date':date,
        'Payload_SHA256':digest(event)
    })

    return native(s)
