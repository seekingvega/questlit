"""Tests for the TradingView earnings calendar and its held-position join.

Pure tests — no network. ``scanner_fetch`` is monkeypatched with items shaped
like a live scanner dump taken 2026-11-03/04 (column order as in the module's
``_UPCOMING_COLS`` / ``_REPORTED_COLS``).
"""

from __future__ import annotations

import doctest
from datetime import date, datetime, timezone

import pandas as pd
import pytest
from typer.testing import CliRunner

from scripts import tv_earnings_calendar as ec
from scripts.tv_earnings_calendar import (
    apply_market_filters,
    build_entry_rows,
    build_held_rows,
    decode_publication,
    decode_timing,
    entry_flags,
    gap_session,
    get_earnings_calendar,
    held_country,
    held_flags,
    local_report_date,
    sessions_until,
)


def _ts(*args: int) -> int:
    return int(datetime(*args, tzinfo=timezone.utc).timestamp())


def _upcoming(symbol, name, ts, time_code, pub, *, mcap=1e10, currency="CAD",
              close=50.0, atr=1.0, vol=1e6, eps_fq=1.0, eps_fh=None):
    return {
        "s": symbol,
        "d": [name, f"{name} Inc", close, atr, vol, mcap, currency, "stock",
              ts, time_code, pub, _ts(2026, 9, 30), eps_fq, eps_fh, 1e9, None],
    }


def _reported(symbol, name, ts, time_code, *, eps=1.1, est=1.0, surprise=10.0):
    return {
        "s": symbol,
        "d": [name, f"{name} Inc", 50.0, 1.0, 1e6, 1e10, "USD", "stock",
              ts, time_code, 22, _ts(2026, 9, 30), est, eps, surprise, 1e9, 1.1e9, 10.0],
    }


def test_doctests() -> None:
    """The module's doctests double as the spec for its pure helpers."""
    results = doctest.testmod(ec, verbose=False)
    assert results.failed == 0, f"{results.failed} doctest(s) failed"


@pytest.mark.parametrize(
    ("code", "expected"), [(-1, "bmo"), (1, "amc"), (0, "unknown"), ("x", "unknown")]
)
def test_decode_timing(code, expected) -> None:
    assert decode_timing(code) == expected


def test_publication_10_is_estimated() -> None:
    """Type 10 is what dominates 30-90 days out: an estimated date."""
    assert decode_publication(10) == "estimated"
    assert decode_publication(13) == "confirmed"
    assert decode_publication(21) == "reported"


def test_hk_before_open_is_dated_in_hkt() -> None:
    """HK before-open reports are stamped 21:00 UTC the previous day."""
    ts = _ts(2026, 11, 4, 21)
    assert local_report_date(ts, "Asia/Hong_Kong") == date(2026, 11, 5)
    assert local_report_date(ts, "UTC") == date(2026, 11, 4)


def test_gap_session_rules() -> None:
    wed, fri = date(2026, 11, 4), date(2026, 11, 6)
    assert gap_session(wed, "bmo") == wed
    assert gap_session(wed, "unknown") == wed
    assert gap_session(wed, "amc") == date(2026, 11, 5)
    assert gap_session(fri, "amc") == date(2026, 11, 9)
    assert sessions_until(fri, date(2026, 11, 9)) == 1


def test_held_country() -> None:
    assert held_country("DOO.NE") == "ca"
    assert held_country("DLR.U.TO") == "ca"
    assert held_country("MSFT") == "us"


def test_stop_in_gap_range_boundary() -> None:
    assert "stop-in-gap-range" in held_flags(2, 9.0, 2.0, "confirmed", "bmo", gap_atr=2.0)
    assert "stop-in-gap-range" not in held_flags(2, 9.0, 2.01, "confirmed", "bmo", gap_atr=2.0)
    # A stop already breached (negative distance) is inside the range too.
    assert "stop-in-gap-range" in held_flags(2, 9.0, -0.3, "confirmed", "bmo")


def _calendar(rows) -> pd.DataFrame:
    return pd.DataFrame(rows)


def test_held_join_matches_neo_row_to_to_position() -> None:
    pos = pd.DataFrame({"account": ["1"], "symbol": ["DOO.TO"], "close": [60.0],
                        "atr": [2.0], "stop": [""], "stop_atr": [""]})
    cal = _calendar([{"symbol": "NEO:DOO", "report_date": date(2026, 11, 5),
                      "timing": "amc", "status": "estimated",
                      "gap_session": date(2026, 11, 6), "eps_est": 1.0}])
    rows = build_held_rows(pos, cal, date(2026, 11, 4))
    assert len(rows) == 1
    assert rows[0]["sessions_until"] == 2
    assert rows[0]["flags"] == ["reports-soon", "no-stop", "date-estimated"]


