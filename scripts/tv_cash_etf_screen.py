"""Rank money-market / cash ETFs by forward yield and liquidity.

The place to park idle cash. This is the **inverse** of
``scripts/tv_fund_yield_screen.py``: that screen's 7% yield floor exists to
keep cash funds *out* (their near-zero daily range owns any distribution/ATR
ranking), and this one keeps only them.

    ┌─ universe ──── name says cash / money market / T-bill / ultra-short,
    │                OR the 52-week range (drift-adjusted) is under --max-range
    ├─ yield ─────── last distribution annualised ("dist"), or price drift
    │                annualised for accumulating classes ("drift")
    └─ rank ──────── one table per currency, by forward yield or liquidity

Two data traps shape the design and are worth knowing before reading output:

* TradingView's trailing ``dividends_yield`` is **null for every USD-denominated
  fund** listed in Canada, and its ``dividend_amount_recent`` for those funds is
  quoted in **CAD** against a USD close (PSU.U: 0.438 on TradingView, 0.3119 USD
  on Questrade). So the Canadian branch fetches the native-currency amount from
  Questrade's symbol endpoint; without it a USD row is marked ``dist?``.
* Accumulating share classes (HSAV, ZST.L, nearly every HKEX money-market ETF)
  pay nothing, so their yield is read from price drift over ``--drift-window``.

Usage — this runs as a MODULE, like the other ``scripts/*`` screens::

    uv run python -m scripts.tv_cash_etf_screen --links
    uv run python -m scripts.tv_cash_etf_screen --currency USD
    uv run python -m scripts.tv_cash_etf_screen --country hk

It must be ``python -m`` because it imports ``questlit`` and the sibling scanner
modules, and the project is not installed into the venv.

See ``docs/cash_etf_screen.md`` for the measurements behind every default.
"""

from __future__ import annotations

import re
import sys
import time
from typing import Any, Callable

import pandas as pd
import requests
import typer
from loguru import logger
from rich.console import Console

from questlit.questrade import QuestradeClient
from scripts.tv_dividend_calendar import (
    COUNTRY_TO_MARKET,
    HEADERS,
    MAX_RANGE,
    SCANNER_URL,
    candles_link,
    df_to_rich_table,
    exclude_symbol_patterns,
    to_questrade_symbol,
    tv_link,
)

logger.remove()
logger.add(sys.stderr, format="<level>{message}</level>", level="INFO")

app = typer.Typer()
console = Console()

SCAN_COLUMNS = [
    "name",
    "description",
    "type",
    "typespecs",
    "close",
    "currency",
    "exchange",
    "dividends_yield",
    "dividend_amount_recent",
    "dividend_ex_date_recent",
    "dividend_amount_upcoming",
    "dividend_ex_date_upcoming",
    "expense_ratio",
    "aum",
    "average_volume_10d_calc",
    "ATR",
    "price_52_week_high",
    "price_52_week_low",
    "Perf.Y",
    "Perf.1M",
    "Perf.3M",
    "Perf.6M",
]

# Ordered: first match wins. "cash management" funds are money-market funds in
# all but name, so ``mmf`` is tested before ``hisa`` catches "cash fund".
# ``floating-rate`` is its own class because the label spans government FRNs
# (PFL, XFR) and high-yield loan funds (MFT, ZFH) — the MER and 52-week range
# tell them apart, the name does not.
CLASS_PATTERNS: list[tuple[str, str]] = [
    ("mmf", r"money market|cash management"),
    ("hisa", r"high interest savings|savings account|cash maximizer|cash fund|high interest"),
    ("tbill", r"t-bill|treasury bill|0-3 month"),
    ("ultra-short", r"ultra.?short"),
    ("floating-rate", r"floating.?rate"),
]

# The most an accumulating cash fund plausibly drifts in a year. Without this
# cap the haircut turns a leveraged oil ETF (+250% year, 76% range) into a
# zero-range "cash" fund.
MAX_DRIFT_HAIRCUT = 8.0

# (min_days, max_days, payments_per_year). Gaps outside every band fall back to
# the default, which is monthly because that is what cash ETFs pay.
FREQ_BANDS: list[tuple[int, int, int]] = [
    (20, 45, 12),
    (60, 120, 4),
    (150, 220, 2),
    (300, 400, 1),
]

DRIFT_MONTHS = {"1M": 1, "3M": 3, "6M": 6}

# A distribution older than this is a fund that stopped paying, not a payer.
DIST_STALE_DAYS = 400

# The currency TradingView quotes dividends in for each market. A listing in any
# other currency has its distribution reported in the home currency against a
# close in its own, so the ratio is off by the FX rate.
HOME_CURRENCY = {"ca": "CAD", "hk": "HKD"}

TABLE_COLUMNS = [
    "symbol",
    "qt_symbol",
    "class",
    "description",
    "currency",
    "fwd_yield",
    "yield_basis",
    "freq",
    "dividends_yield",
    "expense_ratio",
    "aum_m",
    "atr%",
    "range52",
    "avg_dollar_traded_10d",
    "listings",
    "flags",
]


