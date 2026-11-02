# Trade ideas

A running log of ideas that have been **researched but not built**. Each entry records
the thesis, the evidence gathered, the data sources and their gaps, and what would have
to be built to act on it. The point is that a later session can pick one up without
redoing the legwork.

One idea has already graduated into a working tool: see
[special_dividend_screen.md](special_dividend_screen.md).

All figures below are a **single snapshot** taken 2026-09-11 to 2026-09-21, verified live
against the TradingView scanner API, the Questrade API and CEFConnect. They are not
backtests. Treat every number as evidence of a pattern, not as a current quote.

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

### Status: built, as `/fund-yield-screen`

This idea graduated into a tool. See [fund_yield_screen.md](fund_yield_screen.md) and
`scripts/tv_fund_yield_screen.py`. Rather than ranking on yield alone it adds an entry
filter: a candidate must be **weak on the daily chart but turning up on the weekly**, which
is Elder triple-screen logic.

The built version departs from the research above in two deliberate ways, both worth
remembering when reading this section:

- **The yield floor is a flat 7%, not rate-relative.** The argument above for risk-free plus
  a spread still holds for a pure yield screen. But the built screen ranks on div/ATR, and
  that ranking needs the gate to do a second job: at 4.4% the top of the list is CLO,
  ultra-short bond and TIPS funds with a 0.08% to 0.18% daily range. Those are fine holdings
  and hopeless momentum candidates, because there is no signal in a flat line.
- **div/ATR is kept as the ranking metric**, at the user's preference, despite the finding
  below that it is dominated by low-volatility names. The yield gate running first is what
  makes it workable.

The 15% ceiling is applied as a hard filter, so the cliff cohort never appears.

Still not built, and still worth doing: the **forward-versus-trailing yield comparison** to
detect a collapsing payout. The screen currently says nothing about whether a distribution
is earned or returned capital.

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

## Idea 3 — US closed-end fund discount capture

**Thesis.** A closed-end fund has a fixed share count, so its price floats free of the
value of what it holds. Buying below net asset value and being repaid at net asset value
is the oldest special situation there is. The catch is that a discount alone is worthless
as a signal, so the work is in finding the ones with a reason to close.

This is the best-instrumented of the three ideas here, by a wide margin, because of one
data source.

### The unlock: CEFConnect publishes the whole universe as JSON

TradingView has **no net asset value for any closed-end fund** — verified null across all
395 US and all 60 Canadian ones. That is the same wall that blocks Idea 2.

CEFConnect serves the entire US universe from a free, unauthenticated endpoint:

```
GET https://www.cefconnect.com/api/v3/dailypricing
```

360 funds, updated daily, ~620 KB of JSON. Field list is in the appendix. It carries
current discount, the fund's own 52-week average discount, **z-scores over 3/6/12 months**,
net asset value with publication date, distribution rate on both price and net asset value,
earnings per share, a managed-distribution flag, a **term flag** marking a hard wind-up
date, leverage, expenses, and returns measured on price *and* on net asset value.

That last pairing is the whole game. Return on net asset value is what the manager earned;
return on price is what you got. The gap between them is the discount moving.

### Canada is a dead end for this idea

Only 43 non-split-corp closed-end funds trade in Canada, and the liquid ones are not income
funds. The list is dominated by Sprott physical commodity trusts (uranium, silver, gold,
platinum), crypto funds, two restaurant royalty funds and a couple of PIMCO vehicles.
Canoe EIT Income Fund (`eit.un.to`, already in `asset/shortlist.yaml`) and Canadian General
Investments are the only classic income/discount names. There is no Canadian equivalent of
the CEFConnect dataset. **If this gets pursued, it is a US trade.**

### A discount is not a signal

As of 2026-09-18: **315 of 360 funds trade below net asset value, median discount −8.56%.**
Trading at a discount is the normal resting state of a closed-end fund. Many have sat at
one for decades without ever closing it. Screening on "cheapest discount" selects for
permanently cheap funds, which is the closed-end version of a value trap.

