import pandas as pd
import numpy as np

from decimal import Decimal


def decimal_value(value):

    result = Decimal(str(value))

    if not result.is_finite():

        raise ValueError("Nonfinite monetary value.")

    return result


def master_budget_table(configuration):

    capital = decimal_value(
        configuration["Master_Initial_Capital"]
    )

    if capital <= 0:

        raise ValueError("Invalid master capital.")

    rows = []

    total = Decimal("0")

    for name, item in configuration[
        "Asset_Class_Budgets"
    ].items():

        budget = decimal_value(
            item["Initial_Budget"]
        )

        weight = decimal_value(
            item["Target_Weight"]
        )

        if budget < 0 or weight < 0:

            raise ValueError("Negative allocation.")

        if budget != capital * weight:

            raise ValueError(
                f"Budget mismatch: {name}"
            )

        total += budget

        rows.append({

            "Asset_Class": name,

            "Assigned_Budget": float(budget),

            "Target_Weight_Pct": float(weight * 100),

            "Status": item["Status"]
        })

    if total != capital:

        raise ValueError(
            "Master capital reconciliation failed."
        )

    return pd.DataFrame(rows)


def position_report(
    positions,
    sleeve_nav,
    master_nav
):

    sleeve_nav = decimal_value(sleeve_nav)

    master_nav = decimal_value(master_nav)

    if sleeve_nav <= 0 or master_nav <= 0:

        raise ValueError("Invalid NAV denominator.")

    if sleeve_nav > master_nav:

        raise ValueError(
            "Sleeve NAV exceeds master NAV."
        )

    rows = []

    seen = set()

    for position in positions:

        ticker = position["Ticker"]

        if ticker in seen:

            raise ValueError("Duplicate position.")

        seen.add(ticker)

        shares = decimal_value(
            position["Shares"]
        )

        if shares <= 0 or shares != shares.to_integral_value():

            raise ValueError(
                "Invalid whole-share quantity."
            )

        market_value = decimal_value(
            position["Market_Value"]
        )

        if market_value <= 0:

            raise ValueError("Invalid market value.")

        target = decimal_value(
            position.get("Target_Weight", "0.10")
        )

        actual_sleeve = market_value / sleeve_nav

        actual_master = market_value / master_nav

        rows.append({

            **position,

            "Shares": int(shares),

            "Market_Value": float(market_value),

            "Target_Sleeve_Weight_Pct": float(
                target * 100
            ),

            "Actual_Sleeve_Weight_Pct": float(
                actual_sleeve * 100
            ),

            "Target_Master_Weight_Pct": float(
                target * sleeve_nav / master_nav * 100
            ),

            "Actual_Master_Weight_Pct": float(
                actual_master * 100
            ),

            "Sleeve_Weight_Deviation_Pp": float(
                (actual_sleeve - target) * 100
            )
        })

    if sum(

        decimal_value(row["Market_Value"])

        for row in rows

    ) > sleeve_nav:

        raise ValueError(
            "Position market value exceeds sleeve NAV."
        )

    return pd.DataFrame(rows)


def reconcile_master_nav(
    sleeve_navs,
    unassigned_cash="0"
):

    cash = decimal_value(unassigned_cash)

    if cash < 0:

        raise ValueError("Negative master cash.")

    total = cash

    for name, value in sleeve_navs.items():

        nav = decimal_value(value)

        if nav < 0:

            raise ValueError(
                f"Negative sleeve NAV: {name}"
            )

        total += nav

    return {

        "Master_NAV": str(total),

        "Unassigned_Master_Cash": str(cash),

        "Sleeve_NAVs": {

            name: str(decimal_value(value))

            for name, value in sleeve_navs.items()
        }
    }