def test_held_join_drops_past_gaps_and_unmatched() -> None:
    pos = pd.DataFrame({"account": ["1", "1"], "symbol": ["AAA", "ZRE.TO"],
                        "close": [10.0, 20.0], "atr": [1.0, 0.3],
                        "stop": [9.0, 19.0], "stop_atr": [1.0, 3.3]})
    cal = _calendar([
        # Reported before the open yesterday: the gap is already in the price.
        {"symbol": "NYSE:AAA", "report_date": date(2026, 11, 3), "timing": "bmo",
         "status": "reported", "gap_session": date(2026, 11, 3), "eps_est": 1.0},
    ])
    assert build_held_rows(pos, cal, date(2026, 11, 4)) == []


def test_held_join_keeps_yesterday_after_close() -> None:
    """An after-close report yesterday gaps at today's open — the pre-open case."""
    pos = pd.DataFrame({"account": ["1"], "symbol": ["AAA"], "close": [10.0],
                        "atr": [1.0], "stop": [9.0], "stop_atr": [1.0]})
    cal = _calendar([
        {"symbol": "NYSE:AAA", "report_date": date(2026, 11, 3), "timing": "amc",
         "status": "reported", "gap_session": date(2026, 11, 4), "eps_est": 1.0},
        {"symbol": "NYSE:AAA", "report_date": date(2027, 2, 3), "timing": "unknown",
         "status": "estimated", "gap_session": date(2027, 2, 3), "eps_est": 1.0},
    ])
    rows = build_held_rows(pos, cal, date(2026, 11, 4))
    assert rows[0]["flags"] == ["gaps-this-session", "stop-in-gap-range"]


def test_held_rows_sort_soonest_then_threatened() -> None:
    pos = pd.DataFrame({"account": ["1", "1", "1"], "symbol": ["AAA", "BBB", "CCC"],
                        "close": [10.0] * 3, "atr": [1.0] * 3,
                        "stop": [9.0, 9.0, 9.0], "stop_atr": [3.0, 1.0, 1.0]})
    cal = _calendar([
        {"symbol": f"NYSE:{s}", "report_date": d, "timing": "bmo",
         "status": "confirmed", "gap_session": d, "eps_est": 1.0}
        for s, d in [("AAA", date(2026, 11, 5)), ("BBB", date(2026, 11, 5)),
                     ("CCC", date(2026, 11, 4))]
    ])
    order = [r["symbol"] for r in build_held_rows(pos, cal, date(2026, 11, 4))]
    assert order == ["CCC", "BBB", "AAA"]


def test_get_earnings_calendar_parses_both_families(monkeypatch) -> None:
    calls = []

    def fake_fetch(market, columns, filters, sort_by, sort_order="asc", label=""):
        calls.append((market, label, filters))
        if label == "upcoming":
            return [_upcoming("NYSE:QCOM", "QCOM", _ts(2026, 11, 4, 21), 1, 12)]
        return [_reported("NASDAQ:AAPL", "AAPL", _ts(2026, 10, 29, 20, 30), 1)]

    monkeypatch.setattr(ec, "scanner_fetch", fake_fetch)
    df = get_earnings_calendar("us", date(2026, 10, 26), date(2026, 11, 6), status="all")
    assert [c[1] for c in calls] == ["upcoming", "reported"]
    # Preferreds are excluded server-side by default.
    assert any(f.get("left") == "typespecs" for f in calls[0][2])
    qcom = df[df["symbol"] == "NYSE:QCOM"].iloc[0]
    assert (qcom["status"], qcom["timing"], qcom["gap_session"]) == (
        "confirmed", "amc", date(2026, 11, 5))
    aapl = df[df["symbol"] == "NASDAQ:AAPL"].iloc[0]
    assert aapl["status"] == "reported"
    assert aapl["eps_surprise_%"] == 10.0
    assert aapl["report_date"] == date(2026, 10, 29)


def test_canada_dedupe_and_hk_currency(monkeypatch) -> None:
    def fake_fetch(market, columns, filters, sort_by, sort_order="asc", label=""):
        ts = _ts(2026, 11, 5, 12)
        if market == "canada":
            return [_upcoming("NEO:DOO", "DOO", ts, 0, 10, vol=9e6),
                    _upcoming("TSX:DOO", "DOO", ts, 0, 10, vol=1e3)]
        return [_upcoming("HKEX:388", "388", ts, 0, 13, currency="HKD"),
                _upcoming("HKEX:80388", "80388", ts, 0, 13, currency="CNY")]

    monkeypatch.setattr(ec, "scanner_fetch", fake_fetch)
    ca = get_earnings_calendar("ca", date(2026, 11, 4), date(2026, 11, 6))
    ca, _ = apply_market_filters(ca, "ca", None, True, None, 0, 0, False)
    assert ca["symbol"].tolist() == ["TSX:DOO"]

    hk = get_earnings_calendar("hk", date(2026, 11, 4), date(2026, 11, 6))
    hk, _ = apply_market_filters(hk, "hk", "HKD", False, None, 0, 0, False)
    assert hk["symbol"].tolist() == ["HKEX:388"]


