import pandas as pd
import exchange_calendars as xcals
import json

from decimal import Decimal, ROUND_FLOOR
from hashlib import sha256


def exchange_calendar():

    return xcals.get_calendar("XNYS")


def normalize_date(value):

    return pd.Timestamp(
        value
    ).tz_localize(None).normalize()


def monthly_signal_session(year, month):

    start = pd.Timestamp(
        year=year,
        month=month,
        day=1
    )

    end = start + pd.offsets.MonthEnd(0)

    sessions = exchange_calendar().sessions_in_range(
        start,
        end
    )

    if len(sessions) == 0:

        raise ValueError("No monthly trading sessions.")

    return normalize_date(sessions[-1])


def next_execution_session(signal_date):

    signal = normalize_date(signal_date)

    calendar = exchange_calendar()

    if not calendar.is_session(signal):

        raise ValueError("Invalid signal session.")

    return normalize_date(
        calendar.next_session(signal)
    )


def validate_target_weights(
    target_weights,
    frozen_h100=True
):

    if not isinstance(target_weights, dict):

        raise ValueError("Target weights must be a mapping.")

    if not target_weights:

        raise ValueError("Empty target weights.")

    weights = {}

    for ticker, weight in target_weights.items():

        if not isinstance(ticker, str) or not ticker.strip():

            raise ValueError("Invalid security identifier.")

        if ticker != ticker.strip().upper():

            raise ValueError("Noncanonical security identifier.")

        value = Decimal(str(weight))

        if not value.is_finite() or value <= 0:

            raise ValueError("Invalid target weight.")

        weights[ticker] = value

    total = sum(
        weights.values(),
        Decimal("0")
    )

    if total > Decimal("1"):

        raise ValueError("Target weights exceed 100%.")

    if frozen_h100:

        if len(weights) != 10:

            raise ValueError(
                "Frozen H100 requires ten holdings."
            )

        if any(

            weight != Decimal("0.10")

            for weight in weights.values()
        ):

            raise ValueError(
                "Frozen H100 requires 10% sleeve weights."
            )

    return {

        "Target_Weights": {

            ticker: str(weight)

            for ticker, weight in sorted(weights.items())
        },

        "Target_Equity_Exposure": str(total),

        "Strategic_Cash_Target": str(
            Decimal("1") - total
        ),

        "Frozen_H100_Enforced": frozen_h100
    }


