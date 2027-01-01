import pandas as pd
import numpy as np

def initialize_account(
    initial_capital,
    initial_date,
    benchmark_price
):

    initial_capital = float(initial_capital)
    benchmark_price = float(benchmark_price)

    if (
        not np.isfinite(initial_capital)
        or initial_capital <= 0
    ):
        raise ValueError("Invalid starting capital.")

    if (
        not np.isfinite(benchmark_price)
        or benchmark_price <= 0
    ):
        raise ValueError("Invalid benchmark price.")

    date = pd.Timestamp(initial_date)

    return {
        "Schema_Version": 1,
        "Initial_Capital": initial_capital,
        "Initial_Date": str(date.date()),
        "Last_Event_Date": str(date.date()),
        "Last_Rebalance_Date": None,
        "Cash": initial_capital,
        "Positions": {},
        "Benchmark_Initial_Price": benchmark_price,
        "Total_Costs": 0.0,
        "Trade_Log": [],
        "Decision_Log": [],
        "Daily_Log": [],
        "Mode": "DEVELOPMENT_SIMULATION",
        "Forward_Testing_Activated": False
    }


def checked_price(prices, ticker):

    if ticker not in prices:
        raise ValueError(
            f"Missing valuation price: {ticker}"
        )

    value = float(prices[ticker])

    if not np.isfinite(value) or value <= 0:
        raise ValueError(
            f"Invalid valuation price: {ticker}"
        )

    return value


def account_value(state, prices):

    total = float(state["Cash"])

    for ticker, units in state["Positions"].items():

        if not np.isfinite(units) or units < 0:
            raise ValueError("Invalid position units.")

        total += (
            float(units)
            * checked_price(prices, ticker)
        )

    if not np.isfinite(total) or total <= 0:
        raise ValueError("Invalid account value.")

    return float(total)


def research_net_return(
    gross_return,
    replacement_fraction,
    cost_rate=0.0025
):

    if not 0 <= replacement_fraction <= 1:
        raise ValueError("Invalid replacement fraction.")

    return float(
        gross_return
        - cost_rate * replacement_fraction
    )


def simulate_rebalance(
    state,
    target_weights,
    prices,
    signal_date,
    execution_date,
    expected_execution_date,
    cost_rate=0.0025,
    charge_initial_entry=None
):

    import copy

    if charge_initial_entry is None:
        raise ValueError(
            "Initial-entry cost convention must be explicit."
        )

    if not isinstance(charge_initial_entry, bool):
        raise ValueError(
            "Initial-entry cost convention must be boolean."
        )

    if not np.isfinite(cost_rate) or not 0 <= cost_rate < 1:
        raise ValueError("Invalid cost rate.")

    if state["Mode"] != "DEVELOPMENT_SIMULATION":
        raise ValueError("Unauthorized execution mode.")

    signal_date = pd.Timestamp(signal_date)
    execution_date = pd.Timestamp(execution_date)

    expected_execution_date = pd.Timestamp(
        expected_execution_date
    )

    if execution_date <= signal_date:
        raise ValueError(
            "Execution must follow signal."
        )

    if execution_date != expected_execution_date:
        raise ValueError(
            "Execution does not match expected session."
        )

    if execution_date <= pd.Timestamp(
        state["Last_Event_Date"]
    ):
        raise ValueError(
            "Duplicate or out-of-order execution."
        )

    if len(target_weights) != 10:
        raise ValueError(
            "Target must contain ten securities."
        )

    weights = {
        ticker: float(weight)
        for ticker, weight in target_weights.items()
    }

    if not all(
        np.isfinite(w) and np.isclose(w, 0.10)
        for w in weights.values()
    ):
        raise ValueError(
            "Frozen equal weights violated."
        )

    if not np.isclose(sum(weights.values()), 1.0):
        raise ValueError(
            "Target weights must sum to one."
        )

    previous = set(state["Positions"])
    target = set(weights)

    retained = previous & target
    exits = previous - target
    entries = target - previous

    if previous:

        if len(previous) != 10:
            raise ValueError(
                "Unexpected partial previous portfolio."
            )

        replacement_fraction = (
            len(exits) / 10.0
        )

    else:

        replacement_fraction = (
            1.0 if charge_initial_entry else 0.0
        )

    nav_before = account_value(state, prices)

    cost = (
        nav_before
        * cost_rate
        * replacement_fraction
    )

    investable = nav_before - cost

    new_positions = {}

    for ticker, weight in weights.items():

        new_positions[ticker] = (
            investable * weight
            / checked_price(prices, ticker)
        )

    # Work on a copy. The input account is unchanged.
    updated = copy.deepcopy(state)

    trade_records = []

    for ticker in sorted(previous | target):

        old_units = float(
            state["Positions"].get(ticker, 0.0)
        )

        new_units = float(
            new_positions.get(ticker, 0.0)
        )

        delta = new_units - old_units

        price = checked_price(prices, ticker)

        if abs(delta) > 1e-10:

            trade_records.append({
                "Signal_Date": str(signal_date.date()),
                "Execution_Date": str(
                    execution_date.date()
                ),
                "Ticker": ticker,
                "Side": "BUY" if delta > 0 else "SELL",
                "Units": abs(delta),
                "Price": price,
                "Notional": abs(delta) * price,
                "Position_Change": (
                    "ENTRY" if ticker in entries
                    else "EXIT" if ticker in exits
                    else "WEIGHT_RESET"
                )
            })

    invested = sum(
        units * checked_price(prices, ticker)
        for ticker, units in new_positions.items()
    )

    cash = investable - invested

    if abs(cash) < 1e-8:
        cash = 0.0

    if cash < 0:
        raise ValueError("Negative post-trade cash.")

    updated["Positions"] = new_positions
    updated["Cash"] = float(cash)

    updated["Total_Costs"] += float(cost)

    updated["Last_Event_Date"] = str(
        execution_date.date()
    )

    updated["Last_Rebalance_Date"] = str(
        execution_date.date()
    )

    updated["Trade_Log"].extend(trade_records)

    decision = {
        "Signal_Date": str(signal_date.date()),
        "Execution_Date": str(
            execution_date.date()
        ),
        "Previous_Holdings": sorted(previous),
        "Target_Holdings": sorted(target),
        "Retained": sorted(retained),
        "Entries": sorted(entries),
        "Exits": sorted(exits),
        "Replacement_Fraction": float(
            replacement_fraction
        ),
        "Initial_Entry_Charged": (
            charge_initial_entry if not previous
            else None
        ),
        "Modeled_Cost": float(cost),
        "NAV_Before": nav_before,
        "NAV_After": account_value(
            updated,
            prices
        ),
        "Gross_Traded_Notional": float(
            sum(t["Notional"] for t in trade_records)
        ),
        "Executable_Live_Order": False
    }

    if not np.isclose(
        decision["NAV_After"],
        nav_before - cost
    ):
        raise ValueError(
            "Post-trade accounting reconciliation failed."
        )

    updated["Decision_Log"].append(decision)

    return updated, decision


