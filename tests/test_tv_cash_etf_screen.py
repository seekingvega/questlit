"""Tests for the cash-ETF screen.

Pure tests — no network. ``scan_cash_universe``, ``_questrade_lookup`` and
``main`` are deliberately not exercised; everything under test transforms data
that has already been fetched, and the broker lookup is injected as a dict.
"""

from __future__ import annotations

import doctest

import pandas as pd
import pytest

from scripts import tv_cash_etf_screen as tvc
from scripts.tv_cash_etf_screen import (
    MAX_DRIFT_HAIRCUT,
    annotate_scan,
    apply_native_amounts,
    classify_cash_fund,
    distribution_yield,
    drift_yield,
    fx_exposure,
    gate_universe,
    infer_frequency,
    merge_listings,
    preferred_qt_symbol,
    range52_adj,
    rank_rows,
    yield_basis,
)
from scripts.tv_dividend_calendar import exclude_symbol_patterns

DAY = 86400
NOW = 1_793_000_000


def test_doctests() -> None:
    """The module's doctests double as the spec for its pure helpers."""
    results = doctest.testmod(tvc, verbose=False)
    assert results.failed == 0, f"{results.failed} doctest(s) failed"


# --- classification ---------------------------------------------------------


@pytest.mark.parametrize(
    ("description", "expected"),
    [
        ("Global X High Interest Savings ETF Trust Units A", "hisa"),
        ("Purpose US Cash Fund", "hisa"),
        ("Global X Cash Maximizer Corporate Class ETF", "hisa"),
        ("BMO Money Market Fund Trust Units Series -ETF-", "mmf"),
        # "cash management" is a money-market fund in practice: mmf wins over hisa.
        ("TD Cash Management ETF", "mmf"),
        ("Global X 0-3 Month T-Bill ETF", "tbill"),
        ("Harvest Canadian T-Bill ETF Class A Trust Unit A", "tbill"),
        ("Global X US Treasury 0-3 Month ETF HKD Counter", "tbill"),
        ("BMO Ultra Short-Term Bond ETF", "ultra-short"),
        ("Global X Active Ultra-Short Term Investment Grade Bond ETF", "ultra-short"),
        ("iShares DEX Floating Rate Note Index Fund", "floating-rate"),
        ("BMO Floating Rate High Yield ETF", "floating-rate"),
        ("CSOP FTSE US Treasury 20+ Years Index ETF", "other"),
        ("BMO Short Provincial Bond Index ETF", "other"),
        ("TD Target 2027 Investment Grade Bond ETF", "other"),
        ("global x HIGH INTEREST savings etf", "hisa"),
        (None, "other"),
    ],
)
def test_classify_cash_fund(description, expected: str) -> None:
    assert classify_cash_fund(description) == expected


@pytest.mark.parametrize(
    ("description", "currency", "expected"),
    [
        ("Global X USD Money Market ETF", "HKD", "fx:USD"),
        ("CSOP USD Money Market ETF HKD", "HKD", "fx:USD"),
        ("CSOP USD Money Market ETF HKD", "USD", ""),
        ("ChinaAMC RMB Money Market ETF HKD Counter", "HKD", "fx:CNY"),
        ("ChinaAMC RMB Money Market ETF HKD Counter", "CNY", ""),
        ("BMO USD Cash Management ETF", "CAD", "fx:USD"),
        ("Hamilton U.S. T-Bill YIELD MAXIMIZER ETF Trust Unit Hedged", "CAD", ""),
        ("US High Interest Savings Account Fund ETF -Unhedged-", "USD", ""),
        ("Global X High Interest Savings ETF Trust Units A", "CAD", ""),
        ("Global X Cash Maximizer Corporate Class ETF", "CAD", ""),
        (None, "CAD", ""),
        ("Global X USD Money Market ETF", None, ""),
    ],
)
def test_fx_exposure(description, currency, expected: str) -> None:
    assert fx_exposure(description, currency) == expected


# --- yield derivation --------------------------------------------------------


