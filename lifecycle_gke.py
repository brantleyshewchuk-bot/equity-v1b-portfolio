
import json, hashlib, sqlite3, math
from pathlib import Path
import pandas as pd
import numpy as np

from h100_engine_v1 import (
    build_aligned_price_panel,
    rank_h100_universe,
    select_h100_portfolio
)

from practical_portfolio_v1 import (
    initialize_practical_account,
    simulate_whole_share_rebalance,
    portfolio_valuation,
    record_practical_valuation,
    recognize_cash_dividend,
    receive_cash_dividend,
    apply_stock_split
)

from paper_portfolio_v1 import (
    initialize_account,
    simulate_rebalance,
    record_daily_valuation
)

from operational_workflow_v1 import (
    monthly_signal_session,
    next_execution_session
)

MODE = 'DEVELOPMENT_SIMULATION'


def check(ok, message):
    if not ok:
        raise ValueError(message)


def encode(x):
    return json.dumps(
        x,
        sort_keys=True,
        allow_nan=False,
        default=lambda v: (
            v.isoformat()
            if hasattr(v, 'isoformat')
            else v.item()
        )
    )


def digest(x):
    return hashlib.sha256(
        encode(x).encode()
    ).hexdigest()


def session(x):
    return pd.Timestamp(x).normalize()


# ================================================================
# INCREMENTAL DATA SAFEGUARDS
# ================================================================

def stage_increment(
    existing,
    incoming,
    expected_sessions,
    identity_confirmed=False
):
    check(
        identity_confirmed,
        'Provider identity not confirmed'
    )

    cols = ['Date', 'Close', 'Adjusted_Close']

    def validated(df):
        check(
            set(cols).issubset(df.columns),
            'Missing raw/adjusted price fields'
        )

        d = df[cols].copy()
        d.Date = pd.to_datetime(d.Date).dt.normalize()

        check(
            not d.Date.isna().any()
            and not d.Date.duplicated().any(),
            'Invalid/duplicate date'
        )

        for c in cols[1:]:
            d[c] = pd.to_numeric(
                d[c],
                errors='raise'
            )

        check(
            np.isfinite(
                d[cols[1:]].to_numpy()
            ).all()
            and (d[cols[1:]] > 0).all().all(),
            'Invalid price'
        )

        return d.set_index('Date').sort_index()

    old = validated(existing)
    new = validated(incoming)

    check(
        len(old) > 0 and len(new) > 0,
        'Empty history'
    )

    common = old.index.intersection(new.index)

    check(
        len(common) > 0,
        'No overlap for validation'
    )

    check(
        np.array_equal(
            old.loc[common].values,
            new.loc[common].values
        ),
        'Provider revision: quarantine entire candidate; no adoption'
    )

    expected = pd.DatetimeIndex(
        expected_sessions
    ).normalize()

    appended = new.loc[
        new.index > old.index.max()
    ]

    check(
        appended.index.equals(expected),
        'Missing, extra or out-of-order incremental session'
    )

    check(
        new.index.difference(
            old.index.union(expected)
        ).empty,
        'Unexpected historical backfill'
    )

    return pd.concat(
        [old, appended]
    ).reset_index()


# ================================================================
# INFORMATIONAL MOMENTUM DIAGNOSTICS
# ================================================================

def momentum_diagnostics(prices, cutoff):
    p = (
        pd.Series(prices)
        .sort_index()
        .loc[:pd.Timestamp(cutoff)]
        .dropna()
        .astype(float)
    )

    check(
        p.index.is_unique
        and len(p) >= 201
        and (p > 0).all()
        and np.isfinite(p).all(),
        'Insufficient diagnostic history'
    )

    ret = p.pct_change().dropna()
    w = ret.tail(126)
    peak = w.idxmax()

    out = {
        f'Return_{n}': float(
            p.iloc[-1] / p.iloc[-n - 1] - 1
        )
        for n in (5, 21, 63, 126)
    }

    out.update(
        Largest_Daily_Gain=float(w.max()),

        Largest_Gain_Date=str(peak.date()),

        Return_Excluding_Largest_Gain=float(
            (1 + w.drop(peak)).prod() - 1
        ),

        Post_Surge_Return=float(
            p.iloc[-1] / p.loc[peak] - 1
        ),

        Drawdown_126=float(
            (
                p.tail(127)
                / p.tail(127).cummax()
                - 1
            ).min()
        ),

        MA20_Distance=float(
            p.iloc[-1] / p.tail(20).mean() - 1
        ),

        MA200_Distance=float(
            p.iloc[-1] / p.tail(200).mean() - 1
        ),

        Annualized_Volatility=float(
            w.std(ddof=1) * np.sqrt(252)
        ),

        Positive_Session_Fraction=float(
            (w > 0).mean()
        ),

        Informational_Only=True
    )

    return out


