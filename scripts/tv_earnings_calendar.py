"""Earnings calendar by market (Canada / US / Hong Kong) from TradingView.

Like the ex-dividend calendar, TradingView's earnings calendar is client-rendered
but fed by the public scanner API (``POST scanner.tradingview.com/{market}/scan``),
so no browser is needed. Two field families are queried and merged:

- **upcoming** — ``earnings_release_next_*``: next report date, before/after-
  market timing, whether the date is confirmed or estimated, EPS/revenue consensus.
- **reported** — ``earnings_release_*`` / ``*_fq``: the last report, actuals and
  the surprise against consensus.

Field decode, per-market defaults and every gotcha are in
``docs/earnings_calendar.md``. The two that change answers:

- **Dates must be read in the exchange's own timezone.** The timestamps carry a
  time of day; a Hong Kong before-open report is stamped 21:00 UTC on the
  *previous* UTC day.
- ``earnings_release_next_calendar_date`` is the **fiscal period end**, not a
  release date.

Two book modes join the calendar to CSVs that ``/pre-open-checks`` already
saved, so neither costs a Questrade call:

- ``--positions-csv`` — ``position_risk --format csv --all``: held positions
  whose stop sits inside a plausible earnings gap.
- ``--orders-csv`` — ``open_orders_exdiv --all --format csv``: open buy-limit
  entries an earnings gap *down* would fill (a gap up cannot fill a buy limit).

Run as a module (it imports sibling scripts)::

    uv run python -m scripts.tv_earnings_calendar --country us --days-ahead 3
    uv run python -m scripts.tv_earnings_calendar --country hk --days-ahead 14
    uv run python -m scripts.tv_earnings_calendar --country ca --status reported \\
        --start 2026-10-26 --end 2026-11-01
    uv run python -m scripts.tv_earnings_calendar --positions-csv risk.csv \\
        --days-ahead 7 --format csv
    uv run python -m scripts.tv_earnings_calendar --orders-csv entries.csv \\
        --days-ahead 7 --format csv
"""

from __future__ import annotations

import sys
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import typer
from loguru import logger
from rich.console import Console

from scripts.open_orders_exdiv import calendar_key_candidates
from scripts.tv_dividend_calendar import (
    COUNTRY_TO_MARKET,
    candles_link,
    df_to_rich_table,
    exclude_symbol_patterns,
    parse_csv_list,
    scanner_fetch,
    to_questrade_symbol,
    tv_link,
)
from scripts.tv_fund_yield_screen import dedupe_listings

app = typer.Typer()
console = Console()

#: Exchange-local timezone per country; report dates are read in this zone.
MARKET_TZ = {
    "ca": "America/Toronto",
    "us": "America/New_York",
    "hk": "Asia/Hong_Kong",
}

#: Per-market universe defaults. See docs/earnings_calendar.md §3 for why.
#: ``currency`` drops HK dual counters (``80388`` in CNY beside ``388``);
#: ``dedupe`` collapses the TSX/NEO twins (NEO is ~half the Canadian rows);
#: US exchanges exclude OTC foreign ordinaries (~30% of US rows).
#: ``min_market_cap`` is in the market's reporting currency.
MARKET_DEFAULTS: dict[str, dict[str, Any]] = {
    "ca": {
        "exchanges": ["TSX", "TSXV", "CSE", "NEO"],
        "currency": None,
        "dedupe": True,
        "min_market_cap": 500e6,
        "link_target": "candles",
    },
    "us": {
        "exchanges": ["NYSE", "NASDAQ", "AMEX"],
        "currency": None,
        "dedupe": False,
        "min_market_cap": 2e9,
        "link_target": "candles",
    },
    "hk": {
        "exchanges": ["HKEX"],
        "currency": "HKD",
        "dedupe": False,
        "min_market_cap": 5e9,
        "link_target": "tv",
    },
}

#: Questrade suffix → calendar country, for the held-position join. A bare
#: ticker is a US listing; Questrade carries no Hong Kong securities.
QT_SUFFIX_COUNTRY = {".TO": "ca", ".VN": "ca", ".CN": "ca", ".NE": "ca"}

STATUSES = ("upcoming", "reported", "all")

_MARKET_COLS = [
    "name",
    "description",
    "close",
    "ATR",
    "average_volume_10d_calc",
    "market_cap_basic",
    "currency",
    "type",
]

#: Upcoming family: (scanner field, output key).
_UPCOMING_COLS = _MARKET_COLS + [
    "earnings_release_next_date",
    "earnings_release_next_time",
    "earnings_publication_type_next_fq",
    "earnings_release_next_calendar_date",
    "earnings_per_share_forecast_next_fq",
    "earnings_per_share_forecast_next_fh",
    "revenue_forecast_next_fq",
    "revenue_forecast_next_fh",
]

_REPORTED_COLS = _MARKET_COLS + [
    "earnings_release_date",
    "earnings_release_time",
    "earnings_publication_type_fq",
    "earnings_release_calendar_date",
    "earnings_per_share_forecast_fq",
    "earnings_per_share_fq",
    "eps_surprise_percent_fq",
    "revenue_forecast_fq",
    "revenue_fq",
    "revenue_surprise_percent_fq",
]

OUTPUT_COLUMNS = [
    "symbol",
    "name",
    "description",
    "report_date",
    "timing",
    "status",
    "gap_session",
    "period_end",
    "eps_est",
    "eps_actual",
    "eps_surprise_%",
    "rev_est",
    "rev_actual",
    "rev_surprise_%",
    "close",
    "atr",
    "atr%",
    "market_cap",
    "avg_dollar_traded_10d",
    "currency",
    "type",
]