def _num(value: Any) -> float | None:
    """Coerce a scanner cell to float, mapping None / NaN / junk to None.

    Examples:
        >>> _num("1.5"), _num(None), _num(float("nan")), _num("abc")
        (1.5, None, None, None)
    """
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return None if out != out else out


def classify_cash_fund(description: str | None) -> str:
    """Label a fund by what its name says it holds.

    The label is a reading aid, not a guarantee: a HISA fund holds bank
    deposits, a money-market or T-bill fund holds government or bank paper,
    and an ultra-short fund holds short corporate bonds with a little credit
    and duration risk. Names are approximate — "Cash Management" funds are
    money-market funds in practice — so the ordering of ``CLASS_PATTERNS``
    encodes the best reading.

    Args:
        description: TradingView's ``description`` (long name).

    Returns:
        One of ``"hisa"``, ``"mmf"``, ``"tbill"``, ``"ultra-short"``, ``"other"``.

    Examples:
        >>> classify_cash_fund("Global X High Interest Savings ETF Trust Units A")
        'hisa'
        >>> classify_cash_fund("TD Cash Management ETF")
        'mmf'
        >>> classify_cash_fund("Global X 0-3 Month T-Bill ETF")
        'tbill'
        >>> classify_cash_fund("BMO Ultra Short-Term Bond ETF")
        'ultra-short'
        >>> classify_cash_fund("iShares DEX Floating Rate Note Index Fund")
        'floating-rate'
        >>> classify_cash_fund("CSOP FTSE US Treasury 20+ Years Index ETF")
        'other'
        >>> classify_cash_fund(None)
        'other'
    """
    desc = description or ""
    for label, pattern in CLASS_PATTERNS:
        if re.search(pattern, desc, re.IGNORECASE):
            return label
    return "other"


def infer_frequency(
    ex_recent_s: Any, ex_upcoming_s: Any, default: int = 12
) -> int:
    """Payments per year, read from the gap between two consecutive ex-dates.

    The vendor moves a row between its ``_recent`` and ``_upcoming`` families
    around the ex-date, so the two can hold the *same* event (gap 0) — that,
    a missing date, a negative gap or a gap between bands all return the
    default rather than a guess.

    Args:
        ex_recent_s: Last ex-date, unix seconds.
        ex_upcoming_s: Next ex-date, unix seconds.
        default: Frequency when the gap is unusable. Cash ETFs pay monthly.

    Returns:
        12, 4, 2 or 1, or ``default``.

    Examples:
        >>> day = 86400
        >>> infer_frequency(0, 30 * day)
        12
        >>> infer_frequency(0, 91 * day)
        4
        >>> infer_frequency(0, 182 * day)
        2
        >>> infer_frequency(0, 365 * day)
        1
        >>> infer_frequency(0, 0), infer_frequency(0, -30 * day), infer_frequency(None, 0)
        (12, 12, 12)
        >>> infer_frequency(0, 50 * day)
        12
    """
    recent, upcoming = _num(ex_recent_s), _num(ex_upcoming_s)
    if recent is None or upcoming is None:
        return default
    gap_days = (upcoming - recent) / 86400
    for lo, hi, freq in FREQ_BANDS:
        if lo <= gap_days <= hi:
            return freq
    return default


def implied_frequency(ttm_yield: Any, amount: Any, close: Any) -> int | None:
    """Payments per year implied by the trailing yield and the last cheque.

    ``dividends_yield`` is trailing-twelve-month distributions over price, so
    ``yield ÷ (amount ÷ close)`` is how many such cheques went into the year.
    Snapped to the nearest of 12 / 4 / 2 / 1 when within 35% of it; ``None``
    otherwise, or when any input is missing. Used as the fallback when the
    ex-date gap is unavailable — HKEX's Global X 0-3 Month Treasury ETF pays
    quarterly and carried no upcoming ex-date, so the monthly default printed
    it at 10.8%.

    Examples:
        >>> implied_frequency(3.875, 0.5, 55.48)
        4
        >>> implied_frequency(2.01, 0.084, 50.08)
        12
        >>> implied_frequency(3.667, 32.16, 3979.05)
        4
        >>> implied_frequency(None, 0.5, 55.48) is None, implied_frequency(2.0, 0, 50) is None
        (True, True)
        >>> implied_frequency(39.0, 0.1, 50.0) is None
        True
    """
    ttm, amt, px = _num(ttm_yield), _num(amount), _num(close)
    if ttm is None or amt is None or px is None or amt <= 0 or px <= 0 or ttm <= 0:
        return None
    implied = ttm / (amt / px * 100)
    for freq in (12, 4, 2, 1):
        if abs(implied - freq) / freq <= 0.35:
            return freq
    return None


