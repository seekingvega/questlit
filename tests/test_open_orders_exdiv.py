"""Tests for the open buy-limit entries vs ex-dividend check.

Pure tests — no network. The order dicts are modelled on a live Questrade dump
taken 2026-10-28, including the two cases that make the revision handling
load-bearing: a chain whose two newest rows share an ``updateTime`` to the
millisecond, and a chain whose newest row is a cancellation.
"""

from __future__ import annotations

import doctest

from scripts import open_orders_exdiv as oo
from scripts.open_orders_exdiv import (
    build_order_rows,
    calendar_key_candidates,
    classify_entry,
    is_buy_limit_entry,
    live_orders,
)


def _order(**kw):
    base = {
        "symbol": "CNQ.TO",
        "orderType": "Limit",
        "side": "Buy",
        "state": "Accepted",
        "limitPrice": 67.10,
        "stopPrice": None,
        "totalQuantity": 40,
        "filledQuantity": 0,
        "timeInForce": "GoodTillCanceled",
        "chainId": 1871556355,
        "id": 1918632750,
        "updateTime": "2026-10-09T10:40:51.000000-04:00",
    }
    base.update(kw)
    return base


def test_doctests() -> None:
    """The module's doctests double as the spec for its pure helpers."""
    results = doctest.testmod(oo, verbose=False)
    assert results.failed == 0, f"{results.failed} doctest(s) failed"


def test_tied_update_time_resolves_to_replacement() -> None:
    """The CNQ chain as Questrade returned it: six revisions, two stamped the
    same millisecond. Only the Accepted @ 67.10 is live."""
    chain = [
        _order(id=1871556355, state="Activated", limitPrice=62.57,
               updateTime="2026-08-21T07:30:02.000000-04:00"),
        _order(id=1871767301, state="Replaced", limitPrice=62.57,
               updateTime="2026-09-08T10:20:32.000000-04:00"),
        _order(id=1901504798, state="Replaced", limitPrice=65.08, totalQuantity=22,
               updateTime="2026-09-22T12:13:45.000000-04:00"),
        _order(id=1918632750, state="Accepted", limitPrice=67.10),
        _order(id=1901504836, state="Replaced", limitPrice=64.85),  # same stamp
        _order(id=1886856175, state="Replaced", limitPrice=65.98, totalQuantity=22,
               updateTime="2026-09-22T12:12:45.000000-04:00"),
    ]
    live = live_orders(chain)
    assert [(o["id"], o["limitPrice"]) for o in live] == [(1918632750, 67.10)]


def test_collapse_happens_before_dead_state_filter() -> None:
    """A chain whose NEWEST revision is Canceled must leave nothing live.

    Filtering dead states first would drop the Canceled row and resurrect the
    older Activated one — the mechanism that hid a cancelled stop on 2026-10-05.
    """
    chain = [
        _order(id=1, state="Activated", updateTime="2026-10-01T09:35:58.000000-04:00"),
        _order(id=2, state="Canceled", updateTime="2026-10-05T08:46:31.000000-04:00"),
    ]
    assert live_orders(chain) == []


def test_bracket_child_and_failed_rows_are_excluded() -> None:
    """A ContingentOrder stop leg and a Failed row never count as working."""
    rows = [
        _order(chainId=1928099351, id=1928099351, symbol="DOO.TO", limitPrice=75.08),
        _order(chainId=1928099352, id=1928099352, symbol="DOO.TO",
               orderType="StopLimit", side="Sell", state="ContingentOrder",
               limitPrice=67.08, stopPrice=67.08),
        _order(chainId=1903001061, id=1918579351, symbol="SHOP.TO",
               state="Failed", limitPrice=204.96),
    ]
    live = live_orders(rows)
    assert [o["symbol"] for o in live] == ["DOO.TO"]


def test_fully_filled_order_is_not_live() -> None:
    assert live_orders([_order(filledQuantity=40)]) == []
    assert len(live_orders([_order(filledQuantity=10)])) == 1


