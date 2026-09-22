"""Screen high-distribution Canadian securities for a momentum entry.

Finds securities whose distribution is large relative to their daily range, then
waits for a specific entry: **weak today, turning up on the weekly chart.** This
is Elder-style triple-screen logic — the weekly chart sets the direction, the
daily chart finds the pullback.

    ┌─ weak now ────────── daily MACD histogram below a threshold
    ├─ turning up ──────── weekly MACD histogram rising vs the prior bar
    └─ trend is up ─────── weekly market structure is "trending-up"

Both histogram tests are normalised by the ATR of their own timeframe, so a
threshold means the same thing on a $2 stock and a $60 one. Only the *sign* of a
raw MACD histogram is comparable across price levels.

The daily threshold defaults to +0.25 rather than 0.0, which admits names that
are mildly positive on the daily chart. That widens the screen from pure
pullbacks to pullbacks *and* early continuation. Set ``--daily-hist-max 0.0``
for true dips only.

Usage — note this runs as a MODULE, unlike ``scripts/tv_dividend_calendar.py``::

    uv run python -m scripts.tv_fund_yield_screen --help
    uv run python -m scripts.tv_fund_yield_screen --links

It must be ``python -m`` because it imports ``questlit`` and
``scripts.tv_dividend_calendar``, and the project is not installed into the venv.
Running it by path puts ``scripts/`` on ``sys.path`` instead of the repo root and
every one of those imports fails.

See ``docs/fund_yield_screen.md`` for the reasoning, the thresholds and the data
traps this screen works around.
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from typing import Any

import pandas as pd
import requests
import typer
from loguru import logger
from rich.console import Console

from questlit.questrade import QuestradeClient
from questlit.ui.ta_utils import add_MACD, market_classification
from scripts.tv_dividend_calendar import (
    COUNTRY_TO_MARKET,
    HEADERS,
    MAX_RANGE,
    SCANNER_URL,
    TV_TO_QT_SUFFIX,
    candles_link,
    df_to_rich_table,
    exclude_symbol_patterns,
    to_questrade_symbol,
)

logger.remove()
logger.add(sys.stderr, format="<level>{message}</level>", level="INFO")

app = typer.Typer()
console = Console()

# Scanner fields. ``MACD.hist`` is the daily histogram; the ``|1W`` suffix asks
# for the weekly timeframe. Note that ``MACD.hist|1W[1]`` (previous weekly bar)
# returns None — the previous-bar syntax does not combine with a timeframe
# suffix — which is why the weekly "turning up" test needs Questrade candles.
SCAN_COLUMNS = [
    "name",
    "description",
    "type",
    "typespecs",
    "dividends_yield",
    "dividend_amount_recent",
    "close",
    "ATR",
    "average_volume_10d_calc",
    "currency",
    "Perf.Y",
    "MACD.hist",
    "MACD.hist|1W",
    "ATR|1W",
]

# Exchange preference when the same ticker is quoted in several places.
# TSX first is load-bearing: Questrade carries NEO-quoted names under ``.TO``
# and does not resolve the ``.NE`` suffix at all.
EXCHANGE_PRIORITY = {"TSX": 0, "TSXV": 1, "CSE": 2, "NEO": 3}

PREF_PATTERNS = [".PR.", ".PF."]

TABLE_COLUMNS = [
    "symbol",
    "qt_symbol",
    "class",
    "description",
    "dividends_yield",
    "div/atr",
    "atr%",
    "dh_norm",
    "wh_norm",
    "w_structure",
    "Perf.Y",
    "avg_dollar_traded_10d",
]


def classify_security(
    sec_type: str | None, typespecs: Any, description: str | None
) -> str:
    """Label a row as a split corp, closed-end fund, ETF, stock or plain fund.

    Split corps and closed-end funds behave very differently from ETFs — they
    are leveraged, carry wind-up dates and trade away from net asset value — so
    the screen highlights which kind of instrument each hit is.

    Args:
        sec_type: TradingView's ``type`` field, e.g. ``"stock"`` or ``"fund"``.
        typespecs: TradingView's ``typespecs`` list, e.g. ``["etf"]``.
        description: The security's long name, used to spot "Split" corps.

    Returns:
        One of ``"split-corp"``, ``"CEF"``, ``"ETF"``, ``"stock"``, ``"fund"``.

    Examples:
        >>> classify_security("fund", ["closedend"], "Financial 15 Split Corp. Class A")
        'split-corp'
        >>> classify_security("fund", ["closedend"], "Canoe EIT Income Fund")
        'CEF'
        >>> classify_security("fund", ["etf"], "BMO Covered Call Canadian Banks ETF")
        'ETF'
        >>> classify_security("stock", [], "Alphamin Resources Corp.")
        'stock'
        >>> classify_security("fund", None, "Some Mutual Fund")
        'fund'
    """
    specs = " ".join(typespecs).lower() if isinstance(typespecs, (list, tuple)) else ""
    desc = (description or "").lower()
    if "closedend" in specs:
        return "split-corp" if "split" in desc else "CEF"
    if "etf" in specs:
        return "ETF"
    if (sec_type or "").lower() == "stock":
        return "stock"
    return "fund"


def dedupe_listings(df: pd.DataFrame) -> pd.DataFrame:
    """Keep one row per ticker, preferring the exchange Questrade can resolve.

    The same security is often quoted on both TSX and NEO. Questrade carries
    those under ``.TO`` and cannot resolve a ``.NE`` suffix, so the TSX row is
    the useful one even when NEO shows more volume.

    Deduping is on the **ticker**, never the company: ORC.A and ORC.B are
    separate securities with wildly different liquidity, and collapsing them
    would hide the tradeable class.

    Args:
        df: Scan results with ``symbol`` (``EXCHANGE:TICKER``), ``name`` and
            ``avg_dollar_traded_10d`` columns.

    Returns:
        One row per ticker, index reset.

    Examples:
        >>> df = pd.DataFrame(
        ...     {
        ...         "symbol": ["NEO:DXCO", "TSX:DXCO", "TSXV:ORC.B", "TSXV:ORC.A"],
        ...         "name": ["DXCO", "DXCO", "ORC.B", "ORC.A"],
        ...         "avg_dollar_traded_10d": [900000, 100, 50000, 7000],
        ...     }
        ... )
        >>> sorted(dedupe_listings(df)["symbol"])
        ['TSX:DXCO', 'TSXV:ORC.A', 'TSXV:ORC.B']
    """
    if df.empty:
        return df
    out = df.copy()
    out["_exch_rank"] = (
        out["symbol"].str.split(":").str[0].str.upper().map(EXCHANGE_PRIORITY).fillna(9)
    )
    out = out.sort_values(
        ["_exch_rank", "avg_dollar_traded_10d"], ascending=[True, False]
    )
    return out.drop_duplicates("name").drop(columns="_exch_rank").reset_index(drop=True)


def questrade_candidates(tv_symbol: str) -> list[str]:
    """Ticker spellings to try against Questrade, best guess first.

    Questrade does not use the ``.NE`` suffix that TradingView's NEO listings
    imply — those securities resolve as ``.TO``. Trying the mapped suffix, then
    ``.TO``, then the bare ticker covers every case seen.

    Args:
        tv_symbol: TradingView symbol, e.g. ``"NEO:DXCO"``.

    Returns:
        Candidate tickers in resolution order, without duplicates.

    Examples:
        >>> questrade_candidates("NEO:DXCO")
        ['DXCO.NE', 'DXCO.TO', 'DXCO']
        >>> questrade_candidates("TSX:HDIV")
        ['HDIV.TO', 'HDIV']
        >>> questrade_candidates("TSXV:ORC.B")
        ['ORC.B.VN', 'ORC.B.TO', 'ORC.B']
    """
    primary = to_questrade_symbol(tv_symbol)
    ticker = tv_symbol.partition(":")[2].upper() or tv_symbol.upper()
    out: list[str] = []
    for cand in (primary, f"{ticker}.TO", ticker):
        if cand and cand not in out:
            out.append(cand)
    return out


def weekly_momentum(df: pd.DataFrame, weekly_period: int = 32) -> dict[str, Any]:
    """Test a weekly candle frame for a rising histogram inside an uptrend.

    Args:
        df: Weekly OHLC candles with lowercase ``close``/``high``/``low``
            columns, as Questrade returns them.
        weekly_period: Lookback for the market-structure test. The default
            matches the mdash page's weekly badge.

    Returns:
        ``{"turning_up": bool, "structure": str}`` where structure is one of
        ``"trending-up"``, ``"rangebound"`` or ``"trending-down"``.

    Examples:
        >>> def frame(closes):
        ...     return pd.DataFrame(
        ...         {
        ...             "close": closes,
        ...             "high": [c + 0.2 for c in closes],
        ...             "low": [c - 0.2 for c in closes],
        ...         }
        ...     )

        A steady climb trends up, but its histogram has flattened, so there is
        no fresh turn to act on:

        >>> steady = frame([10 + i * 0.5 for i in range(60)])
        >>> weekly_momentum(steady) == {"turning_up": False, "structure": "trending-up"}
        True

        The same climb accelerating into the last bars does turn up:

        >>> accel = frame(
        ...     [10 + i * 0.5 for i in range(50)] + [35 + (i + 1) * 1.5 for i in range(10)]
        ... )
        >>> weekly_momentum(accel) == {"turning_up": True, "structure": "trending-up"}
        True

        A steady decline also shows a "rising" histogram, because it converges
        toward zero from below. That is exactly why the caller must require
        ``trending-up`` as well — the histogram alone would buy a downtrend:

        >>> falling = frame([40 - i * 0.5 for i in range(60)])
        >>> weekly_momentum(falling) == {"turning_up": True, "structure": "trending-down"}
        True
    """
    frame = df.copy()
    add_MACD(frame, price_col="close")
    hist = frame["MACD_histogram"]
    turning_up = bool(hist.iloc[-1] > hist.iloc[-2])
    structure = market_classification(frame, weekly_period)
    return {"turning_up": turning_up, "structure": structure}


def scan_high_yield(
    country: str = "ca",
    min_yield: float = 7.0,
    max_yield: float = 15.0,
    include_types: tuple[str, ...] = ("fund", "stock"),
) -> pd.DataFrame:
    """Fetch the high-distribution universe in one scanner call.

    Args:
        country: Country code, one of ``COUNTRY_TO_MARKET``.
        min_yield: Lower bound on trailing distribution yield, percent.
        max_yield: Upper bound. Above roughly 15% the median fund destroys
            capital, so the ceiling is a real filter rather than a formality.
        include_types: TradingView ``type`` values to keep.

    Returns:
        One row per listing with the raw scanner columns plus ``symbol``.

    Raises:
        ValueError: If ``country`` is not supported.
    """
    market = COUNTRY_TO_MARKET.get(country.lower())
    if market is None:
        raise ValueError(
            f"unsupported country {country!r}; supported: {sorted(COUNTRY_TO_MARKET)}"
        )
    payload = {
        "columns": SCAN_COLUMNS,
        "filter": [
            {
                "left": "dividends_yield",
                "operation": "in_range",
                "right": [min_yield, max_yield],
            },
            {"left": "type", "operation": "in_range", "right": list(include_types)},
        ],
        "range": [0, MAX_RANGE],
    }
    resp = requests.post(
        SCANNER_URL.format(market=market), json=payload, headers=HEADERS, timeout=60
    )
    resp.raise_for_status()
    rows = [[item["s"]] + item["d"] for item in resp.json().get("data", [])]
    return pd.DataFrame(rows, columns=["symbol"] + SCAN_COLUMNS)


def annotate_scan(df: pd.DataFrame) -> pd.DataFrame:
    """Derive the ratio columns the screen ranks and filters on.

    Adds ``avg_dollar_traded_10d``, ``atr%``, ``div/atr`` and the two
    ATR-normalised MACD histograms (``dh_norm`` daily, ``wh_norm`` weekly).

    Args:
        df: Raw scan output from :func:`scan_high_yield`.

    Returns:
        A copy with the derived columns appended.

    Examples:
        >>> df = pd.DataFrame(
        ...     {
        ...         "close": [10.0],
        ...         "ATR": [0.5],
        ...         "ATR|1W": [1.0],
        ...         "dividend_amount_recent": [0.25],
        ...         "average_volume_10d_calc": [1000.0],
        ...         "MACD.hist": [-0.05],
        ...         "MACD.hist|1W": [0.2],
        ...     }
        ... )
        >>> out = annotate_scan(df)
        >>> float(out["div/atr"][0]), float(out["dh_norm"][0]), float(out["wh_norm"][0])
        (0.5, -0.1, 0.2)
    """
    out = df.copy()
    num = lambda col: pd.to_numeric(out[col], errors="coerce")  # noqa: E731
    close, atr, watr = num("close"), num("ATR"), num("ATR|1W")
    out["avg_dollar_traded_10d"] = num("average_volume_10d_calc") * close
    out["atr%"] = atr / close * 100
    out["div/atr"] = num("dividend_amount_recent") / atr
    out["dh_norm"] = num("MACD.hist") / atr
    out["wh_norm"] = num("MACD.hist|1W") / watr
    return out


def _fetch_weekly(
    client: QuestradeClient, tv_symbol: str, lookback_days: int
) -> tuple[str, pd.DataFrame]:
    """Resolve a symbol against Questrade and return its weekly candles."""
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=lookback_days)
    last_error: Exception | None = None
    for candidate in questrade_candidates(tv_symbol):
        try:
            candles = client.get_candles(candidate, start, end, "OneWeek")
        except ValueError as exc:  # unknown symbol — try the next spelling
            last_error = exc
            continue
        if candles:
            return candidate, pd.DataFrame(candles)
    raise ValueError(str(last_error) if last_error else "no candles returned")


@app.command()
def main(
    country: str = typer.Option("ca", help="country code, e.g. ca"),
    min_yield: float = typer.Option(
        7.0,
        help="minimum trailing distribution yield. Must run BEFORE the div/atr "
        "ranking: unfiltered, money-market funds own the top of that ranking "
        "because their ATR is near zero.",
    ),
    max_yield: float = typer.Option(
        15.0,
        help="maximum yield. Above ~15% the median fund destroys capital, so "
        "this excludes the single-stock covered-call cohort.",
    ),
    min_dollar_traded: float = typer.Option(
        100_000, help="minimum 10-day average dollar volume"
    ),
    min_div_atr: float = typer.Option(0.0, help="minimum distribution/ATR ratio"),
    daily_hist_max: float = typer.Option(
        0.25,
        help="weakness threshold: keep rows whose daily MACD histogram divided "
        "by daily ATR is BELOW this. 0.0 is a plain negative-histogram test "
        "(true pullbacks only); the 0.25 default also admits names that are "
        "mildly positive on the daily, so it finds continuation as well as dips.",
    ),
    weekly_hist_min: float = typer.Option(
        0.0,
        help="pre-filter: only spend a Questrade call when the weekly MACD "
        "histogram divided by weekly ATR is ABOVE this. Lower it to catch "
        "turns that begin below zero.",
    ),
    momentum_top: int = typer.Option(
        30, help="how many candidates to run weekly candles on"
    ),
    weekly_period: int = typer.Option(
        32, help="market-structure lookback in weekly bars"
    ),
    min_weekly_bars: int = typer.Option(
        45, help="skip symbols with less weekly history than this"
    ),
    lookback_days: int = typer.Option(1400, help="weekly candle history to request"),
    include_prefs: bool = typer.Option(
        False, help="keep preferred shares (.PR./.PF.), excluded by default"
    ),
    include_types: str = typer.Option(
        "fund,stock", help="TradingView security types to scan"
    ),
    exclude: list[str] | None = typer.Option(
        None, help="drop tickers containing these substrings"
    ),
    top_n: int | None = typer.Option(None, help="keep only the first N setups"),
    links: bool = typer.Option(False, help="add a Candles-page deep link per row"),
    app_url: str = typer.Option("http://localhost:8501", help="QuestLit base URL"),
    output_format: str = typer.Option("table", "--format", help="table or csv"),
) -> None:
    """Find high-distribution securities that are weak now but turning up weekly."""
    types = tuple(t.strip() for t in include_types.split(",") if t.strip())
    df = scan_high_yield(country, min_yield, max_yield, types)
    funnel = [f"scanned {len(df)}"]
    if df.empty:
        logger.warning("No securities in the yield band.")
        return

    df = annotate_scan(df)
    df = df[df["avg_dollar_traded_10d"] >= min_dollar_traded]
    funnel.append(f"liquid {len(df)}")
    df = dedupe_listings(df)
    funnel.append(f"deduped {len(df)}")

    patterns = list(exclude or [])
    if not include_prefs:
        patterns += PREF_PATTERNS
    if patterns:
        df = exclude_symbol_patterns(df, patterns)
        funnel.append(f"after excludes {len(df)}")

    df["class"] = [
        classify_security(t, s, d)
        for t, s, d in zip(df["type"], df["typespecs"], df["description"])
    ]
    df = df[df["div/atr"] >= min_div_atr] if min_div_atr else df
    df = df.dropna(subset=["dh_norm", "div/atr"])
    df = df[df["dh_norm"] < daily_hist_max]
    funnel.append(f"daily-weak {len(df)}")
    df = df[df["wh_norm"] > weekly_hist_min]
    funnel.append(f"weekly pre-filter {len(df)}")

    candidates = df.nlargest(momentum_top, "div/atr")
    if candidates.empty:
        logger.info(" -> ".join(funnel))
        logger.warning("No candidates reached the weekly momentum stage.")
        return

    client = QuestradeClient()
    setups: list[dict[str, Any]] = []
    errors = 0
    for _, row in candidates.iterrows():
        try:
            qt_symbol, weekly = _fetch_weekly(client, row["symbol"], lookback_days)
            if len(weekly) < min_weekly_bars:
                errors += 1
                logger.debug(f"{row['symbol']}: only {len(weekly)} weekly bars")
                continue
            verdict = weekly_momentum(weekly, weekly_period)
        except Exception as exc:  # one bad symbol must not kill the run
            errors += 1
            logger.debug(f"{row['symbol']}: {type(exc).__name__}: {exc}")
            continue
        if not verdict["turning_up"] or verdict["structure"] != "trending-up":
            continue
        record = row.to_dict()
        record["qt_symbol"] = qt_symbol
        record["w_structure"] = verdict["structure"]
        if links:
            record["candles_link"] = candles_link(qt_symbol, app_url)
        setups.append(record)

    funnel.append(f"weekly checked {len(candidates)}")
    funnel.append(f"complete setups {len(setups)}")
    logger.info(" -> ".join(funnel))
    if errors:
        logger.info(f"{errors} symbol(s) skipped (no data or short history)")

    if not setups:
        logger.warning(
            "No complete setups. This is a normal outcome — the screen wants "
            "daily weakness inside a weekly uptrend, which is uncommon."
        )
        return

    out = pd.DataFrame(setups).sort_values("div/atr", ascending=False)
    out = out.head(top_n) if top_n else out
    if output_format == "csv":
        print(out.to_csv(index=False), end="")
    else:
        shown = [c for c in TABLE_COLUMNS if c in out.columns]
        console.print(
            df_to_rich_table(
                out[shown].round(3), title=f"Fund Yield Screen ({country.upper()})"
            )
        )
        if links:
            for row in out.itertuples():
                logger.info(f"{row.qt_symbol}: {row.candles_link}")
    logger.info(f"{len(out)} setup(s)")


if __name__ == "__main__":
    app()