def yield_basis(
    amount: Any,
    ex_recent_s: Any,
    perf_pct: Any,
    as_of_s: float | None = None,
    fx_mismatch: bool = False,
) -> str:
    """Decide where a fund's forward yield can be read from.

    A fund is *distributing* when it has a positive recent distribution whose
    ex-date is within ``DIST_STALE_DAYS``; otherwise it is accumulating and
    only price drift carries the yield. This is driven by the dividend fields,
    never the name — HKEX money-market ETFs carry no "accumulating" label.

    Args:
        amount: ``dividend_amount_recent``.
        ex_recent_s: ``dividend_ex_date_recent`` in unix seconds; a missing
            date with a positive amount still counts as distributing.
        perf_pct: The price-return field for the drift window.
        as_of_s: "Now" in unix seconds; defaults to the wall clock.
        fx_mismatch: True when the distribution is quoted in a different
            currency from the close, which marks the basis as suspect.

    Returns:
        ``"dist"``, ``"dist?"`` (distribution present but FX-contaminated),
        ``"drift"`` or ``"n/a"``.

    Examples:
        >>> now = 1_793_000_000
        >>> yield_basis(0.087, now - 30 * 86400, 0.3, as_of_s=now)
        'dist'
        >>> yield_basis(0.087, now - 30 * 86400, 0.3, as_of_s=now, fx_mismatch=True)
        'dist?'
        >>> yield_basis(0.087, now - 500 * 86400, 0.3, as_of_s=now)
        'drift'
        >>> yield_basis(None, None, 0.3, as_of_s=now)
        'drift'
        >>> yield_basis(0.0, None, None, as_of_s=now)
        'n/a'
    """
    amt, ex = _num(amount), _num(ex_recent_s)
    if amt is not None and amt > 0:
        now = time.time() if as_of_s is None else as_of_s
        if ex is None or (now - ex) / 86400 <= DIST_STALE_DAYS:
            return "dist?" if fx_mismatch else "dist"
    return "drift" if _num(perf_pct) is not None else "n/a"


def distribution_yield(amount: Any, close: Any, freq: int) -> float | None:
    """Annualise one distribution against the price, in percent.

    Examples:
        >>> round(distribution_yield(0.3119, 100.305, 12), 3)
        3.731
        >>> distribution_yield(0.1, 0, 12) is None, distribution_yield(None, 50, 12) is None
        (True, True)
    """
    amt, px = _num(amount), _num(close)
    if amt is None or px is None or px <= 0:
        return None
    return amt * freq / px * 100


def drift_yield(perf_pct: Any, months: int = 3) -> float | None:
    """Annualise a price return over ``months`` months, compounded, in percent.

    Three months is the default because the daily close noise on a cash fund
    (0.01–0.16%) is a large fraction of one month's drift (~0.2% at 2.5%/yr)
    but a small fraction of a quarter's, while a quarter still lags a 25 bp
    rate move by six weeks at most.

    Examples:
        >>> round(drift_yield(0.6, 3), 3)
        2.422
        >>> round(drift_yield(0.2, 1), 3)
        2.427
        >>> round(drift_yield(1.2, 6), 3)
        2.414
        >>> drift_yield(None) is None
        True
    """
    perf = _num(perf_pct)
    if perf is None:
        return None
    return ((1 + perf / 100) ** (12 / months) - 1) * 100


def forward_yield(
    amount: Any,
    close: Any,
    freq: int,
    perf_pct: Any,
    basis: str,
    months: int = 3,
) -> float | None:
    """Dispatch to the right yield formula for a basis from :func:`yield_basis`.

    Examples:
        >>> round(forward_yield(0.1, 50.0, 12, None, "dist"), 2)
        2.4
        >>> round(forward_yield(None, 118.7, 12, 0.35, "drift"), 2)
        1.41
        >>> forward_yield(None, 50.0, 12, None, "n/a") is None
        True
    """
    if basis.startswith("dist"):
        return distribution_yield(amount, close, freq)
    if basis == "drift":
        return drift_yield(perf_pct, months)
    return None


def range52_pct(high: Any, low: Any, close: Any) -> float | None:
    """52-week high-minus-low as a percent of the close.

    Examples:
        >>> round(range52_pct(50.10, 49.96, 50.085), 3)
        0.28
        >>> range52_pct(None, 1, 1) is None
        True
    """
    hi, lo, px = _num(high), _num(low), _num(close)
    if hi is None or lo is None or px is None or px <= 0:
        return None
    return (hi - lo) / px * 100


def range52_adj(range52: Any, perf_y: Any, accumulating: bool) -> float | None:
    """Strip an accumulating fund's upward drift out of its 52-week range.

    An accumulating class rises by roughly its yield every year, so its raw
    range reads as volatility it does not have. The haircut applies **only
    when accumulating**: a distributing short-bond ETF with a +2% year must
    keep its raw range, or the gate admits exactly the cohort it exists to
    exclude. It is also capped at ``MAX_DRIFT_HAIRCUT``, because a leveraged
    equity ETF is accumulating too and a +250% year would otherwise erase its
    76% range.

    Examples:
        >>> range52_adj(2.33, 2.0, accumulating=True)
        0.33
        >>> range52_adj(2.9, 2.0, accumulating=False)
        2.9
        >>> range52_adj(2.33, -1.0, accumulating=True)
        2.33
        >>> range52_adj(1.0, 3.0, accumulating=True)
        0.0
        >>> range52_adj(76.3, 247.0, accumulating=True)
        68.3
        >>> range52_adj(None, 1.0, accumulating=True) is None
        True
    """
    rng = _num(range52)
    if rng is None:
        return None
    if not accumulating:
        return rng
    drift = min(max(_num(perf_y) or 0.0, 0.0), MAX_DRIFT_HAIRCUT)
    return round(max(rng - drift, 0.0), 10)


