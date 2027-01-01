from decimal import (
    Decimal,
    ROUND_HALF_UP,
    ROUND_FLOOR
)

from copy import deepcopy
from datetime import date

import json
import hashlib
import os
import tempfile

from pathlib import Path


CENT = Decimal("0.01")
ZERO = Decimal("0.00")
ONE = Decimal("1")
COST_RATE = Decimal("0.0025")
TARGET_WEIGHT = Decimal("0.10")
TARGET_HOLDINGS = 10


def dec(value):

    result = Decimal(str(value))

    if not result.is_finite():
        raise ValueError("Nonfinite numeric input.")

    return result


def money(value):

    return dec(value).quantize(
        CENT,
        rounding=ROUND_HALF_UP
    )


def monetary_string(value):
    return format(money(value), ".2f")


def decimal_string(value):
    return format(dec(value), "f")


def date_string(value):
    return date.fromisoformat(str(value)[:10]).isoformat()


def positive_price(value):

    price = dec(value)

    if price <= 0:
        raise ValueError("Price must be positive.")

    return price


def require_development(state):

    if state["Mode"] != "DEVELOPMENT_SIMULATION":
        raise ValueError("Unsupported account mode.")

    if state["Forward_Testing_Activated"] is not False:
        raise ValueError("Activation prohibited.")


def initialize_practical_account(
    starting_capital,
    inception_date
):

    capital = money(starting_capital)

    if capital <= 0:
        raise ValueError("Starting capital must be positive.")

    inception = date_string(inception_date)

    return {
        "Schema_Version": 1,
        "Mode": "DEVELOPMENT_SIMULATION",
        "Accounting_Basis": "TRADE_DATE",
        "Cost_Basis_Method": "WEIGHTED_AVERAGE_MANAGEMENT",
        "Price_Basis": "UNADJUSTED",
        "Initial_Capital": monetary_string(capital),
        "Inception_Date": inception,
        "Last_Event_Date": inception,
        "Last_Rebalance_Date": None,
        "Cash": monetary_string(capital),
        "Positions": {},
        "Realized_PnL": "0.00",
        "Total_Modeled_Costs": "0.00",
        "Dividend_Income_Recognized": "0.00",
        "Dividends_Received": "0.00",
        "Dividend_Receivables": {},
        "Trade_Log": [],
        "Decision_Log": [],
        "Corporate_Action_Log": [],
        "Daily_Log": [],
        "Processed_Event_IDs": [],
        "Operational_Universe_Adopted": False,
        "Forward_Testing_Activated": False
    }


def validate_state(state):

    require_development(state)

    if dec(state["Cash"]) < 0:
        raise ValueError("Negative cash balance.")

    for ticker, position in state["Positions"].items():

        shares = position["Shares"]

        if type(shares) is not int or shares <= 0:
            raise ValueError(
                f"Invalid whole-share quantity: {ticker}"
            )

        if dec(position["Cost_Basis"]) < 0:
            raise ValueError(
                f"Negative cost basis: {ticker}"
            )

    for item in state["Dividend_Receivables"].values():

        if dec(item["Amount"]) < 0:
            raise ValueError("Invalid dividend receivable.")

    events = state["Processed_Event_IDs"]

    if len(events) != len(set(events)):
        raise ValueError("Duplicate event identifiers.")

    return True


def validate_event(state, event_id, event_date):

    validate_state(state)

    if not isinstance(event_id, str) or not event_id.strip():
        raise ValueError("Missing event identifier.")

    if event_id in state["Processed_Event_IDs"]:
        raise ValueError("Duplicate event.")

    event_date = date_string(event_date)

    if event_date < state["Last_Event_Date"]:
        raise ValueError("Out-of-order accounting event.")

    if state["Daily_Log"]:

        last_valuation = state["Daily_Log"][-1]["Date"]

        if event_date <= last_valuation:
            raise ValueError(
                "Accounting event occurs on or before "
                "a finalized valuation date."
            )

    return event_date


def finalize_event(state, event_id, event_date):

    state["Processed_Event_IDs"].append(event_id)
    state["Last_Event_Date"] = event_date

    validate_state(state)

    return state


