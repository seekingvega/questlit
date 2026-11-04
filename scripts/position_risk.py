"""Daily risk check over open Questrade positions.

Answers two questions once a day, per account:

    ┌─ did it move? ────── |close - prev_close| or |close - open| exceeded
    │                      ``--atr-mult`` ATRs on the last completed daily bar
    └─ is a stop near? ─── the position's open **StopLimit** order sits within
                           ``--stop-atr`` ATRs of price, or is already breached

Both tests are measured in ATR units so one threshold means the same thing on a
$4 name and a $400 one. ATR is the 13-period simple average of True Range on
daily bars — the same default the Candles and mdash pages draw, so a flag here
lines up with what the chart shows.

Everything is read off the **last completed daily candle**. A bar whose ``end``
is still in the future is dropped before any math, so a run at 10am and a run at
6pm return the same numbers; the trade-off is that an intraday move is not
visible until the bar closes.

Only positions protected by an ``orderType == "StopLimit"`` order count as
having a stop. Anything else open on the symbol — a plain limit, a take-profit,
an order on the wrong side — leaves the position flagged ``no-stop``.

**Orders must be fetched with an explicit date window.** Questrade's orders
endpoint defaults its range to *today*, so ``state_filter="Open"`` alone returns
only orders touched today and a months-old GTC stop comes back invisible — every
position then reads ``no-stop``. ``--order-lookback-days`` sets that window;
a stop whose chain has not been touched inside it is still missed, so keep it
generous.

Questrade returns every *revision* of an order, not just the current one. Edits
leave the superseded rows behind as ``Replaced`` (still inside a
``stateFilter=Open`` response) and a chain can carry an ``Activated`` twin of its
live row. ``pick_stop_order`` collapses each ``chainId`` to its newest revision
before comparing stops, breaking ties on ``id`` — a replaced row and its
replacement can share an ``updateTime`` to the millisecond.

Usage — note this runs as a MODULE, like ``scripts/tv_fund_yield_screen.py``::

    uv run python -m scripts.position_risk --help
    uv run python -m scripts.position_risk --atr-mult 2 --stop-atr 0.7

It must be ``python -m`` because it imports ``questlit``, and the project is not
installed into the venv. Running it by path puts ``scripts/`` on ``sys.path``
instead of the repo root and the imports fail.

Output is exceptions-only: a position with nothing to say about it does not
print. ``--all`` shows every position, which is the way to sanity-check the ATR
and stop columns when a flag looks wrong.
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from typing import Any

import pandas as pd
import typer
from loguru import logger
from rich.console import Console

from questlit.questrade import QuestradeClient
from questlit.ui.ta_utils import add_ATR
from scripts.tv_dividend_calendar import candles_link, df_to_rich_table

app = typer.Typer(add_completion=False)
console = Console()

logger.remove()
logger.add(sys.stderr, format="<level>{message}</level>", level="INFO")

#: The only order type that counts as a protective stop.
STOP_ORDER_TYPE = "stoplimit"

#: Order sides that close a long / a short position.
CLOSE_LONG_SIDES = {"sell", "stc"}
CLOSE_SHORT_SIDES = {"buy", "cov", "btc"}

#: Order states that mean the order is no longer working. ``replaced`` is the
#: important one: an edited stop leaves its old revision behind in an "open"
#: response, at the old price.
DEAD_ORDER_STATES = {
    "executed",
    "canceled",
    "cancelled",
    "rejected",
    "failed",
    "expired",
    "replaced",
    "stopcancelled",
}

#: A stop that is still waiting on its bracket's entry fill. It is the intended
#: protection but it is not working at the exchange yet, so it is reported with
#: a ``stop-contingent`` flag rather than counted as live cover.
CONTINGENT_ORDER_STATE = "contingentorder"

TABLE_COLUMNS = [
    "account",
    "type",
    "symbol",
    "qty",
    "close",
    "atr",
    "move_atr",
    "bar_atr",
    "stop",
    "stop_atr",
    "flags",
]

#: CSV adds the Candles deep link, which is too wide for the terminal table.
CSV_COLUMNS = TABLE_COLUMNS + ["candles_link"]


def _is_number(value: Any) -> bool:
    """True when ``value`` is a usable, finite number.

    Examples:
        >>> _is_number(1.5), _is_number(0), _is_number(None)
        (True, True, False)
        >>> _is_number(float("nan"))
        False
    """
    if value is None or isinstance(value, bool):
        return False
    try:
        return bool(pd.notna(float(value)))
    except (TypeError, ValueError):
        return False


def move_in_atr(
    close: float, prev_close: float, open_: float, atr: float
) -> dict[str, float | None]:
    """Express one daily bar's move in ATR units, two ways.

    ``move_atr`` is the close-to-close move — the overnight gap plus the day —
    and ``bar_atr`` is the bar's own open-to-close body. They disagree exactly
    when a gap is faded or extended, which is why the caller flags on either.

    Args:
        close: Close of the last completed bar.
        prev_close: Close of the bar before it.
        open_: Open of the last completed bar.
        atr: Average True Range at that bar.

    Returns:
        ``{"move_atr": float | None, "bar_atr": float | None}``, signed —
        positive is up. Both are ``None`` when ATR is missing or zero, since
        the ratio is meaningless then.

    Examples:
        A bar that gapped up a point and then ran three more, against a $2 ATR:

        >>> move_in_atr(close=104.0, prev_close=100.0, open_=101.0, atr=2.0)
        {'move_atr': 2.0, 'bar_atr': 1.5}

        A gap up that fully faded: close-to-close is flat, but the bar itself
        is a large down day. Flagging on either is what catches this.

        >>> move_in_atr(close=100.0, prev_close=100.0, open_=105.0, atr=2.0)
        {'move_atr': 0.0, 'bar_atr': -2.5}

        A dead-flat instrument has no scale to measure against:

        >>> move_in_atr(100.0, 99.0, 99.5, 0.0)
        {'move_atr': None, 'bar_atr': None}
    """
    if not _is_number(atr) or float(atr) <= 0:
        return {"move_atr": None, "bar_atr": None}
    atr = float(atr)
    return {
        "move_atr": (float(close) - float(prev_close)) / atr,
        "bar_atr": (float(close) - float(open_)) / atr,
    }


def stop_distance_atr(
    close: float, stop_price: float, atr: float, is_long: bool = True
) -> float | None:
    """Distance from price to the protective stop, in ATR units.

    Signed so that the sign carries the meaning regardless of direction:
    positive is room left, negative means price is already through the stop.

    Args:
        close: Close of the last completed bar.
        stop_price: The StopLimit order's ``stopPrice``.
        atr: Average True Range at that bar.
        is_long: True for a long position (stop sits below price), False for
            a short (stop sits above).

    Returns:
        Signed distance in ATRs, or ``None`` when ATR is missing or zero.

    Examples:
        A long with $4 of room and a $2 ATR has two ATRs of cushion:

        >>> stop_distance_atr(close=100.0, stop_price=96.0, atr=2.0)
        2.0

        Price through a long's stop reads negative — the order should have
        triggered, so an open one means it did not fill:

        >>> stop_distance_atr(close=97.0, stop_price=98.0, atr=2.0)
        -0.5

        A short's stop is above price, and the same cushion reads positive:

        >>> stop_distance_atr(close=100.0, stop_price=104.0, atr=2.0, is_long=False)
        2.0
    """
    if not _is_number(atr) or float(atr) <= 0 or not _is_number(stop_price):
        return None
    gap = float(close) - float(stop_price)
    return (gap if is_long else -gap) / float(atr)


def _revision_key(order: dict[str, Any]) -> tuple[str, int]:
    """Sort key picking the newest revision of an order chain.

    ``updateTime`` alone is not enough: Questrade can stamp a replaced order and
    its replacement with the same millisecond, so ``id`` — which increases with
    each revision — breaks the tie.

    Examples:
        >>> _revision_key({"updateTime": "2026-09-22T12:22:03.113", "id": 1901504921})
        ('2026-09-22T12:22:03.113', 1901504921)
        >>> _revision_key({})
        ('', 0)
    """
    return (str(order.get("updateTime") or ""), int(order.get("id") or 0))


def _newest_per_chain(orders: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collapse each ``chainId`` to its most recent revision.

    Args:
        orders: Orders already filtered on chain-wide properties (type,
            side, symbol). Do **not** pre-filter on state: a chain's newest
            revision may be dead, and dropping it first would make an older
            revision look current. Filter dead states on the result instead.

    Returns:
        One order per chain, in input order. An order carrying neither
        ``chainId`` nor ``id`` cannot be shown to be a revision of anything, so
        it stands on its own rather than collapsing into its neighbours.

    Examples:
        Two revisions of one stop plus an unrelated second stop:

        >>> rows = [
        ...     {"id": 1, "chainId": 1, "updateTime": "2026-09-01", "stopPrice": 9.0},
        ...     {"id": 2, "chainId": 1, "updateTime": "2026-09-08", "stopPrice": 9.5},
        ...     {"id": 7, "chainId": 7, "updateTime": "2026-09-02", "stopPrice": 4.0},
        ... ]
        >>> sorted(o["stopPrice"] for o in _newest_per_chain(rows))
        [4.0, 9.5]

        Two scaled-out stops with no chain information are two orders, not one:

        >>> rows = [{"stopPrice": 9.0}, {"stopPrice": 4.0}]
        >>> sorted(o["stopPrice"] for o in _newest_per_chain(rows))
        [4.0, 9.0]
    """
    newest: dict[Any, dict[str, Any]] = {}
    for index, order in enumerate(orders):
        chain = order.get("chainId", order.get("id"))
        if chain is None:
            chain = ("unchained", index)
        if chain not in newest or _revision_key(order) > _revision_key(newest[chain]):
            newest[chain] = order
    return list(newest.values())