# ================================================================
# DURABLE DEVELOPMENT STATE JOURNAL
# ================================================================

class DevelopmentJournal:

    def __init__(self, path):
        self.path = Path(path)

        check(
            not str(self.path.resolve()).startswith(
                '/content/drive/'
            ),
            'SQLite must not run directly on mounted Drive'
        )

        with sqlite3.connect(self.path) as c:
            c.execute(
                'CREATE TABLE IF NOT EXISTS revisions ('
                'rev INTEGER PRIMARY KEY, '
                'event TEXT UNIQUE, '
                'prev TEXT, '
                'hash TEXT, '
                'payload TEXT)'
            )

    def recover(self):

        with sqlite3.connect(self.path) as c:
            rows = c.execute(
                'SELECT rev,event,prev,hash,payload '
                'FROM revisions ORDER BY rev'
            ).fetchall()

        prev = 'GENESIS'
        state = None

        for i, (rev, event, parent, h, payload) in enumerate(
            rows, 1
        ):
            state = json.loads(payload)

            check(
                rev == i
                and parent == prev
                and h == digest([
                    rev,
                    event,
                    parent,
                    state
                ]),
                'Journal corruption'
            )

            prev = h

        return len(rows), state, prev

    def commit(
        self,
        expected_revision,
        event,
        state
    ):
        check(
            state.get('Mode') == MODE
            and state.get('Activation_Authorized') is False,
            'Inactive development state required'
        )

        payload = encode(state)

        with sqlite3.connect(
            self.path,
            isolation_level=None
        ) as c:

            c.execute('BEGIN IMMEDIATE')

            try:
                last = c.execute(
                    'SELECT rev,hash FROM revisions '
                    'ORDER BY rev DESC LIMIT 1'
                ).fetchone() or (0, 'GENESIS')

                check(
                    last[0] == expected_revision,
                    'Stale revision'
                )

                rev = last[0] + 1

                c.execute(
                    'INSERT INTO revisions VALUES (?,?,?,?,?)',
                    (
                        rev,
                        event,
                        last[1],
                        digest([
                            rev,
                            event,
                            last[1],
                            state
                        ]),
                        payload
                    )
                )

                c.execute('COMMIT')

            except Exception:
                c.execute('ROLLBACK')
                raise

        return rev

    def export(self, path):

        path = Path(path)

        with path.open('xb') as f:
            f.write(self.path.read_bytes())

        check(
            path.read_bytes() == self.path.read_bytes(),
            'Backup verification failed'
        )


# ================================================================
# WHOLE-SHARE AND VALUATION CHECKS
# ================================================================

def whole_share_checks(report, state):

    from decimal import Decimal

    def money(value):

        result = Decimal(str(value))

        check(
            result.is_finite(),
            "Non-finite accounting value"
        )

        return result

    positions = pd.DataFrame(report["Positions"])

    tolerance = Decimal("0.01")

    if len(positions):

        shares = [
            money(value)
            for value in positions["Shares"]
        ]

        check(
            all(
                value >= 0
                and value == value.to_integral_value()
                for value in shares
            ),
            "Fractional or negative execution share count"
        )

        position_values = [
            money(value)
            for value in positions["Market_Value"]
        ]

        total_position_value = sum(
            position_values,
            Decimal("0")
        )

        reported_equity_value = money(
            report["Equity_Value"]
        )

        check(
            abs(
                total_position_value
                - reported_equity_value
            ) < tolerance,
            (
                "Position valuation mismatch: "
                f"Calculated={total_position_value}, "
                f"Reported={reported_equity_value}"
            )
        )

    cash = money(report["Cash"])

    equity_value = money(report["Equity_Value"])

    receivables = money(
        report["Dividend_Receivables"]
    )

    reported_nav = money(report["NAV"])

    check(
        cash >= Decimal("-0.00000001"),
        "Negative residual cash"
    )

    calculated_nav = (
        cash
        + equity_value
        + receivables
    )

    check(
        abs(
            reported_nav - calculated_nav
        ) < tolerance,
        (
            "NAV reconciliation failed: "
            f"Calculated={calculated_nav}, "
            f"Reported={reported_nav}"
        )
    )


