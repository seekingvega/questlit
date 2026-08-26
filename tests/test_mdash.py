"""Tests for the mdash page's building blocks.

Pure tests — no Streamlit runtime is exercised: ``load_symbol_list`` and
``apply_indicators`` both work as plain functions (``st.cache_data`` is a
transparent wrapper outside a Streamlit session).
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import yaml

from questlit.ui.charting import apply_indicators, plot_ohlc
from questlit.ui.data import load_symbol_list

MDASH_YAML = "asset/mdash.yaml"


def test_load_symbol_list_reads_symbols(tmp_path):
    p = tmp_path / "watch.yaml"
    p.write_text("symbols:\n  - spy\n  - xiu.to\n")
    assert load_symbol_list(str(p)) == ["spy", "xiu.to"]


def test_load_symbol_list_missing_key_returns_empty(tmp_path):
    p = tmp_path / "watch.yaml"
    p.write_text("symbols:\n  - spy\n")
    assert load_symbol_list(str(p), key="symbols_meta") == []


def test_load_symbol_list_empty_file(tmp_path):
    p = tmp_path / "empty.yaml"
    p.write_text("")
    assert load_symbol_list(str(p)) == []


def test_mdash_yaml_has_symbols():
    """The watchlist file parses and holds a non-empty, duplicate-free list.

    Content/order is user-editable config, so only the shape is asserted.
    """
    with open(MDASH_YAML) as f:
        data = yaml.safe_load(f)
    symbols = data["symbols"]
    assert symbols and all(isinstance(s, str) for s in symbols)
    assert len(set(symbols)) == len(symbols)


def _ohlcv(n: int = 60) -> pd.DataFrame:
    rng = np.random.default_rng(0)
    close = 100 + rng.normal(0, 1, n).cumsum()
    return pd.DataFrame(
        {
            "start": pd.date_range("2026-01-01", periods=n, freq="D"),
            "open": close + rng.normal(0, 0.2, n),
            "high": close + 1,
            "low": close - 1,
            "close": close,
            "volume": rng.integers(1_000, 10_000, n).astype(float),
        }
    )


def _full_cfg() -> dict:
    return {
        "ma_type": "EMA",
        "ma_periods": [11, 22],
        "do_macd": True,
        "macd_fast": 12,
        "macd_slow": 26,
        "macd_signal": 9,
        "do_rsi": True,
        "rsi_period": 14,
        "rsi_hi": 70,
        "rsi_lo": 30,
        "do_atr": True,
        "atr_use_ema": True,
        "atr_period": 13,
    }


def test_apply_indicators_adds_expected_columns():
    df = apply_indicators(_ohlcv(), _full_cfg())
    for col in ("ema_11", "ema_22", "MACD", "MACD_signal", "MACD_histogram", "RSI", "ATR"):
        assert col in df.columns, f"missing indicator column {col}"


def test_plot_ohlc_volume_row_toggle():
    df = _ohlcv()
    trace_names = lambda fig: [t.name for t in fig.data]
    assert "Volume" in trace_names(plot_ohlc(df, title="t", symbol="SPY"))
    assert "Volume" not in trace_names(
        plot_ohlc(df, title="t", symbol="SPY", show_volume=False)
    )


def test_plot_ohlc_legend_toggle():
    df = _ohlcv()
    assert plot_ohlc(df, title="t", symbol="SPY").layout.showlegend is True
    fig = plot_ohlc(df, title="t", symbol="SPY", show_legend=False)
    assert fig.layout.showlegend is False


def test_plot_ohlc_no_volume_with_indicators():
    df = apply_indicators(_ohlcv(), _full_cfg())
    fig = plot_ohlc(df, title="t", symbol="SPY", show_volume=False)
    names = [t.name for t in fig.data]
    assert "Volume" not in names
    assert "MACD" in names and "RSI" in names and "ATR" in names


def test_apply_indicators_all_off_adds_nothing():
    df = _ohlcv()
    before = set(df.columns)
    apply_indicators(
        df,
        {"ma_type": "EMA", "ma_periods": [], "do_macd": False, "do_rsi": False, "do_atr": False},
    )
    assert set(df.columns) == before