def portfolio_valuation(state, prices):

    validate_state(state)

    cash = money(state["Cash"])

    receivables = sum(
        (
            money(item["Amount"])
            for item in state[
                "Dividend_Receivables"
            ].values()
        ),
        ZERO
    )

    equity_value = ZERO
    unrealized = ZERO
    positions = []

    for ticker, position in sorted(
        state["Positions"].items()
    ):

        if ticker not in prices:
            raise ValueError(
                f"Missing valuation price: {ticker}"
            )

        price = positive_price(prices[ticker])

        shares = position["Shares"]

        market_value = money(
            dec(shares) * price
        )

        basis = money(position["Cost_Basis"])

        pnl = market_value - basis

        equity_value += market_value
        unrealized += pnl

        positions.append({
            "Ticker": ticker,
            "Shares": shares,
            "Average_Acquisition_Cost": decimal_string(
                basis / dec(shares)
            ),
            "Market_Price": decimal_string(price),
            "Cost_Basis": monetary_string(basis),
            "Market_Value": monetary_string(
                market_value
            ),
            "Unrealized_PnL": monetary_string(pnl),
            "Unrealized_Return": (
                decimal_string(pnl / basis)
                if basis > 0 else None
            )
        })

    nav = cash + equity_value + receivables

    if nav <= 0:
        raise ValueError("Nonpositive portfolio NAV.")

    for row in positions:

        weight = dec(row["Market_Value"]) / nav

        row["Actual_Weight"] = decimal_string(weight)

        row["Target_Weight"] = "0.10"

        row["Weight_Deviation"] = decimal_string(
            weight - TARGET_WEIGHT
        )

    # Accounting identity:
    #
    # NAV = initial capital
    #     + realized trading P&L
    #     + unrealized trading P&L
    #     + recognized dividend income
    #     - modeled transaction costs

    expected_nav = money(
        dec(state["Initial_Capital"])
        + dec(state["Realized_PnL"])
        + unrealized
        + dec(state["Dividend_Income_Recognized"])
        - dec(state["Total_Modeled_Costs"])
    )

    if nav != expected_nav:

        raise ValueError(
            "Portfolio accounting reconciliation failed: "
            f"NAV={nav}, expected={expected_nav}"
        )

    return {
        "NAV": monetary_string(nav),
        "Cash": monetary_string(cash),
        "Equity_Value": monetary_string(equity_value),
        "Dividend_Receivables": monetary_string(
            receivables
        ),
        "Cash_Weight": decimal_string(cash / nav),
        "Equity_Weight": decimal_string(
            equity_value / nav
        ),
        "Receivable_Weight": decimal_string(
            receivables / nav
        ),
        "Realized_PnL": state["Realized_PnL"],
        "Unrealized_PnL": monetary_string(unrealized),
        "Total_Modeled_Costs": state[
            "Total_Modeled_Costs"
        ],
        "Dividend_Income_Recognized": state[
            "Dividend_Income_Recognized"
        ],
        "Dividends_Received": state[
            "Dividends_Received"
        ],
        "Accounting_Reconciled": True,
        "Positions": positions
    }


