"""Fetch TradingView's ex-dividend calendar as a pandas DataFrame.

TradingView's dividend-calendar page (e.g.
https://www.tradingview.com/dividend-calendar/?countries=ca&timestamp=1786946400000)
is client-rendered, but its data comes from the public scanner API at
``POST https://scanner.tradingview.com/{market}/scan`` — so no browser is needed.

Ex-dividend dates live in two field families: ``*_recent`` (already passed) and
``*_upcoming`` (announced, in the future), so both are queried and merged.

Usage:
    uv run python scripts/tv_dividend_calendar.py --country ca --timestamp 1786946400000
    uv run python scripts/tv_dividend_calendar.py --country hk --currency HKD \
        --dps-basis fy --link-target tv --links
    uv run python scripts/tv_dividend_calendar.py --country ca --exchanges TSX,NEO
    uv run python scripts/tv_dividend_calendar.py --days-ahead 14 --exclude .PR.,.PF. \
        --min-dollar-traded 10000 --min-div-atr 1.5 --sorted --links --format csv

Special-dividend detection: TradingView has no "special" flag, so the upcoming
amount is compared against the company's regular dividends-per-share run rate
(``dps_common_stock_prim_issue_fq`` / ``_fy``). See ``docs/special_dividend_screen.md``
for the rule, worked examples, and the cases where it breaks — and §7 for the
Hong Kong branch, where the market is semi-annual (so ``--dps-basis fy``), the
dual counters mis-scale ``div/atr`` (so ``--currency HKD``) and Questrade has no
data (so ``--link-target tv``).
"""

from __future__ import annotations

import sys
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlencode

import numpy as np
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
    "atr%",
    "avg_dollar_traded_10d",
    "currency",
    "dps_fq",
    "dps_fy",
    "type",
]

# Questrade ticker suffix per TradingView exchange prefix (inverse of
# ``questlit.ui.controls.tv_url``).
TV_TO_QT_SUFFIX = {
    "TSX": ".TO",
    "TSXV": ".VN",
    "NEO": ".NE",
    "CSE": ".CN",
}

SPECIAL_ORDER = {"yes": 0, "unknown": 1, "no": 2}

# Which DPS run rate the special-dividend test compares against. "auto" is the
# quarterly-market rule (fq, falling back to fy); "fy" is for semi-annual
# markets like Hong Kong, where dps_fq holds a single cheque. See
# docs/special_dividend_screen.md §7.
DPS_BASIS = ("auto", "fq", "fy")