def fx_mismatch(country: str, currency: str | None) -> bool:
    """True when a listing trades in a currency other than the market's own.

    Examples:
        >>> fx_mismatch("ca", "USD"), fx_mismatch("ca", "CAD"), fx_mismatch("hk", "USD")
        (True, False, True)
        >>> fx_mismatch("ca", None), fx_mismatch("us", "USD")
        (False, False)
    """
    home = HOME_CURRENCY.get(country.lower())
    if home is None or not currency:
        return False
    return currency.upper() != home


def fund_base_currency(description: str | None) -> str | None:
    """Read the currency a fund *holds* from its name.

    Checked in priority order CNY, USD, HKD, CAD because Hong Kong names
    carry the counter currency as a suffix ("CSOP USD Money Market ETF HKD")
    and the holding currency is the one that matters.

    Examples:
        >>> fund_base_currency("CSOP USD Money Market ETF HKD")
        'USD'
        >>> fund_base_currency("ChinaAMC RMB Money Market ETF HKD Counter")
        'CNY'
        >>> fund_base_currency("Taikang Hong Kong HKD Money Market ETF")
        'HKD'
        >>> fund_base_currency("Purpose US Cash Fund")
        'USD'
        >>> fund_base_currency("RBC Canadian Ultra Short Term Bond ETF")
        'CAD'
        >>> fund_base_currency("Global X Cash Maximizer Corporate Class ETF") is None
        True
    """
    desc = description or ""
    patterns = [
        ("CNY", r"\bRMB\b|\bCNY\b|\bCNH\b"),
        ("USD", r"\bUSD\b|\bUS\b|\bU\.S\.|US Dollar"),
        ("HKD", r"\bHKD\b|Hong Kong Dollar"),
        ("CAD", r"\bCAD\b|\bCdn\b|Canadian"),
    ]
    for code, pattern in patterns:
        if re.search(pattern, desc, re.IGNORECASE):
            return code
    return None


def fx_exposure(description: str | None, currency: str | None) -> str:
    """Flag a listing whose trading currency differs from what the fund holds.

    Such a row's yield carries the exchange rate: an HKD-listed counter of an
    RMB money-market fund prints a 17% "drift" in a quarter the yuan rallied.
    A currency-hedged class is exempt ("Hedged", but not "Unhedged").

    Returns:
        ``""`` when there is nothing to flag, else ``"fx:<base>"``.

    Examples:
        >>> fx_exposure("Global X USD Money Market ETF", "HKD")
        'fx:USD'
        >>> fx_exposure("CSOP USD Money Market ETF HKD", "USD")
        ''
        >>> fx_exposure("BMO USD Cash Management ETF", "CAD")
        'fx:USD'
        >>> fx_exposure("JPMorgan US Ultra-Short Income Active ETF -Hedged-", "CAD")
        ''
        >>> fx_exposure("US High Interest Savings Account Fund -Unhedged-", "USD")
        ''
        >>> fx_exposure("Global X High Interest Savings ETF", "CAD")
        ''
        >>> fx_exposure(None, "CAD")
        ''
    """
    base = fund_base_currency(description)
    if base is None or not currency:
        return ""
    if re.search(r"(?<!un)hedged", description or "", re.IGNORECASE):
        return ""
    return "" if base == currency.upper() else f"fx:{base}"


def is_etf(typespecs: Any) -> bool:
    """True when TradingView's ``typespecs`` list contains ``etf``.

    Examples:
        >>> is_etf(["etf"]), is_etf(["closedend"]), is_etf(None)
        (True, False, False)
    """
    if not isinstance(typespecs, (list, tuple)):
        return False
    return "etf" in [str(s).lower() for s in typespecs]