def simulate_whole_share_rebalance(
    state,
    target_tickers,
    execution_prices,
    signal_date,
    execution_date,
    event_id,
    charge_initial_entry=True
):

    execution_date = validate_event(
        state,
        event_id,
        execution_date
    )

    signal_date = date_string(signal_date)

    if execution_date <= signal_date:
        raise ValueError(
            "Execution must follow the signal date."
        )

    # Exchange-calendar and point-in-time signal
    # validation will be enforced by GK-B.
    # This function is a development accounting primitive.

    if state["Last_Rebalance_Date"] is not None:

        if execution_date <= state[
            "Last_Rebalance_Date"
        ]:
            raise ValueError(
                "Duplicate or invalid rebalance date."
            )

    if type(charge_initial_entry) is not bool:
        raise ValueError("Invalid initial cost convention.")

    target_tickers = list(target_tickers)

    if (
        len(target_tickers) != TARGET_HOLDINGS
        or len(set(target_tickers)) != TARGET_HOLDINGS
    ):
        raise ValueError(
            "Exactly ten unique target securities required."
        )

    previous = set(state["Positions"])

    targets = set(target_tickers)

    required = previous | targets

    prices = {}

    for ticker in required:

        if ticker not in execution_prices:
            raise ValueError(
                f"Missing execution price: {ticker}"
            )

        prices[ticker] = positive_price(
            execution_prices[ticker]
        )

    before = portfolio_valuation(state, prices)

    pre_nav = dec(before["NAV"])

    receivables = dec(
        before["Dividend_Receivables"]
    )

    exited = previous - targets
    retained = previous & targets
    entered = targets - previous

    if state["Last_Rebalance_Date"] is None:

        replacement_fraction = (
            ONE if charge_initial_entry else ZERO
        )

    else:

        replacement_fraction = (
            dec(len(exited)) / dec(TARGET_HOLDINGS)
        )

    modeled_cost = money(
        pre_nav * COST_RATE * replacement_fraction
    )

    post_cost_nav = pre_nav - modeled_cost

    # Receivables contribute to NAV but are not
    # spendable cash until payment is received.

    investable = post_cost_nav - receivables

    if investable <= 0:
        raise ValueError("Insufficient investable capital.")

    # Preserve equal target budgets.
    # Do not redistribute unused allocation amounts.

    target_budget = (
        investable / dec(TARGET_HOLDINGS)
    )

    desired_shares = {}

    for ticker in sorted(targets):

        quantity = int(
            (target_budget / prices[ticker])
            .to_integral_value(
                rounding=ROUND_FLOOR
            )
        )

        # Account for cent rounding of transaction notional.

        while (
            quantity > 0
            and money(
                dec(quantity) * prices[ticker]
            ) > target_budget
        ):
            quantity -= 1

        if quantity <= 0:

            raise ValueError(
                "Target position cannot purchase "
                f"one whole share: {ticker}. "
                "No substitution or redistribution applied."
            )

        desired_shares[ticker] = quantity

    updated = deepcopy(state)

    trades = []

    starting_cash = dec(updated["Cash"])

    cash = starting_cash

    realized_increment = ZERO

    gross_sell = ZERO
    gross_buy = ZERO

    # Sell before purchasing.
    # Trade-date proceeds are treated as available
    # within this paper accounting model.

    for ticker in sorted(previous):

        position = updated["Positions"][ticker]

        old_quantity = position["Shares"]

        new_quantity = desired_shares.get(ticker, 0)

        sell_quantity = max(
            0,
            old_quantity - new_quantity
        )

        if sell_quantity == 0:
            continue

        proceeds = money(
            dec(sell_quantity) * prices[ticker]
        )

        old_basis = dec(position["Cost_Basis"])

        released_basis = (
            old_basis
            if sell_quantity == old_quantity
            else money(
                old_basis
                * dec(sell_quantity)
                / dec(old_quantity)
            )
        )

        realized = proceeds - released_basis

        cash += proceeds
        gross_sell += proceeds
        realized_increment += realized

        remaining = old_quantity - sell_quantity

        if remaining == 0:

            del updated["Positions"][ticker]

        else:

            updated["Positions"][ticker] = {
                "Shares": remaining,
                "Cost_Basis": monetary_string(
                    old_basis - released_basis
                )
            }

        trades.append({
            "Event_ID": event_id,
            "Signal_Date": signal_date,
            "Execution_Date": execution_date,
            "Ticker": ticker,
            "Side": "SELL",
            "Shares_Before": old_quantity,
            "Shares_Traded": sell_quantity,
            "Shares_After": remaining,
            "Execution_Price": decimal_string(
                prices[ticker]
            ),
            "Notional": monetary_string(proceeds),
            "Released_Cost_Basis": monetary_string(
                released_basis
            ),
            "Realized_PnL": monetary_string(realized),
            "Position_Change": (
                "EXIT" if remaining == 0
                else "WEIGHT_RESET"
            ),
            "Executable_Live_Order": False
        })

    cash -= modeled_cost

    if cash < 0:
        raise ValueError(
            "Insufficient cash to pay modeled costs."
        )

    for ticker in sorted(targets):

        position = updated["Positions"].get(
            ticker,
            {
                "Shares": 0,
                "Cost_Basis": "0.00"
            }
        )

        old_quantity = position["Shares"]

        buy_quantity = (
            desired_shares[ticker] - old_quantity
        )

        if buy_quantity < 0:
            raise ValueError("Unexpected buy quantity.")

        if buy_quantity == 0:
            continue

        notional = money(
            dec(buy_quantity) * prices[ticker]
        )

        cash -= notional

        if cash < 0:
            raise ValueError(
                "Insufficient cash for whole-share purchase."
            )

        gross_buy += notional

        new_basis = (
            dec(position["Cost_Basis"]) + notional
        )

        updated["Positions"][ticker] = {
            "Shares": old_quantity + buy_quantity,
            "Cost_Basis": monetary_string(new_basis)
        }

        trades.append({
            "Event_ID": event_id,
            "Signal_Date": signal_date,
            "Execution_Date": execution_date,
            "Ticker": ticker,
            "Side": "BUY",
            "Shares_Before": old_quantity,
            "Shares_Traded": buy_quantity,
            "Shares_After": (
                old_quantity + buy_quantity
            ),
            "Execution_Price": decimal_string(
                prices[ticker]
            ),
            "Notional": monetary_string(notional),
            "Released_Cost_Basis": "0.00",
            "Realized_PnL": "0.00",
            "Position_Change": (
                "ENTRY" if ticker in entered
                else "WEIGHT_RESET"
            ),
            "Executable_Live_Order": False
        })

    updated["Cash"] = monetary_string(cash)

    updated["Realized_PnL"] = monetary_string(
        dec(updated["Realized_PnL"])
        + realized_increment
    )

    updated["Total_Modeled_Costs"] = monetary_string(
        dec(updated["Total_Modeled_Costs"])
        + modeled_cost
    )

    updated["Last_Rebalance_Date"] = execution_date

    updated["Trade_Log"].extend(trades)

    require_cash = (
        starting_cash
        + gross_sell
        - gross_buy
        - modeled_cost
    )

    if cash != require_cash:
        raise ValueError("Cash flow reconciliation failed.")

    if set(updated["Positions"]) != targets:
        raise ValueError("Target holdings mismatch.")

    for ticker, quantity in desired_shares.items():

        if updated["Positions"][ticker]["Shares"] != quantity:
            raise ValueError("Share quantity mismatch.")

    after = portfolio_valuation(updated, prices)

    # Cent-level rounding of separately recorded
    # transaction notionals and position valuations
    # may create a small valuation difference.
    #
    # Do not silently write off such differences.

    _gkg_original_guard_triggered = bool(dec(after['NAV']) != post_cost_nav)
    _gkg_rounding = _gkg_reconcile_execution_rounding(
        state,
        updated,
        prices,
        pre_nav,
        post_cost_nav,
        modeled_cost,
        event_id,
        execution_date
    )
    if _gkg_original_guard_triggered != (_gkg_rounding != ZERO):
        raise ValueError('GKG original safeguard behavior does not match independently reconciled rounding.')

    decision = {
        "Event_ID": event_id,
        "Signal_Date": signal_date,
        "Execution_Date": execution_date,
        "Previous_Holdings": sorted(previous),
        "Target_Holdings": sorted(targets),
        "Retained": sorted(retained),
        "Entries": sorted(entered),
        "Exits": sorted(exited),
        "Replacement_Fraction": decimal_string(
            replacement_fraction
        ),
        "NAV_Before": monetary_string(pre_nav),
        "NAV_After": after["NAV"],
        "Modeled_Cost": monetary_string(modeled_cost),
        "Investable_Capital": monetary_string(investable),
        "Target_Budget_Per_Equity": decimal_string(
            target_budget
        ),
        "Residual_Cash": updated["Cash"],
        "Gross_Buy_Notional": monetary_string(gross_buy),
        "Gross_Sell_Notional": monetary_string(gross_sell),
        "Gross_Traded_Notional": monetary_string(
            gross_buy + gross_sell
        ),
        "Gross_Traded_Notional_to_NAV": decimal_string(
            (gross_buy + gross_sell) / pre_nav
        ),
        "Desired_Shares": desired_shares,
        "Actual_Positions": after["Positions"],
        "Cash_Reconciled": True,
        "NAV_Reconciled": True,
        "Executable_Live_Order": False
    }

    updated["Decision_Log"].append(decision)

    updated = finalize_event(
        updated,
        event_id,
        execution_date
    )

    return updated, decision