@pytest.mark.parametrize(
    ("gap_days", "expected"),
    [(30, 12), (28, 12), (45, 12), (91, 4), (182, 2), (365, 1), (0, 12), (-30, 12), (50, 12)],
)
def test_infer_frequency_bands(gap_days: int, expected: int) -> None:
    assert infer_frequency(NOW, NOW + gap_days * DAY) == expected


@pytest.mark.parametrize(
    ("ttm", "amount", "close", "expected"),
    [
        (3.875, 0.5, 55.48, 4),  # HKEX:3440 — quarterly, no upcoming ex-date
        (2.01, 0.084, 50.08, 12),  # CASH — monthly
        (3.667, 32.16, 3979.05, 4),  # HKEX:3077
        (1.0, 0.5, 100.0, 2),
        (0.5, 0.5, 100.0, 1),
        (39.0, 0.1, 50.0, None),  # a collapsing payer, not a frequency
        (None, 0.5, 55.48, None),
        (2.0, 0, 50.0, None),
        (2.0, 0.1, None, None),
    ],
)
def test_implied_frequency(ttm, amount, close, expected) -> None:
    assert tvc.implied_frequency(ttm, amount, close) == expected


def test_infer_frequency_missing_dates_fall_back_to_default() -> None:
    assert infer_frequency(None, NOW) == 12
    assert infer_frequency(NOW, None) == 12
    assert infer_frequency(float("nan"), NOW, default=4) == 4


@pytest.mark.parametrize(
    ("amount", "ex_recent", "perf", "fx", "expected"),
    [
        (0.087, NOW - 30 * DAY, 0.3, False, "dist"),
        (0.087, NOW - 30 * DAY, 0.3, True, "dist?"),
        (0.087, None, 0.3, False, "dist"),
        # A distribution 500 days old is a fund that stopped paying.
        (0.087, NOW - 500 * DAY, 0.3, False, "drift"),
        (None, None, 0.3, False, "drift"),
        (0.0, None, 0.3, False, "drift"),
        (None, None, None, False, "n/a"),
        (0.0, None, None, True, "n/a"),
    ],
)
def test_yield_basis(amount, ex_recent, perf, fx: bool, expected: str) -> None:
    assert yield_basis(amount, ex_recent, perf, as_of_s=NOW, fx_mismatch=fx) == expected


def test_distribution_yield_matches_questrade_quote() -> None:
    """PSU.U on 2026-10-28: 0.3119 USD monthly against a 100.305 close."""
    assert distribution_yield(0.3119, 100.305, 12) == pytest.approx(3.731, abs=1e-3)
    assert distribution_yield(0.1, 0, 12) is None
    assert distribution_yield(0.1, None, 12) is None
    assert distribution_yield(None, 50, 12) is None


@pytest.mark.parametrize(
    ("perf", "months", "expected"),
    [(0.6, 3, 2.422), (0.2, 1, 2.427), (1.2, 6, 2.414), (0.0, 3, 0.0), (-0.5, 3, -1.985)],
)
def test_drift_yield_compounds_over_the_window(perf: float, months: int, expected: float) -> None:
    assert drift_yield(perf, months) == pytest.approx(expected, abs=1e-3)


def test_drift_yield_missing_perf() -> None:
    assert drift_yield(None) is None
    assert drift_yield(float("nan")) is None


# --- universe gate -----------------------------------------------------------


def test_range52_adj_haircut_applies_only_when_accumulating() -> None:
    # HSAV-like: an accumulating fund's drift is not volatility.
    assert range52_adj(2.33, 2.0, accumulating=True) == pytest.approx(0.33)
    # XSB-like regression guard: a distributing short-bond ETF with a +2% year
    # must keep its raw range, or a falling-rate year admits the whole cohort.
    assert range52_adj(2.9, 2.0, accumulating=False) == pytest.approx(2.9)
    assert range52_adj(2.33, -1.0, accumulating=True) == pytest.approx(2.33)
    assert range52_adj(1.0, 3.0, accumulating=True) == 0.0
    assert range52_adj(None, 1.0, accumulating=True) is None


def test_range52_adj_haircut_is_capped() -> None:
    """A leveraged oil ETF is accumulating too; +247% must not erase a 76% range."""
    assert range52_adj(76.3, 247.0, accumulating=True) == pytest.approx(76.3 - MAX_DRIFT_HAIRCUT)


