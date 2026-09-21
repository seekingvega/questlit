"""Tests for the fund-yield momentum screen.

Pure tests — no network. The scanner-backed and Questrade-backed functions
(``scan_high_yield``, ``_fetch_weekly``, ``main``) are deliberately not exercised
here; everything under test transforms data that has already been fetched.
"""

from __future__ import annotations

import doctest

import pandas as pd
import pytest

from scripts import tv_fund_yield_screen as tvfy
from scripts.tv_dividend_calendar import exclude_symbol_patterns
from scripts.tv_fund_yield_screen import (
    PREF_PATTERNS,
    annotate_scan,
    classify_security,
    dedupe_listings,
    questrade_candidates,
    weekly_momentum,
)


def _frame(closes: list[float]) -> pd.DataFrame:
    """A minimal weekly candle frame in Questrade's lowercase schema."""
    return pd.DataFrame(
        {
            "close": closes,
            "high": [c + 0.2 for c in closes],
            "low": [c - 0.2 for c in closes],
        }
    )


def test_doctests() -> None:
    """The module's doctests double as the spec for its pure helpers."""
    results = doctest.testmod(tvfy, verbose=False)
    assert results.failed == 0, f"{results.failed} doctest(s) failed"


@pytest.mark.parametrize(
    ("label", "sec_type", "typespecs", "description", "expected"),
    [
        ("split corp", "fund", ["closedend"], "Financial 15 Split Corp. Class A", "split-corp"),
        ("split corp lowercase", "fund", ["closedend"], "brompton split banc", "split-corp"),
        ("closed-end fund", "fund", ["closedend"], "Canoe EIT Income Fund", "CEF"),
        ("etf", "fund", ["etf"], "BMO Covered Call Canadian Banks ETF", "ETF"),
        ("stock", "stock", [], "Alphamin Resources Corp.", "stock"),
        ("bare fund", "fund", None, "Some Mutual Fund", "fund"),
        ("missing description", "fund", ["closedend"], None, "CEF"),
    ],
)
def test_classify_security(
    label: str, sec_type: str, typespecs, description, expected: str
) -> None:
    assert classify_security(sec_type, typespecs, description) == expected


def test_dedupe_prefers_tsx_over_neo() -> None:
    """Questrade cannot resolve .NE, so the TSX row must win on volume ties."""
    df = pd.DataFrame(
        {
            "symbol": ["NEO:DXCO", "TSX:DXCO"],
            "name": ["DXCO", "DXCO"],
            # NEO deliberately shows far more volume — exchange still decides.
            "avg_dollar_traded_10d": [900_000, 100],
        }
    )
    out = dedupe_listings(df)
    assert out["symbol"].tolist() == ["TSX:DXCO"]


def test_dedupe_keeps_separate_share_classes() -> None:
    """Regression guard: ORC.A and ORC.B are different securities.

    TradingView marks the illiquid ORC.A as the primary issue and the liquid
    ORC.B as not, so collapsing share classes would hide the tradeable one.
    """
    df = pd.DataFrame(
        {
            "symbol": ["TSXV:ORC.B", "TSXV:ORC.A"],
            "name": ["ORC.B", "ORC.A"],
            "avg_dollar_traded_10d": [50_000, 7_000],
        }
    )
    assert sorted(dedupe_listings(df)["symbol"]) == ["TSXV:ORC.A", "TSXV:ORC.B"]


def test_dedupe_on_empty_frame() -> None:
    assert dedupe_listings(pd.DataFrame()).empty


@pytest.mark.parametrize(
    ("tv_symbol", "expected"),
    [
        ("NEO:DXCO", ["DXCO.NE", "DXCO.TO", "DXCO"]),
        ("TSX:HDIV", ["HDIV.TO", "HDIV"]),
        ("TSXV:ORC.B", ["ORC.B.VN", "ORC.B.TO", "ORC.B"]),
        ("CSE:XYZ", ["XYZ.CN", "XYZ.TO", "XYZ"]),
    ],
)
def test_questrade_candidates(tv_symbol: str, expected: list[str]) -> None:
    assert questrade_candidates(tv_symbol) == expected


