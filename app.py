from pathlib import Path

import pandas as pd
import streamlit as st

DATA_FILE = Path(__file__).resolve().parent / "data" / "latest_factors.csv"
PITCH_TICKERS = {"ASTL.TO", "ASTL"}

WEIGHTS = {
    "enterprise_yield_pct": 0.35,
    "earnings_yield_pct": 0.15,
    "f_score": 0.25,
    "sta": 0.15,
    "snoa": 0.10,
}
LOWER_IS_BETTER = {"sta", "snoa"}


@st.cache_data
def load_snapshot(path, modified_at):
    return pd.read_csv(path)


st.set_page_config(page_title="Consumer Defensive Long Screener", layout="wide")
st.title("Consumer Defensive Long Screener")
st.caption("Current valuation snapshot using annual financial statements")

if not DATA_FILE.is_file():
    st.error("Upload latest_factors.csv to the data folder in GitHub.")
    st.stop()

stocks = load_snapshot(DATA_FILE, DATA_FILE.stat().st_mtime).copy()
stocks["ticker"] = stocks["ticker"].str.strip().str.upper()
stocks = stocks.loc[~stocks["ticker"].isin(PITCH_TICKERS)].copy()

required_factors = [*WEIGHTS, "altman_z"]
complete = stocks.loc[stocks[required_factors].notna().all(axis=1)].copy()

# Calculate scores before applying sliders so the reference group stays fixed.
complete["composite_score"] = 0.0
for factor, weight in WEIGHTS.items():
    percentile = complete[factor].rank(
        pct=True,
        ascending=factor not in LOWER_IS_BETTER,
    )
    complete["composite_score"] += 100 * weight * percentile

st.sidebar.header("Screening filters")
min_f = st.sidebar.slider("Minimum Piotroski F-score", 0, 9, 7)
min_z = st.sidebar.number_input("Minimum Altman Z-score", value=1.81, step=0.01)
min_ey = st.sidebar.number_input(
    "Minimum enterprise yield (%)", min_value=0.0, value=0.0, step=0.5
)
use_pe_limit = st.sidebar.checkbox("Apply a maximum P/E")
max_pe = st.sidebar.number_input(
    "Maximum P/E", min_value=1.0, value=30.0, step=1.0,
    disabled=not use_pe_limit,
)
top_n = st.sidebar.slider("Maximum buy candidates", 1, 50, 20)

eligible = complete.loc[
    complete["f_score"].ge(min_f)
    & complete["altman_z"].ge(min_z)
    & complete["enterprise_yield_pct"].gt(0)
    & complete["enterprise_yield_pct"].ge(min_ey)
    & complete["earnings_yield_pct"].gt(0)
]
if use_pe_limit:
    eligible = eligible.loc[eligible["pe_ratio"].between(0, max_pe, inclusive="right")]

results = (
    eligible.sort_values(
        ["composite_score", "enterprise_yield_pct", "ticker"],
        ascending=[False, False, True],
    )
    .head(top_n)
    .reset_index(drop=True)
)
results.insert(0, "rank", results.index + 1)

screener, coverage, backtest = st.tabs(
    ["Screener", "Data coverage", "Pilot Backtest"]
)

with screener:
    first, second, third = st.columns(3)
    first.metric("Tickers in snapshot", len(stocks))
    second.metric("Complete ranking inputs", len(complete))
    third.metric("Pass current filters", len(eligible))

    if results.empty:
        st.info("No stocks meet the current filters.")
    else:
        display_columns = {
            "rank": "Rank",
            "ticker": "Ticker",
            "composite_score": "Composite score",
            "f_score": "F-score",
            "altman_z": "Altman Z",
            "enterprise_yield_pct": "Enterprise yield (%)",
            "earnings_yield_pct": "Earnings yield (%)",
            "pe_ratio": "P/E",
            "sta": "STA",
            "snoa": "SNOA",
        }
        table = results[list(display_columns)].rename(columns=display_columns)
        st.subheader("Buy candidates")
        st.dataframe(table.round(3), hide_index=True)
        st.download_button(
            "Download ranked candidates",
            data=table.to_csv(index=False),
            file_name="long_screener_results.csv",
            mime="text/csv",
        )

    st.caption(
        "Composite score weights are 35% enterprise yield, 15% earnings yield, "
        "25% F-score, 15% STA, and 10% SNOA. The score favours higher yields "
        "and F-scores, and lower STA and SNOA."
    )

