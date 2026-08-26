"""Fetch TradingView's ex-dividend calendar as a pandas DataFrame.

TradingView's dividend-calendar page (e.g.
https://www.tradingview.com/dividend-calendar/?countries=ca&timestamp=1786946400000)
is client-rendered, but its data comes from the public scanner API at
``POST https://scanner.tradingview.com/{market}/scan`` — so no browser is needed.

Ex-dividend dates live in two field families: ``*_recent`` (already passed) and
``*_upcoming`` (announced, in the future), so both are queried and merged.

Usage:
    uv run python scripts/tv_dividend_calendar.py --country ca --timestamp 1786946400000
    uv run python scripts/tv_dividend_calendar.py --country hk --start 2026-08-24 --end 2026-08-30
    uv run python scripts/tv_dividend_calendar.py --country ca --exchanges TSX,NEO
"""

from __future__ import annotations

import sys
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import requests
import typer
from rich.console import Console
from rich.table import Table
from loguru import logger

logger.remove()
logger.add(sys.stderr, format="<level>{message}</level>", level="INFO")

app = typer.Typer()
console = Console()

SCANNER_URL = "https://scanner.tradingview.com/{market}/scan"

COUNTRY_TO_MARKET = {
    "ca": "canada",
    "us": "america",
    "hk": "hongkong",
}

HEADERS = {
    "Content-Type": "application/json",
    "Origin": "https://www.tradingview.com",
    "Referer": "https://www.tradingview.com/",
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    ),
}

PAGE_SIZE = 500
# Single-request ceiling: offset pagination is unreliable (the API breaks ex-date
# ties inconsistently per request, shuffling rows across page boundaries), so
# oversized result sets are fetched in one request instead, capped here.
MAX_RANGE = 10_000

OUTPUT_COLUMNS = [
    "symbol",
    "name",
    "description",
    "dividend_amount",
    "ex_date",
    "payment_date",
    "div/atr",
    "close",
    "atr",
    "avg_dollar_traded_10d",
    "currency",
]


def df_to_rich_table(df: pd.DataFrame, title: str = "") -> Table:
    table = Table(title=title, show_header=True, header_style="bold magenta")
    for col in df.columns:
        table.add_column(str(col), overflow="fold")
    for _, row in df.iterrows():
        table.add_row(*[str(v) for v in row])
    return table


def week_window(timestamp_ms: int) -> tuple[int, int]:
    """Convert a TradingView calendar ``timestamp`` URL param to a week window.

    The dividend-calendar URL carries the week's start as unix *milliseconds*;
    the scanner API filters on unix *seconds*. The window spans 7 days minus
    one second, matching the Mon–Sun week shown on the page.

    Args:
        timestamp_ms: Week start as unix epoch milliseconds (from the page URL).

    Returns:
        ``(start_s, end_s)`` unix-second bounds, inclusive.

    Examples:
        >>> week_window(1786946400000)
        (1786946400, 1787551199)
    """
    start_s = timestamp_ms // 1000
    end_s = start_s + 7 * 24 * 3600 - 1
    return start_s, end_s


def parse_exchange_list(exchanges: list[str] | None) -> set[str]:
    """Normalize a list of exchange prefixes to an uppercase set.

    Each list item may itself be comma-separated, so both ``["TSX", "NEO"]``
    and ``["tsx,neo"]`` normalize to the same set.

    Args:
        exchanges: Raw exchange prefixes as passed on the CLI; may be ``None``.

    Returns:
        Uppercase, stripped exchange codes; empty set for ``None``/empty input.

    Examples:
        >>> sorted(parse_exchange_list(["TSX,neo", " cse "]))
        ['CSE', 'NEO', 'TSX']
        >>> parse_exchange_list(None)
        set()
    """
    if not exchanges:
        return set()
    return {
        x.strip().upper() for item in exchanges for x in item.split(",") if x.strip()
    }