def pick_stop_order(
    orders: list[dict[str, Any]],
    symbol: str,
    is_long: bool,
    symbol_id: int | None = None,
) -> dict[str, Any] | None:
    """Find the tightest working StopLimit order protecting a position.

    Matches on ``symbolId`` when both sides carry one and falls back to the
    ticker string. Only orders on the *closing* side count: a Buy stop under a
    long position is an add, not protection.

    Questrade returns every revision of an order. Superseded rows come back as
    ``Replaced`` — inside a ``stateFilter=Open`` response, carrying the *old*
    stop price. Each ``chainId`` is first collapsed to its newest revision, and
    only then are dead states dropped; the reverse order would discard a
    chain's final ``Canceled`` row and resurrect an older ``Activated`` one as
    a live stop. The tie-break on ``id`` is load-bearing: a replaced row
    and the row that replaced it can share an ``updateTime`` to the millisecond,
    which would otherwise resolve to the stale price.

    Of the survivors the tightest wins — the highest stop under a long, the
    lowest above a short — since that is the one price reaches first.

    Args:
        orders: Open orders for the position's account, as Questrade returns
            them.
        symbol: The position's ticker.
        is_long: True for a long position, False for a short.
        symbol_id: The position's ``symbolId``, when known.

    Returns:
        The winning order dict, or ``None`` when the position is unprotected.

    Examples:
        >>> orders = [
        ...     {"symbol": "AAPL", "orderType": "StopLimit", "side": "Sell",
        ...      "stopPrice": 180.0, "state": "Accepted"},
        ...     {"symbol": "AAPL", "orderType": "StopLimit", "side": "Sell",
        ...      "stopPrice": 185.0, "state": "Accepted"},
        ... ]
        >>> pick_stop_order(orders, "AAPL", is_long=True)["stopPrice"]
        185.0

        A take-profit limit is not a stop:

        >>> pick_stop_order(
        ...     [{"symbol": "AAPL", "orderType": "Limit", "side": "Sell",
        ...       "limitPrice": 220.0}],
        ...     "AAPL", is_long=True) is None
        True

        Neither is a stop on the opening side of the same position:

        >>> pick_stop_order(
        ...     [{"symbol": "AAPL", "orderType": "StopLimit", "side": "Buy",
        ...       "stopPrice": 250.0}],
        ...     "AAPL", is_long=True) is None
        True

        For a short, the lowest stop above price is the binding one:

        >>> shorts = [
        ...     {"symbol": "XYZ", "orderType": "StopLimit", "side": "Cov",
        ...      "stopPrice": 30.0},
        ...     {"symbol": "XYZ", "orderType": "StopLimit", "side": "Cov",
        ...      "stopPrice": 26.0},
        ... ]
        >>> pick_stop_order(shorts, "XYZ", is_long=False)["stopPrice"]
        26.0

        A raised stop and the revision it replaced share a chain and, as
        Questrade stamps them, the same ``updateTime``. The newer ``id`` wins,
        so the live price is reported rather than the stale one:

        >>> chain = [
        ...     {"symbol": "FTG.TO", "orderType": "StopLimit", "side": "Sell",
        ...      "id": 1886766908, "chainId": 1886766908, "state": "Replaced",
        ...      "stopPrice": 19.25, "updateTime": "2026-09-22T12:22:03.113"},
        ...     {"symbol": "FTG.TO", "orderType": "StopLimit", "side": "Sell",
        ...      "id": 1901504921, "chainId": 1886766908, "state": "Accepted",
        ...      "stopPrice": 21.11, "updateTime": "2026-09-22T12:22:03.113"},
        ... ]
        >>> pick_stop_order(chain, "FTG.TO", is_long=True)["stopPrice"]
        21.11

        A stale ``Activated`` revision does not outrank its own chain's newer
        row, even when its price would look tighter:

        >>> chain = [
        ...     {"symbol": "AAA", "orderType": "StopLimit", "side": "Sell",
        ...      "id": 1, "chainId": 1, "state": "Activated",
        ...      "stopPrice": 99.0, "updateTime": "2026-09-01T10:00:00"},
        ...     {"symbol": "AAA", "orderType": "StopLimit", "side": "Sell",
        ...      "id": 2, "chainId": 1, "state": "Accepted",
        ...      "stopPrice": 90.0, "updateTime": "2026-09-08T10:00:00"},
        ... ]
        >>> pick_stop_order(chain, "AAA", is_long=True)["stopPrice"]
        90.0

        A stop edited and then cancelled leaves nothing live, even though its
        earlier ``Activated`` revision is still in the response:

        >>> chain = [
        ...     {"symbol": "AAA", "orderType": "StopLimit", "side": "Sell",
        ...      "id": 1, "chainId": 1, "state": "Activated",
        ...      "stopPrice": 99.0, "updateTime": "2026-10-01T09:00:00"},
        ...     {"symbol": "AAA", "orderType": "StopLimit", "side": "Sell",
        ...      "id": 2, "chainId": 1, "state": "Canceled",
        ...      "stopPrice": 99.0, "updateTime": "2026-10-05T08:46:31"},
        ... ]
        >>> pick_stop_order(chain, "AAA", is_long=True) is None
        True
    """
    wanted_sides = CLOSE_LONG_SIDES if is_long else CLOSE_SHORT_SIDES
    # Only properties shared by every revision of a chain (type, side, symbol)
    # are filtered before the collapse. State and stop price are per-revision,
    # so they are checked on the newest revision alone: filtering a chain's
    # final Canceled row out first would leave an older Activated one looking
    # live.
    matches: list[dict[str, Any]] = []
    for order in orders:
        if str(order.get("orderType", "")).lower() != STOP_ORDER_TYPE:
            continue
        if str(order.get("side", "")).lower() not in wanted_sides:
            continue
        order_sym_id = order.get("symbolId")
        if symbol_id is not None and order_sym_id is not None:
            if int(order_sym_id) != int(symbol_id):
                continue
        elif order.get("symbol") != symbol:
            continue
        matches.append(order)
    current = [
        o
        for o in _newest_per_chain(matches)
        if str(o.get("state", "")).lower() not in DEAD_ORDER_STATES
        and _is_number(o.get("stopPrice"))
    ]
    if not current:
        return None
    return max(current, key=lambda o: float(o["stopPrice"]) * (1 if is_long else -1))


