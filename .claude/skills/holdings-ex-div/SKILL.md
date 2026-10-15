---
name: holdings-ex-div
description: "Which stocks in the book — positions held, or working orders — go ex-dividend in the next few sessions. Use when the user asks what is going ex-dividend, which of their holdings pays soon, whether a pending order will fill before or after an ex-date, what dividends are coming in, or invokes /holdings-ex-div. Covers Canadian listings only and reports the calendar without judging it."
---

**What in the book goes ex-dividend this week.** Backed by
`scripts/holdings_ex_div.py`, which matches Questrade positions and working
orders against TradingView's Canadian ex-dividend calendar.

This is the only check in the repo that looks at *ordinary* dividends on names
the user actually owns. `/div-screen` scans the whole market for **outsized
special** dividends and keeps only rows clearing `div/atr ≥ 1.5`; a regular
quarterly cheque on a holding never appears there. `/position-risk` has no
dividend logic at all. Do not substitute either one for this.

## Run it

```
uv run python -m scripts.holdings_ex_div --sessions 5 --format csv
```

No preflight question — the defaults are the check. Run it as a **module**
(`python -m`); by path, `scripts/` lands on `sys.path` instead of the repo root
and the `questlit` imports fail.

Override only when the invocation says to:

- "next two weeks" / "further out" → `--sessions 10`
- a named account → `--account 12345678`
- "just my positions" / "just my orders" → `--no-orders` / `--no-positions`

`--sessions` counts **weekdays beyond today, and today is always included** —
a name going ex this morning is the most urgent row on the page, not a stale
one, because the TSX has not opened yet. Holidays are not modelled, so a
holiday inside the window buys one fewer session of lead time than the number
implies.

## What the columns mean

CSV: `source` · `account` · `symbol` · `description` · `side` · `qty` ·
`limit` · `ex_date` · `payment_date` · `dividend_amount` · `div_income` ·
`div/atr` · `yield`

- **`source`** — `position` or `order`. The CSV merges the two sections; this
  column carries the split, and the presentation must put it back.
- **`div_income`** — `qty × dividend_amount`. On a position, the cheque. On an
  order, what the cheque *would* be on the unfilled quantity.
- **`div/atr`** — the dividend against the stock's own daily range. The
  ex-date drop is roughly the dividend, so this says whether that drop is
  noise or a real bar. Below ~0.3 it is inside the daily wiggle; above ~1.0 it
  is a visible gap.
- **`yield`** — TradingView's `dividends_yield`: **trailing twelve months over
  the current price**, not forward. A collapsing payer shows an absurd
  headline yield for exactly that reason. Never present it as what the user
  will earn from here.
- **`side` / `limit`** — populated on `order` rows only.

## How to present it

Two sections, **Positions** first, then **Open orders**, each sorted by
`ex_date` (the CSV already arrives that way — **do not re-sort it**). Give each
row one line of fact, not inference:

- Lead with the ex-date and how many sessions out it is. An ex-date of *today*
  is the loudest row: the last cum-dividend session was yesterday, so the
  entitlement is already settled and the gap is about to happen.
- On an `order` row, state plainly where the ex-date sits relative to the
  working order — that a fill before it carries the dividend and a fill on or
  after it does not. State it as mechanics. **Do not advise moving, cancelling
  or chasing the order.**
- Give `div_income` in dollars. A 0.02 `div/atr` on 13 shares is a 91-cent
  event and should read like one.
- When `div/atr` is above ~1.0, say the ex-date drop is larger than a typical
  day's range. Nothing more — this skill does not reason about stops.

**Close with the "Not checked" line whenever the script emits one.** It names
every symbol that could not be looked up, with a reason:

- `non-canadian` — a bare ticker with no `.TO`/`.VN`/`.NE`/`.CN` suffix. Never
  queried, deliberately: bare tickers collide across borders (`T` is Telus in
  Toronto and AT&T in New York), so a lookup would attach a Canadian dividend
  to a US holding.
- `unresolved` — a Canadian-suffixed symbol the scanner returned no row for.
  This is a real mapping failure and worth repeating until it is fixed.

A quiet run is one or two lines. Say nothing in the book goes ex-dividend in
the window, give the "not checked" line if there is one, and stop.

## Reading the numbers honestly

- **Silence is not "pays nothing".** A name absent from the output either has
  no ex-date in the window or does not pay — the script does not distinguish
  them, and neither should the summary. Only the "not checked" list supports a
  claim about coverage.
- **Canada only.** US and any other market are out of scope by construction.
- **Stop-family orders are excluded from the orders section** — `StopLimit`,
  `Stop` and both trailing variants. They are protection on a position the
  Positions section already lists, so including them would print every holding
  twice. A name appearing *only* as a position therefore tells you nothing
  about whether it carries a stop; that is `/position-risk`'s question.
- The vendor's `ex_date` can be wrong in one specific way: for a distribution
  above roughly 25% of share price the published date is really the **record**
  date, and the vendor corrects it within the hour (see
  `docs/special_dividend_screen.md` §5, *Due bills*). It shows up here as a
  `div/atr` far outside anything ordinary — say so rather than reading the
  date literally.
- The same ticker held in two accounts is two rows, and the dividend lands in
  each separately.

Report what the calendar says. **Do not recommend a trade.**