def record_daily_valuation(
    state,
    date,
    prices,
    benchmark_price
):

    import copy

    date = pd.Timestamp(date)

    if date < pd.Timestamp(
        state["Last_Event_Date"]
    ):
        raise ValueError(
            "Out-of-order valuation."
        )

    if state["Daily_Log"]:

        last_date = pd.Timestamp(
            state["Daily_Log"][-1]["Date"]
        )

        if date <= last_date:
            raise ValueError(
                "Duplicate or out-of-order daily valuation."
            )

    benchmark_price = float(benchmark_price)

    if (
        not np.isfinite(benchmark_price)
        or benchmark_price <= 0
    ):
        raise ValueError(
            "Invalid benchmark price."
        )

    updated = copy.deepcopy(state)

    nav = account_value(updated, prices)

    initial = updated["Initial_Capital"]

    benchmark_value = (
        initial
        * benchmark_price
        / updated["Benchmark_Initial_Price"]
    )

    previous_nav = (
        updated["Daily_Log"][-1]["NAV"]
        if updated["Daily_Log"]
        else initial
    )

    previous_benchmark = (
        updated["Daily_Log"][-1]["Benchmark_NAV"]
        if updated["Daily_Log"]
        else initial
    )

    high_water = max(
        [initial, nav]
        + [
            row["NAV"]
            for row in updated["Daily_Log"]
        ]
    )

    benchmark_high_water = max(
        [initial, benchmark_value]
        + [
            row["Benchmark_NAV"]
            for row in updated["Daily_Log"]
        ]
    )

    record = {
        "Date": str(date.date()),
        "NAV": float(nav),
        "Cash": float(updated["Cash"]),
        "Equity_Value": float(
            nav - updated["Cash"]
        ),
        "Holdings": len(updated["Positions"]),
        "Daily_Return": float(
            nav / previous_nav - 1.0
        ),
        "Cumulative_Return": float(
            nav / initial - 1.0
        ),
        "Benchmark_NAV": float(benchmark_value),
        "Benchmark_Daily_Return": float(
            benchmark_value / previous_benchmark - 1.0
        ),
        "Benchmark_Cumulative_Return": float(
            benchmark_value / initial - 1.0
        ),
        "Excess_Cumulative_Return": float(
            (nav - benchmark_value) / initial
        ),
        "Drawdown": float(
            nav / high_water - 1.0
        ),
        "Benchmark_Drawdown": float(
            benchmark_value
            / benchmark_high_water - 1.0
        ),
        "Total_Modeled_Costs": float(
            updated["Total_Costs"]
        )
    }

    updated["Daily_Log"].append(record)

    updated["Last_Event_Date"] = str(
        date.date()
    )

    return updated, record


def performance_summary(state):

    daily = pd.DataFrame(state["Daily_Log"])

    if daily.empty:
        raise ValueError("No valuation records.")

    final = daily.iloc[-1]

    decisions = state["Decision_Log"]

    return {
        "Initial_Capital": float(
            state["Initial_Capital"]
        ),
        "Final_NAV": float(final["NAV"]),
        "Portfolio_Return": float(
            final["Cumulative_Return"]
        ),
        "Benchmark_Return": float(
            final["Benchmark_Cumulative_Return"]
        ),
        "Excess_Return": float(
            final["Excess_Cumulative_Return"]
        ),
        "Maximum_Drawdown": float(
            daily["Drawdown"].min()
        ),
        "Benchmark_Maximum_Drawdown": float(
            daily["Benchmark_Drawdown"].min()
        ),
        "Total_Modeled_Costs": float(
            state["Total_Costs"]
        ),
        "Rebalance_Events": len(decisions),
        "Replacement_Events": sum(
            bool(d["Previous_Holdings"])
            for d in decisions
        ),
        "Valuation_Records": len(daily),
        "Final_Holdings": len(
            state["Positions"]
        ),
        "Final_Cash": float(state["Cash"]),
        "Mode": state["Mode"],
        "Forward_Testing_Activated": False
    }