def _gate_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "symbol": [
                "TSX:CBIL",  # named, tight
                "TSX:XSB",  # short bond: unnamed, wide -> dropped
                "TSX:DLR.U",  # currency ETF: unnamed, range 1.68 -> dropped
                "TSX:NEWC",  # unnamed but tight -> kept as 'other'
                "TSX:HSAV",  # accumulating hisa, tight after haircut
                "TSX:HOU",  # leveraged: unnamed, huge ATR -> dropped
                "TSX:HBIL",  # named T-bill with an options overlay: kept, flagged
                "TSX:ZUCM",  # named, but ATR too wide (FX in the units) -> dropped
                "NEO:CASH.L",  # named, no ATR reported -> kept
                "TSX:NOATR",  # unnamed, no ATR -> dropped
                "HKEX:3137",  # named, fx-exposed -> kept, flagged
            ],
            "class": [
                "tbill", "other", "other", "other", "hisa", "other",
                "tbill", "mmf", "hisa", "other", "mmf",
            ],
            "atr%": [0.027, 0.236, 0.114, 0.05, 0.095, 5.3, 0.198, 0.375, None, None, 0.113],
            "range52_adj": [0.34, 2.9, 1.68, 0.4, 0.33, 68.3, 6.3, 6.6, 0.0, 0.2, 0.0],
            "fx_note": ["", "", "", "", "", "", "", "fx:USD", "", "", "fx:USD"],
        }
    )


def test_gate_universe_keeps_named_or_tight_rows_under_the_atr_cap() -> None:
    out = gate_universe(_gate_frame(), 1.5)
    assert out["symbol"].tolist() == [
        "TSX:CBIL", "TSX:NEWC", "TSX:HSAV", "TSX:HBIL", "NEO:CASH.L", "HKEX:3137",
    ]


def test_gate_universe_flags() -> None:
    out = gate_universe(_gate_frame(), 1.5).set_index("symbol")["flags"]
    assert out["TSX:CBIL"] == ""
    assert out["TSX:NEWC"] == ""
    assert out["TSX:HBIL"] == "wide-range"
    assert out["HKEX:3137"] == "fx:USD"


def test_gate_universe_joins_multiple_flags() -> None:
    df = pd.DataFrame(
        {
            "symbol": ["HKEX:83161"],
            "class": ["mmf"],
            "atr%": [0.072],
            "range52_adj": [6.8],
            "fx_note": ["fx:CNY"],
        }
    )
    assert gate_universe(df, 1.5)["flags"].tolist() == ["wide-range,fx:CNY"]


def test_gate_universe_without_fx_column_and_empty_frame() -> None:
    df = pd.DataFrame(
        {"symbol": ["TSX:CASH"], "class": ["hisa"], "atr%": [0.03], "range52_adj": [0.3]}
    )
    assert gate_universe(df, 1.5)["flags"].tolist() == [""]
    empty = gate_universe(pd.DataFrame(), 1.5)
    assert empty.empty and "flags" in empty.columns


# --- listing merge -----------------------------------------------------------


def test_merge_listings_sums_volume_and_keeps_the_busier_listing() -> None:
    df = pd.DataFrame(
        {
            "symbol": ["NEO:PSA", "TSX:PSA", "NEO:PSU.U"],
            "name": ["PSA", "PSA", "PSU.U"],
            "avg_dollar_traded_10d": [8_400_000.0, 4_800_000.0, 4_800_000.0],
        }
    )
    out = merge_listings(df)
    psa = out[out["name"] == "PSA"].iloc[0]
    assert psa["symbol"] == "NEO:PSA"  # NEO had more volume ...
    assert psa["qt_symbol"] == "PSA.TO"  # ... but Questrade only knows .TO
    assert psa["listings"] == 2
    assert psa["avg_dollar_traded_10d"] == pytest.approx(13_200_000.0)
    # PSA and PSU.U share a prefix, not a ticker: never merged.
    assert out["name"].tolist() == ["PSA", "PSU.U"]
    assert out[out["name"] == "PSU.U"]["listings"].iloc[0] == 1


