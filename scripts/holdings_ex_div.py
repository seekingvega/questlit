"""Ex-dividend dates falling inside the next few sessions, for the book only.

Answers one question: **which of the things I hold, or have a working order on,
goes ex-dividend this week?** Nothing in the rest of the stack answers it.
``/div-screen`` scans the whole market for *outsized special* dividends and
keeps only rows clearing ``div/atr >= 1.5``; an ordinary quarterly cheque on a
name in the book is invisible to it. ``scripts/position_risk.py`` has no
dividend logic at all.

Two sections, because they are two different facts:

    ┌─ Positions ──── a holding gaps down by roughly the dividend on the
    │                 ex-date, and the cheque is yours if you hold through it
    └─ Orders ─────── a working order may fill on either side of the ex-date,
                      which decides whether the entitlement comes with it

**Stop-family orders are excluded from the orders section.** Any ``orderType``
containing "stop" — ``StopLimit``, ``Stop``, ``TrailStopInPercentage``,
``TrailStopInDollar`` and the trailing-limit variants — is protection on a
position that the Positions section already lists, so including it would print
every holding twice. What is left is genuine entries and exits: ``Limit``,
``Market``, ``LimitOnOpen``, ``LimitOnClose``.

This is **awareness only**. It reports what the calendar says and derives no
judgement: no entitlement arithmetic, no view on whether a drop reaches a stop,
no trade. ``div/atr`` is carried purely so the size of the expected gap is
legible next to the stock's own daily range.

Traps worth keeping:

- **Canada only.** Symbols are matched against TradingView's ``canada`` market.
  A bare ticker with no Canadian suffix is *never* queried, because bare
  tickers collide across borders — ``T`` is Telus in Toronto and AT&T in New
  York, and a blind lookup would report a Telus dividend against a US holding.
  Non-Canadian symbols are named in the "not checked" section instead.
- **Resolution failure is reported, absence is not.** A symbol the scanner
  returns no row for is named loudly; a symbol it *does* carry with no ex-date
  in the window is silently dropped. Those are different facts and a silent
  miss must never read as "pays nothing".
- **Use ``dividends_yield``, not ``dividends_yield_current``** — the latter is
  null for ETFs, and this screen deliberately keeps funds in. It is a trailing
  twelve-month figure divided by the current price, so a collapsing payer shows
  an absurd headline yield (see the data-source appendix in
  ``docs/trade_ideas.md``).
- **Questrade returns every revision of an order**, including superseded
  ``Replaced`` rows inside a ``stateFilter=Open`` response, and scopes the
  orders endpoint to *today* unless given an explicit window. Both traps are
  handled the same way ``scripts/position_risk.py`` handles them, by reusing
  its helpers rather than re-deriving them.

Usage — note this runs as a MODULE, like ``scripts/position_risk.py``::

    uv run python -m scripts.holdings_ex_div --help
    uv run python -m scripts.holdings_ex_div --sessions 5

It must be ``python -m`` because it imports ``questlit``, and the project is not
installed into the venv. Running it by path puts ``scripts/`` on ``sys.path``
instead of the repo root and the imports fail.
"""

from __future__ import annotations

import sys
from datetime import date, datetime, timedelta, timezone
from typing import Any

import pandas as pd
import requests
import typer
from loguru import logger
from rich.console import Console

from questlit.questrade import QuestradeClient
from scripts.position_risk import DEAD_ORDER_STATES, _newest_per_chain
from scripts.tv_dividend_calendar import (
    HEADERS,
    SCANNER_URL,
    _to_date,
    df_to_rich_table,
    to_questrade_symbol,
)

app = typer.Typer(add_completion=False)
console = Console()

logger.remove()
logger.add(sys.stderr, format="<level>{message}</level>", level="INFO")

#: Questrade suffixes that identify a Canadian listing. A symbol without one is
#: out of scope for this screen rather than unresolved.
CANADIAN_SUFFIXES = (".TO", ".VN", ".NE", ".CN")

#: Exchange preference when one ticker is quoted on several Canadian venues and
#: none of them spells back to the book's own symbol. Mirrors
#: ``EXCHANGE_PRIORITY`` in ``scripts/tv_fund_yield_screen.py``.
EXCHANGE_PRIORITY = {"TSX": 0, "TSXV": 1, "CSE": 2, "NEO": 3}

