# Trade ideas

A running log of ideas that have been **researched but not built**. Each entry records
the thesis, the evidence gathered, the data sources and their gaps, and what would have
to be built to act on it. The point is that a later session can pick one up without
redoing the legwork.

One idea has already graduated into a working tool: see
[special_dividend_screen.md](special_dividend_screen.md).

All figures below are a **single snapshot** taken 2026-09-11 to 2026-09-18, verified live
against the TradingView scanner API and the Questrade API. They are not backtests. Treat
every number as evidence of a pattern, not as a current quote.

---

## Idea 1 — High-distribution funds

**Thesis.** Canadian covered-call and income funds advertise distributions from 5% to over
100%. Some are genuine income at a fair price. Most of the loudest ones are returning your
own capital. The question is how to separate them.

### Money-market ETFs are a non-problem

The original worry was that cash ETFs would flood a yield screen. They do flood a
*dividend/ATR* screen, because their net asset value barely moves so their average true
range is near zero. That is documented in
[special_dividend_screen.md](special_dividend_screen.md) §5. They do **not** flood a yield
screen, because a money-market fund cannot pay more than short-term rates by construction.

Canadian cash and T-bill funds, 2026-09-18:

| Fund | Yield |
|---|---|
| Global X High Interest Savings (CASH) | 2.06% |
| Harvest Canadian T-Bill (TBIL) | 2.17% |
| Global X 0-3 Month T-Bill (CBIL) | 2.22% |
| Premium Cash Management (MCAD) | 2.32% |
| BMO Money Market (ZMMK) | 2.42% |
| BMO Ultra Short-Term Bond (ZST) | 2.50% |
| Purpose High Interest Savings (PSA) | 2.56% |
| TD Cash Management (TCSH) | 2.56% |

Median 2.37%. So set the yield floor as **risk-free plus a spread**, not as an absolute
number. It excludes the entire category without a hand-written rule and adapts as rates
move. At risk-free plus 2 points (about 4.4%), only 1 of the 34 near-cash funds with a
52-week price range under 2% survives.

Two corollaries worth remembering:

- **A flat 7% floor is too high in this rate environment.** It demands a 4.6-point spread
  and discards the band where the quiet compounders live: the BMO covered-call bank fund at
  5.2% yield with +34% price, the CI banks covered-call at 5.4% with +32%, Harvest Canadian
  dividend leaders at 6.2% with +22%, the iShares financial monthly income fund at 4.3%
  with +21%.
- **Do not filter on volatility.** An ATR floor would exclude money markets but also
  excludes legitimate low-volatility income strategies: floating-rate and credit funds,
  put-write funds, and the AAA CLO funds.

### The yield/return cliff

Median one-year price return by yield band, liquid Canadian funds trading at least
50k CAD/day:

| Yield band | Funds | Median price return | Share negative |
|---|---|---|---|
| 3-5% | 171 | −2.6% | 77% |
| 5-7% | 74 | −0.4% | 54% |
| 7-10% | 58 | +4.5% | 31% |
| 10-13% | 41 | +6.3% | 29% |
| 13-15% | 24 | +14.9% | 29% |
| 15-20% | 23 | −3.1% | 61% |
| 20-30% | 13 | −12.6% | 77% |
| over 30% | 20 | −49.0% | 100% |

An inverted U with a hard cliff around 15%. Below 7% you are mostly in low-growth,
bond-like products. Between 7% and 15% the median fund appreciates *and* pays you. Above
15% the median fund destroys capital, and above 30% every single one did.

**Two caveats that must travel with this table.** It is one snapshot in one market regime,
so the exact boundaries will move. And the funds above 15% are disproportionately recent
launches writing calls on single volatile stocks, so that cohort is not comparable to the
7-15% group — the cliff is partly a change in what kind of product you are looking at, not
purely a dose-response curve.

### The yield is not the return