TABLE_COLUMNS = [
    "symbol",
    "description",
    "report_date",
    "timing",
    "status",
    "eps_est",
    "eps_actual",
    "eps_surprise_%",
    "rev_surprise_%",
    "mcap_b",
    "qt_symbol",
]

ENTRY_COLUMNS = [
    "account",
    "symbol",
    "qty",
    "limit",
    "close",
    "atr",
    "gap_atr",
    "report_date",
    "timing",
    "status",
    "gap_session",
    "sessions_until",
    "eps_est",
    "flags",
]

HELD_COLUMNS = [
    "account",
    "symbol",
    "report_date",
    "timing",
    "status",
    "gap_session",
    "sessions_until",
    "close",
    "atr",
    "stop",
    "stop_atr",
    "eps_est",
    "flags",
]


# --------------------------------------------------------------------------
# Pure helpers
# --------------------------------------------------------------------------


def decode_timing(code: Any) -> str:
    """Decode TradingView's ``earnings_release[_next]_time`` field.

    Args:
        code: ``-1`` before the open, ``1`` after the close, ``0`` / missing
            when the issuer has not said (the timestamp is then a 12:00 UTC
            placeholder).

    Returns:
        ``"bmo"``, ``"amc"`` or ``"unknown"``.

    Examples:
        >>> decode_timing(-1), decode_timing(1), decode_timing(0), decode_timing(None)
        ('bmo', 'amc', 'unknown', 'unknown')
    """
    try:
        code = int(code)
    except (TypeError, ValueError):
        return "unknown"
    return {-1: "bmo", 1: "amc"}.get(code, "unknown")


def decode_publication(code: Any) -> str:
    """Decode ``earnings_publication_type[_next]_fq`` into a date status.

    Measured 2026-11-03: ``10`` dominates 30–90 days out and always carries an
    unknown time, so it marks an **estimated** date; ``11``/``12``/``13`` are
    confirmed (before open / after close / no time); ``2x`` are reported.

    Args:
        code: The raw publication-type integer.

    Returns:
        ``"estimated"``, ``"confirmed"``, ``"reported"`` or ``"unknown"``.

    Examples:
        >>> [decode_publication(c) for c in (10, 11, 12, 13, 21, 22, None)]
        ['estimated', 'confirmed', 'confirmed', 'confirmed', 'reported', 'reported', 'unknown']
    """
    try:
        code = int(code)
    except (TypeError, ValueError):
        return "unknown"
    if code == 10:
        return "estimated"
    if 11 <= code <= 19:
        return "confirmed"
    if 20 <= code <= 29:
        return "reported"
    return "unknown"


def local_report_date(epoch_s: float | None, tz: str) -> date | None:
    """Convert a scanner timestamp to a calendar date in the exchange's zone.

    Args:
        epoch_s: Unix seconds (with a time of day); ``None`` passes through.
        tz: IANA zone, e.g. ``"Asia/Hong_Kong"``.

    Returns:
        The local date of the report.

    Examples:
        A Hong Kong before-open report stamped 21:00 UTC on 3 Nov is a 4 Nov
        report — reading it in UTC would put it a day early:

        >>> local_report_date(1793739600, "Asia/Hong_Kong")
        datetime.date(2026, 11, 4)
        >>> local_report_date(1793739600, "UTC")
        datetime.date(2026, 11, 3)

        A US after-close report (21:00 UTC = 16:00 EST) stays on its own day:

        >>> local_report_date(1793739600, "America/New_York")
        datetime.date(2026, 11, 3)
        >>> local_report_date(None, "UTC") is None
        True
    """
    if epoch_s is None or (isinstance(epoch_s, float) and np.isnan(epoch_s)):
        return None
    return datetime.fromtimestamp(float(epoch_s), tz=ZoneInfo(tz)).date()


def next_weekday(d: date) -> date:
    """The next Monday–Friday date after ``d`` (holidays are not modelled).

    Examples:
        >>> next_weekday(date(2026, 11, 6))   # Friday -> Monday
        datetime.date(2026, 11, 9)
        >>> next_weekday(date(2026, 11, 3))
        datetime.date(2026, 11, 4)
    """
    d = d + timedelta(days=1)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def previous_weekday(d: date) -> date:
    """The last Monday–Friday date before ``d``.

    Examples:
        >>> previous_weekday(date(2026, 11, 9))   # Monday -> Friday
        datetime.date(2026, 11, 6)
    """
    d = d - timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def gap_session(report_date: date | None, timing: str) -> date | None:
    """First trading session whose open can gap on the report.

    Before-open → the report date itself; after-close → the next weekday.
    An unknown time takes the report date — the earliest the risk can land.
    A weekend-dated report (rare) rolls to the next weekday. Exchange
    holidays are not modelled.

    Args:
        report_date: Local report date.
        timing: Output of :func:`decode_timing`.

    Returns:
        The session date, or ``None`` when ``report_date`` is missing.

    Examples:
        >>> gap_session(date(2026, 11, 4), "bmo")
        datetime.date(2026, 11, 4)
        >>> gap_session(date(2026, 11, 4), "amc")
        datetime.date(2026, 11, 5)
        >>> gap_session(date(2026, 11, 6), "amc")   # Friday after close
        datetime.date(2026, 11, 9)
        >>> gap_session(date(2026, 11, 4), "unknown")
        datetime.date(2026, 11, 4)
        >>> gap_session(date(2026, 11, 7), "bmo")   # Saturday
        datetime.date(2026, 11, 9)
    """
    if report_date is None:
        return None
    if timing == "amc":
        return next_weekday(report_date)
    if report_date.weekday() >= 5:
        return next_weekday(report_date)
    return report_date


