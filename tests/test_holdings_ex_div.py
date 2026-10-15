"""Tests for the book ex-dividend check.

Pure tests — no network. ``fetch_dividend_rows`` and ``main`` are deliberately
not exercised: everything under test transforms data that has already been
fetched.
"""

from __future__ import annotations

import doctest
from datetime import date

from scripts import holdings_ex_div as hed
from scripts.holdings_ex_div import (
    bare_ticker,
    build_rows,
    div_income,
    div_over_atr,
    is_stop_type,
    match_listing,
    pick_ex_event,
    session_window,
    working_orders,
)


def _listing(
    symbol: str = "TSX:BCE",
    ex: date | None = date(2026, 10, 16),
    amount: float | None = 0.4375,
    atr: float = 0.7,
) -> dict:
    """One scanner row, upcoming family populated."""
    return {
        "symbol": symbol,
        "name": symbol.partition(":")[2],
        "description": "BCE Inc.",
        "type": "stock",
        "close": 29.0,
        "ATR": atr,
        "currency": "CAD",
        "dividends_yield": 6.25,
        "dividend_amount_recent": None,
        "dividend_ex_date_recent": None,
        "dividend_payment_date_recent": None,
        "dividend_amount_upcoming": amount,
        "dividend_ex_date_upcoming": ex,
        "dividend_payment_date_upcoming": date(2026, 11, 15),
    }


def test_doctests() -> None:
    """The module's doctests double as the spec for its pure helpers."""
    results = doctest.testmod(hed, verbose=False)
    assert results.failed == 0, f"{results.failed} doctest(s) failed"


def test_session_window_counts_weekdays_only() -> None:
    """A Friday run reaches into the following week, not into the weekend."""
    _, end = session_window(date(2026, 10, 16), 5)
    assert end == date(2026, 10, 23)
    assert end.weekday() < 5


def test_stop_family_never_reaches_the_orders_section() -> None:
    """Every stop spelling is protection, including ones not enumerated."""
    for order_type in (
        "StopLimit",
        "Stop",
        "TrailStopInPercentage",
        "TrailStopInDollar",
        "TrailStopLimitInDollar",
    ):
        assert is_stop_type(order_type)
    assert not any(is_stop_type(t) for t in ("Limit", "Market", "LimitOnClose"))


def test_working_orders_drops_replaced_revisions() -> None:
    """``Replaced`` rows come back inside a stateFilter=Open response."""
    kept = working_orders(
        [
            {"symbol": "A.TO", "orderType": "Limit", "state": "Replaced",
             "chainId": 1, "id": 1, "limitPrice": 9.0},
            {"symbol": "A.TO", "orderType": "Limit", "state": "Accepted",
             "chainId": 1, "id": 2, "limitPrice": 9.5},
        ]
    )
    assert [o["limitPrice"] for o in kept] == [9.5]


def test_match_listing_prefers_the_books_own_spelling() -> None:
    """A dual-listed name resolves to the venue the book actually holds."""
    rows = [_listing("NEO:BCE"), _listing("TSX:BCE")]
    assert match_listing("BCE.NE", rows)["symbol"] == "NEO:BCE"
    assert match_listing("BCE.TO", rows)["symbol"] == "TSX:BCE"


def test_match_listing_falls_back_for_neo_names_questrade_calls_to() -> None:
    """Questrade has no .NE suffix, so FEC.TO must still find NEO:FEC."""
    assert match_listing("FEC.TO", [_listing("NEO:FEC")])["symbol"] == "NEO:FEC"


def test_pick_ex_event_window_is_inclusive_at_both_ends() -> None:
    """Today counts, and so does the last session of the window."""
    row = _listing(ex=date(2026, 10, 15))
    assert pick_ex_event(row, date(2026, 10, 15), date(2026, 10, 22)) is not None
    row = _listing(ex=date(2026, 10, 22))
    assert pick_ex_event(row, date(2026, 10, 15), date(2026, 10, 22)) is not None
    row = _listing(ex=date(2026, 10, 23))
    assert pick_ex_event(row, date(2026, 10, 15), date(2026, 10, 22)) is None


def test_build_rows_splits_positions_from_orders() -> None:
    """Two sections, and a stop never appears in the orders one."""
    listings = {"BCE": [_listing("TSX:BCE")], "FTS": [_listing("TSX:FTS")]}
    positions = [
        {"accountNumber": "123", "symbol": "BCE.TO", "openQuantity": 100},
    ]
    orders = {
        "123": [
            {"symbol": "FTS.TO", "orderType": "Limit", "side": "Buy",
             "state": "Accepted", "chainId": 1, "id": 1,
             "openQuantity": 50, "limitPrice": 60.0},
            {"symbol": "BCE.TO", "orderType": "StopLimit", "side": "Sell",
             "state": "Accepted", "chainId": 2, "id": 2,
             "openQuantity": 100, "stopPrice": 27.0},
        ]
    }
    pos_rows, order_rows, unchecked = build_rows(
        positions, orders, listings, date(2026, 10, 15), date(2026, 10, 22)
    )
    assert [r["symbol"] for r in pos_rows] == ["BCE.TO"]
    assert [r["symbol"] for r in order_rows] == ["FTS.TO"]
    assert unchecked == []
    assert pos_rows[0]["div_income"] == div_income(100, 0.4375) == 43.75
    assert pos_rows[0]["div/atr"] == div_over_atr(0.4375, 0.7)


def test_build_rows_is_loud_about_what_it_could_not_check() -> None:
    """A US ticker is never looked up; an unknown .TO name is a real miss."""
    positions = [
        {"accountNumber": "123", "symbol": "AAPL", "openQuantity": 10},
        {"accountNumber": "123", "symbol": "NOPE.TO", "openQuantity": 10},
    ]
    _, _, unchecked = build_rows(
        positions, {}, {}, date(2026, 10, 15), date(2026, 10, 22)
    )
    assert {r["symbol"]: r["reason"] for r in unchecked} == {
        "AAPL": "non-canadian",
        "NOPE.TO": "unresolved",
    }


def test_resolved_non_payer_is_silent() -> None:
    """A name the scanner carries with no ex-date in the window says nothing."""
    listings = {"FTG": [_listing("TSX:FTG", ex=None, amount=None)]}
    positions = [{"accountNumber": "123", "symbol": "FTG.TO", "openQuantity": 10}]
    pos_rows, _, unchecked = build_rows(
        positions, {}, listings, date(2026, 10, 15), date(2026, 10, 22)
    )
    assert pos_rows == []
    assert unchecked == []


def test_bare_ticker_handles_multi_dot_classes() -> None:
    """ORC.B.VN is the B class on the Venture, not a ticker called ORC.B.VN."""
    assert bare_ticker("ORC.B.VN") == ("ORC.B", True)