def filter_by_exchanges(df: pd.DataFrame, exchanges: list[str] | None) -> pd.DataFrame:
    """Keep only rows whose ``symbol`` exchange prefix is in ``exchanges``.

    The ``symbol`` column is ``EXCHANGE:TICKER`` (e.g. ``TSX:NOVO``). Matching is
    case-insensitive, and each list item may itself be comma-separated, so both
    ``["TSX", "NEO"]`` and ``["tsx,neo"]`` select the same rows.

    Args:
        df: Calendar DataFrame with a ``symbol`` column.
        exchanges: Exchange prefixes to keep; ``None`` or empty returns ``df`` unchanged.

    Returns:
        Filtered DataFrame with the index reset.

    Examples:
        >>> df = pd.DataFrame({"symbol": ["TSX:A", "NEO:B", "CSE:C"]})
        >>> filter_by_exchanges(df, None)["symbol"].tolist()
        ['TSX:A', 'NEO:B', 'CSE:C']
        >>> filter_by_exchanges(df, ["tsx"])["symbol"].tolist()
        ['TSX:A']
        >>> filter_by_exchanges(df, ["TSX,neo"])["symbol"].tolist()
        ['TSX:A', 'NEO:B']
    """
    if not exchanges or df.empty:
        return df
    wanted = parse_exchange_list(exchanges)
    mask = df["symbol"].str.split(":").str[0].str.upper().isin(wanted)
    return df[mask].reset_index(drop=True)


def _scan(
    market: str,
    family: str,
    start_s: int,
    end_s: int,
    extra_filters: list[dict] | None = None,
) -> list[dict]:
    """Query one ex-dividend field family in a single request.

    Offset pagination is deliberately avoided: with many rows tied on the same
    ex-date the API orders ties inconsistently per request, so rows shuffle
    across page boundaries and some are silently dropped. Instead, when the
    first request reports more rows than it returned, everything is re-fetched
    in one request sized to ``totalCount`` (capped at ``MAX_RANGE``).
    """
    ex_date_field = f"dividend_ex_date_{family}"
    columns = [
        "name",
        "description",
        f"dividend_amount_{family}",
        ex_date_field,
        f"dividend_payment_date_{family}",
        "dividends_yield_current",
        "close",
        "ATR",
        "average_volume_10d_calc",
        "currency",
    ]
    filters = [
        {"left": ex_date_field, "operation": "in_range", "right": [start_s, end_s]}
    ] + (extra_filters or [])

    def fetch(limit: int) -> dict:
        payload = {
            "columns": columns,
            "filter": filters,
            "sort": {"sortBy": ex_date_field, "sortOrder": "asc"},
            "range": [0, limit],
        }
        resp = requests.post(
            SCANNER_URL.format(market=market), json=payload, headers=HEADERS, timeout=30
        )
        resp.raise_for_status()
        return resp.json()

    body = fetch(PAGE_SIZE)
    total = body.get("totalCount", 0)
    if total > PAGE_SIZE:
        if total > MAX_RANGE:
            logger.warning(
                f"{family}: {total} rows exceed MAX_RANGE={MAX_RANGE}; result truncated"
            )
        body = fetch(min(total, MAX_RANGE))

    rows: list[dict] = []
    for item in body.get("data", []):
        (
            name,
            desc,
            amount,
            ex_ts,
            pay_ts,
            yld,
            close,
            atr,
            avg_vol_10d,
            currency,
        ) = item["d"]
        rows.append(
            {
                "symbol": item["s"],
                "name": name,
                "description": desc,
                "dividend_amount": amount,
                "ex_date": _to_date(ex_ts),
                "payment_date": _to_date(pay_ts),
                "div/atr": (amount / atr if amount and atr else None),
                "close": close,
                "atr": atr,
                "avg_dollar_traded_10d": (
                    int(avg_vol_10d * close) if avg_vol_10d and close else None
                ),
                "currency": currency,
            }
        )
    return rows


def _to_date(epoch_s: float | None) -> date | None:
    """Convert unix seconds to a UTC calendar date (None passes through)."""
    if epoch_s is None:
        return None
    return datetime.fromtimestamp(epoch_s, tz=timezone.utc).date()


