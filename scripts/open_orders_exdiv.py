"""Open buy-limit entry orders checked against the ex-dividend calendar.

The mirror image of the position check in ``scripts/position_risk.py``. There,
the question is whether an ex-dividend drop can trigger a **stop** on a position
you hold. Here it is whether that same mechanical drop can fill a **buy limit**
you have resting below the market — in which case you buy ex-dividend at a price
you set while the stock was cum, and the "dip" that filled you was the dividend
leaving the price.

Scope is deliberately narrow:

* **Buy Limit orders only** — plain resting bids and the entry leg of a bracket.
  Buy-stop breakouts and short entries are out (rare in this book), and every
  exit order (stop-losses, take-profits) is out by definition.
* **Canadian listings only.** The calendar call is ``--country ca``; a symbol
  with any other suffix is reported ``not-covered`` rather than silently skipped.

Three Questrade behaviours shape the implementation, two of them shared with
``position_risk`` and documented there:

* **Accounts are enumerated from ``get_accounts()``, not from positions.** An
  entry order is, by nature, on a symbol you do not hold yet, and it may sit in
  an account that holds nothing at all. ``position_risk`` derives its account
  loop from positions and so would never see it.
* **Each order chain is collapsed to its newest revision *before* dead states
  are dropped.** Questrade returns every revision; filtering dead states first
  would remove a chain's final ``Canceled`` row and leave an older ``Activated``
  row looking live. That is exactly what hid the cancellation of a stop on
  2026-10-05.
* **A bracket's child legs sit in ``ContingentOrder`` state** until the entry
  fills. That single state check separates the entry leg from its stop and
  target without any leg-linking.

Usage — this runs as a MODULE, like the other ``scripts/`` tools::

    uv run python -m scripts.open_orders_exdiv
    uv run python -m scripts.open_orders_exdiv --all --format csv --links

It must be ``python -m`` because it imports ``questlit`` and sibling scripts and
the project is not installed into the venv.

Output is tiered. A row is **loud** when the ex-drop alone reaches the limit
(``close − dividend ≤ limit``) or the limit already sits at or above the market;
every other entry order going ex inside the window is listed quietly. ``--all``
prints the whole live entry book, ex-date or not.
"""

from __future__ import annotations

import sys
from datetime import date, datetime, timedelta, timezone
from typing import Any

import pandas as pd
import typer
from loguru import logger
from rich.console import Console

from questlit.questrade import QuestradeClient
from scripts.position_risk import (
    CONTINGENT_ORDER_STATE,
    DEAD_ORDER_STATES,
    _fetch_metrics,
    _is_number,
    _newest_per_chain,
)
from scripts.tv_dividend_calendar import (
    candles_link,
    df_to_rich_table,
    get_dividend_calendar,
    to_questrade_symbol,
)

app = typer.Typer(add_completion=False)
console = Console()

logger.remove()
logger.add(sys.stderr, format="<level>{message}</level>", level="INFO")

#: The only order type treated as an entry here.
ENTRY_ORDER_TYPE = "limit"

#: Sides that open or add to a long.
ENTRY_SIDES = {"buy", "bto"}

#: Questrade suffixes the Canadian calendar can be joined to.
CANADIAN_SUFFIXES = (".TO", ".VN", ".NE", ".CN")

#: Flags, loudest first. ``ex-soon`` marks any row with an ex-date inside the
#: window; the two above it are the ones that change a decision.
FLAG_RANK = {"drop-reaches-limit": 0, "marketable": 1, "ex-soon": 2}

TABLE_COLUMNS = [
    "account",
    "type",
    "symbol",
    "qty",
    "limit",
    "close",
    "atr",
    "gap",
    "gap_atr",
    "ex_date",
    "payment_date",
    "dividend",
    "ex_drop_atr",
    "flags",
]
CSV_COLUMNS = TABLE_COLUMNS + ["candles_link"]