def classify_flags(
    move_atr: float | None,
    bar_atr: float | None,
    stop_atr: float | None,
    has_stop: bool,
    atr_mult: float = 2.0,
    stop_near: float = 0.7,
    stop_state: str | None = None,
) -> list[str]:
    """Turn one position's measurements into the flags worth reporting.

    A position with an empty list is quiet and does not print.

    Args:
        move_atr: Close-to-close move in ATRs (signed).
        bar_atr: Open-to-close move in ATRs (signed).
        stop_atr: Distance to the stop in ATRs (signed), or ``None``.
        has_stop: Whether a StopLimit order was found.
        atr_mult: Move threshold; either measure trips it independently.
        stop_near: Cushion below which the stop counts as close.
        stop_state: The chosen stop's Questrade ``state``, when there is one.

    Returns:
        Flags in reporting order: move, then bar, then stop.

    Examples:
        A hard down day against the position:

        >>> classify_flags(-2.4, -1.1, 1.8, has_stop=True)
        ['move-down']

        Up two and a half ATRs, with the stop now trailing close behind:

        >>> classify_flags(2.5, 0.4, 0.5, has_stop=True)
        ['move-up', 'stop-near']

        A quiet day, but price closed through the stop and the order is still
        open — the loudest thing this check can find:

        >>> classify_flags(0.2, 0.1, -0.3, has_stop=True)
        ['stop-breached']

        A quiet unprotected position:

        >>> classify_flags(0.2, 0.1, None, has_stop=False)
        ['no-stop']

        A faded gap trips the bar test alone:

        >>> classify_flags(0.1, -2.2, None, has_stop=False)
        ['bar-down', 'no-stop']

        A stop still waiting on its bracket's entry is reported as cover, but
        cover that is not working at the exchange yet:

        >>> classify_flags(0.1, 0.1, 2.0, has_stop=True,
        ...                stop_state="ContingentOrder")
        ['stop-contingent']
    """
    flags: list[str] = []
    if move_atr is not None and abs(move_atr) > atr_mult:
        flags.append("move-up" if move_atr > 0 else "move-down")
    if bar_atr is not None and abs(bar_atr) > atr_mult:
        flags.append("bar-up" if bar_atr > 0 else "bar-down")
    if not has_stop:
        flags.append("no-stop")
        return flags
    if stop_atr is not None:
        if stop_atr < 0:
            flags.append("stop-breached")
        elif stop_atr < stop_near:
            flags.append("stop-near")
    if str(stop_state or "").lower() == CONTINGENT_ORDER_STATE:
        flags.append("stop-contingent")
    return flags