with coverage:
    counts = stocks["screener_status"].value_counts().rename_axis("Status")
    st.dataframe(counts.reset_index(name="Tickers"), hide_index=True)
    st.dataframe(
        stocks[[
            "ticker", "fiscal_year_end", "screener_status",
            "market_data_status", "f_score_min", "f_score_max",
            "missing_f_score_signals",
        ]],
        hide_index=True,
    )

with backtest:
    st.subheader("Historical valuation pilot")
    st.caption(
        "Nine-stock pilot ranked by historical earnings yield after an Altman Z "
        "screen. Altman Z uses operating income as an EBIT proxy. "
        "Returns are before trading costs, and cash earns 0%."
    )

    valuation_file = DATA_FILE.parent / "pilot_historical_valuation.csv"
    prices_file = DATA_FILE.parent / "pilot_historical_prices.csv"

    if not valuation_file.is_file() or not prices_file.is_file():
        st.info("Add both historical CSV files to the data folder to run the pilot.")
    else:
        history = load_snapshot(valuation_file, valuation_file.stat().st_mtime)
        prices = load_snapshot(prices_file, prices_file.stat().st_mtime)
        history["signal_date"] = pd.to_datetime(history["signal_date"])
        prices["date"] = pd.to_datetime(prices["date"])
        history = history.loc[~history["ticker"].isin(PITCH_TICKERS)]

        adjusted = prices.pivot(
            index="date", columns="ticker", values="adjusted_close"
        ).sort_index()
        sessions = adjusted["XLP"].dropna().index

        pilot_min_z = st.number_input(
            "Pilot minimum Altman Z", value=1.81, step=0.01
        )
        pilot_top_n = st.slider("Pilot maximum holdings", 1, 9, 3)
        use_pilot_z = st.checkbox("Apply Altman Z cutoff in pilot", value=True)
        schedule = []
        for signal_date, snapshot in history.groupby("signal_date", sort=True):
            next_session = sessions.searchsorted(signal_date, side="right")
            if next_session < len(sessions):
                schedule.append((signal_date, sessions[next_session], snapshot))

        periods = []
        for index, (signal_date, trade_date, snapshot) in enumerate(schedule):
            end_date = (
                schedule[index + 1][1]
                if index + 1 < len(schedule)
                else sessions[-1]
            )
            if end_date <= trade_date:
                continue
            eligible = (
                snapshot["earnings_yield_pct"].gt(0)
                & snapshot["altman_z_operating_income_proxy"].notna()
            )
            if use_pilot_z:
                eligible &= snapshot["altman_z_operating_income_proxy"].ge(pilot_min_z)

            candidates = snapshot.loc[eligible].sort_values(
                ["earnings_yield_pct", "ticker"], ascending=[False, True]
            )

            start_prices = adjusted.loc[trade_date].dropna()
            holdings = (
                candidates.loc[candidates["ticker"].isin(start_prices.index)]
                .head(pilot_top_n)["ticker"]
                .tolist()
            )

            end_prices = adjusted.loc[end_date, holdings]
            if end_prices.isna().any():
                st.error(
                    f"Missing exit price in the period ending {end_date.date()}. "
                    "The return series cannot be calculated from these files."
                )
                break

            stock_returns = end_prices / start_prices[holdings] - 1
            periods.append({
                "Signal date": signal_date,
                "Trade date": trade_date,
                "Period end": end_date,
                "Holdings": ", ".join(holdings) or "Cash",
                "Stocks held": len(holdings),
                "Starting cash weight (%)": round(
                    100 * (1 - len(holdings) / pilot_top_n), 1
                ),
                "Pilot return": stock_returns.sum() / pilot_top_n,
                "XLP return": (
                    adjusted.at[end_date, "XLP"] / adjusted.at[trade_date, "XLP"] - 1
                ),
            })
        else:
            if not periods:
                st.info("The files do not contain a complete holding period.")
            else:
                performance = pd.DataFrame(periods)
                curves = (
                    100 * (1 + performance.set_index("Period end")[
                        ["Pilot return", "XLP return"]
                    ]).cumprod()
                ).rename(columns={"Pilot return": "Pilot", "XLP return": "XLP"})

                starting_point = pd.DataFrame(
                    {"Pilot": [100.0], "XLP": [100.0]},
                    index=[performance["Trade date"].iloc[0]],
                )
                pilot_return = curves["Pilot"].iloc[-1] - 100
                xlp_return = curves["XLP"].iloc[-1] - 100
                difference = pilot_return - xlp_return

                pilot_col, xlp_col, difference_col = st.columns(3)
                pilot_col.metric("Pilot cumulative return", f"{pilot_return:.1f}%")
                xlp_col.metric("XLP cumulative return", f"{xlp_return:.1f}%")
                difference_col.metric("Pilot minus XLP", f"{difference:+.1f} pp")
                st.line_chart(pd.concat([starting_point, curves]))
                st.caption(
                    "Both series start at 100. The pilot trades at the next "
                    "session’s close. Each selected stock gets 1 ÷ maximum "
                    "holdings of the portfolio, with unused weight held in cash."
                )
                st.dataframe(performance, hide_index=True)