#: Scanner columns, in the order the response packs them into ``d``.
SCANNER_COLUMNS = [
    "name",
    "description",
    "type",
    "close",
    "ATR",
    "currency",
    "dividends_yield",
    "dividend_amount_recent",
    "dividend_ex_date_recent",
    "dividend_payment_date_recent",
    "dividend_amount_upcoming",
    "dividend_ex_date_upcoming",
    "dividend_payment_date_upcoming",
]

#: Hard ceiling on one scanner request. A book is small; this is a guard, not
#: a page size.
MAX_RANGE = 2000

POSITION_COLUMNS = [
    "account",
    "symbol",
    "description",
    "qty",
    "ex_date",
    "payment_date",
    "dividend_amount",
    "div_income",
    "div/atr",
    "yield",
]

ORDER_COLUMNS = [
    "account",
    "symbol",
    "description",
    "side",
    "qty",
    "limit",
    "ex_date",
    "payment_date",
    "dividend_amount",
    "div_income",
    "div/atr",
    "yield",
]

#: CSV merges both sections into one table; ``source`` carries the split.
CSV_COLUMNS = ["source"] + ORDER_COLUMNS

#: The terminal table drops ``description``: ten columns of which one is a
#: company name wraps every row into a paragraph. The CSV keeps it, and the CSV
#: is what the skill reads.
POSITION_TABLE_COLUMNS = [c for c in POSITION_COLUMNS if c != "description"]
ORDER_TABLE_COLUMNS = [c for c in ORDER_COLUMNS if c != "description"]


def session_window(today: date, sessions: int = 5) -> tuple[date, date]:
    """Window from today through ``sessions`` weekdays ahead, inclusive.

    Counts weekdays only, so a window set on a Thursday reaches into the
    following week rather than expiring over the weekend. Exchange holidays are
    **not** modelled: a holiday inside the window simply means it spans one
    more calendar day of lead time than it nominally buys, which is the safe
    direction to be wrong in.

    Today is always included. At 07:00 EST a name going ex *today* is the most
    urgent row on the page, not a stale one — the TSX has not opened.

    Args:
        today: The day the run happens.
        sessions: Weekdays of lookahead beyond today.

    Returns:
        ``(start, end)`` dates, both inclusive.

    Examples:
        >>> session_window(date(2026, 10, 15), 5)      # Thursday
        (datetime.date(2026, 10, 15), datetime.date(2026, 10, 22))
        >>> session_window(date(2026, 10, 16), 5)      # Friday -> skips 2 weekends
        (datetime.date(2026, 10, 16), datetime.date(2026, 10, 23))
        >>> session_window(date(2026, 10, 17), 1)      # Saturday -> next Monday
        (datetime.date(2026, 10, 17), datetime.date(2026, 10, 19))
        >>> session_window(date(2026, 10, 15), 0)
        (datetime.date(2026, 10, 15), datetime.date(2026, 10, 15))
    """
    end = today
    remaining = sessions
    while remaining > 0:
        end += timedelta(days=1)
        if end.weekday() < 5:
            remaining -= 1
    return today, end


def bare_ticker(qt_symbol: str) -> tuple[str, bool]:
    """Strip a Questrade Canadian suffix, reporting whether there was one.

    Args:
        qt_symbol: Questrade ticker, e.g. ``"ORC.B.VN"``.

    Returns:
        ``(ticker, is_canadian)``. ``is_canadian`` is False for a bare ticker,
        which this screen treats as out of scope rather than as a lookup.

    Examples:
        >>> bare_ticker("BCE.TO")
        ('BCE', True)
        >>> bare_ticker("ORC.B.VN")
        ('ORC.B', True)
        >>> bare_ticker("AAPL")
        ('AAPL', False)
        >>> bare_ticker("fts.to")
        ('FTS', True)
    """
    upper = qt_symbol.upper().strip()
    for suffix in CANADIAN_SUFFIXES:
        if upper.endswith(suffix):
            return upper[: -len(suffix)], True
    return upper, False


