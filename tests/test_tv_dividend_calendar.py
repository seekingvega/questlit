"""Tests for the TradingView ex-dividend calendar screen.

Pure tests — no network is touched. The scanner-backed functions (``_scan`` /
``get_dividend_calendar``) are deliberately not exercised here; everything under
test is a pure transformation of already-fetched rows.
"""

from __future__ import annotations

import doctest

import pandas as pd
import pytest

from scripts import tv_dividend_calendar as tvdc
from scripts.tv_dividend_calendar import (
    annotate_special,
    candles_link,
    exclude_symbol_patterns,
    special_flag,
    to_questrade_symbol,
    tv_link,
)


def test_doctests() -> None:
    """The module's doctests double as the spec for its pure helpers."""
    results = doctest.testmod(tvdc, verbose=False)
    assert results.failed == 0, f"{results.failed} doctest(s) failed"


@pytest.mark.parametrize(
    ("label", "amount", "dps_fq", "dps_fy", "expected"),
    [
        # Quarterly payer paying 5x its regular cheque — the ORC.B special.
        ("ORC.B special", 0.5, 0.1, 0.4, "yes"),
        # Nothing paid last quarter, so the annual run rate is the yardstick.
        ("FEC special via fy", 8.34, None, 0.25, "yes"),
        # Regular quarterly payer.
        ("BCE regular", 0.4375, 0.4375, 2.31, "no"),
        # Monthly payer: one cheque is a third of the quarterly sum.
        ("EIF monthly", 0.24, 0.69, 2.66, "no"),
        # Annual payer: its normal cheque IS the whole fiscal year.
        ("FFH annual", 20.84, None, 20.84, "no"),
        # No run rate on record — a new payer or a fund.
        ("no dps at all", 0.1, None, None, "unknown"),
        # Zero must be treated as missing, not as a divide-by-zero.
        ("zero dps", 0.1, 0, 0, "unknown"),
    ],
)
def test_special_flag(
    label: str,
    amount: float,
    dps_fq: float | None,
    dps_fy: float | None,
    expected: str,
) -> None:
    assert special_flag(amount, dps_fq, dps_fy) == expected, label


def test_special_flag_multipliers_are_tunable() -> None:
    """A 2x payment is special at the default 2.0 but not at a stricter 3.0."""
    assert special_flag(0.2, 0.1, 0.4) == "yes"
    assert special_flag(0.2, 0.1, 0.4, fq_mult=3.0) == "no"
    # The fy fallback must stay above 1.0 or every annual payer trips it.
    assert special_flag(20.84, None, 20.84, fy_mult=1.0) == "yes"


def test_special_flag_prefers_quarterly_over_annual() -> None:
    """With both present the quarterly figure decides, ignoring fy."""
    # 1x quarterly (regular) but 4x... still regular, because fq wins.
    assert special_flag(0.25, 0.25, 1.0) == "no"


def test_annotate_special_adds_ratios_and_flag() -> None:
    df = pd.DataFrame(
        {
            "dividend_amount": [0.5, 0.4375, 8.34, 0.2, 0.2],
            "dps_fq": [0.1, 0.4375, None, None, 0.0],
            "dps_fy": [0.4, 2.31, 0.25, None, 0.0],
        }
    )
    out = annotate_special(df)
    assert out["special"].tolist() == ["yes", "no", "yes", "unknown", "unknown"]
    assert out["div/dps_fq"][0] == pytest.approx(5.0)
    assert out["div/dps_fy"][2] == pytest.approx(33.36)
    # Missing / zero DPS must produce NaN ratios, never inf.
    assert pd.isna(out["div/dps_fq"][3])
    assert pd.isna(out["div/dps_fq"][4])
    # The input frame is left untouched.
    assert "special" not in df.columns


def test_annotate_special_on_empty_frame() -> None:
    df = pd.DataFrame(columns=["dividend_amount", "dps_fq", "dps_fy"])
    out = annotate_special(df)
    assert out.empty
    assert {"div/dps_fq", "div/dps_fy", "special"} <= set(out.columns)


@pytest.mark.parametrize(
    ("tv_symbol", "expected"),
    [
        ("TSXV:ORC.B", "ORC.B.VN"),
        ("TSX:BCE", "BCE.TO"),
        ("NEO:FEC", "FEC.NE"),
        ("CSE:XYZ", "XYZ.CN"),
        ("tsx:bce", "BCE.TO"),
        ("NASDAQ:AAPL", "AAPL"),
        ("BCE", "BCE"),
    ],
)
def test_to_questrade_symbol(tv_symbol: str, expected: str) -> None:
    assert to_questrade_symbol(tv_symbol) == expected