def drop_incomplete_bar(df: pd.DataFrame, now: datetime | None = None) -> pd.DataFrame:
    """Drop trailing candles whose bar has not finished yet.

    Questrade hands back today's partial bar while the session is open. Keeping
    it would make the same run give different answers at 10am and at 6pm, so it
    goes before ATR is computed.

    Args:
        df: Candle frame with an ``end`` column (ISO strings or timestamps).
        now: Cutoff; defaults to the current UTC time.

    Returns:
        A copy holding only bars that have closed.

    Examples:
        >>> frame = pd.DataFrame(
        ...     {"end": ["2026-09-21T16:00:00-04:00", "2026-09-22T16:00:00-04:00"],
        ...      "close": [10.0, 11.0]}
        ... )
        >>> cutoff = datetime(2026, 9, 22, 18, 0, tzinfo=timezone.utc)
        >>> list(drop_incomplete_bar(frame, now=cutoff)["close"])
        [10.0]
        >>> cutoff = datetime(2026, 9, 23, 18, 0, tzinfo=timezone.utc)
        >>> list(drop_incomplete_bar(frame, now=cutoff)["close"])
        [10.0, 11.0]
    """
    if df.empty or "end" not in df.columns:
        return df.copy()
    now = now or datetime.now(timezone.utc)
    ends = pd.to_datetime(df["end"], utc=True, format="ISO8601")
    return df[ends <= pd.Timestamp(now)].copy()