### The z-score is the metric, but do not anchor it at zero

The useful measure is the discount against the fund's *own* history, which CEFConnect
supplies directly as `ZScore1Yr` / `ZScore6M` / `ZScore3M`.

| ZScore1Yr across the universe | Value |
|---|---|
| Median | **−1.00** |
| 25th percentile | −1.73 |
| Minimum | −3.81 |
| Maximum | +3.16 |

**The median fund sits a full standard deviation below its own average discount.** The
whole sector is out of favour. So a fund at −2.0 is only about one deviation cheap
*relative to its peers*, not two. Anchoring at zero would make half the universe look like
a screaming buy. Any screen built on this must compare each z-score to the universe median
of the day, not to zero.

### Term funds are the cleanest structure in the dataset

27 funds carry `Term == True`, a hard wind-up date at which holders receive net asset value
and the discount must converge to zero. That is a defined-maturity discount capture —
structurally the same bet as Idea 2, but with *guaranteed* convergence rather than a soft
covenant that may never trip.

Liquid term funds at the widest discounts, 2026-09-18:

| Ticker | Fund | Discount | 52wk avg | Z(1yr) | Yield on price | Expenses |
|---|---|---|---|---|---|---|
| BTX | BlackRock Tech and Private Equity Term | −12.30% | −13.81% | +0.70 | 7.18% | 1.46% |
| PDX | PIMCO Dynamic Income Strategy | −11.47% | −9.81% | −1.23 | 7.74% | 3.01% |
| WDI | Western Asset Diversified Income | −10.93% | −5.05% | −2.82 | 14.49% | 4.25% |
| OPP | RiverNorth/DoubleLine Strategic Opps | −10.76% | −8.70% | −1.33 | 15.32% | 2.80% |
| TBLD | Thornburg Income Builder Opps | −10.64% | −5.83% | −3.47 | 6.05% | 1.62% |
| BMEZ | BlackRock Health Sciences Term | −10.18% | −10.96% | +0.58 | 8.00% | 1.37% |
| BSTZ | BlackRock Science and Technology Term | −8.86% | −9.54% | +0.39 | 6.72% | 1.35% |

Note that a wide discount with a *positive* z-score (BTX, BMEZ, BSTZ) means the fund is at
its normal discount, not a dislocated one. For a term fund that is still fine — the
convergence is structural, not sentiment-driven — but it is a different trade from the
mean-reversion names.

### Distribution coverage separates income from liquidation

Of 350 liquid funds: **229 fully cover the distribution from earnings, 68 partly, and 46
have negative earnings** — paying entirely out of capital. Funds with a managed
distribution policy, a fixed payout regardless of what the portfolio earns, show materially
weaker coverage than the rest (median 1.22 vs 3.77 on the same ratio).

The trap list is the same illusion as the single-stock covered-call ETFs in Idea 1, in a
different wrapper:

| Ticker | Fund | Yield on price | Discount | Earnings | Managed dist. |
|---|---|---|---|---|---|
| GGT | Gabelli Multimedia | 24.24% | **+13.47%** | negative | no |
| CRF | Cornerstone Total Return | 23.21% | **+1.16%** | negative | yes |
| CLM | Cornerstone Strategic Investment | 23.14% | **+1.61%** | negative | yes |
| RIV | RiverNorth Opportunities | 14.88% | −10.15% | negative | yes |
| IFN | Aberdeen India | 13.55% | −11.29% | negative | yes |

The first three trade at a **premium**. You are paying above asset value for a fund that is
shredding itself to hand you your own money.

**Caveat on the coverage metric.** I verified that `CurrentDistribution` is per payment —
amount × frequency ÷ price reproduces `DistributionRatePrice` with a median error of 0.000
points. But `EarningsPerShare` is on some other period: annualising it the same way gives
an implausible 26.5% median earnings yield against an 8.5% median distribution rate, so it
is probably quarterly or trailing-twelve-month. **Therefore `EPS / CurrentDistribution` is
reliable in sign only, not in magnitude.** Negative earnings is unambiguous, and that is
the part that matters.

