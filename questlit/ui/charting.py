import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from questlit.ui.ta_utils import add_ATR, add_MACD, add_moving_average, add_RSI

_MKT_STRUCTURE_PERIOD_DICT = {
    "OneDay": 40,  # about 2 months, out of 6
    "OneWeek": 32,  # about 8 months, out of 24
}


# compute volume profile
def get_volume_profile(
    data: pd.DataFrame, base: int = 2, num_bins: int = 20, do_round: bool = False
):
    if do_round:
        df = data[["close", "volume"]].copy()
        # Round to nearest X
        df["Last"] = df["close"].apply(lambda x: round(x, base))
        # Remove the date index
        df = df.set_index("Last")[["volume"]]
        df = df.groupby(["Last"], observed=True).sum()
    else:
        # We bin the prices and sum the volume for each bin
        price_buckets = pd.cut(data["close"], bins=num_bins)
        volume_profile = data.groupby(price_buckets, observed=True)["volume"].sum()
        # Get the midpoint of each price bin for the Y-axis coordinates
        volume_profile.index = [interval.mid for interval in volume_profile.index]
        df = volume_profile
    return df


def add_volume_profile(fig, df: pd.DataFrame):
    """Overlay a horizontal volume-by-price profile on the candle subplot.

    The profile rides on a dedicated overlay x-axis anchored to row 1's price
    y-axis. The overlay axis index is picked dynamically as the first free
    ``xaxisN`` slot above those reserved by ``make_subplots`` so it doesn't
    clobber an existing subplot row's x-axis (e.g. ``xaxis3`` is row 3 when
    the figure has 3 rows).
    """
    my_volume_profile = get_volume_profile(data=df, do_round=False)

    # Find the next free xaxisN slot (xaxis, xaxis2, ... are reserved by make_subplots).
    idx = 2
    while f"xaxis{idx}" in fig.layout:
        idx += 1
    axis_layout_key = f"xaxis{idx}"
    axis_ref = f"x{idx}"

    fig.add_trace(
        go.Bar(
            x=my_volume_profile.values,
            y=my_volume_profile.index,
            orientation="h",
            name="Volume Profile",
            xaxis=axis_ref,
            yaxis="y",
            marker_color="Gold",  # "rgba(100, 150, 250, 0.3)",
            opacity=0.3,
            hoverinfo="x+y",
        )
    )
    # Render the volume-profile bars behind the candles and gridlines.
    fig.data = (fig.data[-1],) + fig.data[:-1]

    fig.update_layout(
        **{
            axis_layout_key: dict(
                overlaying="x",
                side="top",
                showticklabels=False,
                showgrid=False,
                # Stretch range so bars hug the left ~25% of the candle area.
                range=[0, my_volume_profile.max() * 4],
            )
        },
        # Re-assert grid on the candle subplot's primary axes — Plotly's
        # overlay-axis rendering otherwise drops them on the underlying axes.
        xaxis=dict(showgrid=False),
        yaxis=dict(showgrid=True),
    )

    return fig


def get_moving_average_col(df_columns):
    return [
        c for c in df_columns if "_" in c and c.split("_")[0] in ["ema", "sma", "vwap"]
    ]


_EMA_COLORS = ["Violet", "YellowGreen", "Teal", "HotPink", "LimeGreen"]


def plot_moving_averages(fig, df):
    """Overlay pre-computed EMA lines on the candle subplot, one trace per period.

    Pure plotting helper: expects each ``ema_{period}`` column to already
    exist on ``df`` (use ``add_moving_average`` from
    ``questlit.ui.ta_utils``). This decoupling lets callers compute EMAs on
    a wider warm-up window and then slice ``df`` down to the visible range
    before plotting, which keeps early EMA values stable.

    Args:
        fig: A ``plotly.graph_objects.Figure`` whose row=1 is the candlestick.
        df: Candles dataframe with a ``start`` timestamp column and an
            ``ema_{period}`` column for each requested period.
        periods: Iterable of positive int EMA periods to plot. Colors cycle
            through ``_EMA_COLORS`` in order.

    Returns:
        The figure, mutated in place and returned for chaining.
    """
    target_cols = get_moving_average_col(df.columns)
    for i, col in enumerate(target_cols):
        fig.add_trace(
            go.Scatter(
                x=df["start"],
                y=df[col],
                mode="lines",
                name=col,
                line=dict(color=_EMA_COLORS[i % len(_EMA_COLORS)], width=1),
                opacity=0.8,
            ),
            row=1,
            col=1,
        )
    return fig