def annotate_scan(
    df: pd.DataFrame,
    country: str = "ca",
    drift_window: str = "3M",
    as_of_s: float | None = None,
) -> pd.DataFrame:
    """Derive every column the screen gates, ranks and prints on.

    Adds ``avg_dollar_traded_10d``, ``atr%``, ``aum_m``, ``range52``,
    ``class``, ``fx_note``, ``freq``, ``yield_basis``, ``fwd_yield`` and
    ``range52_adj``.
    Each row is a zip over the scalar helpers above, so every number is
    doctested at the scalar level.

    Args:
        df: Raw scan output from :func:`scan_cash_universe`.
        country: Market code; decides which currency counts as "home".
        drift_window: One of ``DRIFT_MONTHS`` — the ``Perf.*`` field that
            carries an accumulating fund's yield.
        as_of_s: "Now" for the staleness test; defaults to the wall clock.

    Returns:
        A copy with the derived columns appended.

    Raises:
        ValueError: If ``drift_window`` is not one of ``DRIFT_MONTHS``.

    Examples:
        >>> now = 1_793_000_000
        >>> df = pd.DataFrame(
        ...     {
        ...         "symbol": ["TSX:CASH", "TSX:HSAV"],
        ...         "description": ["Global X High Interest Savings ETF", "Global X Cash Maximizer"],
        ...         "currency": ["CAD", "CAD"],
        ...         "close": [50.085, 118.71],
        ...         "ATR": [0.0134, 0.113],
        ...         "aum": [6.6e9, 1.9e9],
        ...         "average_volume_10d_calc": [327257.0, 24650.0],
        ...         "dividend_amount_recent": [0.087, None],
        ...         "dividend_ex_date_recent": [now - 30 * 86400, None],
        ...         "dividend_ex_date_upcoming": [now, None],
        ...         "price_52_week_high": [50.10, 118.92],
        ...         "price_52_week_low": [49.96, 116.15],
        ...         "Perf.Y": [0.01, 2.0],
        ...         "Perf.3M": [0.15, 0.35],
        ...     }
        ... )
        >>> out = annotate_scan(df, as_of_s=now)
        >>> out["yield_basis"].tolist(), out["class"].tolist()
        (['dist', 'drift'], ['hisa', 'hisa'])
        >>> [round(v, 2) for v in out["fwd_yield"]]
        [2.08, 1.41]
        >>> [round(v, 2) for v in out["range52_adj"]]
        [0.28, 0.33]
    """
    if drift_window not in DRIFT_MONTHS:
        raise ValueError(
            f"drift_window must be one of {sorted(DRIFT_MONTHS)}, got {drift_window!r}"
        )
    months = DRIFT_MONTHS[drift_window]
    out = df.copy()

    def col(name: str) -> pd.Series:
        if name in out.columns:
            return pd.to_numeric(out[name], errors="coerce")
        return pd.Series(float("nan"), index=out.index)

    close, atr = col("close"), col("ATR")
    out["avg_dollar_traded_10d"] = col("average_volume_10d_calc") * close
    out["atr%"] = atr / close * 100
    out["aum_m"] = col("aum") / 1e6
    out["range52"] = [
        range52_pct(h, l, c)
        for h, l, c in zip(col("price_52_week_high"), col("price_52_week_low"), close)
    ]
    descriptions = out["description"] if "description" in out.columns else [None] * len(out)
    currencies = out["currency"] if "currency" in out.columns else [None] * len(out)
    out["class"] = [classify_cash_fund(d) for d in descriptions]
    out["fx_note"] = [fx_exposure(d, c) for d, c in zip(descriptions, currencies)]
    # Ex-date gap first, trailing-yield arithmetic second, monthly last.
    out["freq"] = [
        infer_frequency(r, u, default=implied_frequency(y, a, c) or 12)
        for r, u, y, a, c in zip(
            col("dividend_ex_date_recent"),
            col("dividend_ex_date_upcoming"),
            col("dividends_yield"),
            col("dividend_amount_recent"),
            close,
        )
    ]
    perf = col(f"Perf.{drift_window}")
    out["yield_basis"] = [
        yield_basis(a, ex, p, as_of_s=as_of_s, fx_mismatch=fx_mismatch(country, cur))
        for a, ex, p, cur in zip(
            col("dividend_amount_recent"), col("dividend_ex_date_recent"), perf, currencies
        )
    ]
    out["fwd_yield"] = [
        forward_yield(a, c, f, p, b, months)
        for a, c, f, p, b in zip(
            col("dividend_amount_recent"), close, out["freq"], perf, out["yield_basis"]
        )
    ]
    out["range52_adj"] = [
        range52_adj(r, py, accumulating=not b.startswith("dist"))
        for r, py, b in zip(out["range52"], col("Perf.Y"), out["yield_basis"])
    ]
    return out


def gate_universe(
    df: pd.DataFrame, max_range: float, max_atr_pct: float = 0.35
) -> pd.DataFrame:
    """Keep cash-like rows and flag the ones that deserve a second look.

    Two tests. Every row must have a daily range (``atr%``) under
    ``max_atr_pct`` — a Canadian cash fund sits at 0.01–0.16% and an HKEX one
    under ~0.32% (coarser tick sizes), while this keeps out the CAD-listed
    units of a USD fund (FX in the range) and anything leveraged. Then a row
    is admitted if the name classifies it **or** its drift-adjusted 52-week
    range is under ``max_range``.

    A row admitted only by the volatility gate keeps class ``other`` so the
    caller lists it last rather than dropping it — a new cash product with an
    unfamiliar name should surface, not vanish. A name-admitted row whose range
    is *above* the gate gets a ``wide-range`` flag: that is an options-overlay
    T-bill fund, a high-yield loan fund or a bad 52-week print, and the reader
    should look. Any ``fx_note`` from :func:`fx_exposure` is appended to the
    same ``flags`` column.

    A row with no ``atr%`` at all (some accumulating units report none) passes
    the ATR test only when the name admitted it.

    Examples:
        >>> df = pd.DataFrame(
        ...     {
        ...         "symbol": ["TSX:CBIL", "TSX:XSB", "TSX:NEWC", "TSX:HSAV", "TSX:HOU", "TSX:HBIL", "HKEX:3137"],
        ...         "class": ["tbill", "other", "other", "hisa", "other", "tbill", "mmf"],
        ...         "atr%": [0.027, 0.236, 0.05, 0.095, 5.3, 0.198, 0.113],
        ...         "range52_adj": [0.34, 2.9, 0.4, 0.33, 0.0, 6.3, 0.0],
        ...         "fx_note": ["", "", "", "", "", "", "fx:USD"],
        ...     }
        ... )
        >>> out = gate_universe(df, 1.5)
        >>> out["symbol"].tolist()
        ['TSX:CBIL', 'TSX:NEWC', 'TSX:HSAV', 'TSX:HBIL', 'HKEX:3137']
        >>> out["flags"].tolist()
        ['', '', '', 'wide-range', 'fx:USD']
    """
    if df.empty:
        out = df.copy()
        out["flags"] = pd.Series(dtype=object)
        return out
    named = df["class"] != "other"
    atr = pd.to_numeric(df["atr%"], errors="coerce")
    adj = pd.to_numeric(df["range52_adj"], errors="coerce")
    atr_ok = (atr <= max_atr_pct) | (atr.isna() & named)
    tight = (adj <= max_range).fillna(False)
    keep = atr_ok.fillna(False) & (named | tight)
    out = df[keep].copy()
    fx = out["fx_note"].fillna("") if "fx_note" in out.columns else [""] * len(out)
    out["flags"] = [
        ",".join(f for f in ("" if t else "wide-range", note) if f)
        for t, note in zip(tight[keep], fx)
    ]
    return out.reset_index(drop=True)