def prepare_daily_frame(
    candles: list[dict[str, Any]],
    atr_period: int = 13,
    now: datetime | None = None,
) -> pd.DataFrame:
    """Build the ATR-annotated daily frame the risk math reads from.

    Args:
        candles: Raw Questrade daily candle dicts.
        atr_period: Lookback for the simple ATR. Defaults to the repo-wide 13.
        now: Cutoff passed to :func:`drop_incomplete_bar`.

    Returns:
        A frame with the partial bar removed and an ``ATR`` column added.
    """
    df = pd.DataFrame(candles)
    if df.empty:
        return df
    df = drop_incomplete_bar(df, now=now)
    if df.empty:
        return df
    add_ATR(
        df,
        period=atr_period,
        use_ema=False,
        high_col="high",
        low_col="low",
        close_col="close",
        channel_dict=None,
        return_TR=False,
    )
    return df


def latest_metrics(df: pd.DataFrame) -> dict[str, Any] | None:
    """Pull the last completed bar's close/open/prev-close/ATR off a frame.

    Args:
        df: Output of :func:`prepare_daily_frame`.

    Returns:
        ``{"close", "open", "prev_close", "atr", "bar_end"}``, or ``None`` when
        there are fewer than two bars (no prior close to compare against).

    Examples:
        >>> frame = pd.DataFrame(
        ...     {"end": ["d1", "d2"], "open": [9.0, 10.5], "close": [10.0, 12.0],
        ...      "ATR": [1.0, 1.0]}
        ... )
        >>> m = latest_metrics(frame)
        >>> m["close"], m["prev_close"], m["open"], m["atr"]
        (12.0, 10.0, 10.5, 1.0)
    """
    if df is None or len(df) < 2:
        return None
    last, prev = df.iloc[-1], df.iloc[-2]
    return {
        "close": float(last["close"]),
        "open": float(last["open"]),
        "prev_close": float(prev["close"]),
        "atr": float(last["ATR"]) if _is_number(last.get("ATR")) else None,
        "bar_end": last.get("end"),
    }