def add_impulse_trace(
    fig,
    df,
    date_col=None,
    ohlc_col_map={"o": "Open", "h": "High", "l": "Low", "c": "Close"},
    l_rgb_css_color_name=["red", "green", "DodgerBlue"],
):
    """add candlestick trace on top to show impulse system
    ref: https://stackoverflow.com/a/66998861/14285096
    """
    df_green = df[df["impulse"] == 1]
    df_red = df[df["impulse"] == -1]
    df_blue = df[df["impulse"] == 0]

    l_trace_def = [
        {"name": "long or short", "df": df_blue, "color": l_rgb_css_color_name[2]},
        {"name": "long only", "df": df_green, "color": l_rgb_css_color_name[1]},
        {"name": "short only", "df": df_red, "color": l_rgb_css_color_name[0]},
    ]
    for trace in l_trace_def:
        df = trace["df"]
        fig.add_trace(
            go.Candlestick(
                x=df[date_col] if date_col else df.index,
                open=df[ohlc_col_map["o"]],
                high=df[ohlc_col_map["h"]],
                low=df[ohlc_col_map["l"]],
                close=df[ohlc_col_map["c"]],
                name=trace["name"],
                increasing_line_color=trace["color"],
                decreasing_line_color=trace["color"],
            ),
            row=1,
            col=1,
        )
    return fig


def add_ADX_trace(
    fig,
    df,
    ref_row,
    ref_col=1,
    date_col=None,
    line_color_map={"ADX": "Yellow", "+DMI": "DarkOliveGreen", "-DMI": "DarkRed"},
):
    date_serie = df[date_col] if date_col else df.index
    for k, v in line_color_map.items():
        fig.append_trace(
            go.Scatter(x=date_serie, y=df[k], name=k, line={"color": v}),
            row=ref_row,
            col=ref_col,
        )
    return fig


def add_MACD_trace(fig, df, ref_row, ref_col=1, date_col=None, draw_signal_line=True):
    """Plot MACD histogram (always) and MACD/signal lines (optional) on one subplot row.

    Histogram bars are colored green when ``MACD_histogram >= 0`` and red when
    negative — the standard MACD convention. When ``draw_signal_line`` is True,
    the MACD line (Gold), signal line (DarkGrey) and a dashed zero reference
    line (Grey) are overlaid on the same row.

    Args:
        fig: A ``plotly.graph_objects.Figure`` built via ``make_subplots``.
        df: DataFrame with ``MACD``, ``MACD_signal``, ``MACD_histogram`` columns
            (use ``add_MACD`` from ``questlit.ui.ta_utils``).
        ref_row: 1-indexed subplot row to draw on.
        ref_col: 1-indexed subplot column.
        date_col: Column name to use for the x-axis. Defaults to ``df.index``.
        draw_signal_line: If True, overlay the MACD line, signal line and zero
            reference line on top of the histogram.

    Returns:
        The figure, mutated in place and returned for chaining.
    """
    for c in ["MACD", "MACD_histogram", "MACD_signal"]:
        assert c in df.columns, f"required column {c} is missing from input df"

    date_serie = df[date_col] if date_col else df.index
    bar_colors = [
        "MediumSeaGreen" if v >= 0 else "Crimson" for v in df["MACD_histogram"]
    ]

    fig.add_trace(
        go.Bar(
            x=date_serie,
            y=df["MACD_histogram"],
            name="MACD_histogram",
            marker_color=bar_colors,
            opacity=0.6,
        ),
        row=ref_row,
        col=ref_col,
    )

    if draw_signal_line:
        fig.add_trace(
            go.Scatter(
                x=date_serie,
                y=df["MACD"],
                name="MACD",
                line={"color": "Gold", "width": 1.5},
            ),
            row=ref_row,
            col=ref_col,
        )
        fig.add_trace(
            go.Scatter(
                x=date_serie,
                y=df["MACD_signal"],
                name="MACD_signal",
                line={"color": "DarkGrey", "width": 1.5},
            ),
            row=ref_row,
            col=ref_col,
        )
        fig.add_trace(
            go.Scatter(
                x=date_serie,
                y=[0] * len(date_serie),
                name="MACD_0",
                line={"color": "Grey", "width": 1, "dash": "dash"},
                showlegend=False,
                hoverinfo="skip",
            ),
            row=ref_row,
            col=ref_col,
        )
    return fig