def preferred_qt_symbol(symbols: list[str]) -> str:
    """Pick the Questrade ticker for a group of listings of one security.

    The TSX listing's ``.TO`` wins when present. A NEO-only listing also maps
    to ``.TO`` — Questrade carries NEO names under that suffix and resolves no
    ``.NE`` at all — which is why this is never derived from whichever listing
    happened to show the most volume.

    Examples:
        >>> preferred_qt_symbol(["NEO:CASH", "TSX:CASH"])
        'CASH.TO'
        >>> preferred_qt_symbol(["NEO:HISA"])
        'HISA.TO'
        >>> preferred_qt_symbol(["TSXV:ORC.B"])
        'ORC.B.VN'
    """
    for sym in symbols:
        exch, _, ticker = sym.partition(":")
        if exch.upper() == "TSX" and ticker:
            return f"{ticker.upper()}.TO"
    for sym in symbols:
        exch, _, ticker = sym.partition(":")
        if exch.upper() == "NEO" and ticker:
            return f"{ticker.upper()}.TO"
    return to_questrade_symbol(symbols[0])


def merge_listings(df: pd.DataFrame) -> pd.DataFrame:
    """Collapse TSX/NEO listings of the same ticker into one row.

    Canada lists most cash ETFs on both exchanges and splits the volume
    between them (CASH: 327k shares on TSX vs 11k on NEO). Since it is one
    security, ``avg_dollar_traded_10d`` is **summed** across listings, the
    highest-volume listing's row is kept, ``listings`` records the count and
    ``qt_symbol`` comes from :func:`preferred_qt_symbol`.

    Grouping is by ticker (``name``), never by description, so PSA and PSU.U
    stay separate. Not for Hong Kong, whose 3096 / 9096 counters trade in
    different currencies and are different trades.

    Examples:
        >>> df = pd.DataFrame(
        ...     {
        ...         "symbol": ["NEO:PSA", "TSX:PSA", "NEO:PSU.U"],
        ...         "name": ["PSA", "PSA", "PSU.U"],
        ...         "avg_dollar_traded_10d": [8_400_000.0, 4_800_000.0, 4_800_000.0],
        ...     }
        ... )
        >>> out = merge_listings(df)
        >>> out[["symbol", "qt_symbol", "listings", "avg_dollar_traded_10d"]].values.tolist()
        [['NEO:PSA', 'PSA.TO', 2, 13200000.0], ['NEO:PSU.U', 'PSU.U.TO', 1, 4800000.0]]
    """
    if df.empty:
        out = df.copy()
        for col in ("listings", "qt_symbol"):
            out[col] = pd.Series(dtype=object)
        return out
    out = df.copy()
    out["_vol"] = pd.to_numeric(out["avg_dollar_traded_10d"], errors="coerce")
    groups = out.groupby("name", sort=False)
    out["listings"] = groups["symbol"].transform("count")
    out["avg_dollar_traded_10d"] = groups["_vol"].transform(lambda s: s.sum(min_count=1))
    out["qt_symbol"] = groups["symbol"].transform(lambda s: preferred_qt_symbol(list(s)))
    out = out.sort_values(["_vol", "symbol"], ascending=[False, True], na_position="last")
    out = out.drop_duplicates("name").drop(columns="_vol")
    # Restore the caller's row order so later sorts are the only reordering.
    return out.sort_index().reset_index(drop=True)