def get_dividend_calendar(
    country: str = "ca",
    start: date | None = None,
    end: date | None = None,
    timestamp_ms: int | None = None,
    exchanges: list[str] | None = None,
    stocks_only: bool = False,
    primary_only: bool = False,
) -> pd.DataFrame:
    """Fetch stocks going ex-dividend in a date window from TradingView.

    Args:
        country: Country code — one of ``ca``, ``us``, ``hk``.
        start: Window start date (inclusive). Defaults to the current week's Monday.
        end: Window end date (inclusive). Defaults to ``start + 6 days``.
        timestamp_ms: Alternative to start/end — the ``timestamp`` param from a
            TradingView dividend-calendar URL (unix milliseconds, selects a week).
        exchanges: Exchange codes (e.g. ``["TSX", "TSXV"]``) filtered server-side;
            ``None`` keeps all exchanges in the market.
        stocks_only: Keep only ``type == "stock"`` rows (drops funds/ETFs).
        primary_only: Keep only primary listings (drops cross-listings).

    Returns:
        DataFrame with one row per symbol/ex-date: ``symbol``, ``name``,
        ``description``, ``dividend_amount``, ``ex_date``, ``payment_date``,
        ``yield_est``, ``close``, ``atr`` (14-day daily ATR in price units),
        ``avg_dollar_traded_10d`` (10-day average volume × close), ``currency``;
        sorted by ``ex_date``.

    Raises:
        ValueError: If ``country`` is not in the supported mapping.
    """
    market = COUNTRY_TO_MARKET.get(country.lower())
    if market is None:
        raise ValueError(
            f"unsupported country {country!r}; supported: {sorted(COUNTRY_TO_MARKET)}"
        )

    if timestamp_ms is not None:
        start_s, end_s = week_window(timestamp_ms)
    else:
        if start is None:
            today = date.today()
            start = today - timedelta(days=today.weekday())
        if end is None:
            end = start + timedelta(days=6)
        start_s = int(
            datetime(
                start.year, start.month, start.day, tzinfo=timezone.utc
            ).timestamp()
        )
        end_s = (
            int(datetime(end.year, end.month, end.day, tzinfo=timezone.utc).timestamp())
            + 24 * 3600
            - 1
        )

    extra_filters: list[dict] = []
    if exchanges:
        extra_filters.append(
            {
                "left": "exchange",
                "operation": "in_range",
                "right": sorted(parse_exchange_list(exchanges)),
            }
        )
    if stocks_only:
        extra_filters.append({"left": "type", "operation": "equal", "right": "stock"})
    if primary_only:
        extra_filters.append(
            {"left": "is_primary", "operation": "equal", "right": True}
        )

    rows = _scan(market, "recent", start_s, end_s, extra_filters) + _scan(
        market, "upcoming", start_s, end_s, extra_filters
    )
    df = pd.DataFrame(rows, columns=OUTPUT_COLUMNS)
    if not df.empty:
        df = (
            df.drop_duplicates(subset=["symbol", "ex_date"])
            .sort_values(["ex_date", "symbol"])
            .reset_index(drop=True)
        )
    return df


@app.command()
def main(
    country: str = typer.Option(
        "ca", help=f"country code, one of {sorted(COUNTRY_TO_MARKET)}"
    ),
    timestamp: int | None = typer.Option(
        None, help="week-start unix milliseconds, as in the TradingView calendar URL"
    ),
    start: datetime | None = typer.Option(
        None, formats=["%Y-%m-%d"], help="YYYY-MM-DD"
    ),
    end: datetime | None = typer.Option(None, formats=["%Y-%m-%d"], help="YYYY-MM-DD"),
    exchanges: list[str] | None = typer.Option(
        None,
        help="keep only these exchange prefixes, e.g. TSX,NEO — repeatable or comma-separated",
    ),
    stocks_only: bool = typer.Option(
        False, help="keep only common stocks (drops funds/ETFs, server-side)"
    ),
    primary_only: bool = typer.Option(
        False, help="keep only primary listings (drops cross-listings, server-side)"
    ),
    sorted: bool = False,
    min_dollar_traded: int = 100,
    top_n: int = None,
) -> None:
    """Print stocks going ex-dividend in a date window from TradingView."""
    df = get_dividend_calendar(
        country=country,
        start=start.date() if start else None,
        end=end.date() if end else None,
        timestamp_ms=timestamp,
        exchanges=exchanges,
        stocks_only=stocks_only,
        primary_only=primary_only,
    )
    title = f"Ex-Dividend Calendar ({country.upper()})"
    if exchanges:
        total = len(df)
        df = filter_by_exchanges(df, exchanges)
        logger.info(f"exchange filter kept {len(df)} of {total} rows")
        title = f"Ex-Dividend Calendar ({country.upper()} — {', '.join(exchanges)})"
    if df.empty:
        logger.warning("No ex-dividend entries found in the window.")
        return

    df = df.sort_values(by=["div/atr"], ascending=False) if sorted else df
    df = df[df["avg_dollar_traded_10d"] > min_dollar_traded]
    df = df.head(top_n) if top_n else df
    console.print(df_to_rich_table(df, title=title))
    logger.info(f"{len(df)} rows")
    return df


if __name__ == "__main__":
    app()