def build_rows(
    positions: list[dict[str, Any]],
    orders_by_account: dict[Any, list[dict[str, Any]]],
    metrics_by_symbol: dict[str, dict[str, Any] | None],
    atr_mult: float = 2.0,
    stop_near: float = 0.7,
) -> list[dict[str, Any]]:
    """Join positions, their account's open orders and candle metrics.

    One row per account+symbol, so the same ticker held in two accounts is
    reported twice — stop orders live in one account, and that is where the
    risk has to be managed.

    Args:
        positions: Rows from ``get_all_positions()``, carrying
            ``accountNumber`` / ``accountType``.
        orders_by_account: Open orders keyed by account number.
        metrics_by_symbol: :func:`latest_metrics` output per ticker; a ``None``
            value marks a symbol whose candles could not be loaded.
        atr_mult: Move threshold in ATRs.
        stop_near: Stop-proximity threshold in ATRs.

    Returns:
        One dict per position, flags included (possibly empty).

    Examples:
        >>> positions = [
        ...     {"accountNumber": "111", "accountType": "Margin", "symbol": "AAA",
        ...      "openQuantity": 100, "symbolId": 1},
        ... ]
        >>> orders = {"111": [
        ...     {"symbol": "AAA", "symbolId": 1, "orderType": "StopLimit",
        ...      "side": "Sell", "stopPrice": 99.0, "state": "Accepted"},
        ... ]}
        >>> metrics = {"AAA": {"close": 100.0, "open": 99.0, "prev_close": 95.0,
        ...                    "atr": 2.0, "bar_end": "d2"}}
        >>> row = build_rows(positions, orders, metrics)[0]
        >>> row["move_atr"], row["stop"], row["stop_atr"], row["flags"]
        (2.5, 99.0, 0.5, ['move-up', 'stop-near'])
    """
    rows: list[dict[str, Any]] = []
    for pos in positions:
        symbol = pos.get("symbol")
        qty = pos.get("openQuantity") or 0
        is_long = float(qty) >= 0
        account = pos.get("accountNumber")
        metrics = metrics_by_symbol.get(symbol)
        order = pick_stop_order(
            orders_by_account.get(account, []),
            symbol,
            is_long=is_long,
            symbol_id=pos.get("symbolId"),
        )
        stop_price = float(order["stopPrice"]) if order else None
        stop_state = order.get("state") if order else None

        if metrics is None:
            rows.append(
                {
                    "account": account,
                    "type": pos.get("accountType"),
                    "symbol": symbol,
                    "qty": qty,
                    "close": pos.get("currentPrice"),
                    "atr": None,
                    "move_atr": None,
                    "bar_atr": None,
                    "stop": stop_price,
                    "stop_atr": None,
                    "flags": ["no-data"],
                }
            )
            continue

        moves = move_in_atr(
            metrics["close"], metrics["prev_close"], metrics["open"], metrics["atr"]
        )
        stop_atr = (
            stop_distance_atr(
                metrics["close"], stop_price, metrics["atr"], is_long=is_long
            )
            if stop_price is not None
            else None
        )
        rows.append(
            {
                "account": account,
                "type": pos.get("accountType"),
                "symbol": symbol,
                "qty": qty,
                "close": metrics["close"],
                "atr": metrics["atr"],
                "move_atr": moves["move_atr"],
                "bar_atr": moves["bar_atr"],
                "stop": stop_price,
                "stop_atr": stop_atr,
                "flags": classify_flags(
                    moves["move_atr"],
                    moves["bar_atr"],
                    stop_atr,
                    has_stop=stop_price is not None,
                    atr_mult=atr_mult,
                    stop_near=stop_near,
                    stop_state=stop_state,
                ),
            }
        )
    return rows


