from decimal import Decimal, ROUND_HALF_UP

from operational_workflow_v1 import (
    whole_share_budget_preview
)


def initial_equity_execution_preview(
    assigned_equity_budget,
    target_weights,
    execution_prices,
    master_nav,
    cost_rate="0.0025"
):

    budget = Decimal(str(assigned_equity_budget))

    master = Decimal(str(master_nav))

    rate = Decimal(str(cost_rate))

    if (

        not budget.is_finite()

        or not master.is_finite()

        or not rate.is_finite()
    ):

        raise ValueError("Invalid execution inputs.")

    if budget <= 0 or master < budget:

        raise ValueError("Invalid assigned budget.")

    if rate < 0 or rate >= 1:

        raise ValueError("Invalid cost rate.")

    cost = (budget * rate).quantize(

        Decimal("0.01"),

        rounding=ROUND_HALF_UP
    )

    investable = budget - cost

    post_cost_master_nav = master - cost

    result = whole_share_budget_preview(

        investable,

        target_weights,

        execution_prices,

        frozen_h100=True,

        master_nav=post_cost_master_nav
    )

    invested = Decimal(
        result["Exact_Invested_Capital"]
    )

    residual = Decimal(
        result["Exact_Residual_Cash"]
    )

    if invested + residual + cost != budget:

        raise ValueError(
            "Execution preview reconciliation failed."
        )

    return {

        **result,

        "Assigned_Equity_Budget": str(budget),

        "Master_NAV_Before_Cost": str(master),

        "Master_NAV_After_Cost": str(
            post_cost_master_nav
        ),

        "Initial_Modeled_Cost": str(cost),

        "Investable_Equity_Capital": str(investable),

        "Capital_Reconciled": True,

        "Price_Basis": "USER_SUPPLIED_SYNTHETIC_PRICES",

        "Mode": "DEVELOPMENT_PREVIEW",

        "Executable": False,

        "Forward_Testing_Activated": False
    }