def recognize_cash_dividend(
    state,
    ticker,
    dividend_per_share,
    ex_date,
    payment_date,
    event_id,
    entitlement_confirmed=False
):

    ex_date = validate_event(
        state,
        event_id,
        ex_date
    )

    payment_date = date_string(payment_date)

    if entitlement_confirmed is not True:
        raise ValueError(
            "Dividend entitlement not certified."
        )

    if payment_date < ex_date:
        raise ValueError("Invalid dividend payment date.")

    if ticker not in state["Positions"]:
        raise ValueError(
            "No position available for entitlement."
        )

    if state["Last_Rebalance_Date"] == ex_date:

        raise ValueError(
            "Dividend entitlement must be established "
            "before ex-date execution."
        )

    rate = dec(dividend_per_share)

    if rate <= 0:
        raise ValueError("Invalid dividend rate.")

    shares = state["Positions"][ticker]["Shares"]

    amount = money(dec(shares) * rate)

    updated = deepcopy(state)

    updated["Dividend_Receivables"][event_id] = {
        "Ticker": ticker,
        "Eligible_Shares": shares,
        "Dividend_Per_Share": decimal_string(rate),
        "Ex_Date": ex_date,
        "Payment_Date": payment_date,
        "Amount": monetary_string(amount)
    }

    updated["Dividend_Income_Recognized"] = (
        monetary_string(
            dec(updated["Dividend_Income_Recognized"])
            + amount
        )
    )

    updated["Corporate_Action_Log"].append({
        "Event_ID": event_id,
        "Type": "CASH_DIVIDEND_RECOGNITION",
        "Ticker": ticker,
        "Date": ex_date,
        "Eligible_Shares": shares,
        "Amount": monetary_string(amount)
    })

    return finalize_event(
        updated,
        event_id,
        ex_date
    )


