import streamlit as st

st.set_page_config(
    page_title="Consumer Defensive Long Screener",
    layout="wide",
)

st.title("Consumer Defensive Long Screener")
st.write(
    "Screen consumer defensive stocks using valuation, "
    "financial strength, and earnings quality."
)

st.sidebar.header("Screening filters")

min_f_score = st.sidebar.slider("Minimum Piotroski F-score", 0, 9, 7)
min_altman_z = st.sidebar.number_input(
    "Minimum Altman Z-score", value=1.81, step=0.01
)
top_n = st.sidebar.slider("Maximum number of buy candidates", 1, 50, 20)

st.subheader("Current settings")
col1, col2, col3 = st.columns(3)
col1.metric("Minimum F-score", f"{min_f_score}/9")
col2.metric("Minimum Altman Z", f"{min_altman_z:.2f}")
col3.metric("Maximum buy candidates", top_n)

st.info("Stock rankings will appear here once the financial data is connected.")