def test_merge_listings_tsx_listing_wins_on_volume() -> None:
    df = pd.DataFrame(
        {
            "symbol": ["TSX:CASH", "NEO:CASH"],
            "name": ["CASH", "CASH"],
            "avg_dollar_traded_10d": [16_390_000.0, 550_000.0],
        }
    )
    out = merge_listings(df)
    assert out["symbol"].tolist() == ["TSX:CASH"]
    assert out["qt_symbol"].tolist() == ["CASH.TO"]


def test_merge_listings_neo_only_maps_to_to_suffix() -> None:
    df = pd.DataFrame(
        {"symbol": ["NEO:HISA"], "name": ["HISA"], "avg_dollar_traded_10d": [5.0e6]}
    )
    assert merge_listings(df)["qt_symbol"].tolist() == ["HISA.TO"]


def test_merge_listings_nan_volume_on_one_listing() -> None:
    df = pd.DataFrame(
        {
            "symbol": ["TSX:X", "NEO:X"],
            "name": ["X", "X"],
            "avg_dollar_traded_10d": [1000.0, None],
        }
    )
    out = merge_listings(df)
    assert out["avg_dollar_traded_10d"].tolist() == [1000.0]
    assert out["symbol"].tolist() == ["TSX:X"]
    assert out["listings"].tolist() == [2]


def test_merge_listings_tie_break_is_deterministic() -> None:
    df = pd.DataFrame(
        {
            "symbol": ["TSX:X", "NEO:X"],
            "name": ["X", "X"],
            "avg_dollar_traded_10d": [1000.0, 1000.0],
        }
    )
    assert merge_listings(df)["symbol"].tolist() == ["NEO:X"]
    assert merge_listings(df.iloc[::-1].reset_index(drop=True))["symbol"].tolist() == ["NEO:X"]


def test_merge_listings_does_not_mutate_caller_and_handles_empty() -> None:
    df = pd.DataFrame(
        {"symbol": ["TSX:X", "NEO:X"], "name": ["X", "X"], "avg_dollar_traded_10d": [1.0, 2.0]}
    )
    before = df.copy()
    merge_listings(df)
    pd.testing.assert_frame_equal(df, before)
    empty = merge_listings(pd.DataFrame())
    assert empty.empty and "listings" in empty.columns and "qt_symbol" in empty.columns


@pytest.mark.parametrize(
    ("symbols", "expected"),
    [
        (["NEO:CASH", "TSX:CASH"], "CASH.TO"),
        (["NEO:HISA"], "HISA.TO"),
        (["TSXV:ORC.B"], "ORC.B.VN"),
        (["CSE:XYZ"], "XYZ.CN"),
    ],
)
def test_preferred_qt_symbol(symbols: list[str], expected: str) -> None:
    assert preferred_qt_symbol(symbols) == expected


# --- annotation end-to-end ---------------------------------------------------


def _scan_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "symbol": ["TSX:CASH", "NEO:PSU.U", "TSX:HSAV", "TSX:YOUNG"],
            "name": ["CASH", "PSU.U", "HSAV", "YOUNG"],
            "description": [
                "Global X High Interest Savings ETF Trust Units A",
                "Purpose US Cash Fund",
                "Global X Cash Maximizer Corporate Class ETF",
                "Brand New Money Market ETF",
            ],
            "currency": ["CAD", "USD", "CAD", "CAD"],
            "close": [50.085, 100.29, 118.71, 50.0],
            "ATR": [0.0134, 0.0304, 0.113, 0.01],
            "aum": [6.6e9, 1.05e9, 1.9e9, None],
            "average_volume_10d_calc": [327257.0, 47959.0, 24650.0, 100.0],
            "dividends_yield": [2.01, None, None, None],
            "dividend_amount_recent": [0.087, 0.438, None, None],
            "dividend_ex_date_recent": [NOW - 30 * DAY, NOW - 30 * DAY, None, None],
            "dividend_ex_date_upcoming": [NOW, None, None, None],
            "price_52_week_high": [50.10, 100.34, 118.92, 50.0],
            "price_52_week_low": [49.96, 100.00, 116.15, 50.0],
            "Perf.Y": [0.01, -0.06, 2.0, None],
            "Perf.1M": [0.05, 0.3, 0.2, None],
            "Perf.3M": [0.15, 0.9, 0.35, None],
            "Perf.6M": [0.6, 1.5, 0.8, None],
        }
    )