# ================================================================
# SYNTHETIC PORTFOLIO LIFECYCLE REPLAY
# ================================================================

def replay_fixture(journal_path):

    import exchange_calendars as xc

    from portfolio_utilities import risk_statistics

    from integrated_reporting_v1 import (
        parallel_performance_report
    )

    cal = xc.get_calendar('XNYS')

    dates = pd.DatetimeIndex(
        cal.sessions_in_range(
            '2024-01-02',
            '2025-06-13'
        )
    ).tz_localize(None)

    tickers = [
        f'TEST{i:02d}'
        for i in range(12)
    ]

    histories = {}

    for i, t in enumerate(['SPY'] + tickers):

        histories[t] = pd.DataFrame({
            'Date': dates,
            'Adjusted_Close': (
                100 * np.exp(
                    np.arange(len(dates))
                    * (0.0003 + i * 0.0001)
                )
            )
        })

    panel = build_aligned_price_panel(histories)

    def choose(signal, previous):

        e, r = rank_h100_universe(
            panel.loc[:signal],
            tickers,
            signal
        )

        result = select_h100_portfolio(
            r,
            tickers,
            previous_holdings=previous
        )

        portfolio = pd.DataFrame(
            result['Portfolio']
        )

        check(
            len(portfolio) == 10
            and np.allclose(
                portfolio.Target_Weight,
                0.1
            ),
            'Frozen target mismatch'
        )

        return portfolio.Ticker.tolist()

    sig1 = session(
        monthly_signal_session(2025, 2)
    )

    exe1 = session(
        next_execution_session(sig1)
    )

    sig2 = session(
        monthly_signal_session(2025, 3)
    )

    exe2 = session(
        next_execution_session(sig2)
    )

    check(
        exe1 > sig1 and exe2 > sig2,
        'Invalid calendar sequencing'
    )

    chosen = choose(sig1, [])

    p = initialize_practical_account(
        100000,
        str(sig1.date())
    )

    t = initialize_account(
        100000,
        str(sig1.date()),
        float(
            histories['SPY']
            .set_index('Date')
            .loc[sig1, 'Adjusted_Close']
        )
    )

    journal = DevelopmentJournal(journal_path)
    rev = 0

    rows = []
    theoretical = []
    bench = []

    split_ticker = chosen[0]
    div_ticker = chosen[1]

    sessions = dates[
        (dates >= exe1)
        & (dates <= session('2025-06-13'))
    ]

    exday = sessions[2]
    payday = sessions[5]
    splitday = sessions[8]

    for day in sessions:

        daystr = str(day.date())

        adj = {
            s: float(
                histories[s]
                .set_index('Date')
                .loc[day, 'Adjusted_Close']
            )
            for s in tickers
        }

        raw = dict(adj)

        if day >= splitday:
            raw[split_ticker] /= 2

        # Synthetic practical prices only.
        # Original adjusted-price histories remain unchanged.

        from decimal import Decimal, ROUND_HALF_UP

        raw = {
            ticker: Decimal(str(price)).quantize(
                Decimal("0.01"),
                rounding=ROUND_HALF_UP
            )
            for ticker, price in raw.items()
        }

        check(
            all(
                value.is_finite()
                and value > 0
                and value == value.quantize(Decimal("0.01"))
                for value in raw.values()
            ),
            "Invalid cent-denominated synthetic price"
        )

        if day == exday:

            from decimal import Decimal
            from decimal import ROUND_HALF_UP

            entitlement_id = "fixture-div-ex"

            pre_recognition_cash = Decimal(
                str(p["Cash"])
            )

            pre_recognition_nav = Decimal(
                str(portfolio_valuation(p, raw)["NAV"])
            )

            eligible_shares = p["Positions"][div_ticker]["Shares"]

            expected_amount = (
                Decimal(str(eligible_shares))
                * Decimal("0.25")
            ).quantize(
                Decimal("0.01"),
                rounding=ROUND_HALF_UP
            )

            p = recognize_cash_dividend(
                p,
                div_ticker,
                0.25,
                daystr,
                str(payday.date()),
                entitlement_id,
                entitlement_confirmed=True
            )

            check(
                entitlement_id in p["Dividend_Receivables"],
                "Dividend entitlement missing from receivables ledger"
            )

            entitlement = p["Dividend_Receivables"][entitlement_id]

            check(
                entitlement["Ticker"] == div_ticker,
                "Dividend entitlement ticker mismatch"
            )

            check(
                entitlement["Eligible_Shares"] == eligible_shares,
                "Dividend entitlement share quantity mismatch"
            )

            check(
                entitlement["Payment_Date"] == str(payday.date()),
                "Dividend payment date mismatch"
            )

            check(
                Decimal(str(entitlement["Amount"])) == expected_amount,
                "Dividend amount reconciliation failed"
            )

            check(
                Decimal(str(p["Cash"])) == pre_recognition_cash,
                "Dividend recognition incorrectly changed cash"
            )

            recognition_nav = Decimal(
                str(portfolio_valuation(p, raw)["NAV"])
            )

            check(
                recognition_nav == pre_recognition_nav + expected_amount,
                "Dividend receivable NAV reconciliation failed"
            )

            print(
                "PASS — Dividend recognition:",
                div_ticker,
                "| Eligible shares:",
                eligible_shares,
                "| Receivable:",
                expected_amount
            )

        if day == payday:

            from decimal import Decimal

            entitlement_id = "fixture-div-ex"

            check(
                entitlement_id in p["Dividend_Receivables"],
                "Original dividend entitlement unavailable"
            )

            item = p["Dividend_Receivables"][entitlement_id]

            check(
                item["Ticker"] == div_ticker,
                "Payment entitlement ticker mismatch"
            )

            check(
                item["Payment_Date"] == daystr,
                "Payment date mismatch"
            )

            amount = Decimal(str(item["Amount"]))

            cash_before = Decimal(str(p["Cash"]))

            nav_before = Decimal(
                str(portfolio_valuation(p, raw)["NAV"])
            )

            recognized_before = Decimal(
                str(p["Dividend_Income_Recognized"])
            )

            received_before = Decimal(
                str(p["Dividends_Received"])
            )

            p = receive_cash_dividend(
                p,
                entitlement_id,
                daystr,
                "fixture-div-pay"
            )

            check(
                entitlement_id not in p["Dividend_Receivables"],
                "Paid dividend receivable was not cleared"
            )

            check(
                Decimal(str(p["Cash"])) == cash_before + amount,
                "Dividend payment cash reconciliation failed"
            )

            check(
                Decimal(str(p["Dividends_Received"]))
                == received_before + amount,
                "Dividend receipt total reconciliation failed"
            )

            check(
                Decimal(str(p["Dividend_Income_Recognized"]))
                == recognized_before,
                "Dividend income was recognized twice"
            )

            nav_after = Decimal(
                str(portfolio_valuation(p, raw)["NAV"])
            )

            check(
                nav_after == nav_before,
                "Dividend payment created an artificial NAV change"
            )

            print(
                "PASS — Dividend payment:",
                div_ticker,
                "| Cash received:",
                amount,
                "| NAV preserved:"
                ,
                nav_after
            )

        if day == splitday:

            from decimal import Decimal

            shares_before = p["Positions"][split_ticker]["Shares"]

            basis_before = Decimal(
                str(p["Positions"][split_ticker]["Cost_Basis"])
            )

            pre_split_prices = dict(raw)

            pre_split_prices[split_ticker] = (
                raw[split_ticker] * 2
            )

            nav_before = Decimal(
                str(
                    portfolio_valuation(
                        p,
                        pre_split_prices
                    )["NAV"]
                )
            )

            p = apply_stock_split(
                p,
                split_ticker,
                2,
                1,
                daystr,
                "fixture-split",
                corporate_action_confirmed=True
            )

            shares_after = p["Positions"][split_ticker]["Shares"]

            basis_after = Decimal(
                str(p["Positions"][split_ticker]["Cost_Basis"])
            )

            nav_after = Decimal(
                str(portfolio_valuation(p, raw)["NAV"])
            )

            check(
                shares_after == shares_before * 2,
                "Stock split quantity reconciliation failed"
            )

            check(
                basis_after == basis_before,
                "Stock split changed aggregate cost basis"
            )

            check(
                nav_after == nav_before,
                "Stock split created an artificial NAV change"
            )

            print(
                "PASS — Stock split:",
                split_ticker,
                "| Shares before:",
                shares_before,
                "| Shares after:",
                shares_after,
                "| Aggregate cost basis:",
                basis_after
            )

        if day in (exe1, exe2):

            signal = sig1 if day == exe1 else sig2

            if day == exe2:
                chosen = choose(signal, chosen)

            weights = {
                s: 0.1
                for s in chosen
            }

            p, decision = simulate_whole_share_rebalance(
                p,
                chosen,
                raw,
                str(signal.date()),
                daystr,
                'fixture-trade-' + daystr,
                charge_initial_entry=True
            )

            t, td = simulate_rebalance(
                t,
                weights,
                adj,
                str(signal.date()),
                daystr,
                daystr,
                cost_rate=0.0025,
                charge_initial_entry=True
            )

        report = portfolio_valuation(p, raw)

        whole_share_checks(report, p)

        spy = float(
            histories['SPY']
            .set_index('Date')
            .loc[day, 'Adjusted_Close']
        )

        p, pr = record_practical_valuation(
            p,
            daystr,
            raw
        )

        t, tr = record_daily_valuation(
            t,
            daystr,
            adj,
            spy
        )

        rows.append({
            'Date': daystr,
            'NAV': float(report['NAV'])
        })

        theoretical.append({
            'Date': daystr,
            'NAV': float(tr['NAV'])
        })

        bench.append({
            'Date': daystr,
            'NAV': (
                100000 * spy
                / float(
                    histories['SPY']
                    .set_index('Date')
                    .loc[sig1, 'Adjusted_Close']
                )
            )
        })

        state = {
            'Mode': MODE,
            'Activation_Authorized': False,
            'Practical': p,
            'Theoretical': t,
            'Date': daystr
        }

        rev = journal.commit(
            rev,
            'fixture-' + daystr,
            state
        )

    n, recovered, _ = DevelopmentJournal(
        journal_path
    ).recover()

    check(
        n == len(sessions)
        and digest(recovered) == digest(state),
        'Recovery mismatch'
    )

    practical = pd.DataFrame(rows)
    theory = pd.DataFrame(theoretical)
    benchmark = pd.DataFrame(bench)

    for d in (practical, theory, benchmark):
        d.Date = pd.to_datetime(d.Date)

    report = parallel_performance_report(
        practical,
        theory,
        benchmark,
        100000
    )

    risk = practical.copy()

    risk['Daily_Return'] = risk.NAV.pct_change()

    risk['Benchmark_Daily_Return'] = (
        benchmark.NAV.pct_change()
    )

    risk["Drawdown"] = (
        risk["NAV"].to_numpy(dtype=float)
        / np.maximum.accumulate(
            np.r_[
                100000.0,
                risk["NAV"].to_numpy(dtype=float)
            ]
        )[1:]
        - 1.0
    )

    stats = risk_statistics(
        risk,
        minimum_observations=63
    )

    check(
        stats["Observations"] >= 63,
        "Insufficient synchronized risk observations"
    )

    for metric in (
        "Annualized_Volatility",
        "Tracking_Error",
        "Maximum_Drawdown"
    ):

        check(
            stats[metric] is not None
            and np.isfinite(float(stats[metric])),
            f"Risk metric unavailable or invalid: {metric}"
        )

    check(
        stats["Sharpe_Ratio"] is None
        and stats["Sortino_Ratio"] is None,
        "Undocumented risk-free rate was applied"
    )

    print(
        "PASS — Risk analytics observations:",
        stats["Observations"]
    )

    print("PASS — Required synthetic risk metrics calculated.")
    print("PASS — No undocumented risk-free rate assumed.")

    return practical, theory, benchmark, report, stats