def test_questrade_candidates_has_no_duplicates() -> None:
    cands = questrade_candidates("TSX:HDIV")
    assert len(cands) == len(set(cands))


def test_weekly_momentum_detects_an_accelerating_turn() -> None:
    accel = _frame(
        [10 + i * 0.5 for i in range(50)] + [35 + (i + 1) * 1.5 for i in range(10)]
    )
    assert weekly_momentum(accel) == {"turning_up": True, "structure": "trending-up"}


def test_weekly_momentum_flat_histogram_is_not_a_turn() -> None:
    """A steady climb trends up but offers no fresh entry signal."""
    steady = _frame([10 + i * 0.5 for i in range(60)])
    assert weekly_momentum(steady) == {"turning_up": False, "structure": "trending-up"}


def test_weekly_momentum_rising_histogram_in_a_downtrend() -> None:
    """Why both conditions are needed: a decline shows a rising histogram.

    A steadily falling series has a histogram converging toward zero from
    below, so the turn test alone would buy a downtrend.
    """
    falling = _frame([40 - i * 0.5 for i in range(60)])
    verdict = weekly_momentum(falling)
    assert verdict["turning_up"] is True
    assert verdict["structure"] == "trending-down"


def test_weekly_momentum_does_not_mutate_the_caller_frame() -> None:
    df = _frame([10 + i * 0.5 for i in range(60)])
    before = list(df.columns)
    weekly_momentum(df)
    assert list(df.columns) == before


def test_annotate_scan_derives_normalised_ratios() -> None:
    df = pd.DataFrame(
        {
            "close": [10.0, 50.0],
            "ATR": [0.5, 0.25],
            "ATR|1W": [1.0, 0.5],
            "dividend_amount_recent": [0.25, 0.10],
            "average_volume_10d_calc": [1000.0, 2000.0],
            "MACD.hist": [-0.05, -0.05],
            "MACD.hist|1W": [0.2, -0.1],
        }
    )
    out = annotate_scan(df)
    assert out["div/atr"].tolist() == pytest.approx([0.5, 0.4])
    assert out["avg_dollar_traded_10d"].tolist() == pytest.approx([10_000.0, 100_000.0])
    assert out["atr%"].tolist() == pytest.approx([5.0, 0.5])
    # The same raw histogram normalises differently — the reason the thresholds
    # divide by ATR rather than comparing raw values across rows.
    assert out["dh_norm"].tolist() == pytest.approx([-0.1, -0.2])
    assert out["wh_norm"].tolist() == pytest.approx([0.2, -0.2])
    assert "dh_norm" not in df.columns


def test_annotate_scan_tolerates_missing_values() -> None:
    df = pd.DataFrame(
        {
            "close": [10.0],
            "ATR": [None],
            "ATR|1W": [1.0],
            "dividend_amount_recent": [0.25],
            "average_volume_10d_calc": [1000.0],
            "MACD.hist": [-0.05],
            "MACD.hist|1W": [0.2],
        }
    )
    out = annotate_scan(df)
    assert pd.isna(out["div/atr"][0])
    assert pd.isna(out["dh_norm"][0])


def test_preferred_shares_are_excluded_by_default() -> None:
    df = pd.DataFrame(
        {
            "symbol": [
                "TSX:BPO.PR.I",
                "TSX:BN.PF.A",
                "TSX:EQCC",
                "TSX:SRU.UN",
                "TSXV:ORC.B",
            ]
        }
    )
    kept = exclude_symbol_patterns(df, PREF_PATTERNS)["symbol"].tolist()
    assert kept == ["TSX:EQCC", "TSX:SRU.UN", "TSXV:ORC.B"]