def test_entry_classification_is_position_aware() -> None:
    """A buy on a short is a cover; on a long it is an add; on nothing an entry."""
    bid = _order()
    assert is_buy_limit_entry(bid, None)
    assert is_buy_limit_entry(bid, 0)
    assert is_buy_limit_entry(bid, 40)
    assert not is_buy_limit_entry(bid, -40)
    # Exit orders never qualify, whatever the position.
    stop = _order(orderType="StopLimit", side="Sell", stopPrice=62.33)
    assert not is_buy_limit_entry(stop, 40)
    take_profit = _order(side="Sell")
    assert not is_buy_limit_entry(take_profit, 40)


def test_verdict_boundary_is_inclusive() -> None:
    """Exactly reaching the limit counts as reached."""
    assert classify_entry(20.0, 19.4, 0.6) == "drop-reaches-limit"
    assert classify_entry(20.0, 19.39, 0.6) == "clear"
    assert classify_entry(20.0, 20.0, 0.6) == "marketable"
    assert classify_entry(20.0, 21.0, 0.6) == "marketable"


def test_neo_tsx_join_fallback() -> None:
    assert calendar_key_candidates("DOO.TO") == ["DOO.TO", "DOO.NE"]
    assert calendar_key_candidates("DOO.NE") == ["DOO.NE", "DOO.TO"]
    assert calendar_key_candidates("ORC.B.VN") == ["ORC.B.VN"]
    assert calendar_key_candidates("AAPL") == ["AAPL"]


def test_build_rows_joins_calendar_and_flags() -> None:
    orders = {
        "TFSA": [
            _order(symbol="DOO.TO", chainId=1, id=1, limitPrice=75.08, totalQuantity=15),
            _order(symbol="KPT.TO", chainId=2, id=2, limitPrice=11.07, totalQuantity=222),
            _order(symbol="AAPL", chainId=3, id=3, limitPrice=150.0, totalQuantity=5),
            _order(symbol="DEAD.TO", chainId=4, id=4, limitPrice=1.0, totalQuantity=1),
        ],
        "FHSA": [],
    }
    # NEO-only listing for DOO: the calendar keys it .NE, the order says .TO.
    calendar = {
        "DOO.NE": {"dividend_amount": 0.80, "ex_date": "2026-10-30",
                   "payment_date": "2026-11-13"},
        "KPT.TO": {"dividend_amount": 0.05, "ex_date": "2026-11-05",
                   "payment_date": "2026-11-20"},
    }
    metrics = {
        "DOO.TO": {"close": 75.60, "atr": 1.20},   # 75.60 - 0.80 = 74.80 ≤ 75.08
        "KPT.TO": {"close": 11.50, "atr": 0.20},   # 11.50 - 0.05 = 11.45 > 11.07
        "AAPL": {"close": 160.0, "atr": 3.0},
        "DEAD.TO": None,
    }
    rows = build_order_rows(
        orders, {"TFSA": "TFSA", "FHSA": "FHSA"}, {}, calendar, metrics
    )
    by = {r["symbol"]: r for r in rows}

    assert by["DOO.TO"]["flags"] == ["drop-reaches-limit", "ex-soon"]
    assert by["DOO.TO"]["ex_date"] == "2026-10-30"
    assert by["DOO.TO"]["gap"] == 0.52
    assert by["DOO.TO"]["ex_drop_atr"] == 0.666667

    assert by["KPT.TO"]["flags"] == ["ex-soon"]
    assert by["AAPL"]["flags"] == ["not-covered"]
    assert by["DEAD.TO"]["flags"] == ["no-data"]
    assert by["DEAD.TO"]["close"] is None
    # An empty account contributes nothing but does not break the loop.
    assert len(rows) == 4


def test_severity_orders_loud_first_then_by_ex_date() -> None:
    rows = [
        {"symbol": "late", "flags": ["ex-soon"], "ex_date": "2026-11-10"},
        {"symbol": "quiet", "flags": [], "ex_date": None},
        {"symbol": "loud", "flags": ["drop-reaches-limit", "ex-soon"], "ex_date": "2026-11-10"},
        {"symbol": "early", "flags": ["ex-soon"], "ex_date": "2026-10-30"},
        {"symbol": "mkt", "flags": ["marketable", "ex-soon"], "ex_date": "2026-11-01"},
    ]
    ordered = [r["symbol"] for r in sorted(rows, key=oo._severity)]
    assert ordered == ["loud", "mkt", "early", "late", "quiet"]
