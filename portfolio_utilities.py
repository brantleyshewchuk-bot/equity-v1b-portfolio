import pandas as pd
import numpy as np
import exchange_calendars as xcals
import json
import hashlib
import os
import tempfile

from pathlib import Path
from datetime import datetime, timezone


def exchange_calendar():
    return xcals.get_calendar("XNYS")


def monthly_signal_session(year, month):

    calendar = exchange_calendar()

    start = pd.Timestamp(
        year=year,
        month=month,
        day=1
    )

    end = start + pd.offsets.MonthEnd(0)

    sessions = calendar.sessions_in_range(
        start,
        end
    )

    if len(sessions) == 0:
        raise ValueError("No exchange sessions.")

    return pd.Timestamp(
        sessions[-1]
    ).tz_localize(None)


def next_execution_session(signal_date):

    calendar = exchange_calendar()

    signal = pd.Timestamp(signal_date)

    if not calendar.is_session(signal):
        raise ValueError("Signal is not an exchange session.")

    return pd.Timestamp(
        calendar.next_session(signal)
    ).tz_localize(None)


def validate_monthly_decision(
    signal_date,
    execution_date
):

    signal = pd.Timestamp(signal_date)
    execution = pd.Timestamp(execution_date)

    return (
        signal == monthly_signal_session(
            signal.year,
            signal.month
        )
        and execution == next_execution_session(
            signal
        )
    )


def save_state_snapshot(directory, state):

    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)

    payload = json.dumps(
        state,
        sort_keys=True,
        indent=2,
        allow_nan=False
    ).encode("utf-8")

    digest = hashlib.sha256(payload).hexdigest()

    timestamp = datetime.now(
        timezone.utc
    ).strftime("%Y%m%dT%H%M%S%fZ")

    destination = directory / (
        f"state_{timestamp}_{digest[:12]}.json"
    )

    # Write to a temporary file first.
    # Publish without replacing an existing snapshot.

    fd, temporary = tempfile.mkstemp(
        dir=directory,
        suffix=".tmp"
    )

    try:

        with os.fdopen(fd, "wb") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())

        # Exclusive destination creation.
        with destination.open("xb") as f:
            f.write(Path(temporary).read_bytes())

        if destination.read_bytes() != payload:
            raise ValueError("State readback mismatch.")

    finally:

        if Path(temporary).exists():
            Path(temporary).unlink()

    return {
        "Path": str(destination),
        "SHA256": digest
    }


def risk_statistics(
    daily,
    annual_risk_free_rate=None,
    minimum_observations=63
):

    result = {
        "Observations": 0,
        "Annualized_Volatility": None,
        "Beta": None,
        "Tracking_Error": None,
        "Information_Ratio": None,
        "Sharpe_Ratio": None,
        "Sortino_Ratio": None,
        "Maximum_Drawdown": None
    }

    if daily.empty:
        return result

    data = daily.copy()

    data["Date"] = pd.to_datetime(data["Date"])

    data = data.sort_values("Date")

    if data["Date"].duplicated().any():
        raise ValueError("Duplicate valuation dates.")

    result["Maximum_Drawdown"] = float(
        data["Drawdown"].min()
    )

    # Do not treat irregular observations as daily
    # observations for annualized statistics.

    calendar = exchange_calendar()

    expected = calendar.sessions_in_range(
        data["Date"].iloc[0],
        data["Date"].iloc[-1]
    )

    actual = pd.DatetimeIndex(
        data["Date"]
    ).tz_localize(None)

    expected = pd.DatetimeIndex(
        expected
    ).tz_localize(None)

    if not actual.equals(expected):
        return result

    returns = data[
        ["Daily_Return", "Benchmark_Daily_Return"]
    ].iloc[1:].dropna()

    result["Observations"] = len(returns)

    if len(returns) < minimum_observations:
        return result

    p = returns["Daily_Return"]
    b = returns["Benchmark_Daily_Return"]
    active = p - b

    if not np.isfinite(returns.to_numpy()).all():
        raise ValueError("Invalid daily returns.")

    p_std = float(p.std(ddof=1))
    active_std = float(active.std(ddof=1))
    benchmark_var = float(b.var(ddof=1))

    result["Annualized_Volatility"] = (
        p_std * np.sqrt(252)
    )

    result["Tracking_Error"] = (
        active_std * np.sqrt(252)
    )

    if benchmark_var > 0:

        result["Beta"] = float(
            p.cov(b) / benchmark_var
        )

    if active_std > 0:

        result["Information_Ratio"] = float(
            active.mean()
            / active_std
            * np.sqrt(252)
        )

    # No arbitrary risk-free rate assumption.
    # Sharpe and Sortino remain unavailable until
    # a documented rate is supplied.

    if annual_risk_free_rate is not None:

        rate = float(annual_risk_free_rate)

        if not np.isfinite(rate) or rate <= -1:
            raise ValueError("Invalid risk-free rate.")

        daily_rf = (1 + rate)**(1/252) - 1

        excess = p - daily_rf

        if p_std > 0:

            result["Sharpe_Ratio"] = float(
                excess.mean()
                / p_std
                * np.sqrt(252)
            )

        downside = np.sqrt(
            np.mean(
                np.minimum(excess, 0.0)**2
            )
        )

        if downside > 0:

            result["Sortino_Ratio"] = float(
                excess.mean()
                / downside
                * np.sqrt(252)
            )

    return result


def portfolio_concentration(weights):

    w = np.asarray(
        list(weights.values()),
        dtype=float
    )

    if len(w) == 0:

        return {
            "Largest_Position": None,
            "Top_3_Weight": None,
            "HHI": None,
            "Effective_Holdings": None
        }

    if (
        not np.isfinite(w).all()
        or np.any(w < 0)
        or not np.isclose(w.sum(), 1.0)
    ):
        raise ValueError("Invalid equity weights.")

    hhi = float(np.sum(w**2))

    return {
        "Largest_Position": float(w.max()),
        "Top_3_Weight": float(
            np.sort(w)[-3:].sum()
        ),
        "HHI": hhi,
        "Effective_Holdings": float(1 / hhi)
    }