def test_candles_link_shape() -> None:
    assert candles_link("ORC.B.VN") == (
        "http://localhost:8501/candles?symbol=ORC.B.VN"
    )
    # A trailing slash on the base URL must not double up.
    assert candles_link("BCE.TO", "http://box:8080/").startswith("http://box:8080/candles?")


def test_exclude_preferred_share_patterns() -> None:
    """The screen's default exclusion drops prefs but keeps units and classes."""
    df = pd.DataFrame(
        {
            "symbol": [
                "TSX:BN.PF.A",
                "TSX:TA.PR.F",
                "TSXV:ORC.B",
                "TSX:SRU.UN",
                "TSX:BCE",
            ]
        }
    )
    kept = exclude_symbol_patterns(df, [".PR.,.PF."])["symbol"].tolist()
    assert kept == ["TSXV:ORC.B", "TSX:SRU.UN", "TSX:BCE"]


# --- Semi-annual markets (Hong Kong) -------------------------------------
#
# A Hong Kong company reports half-yearly, so ``dps_fq`` holds a single cheque
# rather than a quarter's worth of a four-cheque year. The interim and final
# dividends are routinely unequal, which trips ``fq_mult`` on the final for
# reasons that have nothing to do with a special. ``basis="fy"`` measures the
# cheque against the whole year instead.


@pytest.mark.parametrize(
    ("label", "amount", "dps_fq", "dps_fy", "auto", "fy"),
    [
        # Final 0.30 after an 0.10 interim: 3x the last cheque, 0.75x the year.
        ("HK final, 3x interim", 0.3, 0.1, 0.4, "yes", "no"),
        # Evenly split semi-annual payer — benign on either basis.
        ("HK even split", 0.2, 0.2, 0.4, "no", "no"),
        # A real special stays flagged on either basis; it beats both yardsticks.
        ("ORC.B special", 0.5, 0.1, 0.4, "yes", "yes"),
        # Interim smaller than the final: no false positive in the other half.
        ("HK interim", 0.1, 0.3, 0.4, "no", "no"),
    ],
)
def test_fy_basis_clears_the_semiannual_final(
    label: str,
    amount: float,
    dps_fq: float,
    dps_fy: float,
    auto: str,
    fy: str,
) -> None:
    """``basis="fy"`` drops the final-vs-interim false positive, keeps specials."""
    assert special_flag(amount, dps_fq, dps_fy) == auto, label
    assert special_flag(amount, dps_fq, dps_fy, basis="fy") == fy, label


def test_basis_pins_the_test_without_falling_through() -> None:
    """An explicit basis never borrows the other figure — missing means unknown."""
    assert special_flag(8.34, None, 0.25, basis="fq") == "unknown"
    assert special_flag(0.5, 0.1, None, basis="fy") == "unknown"
    # "auto" is the only mode that falls back.
    assert special_flag(8.34, None, 0.25) == "yes"


def test_unknown_basis_is_rejected() -> None:
    """A typo in --dps-basis must fail loudly rather than silently pick a rule."""
    with pytest.raises(ValueError, match="basis must be one of"):
        special_flag(0.5, 0.1, 0.4, basis="quarterly")


def test_annotate_special_basis_only_moves_the_flag() -> None:
    """Both ratio columns survive a basis switch; only ``special`` changes."""
    df = pd.DataFrame(
        {"dividend_amount": [0.3], "dps_fq": [0.1], "dps_fy": [0.4]}
    )
    auto, fy = annotate_special(df), annotate_special(df, basis="fy")
    assert auto["special"].tolist() == ["yes"]
    assert fy["special"].tolist() == ["no"]
    for col in ("div/dps_fq", "div/dps_fy"):
        assert auto[col].tolist() == pytest.approx(fy[col].tolist())


def test_tv_link_covers_markets_questrade_cannot_resolve() -> None:
    """Hong Kong tickers get a TradingView link; the Candles link would be dead."""
    assert tv_link("HKEX:1187") == "https://www.tradingview.com/symbols/HKEX-1187/"
    # to_questrade_symbol has no HKEX suffix, so it yields a bare numeric ticker
    # that Questrade's search does not resolve — hence the separate link target.
    assert to_questrade_symbol("HKEX:1187") == "1187"
    # Canadian symbols still round-trip through both link builders.
    assert tv_link("TSXV:ORC.B").endswith("/TSXV-ORC.B/")
    assert candles_link(to_questrade_symbol("TSXV:ORC.B")).endswith("symbol=ORC.B.VN")