def add_RSI_trace(fig, df, ref_row, ref_col=1, date_col=None, hi=70, lo=30):
    """Plot RSI as a line on one subplot row with dotted hi/lo reference lines.

    Args:
        fig: A ``plotly.graph_objects.Figure`` built via ``make_subplots``.
        df: DataFrame with an ``RSI`` column (use ``add_RSI`` from
            ``questlit.ui.ta_utils``).
        ref_row: 1-indexed subplot row to draw on.
        ref_col: 1-indexed subplot column.
        date_col: Column name to use for the x-axis. Defaults to ``df.index``.
        hi: Upper threshold (overbought reference line). Defaults to 70.
        lo: Lower threshold (oversold reference line). Defaults to 30.

    Returns:
        The figure, mutated in place and returned for chaining.
    """
    assert "RSI" in df.columns, "required column RSI is missing from input df"

    date_serie = df[date_col] if date_col else df.index

    fig.add_trace(
        go.Scatter(
            x=date_serie,
            y=df["RSI"],
            mode="lines",
            name="RSI",
            line={"color": "MediumPurple", "width": 1.5},
        ),
        row=ref_row,
        col=ref_col,
    )
    for level, color in ((hi, "Crimson"), (lo, "MediumSeaGreen")):
        fig.add_trace(
            go.Scatter(
                x=date_serie,
                y=[level] * len(date_serie),
                name=f"RSI {level}",
                line={"color": color, "width": 1, "dash": "dot"},
                showlegend=False,
                hoverinfo="skip",
            ),
            row=ref_row,
            col=ref_col,
        )
    return fig


def add_ATR_trace(fig, df, ref_row, ref_col=1, date_col=None):
    """Plot ATR as a single line on one subplot row.

    Args:
        fig: A ``plotly.graph_objects.Figure`` built via ``make_subplots``.
        df: DataFrame with an ``ATR`` column (use ``add_ATR`` from
            ``questlit.ui.ta_utils``).
        ref_row: 1-indexed subplot row to draw on.
        ref_col: 1-indexed subplot column.
        date_col: Column name to use for the x-axis. Defaults to ``df.index``.

    Returns:
        The figure, mutated in place and returned for chaining.
    """
    assert "ATR" in df.columns, "required column ATR is missing from input df"

    date_serie = df[date_col] if date_col else df.index

    fig.add_trace(
        go.Scatter(
            x=date_serie,
            y=df["ATR"],
            mode="lines",
            name="ATR",
            line={"color": "Orange", "width": 1.5},
        ),
        row=ref_row,
        col=ref_col,
    )
    return fig


def add_Scatter(fig, df, target_col, date_col=None, line_color=None):
    date_serie = df[date_col] if date_col else df.index
    fig.append_trace(
        go.Scatter(
            x=date_serie,
            y=df[target_col],
            name=target_col,
            line={"color": line_color} if line_color else None,
        ),
        row=1,
        col=1,
    )
    return fig