# The rich table folds long cells, so only a readable subset is displayed;
# ``--format csv`` still emits every column in OUTPUT_COLUMNS.
TABLE_COLUMNS = [
    "symbol",
    "description",
    "dividend_amount",
    "ex_date",
    "payment_date",
    "div/atr",
    "div/dps_fq",
    "div/dps_fy",
    "special",
    "avg_dollar_traded_10d",
    "qt_symbol",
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


def parse_csv_list(items: list[str] | None) -> set[str]:
    """Normalize a list of CLI values to an uppercase set.

    Each list item may itself be comma-separated, so both ``["TSX", "NEO"]``
    and ``["tsx,neo"]`` normalize to the same set.

    Args:
        items: Raw values as passed on the CLI; may be ``None``.

    Returns:
        Uppercase, stripped values; empty set for ``None``/empty input.

    Examples:
        >>> sorted(parse_csv_list(["TSX,neo", " cse "]))
        ['CSE', 'NEO', 'TSX']
        >>> parse_csv_list(None)
        set()
    """
    if not items:
        return set()
    return {x.strip().upper() for item in items for x in item.split(",") if x.strip()}


def exclude_symbol_patterns(
    df: pd.DataFrame, patterns: list[str] | None
) -> pd.DataFrame:
    """Drop rows whose ticker contains any of the given substrings.

    Matching is a case-insensitive plain-substring test against the ticker part
    of ``symbol`` (after ``EXCHANGE:``). Note that a short pattern matches any
    ticker containing it — ``.U`` also drops ``.UN`` and ``.US`` names.

    Args:
        df: Calendar DataFrame with a ``symbol`` column.
        patterns: Substrings to exclude, e.g. ``[".PR.", ".UN"]``; each item may
            be comma-separated. ``None`` or empty returns ``df`` unchanged.

    Returns:
        Filtered DataFrame with the index reset.

    Examples:
        >>> df = pd.DataFrame({"symbol": ["TSX:BCE.PR.K", "TSX:SRU.UN", "TSX:SMVP.U", "TSX:BCE"]})
        >>> exclude_symbol_patterns(df, None)["symbol"].tolist()
        ['TSX:BCE.PR.K', 'TSX:SRU.UN', 'TSX:SMVP.U', 'TSX:BCE']
        >>> exclude_symbol_patterns(df, [".pr."])["symbol"].tolist()
        ['TSX:SRU.UN', 'TSX:SMVP.U', 'TSX:BCE']
        >>> exclude_symbol_patterns(df, [".U"])["symbol"].tolist()
        ['TSX:BCE.PR.K', 'TSX:BCE']
    """
    if not patterns or df.empty:
        return df
    tickers = df["symbol"].str.split(":").str[1].str.upper()
    mask = pd.Series(False, index=df.index)
    for pattern in parse_csv_list(patterns):
        mask |= tickers.str.contains(pattern, regex=False)
    return df[~mask].reset_index(drop=True)


def _missing(value: float | None) -> bool:
    """True when a DPS figure carries no usable run rate (None/NaN/<= 0).

    Examples:
        >>> _missing(None), _missing(0), _missing(float("nan")), _missing(0.1)
        (True, True, True, False)
    """
    if value is None:
        return True
    try:
        value = float(value)
    except (TypeError, ValueError):
        return True
    return value != value or value <= 0


def special_flag(
    amount: float | None,
    dps_fq: float | None,
    dps_fy: float | None,
    fq_mult: float = 2.0,
    fy_mult: float = 1.2,
    basis: str = "auto",
) -> str:
    """Classify a dividend as special by comparing it to the regular run rate.

    ``dps_fq`` sums the dividends paid over the company's last fiscal *quarter*
    and ``dps_fy`` over its last fiscal *year*, so a normal payment of any
    frequency sits at or below 1x its quarterly run rate. A payment that is a
    multiple of it is out of rhythm — the signature of a special dividend.

    The quarterly figure is the sharper test, so it wins when present; ``fy`` is
    only a fallback for annual/irregular payers that reported no dividend last
    quarter. ``fy_mult`` must exceed 1.0 or every annual payer looks special.

    Args:
        amount: The single upcoming/recent dividend from the calendar.
        dps_fq: Dividends per share over the last fiscal quarter.
        dps_fy: Dividends per share over the last fiscal year.
        fq_mult: Multiple of ``dps_fq`` at which a payment counts as special.
        fy_mult: Multiple of ``dps_fy`` used when ``dps_fq`` is unavailable.
        basis: Which run rate to test against — ``"auto"`` (quarterly, falling
            back to annual), ``"fq"`` or ``"fy"``. Semi-annual markets need
            ``"fy"``: a Hong Kong company reports half-yearly, so ``dps_fq``
            holds one cheque and the routinely unequal interim/final pair trips
            ``fq_mult`` by construction.

    Returns:
        ``"yes"``, ``"no"``, or ``"unknown"`` when no run rate is on record
        (a newly initiated dividend or a fund) — those need a manual look.

    Examples:
        ORC.B paid 0.50 against a regular 0.10/quarter — a 5x special:

        >>> special_flag(0.5, 0.1, 0.4)
        'yes'

        Frontera reported nothing last quarter, so the annual figure is used:

        >>> special_flag(8.34, None, 0.25)
        'yes'

        Regular quarterly (BCE), monthly (EIF) and annual (FFH) payers:

        >>> special_flag(0.4375, 0.4375, 2.31)
        'no'
        >>> special_flag(0.24, 0.69, 2.66)
        'no'
        >>> special_flag(20.84, None, 20.84)
        'no'

        No run rate on record at all:

        >>> special_flag(0.1, None, None)
        'unknown'
        >>> special_flag(0.1, 0, 0)
        'unknown'

        A Hong Kong final dividend of 0.30 against an 0.10 interim and a 0.40
        year. The quarterly test sees 3x a cheque and cries special; the annual
        test sees a normal share of the year and does not:

        >>> special_flag(0.3, 0.1, 0.4)
        'yes'
        >>> special_flag(0.3, 0.1, 0.4, basis="fy")
        'no'

        ``basis`` pins the test — it never falls through to the other figure:

        >>> special_flag(8.34, None, 0.25, basis="fq")
        'unknown'
        >>> special_flag(0.5, 0.1, None, basis="fy")
        'unknown'
        >>> special_flag(0.5, 0.1, 0.4, basis="nope")
        Traceback (most recent call last):
        ValueError: basis must be one of ('auto', 'fq', 'fy'), got 'nope'
    """
    if basis not in DPS_BASIS:
        raise ValueError(f"basis must be one of {DPS_BASIS}, got {basis!r}")
    if _missing(amount):
        return "unknown"
    if basis != "fy" and not _missing(dps_fq):
        return "yes" if float(amount) >= fq_mult * float(dps_fq) else "no"
    if basis != "fq" and not _missing(dps_fy):
        return "yes" if float(amount) >= fy_mult * float(dps_fy) else "no"
    return "unknown"


def annotate_special(
    df: pd.DataFrame,
    fq_mult: float = 2.0,
    fy_mult: float = 1.2,
    basis: str = "auto",
) -> pd.DataFrame:
    """Add the dividend/run-rate ratios and the ``special`` flag to a calendar.

    Args:
        df: Calendar DataFrame carrying ``dividend_amount``/``dps_fq``/``dps_fy``.
        fq_mult: Passed through to :func:`special_flag`.
        fy_mult: Passed through to :func:`special_flag`.
        basis: Passed through to :func:`special_flag`. Both ratio columns are
            always computed; ``basis`` only decides which one drives the flag.

    Returns:
        A copy with ``div/dps_fq``, ``div/dps_fy`` and ``special`` appended.

    Examples:
        The last row is a semi-annual final dividend: three times the interim
        cheque, but an ordinary share of its own fiscal year.

        >>> df = pd.DataFrame(
        ...     {
        ...         "dividend_amount": [0.5, 0.4375, 8.34, 0.3],
        ...         "dps_fq": [0.1, 0.4375, None, 0.1],
        ...         "dps_fy": [0.4, 2.31, 0.25, 0.4],
        ...     }
        ... )
        >>> annotate_special(df)["special"].tolist()
        ['yes', 'no', 'yes', 'yes']
        >>> round(float(annotate_special(df)["div/dps_fq"][0]), 2)
        5.0

        The annual basis clears that false positive while keeping the two real
        specials, which are large enough to beat either yardstick:

        >>> annotate_special(df, basis="fy")["special"].tolist()
        ['yes', 'no', 'yes', 'no']
    """
    df = df.copy()
    if df.empty:
        for col in ("div/dps_fq", "div/dps_fy", "special"):
            df[col] = pd.Series(dtype="object")
        return df
    # np.nan (not pd.NA) keeps the columns float64 — pd.NA upcasts to object,
    # which silently defeats DataFrame.round() downstream.
    fq = pd.to_numeric(df["dps_fq"], errors="coerce").replace(0, np.nan)
    fy = pd.to_numeric(df["dps_fy"], errors="coerce").replace(0, np.nan)
    amount = pd.to_numeric(df["dividend_amount"], errors="coerce")
    df["div/dps_fq"] = amount / fq
    df["div/dps_fy"] = amount / fy
    df["special"] = [
        special_flag(a, q, y, fq_mult, fy_mult, basis)
        for a, q, y in zip(amount, df["dps_fq"], df["dps_fy"])
    ]
    return df


def to_questrade_symbol(tv_symbol: str) -> str:
    """Convert a TradingView ``EXCHANGE:TICKER`` to Questrade's ticker format.

    Inverse of ``questlit.ui.controls.tv_url``. Unknown exchanges fall back to
    the bare ticker, which Questrade's symbol search usually still resolves.

    Args:
        tv_symbol: Symbol as returned by the scanner, e.g. ``"TSXV:ORC.B"``.

    Returns:
        The Questrade ticker, e.g. ``"ORC.B.VN"``.

    Examples:
        >>> to_questrade_symbol("TSXV:ORC.B")
        'ORC.B.VN'
        >>> to_questrade_symbol("TSX:BCE")
        'BCE.TO'
        >>> to_questrade_symbol("NEO:FEC")
        'FEC.NE'
        >>> to_questrade_symbol("CSE:XYZ")
        'XYZ.CN'
        >>> to_questrade_symbol("NASDAQ:AAPL")
        'AAPL'
        >>> to_questrade_symbol("BCE")
        'BCE'
    """
    exchange, _, ticker = tv_symbol.partition(":")
    if not ticker:
        return exchange.upper()
    return f"{ticker.upper()}{TV_TO_QT_SUFFIX.get(exchange.upper(), '')}"


def candles_link(qt_symbol: str, app_url: str = "http://localhost:8501") -> str:
    """Build a QuestLit Candles-page deep link for a Questrade ticker.

    Mirrors the link shape built by ``pages/mdash.py``; the Candles page binds
    ``symbol`` to the query params.

    Args:
        qt_symbol: Questrade ticker, e.g. ``"ORC.B.VN"``.
        app_url: Base URL of the running Streamlit app.

    Returns:
        A URL pointing the Candles page at ``qt_symbol``.

    Examples:
        >>> candles_link("ORC.B.VN")
        'http://localhost:8501/candles?symbol=ORC.B.VN'
        >>> candles_link("BCE.TO", "http://box:8080/")
        'http://box:8080/candles?symbol=BCE.TO'
    """
    qs = urlencode({"symbol": qt_symbol.upper()})
    return f"{app_url.rstrip('/')}/candles?{qs}"


def tv_link(tv_symbol: str) -> str:
    """Build a TradingView symbol-page URL from a scanner ``EXCHANGE:TICKER``.

    The fallback link for markets Questrade cannot resolve. Questrade's symbol
    search returns no match for a Hong Kong ticker in any spelling (``1187``,
    ``1187.HK``, ``0700.HK``), so a Candles deep link would be dead — and a bare
    numeric ticker is worse than dead, since ``700`` false-matches unrelated
    index and fund codes.

    Args:
        tv_symbol: Symbol as returned by the scanner, e.g. ``"HKEX:1187"``.

    Returns:
        The TradingView symbol page URL.

    Examples:
        >>> tv_link("HKEX:1187")
        'https://www.tradingview.com/symbols/HKEX-1187/'
        >>> tv_link("TSXV:ORC.B")
        'https://www.tradingview.com/symbols/TSXV-ORC.B/'
        >>> tv_link("bce")
        'https://www.tradingview.com/symbols/BCE/'
    """
    return f"https://www.tradingview.com/symbols/{tv_symbol.upper().replace(':', '-')}/"


def scanner_fetch(
    market: str,
    columns: list[str],
    filters: list[dict],
    sort_by: str,
    sort_order: str = "asc",
    label: str = "",
) -> list[dict]:
    """POST one query to the TradingView scanner and return every matching row.

    Offset pagination is deliberately avoided: with many rows tied on the sort
    key the API orders ties inconsistently per request, so rows shuffle across
    page boundaries and some are silently dropped. Instead, when the first
    request reports more rows than it returned, everything is re-fetched in one
    request sized to ``totalCount`` (capped at ``MAX_RANGE``).

    Args:
        market: Scanner market, e.g. ``"canada"`` (see ``COUNTRY_TO_MARKET``).
        columns: Field names to return, in order.
        filters: Scanner filter clauses (``{"left", "operation", "right"}``).
        sort_by: Field to sort on.
        sort_order: ``"asc"`` or ``"desc"``.
        label: Prefix for the truncation warning.

    Returns:
        The raw ``data`` items: ``{"s": "EXCHANGE:TICKER", "d": [values...]}``,
        with ``d`` ordered as ``columns``.
    """

    def fetch(limit: int) -> dict:
        payload = {
            "columns": columns,
            "filter": filters,
            "sort": {"sortBy": sort_by, "sortOrder": sort_order},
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
                f"{label or market}: {total} rows exceed MAX_RANGE={MAX_RANGE}; "
                "result truncated"
            )
        body = fetch(min(total, MAX_RANGE))
    return body.get("data", []) or []


def _scan(
    market: str,
    family: str,
    start_s: int,
    end_s: int,
    extra_filters: list[dict] | None = None,
) -> list[dict]:
    """Query one ex-dividend field family in a single request (see
    :func:`scanner_fetch` for why it never paginates)."""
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
        "dps_common_stock_prim_issue_fq",
        "dps_common_stock_prim_issue_fy",
        "type",
    ]
    filters = [
        {"left": ex_date_field, "operation": "in_range", "right": [start_s, end_s]}
    ] + (extra_filters or [])

    data = scanner_fetch(market, columns, filters, ex_date_field, label=family)

    rows: list[dict] = []
    for item in data:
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
            dps_fq,
            dps_fy,
            sec_type,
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
                "atr%": (atr * 100 / close if atr and close else None),
                "avg_dollar_traded_10d": (
                    int(avg_vol_10d * close) if avg_vol_10d and close else None
                ),
                "currency": currency,
                "dps_fq": dps_fq,
                "dps_fy": dps_fy,
                "type": sec_type,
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
                "right": sorted(parse_csv_list(exchanges)),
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
    days_ahead: int | None = typer.Option(
        None,
        help="window of today..today+N days; shorthand for --start/--end",
    ),
    exchanges: list[str] | None = typer.Option(
        None,
        help="keep only these exchange prefixes, e.g. TSX,NEO — repeatable or comma-separated",
    ),
    stocks_only: bool = typer.Option(
        False, help="keep only common stocks (drops funds/ETFs, server-side)"
    ),
    primary_only: bool = typer.Option(
        False,
        help="keep only primary listings (server-side). CAUTION: TradingView marks "
        "the illiquid ORC.A as primary and the liquid ORC.B as not — this flag would "
        "have hidden the ORC.B special. Leave it off for special-dividend screening.",
    ),
    exclude: list[str] | None = typer.Option(
        None,
        help="drop symbols whose ticker contains any of these substrings, "
        "e.g. .PR.,.PF. — repeatable or comma-separated",
    ),
    sort_by_div_atr: bool = typer.Option(
        False, "--sorted", help="sort by special flag, then div/atr descending"
    ),
    min_dollar_traded: int = typer.Option(
        100, help="minimum 10-day average dollar volume"
    ),
    top_n: int | None = typer.Option(None, help="keep only the first N rows"),
    min_atr_pct: float = typer.Option(0.1, help="minimum ATR as a percent of close"),
    min_div_atr: float = typer.Option(
        0.0, help="minimum dividend/ATR ratio; 0 disables the filter"
    ),
    fq_mult: float = typer.Option(
        2.0, help="dividend >= this multiple of last-quarter DPS flags as special"
    ),
    fy_mult: float = typer.Option(
        1.2, help="fallback multiple of last-year DPS when quarterly DPS is missing"
    ),
    dps_basis: str = typer.Option(
        "auto",
        help="run rate the special flag tests against: auto (fq then fy), fq, or "
        "fy. Semi-annual markets (Hong Kong) need fy — dps_fq there holds a "
        "single cheque, so an ordinary final dividend trips --fq-mult.",
    ),
    currency: str | None = typer.Option(
        None,
        help="keep only this currency. Load-bearing in Hong Kong: the RMB and "
        "USD dual counters quote the dividend in HKD but close/ATR in their own "
        "currency, which inflates div/atr by the FX rate. Use --currency HKD.",
    ),
    links: bool = typer.Option(
        False, help="add a link column (candles_link or tv_link, see --link-target)"
    ),
    link_target: str = typer.Option(
        "candles",
        help="candles (QuestLit deep link; also adds qt_symbol) or tv "
        "(TradingView symbol page, for markets Questrade cannot resolve)",
    ),
    app_url: str = typer.Option(
        "http://localhost:8501", help="base URL of the QuestLit app, for --links"
    ),
    output_format: str = typer.Option(
        "table", "--format", help="table (rich) or csv (machine-readable)"
    ),
) -> None:
    """Print stocks going ex-dividend in a date window from TradingView."""
    if dps_basis not in DPS_BASIS:
        raise typer.BadParameter(f"--dps-basis must be one of {DPS_BASIS}")
    if link_target not in ("candles", "tv"):
        raise typer.BadParameter("--link-target must be 'candles' or 'tv'")
    if days_ahead is not None:
        if start or end or timestamp:
            raise typer.BadParameter(
                "--days-ahead cannot be combined with --start/--end/--timestamp"
            )
        today = date.today()
        start_date: date | None = today
        end_date: date | None = today + timedelta(days=days_ahead)
    else:
        start_date = start.date() if start else None
        end_date = end.date() if end else None

    df = get_dividend_calendar(
        country=country,
        start=start_date,
        end=end_date,
        timestamp_ms=timestamp,
        exchanges=exchanges,
        stocks_only=stocks_only,
        primary_only=primary_only,
    )
    title = f"Ex-Dividend Calendar ({country.upper()})"
    if exchanges:
        title = f"Ex-Dividend Calendar ({country.upper()} — {', '.join(exchanges)})"
    if exclude:
        total = len(df)
        df = exclude_symbol_patterns(df, exclude)
        logger.info(f"exclude filter dropped {total - len(df)} of {total} rows")
    if currency:
        # Applied here rather than after the ratio filters so the drop count is
        # read against the full universe, and so the dual-counter rows never
        # reach the div/atr ranking they would otherwise top.
        total = len(df)
        df = df[df["currency"] == currency.upper()].reset_index(drop=True)
        logger.info(f"currency filter dropped {total - len(df)} of {total} rows")
    if df.empty:
        logger.warning("No ex-dividend entries found in the window.")
        return

    df = annotate_special(df, fq_mult=fq_mult, fy_mult=fy_mult, basis=dps_basis)
    if link_target == "candles":
        df["qt_symbol"] = df["symbol"].map(to_questrade_symbol)
        if links:
            df["candles_link"] = df["qt_symbol"].map(lambda s: candles_link(s, app_url))
    elif links:
        df["tv_link"] = df["symbol"].map(tv_link)

    df = df[
        (df["avg_dollar_traded_10d"] > min_dollar_traded) & (df["atr%"] > min_atr_pct)
    ]
    if min_div_atr:
        df = df[df["div/atr"] >= min_div_atr]
    if sort_by_div_atr:
        df = df.assign(_rank=df["special"].map(SPECIAL_ORDER).fillna(9)).sort_values(
            ["_rank", "div/atr"], ascending=[True, False]
        ).drop(columns="_rank")
    df = df.head(top_n) if top_n else df

    if df.empty:
        logger.warning("No rows left after filtering.")
        return

    if output_format == "csv":
        print(df.to_csv(index=False), end="")
    else:
        shown = [c for c in TABLE_COLUMNS if c in df.columns]
        console.print(df_to_rich_table(df[shown].round(3), title=title))
        if links:
            label = "symbol" if link_target == "tv" else "qt_symbol"
            col = "tv_link" if link_target == "tv" else "candles_link"
            for row in df.itertuples():
                logger.info(f"{getattr(row, label)}: {getattr(row, col)}")
    logger.info(f"{len(df)} rows")



if __name__ == "__main__":
    app()