def sessions_until(today: date, session: date | None) -> int | None:
    """Weekday sessions from ``today`` until ``session`` (0 = today's session).

    Examples:
        >>> sessions_until(date(2026, 11, 4), date(2026, 11, 4))
        0
        >>> sessions_until(date(2026, 11, 6), date(2026, 11, 9))   # Fri -> Mon
        1
        >>> sessions_until(date(2026, 11, 4), date(2026, 11, 3))
        -1
        >>> sessions_until(date(2026, 11, 4), None) is None
        True
    """
    if session is None:
        return None
    return int(np.busday_count(today, session))


def local_window(start: date, end: date, tz: str) -> tuple[int, int]:
    """Unix-second bounds covering ``start``..``end`` inclusive in zone ``tz``.

    Examples:
        >>> local_window(date(2026, 11, 4), date(2026, 11, 4), "Asia/Hong_Kong")
        (1793721600, 1793807999)
    """
    zone = ZoneInfo(tz)
    start_s = int(datetime.combine(start, time.min, tzinfo=zone).timestamp())
    end_s = int(
        datetime.combine(end + timedelta(days=1), time.min, tzinfo=zone).timestamp()
    )
    return start_s, end_s - 1


def listing_country(qt_symbol: str) -> str | None:
    """Which calendar a Questrade ticker belongs to.

    Examples:
        >>> listing_country("BCE.TO"), listing_country("ORC.B.VN"), listing_country("AAPL")
        ('ca', 'ca', 'us')
        >>> listing_country("BRK.B")
        'us'
        >>> listing_country("") is None
        True
    """
    if not qt_symbol:
        return None
    upper = qt_symbol.upper()
    for suffix, country in QT_SUFFIX_COUNTRY.items():
        if upper.endswith(suffix):
            return country
    return "us"


#: Backwards-compatible name from when only held positions were joined.
held_country = listing_country


def _first_number(*values: Any) -> float | None:
    """First value that is a finite number.

    Examples:
        >>> _first_number(None, float("nan"), 2.5, 3)
        2.5
        >>> _first_number(None) is None
        True
    """
    for v in values:
        if v is None:
            continue
        try:
            f = float(v)
        except (TypeError, ValueError):
            continue
        if not np.isnan(f):
            return f
    return None


def parse_scan_row(item: dict, family: str, tz: str) -> dict[str, Any]:
    """Flatten one scanner ``data`` item into an output row.

    Args:
        item: ``{"s": "EXCHANGE:TICKER", "d": [...]}`` from :func:`scanner_fetch`.
        family: ``"upcoming"`` or ``"reported"`` — picks the column list.
        tz: Exchange zone for :func:`local_report_date`.

    Returns:
        A dict keyed by :data:`OUTPUT_COLUMNS`.

    Examples:
        >>> item = {"s": "HKEX:388", "d": ["388", "HKEX", 377.4, 5.74, 1e6, 4.7e11,
        ...         "HKD", "stock", 1793966400, 0, 13, 1790726400, 3.91, 7.2, 7.9e9,
        ...         None]}
        >>> row = parse_scan_row(item, "upcoming", "Asia/Hong_Kong")
        >>> row["report_date"], row["timing"], row["status"], row["gap_session"]
        (datetime.date(2026, 11, 6), 'unknown', 'confirmed', datetime.date(2026, 11, 6))
        >>> row["period_end"], row["eps_est"], row["avg_dollar_traded_10d"]
        (datetime.date(2026, 9, 30), 3.91, 377400000)
    """
    cols = _UPCOMING_COLS if family == "upcoming" else _REPORTED_COLS
    r = dict(zip(cols, item["d"]))
    close, atr, vol = r["close"], r["ATR"], r["average_volume_10d_calc"]
    base = {
        "symbol": item["s"],
        "name": r["name"],
        "description": r["description"],
        "close": close,
        "atr": atr,
        "atr%": atr * 100 / close if atr and close else None,
        "market_cap": r["market_cap_basic"],
        "avg_dollar_traded_10d": int(vol * close) if vol and close else None,
        "currency": r["currency"],
        "type": r["type"],
    }
    if family == "upcoming":
        report = local_report_date(r["earnings_release_next_date"], tz)
        timing = decode_timing(r["earnings_release_next_time"])
        status = decode_publication(r["earnings_publication_type_next_fq"])
        if status in ("unknown", "reported"):
            # An upcoming date the vendor has not typed is no better than estimated.
            status = "estimated"
        base.update(
            report_date=report,
            timing=timing,
            status=status,
            period_end=local_report_date(r["earnings_release_next_calendar_date"], "UTC"),
            eps_est=_first_number(
                r["earnings_per_share_forecast_next_fq"],
                r["earnings_per_share_forecast_next_fh"],
            ),
            rev_est=_first_number(
                r["revenue_forecast_next_fq"], r["revenue_forecast_next_fh"]
            ),
            eps_actual=None,
            rev_actual=None,
            **{"eps_surprise_%": None, "rev_surprise_%": None},
        )
    else:
        report = local_report_date(r["earnings_release_date"], tz)
        timing = decode_timing(r["earnings_release_time"])
        base.update(
            report_date=report,
            timing=timing,
            status="reported",
            period_end=local_report_date(r["earnings_release_calendar_date"], "UTC"),
            eps_est=r["earnings_per_share_forecast_fq"],
            rev_est=r["revenue_forecast_fq"],
            eps_actual=r["earnings_per_share_fq"],
            rev_actual=r["revenue_fq"],
            **{
                "eps_surprise_%": r["eps_surprise_percent_fq"],
                "rev_surprise_%": r["revenue_surprise_percent_fq"],
            },
        )
    base["gap_session"] = gap_session(report, timing)
    return base


