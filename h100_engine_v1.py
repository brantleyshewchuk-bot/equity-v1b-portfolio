import pandas as pd
import numpy as np

TARGET_N = 10
RETENTION_RANK = 100
RS_LOOKBACK = 126
FFILL_LIMIT = 5
ELIGIBILITY_LAGS = (0, 21, 63, 126, 252)
REPLACEMENT_COST_BPS = 25

def build_aligned_price_panel(price_histories):

    spy_frame = price_histories["SPY"]

    spy = (
        spy_frame
        .set_index("Date")["Adjusted_Close"]
        .sort_index()
        .astype(float)
    )

    assert spy.index.is_unique
    assert spy.index.is_monotonic_increasing
    assert np.isfinite(spy).all()
    assert spy.gt(0).all()

    calendar = spy.index

    aligned = {}

    for ticker, frame in price_histories.items():

        series = (
            frame
            .set_index("Date")["Adjusted_Close"]
            .sort_index()
            .astype(float)
        )

        assert series.index.is_unique

        aligned[ticker] = (
            series
            .reindex(calendar)
            .ffill(limit=FFILL_LIMIT)
        )

    panel = pd.DataFrame(
        aligned,
        index=calendar
    )

    panel.index.name = "Date"

    return panel


def rank_h100_universe(
    aligned_prices,
    candidate_members,
    signal_date
):

    signal_date = pd.Timestamp(signal_date)

    if signal_date not in aligned_prices.index:

        raise ValueError(
            "Signal date is not an available SPY session."
        )

    # Slice before calculating any signal.
    # Future price observations cannot enter rankings.

    available = aligned_prices.loc[:signal_date]

    if len(available) <= max(ELIGIBILITY_LAGS):

        raise ValueError(
            "Insufficient aligned calendar history."
        )

    position = len(available) - 1

    spy = available["SPY"]

    spy_now = float(spy.iloc[position])

    spy_then = float(
        spy.iloc[position - RS_LOOKBACK]
    )

    if (
        not np.isfinite(spy_now)
        or not np.isfinite(spy_then)
        or spy_now <= 0
        or spy_then <= 0
    ):

        raise ValueError(
            "Invalid SPY relative-strength inputs."
        )

    spy_return = spy_now / spy_then - 1.0

    records = []

    for ticker in sorted(set(candidate_members)):

        record = {
            "Ticker": ticker,
            "Signal_Date": signal_date,
            "Eligible": False,
            "Eligibility_Status": None,
            "Stock_Return_126": np.nan,
            "SPY_Return_126": spy_return,
            "RS6": np.nan
        }

        if ticker not in available.columns:

            record["Eligibility_Status"] = (
                "UNRESOLVED_PRICE_OR_IDENTITY"
            )

            records.append(record)
            continue

        series = available[ticker]

        observations = {}

        for lag in ELIGIBILITY_LAGS:

            value = series.iloc[position - lag]

            observations[lag] = value

            record[f"Price_Lag_{lag}"] = value

        invalid_lags = [
            lag
            for lag, value in observations.items()
            if not np.isfinite(value) or value <= 0
        ]

        if invalid_lags:

            record["Eligibility_Status"] = (
                "INVALID_REQUIRED_PRICE_LAGS:"
                + ",".join(map(str, invalid_lags))
            )

            records.append(record)
            continue

        stock_return = (
            observations[0]
            / observations[RS_LOOKBACK]
            - 1.0
        )

        rs6 = stock_return - spy_return

        record.update({
            "Eligible": True,
            "Eligibility_Status": "ELIGIBLE",
            "Stock_Return_126": stock_return,
            "RS6": rs6
        })

        records.append(record)

    eligibility = pd.DataFrame(records)

    ranking = (
        eligibility.loc[eligibility["Eligible"]]
        .sort_values(
            ["RS6", "Ticker"],
            ascending=[False, True],
            kind="mergesort"
        )
        .reset_index(drop=True)
    )

    ranking["Rank"] = np.arange(
        1,
        len(ranking) + 1
    )

    assert ranking["Ticker"].is_unique
    assert ranking["RS6"].is_monotonic_decreasing

    return eligibility, ranking


def select_h100_portfolio(
    ranked_universe,
    candidate_members,
    previous_holdings=()
):

    previous_holdings = list(previous_holdings)

    if len(previous_holdings) != len(set(previous_holdings)):

        raise ValueError(
            "Duplicate previous holdings."
        )

    if len(previous_holdings) > TARGET_N:

        raise ValueError(
            "Previous portfolio exceeds frozen target size."
        )

    if len(ranked_universe) < TARGET_N:

        raise ValueError(
            "Insufficient eligible securities for full portfolio."
        )

    ranks = (
        ranked_universe
        .set_index("Ticker")["Rank"]
        .to_dict()
    )

    rs_values = (
        ranked_universe
        .set_index("Ticker")["RS6"]
        .to_dict()
    )

    retained = []
    exits = []

    for ticker in previous_holdings:

        if ticker not in candidate_members:

            reason = "LEFT_UNIVERSE"

        elif ticker not in ranks:

            reason = "NOT_ELIGIBLE_OR_UNRESOLVED"

        elif ranks[ticker] > RETENTION_RANK:

            reason = "RANK_BREACH"

        else:

            retained.append(ticker)
            continue

        exits.append({
            "Ticker": ticker,
            "Exit_Reason": reason,
            "Rank": ranks.get(ticker)
        })

    selected = retained.copy()

    new_entries = []

    for ticker in ranked_universe["Ticker"]:

        if len(selected) >= TARGET_N:
            break

        if ticker in selected:
            continue

        selected.append(ticker)
        new_entries.append(ticker)

    assert len(selected) == TARGET_N
    assert len(set(selected)) == TARGET_N

    assert all(
        ranks[ticker] <= RETENTION_RANK
        for ticker in retained
    )

    records = []

    for ticker in selected:

        records.append({
            "Ticker": ticker,
            "Rank": int(ranks[ticker]),
            "RS6": float(rs_values[ticker]),
            "Selection_Status": (
                "RETAINED"
                if ticker in retained
                else "NEW_ENTRY"
            ),
            "Target_Weight": 1.0 / TARGET_N
        })

    portfolio = (
        pd.DataFrame(records)
        .sort_values(["Rank", "Ticker"])
        .reset_index(drop=True)
    )

    assert np.isclose(
        portfolio["Target_Weight"].sum(),
        1.0
    )

    return {
        "Portfolio": portfolio,
        "Retained": retained,
        "New_Entries": new_entries,
        "Exits": pd.DataFrame(
            exits,
            columns=["Ticker", "Exit_Reason", "Rank"]
        )
    }