def apply_native_amounts(
    df: pd.DataFrame,
    lookup: Callable[[str], dict[str, Any] | None],
    months: int = 3,
) -> tuple[pd.DataFrame, int]:
    """Replace TradingView's distribution with the broker's native-currency one.

    For every distributing row with a ``qt_symbol``, ``lookup`` is asked for
    Questrade's symbol-details record; a positive ``dividend`` there replaces
    ``dividend_amount_recent``, the yield is recomputed, ``yield_basis`` is
    settled to ``dist`` (the FX doubt is resolved) and ``amount_src`` records
    the swap. Rows the lookup cannot serve are left as they were.

    Args:
        df: Annotated, merged frame.
        lookup: ``qt_symbol -> record or None``; injected so this stays
            network-free under test.
        months: Drift window, forwarded to :func:`forward_yield`.

    Returns:
        ``(frame, misses)`` — the updated copy and how many lookups failed.

    Examples:
        >>> df = pd.DataFrame(
        ...     {
        ...         "qt_symbol": ["PSU.U.TO", "CASH.TO", "HSAV.TO"],
        ...         "close": [100.305, 50.085, 118.71],
        ...         "dividend_amount_recent": [0.438, 0.087, None],
        ...         "freq": [12, 12, 12],
        ...         "Perf.3M": [0.1, 0.15, 0.35],
        ...         "yield_basis": ["dist?", "dist", "drift"],
        ...         "fwd_yield": [5.24, 2.08, 1.41],
        ...     }
        ... )
        >>> book = {"PSU.U.TO": {"dividend": 0.3119}, "CASH.TO": {"dividend": None}}
        >>> out, misses = apply_native_amounts(df, book.get)
        >>> out["yield_basis"].tolist(), out["amount_src"].tolist(), misses
        (['dist', 'dist', 'drift'], ['questrade', 'tradingview', ''], 1)
        >>> round(float(out["fwd_yield"][0]), 2)
        3.73
    """
    out = df.copy()
    out["amount_src"] = [
        "tradingview" if str(b).startswith("dist") else "" for b in out["yield_basis"]
    ]
    misses = 0
    for idx, row in out.iterrows():
        if not str(row["yield_basis"]).startswith("dist") or not row.get("qt_symbol"):
            continue
        record = lookup(row["qt_symbol"])
        amount = _num(record.get("dividend")) if record else None
        if amount is None or amount <= 0:
            misses += 1
            continue
        out.at[idx, "dividend_amount_recent"] = amount
        out.at[idx, "yield_basis"] = "dist"
        out.at[idx, "amount_src"] = "questrade"
        out.at[idx, "fwd_yield"] = forward_yield(
            amount, row["close"], int(row["freq"]), row.get("Perf.3M"), "dist", months
        )
    return out, misses


def rank_rows(
    df: pd.DataFrame, sort: str = "yield", top_n: int | None = None
) -> pd.DataFrame:
    """Order rows per currency, with unclassified rows last.

    Yields are not comparable across currencies, so the sort key is applied
    *within* each currency group and ``top_n`` is per group.

    Args:
        df: Annotated frame with ``currency``, ``class``, ``fwd_yield`` and
            ``avg_dollar_traded_10d``.
        sort: ``"yield"`` or ``"liquidity"``.
        top_n: Rows to keep per currency; ``None`` keeps all.

    Examples:
        >>> df = pd.DataFrame(
        ...     {
        ...         "symbol": ["A", "B", "C", "D"],
        ...         "currency": ["CAD", "USD", "CAD", "CAD"],
        ...         "class": ["hisa", "hisa", "other", "mmf"],
        ...         "fwd_yield": [2.0, 3.5, 9.0, 2.4],
        ...         "avg_dollar_traded_10d": [10.0, 5.0, 1.0, 20.0],
        ...     }
        ... )
        >>> rank_rows(df)["symbol"].tolist()
        ['D', 'A', 'C', 'B']
        >>> rank_rows(df, sort="liquidity", top_n=1)["symbol"].tolist()
        ['D', 'B']
    """
    if sort not in ("yield", "liquidity"):
        raise ValueError(f"sort must be 'yield' or 'liquidity', got {sort!r}")
    if df.empty:
        return df.copy()
    key = "fwd_yield" if sort == "yield" else "avg_dollar_traded_10d"
    out = df.copy()
    out["_other"] = (out["class"] == "other").astype(int)
    out = out.sort_values(
        ["currency", "_other", key, "symbol"],
        ascending=[True, True, False, True],
        na_position="last",
    )
    if top_n:
        out = out.groupby("currency", sort=False, group_keys=False).head(top_n)
    return out.drop(columns="_other").reset_index(drop=True)