def timing_flags(n_sessions: int | None, status: str, timing: str) -> list[str]:
    """Flags shared by the held and entry joins: when, and how firm.

    The first element is always the session flag; callers insert their own
    cushion flag at index 1 so every mode reads "when, how close, how firm".

    Args:
        n_sessions: :func:`sessions_until` the gap session.
        status: ``estimated`` / ``confirmed`` / ``reported``.
        timing: ``bmo`` / ``amc`` / ``unknown``.

    Examples:
        >>> timing_flags(0, "reported", "amc")
        ['gaps-this-session']
        >>> timing_flags(1, "confirmed", "bmo")
        ['gaps-next-session']
        >>> timing_flags(5, "estimated", "unknown")
        ['reports-soon', 'date-estimated', 'time-unknown']
    """
    if n_sessions is not None and n_sessions <= 0:
        flags = ["gaps-this-session"]
    elif n_sessions == 1:
        flags = ["gaps-next-session"]
    else:
        flags = ["reports-soon"]
    if status == "estimated":
        flags.append("date-estimated")
    if timing == "unknown":
        flags.append("time-unknown")
    return flags


def held_flags(
    n_sessions: int | None,
    stop: float | None,
    stop_atr: float | None,
    status: str,
    timing: str,
    gap_atr: float = 2.0,
) -> list[str]:
    """Flags for one held position with a report in the window.

    Args:
        n_sessions: :func:`sessions_until` the gap session.
        stop: The position's StopLimit price, ``None`` when it holds none.
        stop_atr: Position-risk's signed stop distance in ATRs.
        status: ``estimated`` / ``confirmed`` / ``reported``.
        timing: ``bmo`` / ``amc`` / ``unknown``.
        gap_atr: A stop this many ATRs or closer is inside a plausible
            earnings gap. A heuristic, not a measured move.

    Returns:
        Ordered flag list, timing flag first.

    Examples:
        >>> held_flags(0, 95.0, 1.2, "confirmed", "bmo")
        ['gaps-this-session', 'stop-in-gap-range']
        >>> held_flags(1, 95.0, 2.0, "confirmed", "amc")
        ['gaps-next-session', 'stop-in-gap-range']
        >>> held_flags(1, 95.0, 2.01, "confirmed", "amc")
        ['gaps-next-session']
        >>> held_flags(4, None, None, "estimated", "unknown")
        ['reports-soon', 'no-stop', 'date-estimated', 'time-unknown']
        >>> held_flags(3, 95.0, None, "confirmed", "amc")
        ['reports-soon', 'no-data']
    """
    if stop is None:
        cushion = ["no-stop"]
    elif stop_atr is None:
        cushion = ["no-data"]
    elif stop_atr <= gap_atr:
        cushion = ["stop-in-gap-range"]
    else:
        cushion = []
    flags = timing_flags(n_sessions, status, timing)
    flags[1:1] = cushion
    return flags


def entry_flags(
    n_sessions: int | None,
    gap_atr_value: float | None,
    status: str,
    timing: str,
    gap_atr: float = 2.0,
) -> list[str]:
    """Flags for one open buy-limit entry whose stock reports in the window.

    Only the downside matters: a gap up cannot fill a buy limit, a gap down
    of ``gap_atr_value`` ATRs or more fills it — at the open, on the news.

    Args:
        n_sessions: :func:`sessions_until` the gap session.
        gap_atr_value: ``(close − limit) / atr`` from ``open_orders_exdiv``;
            ``None`` when it had no candles.
        status: ``estimated`` / ``confirmed`` / ``reported``.
        timing: ``bmo`` / ``amc`` / ``unknown``.
        gap_atr: A limit this many ATRs below close or closer is inside a
            plausible earnings gap. A heuristic, not a measured move.

    Returns:
        Ordered flag list: session flag, cushion flag, then date firmness.

    Examples:
        >>> entry_flags(1, 0.66, "confirmed", "bmo")
        ['gaps-next-session', 'limit-in-gap-range']
        >>> entry_flags(1, 0.0, "confirmed", "bmo")
        ['gaps-next-session', 'marketable']
        >>> entry_flags(1, 2.0, "confirmed", "amc"), entry_flags(1, 2.01, "confirmed", "amc")
        (['gaps-next-session', 'limit-in-gap-range'], ['gaps-next-session'])
        >>> entry_flags(4, None, "estimated", "unknown")
        ['reports-soon', 'no-data', 'date-estimated', 'time-unknown']
    """
    if gap_atr_value is None:
        cushion = ["no-data"]
    elif gap_atr_value <= 0:
        cushion = ["marketable"]
    elif gap_atr_value <= gap_atr:
        cushion = ["limit-in-gap-range"]
    else:
        cushion = []
    flags = timing_flags(n_sessions, status, timing)
    flags[1:1] = cushion
    return flags


def _num(value: Any) -> float | None:
    """CSV cell → float, blanks and NaN → ``None``.

    Examples:
        >>> _num(""), _num(float("nan")), _num("1.5")
        (None, None, 1.5)
    """
    return _first_number(value if value != "" else None)


def _missing_date(value: Any) -> bool:
    """True for ``None`` / ``NaN`` / ``NaT`` — what a date cell holds when empty.

    Examples:
        >>> _missing_date(None), _missing_date(float("nan")), _missing_date(date(2026, 1, 1))
        (True, True, False)
    """
    return value is None or bool(pd.isna(value))