Total return here is the price change plus trailing distributions, where trailing
distributions equal the quoted yield times the current price. Computed from Questrade
candles over 2025-09-18 to 2026-09-18:

| ETF | Underlying | ETF total return | Underlying total return |
|---|---|---|---|
| AMDY | AMD | +199.5% | +242.5% |
| LLHE | LLY | +53.9% | +51.6% |
| NVHE | NVDA | +39.4% | +28.8% |
| MSHE | MSFT | −6.2% | −2.4% |
| SHPE | SHOP | −15.5% | −13.0% |
| ORCY | ORCL | −14.5% | −50.0% |

This is the textbook covered-call payoff and it is real: the overlay beats the underlying
in a crash and in a modest rally, and lags in a violent rally. Nothing here is a scam.

The instructive case is MSTE, the Harvest fund writing calls on MicroStrategy. It showed a
**110% headline yield** while the price fell 79%.

- Total return was **−60.8%**. MicroStrategy itself returned **−59.9%**. Identical loss,
  after paying a 2.0% management fee.
- The 110% is arithmetic about the past: trailing distributions divided by a price that has
  since collapsed. The current monthly distribution annualizes to **33.6%**, not 110%.
- It is tradable only as a view on MicroStrategy, never as a yield play. And because the
  short calls cap the upside, it is the wrong vehicle for a bounce thesis — a stock
  rebounding off a 60% drawdown moves violently, which is exactly when the cap costs most.

Rule of thumb: **the yield tells you nothing about expected return.** It is your own net
asset value handed back to you.

### If this were built

A `/fund-yield` screen, sibling to `/div-screen`, would: filter `type == "fund"` with a
rate-relative yield floor; compute forward yield from the last distribution and compare it
to the trailing yield to detect a collapsing payout; add one-year price return; and rank
inside the 7-15% band. **Deliberately not built** — the research is here so the decision
can be made later.

---

## Idea 2 — Split-corp distribution-suspension reversal

**Thesis.** Split corps have a hard, published trigger that forces their Class A shares to
stop paying, which causes forced retail selling far beyond the fall in net asset value.
When the trigger reverses, the shares re-rate violently. This is the most
special-situation-shaped instrument in the Canadian fund universe.

### The structure

A split corp holds a portfolio, usually Canadian banks, lifecos or dividend payers, and
divides the claims in two:

- **Preferred shares** — fixed distribution, senior $10 claim on wind-up. Quiet and
  bond-like. Thirteen of the fourteen liquid ones trade between $10.16 and $11.45 against
  $10 par, yielding about 6.5%.
- **Class A shares** — the leveraged residual. Because the preferred claim is fixed, a move
  in the portfolio is amplified. Observed leverage runs 1.6x to 2.4x.

### The $15 rule

Both major sponsors use the same covenant: **no distribution is paid on the Class A shares
if doing so would push net asset value per unit below $15.00**, or if the preferred
distributions are in arrears. The distribution goes to **zero**, not reduced.

This is reflexive. Retail owns these shares purely for the double-digit yield. When the
distribution stops the reason to own it vanishes, and holders sell into an already falling
market, so the price falls much further than net asset value does.

### The worked example

Dividend 15 Split Corp. suspended distributions through the second half of 2023 and again
in June 2024. Class A quarterly closes:

| Quarter end | Price |
|---|---|
| 2023-06-30 | 7.11 |
| 2023-09-30 | **3.94** |
| 2023-12-31 | 5.33 |
| 2024-06-30 | 4.80 |
| 2024-12-31 | 6.30 |
| 2025-12-31 | 7.58 |
| 2026-09-18 | 8.51 |

From the suspension low to today is **+116% in price**, with distributions restored on top.
The mechanism reverses as hard as it breaks: net asset value recovers past $15, the
distribution resumes, the yield reappears on a depressed price, and buyers return.

You are not buying a yield. You are buying a leveraged, forced-selling dislocation with a
published, objective trigger for when it reverses.

### Where the class sits today (2026-09-18)