def _severity(row: dict[str, Any]) -> tuple[int, float]:
    """Sort key: loudest first, then by the size of the move.

    Examples:
        >>> _severity({"flags": ["stop-breached"], "move_atr": 0.1})[0]
        0
        >>> _severity({"flags": ["no-stop"], "move_atr": None})[0]
        3
    """
    flags = row.get("flags") or []
    if "stop-breached" in flags:
        rank = 0
    elif "stop-near" in flags:
        rank = 1
    elif any(f.startswith(("move-", "bar-")) for f in flags):
        rank = 2
    else:
        rank = 3
    move = row.get("move_atr")
    return (rank, -abs(move) if move is not None else 0.0)


def _fetch_metrics(
    client: QuestradeClient,
    symbols: list[str],
    lookback_days: int,
    atr_period: int,
) -> tuple[dict[str, dict[str, Any] | None], int]:
    """Load daily candles per symbol and reduce them to the last completed bar."""
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=lookback_days)
    metrics: dict[str, dict[str, Any] | None] = {}
    errors = 0
    for symbol in symbols:
        try:
            candles = client.get_candles(symbol, start, end, interval="OneDay")
            metrics[symbol] = latest_metrics(
                prepare_daily_frame(candles, atr_period=atr_period, now=end)
            )
        except Exception as exc:  # noqa: BLE001 - one bad ticker must not stop the run
            logger.debug(f"{symbol}: {type(exc).__name__}: {exc}")
            metrics[symbol] = None
        if metrics[symbol] is None:
            errors += 1
    return metrics, errors


def _as_frame(
    rows: list[dict[str, Any]],
    hide_flags: tuple[str, ...] = (),
    columns: list[str] | None = None,
) -> pd.DataFrame:
    """Order rows by severity and flatten the flag list for display.

    Args:
        rows: Output of :func:`build_rows`.
        hide_flags: Flags to leave out of the rendered ``flags`` cell. The
            table view hides ``no-stop`` because the unprotected positions get
            their own line underneath; the CSV keeps every flag.
        columns: Column order to project onto. Defaults to
            :data:`TABLE_COLUMNS`; the CSV view passes :data:`CSV_COLUMNS` so
            the deep link rides along without widening the terminal table.

    Returns:
        A frame in the requested column order, loudest row first.
    """
    out = pd.DataFrame(sorted(rows, key=_severity))
    out["flags"] = out["flags"].apply(
        lambda f: " ".join(x for x in f if x not in hide_flags)
    )
    wanted = columns or TABLE_COLUMNS
    return out[[c for c in wanted if c in out.columns]]