def test_unknown_country_raises() -> None:
    with pytest.raises(ValueError):
        get_earnings_calendar("jp", date(2026, 11, 4), date(2026, 11, 6))


# --------------------------------------------------------------------------
# Open entry orders (``--orders-csv``)
# --------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("gap", "cushion"),
    [(-0.4, ["marketable"]), (0.0, ["marketable"]), (0.01, ["limit-in-gap-range"]),
     (2.0, ["limit-in-gap-range"]), (2.01, []), (None, ["no-data"])],
)
def test_entry_flag_boundaries(gap, cushion) -> None:
    assert entry_flags(1, gap, "confirmed", "bmo", gap_atr=2.0) == [
        "gaps-next-session", *cushion]


def _orders(rows) -> pd.DataFrame:
    cols = ["account", "symbol", "qty", "limit", "close", "atr", "gap_atr"]
    return pd.DataFrame([dict(zip(cols, r)) for r in rows])


def test_entry_join_us_bare_and_neo_twin() -> None:
    orders = _orders([
        ("9", "AAPL", 5, 260.0, 270.0, 5.0, 2.0),
        ("9", "DOO.TO", 10, 55.0, 60.0, 2.0, 2.5),
        ("9", "ZRE.TO", 10, 19.0, 20.0, 0.3, 3.3),     # no report -> no row
    ])
    cal = _calendar([
        {"symbol": "NASDAQ:AAPL", "report_date": date(2026, 11, 5), "timing": "amc",
         "status": "confirmed", "gap_session": date(2026, 11, 6), "eps_est": 2.0},
        {"symbol": "NEO:DOO", "report_date": date(2026, 11, 5), "timing": "bmo",
         "status": "confirmed", "gap_session": date(2026, 11, 5), "eps_est": 1.0},
    ])
    rows = build_entry_rows(orders, cal, date(2026, 11, 4))
    assert [r["symbol"] for r in rows] == ["DOO.TO", "AAPL"]
    assert rows[0]["flags"] == ["gaps-next-session"]           # 2.5 ATR: outside
    assert rows[1]["flags"] == ["reports-soon", "limit-in-gap-range"]


def test_entry_after_close_yesterday_gaps_today() -> None:
    orders = _orders([("9", "AAA", 1, 9.5, 10.0, 1.0, 0.5)])
    cal = _calendar([
        {"symbol": "NYSE:AAA", "report_date": date(2026, 11, 3), "timing": "amc",
         "status": "reported", "gap_session": date(2026, 11, 4), "eps_est": 1.0},
    ])
    rows = build_entry_rows(orders, cal, date(2026, 11, 4))
    assert rows[0]["flags"] == ["gaps-this-session", "limit-in-gap-range"]


def test_entry_gap_recomputed_when_blank() -> None:
    orders = _orders([("9", "AAA", 1, 9.0, 10.0, 0.5, "")])
    cal = _calendar([
        {"symbol": "NYSE:AAA", "report_date": date(2026, 11, 5), "timing": "bmo",
         "status": "confirmed", "gap_session": date(2026, 11, 5), "eps_est": 1.0},
    ])
    row = build_entry_rows(orders, cal, date(2026, 11, 4))[0]
    assert row["gap_atr"] == pytest.approx(2.0)
    assert "limit-in-gap-range" in row["flags"]


def test_entry_sort_soonest_then_threatened_then_nearest() -> None:
    orders = _orders([
        ("9", "AAA", 1, 9.0, 10.0, 1.0, 1.0),
        ("9", "BBB", 1, 9.0, 10.0, 1.0, 0.5),
        ("9", "CCC", 1, 5.0, 10.0, 1.0, 5.0),
        ("9", "DDD", 1, 9.0, 10.0, 1.0, 1.5),
    ])
    d1, d2 = date(2026, 11, 5), date(2026, 11, 6)
    cal = _calendar([
        {"symbol": f"NYSE:{s}", "report_date": d, "timing": "bmo",
         "status": "confirmed", "gap_session": d, "eps_est": 1.0}
        for s, d in [("AAA", d1), ("BBB", d1), ("CCC", d1), ("DDD", d2)]
    ])
    order = [r["symbol"] for r in build_entry_rows(orders, cal, date(2026, 11, 4))]
    assert order == ["BBB", "AAA", "CCC", "DDD"]


def test_cli_rejects_both_book_csvs() -> None:
    result = CliRunner().invoke(
        ec.app, ["--positions-csv", "a.csv", "--orders-csv", "b.csv"]
    )
    assert result.exit_code != 0