Leverage is unit value divided by the Class A price. Decline-to-trigger is the portfolio
fall that would take net asset value per unit to $15.

| Fund | Class A | Yield | Leverage | Decline to trigger |
|---|---|---|---|---|
| ESP | 7.63 | 15.5% | 2.36x | 16.9% |
| DGS | 7.99 | 15.1% | 2.34x | 19.8% |
| DFN | 8.55 | 14.1% | 2.28x | 23.0% |
| DF | 8.72 | 13.6% | 2.30x | 25.1% |
| LFE | 9.12 | 13.1% | 2.21x | 25.7% |
| FFN | 9.75 | 13.8% | 2.13x | 27.6% |
| XTD | 9.15 | 6.7% | 2.25x | 27.2% |
| GDV | 11.07 | 10.8% | 1.99x | 32.0% |
| FTN | 11.39 | 13.1% | 1.96x | 32.9% |
| LCS | 12.05 | 7.4% | 1.90x | 34.6% |
| SBC | 12.92 | 9.3% | 1.82x | 36.2% |
| LBS | 12.95 | 9.3% | 1.85x | 37.3% |
| PRM | 14.44 | 8.6% | 1.70x | 39.0% |
| ENS | 16.85 | 9.9% | 1.64x | 45.8% |

Read the last column as **risk, not opportunity**. Nothing is near the trigger today
because financial markets have been strong. The energy and dividend-growth split corps are
the fragile ones, needing only a 17% to 20% portfolio decline to stop paying. This is a
watchlist and a trigger to wait for, not a setup.

Two of these are already in `asset/shortlist.yaml`: `ens.to` and `pic.a.to`.

### The NAV gap

**TradingView returns no net asset value for split corps.** Both `nav` and
`nav_discount_premium` are null for all 18. The sponsors publish it on each fund's own
page, roughly twice a month.

Where a real figure exists the discount can be computed. Class A net asset value is unit
net asset value minus the $10 preferred par:

| | Dividend 15 Split |
|---|---|
| Unit NAV (published 2026-09-15) | $19.49 |
| Less preferred par | −$10.00 |
| Class A NAV | $9.49 |
| Class A market price | $8.55 |
| **Discount** | **−9.9%** |

**Critical caveat.** For the other thirteen funds in the table above, the unit figure is a
market proxy — the Class A price plus the preferred price. Because the preferreds trade
*above* par, that proxy overstates net asset value and **manufactures a discount that is
not real**. Only the Dividend 15 figure is verified against published data. Do not quote a
discount for any other fund without fetching its net asset value first.

### Risks

- **Class A can go to zero.** If unit net asset value is below $10 at wind-up, the
  preferred takes everything. That is roughly twice as far down as the distribution
  trigger, so the decline-to-trigger column understates the distance to total loss.
- **Wind-up dates are real but soft.** Dividend 15 Split terminates 2029-12-01, Brompton
  Split Banc 2027-11-29. Extensions are routine, but the date is a genuine catalyst.
- **Concentrated sector risk.** Most of these hold Canadian financials. Owning several is
  one bet made many times.
- **Retraction rights floor the discount.** Holders can redeem at a formula tied to net
  asset value, and term extensions carry a special retraction at the wind-up calculation.
  A large persistent discount is harder to sustain than in an ordinary closed-end fund.

### Open research directions

1. **Backtest the suspension trade.** Pull full history for all fourteen through the 2020
   crash and the 2022-23 rate shock, locate every suspension and resumption, and measure
   what buying the dislocation actually returned. Establishes whether the Dividend 15 case
   generalizes or is one lucky draw.
2. **Solve the NAV fetch.** Net asset value lives on fourteen separate sponsor pages. They
   are JavaScript-rendered, so plain HTTP scraping returns nothing; a rendering fetch works.
   Determine whether this can run on a schedule, then build the real discount table.