def _index_calendar(calendar: pd.DataFrame, today: date) -> dict[str, dict[str, Any]]:
    """Key calendar rows by Questrade ticker, keeping the earliest live gap.

    Rows whose gap session is already past are dropped. Non-NEO rows are seen
    first, so on a TSX/NEO tie the TSX row wins.

    Examples:
        >>> cal = pd.DataFrame({
        ...     "symbol": ["NEO:DOO", "TSX:DOO", "NYSE:AAA", "NYSE:AAA"],
        ...     "gap_session": [date(2026, 11, 5), date(2026, 11, 5),
        ...                     date(2026, 11, 3), date(2027, 2, 3)],
        ... })
        >>> idx = _index_calendar(cal, date(2026, 11, 4))
        >>> idx["DOO.TO"]["symbol"], idx["AAA"]["gap_session"], "DOO.NE" in idx
        ('TSX:DOO', datetime.date(2027, 2, 3), True)
    """
    by_key: dict[str, dict[str, Any]] = {}
    cal = calendar.assign(
        _neo=calendar["symbol"].str.upper().str.startswith("NEO:")
    ).sort_values("_neo", kind="stable")
    for rec in cal.to_dict("records"):
        if _missing_date(rec.get("gap_session")) or rec["gap_session"] < today:
            continue
        key = to_questrade_symbol(rec["symbol"])
        prev = by_key.get(key)
        if prev is None or rec["gap_session"] < prev["gap_session"]:
            by_key[key] = rec
    return by_key


def _match(by_key: dict[str, dict[str, Any]], qt_symbol: str) -> dict[str, Any] | None:
    """Calendar row for a Questrade ticker, trying its ``.TO``/``.NE`` twin.

    Examples:
        >>> _match({"DOO.NE": {"x": 1}}, "DOO.TO")
        {'x': 1}
        >>> _match({}, "AAPL") is None
        True
    """
    return next(
        (by_key[k] for k in calendar_key_candidates(qt_symbol) if k in by_key), None
    )


def build_held_rows(
    positions: pd.DataFrame,
    calendar: pd.DataFrame,
    today: date,
    gap_atr: float = 2.0,
) -> list[dict[str, Any]]:
    """Join held positions to the earnings calendar.

    The calendar side is keyed on ``to_questrade_symbol(symbol)``; each
    position tries ``calendar_key_candidates`` so a ``.TO`` holding matches a
    ``NEO:`` calendar row. Rows whose gap session is already past are dropped;
    positions with nothing in the window produce no row.

    Args:
        positions: ``position_risk --format csv --all`` output.
        calendar: :func:`get_earnings_calendar` output (any status).
        today: The session date the check is run for.
        gap_atr: Passed to :func:`held_flags`.

    Returns:
        One dict per matched position (keyed by :data:`HELD_COLUMNS`, plus
        ``candles_link`` when the positions CSV carries it), soonest first.

    Examples:
        >>> pos = pd.DataFrame({"account": ["1"], "symbol": ["DOO.TO"], "close": [60.0],
        ...                     "atr": [2.0], "stop": [57.0], "stop_atr": [1.5]})
        >>> cal = pd.DataFrame({"symbol": ["NEO:DOO"], "report_date": [date(2026, 11, 4)],
        ...                     "timing": ["bmo"], "status": ["confirmed"],
        ...                     "gap_session": [date(2026, 11, 4)], "eps_est": [1.1]})
        >>> row = build_held_rows(pos, cal, date(2026, 11, 4))[0]
        >>> row["symbol"], row["sessions_until"], row["flags"]
        ('DOO.TO', 0, ['gaps-this-session', 'stop-in-gap-range'])
    """
    if positions.empty or calendar.empty:
        return []
    by_key = _index_calendar(calendar, today)

    rows: list[dict[str, Any]] = []
    for pos in positions.to_dict("records"):
        symbol = str(pos.get("symbol") or "")
        hit = _match(by_key, symbol)
        if hit is None:
            continue
        stop, stop_atr = _num(pos.get("stop")), _num(pos.get("stop_atr"))
        n = sessions_until(today, hit["gap_session"])
        row = {
            "account": pos.get("account"),
            "symbol": symbol,
            "report_date": hit.get("report_date"),
            "timing": hit.get("timing"),
            "status": hit.get("status"),
            "gap_session": hit["gap_session"],
            "sessions_until": n,
            "close": _num(pos.get("close")),
            "atr": _num(pos.get("atr")),
            "stop": stop,
            "stop_atr": stop_atr,
            "eps_est": hit.get("eps_est"),
            "flags": held_flags(
                n, stop, stop_atr, hit.get("status", ""), hit.get("timing", ""), gap_atr
            ),
        }
        if pos.get("candles_link"):
            row["candles_link"] = pos["candles_link"]
        rows.append(row)

    def severity(r: dict[str, Any]) -> tuple:
        threatened = "stop-in-gap-range" in r["flags"]
        sa = r["stop_atr"] if r["stop_atr"] is not None else float("inf")
        return (r["sessions_until"], not threatened, sa, r["symbol"])

    return sorted(rows, key=severity)


