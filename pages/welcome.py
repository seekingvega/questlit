import streamlit as st

from questlit.ui.controls import tv_url
from questlit.ui.data import load_symbol_list


def candle_url(symbol: str) -> str:
    """Build a link to the candles page deep-linked to ``symbol``.

    Mirrors the inline pattern in :mod:`questlit.ui.trades`: take the current
    page URL, set the ``symbol`` query param, then swap the page slug for
    ``candles`` so the link works from any page.
    """
    return f"{st.context.url}/candles?symbol={symbol}"


def _list_dict_lookup(list_of_dict, key: str, val):
    matches = [d for d in list_of_dict if d[key] == val]
    return matches[0] if matches else None


def main():
    st.title("Welcome")
    cols = st.columns(4)
    shortlist_container = cols[0].expander("shortlist", expanded=True)

    with shortlist_container:
        sym_help = load_symbol_list("asset/shortlist.yaml", key="symbols_meta")
        for symbol in load_symbol_list("asset/shortlist.yaml"):
            r_col, m_col, l_col = st.columns(3)
            r_col.page_link(
                candle_url(symbol),
                label=symbol.upper(),
                icon=":material/candlestick_chart:",
                help="view chart",
            )
            m_col.page_link(
                tv_url(symbol),
                label="overview",
                icon=":material/link:",
                help=f"view {symbol.upper()} on TradingView",
            )
            sym_meta = _list_dict_lookup(sym_help, "symbol", symbol)
            if sym_meta:
                l_col.caption(sym_meta.get("caption", ""))


main()