3. **Reconstruct NAV from holdings.** Rather than scraping sponsors, rebuild each portfolio
   from its published holdings and mark it daily with Questrade candles. Gives a live mark
   instead of a twice-monthly stale figure, and would let a screen fire the moment a fund
   approaches $15.
4. **Evaluate the preferreds separately.** They yield about 6.5% on a senior $10 claim and
   are far safer than the Class A. Worth checking whether any trade cheap enough to be
   interesting on their own terms.

Sources: [Quadravest DFN fund features](https://www.quadravest.com/dfn-fund-features),
[Brompton split share primer](https://www.bromptongroup.com/wp-content/uploads/2018/11/Brompton_splitshareprimer.pdf),
[Brompton Split Banc](https://www.bromptongroup.com/product/brompton-split-banc-corp/),
[Self Invested on split share funds](https://selfinvested.substack.com/p/split-share-funds),
[CanadianPreferredShares Class A comparison](https://canadianpreferredshares.ca/compare-class-a-shares-of-split-share-corporations/)

---

## Appendix — data-source notes

Hard-won facts about the two APIs. This section exists to save a future session the probing.

### TradingView scanner (`POST https://scanner.tradingview.com/{market}/scan`)

**Yield fields.** There are two and they behave differently by security type:

| Field | Stocks | ETFs | Closed-end / split corps |
|---|---|---|---|
| `dividends_yield_current` | populated | **null** | populated |
| `dividends_yield` | populated | **populated** | populated |

Use `dividends_yield`. It is the only one that works across all three.

**`dividends_yield` is trailing, not forward.** It is trailing 12-month distributions
divided by the *current* price. Evidence: implied frequency, computed as
`yield ÷ (last_distribution / close)`, has a median of exactly 12.0 across 179 liquid funds
— consistent with monthly payers and a trailing-sum numerator. For MSTE it reads 39,
because the distributions were paid when the price was far higher. **This is the mechanism
behind every absurd headline yield.** Comparing the trailing yield to a forward estimate
(last distribution times 12) is therefore a usable detector for a collapsing payout.

**Security type.** `type == "fund"` plus `typespecs`, which is `['etf']` for ETFs and
`['closedend']` for closed-end funds and split corps.

**Null for funds:** `dps_common_stock_prim_issue_fq` and `_fy`, so the special-dividend
logic in [special_dividend_screen.md](special_dividend_screen.md) cannot classify a fund
and returns `unknown` for all of them.

**Null for split corps:** `nav` and `nav_discount_premium`, for all 18 Canadian ones.
Also `aum` and `expense_ratio`.

**Never confirmed working on any Canadian name:** `dividend_declaration_date`,
`dividend_type`, `dividend_special`, `dividend_frequency`, `dividend_record_date_upcoming`,
`distribution_yield`, `total_return_1y`, `nav_total_return_1y`, `sec_yield_30d`,
`payout_frequency`, `fund_flows_1m`.

**`category` and `focus` are useless as filters.** They return opaque numeric codes and are
inconsistent: cash funds appear under 70/73, 70/2025, 68/73, 58/73 and 69/73, while a
covered-call utilities ETF also carries focus 70. Do not build a filter on them.

**Useful and populated:** `Perf.Y`, `Perf.6M`, `Perf.YTD` (price return, percent),
`price_52_week_high`, `price_52_week_low`, `ATR`, `Volatility.M`, `average_volume_10d_calc`,
`brand`, `close`, `currency`.

### Questrade

`GET v1/symbols/{id}` carries `yield` and `dividend` for funds, and it agrees with
TradingView within about 1%:

| Symbol | TradingView `dividends_yield` | Questrade `yield` |
|---|---|---|
| HDIV | 9.33 | 9.46 |
| HHIS | 28.23 | 28.82 |
| ZWB | 5.21 | 5.25 |

Useful as an independent cross-check, but it needs one call per symbol, so TradingView
remains the right tool for bulk screening. `get_candles` is what produced the total-return
figures in Idea 1.
