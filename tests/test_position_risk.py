"""Tests for the daily position risk check.

Pure tests — no network. The Questrade-backed functions (``_fetch_metrics``,
``main``) are deliberately not exercised here; everything under test transforms
data that has already been fetched.
"""

from __future__ import annotations

import doctest
from datetime import datetime, timezone

import pandas as pd

from scripts import position_risk as pr
from scripts.position_risk import (
    build_rows,
    classify_flags,
    drop_incomplete_bar,
    latest_metrics,
    move_in_atr,
    pick_stop_order,
    prepare_daily_frame,
    stop_distance_atr,
)


def _candles(closes: list[float], last_end: str = "2026-09-22T16:00:00-04:00"):
    """Daily candles in Questrade's lowercase schema, one bar per business day."""
    ends = pd.date_range(end=pd.Timestamp(last_end), periods=len(closes), freq="D")
    return [
        {
            "start": e.isoformat(),
            "end": e.isoformat(),
            "open": c,
            "high": c + 0.5,
            "low": c - 0.5,
            "close": c,
            "volume": 1000,
        }
        for c, e in zip(closes, ends)
    ]


def test_doctests() -> None:
    """The module's doctests double as the spec for its pure helpers."""
    results = doctest.testmod(pr, verbose=False)
    assert results.failed == 0, f"{results.failed} doctest(s) failed"


def test_move_flags_are_independent() -> None:
    """Either measure alone trips the flag — that is the point of having two."""
    # Gap up that faded: close-to-close quiet, body large and negative.
    assert classify_flags(0.3, -2.5, None, has_stop=False) == ["bar-down", "no-stop"]
    # Gap up that held: close-to-close large, body small.
    assert classify_flags(2.5, 0.3, None, has_stop=False) == ["move-up", "no-stop"]


def test_threshold_is_exclusive() -> None:
    """Exactly at the multiple is not a flag; a hair over is."""
    assert classify_flags(2.0, 0.0, None, has_stop=True, atr_mult=2.0) == []
    assert classify_flags(2.001, 0.0, None, has_stop=True, atr_mult=2.0) == ["move-up"]


def test_breached_stop_outranks_near_stop() -> None:
    """A stop already through reports as breached, never as merely near."""
    assert classify_flags(0.0, 0.0, -0.1, has_stop=True) == ["stop-breached"]
    assert classify_flags(0.0, 0.0, 0.69, has_stop=True) == ["stop-near"]
    assert classify_flags(0.0, 0.0, 0.71, has_stop=True) == []


def test_short_position_stop_sign() -> None:
    """A short's stop sits above price, and the sign convention still holds."""
    assert stop_distance_atr(100.0, 104.0, 2.0, is_long=False) == 2.0
    assert stop_distance_atr(105.0, 104.0, 2.0, is_long=False) == -0.5


def test_missing_atr_degrades_to_none() -> None:
    """No ATR means no ratio — never a divide-by-zero or a bogus flag."""
    assert move_in_atr(100.0, 95.0, 99.0, None) == {"move_atr": None, "bar_atr": None}
    assert stop_distance_atr(100.0, 96.0, float("nan")) is None
    assert classify_flags(None, None, None, has_stop=True) == []


def test_pick_stop_order_matches_on_symbol_id() -> None:
    """symbolId wins over the ticker string when both sides carry one."""
    orders = [
        {"symbol": "AAA", "symbolId": 999, "orderType": "StopLimit",
         "side": "Sell", "stopPrice": 96.0},
    ]
    assert pick_stop_order(orders, "AAA", is_long=True, symbol_id=1) is None
    assert pick_stop_order(orders, "AAA", is_long=True, symbol_id=999) is not None


def test_pick_stop_order_ignores_dead_orders() -> None:
    """A filled or cancelled stop is not protection."""
    for state in ("Executed", "Canceled", "Rejected"):
        orders = [{"symbol": "AAA", "orderType": "StopLimit", "side": "Sell",
                   "stopPrice": 96.0, "state": state}]
        assert pick_stop_order(orders, "AAA", is_long=True) is None


