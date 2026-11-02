---
name: cash-etf-screen
description: "Rank money-market and cash ETFs by forward yield and liquidity, for parking idle cash: Canadian HISA, money-market, T-bill, ultra-short and floating-rate ETFs in CAD or USD, or HKEX-listed money-market ETFs. Use when the user has idle cash to park, asks where to put cash, wants the best-yielding HISA or money-market ETF, compares cash ETF yields, asks about a T-bill ETF, or invokes /cash-etf-screen. Always asks which money first — CAD, USD or Hong Kong — then reports that one market in sections, without recommending a trade."
---

**Where idle cash earns the most, net of what it costs to get in and out.**
Backed by `scripts/tv_cash_etf_screen.py`, which pulls every Canadian (or Hong
Kong) ETF from the TradingView scanner, keeps the cash-like ones, derives a
forward yield per fund and ranks them.

This is the **inverse** of `/fund-yield-screen`. That screen's 7% yield floor
exists precisely to keep cash funds out — their near-zero daily range owns any
distribution/ATR ranking — and it never shows a 2% payer. Do not run it for
this question. The reasoning behind every default is in
`docs/cash_etf_screen.md`; read that if a threshold needs defending.

## Preflight: which money?

**Always ask before running, unless the invocation already names one.** The
three branches produce tables in different currencies that are not comparable
with each other, and a reader with idle CAD does not need forty USD and HKD
rows in the way. Ask with `AskUserQuestion`, one question, three options:

- **CAD** — Canadian-listed funds trading in CAD. `--currency CAD`
- **USD** — Canadian-listed funds trading in USD (`.U` / `.V` units).
  `--currency USD`
- **Hong Kong** — HKEX-listed money-market ETFs, all currencies (HKD, USD,
  CNY counters). `--country hk`

Skip the question when the invocation says it: "CAD cash", "my Canadian
dollars", "loonies" → CAD; "USD cash", "idle US dollars", "greenbacks" →
USD; "Hong Kong", "HKD", "HKEX" → Hong Kong. `/pre-open-checks`-style callers
that name the market in the invocation must not be re-asked.

Run exactly one branch per invocation. If the user wants a second currency,
that is a second run with its own question answered.

## Run it

```
uv run python -m scripts.tv_cash_etf_screen --links --currency CAD
uv run python -m scripts.tv_cash_etf_screen --links --currency USD
uv run python -m scripts.tv_cash_etf_screen --links --country hk
```

Run it as a **module** (`python -m`); by path, `scripts/` lands on `sys.path`
instead of the repo root and the `questlit` imports fail. Use `--format csv`
when the row count is high; the rich table folds badly past about ten rows.

Further overrides, only when the invocation says to:

- "most liquid" rather than "highest yield" → `--sort liquidity`
- "without the accumulating units" → `--exclude .L --exclude .V`
- "just the top five" → `--top-n 5`

The Canadian branches make one Questrade call per distributing fund to fetch
the native-currency distribution. **Do not pass `--no-questrade`** unless the
token is unavailable: TradingView quotes a USD-listed fund's distribution in
CAD, so without the broker amount every USD row is inflated by the exchange
rate and marked `dist?`.

## What the columns mean

- **`class`** — read from the name, so approximate: `hisa` (bank deposits),
  `mmf` (money-market or "cash management" paper), `tbill` (government
  bills), `ultra-short` (short corporate bonds, a little credit and
  duration), `floating-rate` (anything from government FRNs to high-yield
  loans — the MER and `range52` tell them apart), `other` (admitted by the
  volatility gate alone, usually a target-maturity bond ETF a year from
  maturity).
- **`fwd_yield`** / **`yield_basis`** — the number to rank on, and where it
  came from. `dist` is the last distribution annualised by `freq`
  (`amount_src` says whether the amount is Questrade's native-currency one or
  TradingView's). `drift` is the price return over the drift window
  annualised — the only reading available for accumulating classes, which
  pay nothing (HSAV, CASH.L, ZST.L, nearly every HK money-market ETF).
  `dist?` is a distribution in the wrong currency. `n/a` is a fund too young
  for the window.
- **`dividends_yield`** — TradingView's trailing twelve months. Null for every
  USD-listed fund and for accumulating units. When it sits well above
  `fwd_yield`, rates have been cut inside the year.
- **`expense_ratio`** — the MER in percent. Already netted out of the
  distribution and the NAV, so it is **never subtracted** from `fwd_yield`;
  it is shown because two funds with the same yield and different fees are
  not the same fund.
- **`atr%`** — the daily range as a percent of price, the bid-ask proxy
  (TradingView publishes no quotes). A month's yield on a cash fund is about
  0.2%, so an `atr%` of 0.1 is half a month's income per round trip.
- **`range52`** — 52-week high minus low over price. On an accumulating fund
  this includes its own drift, which the gate removes before testing.
- **`avg_dollar_traded_10d`** — summed across TSX and NEO listings of the same
  ticker (`listings` says how many), in the row's **own** currency.
- **`flags`** — `wide-range` means the name admitted a fund whose range is
  above the gate: an options-overlay "yield maximizer" T-bill fund, a
  high-yield loan fund, or a bad 52-week print. `fx:USD` / `fx:CNY` means the
  fund holds one currency and trades in another, so the yield shown carries
  the exchange rate.

## How to present it

Open with the funnel line and which branch ran. Then split the rows into the
sections below, **in this order**, each its own heading and markdown table.
Inside a section keep the script's order (by `fwd_yield`, descending — **do
not re-sort**). Columns: `symbol` · `qt_symbol` (Canada) · `class` ·
`fwd_yield` · `basis` · `dividends_yield` · `MER` · `atr%` ·
`avg_dollar_traded_10d` · link. A row goes in the **first** section it
matches, so a flagged row is never also listed as cash.