@app.command()
def main(
    atr_mult: float = typer.Option(
        2.0, help="flag a move larger than this many ATRs (either measure)"
    ),
    stop_atr: float = typer.Option(
        0.7, help="flag a StopLimit sitting within this many ATRs of price"
    ),
    atr_period: int = typer.Option(13, help="ATR lookback in daily bars"),
    lookback_days: int = typer.Option(
        200, help="daily candle history to request (ATR warm-up)"
    ),
    order_lookback_days: int = typer.Option(
        730,
        help="how far back to look for open orders; Questrade defaults this "
        "window to TODAY, which hides every older GTC stop",
    ),
    account: str | None = typer.Option(
        None, help="restrict to one account number; default is every account"
    ),
    unprotected: bool = typer.Option(
        True, help="list positions holding no StopLimit order"
    ),
    show_all: bool = typer.Option(
        False, "--all", help="print every position, not just the flagged ones"
    ),
    links: bool = typer.Option(False, help="add a Candles-page deep link per row"),
    app_url: str = typer.Option("http://localhost:8501", help="QuestLit base URL"),
    output_format: str = typer.Option("table", "--format", help="table or csv"),
) -> None:
    """Report open positions that moved hard or are near their StopLimit.

    Table output comes in two sections: the alerts, then the unprotected
    positions listed compactly. They are split because on a normal book the
    unprotected list is long and unchanging, and mixing it into the alerts
    buries the one row that actually moved. ``--format csv`` emits a single
    table instead, so the ``flags`` column carries the split.
    """
    client = QuestradeClient()
    positions = client.get_all_positions()
    if account:
        positions = [
            p for p in positions if str(p.get("accountNumber")) == str(account)
        ]
    closed = [p for p in positions if not float(p.get("openQuantity") or 0)]
    positions = [p for p in positions if float(p.get("openQuantity") or 0)]
    if not positions:
        logger.warning("No open positions.")
        return

    accounts = sorted({p.get("accountNumber") for p in positions})
    # An explicit window is required: with none, Questrade scopes the orders
    # endpoint to today and a GTC stop placed last month never comes back.
    order_end = datetime.now(timezone.utc)
    order_start = order_end - timedelta(days=order_lookback_days)
    orders_by_account = {
        acct: client.get_orders(
            acct, start_time=order_start, end_time=order_end, state_filter="Open"
        )
        for acct in accounts
    }
    symbols = sorted({p.get("symbol") for p in positions if p.get("symbol")})
    metrics, errors = _fetch_metrics(client, symbols, lookback_days, atr_period)

    rows = build_rows(
        positions, orders_by_account, metrics, atr_mult=atr_mult, stop_near=stop_atr
    )
    if links:
        for row in rows:
            row["candles_link"] = candles_link(row["symbol"], app_url)
    alerts = [r for r in rows if any(f != "no-stop" for f in r["flags"])]
    naked = [r for r in rows if "no-stop" in r["flags"]]

    funnel = [
        f"{len(positions)} position(s) / {len(accounts)} account(s)",
        f"{len(alerts)} alert(s)",
        f"{len(naked)} unprotected",
    ]
    logger.info(" -> ".join(funnel))
    logger.info(f"thresholds: move > {atr_mult} ATR, stop < {stop_atr} ATR")
    if closed:
        logger.debug(f"{len(closed)} zero-quantity position(s) skipped")
    if errors:
        logger.info(f"{errors} symbol(s) skipped (no candles or short history)")

    if output_format == "csv":
        shown = rows if show_all else [r for r in rows if r["flags"]]
        if not shown:
            logger.info("Nothing flagged.")
            return
        print(_as_frame(shown, columns=CSV_COLUMNS).to_csv(index=False), end="")
        return

    shown = rows if show_all else alerts
    if shown:
        table = _as_frame(shown, hide_flags=("no-stop",)).round(3)
        console.print(
            df_to_rich_table(table.fillna(""), title="Position Risk")
        )
    else:
        logger.info("Nothing flagged. No position moved hard or is near its stop.")

    if unprotected and naked and not show_all:
        listing = ", ".join(f"{r['symbol']} ({r['account']})" for r in naked)
        logger.warning(f"No StopLimit order on {len(naked)} position(s): {listing}")


if __name__ == "__main__":
    app()
