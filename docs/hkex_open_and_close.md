# HKEX opening and closing auctions

Mechanics of the Pre-opening Session (POS) and Closing Auction Session (CAS) on the Stock
Exchange of Hong Kong, and the two order types that trade in them — the **at-auction
order** and the **at-auction limit order**.

Written as the Hong Kong counterpart to [tsx_open_and_close.md](tsx_open_and_close.md),
and it is largely a study in contrasts: HKEX has **hard deadlines at both ends**, **price
limits on entry**, **randomised matching at both ends**, and **a lit book at both ends**.
Every one of those differs from Toronto.

A bare `§` below refers to the SEHK *Rules of the Exchange*, Chapter 5; this document's
own sections are written as *part 2*, *part 3.4* and so on. All times are Hong Kong time
(HKT, UTC+8, no daylight saving) unless marked ET.

## Contents

- [Source documents](#source-documents)
- [1. The headline contrast with Toronto](#1-the-headline-contrast-with-toronto)
- [2. The Pre-opening Session](#2-the-pre-opening-session)
  - [2.1 The four periods](#21-the-four-periods)
  - [2.2 Two-stage price limits](#22-two-stage-price-limits)
  - [2.3 Order types, priority and what survives](#23-order-types-priority-and-what-survives)
- [3. The Closing Auction Session](#3-the-closing-auction-session)
  - [3.1 The four periods](#31-the-four-periods)
  - [3.2 The Reference Price](#32-the-reference-price)
  - [3.3 Two-stage price limits](#33-two-stage-price-limits)
  - [3.4 Your resting order is swept into the auction](#34-your-resting-order-is-swept-into-the-auction)
  - [3.5 Final IEP and the closing price](#35-final-iep-and-the-closing-price)
- [4. Both auctions are lit](#4-both-auctions-are-lit)
- [5. What this changes for the Hong Kong div-screen branch](#5-what-this-changes-for-the-hong-kong-div-screen-branch)
- [6. Caveats and open items](#6-caveats-and-open-items)

---

## Source documents

| Document | URL | Notes |
|---|---|---|
| SEHK Rules of the Exchange, Ch. 5 (Trading) | [hkex.com.hk/…/chap-5_eng.pdf](https://www.hkex.com.hk/eng/rulesreg/traderules/sehk/documents/chap-5_eng.pdf) | The rulebook. §501 trading hours, §512 matching priority |
| Trading Mechanism of the CAS | [hkex.com.hk/…/Trading-Mechanism-of-CAS-in-the-Securities-Market.pdf](https://www.hkex.com.hk/-/media/HKEX-Market/Services/Trading/Securities/Overview/Trading-Mechanism/Trading-Mechanism-of-CAS-in-the-Securities-Market.pdf) | **The most complete single source.** Reference price, both price-limit stages, IEP rules, data dissemination |
| POS Enhancements briefing (June 2020) | [hkex.com.hk/…/POS-Enhancement-Briefing-Session_en.pdf](https://www.hkex.com.hk/-/media/HKEX-Market/Services/Trading/Securities/Overview/Trading-Mechanism/POS-Enhancements-Initiative/POS-Enhancement-Briefing-Session_en.pdf?la=en) | The **current** POS model. Supersedes any pre-2020 description |
| HKEX FAQ — Pre-opening Session | [hkex.com.hk/…/Pre_opening-Session](https://www.hkex.com.hk/Global/Exchange/FAQ/Securities-Market/Trading/Pre_opening-Session?sc_lang=en) | HTML, readable directly |
| HKEX FAQ — Closing Auction Session | [hkex.com.hk/…/CAS](https://www.hkex.com.hk/Global/Exchange/FAQ/Securities-Market/Trading/CAS?sc_lang=en) | HTML, readable directly |

**Fetch notes.** The three PDFs need local extraction (same pattern as the TMX documents):

```bash
curl -sL -A "Mozilla/5.0" -o cas_mech.pdf \
  https://www.hkex.com.hk/-/media/HKEX-Market/Services/Trading/Securities/Overview/Trading-Mechanism/Trading-Mechanism-of-CAS-in-the-Securities-Market.pdf
uv run --with pdfplumber python -c "
import pdfplumber
with pdfplumber.open('cas_mech.pdf') as p:
    print('\n'.join(pg.extract_text() or '' for pg in p.pages))"
```

**Version trap.** The POS was restructured in 2020. Any source describing a "Pre-order
Matching Period" or an order-matching period running 9:20–9:28 is **stale** — the current
model is Order Input / No-cancellation / Random Matching / Blocking. Prefer the 2020
briefing deck over older write-ups, including third-party ones.

---

## 1. The headline contrast with Toronto

| | TSX / TSXV | HKEX |
|---|---|---|
| **Open — cancel deadline** | **none**, free to 9:30 | **9:15**, then locked |
| **Open — entry deadline** | **none**, free to 9:30 | **~9:20**, random matching start |
| **Open — price limit on entry** | none (a bad price delays the open instead) | **±15%** of previous close |
| **Open — randomisation** | none | matching starts randomly **9:20–9:22** |
| **Close — order book visible?** | **no** — MOC book "not disseminated publically" | **yes** — order queues disseminated |
| **Close — eligibility** | all TSX equities; **most TSXV names excluded** | **all** equities and funds |
| **Close — price limit on entry** | none (PME/CPA applied after the fact) | **±5%** of Reference Price |
| **Close — randomisation** | freeze *starts* randomly 15:56–15:57 | market *closes* randomly 16:08–16:10 |
| **Resting day orders at the close** | drawn into the MOC facility at 16:00 | **auto-converted** to at-auction limit orders |

**The two structural differences that matter most.**

1. **Hong Kong commits you earlier at the open and later at the close.** Toronto's open has
   no commitment at all; Hong Kong locks cancellation at 9:15, a full 15 minutes before
   trading. Conversely Toronto freezes the close from 15:50/15:56, while Hong Kong accepts
   new orders right into the random closing window.
2. **Hong Kong's closing book is lit.** The single sharpest conclusion in the Toronto
   document — that an LOC is invisible and therefore safe to work early — **does not
   transfer**. See part 4.

## 2. The Pre-opening Session

Trading hours for context (§501): Morning Session 9:30–12:00, Afternoon Session
13:00–16:00. The POS and CAS sit outside those and are authorised separately by §501(2).

### 2.1 The four periods

| Time | Period | Entry | Amend / cancel |
|---|---|---|---|
| 9:00 – 9:15 | **Order Input** (15 min) | yes | **yes** |
| 9:15 – 9:20 | **No-cancellation** (5 min) | yes | **no** |
| 9:20 – up to 9:22 | **Random Matching** (0–2 min) | no | no |
| after matching – 9:30 | **Blocking** (8–10 min) | no | no |

Matching "will randomly start between 9:20 – 9:22 at the final IEP". The randomisation is
the same anti-gaming device Toronto uses on the MOC freeze start, applied here to the
moment of execution rather than the moment of lock-in.

**So the real deadline is 9:15, not 9:30.** After 9:15 you may still add size, but you can
never take it back.

### 2.2 Two-stage price limits

- **Stage 1, Order Input Period:** ±15% from the previous closing price, both sides.
  Relaxed where there is no previous close — IPOs, and stocks resuming from suspension.
  **On an ex-entitlement day the band is not relaxed but re-centred**: HKEX restates the
  previous closing price as (previous close − distribution), and the ±15% is measured from
  that adjusted figure. So a large distribution does not push fair value outside the band —
  the band moves with it. Measured, not inferred: see the Due-bill note below.
- **Stage 2, No-cancellation and Random Matching:** bounded by "the higher of the highest
  bid price and the lowest ask price recorded at the end of Order Input Period" (upper) and
  the lower of the same two (lower). If no buy and/or sell orders were recorded at 9:15,
  Stage 2 falls back to Stage 1.

A useful asymmetry in Stage 2: orders *less* aggressive than the band — a buy below the
lower limit, a sell above the upper — "will still be accepted provided that these orders
are within ±15% from the previous closing price." The tightening binds aggression only.

### 2.3 Order types, priority and what survives

Two types only, in both auctions:

- **At-auction order** — "a market order without a specified price".
- **At-auction limit order** — "a limit order with a specified price".

Priority is set by §512 and is explicit:

> "at-auction orders shall carry a higher matching priority than at-auction limit orders;
> the priority of matching at-auction orders shall be determined by order entry time; the
> priority of matching of at-auction limit orders shall be determined by the specified
> price; and the priority of matching at-auction limit orders with the same specified price
> shall be determined by order entry time."

So: **type → price → time**, with market-priced interest paid first — the same shape as
Toronto's closing call, where MOC market orders clear ahead of LOC.

**What survives the auction is the reverse of Toronto.** An unfilled **at-auction order is
cancelled** automatically after matching, while an unfilled **at-auction limit order is
converted to a normal limit order and carried forward** into the Continuous Trading
Session. In Toronto both MOO and LOO are cancelled before continuous trading; in Hong Kong
the limit version persists. **If you want auction-only exposure in Hong Kong, there is no
order type that gives it to you** — you must cancel manually after the open.

Eligible securities: all equities (including depositary receipts, investment companies,
preference shares, stapled securities), funds (ETFs and REITs) and leveraged and inverse
products. Excluded: structured products, debt securities, equity warrants and rights.

## 3. The Closing Auction Session

### 3.1 The four periods

| Time | Period | Entry | Amend / cancel |
|---|---|---|---|
| 16:00 – 16:01 | **Reference Price Fixing** | **no** — all messaging rejected | no |
| 16:01 – 16:06 | **Order Input** | yes | **yes** |
| 16:06 – 16:08 | **No-cancellation** | yes, within Stage 2 band | **no** |
| 16:08 – 16:10 | **Random Closing** | yes, within Stage 2 band | **no** |

On half-day trading the same structure runs four hours earlier, 12:00–12:10.

During the Reference Price Fixing Period "all order messaging from Exchange Participants,
including new input, amendment and cancellation **will be rejected**". That minute is a
hard stop — worth knowing, because it is the minute immediately after the continuous close.

### 3.2 The Reference Price

> "The Reference Price is determined by taking the median of 5 nominal prices in the last
> minute of the CTS and the System will take 5 snapshots on the nominal prices at 15-second
> interval starting from 15:59:00."

A **median of five snapshots**, not a VWAP and not the last trade. It is therefore
expensive to push: moving it requires holding a price across multiple snapshots, not
printing one trade at 15:59:59. Compare Toronto, whose MOC reference is the simple BBO
midpoint and whose PME range keys off a 20-minute VWAP.

A Reference Price is computed and disseminated for **every** security, CAS-eligible or not;
for a non-CAS security it simply *is* the closing price.

### 3.3 Two-stage price limits

- **Stage 1, Order Input Period:** ±5% from the Reference Price. An at-auction limit order
  input outside the band "will be rejected by the System."
- **Stage 2, from 16:06:** tightened to "the highest bid and the lowest ask of the order
  book at the end of the Order Input Period as recorded at 16:06", fixed for the rest of the
  session. Falls back to ±5% if only one side exists, or if the best quote already sits
  outside ±5%.

The quotation (spread-table) rules do not apply during CAS, but the **9-time rule** for
at-auction limit orders does.

### 3.4 Your resting order is swept into the auction

This is the trap with no Toronto equivalent, and it is worth stating plainly:

> "Orders outstanding at the end of the preceding CTS will be automatically carried forward
> to CAS and **treated as at-auction limit orders** except that the System will cancel those
> aggressive orders with prices outside the permissible price limit."

Three outcomes for a limit order you left resting at 16:00:

| Your order | What happens |
|---|---|
| Within ±5% of the Reference Price | carried into CAS as an **at-auction limit order** — it can execute at the closing price |
| **Aggressive** beyond the band (buy above upper, sell below lower) | **cancelled outright**, with a cancellation message |
| **Passive** beyond the band (buy below lower, sell above upper) | "remains on the order book but **will not be executed** at the end of CAS" |

So a day order left in the book is not inert at 16:00 — it becomes auction interest. In
Toronto a resting CLOB order is also drawn into the closing call, but it keeps its own
identity and competes on equal terms; in Hong Kong it is *reclassified*, and if it is
aggressive it is *deleted*.

### 3.5 Final IEP and the closing price

The IEP is "the price within the highest bid and the lowest ask and at which the aggregate
volume of matchable orders is maximized", continuously recalculated. Ties break in order:

1. the at-auction limit order price maximising matchable quantity;
2. lowest normal order imbalance;
3. the highest price on a buy surplus, the lowest on a sell surplus;
4. closest to the Reference Price;
5. if equidistant, the higher of the two.

**If no IEP can be determined, the Reference Price becomes the final IEP** and therefore the
closing price. There is no Toronto-style price-movement extension; the fallback is
mechanical.

## 4. Both auctions are lit

The CAS mechanism document settles this in one sentence, and it is the most important
single line for anyone carrying the Toronto conclusions over:

> "CAS offers better auction transparency by providing market participants with additional
> market information **in addition to the IEP, the IEV and the order queues currently
> available during the Pre-opening Session**."

**Order queues are disseminated in the POS, and in the CAS.** Hong Kong has no dark
auction book. What OMD-C publishes:

| | POS | CAS |
|---|---|---|
| Order queues (the book) | yes | yes |
| IEP and IEV | yes | yes |
| Order imbalance (direction and quantity) | yes | yes |
| Reference Price | — | yes, at 16:00 and 16:06 |
| Stage 1 / Stage 2 price limits | yes | yes, Stage 2 at 16:06 |
| CAS security indicator | — | yes, pre-trading-day |

**Consequence for the Toronto playbook.** The rule derived there was *LOO late, LOC before
15:50* — late at the open because the pre-open book is lit, early at the close because the
MOC book is dark. In Hong Kong **both books are lit**, so the "early is free" half of that
argument disappears:

- **At the open**, the Toronto logic carries over and is reinforced: entering before 9:15
  exposes your size *and* you lose cancellation rights at 9:15 anyway. There is no priority
  argument for being early, since at-auction (market) orders rank on entry time but
  at-auction limit orders rank on **price** first.
- **At the close**, you cannot hide. Entering in the Order Input Period shows your size for
  up to nine minutes; waiting until after 16:06 keeps you quiet for longer but costs you all
  cancellation rights and confines you to the Stage 2 band. That is a genuine trade-off
  rather than a free lunch, and it has no Toronto analogue.

## 5. What this changes for the Hong Kong div-screen branch

- **Timing relative to the user.** HKT is UTC+8 with no daylight saving, so the whole Hong
  Kong day runs overnight in Eastern time: the POS opens at **21:00 ET** the previous evening
  (20:00 during EST) and the CAS ends at **04:10 ET** (03:10 during EST). This is the
  arithmetic behind the `/pre-open-checks` note that at 07:00 ET Hong Kong has already
  closed — by roughly three hours.
- **An illiquid Hong Kong name still has a closing auction.** CAS covers all equities and
  funds. This is the opposite of TSXV, where most names are MOC-ineligible and the close is
  just the last board-lot sale. Closing-auction reasoning *does* transfer to Hong Kong
  microcaps; it does not transfer to Canadian ones.
- **The ±15% / ±5% bands are hard rejects — but an ex-date gap is not what trips them.**
  A news-driven gap larger than the band cannot be chased in the auction at all, and part
  3.4 then matters: an aggressive resting order is cancelled rather than filled. **A
  large-distribution ex-date is the exception**, because §2.2's restatement moves the
  reference price by the distribution before the band is applied. Measured: a Hong Kong
  stock opened **77% below its unadjusted previous close** with no deferral and no halt,
  which is impossible under a band struck off the raw prior close. The restatement
  `hkex_adj = close(previous session) − prv_clo(ex session)` was read off the HKEX Daily
  Quotations sheet and reproduced **to the cent** on two Brilliance China (1114) events —
  HK$0.50 ex 2026-09-04 and HK$4.30 ex 2024-07-03. Note also that **Hong Kong has no
  due-bill mechanism at any size**; the deferred-ex-date shape in
  [special_dividend_screen.md](special_dividend_screen.md) §5 is Canadian and US only, so
  "due-bill name" is the wrong label for an HKEX row.
- **Dual counters are separate order books.** The FX contamination recorded in
  [special_dividend_screen.md](special_dividend_screen.md) §7 is a screening artifact; at
  the execution layer each counter auctions independently, so an IEP on the HKD counter
  says nothing about the RMB one.

## 6. Caveats and open items

- **Broker access is unverified.** Whether Questrade — or any broker reachable from this
  stack — can route an at-auction or at-auction limit order to HKEX at all is unknown.
  `special_dividend_screen.md` §7 already records that **Questrade resolves no HK ticker in
  any spelling**, which is why the Hong Kong branch links to TradingView instead. Treat
  everything here as mechanism, not as an executable plan, until a broker is identified.
- **The Volatility Control Mechanism is not covered.** VCM sits alongside CAS in HKEX's own
  documentation and can halt a stock in the continuous session; it was not researched here.
- **Short-selling tick rules are not covered**, beyond noting the POS enhancement allows
  short selling on designated securities with a tick rule referencing the previous close.
- **Almost no measurement.** As with the Toronto document, everything here is documented
  mechanism rather than realised auction prints — with one exception. The ex-date
  restatement in §2.2 and part 5 *is* measured, against HKEX's own Daily Quotations sheets
  and two Brilliance China events; `blog/exdiv_capture-202610.qmd` carries the working.
  Those two bullets previously asserted the opposite and were corrected.
