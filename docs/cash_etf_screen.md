# Cash-ETF screen

Reference for `scripts/tv_cash_etf_screen.py` and the `/cash-etf-screen` skill: where idle
cash earns the most, with the liquidity and the cost of getting in and out shown next to the
yield. Every default below was measured against the live TradingView scanner on
2026-10-28; the numbers are recorded so a future session can tell drift from breakage.

## 1. What it is, and why it is a separate screen

The fund-yield screen (`docs/fund_yield_screen.md`) ranks income funds by distribution ÷
ATR. Unfiltered, money-market funds own that ranking — 11 of the top 12 liquid Canadian funds
— because their daily range is 0.02–0.03% against 0.6–3% for a real income fund. That screen
therefore gates at 7% yield specifically to keep cash funds *out*. This screen keeps *only*
them. The two cannot be one script with a flag: the universe gate, the yield derivation and
the ranking are all inverted.

Informational only. It reports a ranked table per currency and makes no recommendation.

## 2. The universe gate

Pull every `type == "fund"` row for the market in one scanner call (3,711 for Canada, 386 for
Hong Kong), keep `typespecs ∋ "etf"`, then admit a row if **either**:

- the name classifies it (`CLASS_PATTERNS`, §3), **or**
- its drift-adjusted 52-week range is under `--max-range` (default **1.5%** of price),

**and**, in every case, its daily ATR is under `--max-atr-pct` (default **0.35%** of price).

Measured ranges that set those numbers (52-week high minus low, as % of close):

| Cohort | `range52` | `atr%` |
|---|---|---|
| Distributing cash funds (CASH, PSA, ZMMK, CBIL, CMR, TCSH, CSAV, HISA) | 0.20–0.38 | 0.02–0.04 |
| USD-listed cash funds (PSU.U, UCSH.U, HISU.U, UBIL.U, CUSD.U) | 0.33–0.50 | 0.03–0.07 |
| Ultra-short / floating-rate (ZST, HFR, XFR, PFL, FHIS, RUST, CFRN) | 0.35–1.40 | 0.03–0.12 |
| Accumulating classes (HSAV 2.33, HSUV.U 3.58, ZST.L 2.45, CASH.L 0.85) | ≈ their yield | 0.02–0.16 |
| HKEX money-market ETFs (3053, 3152, 3137, 3096, 9196) | 2.5–5.2 (drift) | 0.04–0.20 |
| HKEX US T-bill ETF (3440 / 9440) | 4.1 | 0.27–0.32 |
| **Short-term bond ETFs** (XSB 2.87, ZCS 2.97, VSC 2.94, ZPS 2.8) | 2.8–3.0 | 0.16–0.24 |
| **Currency ETF** (DLR.U) | 1.68 | 0.06–0.11 |
| **CAD-listed units of a USD fund** (ZUCM) | 6.6 | 0.38 |
| **Leveraged / index corporate-class** (HOU 76, HXT 21) | 14–80 | 0.85–5.4 |

So 1.5% separates cash from short bonds and from the currency ETF, and 0.35% ATR separates
HKEX's coarser tick sizes (the T-bill ETF at HK$55 moves three ticks a day) from the first
thing that is not cash.

### 2.1 The drift haircut, and why it is conditional and capped

An accumulating class rises by roughly its yield every year, so its raw 52-week range reads as
volatility it does not have (HSAV: 2.33% range, 1.99% one-year return). `range52_adj`
subtracts `max(Perf.Y, 0)` — but **only when the row is accumulating** (no live
distribution) and **only up to `MAX_DRIFT_HAIRCUT` = 8%**.

Both conditions were found by breaking them. Unconditional, a distributing short-bond ETF with
a +2% year drops under the gate in any falling-rate year — exactly the cohort the gate exists
to exclude. Uncapped, a leveraged crude-oil ETF (+247% year, 76% range) adjusts to a zero
range and prints as an 800%-yielding cash fund; the first live run had HOU, OILU, NRGU, HXT
and sixteen other leveraged or index ETFs in the "other" section for that reason.

### 2.2 What the gate admits that is not quite cash — and flags instead of hides

A name-admitted row whose adjusted range is **above** `--max-range` carries a `wide-range`
flag rather than being dropped. Seen on the live book:

- **HBIL / HBIL.U** — "Hamilton U.S. T-Bill YIELD MAXIMIZER": T-bills with a covered-call
  overlay, 6.3% range, −5% year. The name says T-bill; the numbers say it is not.
- **MFT, ZFH** — "Floating Rate Income" / "Floating Rate High Yield": leveraged-loan funds,
  5% range, 0.47–0.66% MER. Same class label as a government FRN fund (PFL, XFR, IUFR.U).
- **MNU.U** — a genuine USD money-market fund with a 3.26% range from a single bad
  52-week-high print (103.27 against a $100 fund).
- **JPST** — a hedged ultra-short fund with a 2.5% range: real duration.