def receive_cash_dividend(
    state,
    entitlement_id,
    payment_date,
    event_id
):

    payment_date = validate_event(
        state,
        event_id,
        payment_date
    )

    if entitlement_id not in state[
        "Dividend_Receivables"
    ]:
        raise ValueError(
            "Dividend receivable unavailable."
        )

    item = state[
        "Dividend_Receivables"
    ][entitlement_id]

    if payment_date != item["Payment_Date"]:
        raise ValueError(
            "Payment date requires reconciliation."
        )

    updated = deepcopy(state)

    amount = dec(item["Amount"])

    updated["Cash"] = monetary_string(
        dec(updated["Cash"]) + amount
    )

    updated["Dividends_Received"] = monetary_string(
        dec(updated["Dividends_Received"]) + amount
    )

    del updated[
        "Dividend_Receivables"
    ][entitlement_id]

    updated["Corporate_Action_Log"].append({
        "Event_ID": event_id,
        "Type": "CASH_DIVIDEND_PAYMENT",
        "Ticker": item["Ticker"],
        "Date": payment_date,
        "Amount": monetary_string(amount),
        "Entitlement_ID": entitlement_id
    })

    return finalize_event(
        updated,
        event_id,
        payment_date
    )


def apply_stock_split(
    state,
    ticker,
    numerator,
    denominator,
    effective_date,
    event_id,
    corporate_action_confirmed=False
):

    effective_date = validate_event(
        state,
        event_id,
        effective_date
    )

    if corporate_action_confirmed is not True:
        raise ValueError("Stock split not certified.")

    if state["Last_Rebalance_Date"] == effective_date:

        raise ValueError(
            "Stock split must be processed "
            "before effective-date execution."
        )

    if ticker not in state["Positions"]:
        raise ValueError("Split position unavailable.")

    if (
        type(numerator) is not int
        or type(denominator) is not int
        or numerator <= 0
        or denominator <= 0
    ):
        raise ValueError("Invalid stock split ratio.")

    old_quantity = state[
        "Positions"
    ][ticker]["Shares"]

    new_numerator = old_quantity * numerator

    if new_numerator % denominator != 0:

        raise ValueError(
            "Fractional split entitlement requires "
            "verified cash-in-lieu accounting."
        )

    new_quantity = new_numerator // denominator

    if new_quantity <= 0:
        raise ValueError("Invalid post-split quantity.")

    updated = deepcopy(state)

    basis = updated[
        "Positions"
    ][ticker]["Cost_Basis"]

    updated["Positions"][ticker]["Shares"] = (
        new_quantity
    )

    # Aggregate acquisition cost is unchanged.

    updated["Corporate_Action_Log"].append({
        "Event_ID": event_id,
        "Type": "STOCK_SPLIT",
        "Ticker": ticker,
        "Date": effective_date,
        "Numerator": numerator,
        "Denominator": denominator,
        "Shares_Before": old_quantity,
        "Shares_After": new_quantity,
        "Cost_Basis_Before": basis,
        "Cost_Basis_After": basis
    })

    return finalize_event(
        updated,
        event_id,
        effective_date
    )