def _parse_ema_periods(s: str) -> list[int]:
    """Parse a comma-separated EMA periods string into positive ints.

    Whitespace and empty fragments are ignored. Non-integer fragments are
    silently skipped so a partially-typed input doesn't raise.

    Examples:
        >>> _parse_ema_periods("22, 11")
        [22, 11]
        >>> _parse_ema_periods("")
        []
        >>> _parse_ema_periods("9,,bogus, 21 ")
        [9, 21]
    """
    out: list[int] = []
    for part in s.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            n = int(part)
        except ValueError:
            continue
        if n > 0:
            out.append(n)
    return out


def charting_config(
    interval: str,
    show_macd: bool = True,
    show_rsi: bool = True,
    show_atr: bool = True,
) -> dict:
    """Render the shared Charting config tabs and return the choices as a dict.

    Renders the Averages / Volume / MACD / more tabs (the same block the
    Candles page hosts in its sidebar "Charting" expander) into the current
    Streamlit container — wrap the call in ``with st.sidebar.expander(...)``
    or any other container.

    Args:
        interval: The active candle interval; used to seed the Market
            Structure period default (only offered for intervals in
            ``_MKT_STRUCTURE_PERIOD_DICT``).
        show_macd: If False, hide the MACD tab entirely — ``do_macd`` stays
            False in the returned config.
        show_rsi: If False, hide the RSI controls — ``do_rsi`` stays False.
        show_atr: If False, hide the ATR controls — ``do_atr`` stays False.

    Returns:
        A plain config dict consumed by ``apply_indicators`` / ``plot_ohlc``
        with keys: ``ma_type``, ``ma_periods``, ``do_volume_profile``,
        ``vol_interval``, ``do_macd``, ``macd_fast``, ``macd_slow``,
        ``macd_signal``, ``do_rsi``, ``rsi_period``, ``rsi_hi``, ``rsi_lo``,
        ``do_atr``, ``atr_use_ema``, ``atr_period``, ``mkt_structure_int``.
    """
    cfg: dict = {
        "vol_interval": "OneDay",
        "do_macd": False,
        "macd_fast": 12,
        "macd_slow": 26,
        "macd_signal": 9,
        "do_rsi": False,
        "rsi_period": 14,
        "rsi_hi": 70,
        "rsi_lo": 30,
        "do_atr": False,
        "atr_use_ema": True,
        "atr_period": 13,
        "mkt_structure_int": None,
    }
    labels = ["Averages", "Volume"] + (["MACD"] if show_macd else [])
    labels.append(":material/more:")
    tabs = st.tabs(labels)
    tab_ma, tab_vol, tab_others = tabs[0], tabs[1], tabs[-1]
    tab_macd = tabs[2] if show_macd else None
    with tab_ma:
        cols = st.columns(2)
        cfg["ma_type"] = cols[0].selectbox("Average Type", options=["EMA", "SMA", "VWAP"])
        ma_durations = cols[1].text_input("periods", value="11,22", help="comma separated")
        cfg["ma_periods"] = _parse_ema_periods(ma_durations)
    with tab_vol:
        cfg["do_volume_profile"] = st.toggle("Volume Profile", value=False)
        if cfg["do_volume_profile"]:
            cfg["vol_interval"] = st.selectbox(
                "Volume Profile Interval",
                options=[
                    "OneDay",
                    "FourHours",
                    "TwoHours",
                    "OneHour",
                    "HalfHour",
                ],
                index=0,
                help=(
                    "you can use more gradular interval to compute volume profile\n\n"
                    "but note that only `FourHours` and `TwoHours` have tested to work"
                    "and you would have about 3-month of data."
                ),
            )
    if show_macd:
        with tab_macd:
            cfg["do_macd"] = st.toggle("MACD", value=True)
            if cfg["do_macd"]:
                macd_cols = st.columns(3)
                cfg["macd_fast"] = macd_cols[0].number_input(
                    "fast", value=12, min_value=1, step=1
                )
                cfg["macd_slow"] = macd_cols[1].number_input(
                    "slow", value=26, min_value=1, step=1
                )
                cfg["macd_signal"] = macd_cols[2].number_input(
                    "signal", value=9, min_value=1, step=1
                )
    with tab_others:
        if show_rsi:
            cfg["do_rsi"] = st.toggle("RSI", value=False)
            if cfg["do_rsi"]:
                rsi_cols = st.columns(3)
                cfg["rsi_period"] = rsi_cols[0].number_input(
                    "RSI period", value=14, min_value=2, step=1
                )
                cfg["rsi_hi"] = rsi_cols[1].number_input(
                    "hi", value=70, min_value=1, max_value=100, step=1
                )
                cfg["rsi_lo"] = rsi_cols[2].number_input(
                    "lo", value=30, min_value=0, max_value=99, step=1
                )
            st.divider()
        if show_atr:
            cols = st.columns(2)
            cfg["do_atr"] = cols[0].toggle("ATR", value=True)
            if cfg["do_atr"]:
                cfg["atr_use_ema"] = cols[1].toggle(
                    "use EMA", value=True, help="use EMA to average True Range?"
                )
                cfg["atr_period"] = st.number_input(
                    "ATR period", value=13, min_value=2, step=1, help="ATR period"
                )
            st.divider()
        if interval in _MKT_STRUCTURE_PERIOD_DICT:
            cfg["mkt_structure_int"] = st.number_input(
                "Market Structure Period",
                value=_MKT_STRUCTURE_PERIOD_DICT[interval],
                help="used to set the sliding window for computing period highs and lows",
            )
    return cfg