def test_annotate_scan_end_to_end() -> None:
    out = annotate_scan(_scan_frame(), country="ca", as_of_s=NOW).set_index("symbol")
    assert out["class"].tolist() == ["hisa", "hisa", "hisa", "mmf"]
    # CAD distributing fund.
    assert out.loc["TSX:CASH", "yield_basis"] == "dist"
    assert out.loc["TSX:CASH", "fwd_yield"] == pytest.approx(0.087 * 12 / 50.085 * 100)
    assert out.loc["TSX:CASH", "freq"] == 12
    assert out.loc["TSX:CASH", "atr%"] == pytest.approx(0.0134 / 50.085 * 100)
    assert out.loc["TSX:CASH", "range52"] == pytest.approx((50.10 - 49.96) / 50.085 * 100)
    assert out.loc["TSX:CASH", "aum_m"] == pytest.approx(6600.0)
    # USD-listed: TradingView's amount is in CAD, so the basis is suspect until
    # the broker's native amount replaces it.
    assert pd.isna(out.loc["NEO:PSU.U", "dividends_yield"])
    assert out.loc["NEO:PSU.U", "yield_basis"] == "dist?"
    assert out.loc["NEO:PSU.U", "fwd_yield"] == pytest.approx(0.438 * 12 / 100.29 * 100)
    # Accumulating: no distribution, yield from drift, range haircut applied.
    assert out.loc["TSX:HSAV", "yield_basis"] == "drift"
    assert out.loc["TSX:HSAV", "fwd_yield"] == pytest.approx(drift_yield(0.35, 3))
    assert out.loc["TSX:HSAV", "range52_adj"] == pytest.approx(
        (118.92 - 116.15) / 118.71 * 100 - 2.0
    )
    # Too young for a 3M return: n/a, not an exception.
    assert out.loc["TSX:YOUNG", "yield_basis"] == "n/a"
    assert pd.isna(out.loc["TSX:YOUNG", "fwd_yield"])


def test_annotate_scan_drift_window_changes_only_drift_rows() -> None:
    base = annotate_scan(_scan_frame(), as_of_s=NOW).set_index("symbol")
    one = annotate_scan(_scan_frame(), drift_window="1M", as_of_s=NOW).set_index("symbol")
    assert one.loc["TSX:HSAV", "fwd_yield"] == pytest.approx(drift_yield(0.2, 1))
    assert one.loc["TSX:CASH", "fwd_yield"] == base.loc["TSX:CASH", "fwd_yield"]
    with pytest.raises(ValueError):
        annotate_scan(_scan_frame(), drift_window="2M")


def test_annotate_scan_hk_marks_non_hkd_distributions_suspect() -> None:
    df = pd.DataFrame(
        {
            "symbol": ["HKEX:9440", "HKEX:3440"],
            "description": ["Global X US Treasury 0-3 Month ETF", "Global X US Treasury 0-3 Month ETF HKD Counter"],
            "currency": ["USD", "HKD"],
            "close": [7.06, 55.48],
            "ATR": [0.022, 0.147],
            "average_volume_10d_calc": [2970.0, 105170.0],
            "dividends_yield": [3.88, 3.875],
            "dividend_amount_recent": [0.5, 0.5],
            "dividend_ex_date_recent": [NOW - 60 * DAY, NOW - 60 * DAY],
            "price_52_week_high": [7.17, 56.5],
            "price_52_week_low": [6.915, 54.2],
            "Perf.Y": [0.57, 1.39],
            "Perf.3M": [0.36, 0.33],
        }
    )
    out = annotate_scan(df, country="hk", as_of_s=NOW).set_index("symbol")
    assert out.loc["HKEX:9440", "yield_basis"] == "dist?"
    assert out.loc["HKEX:3440", "yield_basis"] == "dist"
    assert out.loc["HKEX:3440", "fx_note"] == "fx:USD"
    # No upcoming ex-date, but the trailing yield says four cheques a year.
    assert out.loc["HKEX:3440", "freq"] == 4
    assert out.loc["HKEX:3440", "fwd_yield"] == pytest.approx(0.5 * 4 / 55.48 * 100)