def validate_development_decision(

    signal_date,

    execution_date,

    membership_effective_date,

    price_cutoff_date,

    target_weights,

    unresolved_tickers,

    previous_holdings,

    membership_available_at,

    prices_available_at,

    decision_created_at
):

    signal = normalize_date(signal_date)

    execution = normalize_date(execution_date)

    expected_signal = monthly_signal_session(

        signal.year,

        signal.month
    )

    if signal != expected_signal:

        raise ValueError(
            "Signal is not monthly session end."
        )

    if execution != next_execution_session(signal):

        raise ValueError(
            "Incorrect execution session."
        )

    if normalize_date(
        membership_effective_date
    ) > signal:

        raise ValueError(
            "Future membership information."
        )

    if normalize_date(
        price_cutoff_date
    ) != signal:

        raise ValueError(
            "Stale or future signal prices."
        )

    created = pd.Timestamp(
        decision_created_at
    )

    membership_available = pd.Timestamp(
        membership_available_at
    )

    prices_available = pd.Timestamp(
        prices_available_at
    )

    for timestamp in [

        created,

        membership_available,

        prices_available
    ]:

        if timestamp.tzinfo is None:

            raise ValueError(
                "Timezone-aware timestamps required."
            )

    created = created.tz_convert("UTC")

    close = exchange_calendar().session_close(
        signal
    )

    execution_open = exchange_calendar().session_open(
        execution
    )

    if created < close:

        raise ValueError(
            "Signal created before market close."
        )

    if created >= execution_open:

        raise ValueError(
            "Decision not finalized before execution."
        )

    if prices_available < close:

        raise ValueError(
            "Completed close not yet available."
        )

    if membership_available > created:

        raise ValueError(
            "Membership unavailable at decision time."
        )

    if prices_available > created:

        raise ValueError(
            "Prices unavailable at decision time."
        )

    if len(previous_holdings) != len(
        set(previous_holdings)
    ):

        raise ValueError(
            "Duplicate previous holdings."
        )

    validated_weights = validate_target_weights(

        target_weights,

        frozen_h100=True
    )

    affected = (

        set(target_weights)

        | set(previous_holdings)

    ) & set(unresolved_tickers)

    if affected:

        raise ValueError(

            "Unresolved selected or held securities: "

            + ", ".join(sorted(affected))
        )

    record = {

        "Signal_Date": signal.date().isoformat(),

        "Execution_Date": execution.date().isoformat(),

        "Membership_Effective_Date": str(
            normalize_date(
                membership_effective_date
            ).date()
        ),

        "Price_Cutoff_Date": str(
            normalize_date(price_cutoff_date).date()
        ),

        "Decision_Created_UTC": created.isoformat(),

        "Membership_Available_UTC": (
            membership_available
            .tz_convert("UTC")
            .isoformat()
        ),

        "Prices_Available_UTC": (
            prices_available
            .tz_convert("UTC")
            .isoformat()
        ),

        "Previous_Holdings": sorted(previous_holdings),

        **validated_weights,

        "Unresolved_Universe_Count": len(
            set(unresolved_tickers)
        ),

        "Full_Universe_Certified": False,

        "Mode": "DEVELOPMENT_VALIDATION",

        "Executable": False,

        "Forward_Testing_Activated": False
    }

    canonical = json.dumps(

        record,

        sort_keys=True,

        separators=(",", ":"),

        allow_nan=False
    )

    record["Decision_SHA256"] = sha256(

        canonical.encode("utf-8")

    ).hexdigest()

    return record


def whole_share_budget_preview(

    investable_capital,

    target_weights,

    execution_prices,

    frozen_h100=True,

    master_nav=None
):

    validated = validate_target_weights(

        target_weights,

        frozen_h100=frozen_h100
    )

    capital = Decimal(
        str(investable_capital)
    )

    if not capital.is_finite() or capital <= 0:

        raise ValueError(
            "Invalid investable capital."
        )

    if master_nav is None:

        master_nav = capital

    master_nav = Decimal(str(master_nav))

    if (

        not master_nav.is_finite()

        or master_nav <= 0

        or capital > master_nav
    ):

        raise ValueError(
            "Invalid master portfolio NAV."
        )

    positions = []

    total = Decimal("0")

    for ticker, weight in validated[
        "Target_Weights"
    ].items():

        if ticker not in execution_prices:

            raise ValueError(
                "Missing execution price."
            )

        price = Decimal(
            str(execution_prices[ticker])
        )

        if not price.is_finite() or price <= 0:

            raise ValueError(
                "Invalid execution price."
            )

        budget = capital * Decimal(weight)

        shares = int(

            (budget / price).to_integral_value(

                rounding=ROUND_FLOOR
            )
        )

        if shares <= 0:

            raise ValueError(

                f"Unaffordable target security: {ticker}"
            )

        exact_notional = Decimal(shares) * price

        total += exact_notional

        positions.append({

            "Ticker": ticker,

            "Target_Sleeve_Weight": weight,

            "Target_Master_Weight": str(
                budget / master_nav
            ),

            "Target_Budget": str(budget),

            "Execution_Price": str(price),

            "Shares": shares,

            "Exact_Notional": str(exact_notional),

            "Actual_Sleeve_Weight": str(
                exact_notional / capital
            ),

            "Actual_Master_Weight": str(
                exact_notional / master_nav
            )
        })

    if total > capital:

        raise ValueError(
            "Capital exceeded."
        )

    return {

        "Master_NAV": str(master_nav),

        "Assigned_Investable_Capital": str(capital),

        "Positions": positions,

        "Exact_Invested_Capital": str(total),

        "Exact_Residual_Cash": str(
            capital - total
        ),

        "Residual_Cash_Redistributed": False,

        "Preview_Only": True,

        "Executable": False
    }