def test_partial_bar_is_dropped_before_atr() -> None:
    """Today's unfinished bar must not reach the ATR or the move math."""
    candles = _candles([10.0] * 20 + [14.0])
    now = pd.Timestamp(candles[-1]["end"]).to_pydatetime() - pd.Timedelta(hours=1)
    df = prepare_daily_frame(candles, atr_period=13, now=now.astimezone(timezone.utc))
    assert len(df) == 20
    assert latest_metrics(df)["close"] == 10.0


def test_latest_metrics_needs_two_bars() -> None:
    """One bar has no prior close to measure the move against."""
    df = prepare_daily_frame(_candles([10.0]))
    assert latest_metrics(df) is None
    assert latest_metrics(pd.DataFrame()) is None


def test_build_rows_is_per_account() -> None:
    """The same ticker in two accounts is two rows — stops live in one account."""
    positions = [
        {"accountNumber": "111", "accountType": "Margin", "symbol": "AAA",
         "openQuantity": 100, "symbolId": 1},
        {"accountNumber": "222", "accountType": "TFSA", "symbol": "AAA",
         "openQuantity": 50, "symbolId": 1},
    ]
    orders = {
        "111": [{"symbol": "AAA", "symbolId": 1, "orderType": "StopLimit",
                 "side": "Sell", "stopPrice": 99.0}],
        "222": [],
    }
    metrics = {"AAA": {"close": 100.0, "open": 100.0, "prev_close": 100.0,
                       "atr": 2.0, "bar_end": "d2"}}
    rows = build_rows(positions, orders, metrics)
    assert len(rows) == 2
    assert rows[0]["flags"] == ["stop-near"]
    assert rows[1]["flags"] == ["no-stop"]


def test_build_rows_marks_missing_candles() -> None:
    """A symbol with no data is reported, not silently dropped."""
    positions = [{"accountNumber": "111", "symbol": "AAA", "openQuantity": 10,
                  "currentPrice": 5.0}]
    rows = build_rows(positions, {"111": []}, {"AAA": None})
    assert rows[0]["flags"] == ["no-data"]
    assert rows[0]["close"] == 5.0


def test_severity_ordering() -> None:
    """Breached stops sort above near stops, above moves, above the rest."""
    rows = [
        {"flags": ["no-stop"], "move_atr": 0.1},
        {"flags": ["move-down"], "move_atr": -2.5},
        {"flags": ["stop-breached"], "move_atr": 0.0},
        {"flags": ["stop-near"], "move_atr": 0.2},
    ]
    ordered = [r["flags"][0] for r in sorted(rows, key=pr._severity)]
    assert ordered == ["stop-breached", "stop-near", "move-down", "no-stop"]


def test_drop_incomplete_bar_without_end_column() -> None:
    """A frame Questrade did not stamp with `end` passes through untouched."""
    df = pd.DataFrame({"close": [1.0, 2.0]})
    assert len(drop_incomplete_bar(df, now=datetime.now(timezone.utc))) == 2


def test_replaced_revision_never_wins_on_a_timestamp_tie() -> None:
    """The bug FTG.TO exposed: Questrade stamps a replaced order and its
    replacement with the same ``updateTime``, so the stale 19.25 would win a
    plain latest-revision comparison. The live 21.11 has to come back."""
    chain = [
        {"symbol": "FTG.TO", "orderType": "StopLimit", "side": "Sell",
         "id": 1886766908, "chainId": 1886766908, "state": "Replaced",
         "stopPrice": 19.25, "updateTime": "2026-09-22T12:22:03.113"},
        {"symbol": "FTG.TO", "orderType": "StopLimit", "side": "Sell",
         "id": 1901504921, "chainId": 1886766908, "state": "Accepted",
         "stopPrice": 21.11, "updateTime": "2026-09-22T12:22:03.113"},
    ]
    assert pick_stop_order(chain, "FTG.TO", is_long=True)["stopPrice"] == 21.11
    # ...and in either input order.
    assert pick_stop_order(chain[::-1], "FTG.TO", is_long=True)["stopPrice"] == 21.11