def record_practical_valuation(
    state,
    valuation_date,
    unadjusted_prices
):

    validate_state(state)

    valuation_date = date_string(valuation_date)

    if valuation_date < state["Last_Event_Date"]:
        raise ValueError("Out-of-order valuation.")

    if state["Daily_Log"]:

        if valuation_date <= state["Daily_Log"][-1]["Date"]:
            raise ValueError(
                "Duplicate or out-of-order valuation."
            )

    report = portfolio_valuation(
        state,
        unadjusted_prices
    )

    nav = dec(report["NAV"])

    previous_nav = (
        dec(state["Daily_Log"][-1]["NAV"])
        if state["Daily_Log"]
        else dec(state["Initial_Capital"])
    )

    initial = dec(state["Initial_Capital"])

    peak = max(
        [initial, nav]
        + [
            dec(row["NAV"])
            for row in state["Daily_Log"]
        ]
    )

    record = {
        key: value
        for key, value in report.items()
        if key != "Positions"
    }

    record.update({
        "Date": valuation_date,
        "Period_Return": decimal_string(
            nav / previous_nav - ONE
        ),
        "Cumulative_Return": decimal_string(
            nav / initial - ONE
        ),
        "Drawdown": decimal_string(
            nav / peak - ONE
        ),
        "Holdings_Count": len(state["Positions"]),
        "Mode": "DEVELOPMENT_SIMULATION"
    })

    updated = deepcopy(state)

    updated["Daily_Log"].append(record)

    updated["Last_Event_Date"] = valuation_date

    return updated, record


def save_development_snapshot(
    state,
    output_directory
):

    validate_state(state)

    directory = Path(output_directory)

    directory.mkdir(
        parents=True,
        exist_ok=True
    )

    payload = json.dumps(
        state,
        sort_keys=True,
        indent=2,
        allow_nan=False
    ).encode("utf-8")

    digest = hashlib.sha256(payload).hexdigest()

    destination = directory / (
        f"practical_state_{digest}.json"
    )

    if destination.exists():

        if destination.read_bytes() != payload:
            raise ValueError("Snapshot hash collision.")

        return {
            "Path": str(destination),
            "SHA256": digest
        }

    fd, temporary = tempfile.mkstemp(
        dir=directory,
        suffix=".tmp"
    )

    try:

        with os.fdopen(fd, "wb") as f:

            f.write(payload)
            f.flush()
            os.fsync(f.fileno())

        # Hard-link publication is atomic and
        # does not overwrite an existing destination
        # on filesystems supporting hard links.

        try:

            os.link(temporary, destination)

        except FileExistsError:

            if destination.read_bytes() != payload:
                raise ValueError(
                    "Conflicting snapshot contents."
                )

        except OSError:

            # Google Drive mounts may not support
            # hard links. Fail closed rather than
            # claim atomic publication.

            raise RuntimeError(
                "Atomic hard-link publication unsupported "
                "on this filesystem."
            )

        if destination.read_bytes() != payload:
            raise ValueError("Snapshot readback failure.")

    finally:

        if Path(temporary).exists():
            Path(temporary).unlink()

    return {
        "Path": str(destination),
        "SHA256": digest
    }