def parallel_performance_report(
    practical,
    theoretical,
    benchmark,
    initial_capital
):

    initial = decimal_value(initial_capital)

    if initial <= 0:

        raise ValueError("Invalid initial capital.")

    frames = []

    for label, frame in [

        ("Practical_NAV", practical),

        ("Theoretical_NAV", theoretical),

        ("Benchmark_NAV", benchmark)
    ]:

        if not {"Date", "NAV"}.issubset(frame.columns):

            raise ValueError(
                f"Missing performance fields: {label}"
            )

        data = frame[["Date", "NAV"]].copy()

        data["Date"] = pd.to_datetime(
            data["Date"]
        ).dt.normalize()

        if data["Date"].duplicated().any():

            raise ValueError(
                f"Duplicate performance date: {label}"
            )

        data["NAV"] = pd.to_numeric(
            data["NAV"],
            errors="raise"
        )

        if (

            not np.isfinite(data["NAV"]).all()

            or (data["NAV"] <= 0).any()
        ):

            raise ValueError(
                f"Invalid NAV series: {label}"
            )

        data = data.sort_values("Date")

        data = data.rename(
            columns={"NAV": label}
        )

        frames.append(data)

    date_sets = [

        set(frame["Date"])

        for frame in frames
    ]

    if not (

        date_sets[0] == date_sets[1] == date_sets[2]
    ):

        raise ValueError(
            "Parallel valuation dates do not match."
        )

    result = frames[0].merge(

        frames[1],

        on="Date",

        validate="one_to_one"
    ).merge(

        frames[2],

        on="Date",

        validate="one_to_one"
    )

    result = result.sort_values(
        "Date"
    ).reset_index(drop=True)

    for label in [

        "Practical",

        "Theoretical",

        "Benchmark"
    ]:

        result[f"{label}_Cumulative_Return"] = (

            result[f"{label}_NAV"] / float(initial) - 1
        )

    result["Practical_Excess_Return"] = (

        result["Practical_Cumulative_Return"]

        - result["Benchmark_Cumulative_Return"]
    )

    result["Theoretical_Excess_Return"] = (

        result["Theoretical_Cumulative_Return"]

        - result["Benchmark_Cumulative_Return"]
    )

    result["Practical_Implementation_Gap"] = (

        result["Practical_Cumulative_Return"]

        - result["Theoretical_Cumulative_Return"]
    )

    return result


def concentration_report(
    position_values,
    total_nav
):

    nav = decimal_value(total_nav)

    if nav <= 0:

        raise ValueError("Invalid portfolio NAV.")

    values = [

        decimal_value(value)

        for value in position_values
    ]

    if any(value < 0 for value in values):

        raise ValueError("Negative position value.")

    invested = sum(values, Decimal("0"))

    if invested > nav:

        raise ValueError(
            "Invested value exceeds NAV."
        )

    if invested == 0:

        return {

            "Holdings": 0,

            "Largest_Position_Master_Weight": 0.0,

            "Top_Three_Master_Weight": 0.0,

            "Equity_Exposure": 0.0,

            "Equity_HHI": None,

            "Effective_Equity_Holdings": None
        }

    master_weights = sorted(

        [value / nav for value in values],

        reverse=True
    )

    invested_weights = [

        value / invested

        for value in values
    ]

    hhi = sum(

        weight ** 2

        for weight in invested_weights
    )

    return {

        "Holdings": len(values),

        "Largest_Position_Master_Weight": float(
            master_weights[0]
        ),

        "Top_Three_Master_Weight": float(
            sum(master_weights[:3])
        ),

        "Equity_Exposure": float(
            invested / nav
        ),

        "Equity_HHI": float(hhi),

        "Effective_Equity_Holdings": float(
            Decimal("1") / hhi
        )
    }


def research_period_return(
    security_returns,
    replacement_fraction,
    cost_rate="0.0025"
):

    values = np.asarray(

        security_returns,

        dtype=float
    )

    if len(values) == 0:

        raise ValueError("Missing security returns.")

    if not np.isfinite(values).all():

        raise ValueError(
            "Incomplete research return coverage."
        )

    replacement = decimal_value(
        replacement_fraction
    )

    rate = decimal_value(cost_rate)

    if not Decimal("0") <= replacement <= Decimal("1"):

        raise ValueError("Invalid replacement fraction.")

    if rate < 0:

        raise ValueError("Invalid cost rate.")

    gross = float(values.mean())

    modeled_cost = float(replacement * rate)

    return {

        "Gross_Period_Return": gross,

        "Modeled_Cost_Return_Drag": modeled_cost,

        "Research_Net_Period_Return": (
            gross - modeled_cost
        ),

        "Method": "RESEARCH_PERIOD_RETURN_DEDUCTION"
    }