def test_stale_chain_revision_does_not_outrank_its_successor() -> None:
    """A tighter-looking price in an older revision of the same chain is not a
    tighter stop — it no longer exists."""
    chain = [
        {"symbol": "AAA", "orderType": "StopLimit", "side": "Sell", "id": 1,
         "chainId": 1, "state": "Activated", "stopPrice": 99.0,
         "updateTime": "2026-09-01T10:00:00"},
        {"symbol": "AAA", "orderType": "StopLimit", "side": "Sell", "id": 2,
         "chainId": 1, "state": "Accepted", "stopPrice": 90.0,
         "updateTime": "2026-09-08T10:00:00"},
    ]
    assert pick_stop_order(chain, "AAA", is_long=True)["stopPrice"] == 90.0


def test_cancelled_chain_is_not_resurrected() -> None:
    """A stop edited and then cancelled is gone, even though Questrade still
    returns its earlier ``Activated`` revision. Dropping dead states before
    collapsing the chain would report the 99.0 stop as live protection — the
    ordering that hid the ORC.B stop cancellation on 2026-10-05. Input order
    must not matter."""
    chain = [
        {"symbol": "AAA", "orderType": "StopLimit", "side": "Sell", "id": 1,
         "chainId": 1, "state": "Activated", "stopPrice": 99.0,
         "updateTime": "2026-10-01T09:00:00"},
        {"symbol": "AAA", "orderType": "StopLimit", "side": "Sell", "id": 2,
         "chainId": 1, "state": "Canceled", "stopPrice": 99.0,
         "updateTime": "2026-10-05T08:46:31"},
    ]
    assert pick_stop_order(chain, "AAA", is_long=True) is None
    assert pick_stop_order(chain[::-1], "AAA", is_long=True) is None

    # A different, still-working chain on the same symbol is unaffected.
    live = {"symbol": "AAA", "orderType": "StopLimit", "side": "Sell", "id": 9,
            "chainId": 9, "state": "Accepted", "stopPrice": 92.0,
            "updateTime": "2026-10-02T09:00:00"}
    assert pick_stop_order(chain + [live], "AAA", is_long=True)["stopPrice"] == 92.0


def test_separate_chains_still_compete_on_tightness() -> None:
    """Two genuinely different stops are two stops; the tightest binds."""
    orders = [
        {"symbol": "AAA", "orderType": "StopLimit", "side": "Sell", "id": 1,
         "chainId": 1, "state": "Accepted", "stopPrice": 90.0},
        {"symbol": "AAA", "orderType": "StopLimit", "side": "Sell", "id": 5,
         "chainId": 5, "state": "Accepted", "stopPrice": 95.0},
    ]
    assert pick_stop_order(orders, "AAA", is_long=True)["stopPrice"] == 95.0


def test_activated_twin_counts_as_live() -> None:
    """A chain's ``Activated`` row is a revision artifact, not a dead order —
    TINY.TO holds one alongside its ``Accepted`` row at the same price."""
    orders = [
        {"symbol": "TINY.TO", "orderType": "StopLimit", "side": "Sell", "id": 1,
         "chainId": 1, "state": "Activated", "stopPrice": 5.08,
         "updateTime": "2026-08-24T14:52:02.422"},
    ]
    assert pick_stop_order(orders, "TINY.TO", is_long=True)["stopPrice"] == 5.08


def test_contingent_stop_is_cover_but_flagged() -> None:
    """A bracket stop waiting on its entry fill is not working at the exchange."""
    assert classify_flags(0.0, 0.0, 2.0, has_stop=True,
                          stop_state="ContingentOrder") == ["stop-contingent"]
    assert classify_flags(0.0, 0.0, 2.0, has_stop=True, stop_state="Accepted") == []


def test_no_stop_short_circuits_other_stop_flags() -> None:
    """Without a stop there is nothing to be near, breached, or contingent."""
    assert classify_flags(0.0, 0.0, None, has_stop=False,
                          stop_state="ContingentOrder") == ["no-stop"]