def build_entry_rows(
    orders: pd.DataFrame,
    calendar: pd.DataFrame,
    today: date,
    gap_atr: float = 2.0,
) -> list[dict[str, Any]]:
    """Join open buy-limit entries to the earnings calendar.

    The mirror of :func:`build_held_rows` for the orders side, fed by
    ``open_orders_exdiv --all --format csv``. ``gap_atr`` is taken from that
    CSV (computed there from Questrade's 13-period ATR) and recomputed from
    ``close``/``limit``/``atr`` only if the column is blank.

    Args:
        orders: ``open_orders_exdiv --all --format csv`` output.
        calendar: :func:`get_earnings_calendar` output (any status).
        today: The session date the check is run for.
        gap_atr: Passed to :func:`entry_flags`.

    Returns:
        One dict per matched order (:data:`ENTRY_COLUMNS`, plus
        ``candles_link`` when present): soonest first, then threatened, then
        the nearest limit.

    Examples:
        >>> orders = pd.DataFrame({"account": ["9"], "symbol": ["MDA.TO"], "qty": [10],
        ...     "limit": [37.0], "close": [38.3], "atr": [1.98], "gap_atr": [0.66]})
        >>> cal = pd.DataFrame({"symbol": ["TSX:MDA"], "report_date": [date(2026, 11, 5)],
        ...     "timing": ["bmo"], "status": ["confirmed"],
        ...     "gap_session": [date(2026, 11, 5)], "eps_est": [0.29]})
        >>> row = build_entry_rows(orders, cal, date(2026, 11, 4))[0]
        >>> row["sessions_until"], row["flags"]
        (1, ['gaps-next-session', 'limit-in-gap-range'])
    """
    if orders.empty or calendar.empty:
        return []
    by_key = _index_calendar(calendar, today)

    rows: list[dict[str, Any]] = []
    for order in orders.to_dict("records"):
        symbol = str(order.get("symbol") or "")
        hit = _match(by_key, symbol)
        if hit is None:
            continue
        limit, close, atr = (
            _num(order.get("limit")), _num(order.get("close")), _num(order.get("atr"))
        )
        gap = _num(order.get("gap_atr"))
        if gap is None and None not in (limit, close) and atr:
            gap = (close - limit) / atr
        n = sessions_until(today, hit["gap_session"])
        row = {
            "account": order.get("account"),
            "symbol": symbol,
            "qty": order.get("qty"),
            "limit": limit,
            "close": close,
            "atr": atr,
            "gap_atr": gap,
            "report_date": hit.get("report_date"),
            "timing": hit.get("timing"),
            "status": hit.get("status"),
            "gap_session": hit["gap_session"],
            "sessions_until": n,
            "eps_est": hit.get("eps_est"),
            "flags": entry_flags(
                n, gap, hit.get("status", ""), hit.get("timing", ""), gap_atr
            ),
        }
        if isinstance(order.get("candles_link"), str) and order["candles_link"]:
            row["candles_link"] = order["candles_link"]
        rows.append(row)

    def severity(r: dict[str, Any]) -> tuple:
        threatened = bool({"limit-in-gap-range", "marketable"} & set(r["flags"]))
        g = r["gap_atr"] if r["gap_atr"] is not None else float("inf")
        return (r["sessions_until"], not threatened, g, r["symbol"])

    return sorted(rows, key=severity)


# --------------------------------------------------------------------------
# Fetch
# --------------------------------------------------------------------------


def get_earnings_calendar(
    country: str,
    start: date,
    end: date,
    status: str = "upcoming",
    exchanges: list[str] | None = None,
    stocks_only: bool = False,
    include_preferred: bool = False,
) -> pd.DataFrame:
    """Fetch companies reporting in a date window from TradingView.

    No per-market defaults are applied here — the CLI layers them on — so the
    held-position join sees the raw universe.

    Args:
        country: ``ca``, ``us`` or ``hk``.
        start: Window start, inclusive, in the exchange's local zone.
        end: Window end, inclusive.
        status: ``upcoming`` (next report), ``reported`` (last report) or ``all``.
        exchanges: Exchange prefixes filtered server-side; ``None`` keeps all.
        stocks_only: Keep only ``type == "stock"`` (drops funds, CDRs/ADRs).
        include_preferred: Keep preferred shares. Off by default: they come
            back as ``type == "stock"``, carry the parent's report date and
            market cap, and are 30% of the Canadian calendar (211 of 702 rows
            on 2026-11-04). Filtered server-side on ``typespecs``.

    Returns:
        DataFrame with :data:`OUTPUT_COLUMNS`, sorted by ``report_date`` then
        ``market_cap`` descending.

    Raises:
        ValueError: On an unknown country or status.
    """
    country = country.lower()
    market = COUNTRY_TO_MARKET.get(country)
    if market is None or country not in MARKET_TZ:
        raise ValueError(f"unsupported country {country!r}; supported: {sorted(MARKET_TZ)}")
    if status not in STATUSES:
        raise ValueError(f"status must be one of {STATUSES}, got {status!r}")
    tz = MARKET_TZ[country]
    start_s, end_s = local_window(start, end, tz)

    extra: list[dict] = []
    if exchanges:
        extra.append(
            {"left": "exchange", "operation": "in_range",
             "right": sorted(parse_csv_list(exchanges))}
        )
    if stocks_only:
        extra.append({"left": "type", "operation": "equal", "right": "stock"})
    if not include_preferred:
        extra.append(
            {"left": "typespecs", "operation": "has_none_of", "right": ["preferred"]}
        )

    families = {
        "upcoming": ("earnings_release_next_date", _UPCOMING_COLS),
        "reported": ("earnings_release_date", _REPORTED_COLS),
    }
    wanted = list(families) if status == "all" else [status]
    rows: list[dict[str, Any]] = []
    for family in wanted:
        field, cols = families[family]
        filters = [{"left": field, "operation": "in_range", "right": [start_s, end_s]}]
        data = scanner_fetch(market, cols, filters + extra, field, label=family)
        rows += [parse_scan_row(item, family, tz) for item in data]

    df = pd.DataFrame(rows, columns=OUTPUT_COLUMNS)
    if df.empty:
        return df
    return (
        df.sort_values(["report_date", "market_cap"], ascending=[True, False])
        .reset_index(drop=True)
    )