def is_stop_type(order_type: Any) -> bool:
    """True for any stop-family order type.

    Substring match on "stop" rather than an enumerated set, so a Questrade
    order type this code has not seen — a new trailing variant, say — is
    excluded as protection rather than printed as an entry.

    Examples:
        >>> is_stop_type("StopLimit"), is_stop_type("TrailStopInPercentage")
        (True, True)
        >>> is_stop_type("Limit"), is_stop_type("LimitOnClose"), is_stop_type(None)
        (False, False, False)
    """
    return "stop" in str(order_type or "").lower()


def working_orders(orders: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Live, non-stop orders: one row per order chain.

    Three filters in order — drop terminal states (``Replaced`` among them,
    which Questrade returns *inside* an open-orders response), collapse each
    ``chainId`` to its newest revision, then drop the stop family.

    Args:
        orders: Raw Questrade order dicts for one account.

    Returns:
        The orders worth checking a dividend calendar against.

    Examples:
        >>> working_orders([
        ...     {"symbol": "BCE.TO", "orderType": "Limit", "state": "Accepted",
        ...      "chainId": 1, "id": 1},
        ...     {"symbol": "FTS.TO", "orderType": "StopLimit", "state": "Accepted",
        ...      "chainId": 2, "id": 2},
        ...     {"symbol": "ENB.TO", "orderType": "Limit", "state": "Replaced",
        ...      "chainId": 3, "id": 3},
        ... ])
        [{'symbol': 'BCE.TO', 'orderType': 'Limit', 'state': 'Accepted', 'chainId': 1, 'id': 1}]
        >>> [o["id"] for o in working_orders([
        ...     {"symbol": "A", "orderType": "Limit", "state": "Accepted",
        ...      "chainId": 7, "id": 10, "updateTime": "2026-10-01T09:00:00-04:00"},
        ...     {"symbol": "A", "orderType": "Limit", "state": "Accepted",
        ...      "chainId": 7, "id": 11, "updateTime": "2026-10-02T09:00:00-04:00"},
        ... ])]
        [11]
    """
    live = [
        o
        for o in orders
        if str(o.get("state", "")).lower() not in DEAD_ORDER_STATES
    ]
    return [o for o in _newest_per_chain(live) if not is_stop_type(o.get("orderType"))]


def match_listing(
    qt_symbol: str, candidates: list[dict[str, Any]]
) -> dict[str, Any] | None:
    """Pick the scanner row that corresponds to a book symbol.

    A ticker is often quoted on two Canadian venues at once, with slightly
    different ``close`` and ``ATR``. Preference goes to the listing that spells
    back to the book's own symbol; failing that, to the senior exchange.

    The fallback is load-bearing: Questrade carries NEO-listed names under
    ``.TO``, so ``FEC.TO`` in the book never spells back to the scanner's
    ``NEO:FEC`` and would otherwise find nothing.

    Args:
        qt_symbol: Questrade ticker from the book, e.g. ``"BCE.TO"``.
        candidates: Scanner rows sharing that bare ticker, each with a
            ``symbol`` key of the form ``EXCHANGE:TICKER``.

    Returns:
        The chosen row, or None when ``candidates`` is empty.

    Examples:
        >>> rows = [{"symbol": "NEO:BCE"}, {"symbol": "TSX:BCE"}]
        >>> match_listing("BCE.TO", rows)
        {'symbol': 'TSX:BCE'}
        >>> match_listing("BCE.NE", rows)
        {'symbol': 'NEO:BCE'}
        >>> match_listing("FEC.TO", [{"symbol": "NEO:FEC"}])
        {'symbol': 'NEO:FEC'}
        >>> match_listing("ORC.B.VN", [{"symbol": "NEO:ORC.B"}, {"symbol": "TSXV:ORC.B"}])
        {'symbol': 'TSXV:ORC.B'}
        >>> match_listing("BCE.TO", []) is None
        True
    """
    if not candidates:
        return None
    for row in candidates:
        if to_questrade_symbol(str(row.get("symbol", ""))) == qt_symbol.upper():
            return row
    return min(
        candidates,
        key=lambda r: EXCHANGE_PRIORITY.get(
            str(r.get("symbol", "")).partition(":")[0].upper(), 9
        ),
    )


def pick_ex_event(
    row: dict[str, Any], start: date, end: date
) -> dict[str, Any] | None:
    """Return the dividend whose ex-date lands in ``[start, end]``, if any.

    TradingView splits ex-dates across two field families and moves a row
    between them around the ex-date itself, so both are checked. When both land
    in the window the earlier one wins.

    Args:
        row: A scanner row carrying the ``_recent`` and ``_upcoming`` triples.
        start: Window start, inclusive.
        end: Window end, inclusive.

    Returns:
        ``{"ex_date", "payment_date", "dividend_amount"}``, or None.

    Examples:
        >>> row = {"dividend_amount_recent": 0.1,
        ...        "dividend_ex_date_recent": date(2026, 10, 2),
        ...        "dividend_payment_date_recent": date(2026, 10, 15),
        ...        "dividend_amount_upcoming": 1.5,
        ...        "dividend_ex_date_upcoming": date(2026, 10, 20),
        ...        "dividend_payment_date_upcoming": date(2026, 10, 19)}
        >>> pick_ex_event(row, date(2026, 10, 15), date(2026, 10, 22))
        {'ex_date': datetime.date(2026, 10, 20), 'payment_date': datetime.date(2026, 10, 19), 'dividend_amount': 1.5}
        >>> pick_ex_event(row, date(2026, 10, 1), date(2026, 10, 8))["dividend_amount"]
        0.1
        >>> pick_ex_event(row, date(2026, 11, 1), date(2026, 11, 8)) is None
        True
        >>> pick_ex_event({}, date(2026, 10, 15), date(2026, 10, 22)) is None
        True
    """
    found: list[dict[str, Any]] = []
    for family in ("recent", "upcoming"):
        ex = row.get(f"dividend_ex_date_{family}")
        amount = row.get(f"dividend_amount_{family}")
        if ex is None or amount is None or not (start <= ex <= end):
            continue
        found.append(
            {
                "ex_date": ex,
                "payment_date": row.get(f"dividend_payment_date_{family}"),
                "dividend_amount": amount,
            }
        )
    return min(found, key=lambda e: e["ex_date"]) if found else None


def div_income(qty: Any, amount: Any) -> float | None:
    """Cash the dividend is worth on ``qty`` shares, or None if unknowable.

    Quantity is taken as an absolute value: a short pays the dividend out
    rather than receiving it, and the magnitude is the part worth seeing.

    Examples:
        >>> div_income(100, 0.4375)
        43.75
        >>> div_income(-100, 1.5)
        150.0
        >>> div_income(None, 1.5) is None
        True
        >>> div_income(100, None) is None
        True
    """
    try:
        return round(abs(float(qty)) * float(amount), 2)
    except (TypeError, ValueError):
        return None


def div_over_atr(amount: Any, atr: Any) -> float | None:
    """Dividend as a multiple of the stock's daily range, or None.

    Examples:
        >>> div_over_atr(1.5, 0.5)
        3.0
        >>> div_over_atr(1.5, 0) is None
        True
        >>> div_over_atr(None, 0.5) is None
        True
    """
    try:
        atr_f = float(atr)
        return round(float(amount) / atr_f, 2) if atr_f else None
    except (TypeError, ValueError):
        return None


def fetch_dividend_rows(tickers: list[str], market: str = "canada") -> dict[str, list[dict[str, Any]]]:
    """Look the book's tickers up in TradingView's scanner, by ticker.

    One request, filtered on ``name`` so the response is the book rather than
    the market. Both ex-date field families come back in the same row; no date
    filter is applied server-side, which is what lets a resolved-but-not-paying
    name be told apart from one the scanner does not carry.

    Args:
        tickers: Bare tickers, suffix already stripped.
        market: Scanner market slug.

    Returns:
        Mapping of bare ticker to the listings found for it, possibly several
        across exchanges. Tickers with no listing are absent.
    """
    if not tickers:
        return {}
    payload = {
        "columns": SCANNER_COLUMNS,
        "filter": [{"left": "name", "operation": "in_range", "right": sorted(tickers)}],
        "range": [0, MAX_RANGE],
    }
    resp = requests.post(
        SCANNER_URL.format(market=market), json=payload, headers=HEADERS, timeout=30
    )
    resp.raise_for_status()
    body = resp.json()
    if body.get("totalCount", 0) > MAX_RANGE:
        logger.warning(f"scanner returned more than MAX_RANGE={MAX_RANGE} rows")

    out: dict[str, list[dict[str, Any]]] = {}
    date_fields = {
        "dividend_ex_date_recent",
        "dividend_payment_date_recent",
        "dividend_ex_date_upcoming",
        "dividend_payment_date_upcoming",
    }
    for item in body.get("data", []):
        row: dict[str, Any] = dict(zip(SCANNER_COLUMNS, item["d"]))
        row["symbol"] = item["s"]
        for field in date_fields:
            row[field] = _to_date(row.get(field))
        out.setdefault(str(row["name"]).upper(), []).append(row)
    return out


def _round(value: Any, digits: int) -> Any:
    """Round a vendor float, passing anything unroundable through untouched.

    The scanner returns full float32 noise — a 7.0-cent dividend arrives as
    ``0.0700000003`` — which makes a CSV hard to read for no gain in accuracy.

    Examples:
        >>> _round(0.0700000003, 4), _round(7.019704433, 2)
        (0.07, 7.02)
        >>> _round(None, 2) is None
        True
    """
    try:
        return round(float(value), digits)
    except (TypeError, ValueError):
        return value


def _event_columns(listing: dict[str, Any], event: dict[str, Any], qty: Any) -> dict[str, Any]:
    """Shared dividend columns for one book row."""
    return {
        "description": listing.get("description"),
        "ex_date": event["ex_date"],
        "payment_date": event["payment_date"],
        "dividend_amount": _round(event["dividend_amount"], 4),
        "div_income": div_income(qty, event["dividend_amount"]),
        "div/atr": div_over_atr(event["dividend_amount"], listing.get("ATR")),
        "yield": _round(listing.get("dividends_yield"), 2),
    }


def build_rows(
    positions: list[dict[str, Any]],
    orders_by_account: dict[Any, list[dict[str, Any]]],
    listings: dict[str, list[dict[str, Any]]],
    start: date,
    end: date,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Join the book to the calendar.

    Args:
        positions: Open positions, zero-quantity rows already dropped.
        orders_by_account: Raw Questrade orders keyed by account number.
        listings: Output of :func:`fetch_dividend_rows`.
        start: Window start, inclusive.
        end: Window end, inclusive.

    Returns:
        ``(position_rows, order_rows, unchecked)``. ``unchecked`` names every
        symbol that could not be looked up, with a ``reason`` of
        ``non-canadian`` or ``unresolved`` — absence from the calendar is not a
        reason, since a resolved non-payer is simply quiet.
    """
    position_rows: list[dict[str, Any]] = []
    order_rows: list[dict[str, Any]] = []
    unchecked: dict[str, dict[str, Any]] = {}

    def lookup(symbol: str) -> dict[str, Any] | None:
        ticker, canadian = bare_ticker(symbol)
        if not canadian:
            unchecked.setdefault(
                symbol, {"symbol": symbol, "reason": "non-canadian"}
            )
            return None
        listing = match_listing(symbol, listings.get(ticker, []))
        if listing is None:
            unchecked.setdefault(
                symbol, {"symbol": symbol, "reason": "unresolved"}
            )
        return listing

    for pos in positions:
        symbol = str(pos.get("symbol") or "")
        listing = lookup(symbol)
        if listing is None:
            continue
        event = pick_ex_event(listing, start, end)
        if event is None:
            continue
        qty = pos.get("openQuantity")
        position_rows.append(
            {
                "account": pos.get("accountNumber"),
                "symbol": symbol,
                "qty": qty,
                **_event_columns(listing, event, qty),
            }
        )

    for account, orders in orders_by_account.items():
        for order in working_orders(orders):
            symbol = str(order.get("symbol") or "")
            listing = lookup(symbol)
            if listing is None:
                continue
            event = pick_ex_event(listing, start, end)
            if event is None:
                continue
            qty = order.get("openQuantity") or order.get("totalQuantity")
            order_rows.append(
                {
                    "account": account,
                    "symbol": symbol,
                    "side": order.get("side"),
                    "qty": qty,
                    "limit": order.get("limitPrice"),
                    **_event_columns(listing, event, qty),
                }
            )

    position_rows.sort(key=lambda r: (r["ex_date"], r["symbol"]))
    order_rows.sort(key=lambda r: (r["ex_date"], r["symbol"]))
    return position_rows, order_rows, sorted(
        unchecked.values(), key=lambda r: (r["reason"], r["symbol"])
    )


def _as_frame(rows: list[dict[str, Any]], columns: list[str]) -> pd.DataFrame:
    """Project rows onto a column order, keeping only columns that exist."""
    out = pd.DataFrame(rows)
    return out[[c for c in columns if c in out.columns]]


@app.command()
def main(
    sessions: int = typer.Option(
        5, help="weekdays of lookahead beyond today (today is always included)"
    ),
    account: str | None = typer.Option(
        None, help="restrict to one account number; default is every account"
    ),
    order_lookback_days: int = typer.Option(
        730,
        help="how far back to look for open orders; Questrade defaults this "
        "window to TODAY, which hides every older GTC order",
    ),
    positions_section: bool = typer.Option(
        True, "--positions/--no-positions", help="include the positions section"
    ),
    orders_section: bool = typer.Option(
        True, "--orders/--no-orders", help="include the open-orders section"
    ),
    market: str = typer.Option("canada", help="TradingView scanner market slug"),
    output_format: str = typer.Option("table", "--format", help="table or csv"),
) -> None:
    """Report book symbols going ex-dividend inside the next few sessions.

    Table output comes in two sections, positions then orders, because they
    carry different columns and mean different things. ``--format csv`` emits a
    single table instead, with a ``source`` column carrying the split.
    """
    client = QuestradeClient()
    positions = client.get_all_positions()
    if account:
        positions = [
            p for p in positions if str(p.get("accountNumber")) == str(account)
        ]
    positions = [p for p in positions if float(p.get("openQuantity") or 0)]

    accounts = sorted(
        {str(a.get("number")) for a in client.get_accounts() if a.get("number")}
    )
    if account:
        accounts = [a for a in accounts if a == str(account)]

    # An explicit window is required: with none, Questrade scopes the orders
    # endpoint to today and a GTC order placed last month never comes back.
    order_end = datetime.now(timezone.utc)
    order_start = order_end - timedelta(days=order_lookback_days)
    orders_by_account = (
        {
            acct: client.get_orders(
                acct, start_time=order_start, end_time=order_end, state_filter="Open"
            )
            for acct in accounts
        }
        if orders_section
        else {}
    )

    start, end = session_window(date.today(), sessions)
    book = {str(p.get("symbol") or "") for p in (positions if positions_section else [])}
    for orders in orders_by_account.values():
        book |= {str(o.get("symbol") or "") for o in working_orders(orders)}
    book.discard("")
    tickers = sorted({bare_ticker(s)[0] for s in book if bare_ticker(s)[1]})

    listings = fetch_dividend_rows(tickers, market=market)
    position_rows, order_rows, unchecked = build_rows(
        positions if positions_section else [],
        orders_by_account,
        listings,
        start,
        end,
    )

    logger.info(
        " -> ".join(
            [
                f"{len(book)} book symbol(s) / {len(accounts)} account(s)",
                f"{len(tickers)} Canadian",
                f"{len(position_rows)} position row(s), {len(order_rows)} order row(s)",
            ]
        )
    )
    logger.info(f"ex-date window: {start} .. {end} ({sessions} session(s) ahead)")

    if output_format == "csv":
        merged = [{"source": "position", **r} for r in position_rows] + [
            {"source": "order", **r} for r in order_rows
        ]
        if not merged:
            logger.info("Nothing going ex-dividend in the window.")
        else:
            print(_as_frame(merged, CSV_COLUMNS).to_csv(index=False), end="")
    else:
        if position_rows:
            console.print(
                df_to_rich_table(
                    _as_frame(position_rows, POSITION_TABLE_COLUMNS).round(3).fillna(""),
                    title="Positions going ex-dividend",
                )
            )
        elif positions_section:
            logger.info("No position goes ex-dividend in the window.")
        if order_rows:
            console.print(
                df_to_rich_table(
                    _as_frame(order_rows, ORDER_TABLE_COLUMNS).round(3).fillna(""),
                    title="Open orders going ex-dividend",
                )
            )
        elif orders_section:
            logger.info("No open order is on a symbol going ex-dividend in the window.")

    if unchecked:
        listing = ", ".join(f"{r['symbol']} ({r['reason']})" for r in unchecked)
        logger.warning(f"Not checked — {len(unchecked)} symbol(s): {listing}")


if __name__ == "__main__":
    app()
