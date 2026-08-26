"""mdash (market-dashboard) page: a grid of OHLCV candle charts.

Symbols come from ``asset/mdash.yaml``. One shared indicator config (the same
Charting expander as the Candles page) applies to every chart in the grid.
"""

from __future__ import annotations

from datetime import timedelta
from urllib.parse import urlencode

import pandas as pd
import streamlit as st

from questlit.ui.charting import (
    add_volume_profile,
    apply_indicators,
    charting_config,
    plot_ohlc,
)
from questlit.ui.controls import _parse_range
from questlit.ui.data import load_candles, load_symbol_info, load_symbol_list
from questlit.ui.ta_utils import market_classification

_INTERVALS = ["OneMinute", "FiveMinutes", "OneHour", "OneDay", "OneWeek"]
_SYMBOLS_YAML = "asset/mdash.yaml"
_MKTS_BADGE_DICT = {
    "trending-up": ":green-badge[:material/trending_up: ]",
    "rangebound": ":blue-badge[:material/trending_flat:]",
    "trending-down": ":red-badge[:material/trending_down: ]",
}


def _candles_url(symbol: str, interval: str, range_str: str, end) -> str:
    """Build a deep link to the Candles page for ``symbol``.

    Takes the current page URL, strips this page's ``mdash`` slug, and swaps
    in ``candles`` plus the query params the Candles page binds
    (``symbol`` / ``interval`` / ``range`` / ``end``).
    """
    base = st.context.url.split("?")[0].split("#")[0].rstrip("/")
    if base.endswith("/mdash"):
        base = base[: -len("/mdash")]
    qs = urlencode(
        {
            "symbol": symbol.upper(),
            "interval": interval,
            "range": range_str,
            "end": str(end),
        }
    )
    return f"{base}/candles?{qs}"


def _render_symbol_cell(cell, symbol, start_ts, end_ts, interval, cfg, range_str, end):
    """Render one symbol's compact candle chart (plus captions) into ``cell``."""
    with cell:
        try:
            # extra warm-up window so averaging indicators (e.g. EMA) are stable
            candles = load_candles(
                symbol,
                start_time=start_ts - timedelta(weeks=15),
                end_time=end_ts + pd.Timedelta(days=1),
                interval=interval,
            )
        except ValueError as exc:
            st.warning(f"{symbol.upper()}: {exc}")
            return
        if not candles:
            st.info(f"No candles returned for {symbol.upper()} in this range.")
            return

        df = pd.DataFrame(candles)
        df["start"] = (
            pd.to_datetime(df["start"], utc=True)
            .dt.tz_convert("America/New_York")
            .dt.tz_localize(None)
        )  # parse as UTC (handles mixed DST offsets), shift to ET wall-clock, then drop tz
        apply_indicators(df, cfg)
        df = df[df["start"] > pd.Timestamp(start_ts)]  # remove warm-up window

        info = load_symbol_info(symbol.upper()) or {}
        desc = info.get("description") or symbol.upper()
        exch = info.get("listingExchange")
        title = f"{desc} ({exch})" if exch else desc
        fig = plot_ohlc(
            df,
            title=title,
            symbol=symbol.upper(),
            rsi_hi=int(cfg["rsi_hi"]),
            rsi_lo=int(cfg["rsi_lo"]),
            height_scale=0.6,
            show_volume=False,
            show_legend=False,
        )
        if cfg["do_volume_profile"]:
            v_candles = load_candles(
                symbol,
                start_time=start_ts,
                end_time=end_ts + pd.Timedelta(days=1),
                interval=cfg["vol_interval"],
            )
            if v_candles:
                _df = pd.DataFrame(v_candles)
                _df["start"] = pd.to_datetime(_df["start"])
                fig = add_volume_profile(fig, _df)

        caption = f"open [{symbol.upper()}]({_candles_url(symbol, interval, range_str, end)}) in Candles"
        mkt_structure_int = cfg["mkt_structure_int"]
        if mkt_structure_int and len(df) > mkt_structure_int:
            str_mkts = market_classification(df, mkt_structure_int)
            caption = f"{_MKTS_BADGE_DICT[str_mkts]} {caption}"
        st.markdown(caption)

        st.plotly_chart(
            fig,
            width="stretch",
            key=f"mdash_{symbol}",
            config={
                "toImageButtonOptions": {
                    "filename": f"{symbol.upper()}-{interval}-{range_str}"
                }
            },
        )


def main() -> None:
    st.set_page_config(layout="wide", initial_sidebar_state="collapsed")

    with st.sidebar:
        n_cols = st.slider("Columns", min_value=2, max_value=6, value=4)
        charting_config_container = st.expander("Charting", icon=":material/settings:")

    cols = st.columns([1, 1, 2, 2])
    interval = cols[0].selectbox(
        "Interval", _INTERVALS, index=3, key="interval", bind="query-params"
    )
    range_str = cols[1].text_input(
        "Range", value="3m", key="range", bind="query-params"
    )
    end = cols[2].date_input(
        "End",
        value=pd.Timestamp.now().date(),
        key="end",
        bind="query-params",
        max_value=pd.Timestamp.now().date(),
    )

    end_ts = pd.Timestamp(end, hour=23, minute=59, second=59)
    start_ts = _parse_range(range_str, end_ts)
    if start_ts is None:
        cols[3].date_input("Start", value=end, disabled=True)
        st.error(
            f"Cannot parse range {range_str!r}. "
            "Use formats like '7d', '2w', '6m', '1y'."
        )
        return
    cols[3].date_input("Start", value=start_ts.date(), disabled=True)

    with charting_config_container:
        cfg = charting_config(interval, show_macd=False, show_rsi=False, show_atr=False)

    symbols = load_symbol_list(_SYMBOLS_YAML)
    if not symbols:
        st.info(f"No symbols found in `{_SYMBOLS_YAML}` — add some under `symbols:`.")
        return

    grid = st.columns(n_cols)
    for i, symbol in enumerate(symbols):
        _render_symbol_cell(
            grid[i % n_cols],
            symbol.upper(),
            start_ts,
            end_ts,
            interval,
            cfg,
            range_str,
            end,
        )


main()