def scan_cash_universe(country: str = "ca") -> pd.DataFrame:
    """Fetch every fund in the market in one scanner call.

    No server-side yield or name filter: the whole point is low yields, and
    the universe gate is applied locally so the CA and HK branches share one
    path and the gate can be tested without the network.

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
        "filter": [{"left": "type", "operation": "in_range", "right": ["fund"]}],
        "range": [0, MAX_RANGE],
    }
    resp = requests.post(
        SCANNER_URL.format(market=market), json=payload, headers=HEADERS, timeout=60
    )
    resp.raise_for_status()
    rows = [[item["s"]] + item["d"] for item in resp.json().get("data", [])]
    return pd.DataFrame(rows, columns=["symbol"] + SCAN_COLUMNS)


def _questrade_lookup(client: QuestradeClient) -> Callable[[str], dict[str, Any] | None]:
    """Wrap the client so one unresolvable symbol never aborts the run."""

    def lookup(qt_symbol: str) -> dict[str, Any] | None:
        try:
            return client.get_symbol_details(qt_symbol)
        except Exception as exc:  # unknown symbol, auth hiccup — row keeps TV data
            logger.debug(f"{qt_symbol}: {type(exc).__name__}: {exc}")
            return None

    return lookup


@app.command()
def main(
    country: str = typer.Option("ca", help="market: ca or hk"),
    currency: str = typer.Option(
        "all", help="restrict to one listing currency (CAD, USD, HKD, CNY) or 'all'"
    ),
    min_dollar_traded: float = typer.Option(
        100_000,
        help="minimum 10-day average dollar volume, summed across TSX/NEO listings. "
        "Measured in the row's OWN currency — 100k on a .U fund is USD.",
    ),
    max_range: float = typer.Option(
        1.5,
        help="universe gate: keep unclassified funds only when their 52-week range "
        "(drift-adjusted for accumulating classes) is under this percent of price. "
        "Cash funds sit at 0.2-1.3; short-term bond ETFs start near 2.5. A named "
        "fund above it is kept and flagged 'wide-range'.",
    ),
    max_atr_pct: float = typer.Option(
        0.35,
        help="every row must have a daily ATR under this percent of price. "
        "Canadian cash funds sit at 0.01-0.16, HKEX ones under ~0.32; this drops "
        "CAD-listed units of USD funds and anything leveraged, whatever the name says.",
    ),
    drift_window: str = typer.Option(
        "3M",
        help="Perf window that carries an accumulating fund's yield: 1M, 3M or 6M. "
        "3M is the noise/lag compromise; 1M annualises close noise, 6M lags a cut.",
    ),
    sort: str = typer.Option("yield", help="rank within each currency by yield or liquidity"),
    top_n: int | None = typer.Option(None, help="rows to keep per currency"),
    exclude: list[str] | None = typer.Option(
        None, help="drop tickers containing these substrings"
    ),
    questrade: bool = typer.Option(
        True,
        "--questrade/--no-questrade",
        help="(ca only) fetch each distributing fund's native-currency distribution "
        "from Questrade. Without it a USD-listed fund's yield is off by the FX rate "
        "and marked 'dist?'.",
    ),
    links: bool = typer.Option(False, help="add a Candles-page (ca) or TradingView (hk) link"),
    app_url: str = typer.Option("http://localhost:8501", help="QuestLit base URL"),
    output_format: str = typer.Option("table", "--format", help="table or csv"),
) -> None:
    """Rank money-market / cash ETFs by forward yield and liquidity."""
    country = country.lower()
    months = DRIFT_MONTHS.get(drift_window.upper())
    if months is None:
        raise typer.BadParameter(f"--drift-window must be one of {sorted(DRIFT_MONTHS)}")
    drift_window = drift_window.upper()

    df = scan_cash_universe(country)
    funnel = [f"scanned {len(df)}"]
    df = df[[is_etf(t) for t in df["typespecs"]]]
    funnel.append(f"etf {len(df)}")
    if df.empty:
        logger.info(" -> ".join(funnel))
        logger.warning("No ETFs returned by the scanner.")
        return

    df = annotate_scan(df, country=country, drift_window=drift_window)
    df = gate_universe(df, max_range, max_atr_pct)
    funnel.append(f"in-universe {len(df)}")

    if country == "ca":
        df = merge_listings(df)
        funnel.append(f"merged {len(df)}")
    else:
        df["listings"] = 1
        df["qt_symbol"] = None

    df = df[df["avg_dollar_traded_10d"] >= min_dollar_traded]
    funnel.append(f"liquid {len(df)}")
    if currency.lower() != "all":
        df = df[df["currency"].fillna("").str.upper() == currency.upper()]
        funnel.append(f"{currency.upper()} {len(df)}")
    if exclude:
        df = exclude_symbol_patterns(df, list(exclude))
        funnel.append(f"after excludes {len(df)}")

    if df.empty:
        logger.info(" -> ".join(funnel))
        logger.warning("Nothing passed the universe and liquidity gates.")
        return

    if country == "ca" and questrade:
        df, misses = apply_native_amounts(df, _questrade_lookup(QuestradeClient()), months)
        if misses:
            logger.info(
                f"{misses} distributing fund(s) kept TradingView's amount "
                "(no Questrade record) — any such USD row stays 'dist?'"
            )

    out = rank_rows(df, sort=sort, top_n=top_n)
    if links:
        out["link"] = [
            candles_link(q, app_url) if country == "ca" and q else tv_link(s)
            for q, s in zip(out["qt_symbol"], out["symbol"])
        ]
    funnel.append(f"shown {len(out)}")
    logger.info(" -> ".join(funnel))

    if output_format == "csv":
        print(out.to_csv(index=False), end="")
    else:
        shown = [c for c in TABLE_COLUMNS if c in out.columns and out[c].notna().any()]
        for cur, group in out.groupby("currency", sort=True):
            console.print(
                df_to_rich_table(
                    group[shown].round(3),
                    title=f"Cash ETF Screen ({country.upper()}, {cur})",
                )
            )
        if links:
            for row in out.itertuples():
                logger.info(f"{row.symbol}: {row.link}")
    logger.info(f"{len(out)} fund(s)")


if __name__ == "__main__":
    app()