def apply_market_filters(
    df: pd.DataFrame,
    country: str,
    currency: str | None,
    dedupe: bool,
    exclude: list[str] | None,
    min_market_cap: float,
    min_dollar_traded: float,
    confirmed_only: bool,
) -> tuple[pd.DataFrame, list[str]]:
    """Universe and floor filters, returning the frame and a funnel trail.

    Examples:
        >>> df = pd.DataFrame({
        ...     "symbol": ["TSX:DOO", "NEO:DOO", "HKEX:80388"],
        ...     "name": ["DOO", "DOO", "80388"],
        ...     "currency": ["CAD", "CAD", "CNY"],
        ...     "market_cap": [9e9, 9e9, 4e11],
        ...     "avg_dollar_traded_10d": [5e6, 9e6, 1e6],
        ...     "status": ["confirmed", "confirmed", "estimated"],
        ...     "report_date": [date(2026, 11, 4)] * 3,
        ... })
        >>> out, trail = apply_market_filters(df, "ca", None, True, None, 0, 0, False)
        >>> sorted(out["symbol"])
        ['HKEX:80388', 'TSX:DOO']
        >>> out, _ = apply_market_filters(df, "hk", "HKD", False, None, 0, 0, False)
        >>> out.empty
        True
    """
    trail = [f"{len(df)} fetched"]
    if exclude:
        df = exclude_symbol_patterns(df, exclude)
        trail.append(f"{len(df)} after exclude")
    if currency:
        df = df[df["currency"] == currency.upper()].reset_index(drop=True)
        trail.append(f"{len(df)} in {currency.upper()}")
    if dedupe and not df.empty:
        df = dedupe_listings(df).sort_values(
            ["report_date", "market_cap"], ascending=[True, False]
        ).reset_index(drop=True)
        trail.append(f"{len(df)} after TSX/NEO dedupe")
    if min_market_cap:
        df = df[pd.to_numeric(df["market_cap"], errors="coerce") >= min_market_cap]
        trail.append(f"{len(df)} >= mcap {min_market_cap:,.0f}")
    if min_dollar_traded:
        df = df[
            pd.to_numeric(df["avg_dollar_traded_10d"], errors="coerce") >= min_dollar_traded
        ]
        trail.append(f"{len(df)} >= {min_dollar_traded:,.0f}/day traded")
    if confirmed_only:
        df = df[df["status"] != "estimated"]
        trail.append(f"{len(df)} confirmed")
    return df.reset_index(drop=True), trail


def _read_book(path: str) -> pd.DataFrame:
    """Read a ``position_risk`` / ``open_orders_exdiv`` CSV (``-`` = stdin)."""
    src = sys.stdin if path == "-" else path
    return pd.read_csv(src, dtype={"account": str, "symbol": str})


#: Old name, kept for callers that predate the orders mode.
_read_positions = _read_book


def _book_calendar(
    symbols: pd.Series, today: date, days_ahead: int
) -> tuple[pd.DataFrame, list[str]]:
    """Fetch the CA/US calendars the book's tickers need, one session back.

    Starting one session back keeps an after-close report from yesterday —
    which gaps at today's open — in the join. Both families are fetched with
    no floors: this is a lookup of what you hold or bid for, not a screen.
    """
    countries = sorted({c for c in symbols.fillna("").map(listing_country) if c})
    frames = [
        get_earnings_calendar(
            country, previous_weekday(today), today + timedelta(days=days_ahead),
            status="all",
        )
        for country in countries
    ]
    calendar = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    return calendar, countries


def _emit(rows: list[dict[str, Any]], columns: list[str], title: str, fmt: str) -> None:
    """Print joined rows as CSV or a rich table (table drops the link column)."""
    out = pd.DataFrame(rows)
    out["flags"] = out["flags"].apply(" ".join)
    cols = columns + (["candles_link"] if "candles_link" in out.columns else [])
    out = out[[c for c in cols if c in out.columns]]
    if fmt == "csv":
        print(out.to_csv(index=False), end="")
    else:
        console.print(
            df_to_rich_table(
                out.drop(columns="candles_link", errors="ignore").round(3).fillna(""),
                title=title,
            )
        )


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def _run_held(
    positions_csv: str,
    days_ahead: int,
    gap_atr: float,
    output_format: str,
) -> None:
    """Held-position mode: join a position-risk CSV to the earnings calendar."""
    positions = _read_book(positions_csv)
    if positions.empty:
        logger.warning("Positions CSV is empty.")
        return
    today = date.today()
    calendar, countries = _book_calendar(positions["symbol"], today, days_ahead)
    rows = build_held_rows(positions, calendar, today, gap_atr=gap_atr)

    threatened = [r for r in rows if "stop-in-gap-range" in r["flags"]]
    logger.info(
        f"{len(positions)} position(s) checked in {', '.join(countries) or 'no market'}"
        f" (Hong Kong not covered) -> {len(rows)} report(s) by "
        f"{today + timedelta(days=days_ahead)} -> {len(threatened)} stop(s) within "
        f"{gap_atr} ATR"
    )
    if not rows:
        logger.info("No held position reports earnings in the window.")
        return
    _emit(rows, HELD_COLUMNS, "Earnings on Held Positions", output_format)


def _run_entries(
    orders_csv: str,
    days_ahead: int,
    gap_atr: float,
    output_format: str,
) -> None:
    """Entry-order mode: join an ``open_orders_exdiv --all`` CSV to the calendar."""
    orders = _read_book(orders_csv)
    if orders.empty:
        logger.warning("Orders CSV is empty.")
        return
    today = date.today()
    calendar, countries = _book_calendar(orders["symbol"], today, days_ahead)
    rows = build_entry_rows(orders, calendar, today, gap_atr=gap_atr)

    threatened = [
        r for r in rows if {"limit-in-gap-range", "marketable"} & set(r["flags"])
    ]
    logger.info(
        f"{len(orders)} entry order(s) checked in {', '.join(countries) or 'no market'}"
        f" (Hong Kong not covered) -> {len(rows)} report(s) by "
        f"{today + timedelta(days=days_ahead)} -> {len(threatened)} limit(s) within "
        f"{gap_atr} ATR"
    )
    if not rows:
        logger.info("No open entry order's stock reports earnings in the window.")
        return
    _emit(rows, ENTRY_COLUMNS, "Earnings on Open Entry Orders", output_format)