with screener:
    st.divider()
    st.subheader("Company analysis")

    comparison_columns = {
        "composite_score": "Composite score",
        "f_score": "Piotroski F-score",
        "altman_z": "Altman Z",
        "enterprise_yield_pct": "Enterprise yield (%)",
        "earnings_yield_pct": "Earnings yield (%)",
        "pe_ratio": "P/E",
        "sta": "STA",
        "snoa": "SNOA",
    }

    company_options = sorted(complete["ticker"].unique().tolist())
    compare_tickers = st.multiselect(
        "Compare up to four stocks with complete ranking inputs",
        options=company_options,
        default=results["ticker"].head(3).tolist(),
        max_selections=4,
        key="screener_company_comparison",
    )

    if compare_tickers:
        comparison = (
            complete.set_index("ticker")
            .loc[compare_tickers, list(comparison_columns)]
            .rename(columns=comparison_columns)
            .T
        )
        st.dataframe(comparison.round(3))

    with st.expander("Why did a stock pass or fail?"):
        ticker = st.selectbox(
            "Look up any ticker in the snapshot",
            options=sorted(stocks["ticker"].dropna().unique()),
            key="screener_ticker_lookup",
        )
        stock = stocks.loc[stocks["ticker"].eq(ticker)].iloc[0]
        st.write(f"**Data status:** {stock['screener_status']}")

        missing_factors = [
            comparison_columns[field]
            for field in required_factors
            if pd.isna(stock[field])
        ]

        if missing_factors:
            st.info("Missing ranking inputs: " + ", ".join(missing_factors))
            if pd.notna(stock["market_data_status"]):
                st.write(f"Market data: {stock['market_data_status']}")
            if pd.notna(stock["f_score_min"]) and pd.notna(stock["f_score_max"]):
                st.write(
                    f"Possible F-score: {stock['f_score_min']:.0f}–"
                    f"{stock['f_score_max']:.0f} out of 9"
                )
        else:
            checks = [
                ("F-score minimum", stock["f_score"] >= min_f),
                ("Altman Z minimum", stock["altman_z"] >= min_z),
                ("Positive earnings yield", stock["earnings_yield_pct"] > 0),
                (
                    "Enterprise yield requirement",
                    stock["enterprise_yield_pct"] > 0
                    and stock["enterprise_yield_pct"] >= min_ey,
                ),
            ]
            if use_pe_limit:
                checks.append(
                    ("P/E cap", pd.notna(stock["pe_ratio"]) and 0 < stock["pe_ratio"] <= max_pe)
                )

            st.dataframe(
                pd.DataFrame(
                    [(name, "Pass" if passed else "Fail") for name, passed in checks],
                    columns=["Screening rule", "Result"],
                ),
                hide_index=True,
            )

            if ticker in results["ticker"].values:
                st.success("Displayed as a buy candidate.")
            elif all(passed for _, passed in checks):
                st.info("Passes the filters but ranks outside the displayed top N.")
            else:
                st.info("Excluded by one or more screening rules shown above.")

    with st.expander("How sensitive are the results to the cutoffs?"):
        base = complete.loc[
            complete["enterprise_yield_pct"].gt(0)
            & complete["enterprise_yield_pct"].ge(min_ey)
            & complete["earnings_yield_pct"].gt(0)
        ]
        if use_pe_limit:
            base = base.loc[base["pe_ratio"].between(0, max_pe, inclusive="right")]

        f_levels = sorted({5, 6, 7, 8, 9, min_f})
        z_levels = sorted({1.81, 2.50, 3.00, min_z})
        sensitivity = pd.DataFrame(
            {
                f"Z ≥ {z:g}": [
                    int((base["f_score"].ge(f) & base["altman_z"].ge(z)).sum())
                    for f in f_levels
                ]
                for z in z_levels
            },
            index=pd.Index(f_levels, name="Minimum F-score"),
        )

        st.caption(
            "Each cell counts stocks passing that pair of cutoffs. "
            "The current yield and P/E settings still apply. "
            "Counts are shown before the top-N display limit."
        )
        st.dataframe(sensitivity)