def apply_indicators(df: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Add the indicator columns selected in ``cfg`` to a candles dataframe.

    Delegates to the ``questlit.ui.ta_utils`` helpers (``add_moving_average``,
    ``add_MACD``, ``add_RSI``, ``add_ATR``). Call this on the full warm-up
    window before slicing to the visible range so early bars have stable
    values.

    Args:
        df: Candles dataframe with ``open/high/low/close/volume`` columns.
        cfg: Config dict from ``charting_config``.

    Returns:
        ``df``, mutated in place and returned for chaining.
    """
    for period in cfg.get("ma_periods", []):
        add_moving_average(
            df, period, type=cfg["ma_type"].lower(), price_col="close", vol_col="volume"
        )
    if cfg.get("do_macd"):
        add_MACD(
            df,
            fast=int(cfg["macd_fast"]),
            slow=int(cfg["macd_slow"]),
            signal=int(cfg["macd_signal"]),
            price_col="close",
        )
    if cfg.get("do_rsi"):
        add_RSI(df, n=int(cfg["rsi_period"]), price_col="close")
    if cfg.get("do_atr"):
        add_ATR(
            df,
            period=int(cfg["atr_period"]),
            use_ema=cfg["atr_use_ema"],
            high_col="high",
            low_col="low",
            close_col="close",
            channel_dict=None,
            return_TR=False,
        )
    return df


def plot_ohlc(
    df: pd.DataFrame,
    title: str,
    symbol: str,
    rsi_hi: int = 70,
    rsi_lo: int = 30,
    height_scale: float = 1.0,
    show_volume: bool = True,
    show_legend: bool = True,
):
    """Build the standard candlestick + volume (+MACD/RSI/ATR) figure.

    Subplot rows are added dynamically for whichever indicator columns exist
    on ``df`` (``MACD*``, ``RSI``, ``ATR`` — see ``apply_indicators``), with
    row heights and total figure height adjusted to the row count.

    Args:
        df: Candles dataframe with a ``start`` timestamp column, OHLCV
            columns, and any pre-computed indicator columns.
        title: Figure title.
        symbol: Trace name for the candlestick series.
        rsi_hi: RSI overbought reference line.
        rsi_lo: RSI oversold reference line.
        height_scale: Multiplier on the figure height — use < 1 for compact
            grid cells (e.g. the mdash page uses ~0.6).
        show_volume: If False, omit the volume subplot row — indicator rows
            (if any) start right below the candle row.
        show_legend: If False, hide the figure legend (useful for compact
            grid cells).

    Returns:
        A ``plotly.graph_objects.Figure``.
    """
    has_macd = all(c in df.columns for c in ("MACD", "MACD_signal", "MACD_histogram"))
    has_rsi = "RSI" in df.columns
    has_atr = "ATR" in df.columns

    n_extra = sum([has_macd, has_rsi, has_atr])
    total_rows = 1 + int(show_volume) + n_extra
    if total_rows == 1:
        row_heights, height = [1.0], 550
    elif total_rows == 2:
        row_heights, height = [0.75, 0.25], 700
    elif total_rows == 3:
        row_heights, height = [0.6, 0.2, 0.2], 900
    elif total_rows == 4:
        row_heights, height = [0.5, 0.18, 0.16, 0.16], 1050
    else:  # 5 rows
        row_heights, height = [0.44, 0.16, 0.14, 0.13, 0.13], 1200

    fig = make_subplots(
        rows=total_rows,
        cols=1,
        shared_xaxes=True,
        row_heights=row_heights,
        vertical_spacing=0.03,
    )
    plot_moving_averages(
        fig, df
    )  # plotting averages first to make sure candles are in front
    fig.add_trace(
        go.Candlestick(
            x=df["start"],
            open=df["open"],
            high=df["high"],
            low=df["low"],
            close=df["close"],
            name=symbol,
        ),
        row=1,
        col=1,
    )
    if show_volume:
        fig.add_trace(
            go.Bar(
                x=df["start"],
                y=df["volume"],
                name="Volume",
                showlegend=False,
                marker_color="MediumPurple",  # "#636efa",
            ),
            row=2,
            col=1,
        )
    next_row = 2 + int(show_volume)
    if has_macd:
        add_MACD_trace(
            fig, df, ref_row=next_row, date_col="start", draw_signal_line=True
        )
        fig.update_yaxes(title_text="MACD", row=next_row, col=1)
        next_row += 1
    if has_rsi:
        add_RSI_trace(fig, df, ref_row=next_row, date_col="start", hi=rsi_hi, lo=rsi_lo)
        fig.update_yaxes(title_text="RSI", row=next_row, col=1, range=[0, 100])
        next_row += 1
    if has_atr:
        add_ATR_trace(fig, df, ref_row=next_row, date_col="start")
        fig.update_yaxes(title_text="ATR", row=next_row, col=1)
        next_row += 1
    fig.update_layout(
        title=title,
        height=int(height * height_scale),
        margin=dict(l=10, r=10, t=50, b=10),
        xaxis_rangeslider_visible=False,
        showlegend=show_legend,
    )
    return fig


def add_Scatter_Event(
    fig,
    df,
    target_col,
    anchor_col,
    textposition="top center",
    fontsize=None,
    marker_symbol=None,
    event_label=None,
    date_col=None,
):
    """add non-zero points in target_col as events to the main chart"""
    df_ = df[df[target_col] != 0].copy()
    date_serie = df_[date_col] if date_col else df_.index

    if event_label:  # ensure it is the right size
        event_label = (
            event_label
            if type(event_label) == list
            else [event_label for i in range(len(date_serie))]
        )

    # for marker styling see: https://plotly.com/python/marker-style/

    fig.append_trace(
        go.Scatter(
            x=date_serie,
            y=df_[anchor_col],
            mode="markers+text",
            name=target_col,
            marker_symbol=marker_symbol,
            textposition=textposition,
            textfont_size=fontsize,
            text=event_label if event_label else df_[target_col],
        ),
        row=1,
        col=1,
    )
    return fig