### A candidate setup list, for shape only

Wide discount versus own history (z ≤ −2.0) *and* positive earnings, liquid, 2026-09-18:

| Ticker | Fund | Discount | 52wk avg | Z(1yr) | Yield | Expenses |
|---|---|---|---|---|---|---|
| ACP | abrdn Income Credit Strategies | −11.76% | −5.55% | −3.81 | 14.19% | 3.94% |
| FPF | First Trust Interm Dur Pref & Income | −9.16% | −5.50% | −3.47 | 9.90% | 4.20% |
| TBLD | Thornburg Income Builder Opps | −10.64% | −5.83% | −3.47 | 6.05% | 1.62% |
| JPC | Nuveen Pref & Income Opps | −6.08% | −0.36% | −3.31 | 10.55% | 4.67% |
| FT | Franklin Universal Trust | −12.17% | −8.35% | −3.00 | 6.93% | 2.99% |

Note the expense ratios. Several of these charge 4%+, which on a leveraged fund includes
borrowing cost. A 6-point discount closing is one year of fees at that rate.

### How this compares to the other two ideas

| | Idea 2, split corps | Idea 3, US CEFs |
|---|---|---|
| Trigger | $15 covenant, soft, may never trip | Wind-up date, hard, on 27 term funds |
| Data source | Scrape 14 sponsor pages | One JSON call |
| NAV freshness | Twice monthly | Daily |
| Liquid universe | 14 | 350 |
| History for timing | Must be built | Z-scores supplied |
| Market | Canadian, familiar | US, currency exposure |

### Open research directions

1. **Backtest discount mean reversion.** Does a z-score below −2, adjusted for the universe
   median that day, actually predict excess return over the following 3-12 months? The
   endpoint is a daily snapshot, so this needs a capture job running forward, or a
   historical source.
2. **Term-fund convergence maths.** For each term fund, compute annualised return from
   discount convergence alone given its wind-up date, and compare to the expense ratio.
   That is a near-closed-form expected return and the most defensible number in this whole
   document.
3. **Check whether the endpoint has siblings.** A pricing-history or distribution-history
   route would remove the need to capture snapshots forward.
4. **Currency and tax.** US CEF distributions to a Canadian holder carry withholding that
   differs by account type. A 14% yield is not 14% in a taxable account. Work out the real
   after-tax figure before sizing anything.