def test_annotate_scan_does_not_mutate_caller() -> None:
    df = _scan_frame()
    before = list(df.columns)
    annotate_scan(df, as_of_s=NOW)
    assert list(df.columns) == before


# --- broker amounts ----------------------------------------------------------


def test_apply_native_amounts_replaces_fx_contaminated_amount() -> None:
    df = pd.DataFrame(
        {
            "qt_symbol": ["PSU.U.TO", "CASH.TO", "HSAV.TO", "ZZZ.TO"],
            "close": [100.305, 50.085, 118.71, 50.0],
            "dividend_amount_recent": [0.438, 0.087, None, 0.1],
            "freq": [12, 12, 12, 12],
            "Perf.3M": [0.1, 0.15, 0.35, 0.1],
            "yield_basis": ["dist?", "dist", "drift", "dist?"],
            "fwd_yield": [5.24, 2.08, 1.41, 2.4],
        }
    )
    book = {"PSU.U.TO": {"dividend": 0.3119}, "CASH.TO": {"dividend": 0.084}}
    out, misses = apply_native_amounts(df, book.get)
    assert out["yield_basis"].tolist() == ["dist", "dist", "drift", "dist?"]
    assert out["amount_src"].tolist() == ["questrade", "questrade", "", "tradingview"]
    assert out["fwd_yield"].tolist()[:2] == pytest.approx(
        [0.3119 * 12 / 100.305 * 100, 0.084 * 12 / 50.085 * 100]
    )
    assert out["fwd_yield"][2] == pytest.approx(1.41)  # drift row untouched
    assert misses == 1
    assert df["yield_basis"].tolist() == ["dist?", "dist", "drift", "dist?"]  # caller intact


def test_apply_native_amounts_ignores_zero_and_missing_dividends() -> None:
    df = pd.DataFrame(
        {
            "qt_symbol": ["A.TO", "B.TO"],
            "close": [50.0, 50.0],
            "dividend_amount_recent": [0.1, 0.1],
            "freq": [12, 12],
            "Perf.3M": [0.1, 0.1],
            "yield_basis": ["dist", "dist"],
            "fwd_yield": [2.4, 2.4],
        }
    )
    out, misses = apply_native_amounts(df, {"A.TO": {"dividend": 0}, "B.TO": {}}.get)
    assert out["amount_src"].tolist() == ["tradingview", "tradingview"]
    assert misses == 2


# --- ranking -----------------------------------------------------------------


def _rank_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "symbol": ["A", "B", "C", "D", "E"],
            "currency": ["CAD", "USD", "CAD", "CAD", "USD"],
            "class": ["hisa", "hisa", "other", "mmf", "mmf"],
            "fwd_yield": [2.0, 3.5, 9.0, 2.4, None],
            "avg_dollar_traded_10d": [10.0, 5.0, 1.0, 20.0, 50.0],
        }
    )


def test_rank_rows_groups_by_currency_with_other_last() -> None:
    out = rank_rows(_rank_frame())
    assert out["symbol"].tolist() == ["D", "A", "C", "B", "E"]


def test_rank_rows_liquidity_sort_and_top_n_per_currency() -> None:
    out = rank_rows(_rank_frame(), sort="liquidity", top_n=1)
    assert out["symbol"].tolist() == ["D", "E"]


def test_rank_rows_rejects_unknown_sort() -> None:
    with pytest.raises(ValueError):
        rank_rows(_rank_frame(), sort="aum")


def test_accumulating_units_can_be_excluded_by_pattern() -> None:
    df = pd.DataFrame({"symbol": ["NEO:ZST.L", "NEO:HISU.V", "TSX:CASH", "NEO:PSU.U"]})
    kept = exclude_symbol_patterns(df, [".L", ".V"])["symbol"].tolist()
    assert kept == ["TSX:CASH", "NEO:PSU.U"]