Rows admitted on volatility alone keep class `other` and list last. On the live book these
are all target-maturity investment-grade bond ETFs within about a year of maturity (TBCF,
TBCG, TBCH, CTBB, CTBC, NTGA, TBUF.U, TBUG.U) — cash-like by construction, named like bonds.

## 3. Classification

Read from the description, first match wins, case-insensitive:

| class | pattern | holds |
|---|---|---|
| `mmf` | `money market\|cash management` | bank paper, BAs, T-bills |
| `hisa` | `high interest savings\|savings account\|cash maximizer\|cash fund\|high interest` | bank deposits |
| `tbill` | `t-bill\|treasury bill\|0-3 month` | government bills |
| `ultra-short` | `ultra.?short` | short corporate bonds |
| `floating-rate` | `floating.?rate` | anything from government FRNs to leveraged loans |
| `other` | — | admitted by volatility alone |

`mmf` is tested before `hisa` on purpose: "TD Cash Management ETF" and "Purpose USD Cash
Management Fund" are money-market funds, and `hisa`'s "cash fund" would otherwise claim
them. The label is a reading aid; the MER and `range52` columns are what separate a 0.05%
government FRN fund from a 0.66% loan fund inside `floating-rate`.

## 4. The yield

### 4.1 Why TradingView's trailing yield cannot be the ranking

`dividends_yield` is trailing-twelve-month distributions over the current price (see the
appendix in `docs/trade_ideas.md`). Two problems for cash:

1. It is **null for every USD-denominated fund** listed in Canada (PSU.U, UCSH.U, HISU.U,
   UBIL.U, MNU.U, ZUS.U, CUSD.U …) and for every accumulating class. That is a third of
   the Canadian universe and all of Hong Kong.
2. After a cutting cycle it overstates. On 2026-10-28, PSA shows 2.56% trailing against a
   2.15% forward; DXV 6.29% against 2.99%.

### 4.2 The two bases

`yield_basis` records which formula produced `fwd_yield`:

- **`dist`** — `dividend_amount × freq ÷ close`. `freq` is inferred in three steps: the gap
  between `dividend_ex_date_recent` and `dividend_ex_date_upcoming` by band (20–45 days →
  12, 60–120 → 4, 150–220 → 2, 300–400 → 1); failing that, the frequency implied by the
  trailing yield, `dividends_yield ÷ (amount ÷ close)`, snapped to 12 / 4 / 2 / 1 within
  35%; failing that, 12. The first step alone is not enough because the vendor moves a row
  between the `_recent` and `_upcoming` families around the ex-date (gap 0, or no upcoming
  date at all), and the monthly default alone printed HKEX's quarterly-paying Global X 0-3
  Month US Treasury ETF (3440) at 10.8% instead of 3.6%. A distribution older than 400 days
  is a fund that stopped paying, not a payer: it falls through to drift.
- **`drift`** — `(1 + Perf.3M/100)^4 − 1`, the price return over `--drift-window`
  compounded to a year. Three months is the compromise: a cash fund's daily close noise
  (0.01–0.16%) is up to half of one month's drift (~0.2% at 2.5%/yr) and so a 1M window
  annualises noise; a 6M window carries a 25 bp cut half-stale for a quarter. Rows with no
  return for the window (funds under three months old) read `n/a`, not zero.
- **`dist?`** — a distribution is present but quoted in a currency other than the close
  (§4.3). Printed, never ranked as if it were clean.

The basis, not the name, is what marks a fund accumulating. A name heuristic was the first
design — match "accumulating", "corporate class" or "maximizer" in the description, or a
`.L` / `.V` ticker suffix — and it was dropped before shipping: it works for Canada (HSAV,
CASH.L, ZST.L are all labelled) but HKEX money-market ETFs carry no such suffix and mostly do
not say "accumulating", so it would have left nearly the whole Hong Kong table with no yield.
The dividend fields answer the question for both markets, and a second, weaker signal for the
same fact would be dead code. Do not reintroduce it as a "confirmation" column.

### 4.3 TradingView quotes a USD-listed fund's distribution in CAD

Measured 2026-10-28 against Questrade's `GET /v1/symbols/{id}`:

| Fund | TradingView `dividend_amount_recent` | Questrade `dividend` (USD) | ratio |
|---|---|---|---|
| PSU.U | 0.438 | 0.3119 | 1.40 |
| UBIL.U | 0.2165 (upcoming) | 0.154 | 1.41 |
| UCSH.U | 0.2137 (upcoming) | 0.152 | 1.41 |
| HISU.U | 0.472 | 0.336 | 1.40 |
| CASH | 0.084 (upcoming) | 0.084 | 1.00 |
| PSA | 0.0896 | 0.0896 | 1.00 |

The ratio is USD/CAD. This is the same bug `docs/special_dividend_screen.md` §7 records for
HKEX dual counters, and it is why `dividends_yield` is null for these rows: the vendor knows
the currencies disagree and declines to divide. So the Canadian branch runs a second stage:
for every distributing row it calls `QuestradeClient.get_symbol_details(qt_symbol)` and
replaces the amount with the broker's native-currency `dividend` (`amount_src = questrade`),
which is also the *upcoming declared* distribution — the freshest number available. A row
Questrade cannot serve keeps TradingView's amount and, if non-CAD, stays `dist?`.
`--no-questrade` skips the stage; every USD row then reads `dist?` and about 40% too high.

