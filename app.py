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

screener, coverage = st.tabs(["Screener", "Data coverage"])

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