Sources: [CEFConnect](https://www.cefconnect.com/), [CEFData PSLV profile](https://cefdata.com/funds/pslv/)

---

## Idea 4 — Canadian corporate actions

**Thesis.** `/div-screen` works because ex-dividends are a *calendar* that TradingView
publishes in bulk. Corporate actions are *events*, and no free source publishes them in bulk
for Canada — the scanner's 3,785-field catalogue contains **zero** fields matching `merger`,
`acqui`, `tender`, `delist`, `halt` or `repurchase`. So there is no incremental version of
this built on the existing screen; it needs a different architecture.

Three are possible, and they differ in kind rather than degree:

| Architecture | New data | Latency | Serves |
|---|---|---|---|
| **Diff engine** — snapshot the universe daily, diff it | none | **accrual: nothing on day 1** | spinoffs, consolidations, delistings, graduations, realized buybacks |
| **Event feed** — newswire.ca RSS + keyword match | one scraper | immediate | SIBs, plans of arrangement, take-over bids |
| **Valuation engine** — split-corp / CEF NAV | one scraper, **half blocked** | immediate, exact | the $15 covenant, retraction arb, pref pull-to-par, CEF discounts |

**The NAV question from the appendix below is now partly answered.** It is *split by manager*:
Brompton serves `NAV per Unit` and the $15.00 covenant in static HTML to plain curl, while
Quadravest is a Wix SPA with no NAV in its markup — and Quadravest holds DFN, FFN and FTN, the
largest names in the category.

**Data gaps.** Rights offerings are undetectable (no `.RT`/`.WT` tickers exist in the scanner,
and SEDAR+ is behind a bot wall). Newsfile, the dominant TSXV/CSE wire, serves 0-byte bodies.
CIRO's halt feed is 403. No free third-party API covers Canadian M&A.

**Status: researched, not built.** Full taxonomy of 12 setups, the verified source list, the
dead ends and the tax treatment are in
[canadian_corporate_actions.md](canadian_corporate_actions.md).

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
Also `aum` and `expense_ratio`. **Those three do populate for ETFs** (measured 2026-10-28 on
48 Canadian cash-ETF listings: `expense_ratio` 0.11–0.73%, `aum` and `nav` present on all
but two) — the null was a split-corp finding, not a field finding. Two gotchas on ETFs:
`nav` is reported in **CAD even for a USD-listed fund** (PSU.U close 100.29 USD, nav
140.99), so a naive premium is off by the FX rate; and **`dividends_yield` is null for every
USD-denominated fund** (PSU.U, UCSH.U, HISU.U, UBIL.U, MNU.U, ZUS.U) because
`dividend_amount_recent` on those rows is quoted in **CAD** against a USD close (PSU.U 0.438
vs Questrade's 0.3119 USD — the ratio is USD/CAD). The same dual-currency bug as HKEX
counters in `special_dividend_screen.md` §7; `cash_etf_screen.md` §4.3 has the table.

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

**The full field list is a public GET endpoint:** `https://scanner.tradingview.com/canada/metainfo`
— no auth, no POST body, **3,785 fields**, 193 KB. But the field set is *byte-identical* across
`canada`, `america` and `uk` (only `financial_currency` differs), so it is a **global catalogue,
not a per-market capability list.** Presence there does not mean populated for TSXV.

**No corporate-action fields exist.** Grepping all 3,785: `merger` 0, `acqui` 0, `tender` 0,
`delist` 0, `halt` 0, `repurchase` 0. The single `split` hit is `ipo_splitfactor_to_offer`,
an IPO field.

**Buyback and share-count fields are populated, including down-market** (measured over 4,655
Canadian stocks): `share_buyback_ratio_fy` 92%, `total_shares_outstanding_current` 93%,
`float_shares_percent_current` 91%, `share_buyback_ratio_fq` 90%, `buyback_yield` 89% — and
`buyback_yield` covers 1,173 of 1,316 TSXV and 457 of 572 CSE names. This is the only buyback
signal in any free source.

**`brand` is null for all 99 Canadian closed-end names**, contrary to its listing above as
populated. Map the sponsor from the ticker or description instead.

**No rights or warrants exist in the universe.** A sweep of all 8,617 Canadian instruments
found zero `.RT` and zero `.WT` tickers and no warrant/right `typespecs` value. Census:
`stock/common` 4,154, `fund/etf` 3,526, `stock/preferred` 501, `dr` 334, `fund/closedend` 99.
An `.H` suffix (88 names) is the TSXV **NEX** board.

**Universe size:** 8,617 instruments; 4,655 stocks, by exchange NEO 1,809 / TSXV 1,316 /
TSX 958 / CSE 572. NEO carries dual listings of TSX names — dedupe by company.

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

### CEFConnect (`GET https://www.cefconnect.com/api/v3/dailypricing`)

Free, unauthenticated, no key. Returns a JSON array of ~360 US closed-end funds, one object
per fund, about 620 KB. Send a browser `User-Agent` and a `Referer: https://www.cefconnect.com/`
header — without them the request still worked in testing, but the site 302s other paths to
an error page, so be defensive.

Sibling paths that do **not** work: anything under `/api/v3/DailyPricing.asmx/...` or
`/api/v3/FundSearch.asmx/...` returns a 302 to a 404 page. The lowercase `dailypricing`
route is the one that responds.

Fields worth knowing, grouped by what they are for:

| Purpose | Fields |
|---|---|
| Identity | `Ticker`, `Name`, `Cusip`, `NavTicker`, `SponsorName`, `CategoryName`, `Strategy` |
| Discount | `Discount`, `Discount52WkAvg`, `ZScore1Yr`, `ZScore6M`, `ZScore3M`, `ZScoreDate`, `IsDiscountBelow52WkAvg` |
| Value | `NAV`, `NAVPublished`, `Price`, `PriceChange`, `Price52WkAvg`, `IsPriceBelow52WkAvg` |
| Distribution | `DistributionRatePrice`, `DistributionRateNAV`, `CurrentDistribution`, `DistributionAmtUSD`, `DistributionFrequency`, `DistributionDate`, `IsManagedDistribution`, `UNIIPerShare` |
| Coverage | `EarningsPerShare` (see the sign-only caveat in Idea 3) |
| Structure | `Term` (hard wind-up date), `IsLeveraged`, `LeverageRatioPercentage`, `InceptionDate`, `InceptionPrice` |
| Size and cost | `TotalAssetsUSDm`, `MarketCapUSDm`, `AvgDailyVolume`, `ExpenseRatio` |
| Performance | `ReturnOnNAV` / `ReturnOnPrice`, `YTDRetOnNav` / `YTDRetOnPrice`, `Yr3RetOnNav` / `Yr3RetOnPrice`, `Yr5RetOnNav` / `Yr5RetOnPrice` |
| Fixed income only | `AverageCoupon`, `AverageWeightedMaturity`, `AvgBondPrice`, `EffDurationLevAdj`, `AMTPercentage`, `PrerefundedPercentage` |

Verified unit conventions:

- `CurrentDistribution` is **per payment**, not annual. `CurrentDistribution × frequency ÷ Price`
  reproduces `DistributionRatePrice` with a median absolute error of 0.000 points across the
  universe, so `DistributionFrequency` maps cleanly to 12 / 4 / 2 / 1.
- `EarningsPerShare` is **not** per payment. Annualising it the same way gives a 26.5% median
  earnings yield against an 8.5% median distribution rate, so it is quarterly or trailing
  twelve months. Use it for its sign, never for a coverage multiple.
- `Discount` is already a percentage, negative for a discount. `nav_discount_premium` in
  TradingView, by contrast, is a fraction — do not mix the two conventions.

It is a **daily snapshot with no history**, apart from the 52-week averages and z-scores baked
into each row. Any backtest needs snapshots captured forward, or another source.

### TMX Money GraphQL (`POST https://app-money.tmx.com/graphql`)

Free, unauthenticated, undocumented. Headers: `Content-Type: application/json`, `locale: en`.
Introspection is disabled, but Apollo's "Did you mean …" errors act as a schema oracle.

`{getInsiderTransactions(symbol:"BCE")}` returns **raw SEDI insider filings** — verified live
2026-09-22, returning a director's 10,000-share acquisition at $30.63 dated 2026-09-18, filed
09-21. Fields: `date`, `filingdate`, `filer`, `insiderNumber`, `relationship`, `type`,
`transactionTypeCode`, `amount`, `amountowned`, `pricefrom`, `marketvalue`,
`securitydesignation`, `form: "sedi"`. Better than scraping SEDI directly.

`getNewsForSymbol(symbol, locale, page, limit)` also works (QuoteMedia/CNW sourced); all four
args are non-null. **`getCompanyFilings` is unreliable** — rich for RY, empty array for CNQ,
BCE, TECK and HBM, and it exposes no document URL. Not a SEDAR+ replacement.

Unversioned and ToS-grey; treat as opportunistic, not load-bearing.

### Canadian newswires

**Works:** `https://www.newswire.ca/rss/financial-services-latest-news/financial-services-latest-news-list.rss`
— HTTP 200, `application/xml`, ~43 KB, plain curl. Pattern is
`/rss/<slug>/<slug>-list.rss`, undocumented; harvest slugs from the anchors on
`/news-releases/` rather than guessing. Carries the **TSXV Stock Maintenance Bulletins** and
**CIRO's halt press releases**. Mixes in US content — post-filter on `(TSX:`/`(TSXV:`/`(CSE:`.

**Reachable but low-yield:** GlobeNewswire subjectcode-27 (M&A). Three consecutive plain-curl
attempts returned HTTP 200 over HTTP/2, 26,616 bytes — it is **not** TLS-blocked, contrary to
an earlier reading. But that page of 20 items carried **0 Canadian releases**, being mostly UK
Takeover Panel Form 8.3 filings.

**Dead:** Newsfile (`newsfilecorp.com`) returns **HTTP 202 with a 0-byte body** on every path
including the homepage — a bot wall that serves empty rather than erroring. It is the dominant
wire for TSXV/CSE juniors, so this is the most damaging gap.

### Split-corp / CEF NAV — split by manager

Supersedes the blanket "JavaScript-rendered" note below. **Brompton** serves
`NAV per Unit (Sep 17, 2026) $17.88` *and* the $15.00 covenant text in **static HTML** to plain
curl. **Quadravest is a Wix SPA** — all 14 `NAV` matches on its homepage are the string
`NAVIGATION`, its fund pages carry zero dollar values, and its 99-page sitemap has no NAV page.

Sponsor split of the ~18 distinct TSX split corps: Quadravest (~10) DFN, DF, FTN, FFN, FTU,
LFE, XMF.A, XTD, YCM, PGIC; Brompton (~8) DGS, LBS, SBC, LCS, ESP, GDV, PRM, ENS. **The blocked
half holds the largest names** — DFN $3.37M/day, FFN $1.43M/day, FTN $1.26M/day.

Unfinished lead: Wix page JSON is fetchable without a browser at
`https://static.wixstatic.com/sites/{pageJsonFileName}.json.z` (HTTP 200, plain JSON despite
the `.z`), and the ids are listed in the page HTML. The page sampled held prospectus
boilerplate, so whether live NAV sits there or behind
`/_api/wix-code-public-dispatcher-ng/siteview` is unresolved.

### Blocked to plain clients — do not re-probe

CIRO halts **403** (curl *and* WebFetch); SEDAR+ Radware bot wall, needs a headed browser;
CSE `/wp-json` **500**, `/api/bulletins` 404; Cboe Canada halts 404; `api.neo.inc` no DNS;
Alpha Vantage `LISTING_STATUS` returns **zero TSX rows** (US-only); FMP M&A is SEC-derived;
InsideArbitrage is US-only; TMX/CDS bulletin feeds are commercial.

**Methodology note:** WebFetch and plain `curl` have different TLS fingerprints and egress, so
"WebFetch retrieved it" is *not* evidence a script can. Verify with the client the code will
actually use.

### What is NOT available anywhere checked

- **Net asset value for Canadian closed-end funds and split corps.** Null in TradingView for
  all 60. CEFConnect is US-listed only. The sponsors publish it per fund page, JavaScript-
  rendered, roughly twice monthly. There is no consolidated Canadian source.
- **Dividend declaration / announcement dates**, in any source checked. This is why the
  special-dividend screen cannot test the announcement-day reaction; see
  [special_dividend_screen.md](special_dividend_screen.md) §2.
- **Any bulk Canadian corporate-action feed** — no merger/tender/split/delist/halt fields in
  TradingView, and no free third-party API with real TSX/TSXV M&A coverage. See
  [canadian_corporate_actions.md](canadian_corporate_actions.md).
- **Rights offerings**, in any form. No `.RT`/`.WT` tickers exist in the scanner and SEDAR+ is
  unreachable, so the Form 45-106F14 notice cannot be read before the record date.
- **A free Canadian trading-halt feed.** CIRO's is 403; the halt press releases on newswire.ca
  are the only unblocked route.