### 4.4 MER is shown, never subtracted

`expense_ratio` populates for Canadian ETFs (0.11–0.28% on cash funds, 0.47–0.66% on the
loan funds) and is reported as a column. It is already netted out of both the distribution
and the NAV, so subtracting it from `fwd_yield` would count it twice.

## 5. Liquidity and the listing merge

Canada lists most of these on both TSX and NEO, and they are one security with the volume
split: CASH trades 327k shares a day on TSX and 11k on NEO. `merge_listings` groups by ticker
(`name`), **sums** `avg_dollar_traded_10d` across the listings, keeps the busier listing's row
and records `listings`. `qt_symbol` always comes from the TSX listing's `.TO`, or `.TO` for a
NEO-only name — Questrade carries NEO names under `.TO` and resolves no `.NE` — and never from
whichever listing happened to win on volume, which is often NEO.

Grouping is by ticker, never description, so PSA and PSU.U stay separate. Hong Kong skips the
merge: 3096 (HKD counter) and 9096 (USD counter) are different trades in different currencies.

`--min-dollar-traded` (default 100 000) is applied after the merge and is **currency-blind**:
100k on a `.U` fund is USD, on an HK row is HKD. The spread proxy is `atr%`, since the scanner
returns `bid` and `ask` as null for every fund.

## 6. The Hong Kong branch

`--country hk` takes the same path with three differences:

- **Links go to TradingView.** Questrade resolves no HK ticker in any spelling, so nothing
  in the HK table is buyable from this stack. `qt_symbol` is empty.
- **Nearly everything is `drift`.** Of 19 rows on the live book, one distributes (3077,
  Premia US Treasury FRN); the rest are accumulating money-market ETFs.
- **Counters carry FX.** The HKD counter of a USD fund (3137, 3096, 3196) or an RMB fund
  (3161, 3461) has the exchange rate inside its price drift; 3461 printed a 17% "yield" in a
  quarter the yuan rallied. `fx_exposure` reads the holding currency from the name (CNY,
  then USD, then HKD, then CAD — HKD last because HK names carry the *counter* currency as a
  suffix) and flags a mismatch as `fx:USD` / `fx:CNY`. A hedged class is exempt.

The 20+-year US Treasury ETFs that match the cash words in their names (3156, 9146, 3433)
are excluded by the ATR and range gates, as intended.

## 7. Output

One rich table **per currency**, sorted by `fwd_yield` (or `avg_dollar_traded_10d` with
`--sort liquidity`) with class `other` last; `--top-n` is per currency. `--format csv` emits
one table whose `currency` and `class` columns carry the split, plus `amount_src`, `fx_note`
and `range52_adj` that the rich table omits. A funnel line goes to stderr:
`scanned → etf → in-universe → merged → liquid → [currency] → [after excludes] → shown`.

Live Canadian run, 2026-10-28: 3711 → 3611 → 144 → 84 → 60 → 60.

The script ranks; the skill sections. `/cash-etf-screen` asks which money (CAD, USD or Hong
Kong) before running, so one invocation produces one currency, and then regroups the rows in
a fixed order: flagged first (so a 7.95% loan fund is read with its caveat), then
distributing cash, distributing short-duration paper, accumulating units, other. The script
deliberately does not do that regrouping itself — `--format csv` stays one flat table with
`class`, `yield_basis` and `flags` carrying everything the sections need.

## 8. What the screen does not check

- Whether a HISA fund's deposits sit with one bank or several, or the OSFI liquidity-rule
  treatment (2023) that caps what those funds can pay relative to T-bill funds.
- Whether a fund is eligible in a registered account, or the tax character of its
  distribution: HISA and money-market income is interest; a corporate-class accumulating
  fund (HSAV, HSUV.U) converts it to a capital gain, which matters in a taxable account and
  not at all in a TFSA or RRSP.
- Whether a fund's NAV is actually constant. `nav` populates for Canadian ETFs but is
  reported in **CAD even for USD-listed funds** (PSU.U: close 100.29 USD, nav 140.99), so no
  premium/discount is computed.
- Settlement, or what happens to a distribution on a unit bought the day before the ex-date.
  `/pre-open-checks` steps 4–5 check ex-dates against held positions and open buy limits.

## 9. Helpers, all doctested and network-free

`classify_cash_fund`, `fund_base_currency`, `fx_exposure`, `infer_frequency`,
`implied_frequency`, `yield_basis`,
`distribution_yield`, `drift_yield`, `forward_yield`, `range52_pct`, `range52_adj`,
`fx_mismatch`, `is_etf`, `annotate_scan`, `gate_universe`, `preferred_qt_symbol`,
`merge_listings`, `apply_native_amounts` (takes an injected `lookup`), `rank_rows`. Tests in
`tests/test_tv_cash_etf_screen.py`.