@app.command()
def main(
    country: str = typer.Option("us", help=f"one of {sorted(MARKET_TZ)}"),
    days_ahead: int | None = typer.Option(
        None, help="window of today..today+N days (default 7 when no dates given)"
    ),
    start: datetime | None = typer.Option(None, formats=["%Y-%m-%d"], help="YYYY-MM-DD"),
    end: datetime | None = typer.Option(None, formats=["%Y-%m-%d"], help="YYYY-MM-DD"),
    status: str = typer.Option(
        "upcoming", help="upcoming (next report), reported (last report), or all"
    ),
    exchanges: list[str] | None = typer.Option(
        None,
        help="exchange prefixes; default per market (US drops OTC). "
        "e.g. NYSE,NASDAQ,AMEX,OTC",
    ),
    stocks_only: bool = typer.Option(
        False, help="keep only common stocks (drops funds, CDRs, ADRs)"
    ),
    include_preferred: bool = typer.Option(
        False, help="keep preferred shares (they repeat the parent's report)"
    ),
    exclude: list[str] | None = typer.Option(
        None, help="drop tickers containing these substrings"
    ),
    currency: str | None = typer.Option(
        None, help="keep only this currency; HK defaults to HKD. 'any' disables"
    ),
    min_market_cap: float | None = typer.Option(
        None, help="market-cap floor in local currency; default per market, 0 disables"
    ),
    min_dollar_traded: float = typer.Option(0, help="10-day avg dollar volume floor"),
    confirmed_only: bool = typer.Option(False, help="drop estimated report dates"),
    top_n: int | None = typer.Option(None, help="keep only the first N rows"),
    links: bool = typer.Option(False, help="print a link per row"),
    link_target: str | None = typer.Option(
        None, help="candles (QuestLit, adds qt_symbol) or tv; default per market"
    ),
    app_url: str = typer.Option("http://localhost:8501", help="QuestLit base URL"),
    positions_csv: str | None = typer.Option(
        None,
        help="held-position mode: a `position_risk --format csv --all` file, "
        "or - for stdin. Ignores the screen options above.",
    ),
    orders_csv: str | None = typer.Option(
        None,
        help="entry-order mode: an `open_orders_exdiv --all --format csv` file, "
        "or - for stdin. Ignores the screen options above.",
    ),
    gap_atr: float = typer.Option(
        2.0,
        help="held/entry mode: flag a stop, or a buy limit, within this many "
        "ATRs of price",
    ),
    output_format: str = typer.Option("table", "--format", help="table or csv"),
) -> None:
    """Print companies reporting earnings in a window, or the held positions /
    open entry orders whose stock does."""
    if positions_csv and orders_csv:
        raise typer.BadParameter("pass --positions-csv or --orders-csv, not both")
    if orders_csv:
        _run_entries(orders_csv, days_ahead if days_ahead is not None else 7,
                     gap_atr, output_format)
        return
    if positions_csv:
        _run_held(positions_csv, days_ahead if days_ahead is not None else 7,
                  gap_atr, output_format)
        return

    country = country.lower()
    if country not in MARKET_DEFAULTS:
        raise typer.BadParameter(f"--country must be one of {sorted(MARKET_DEFAULTS)}")
    if status not in STATUSES:
        raise typer.BadParameter(f"--status must be one of {STATUSES}")
    defaults = MARKET_DEFAULTS[country]
    link_target = link_target or defaults["link_target"]
    if link_target not in ("candles", "tv"):
        raise typer.BadParameter("--link-target must be 'candles' or 'tv'")

    today = date.today()
    if days_ahead is not None:
        if start or end:
            raise typer.BadParameter("--days-ahead cannot be combined with --start/--end")
        start_d, end_d = today, today + timedelta(days=days_ahead)
    else:
        start_d = start.date() if start else today
        end_d = end.date() if end else start_d + timedelta(days=7)

    df = get_earnings_calendar(
        country, start_d, end_d, status=status,
        exchanges=exchanges or defaults["exchanges"], stocks_only=stocks_only,
        include_preferred=include_preferred,
    )
    cur = defaults["currency"] if currency is None else currency
    cur = None if cur and cur.lower() == "any" else cur
    df, trail = apply_market_filters(
        df,
        country,
        currency=cur,
        dedupe=defaults["dedupe"],
        exclude=exclude,
        min_market_cap=defaults["min_market_cap"] if min_market_cap is None else min_market_cap,
        min_dollar_traded=min_dollar_traded,
        confirmed_only=confirmed_only,
    )
    logger.info(" -> ".join(trail))
    df = df.head(top_n) if top_n else df
    if df.empty:
        logger.warning("No earnings reports left in the window.")
        return

    df["mcap_b"] = pd.to_numeric(df["market_cap"], errors="coerce") / 1e9
    if link_target == "candles":
        df["qt_symbol"] = df["symbol"].map(to_questrade_symbol)
        if links:
            df["candles_link"] = df["qt_symbol"].map(lambda s: candles_link(s, app_url))
    elif links:
        df["tv_link"] = df["symbol"].map(tv_link)

    title = f"Earnings Calendar ({country.upper()}, {start_d} .. {end_d}, {status})"
    if output_format == "csv":
        print(df.to_csv(index=False), end="")
    else:
        shown = [c for c in TABLE_COLUMNS if c in df.columns]
        console.print(df_to_rich_table(df[shown].round(3).fillna(""), title=title))
        if links:
            col = "tv_link" if link_target == "tv" else "candles_link"
            for row in df.itertuples():
                logger.info(f"{row.symbol}: {getattr(row, col)}")
    logger.info(f"{len(df)} rows")


if __name__ == "__main__":
    app()