1. **Flagged — look before you read the yield.** Any row with a `wide-range`
   or `fx:` flag, whatever its class or basis. Keep the `flags` column here.
   Explain every flag in words: a `wide-range` T-bill fund is an
   options-overlay product or a bad 52-week print; a `wide-range`
   floating-rate fund holds leveraged loans; an `fx:` row is a currency
   position. This section comes first so the highest numbers on the page are
   read with their caveat, not before it.
2. **Cash, distributing.** Class `hisa`, `mmf` or `tbill` with basis `dist`.
   This is the answer to the question. Note the firmest numbers: a `dist` row
   from `questrade` is the declared upcoming distribution.
3. **Short-duration paper, distributing.** Class `ultra-short` or
   `floating-rate` with basis `dist`. Separate because these hold corporate
   or loan paper with some credit and duration risk, and their yields run
   above cash for that reason. Say so once at the top of the section.
4. **Accumulating units.** Any class with basis `drift` or `n/a`. Say once
   that the yield is a three-month price annualisation: it lags a rate move
   by up to six weeks, carries a quarter's close noise, and can read well
   below a distributing sibling for that reason alone (HISA.L vs HISA,
   HISU.V vs HISU.U). Pair each row with its distributing sibling where one
   exists.
5. **Other.** Class `other` — admitted on price behaviour alone, usually
   target-maturity bond ETFs within a year of maturity. One sentence, not a
   table, unless the user asks.

Omit a section that is empty, and say so in one line if it is the cash
section. For Hong Kong, sections 2 and 3 are usually empty and section 1 holds
most of the table; that is the honest shape, not a problem to fix.

After the tables, one short list of facts, not inference:

- Rows whose `dividends_yield` runs well above `fwd_yield`: the trailing
  number is what the fund *paid*, the forward one is closer to what it pays
  now.
- Rows whose `avg_dollar_traded_10d` is within about 2× the floor, which are
  hard to size into — the floor is in the row's own currency.
- The rows the Questrade stage could not resolve (the script's stderr line),
  so the reader knows which amounts are the vendor's.

Close by reminding the user what this screen does **not** check: whether a
HISA fund's deposits sit with one bank or several, the OSFI liquidity
treatment that caps what those funds pay, whether a fund is eligible in a
registered account, and that a corporate-class accumulating fund turns
interest into a capital gain — which matters in a taxable account and not at
all in a TFSA or RRSP.

## Reading the numbers honestly

- **Yields are not comparable across currencies.** A 3.7% USD row and a 2.3%
  CAD row are different rates on different money. That is why the preflight
  picks one, and why a Hong Kong table still groups by currency inside
  itself.
- **A Hong Kong row is information, not a trade.** Questrade resolves no HK
  ticker in any spelling. Nearly every HK money-market ETF is accumulating,
  so the whole table is `drift`, and the HKD counters of USD and RMB funds
  carry an `fx:` flag because their drift includes the exchange rate.
- **The gate admits by name OR by volatility.** A row with class `other` got
  in on volatility alone; a row with a `wide-range` flag got in on name
  alone. Neither is wrong, both deserve a second look.
- **`freq` is inferred** from the gap between the last and next ex-dates,
  then from the trailing yield when the next date is missing, then monthly.
  Canadian cash ETFs pay monthly; some HKEX T-bill ETFs pay quarterly, and a
  `freq` of 4 there is real. A `freq` of 2 or 1 on a Canadian cash fund is a
  vendor data quirk worth saying out loud.
- **An empty section is a valid result** on a thin market day or with a
  tight `--min-dollar-traded`. Report the funnel line and stop; do not loosen
  `--max-range` or `--max-atr-pct` to manufacture rows, because those are
  what keep short-bond and leveraged ETFs out.

Report what the numbers say. **Do not recommend a trade.**