def _gkg_reconcile_execution_rounding(
    state,
    updated,
    prices,
    pre_nav,
    post_cost_nav,
    modeled_cost,
    event_id,
    execution_date
):

    before_report = portfolio_valuation(
        state,
        prices
    )

    after_report = portfolio_valuation(
        updated,
        prices
    )

    before_nav = dec(before_report["NAV"])
    after_nav = dec(after_report["NAV"])

    pre_nav = dec(pre_nav)
    post_cost_nav = dec(post_cost_nav)
    modeled_cost = dec(modeled_cost)

    if before_nav != pre_nav:

        raise ValueError(
            "GKG pre-execution NAV mismatch."
        )

    if post_cost_nav != pre_nav - modeled_cost:

        raise ValueError(
            "GKG modeled transaction-cost mismatch."
        )

    before_positions = state["Positions"]

    after_positions = updated["Positions"]

    all_tickers = sorted(
        set(before_positions)
        | set(after_positions)
    )

    expected_rounding = ZERO
    expected_cash_change = -modeled_cost
    expected_equity_change = ZERO

    changed_positions = 0
    rounding_details = []

    for ticker in all_tickers:

        old_quantity = (
            before_positions.get(
                ticker,
                {"Shares": 0}
            )["Shares"]
        )

        new_quantity = (
            after_positions.get(
                ticker,
                {"Shares": 0}
            )["Shares"]
        )

        if (
            type(old_quantity) is not int
            or type(new_quantity) is not int
            or old_quantity < 0
            or new_quantity < 0
        ):

            raise ValueError(
                "GKG invalid whole-share quantity."
            )

        quantity_change = (
            new_quantity - old_quantity
        )

        price = dec(prices[ticker])

        if price <= ZERO:

            raise ValueError(
                "GKG invalid execution price."
            )

        old_market_value = money(
            dec(old_quantity) * price
        )

        new_market_value = money(
            dec(new_quantity) * price
        )

        signed_trade_notional = money(
            dec(quantity_change) * price
        )

        equity_change = (
            new_market_value
            - old_market_value
        )

        ticker_rounding = (
            equity_change
            - signed_trade_notional
        )

        if quantity_change != 0:

            changed_positions += 1

        elif ticker_rounding != ZERO:

            raise ValueError(
                "GKG unchanged position has rounding change."
            )

        if abs(ticker_rounding) > CENT:

            raise ValueError(
                "GKG per-security rounding exceeds "
                "mathematical one-cent bound."
            )

        expected_rounding += ticker_rounding

        expected_cash_change -= signed_trade_notional

        expected_equity_change += equity_change

        rounding_details.append({
            "Ticker": ticker,
            "Shares_Before": old_quantity,
            "Shares_After": new_quantity,
            "Execution_Price": decimal_string(price),
            "Signed_Trade_Notional": monetary_string(
                signed_trade_notional
            ),
            "Rounding_Contribution": monetary_string(
                ticker_rounding
            )
        })

    if (
        abs(expected_rounding)
        > CENT * changed_positions
    ):

        raise ValueError(
            "GKG aggregate rounding exceeds "
            "mathematical bound."
        )

    actual_cash_change = (
        dec(after_report["Cash"])
        - dec(before_report["Cash"])
    )

    if actual_cash_change != expected_cash_change:

        raise ValueError(
            "GKG unexplained cash posting difference."
        )

    actual_equity_change = (
        dec(after_report["Equity_Value"])
        - dec(before_report["Equity_Value"])
    )

    if actual_equity_change != expected_equity_change:

        raise ValueError(
            "GKG unexplained equity valuation difference."
        )

    if (
        dec(after_report["Dividend_Receivables"])
        != dec(before_report["Dividend_Receivables"])
    ):

        raise ValueError(
            "GKG execution modified dividend receivables."
        )

    actual_rounding = (
        after_nav - post_cost_nav
    )

    if actual_rounding != expected_rounding:

        raise ValueError(
            "GKG unexplained post-execution NAV difference: "
            f"Actual={actual_rounding}, "
            f"Expected={expected_rounding}"
        )

    # Prevent duplicate rounding events.

    rounding_log = updated.setdefault(
        "Execution_Rounding_Log",
        []
    )

    if event_id in {
        row["Event_ID"]
        for row in rounding_log
    }:

        raise ValueError(
            "GKG duplicate execution rounding event."
        )

    rounding_log.append({
        "Event_ID": event_id,
        "Execution_Date": str(execution_date)[:10],
        "Pre_Execution_NAV": monetary_string(pre_nav),
        "Modeled_Cost": monetary_string(modeled_cost),
        "Expected_Post_Cost_NAV": monetary_string(
            post_cost_nav
        ),
        "Actual_Post_Execution_NAV": monetary_string(
            after_nav
        ),
        "Expected_Rounding": monetary_string(
            expected_rounding
        ),
        "Actual_Rounding": monetary_string(
            actual_rounding
        ),
        "Changed_Positions": changed_positions,
        "Cash_Adjustment_Applied": False,
        "Rounding_Reconciled": True,
        "Details": rounding_details
    })

    return actual_rounding