def live_orders(orders: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Reduce a raw Questrade order list to the orders actually working.

    Collapses every ``chainId`` to its newest revision **first**, then drops
    chains whose newest revision is dead, contingent, or fully filled. The
    order of those two steps is the whole point: filtering dead states before
    collapsing removes a chain's final ``Canceled`` row and lets an older
    ``Activated`` revision survive as though it were live.

    Args:
        orders: Raw order dicts from ``get_orders(..., state_filter="Open")``.

    Returns:
        One working order per chain, in input order.

    Examples:
        A chain edited then cancelled leaves nothing live, even though its
        earlier ``Activated`` row is still in the response:

        >>> chain = [
        ...     {"chainId": 1, "id": 1, "updateTime": "2026-10-01T09:00:00",
        ...      "state": "Activated", "totalQuantity": 10, "filledQuantity": 0},
        ...     {"chainId": 1, "id": 2, "updateTime": "2026-10-05T08:46:31",
        ...      "state": "Canceled", "totalQuantity": 10, "filledQuantity": 0},
        ... ]
        >>> live_orders(chain)
        []

        Two revisions stamped the same millisecond: ``id`` breaks the tie and
        the replacement wins over the replaced row.

        >>> tied = [
        ...     {"chainId": 7, "id": 1901504836, "updateTime": "2026-10-09T10:40:51",
        ...      "state": "Replaced", "limitPrice": 64.85, "totalQuantity": 40},
        ...     {"chainId": 7, "id": 1918632750, "updateTime": "2026-10-09T10:40:51",
        ...      "state": "Accepted", "limitPrice": 67.10, "totalQuantity": 40},
        ... ]
        >>> [o["limitPrice"] for o in live_orders(tied)]
        [67.1]

        A bracket's stop leg waiting on its entry is not a working order:

        >>> live_orders([{"id": 3, "state": "ContingentOrder", "totalQuantity": 5}])
        []
    """
    out: list[dict[str, Any]] = []
    for order in _newest_per_chain(list(orders)):
        state = str(order.get("state") or "").lower()
        if state in DEAD_ORDER_STATES or state == CONTINGENT_ORDER_STATE:
            continue
        total = float(order.get("totalQuantity") or 0)
        filled = float(order.get("filledQuantity") or 0)
        if total and filled >= total:
            continue
        out.append(order)
    return out


def is_buy_limit_entry(order: dict[str, Any], held_qty: float | None) -> bool:
    """Decide whether an order would open or add to a long position.

    Args:
        order: A single working order.
        held_qty: The account's current open quantity in the symbol, or
            ``None`` when nothing is held.

    Returns:
        ``True`` for a ``Limit`` ``Buy`` with a numeric limit on a symbol that
        is flat or long. A buy against a **short** position is a cover, not an
        entry, and returns ``False``.

    Examples:
        >>> bid = {"orderType": "Limit", "side": "Buy", "limitPrice": 67.1}
        >>> is_buy_limit_entry(bid, None)
        True
        >>> is_buy_limit_entry(bid, 40)
        True
        >>> is_buy_limit_entry(bid, -40)
        False
        >>> is_buy_limit_entry({"orderType": "StopLimit", "side": "Buy",
        ...                     "limitPrice": 70.0}, None)
        False
        >>> is_buy_limit_entry({"orderType": "Limit", "side": "Sell",
        ...                     "limitPrice": 70.0}, None)
        False
    """
    if str(order.get("orderType") or "").lower() != ENTRY_ORDER_TYPE:
        return False
    if str(order.get("side") or "").lower() not in ENTRY_SIDES:
        return False
    if not _is_number(order.get("limitPrice")):
        return False
    if held_qty is not None and float(held_qty) < 0:
        return False
    return True


def classify_entry(close: float, limit: float, dividend: float) -> str:
    """Say what the ex-dividend drop does to a resting buy limit.

    Args:
        close: Last completed close.
        limit: The order's limit price.
        dividend: The upcoming dividend per share.

    Returns:
        ``"marketable"`` when the limit already sits at or above the market
        (it fills at the next open regardless of the dividend);
        ``"drop-reaches-limit"`` when the mechanical drop alone brings price to
        the limit, i.e. ``close − dividend ≤ limit``; otherwise ``"clear"``.

    Examples:
        >>> classify_entry(close=20.00, limit=19.50, dividend=0.60)
        'drop-reaches-limit'
        >>> classify_entry(close=20.00, limit=19.40, dividend=0.60)
        'drop-reaches-limit'
        >>> classify_entry(close=20.00, limit=19.30, dividend=0.60)
        'clear'
        >>> classify_entry(close=20.00, limit=20.00, dividend=0.60)
        'marketable'
    """
    if limit >= close:
        return "marketable"
    if close - dividend <= limit:
        return "drop-reaches-limit"
    return "clear"


def calendar_key_candidates(qt_symbol: str) -> list[str]:
    """Questrade tickers to try when joining an order to the calendar.

    ``to_questrade_symbol`` maps a ``NEO:`` listing to ``.NE``, but Questrade
    itself lists NEO names as ``.TO`` (and the reverse mapping is possible on a
    dual listing), so each suffix also tries the other.

    Args:
        qt_symbol: The order's Questrade symbol.

    Returns:
        The symbol itself first, then its twin suffix if it has one.

    Examples:
        >>> calendar_key_candidates("DOO.TO")
        ['DOO.TO', 'DOO.NE']
        >>> calendar_key_candidates("DOO.NE")
        ['DOO.NE', 'DOO.TO']
        >>> calendar_key_candidates("ORC.B.VN")
        ['ORC.B.VN']
    """
    upper = qt_symbol.upper()
    if upper.endswith(".TO"):
        return [qt_symbol, qt_symbol[:-3] + ".NE"]
    if upper.endswith(".NE"):
        return [qt_symbol, qt_symbol[:-3] + ".TO"]
    return [qt_symbol]


def is_covered(qt_symbol: str) -> bool:
    """Whether the Canadian calendar can be joined to this symbol at all.

    Examples:
        >>> is_covered("CNQ.TO"), is_covered("ORC.B.VN"), is_covered("AAPL")
        (True, True, False)
    """
    return qt_symbol.upper().endswith(CANADIAN_SUFFIXES)


def build_order_rows(
    orders_by_account: dict[Any, list[dict[str, Any]]],
    account_types: dict[Any, str],
    held_qty: dict[tuple[Any, str], float],
    calendar_by_key: dict[str, dict[str, Any]],
    metrics_by_symbol: dict[str, dict[str, Any] | None],
) -> list[dict[str, Any]]:
    """Join every working buy-limit entry to the calendar and the last bar.

    Args:
        orders_by_account: Raw ``get_orders`` output per account number.
        account_types: Account number → account type label.
        held_qty: ``(account, symbol)`` → open quantity, for the cover check.
        calendar_by_key: Questrade symbol → calendar row (``dividend_amount``,
            ``ex_date``, ``payment_date``), one per symbol, earliest ex-date.
        metrics_by_symbol: Output of ``position_risk._fetch_metrics``.

    Returns:
        One row per entry order with price fields, calendar fields and flags.

    Examples:
        >>> orders = {"A": [{"chainId": 1, "id": 1, "state": "Accepted",
        ...     "orderType": "Limit", "side": "Buy", "symbol": "X.TO",
        ...     "limitPrice": 19.5, "totalQuantity": 10, "filledQuantity": 0}]}
        >>> cal = {"X.TO": {"dividend_amount": 0.6, "ex_date": "2026-10-30",
        ...     "payment_date": "2026-11-16"}}
        >>> met = {"X.TO": {"close": 20.0, "atr": 0.5}}
        >>> row = build_order_rows(orders, {"A": "TFSA"}, {}, cal, met)[0]
        >>> row["gap"], row["gap_atr"], row["ex_drop_atr"], row["flags"]
        (0.5, 1.0, 1.2, ['drop-reaches-limit', 'ex-soon'])
        >>> build_order_rows(orders, {"A": "TFSA"}, {}, {}, {"X.TO": None})[0]["flags"]
        ['no-data']
    """
    rows: list[dict[str, Any]] = []
    for account, raw in orders_by_account.items():
        for order in live_orders(raw):
            symbol = order.get("symbol")
            if not symbol or not is_buy_limit_entry(
                order, held_qty.get((account, symbol))
            ):
                continue
            total = float(order.get("totalQuantity") or 0)
            filled = float(order.get("filledQuantity") or 0)
            limit = float(order["limitPrice"])
            row: dict[str, Any] = {
                "account": account,
                "type": account_types.get(account),
                "symbol": symbol,
                "qty": total - filled,
                "limit": limit,
                "close": None,
                "atr": None,
                "gap": None,
                "gap_atr": None,
                "ex_date": None,
                "payment_date": None,
                "dividend": None,
                "ex_drop_atr": None,
                "flags": [],
            }
            flags: list[str] = row["flags"]

            if not is_covered(symbol):
                flags.append("not-covered")

            metrics = metrics_by_symbol.get(symbol)
            close = atr = None
            if metrics and _is_number(metrics.get("close")):
                close = float(metrics["close"])
                atr = metrics.get("atr") if _is_number(metrics.get("atr")) else None
                row["close"] = close
                row["atr"] = atr
                row["gap"] = round(close - limit, 6)
                row["gap_atr"] = round((close - limit) / atr, 6) if atr else None
            else:
                flags.append("no-data")

            cal = next(
                (
                    calendar_by_key[k]
                    for k in calendar_key_candidates(symbol)
                    if k in calendar_by_key
                ),
                None,
            )
            if cal is not None and _is_number(cal.get("dividend_amount")):
                dividend = float(cal["dividend_amount"])
                row["ex_date"] = str(cal.get("ex_date"))
                row["payment_date"] = str(cal.get("payment_date"))
                row["dividend"] = dividend
                row["ex_drop_atr"] = round(dividend / atr, 6) if atr else None
                if close is not None:
                    verdict = classify_entry(close, limit, dividend)
                    if verdict != "clear":
                        flags.append(verdict)
                flags.append("ex-soon")
            rows.append(row)
    return rows


def _severity(row: dict[str, Any]) -> tuple[int, str]:
    """Sort key: loudest flag first, then by ex-date.

    Examples:
        >>> _severity({"flags": ["drop-reaches-limit", "ex-soon"], "ex_date": "x"})[0]
        0
        >>> _severity({"flags": ["ex-soon"], "ex_date": "2026-11-01"})
        (2, '2026-11-01')
        >>> _severity({"flags": [], "ex_date": None})[0]
        3
    """
    flags = row.get("flags") or []
    rank = min((FLAG_RANK[f] for f in flags if f in FLAG_RANK), default=3)
    return (rank, row.get("ex_date") or "9999-99-99")


def _as_frame(rows: list[dict[str, Any]], columns: list[str]) -> pd.DataFrame:
    """Order rows by severity and flatten the flag list for display."""
    out = pd.DataFrame(sorted(rows, key=_severity))
    out["flags"] = out["flags"].apply(" ".join)
    return out[[c for c in columns if c in out.columns]]


@app.command()
def main(
    days_ahead: int = typer.Option(
        14, help="look for ex-dates from today through today + N calendar days"
    ),
    order_lookback_days: int = typer.Option(
        730,
        help="how far back to look for open orders; Questrade defaults this "
        "window to TODAY, which hides every older GTC order",
    ),
    account: str | None = typer.Option(
        None, help="restrict to one account number; default is every account"
    ),
    atr_period: int = typer.Option(13, help="ATR lookback in daily bars"),
    lookback_days: int = typer.Option(
        200, help="daily candle history to request (ATR warm-up)"
    ),
    show_all: bool = typer.Option(
        False, "--all", help="print every live buy-limit entry, ex-date or not"
    ),
    links: bool = typer.Option(False, help="add a Candles-page deep link per row"),
    app_url: str = typer.Option("http://localhost:8501", help="QuestLit base URL"),
    output_format: str = typer.Option("table", "--format", help="table or csv"),
) -> None:
    """Report open buy-limit entries whose stock goes ex-dividend soon.

    Table output is two sections: the orders the ex-drop can reach, then a
    compact line listing the other entries going ex in the window. ``--format
    csv`` emits one table with the split carried in ``flags``.
    """
    client = QuestradeClient()
    accounts = client.get_accounts()
    if account:
        accounts = [a for a in accounts if str(a.get("number")) == str(account)]
    if not accounts:
        logger.warning("No accounts.")
        return
    numbers = [a["number"] for a in accounts]
    account_types = {a["number"]: a.get("type") for a in accounts}

    # Explicit window, same reason as position_risk: with none, Questrade
    # scopes the orders endpoint to today and an older GTC bid never comes back.
    order_end = datetime.now(timezone.utc)
    order_start = order_end - timedelta(days=order_lookback_days)
    orders_by_account = {
        n: client.get_orders(
            n, start_time=order_start, end_time=order_end, state_filter="Open"
        )
        for n in numbers
    }
    held_qty = {
        (p.get("accountNumber"), p.get("symbol")): float(p.get("openQuantity") or 0)
        for p in client.get_all_positions()
    }

    entries = {
        n: [
            o
            for o in live_orders(raw)
            if o.get("symbol")
            and is_buy_limit_entry(o, held_qty.get((n, o.get("symbol"))))
        ]
        for n, raw in orders_by_account.items()
    }
    symbols = sorted({o["symbol"] for lst in entries.values() for o in lst})
    if not symbols:
        logger.warning("No open buy-limit entry orders.")
        return

    metrics, errors = _fetch_metrics(client, symbols, lookback_days, atr_period)

    today = date.today()
    calendar_by_key: dict[str, dict[str, Any]] = {}
    try:
        cal = get_dividend_calendar(
            country="ca", start=today, end=today + timedelta(days=days_ahead)
        )
        for _, r in cal.iterrows():
            # Sorted by ex_date ascending, so the first row per symbol is the
            # next ex-date.
            calendar_by_key.setdefault(to_questrade_symbol(r["symbol"]), r.to_dict())
    except Exception as exc:  # noqa: BLE001 - report the book even if the calendar is down
        logger.warning(f"calendar unavailable ({type(exc).__name__}: {exc})")

    rows = build_order_rows(
        orders_by_account, account_types, held_qty, calendar_by_key, metrics
    )
    if links:
        for row in rows:
            row["candles_link"] = candles_link(row["symbol"], app_url)

    loud = [r for r in rows if _severity(r)[0] <= 1]
    soon = [r for r in rows if "ex-soon" in r["flags"] and r not in loud]

    logger.info(
        " -> ".join(
            [
                f"{len(rows)} entry order(s) / {len(numbers)} account(s)",
                f"{len(loud) + len(soon)} going ex within {days_ahead}d",
                f"{len(loud)} reachable by the drop",
            ]
        )
    )
    if errors:
        logger.info(f"{errors} symbol(s) without candles")

    if output_format == "csv":
        shown = rows if show_all else loud + soon
        if not shown:
            logger.info("No entry order goes ex in the window.")
            return
        print(_as_frame(shown, CSV_COLUMNS).to_csv(index=False), end="")
        return

    shown = rows if show_all else loud
    if shown:
        table = _as_frame(shown, TABLE_COLUMNS).round(3)
        console.print(
            df_to_rich_table(table.fillna(""), title="Open entries vs ex-dividend")
        )
    elif not soon:
        logger.info("No entry order goes ex in the window.")

    if soon and not show_all:
        listing = ", ".join(
            f"{r['symbol']} ({r['account']}, ex {r['ex_date']})" for r in soon
        )
        logger.warning(
            f"{len(soon)} other entry order(s) go ex within {days_ahead}d: {listing}"
        )


if __name__ == "__main__":
    app()
