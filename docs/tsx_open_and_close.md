# TSX / TSXV opening and closing auctions

Mechanics of the two call auctions on Toronto Stock Exchange and TSX Venture, and of
the four order types that exist only to trade in them: **MOO**, **LOO**, **MOC** and
**LOC**.

For the Hong Kong equivalent — which differs on almost every axis — see
[hkex_open_and_close.md](hkex_open_and_close.md).

Primary source throughout is TMX's **Order Types and Functionality Guide, Version 1.77,
September 14, 2026** — a bare `§` below always refers to **that document**; this
document's own sections are written as *part 3*, *part 5.2* and so on. Cross-checked against
two TMX MOC publications and the TSX website. All four are linked, with retrieval notes, in
[Source documents](#source-documents) immediately below.

## Contents

- [Source documents](#source-documents)
- [1. The headline asymmetry](#1-the-headline-asymmetry)
- [2. The opening auction](#2-the-opening-auction)
  - [2.1 Calculated Opening Price (§2.2.1)](#21-calculated-opening-price-221)
  - [2.2 Guaranteed orders and the delayed open (§2.3.2, §2.3.3)](#22-guaranteed-orders-and-the-delayed-open-232-233)
  - [2.3 Opening allocation (§2.3.1)](#23-opening-allocation-231)
- [3. MOO and LOO in detail](#3-moo-and-loo-in-detail)
  - [3.1 The two types side by side (§4.3, §4.5)](#31-the-two-types-side-by-side-43-45)
  - [3.2 A LOO is lit — size and all](#32-a-loo-is-lit--size-and-all)
  - [3.3 Therefore: price the LOO aggressively, and enter it late](#33-therefore-price-the-loo-aggressively-and-enter-it-late)
  - [3.4 Size-masking: what is unverified](#34-size-masking-what-is-unverified)
- [4. The closing auction](#4-the-closing-auction)
  - [4.1 Eligibility — the gate most TSXV names fail (§2.6.1)](#41-eligibility--the-gate-most-tsxv-names-fail-261)
  - [4.2 The timetable (§2.1.1, §2.6)](#42-the-timetable-211-26)
  - [4.3 Imbalance messages (§2.6.4)](#43-imbalance-messages-264)
  - [4.4 Price controls (§2.6.5, §2.6.8)](#44-price-controls-265-268)
- [5. LOC in detail](#5-loc-in-detail)
  - [5.1 What it is (§2.6.2)](#51-what-it-is-262)
  - [5.2 A LOC is dark — the mirror image of part 3.2](#52-a-loc-is-dark--the-mirror-image-of-part-32)
  - [5.3 Pegged LOC — the late-entry trap](#53-pegged-loc--the-late-entry-trap)
  - [5.4 LOC competes with the resting CLOB](#54-loc-competes-with-the-resting-clob)
  - [5.5 Closing call allocation (§2.6.7)](#55-closing-call-allocation-267)
  - [5.6 Therefore: enter the LOC early — the opposite of the LOO advice](#56-therefore-enter-the-loc-early--the-opposite-of-the-loo-advice)
- [6. Order-type selection](#6-order-type-selection)
- [7. Caveats and open items](#7-caveats-and-open-items)
- [8. Where this touches the rest of the repo](#8-where-this-touches-the-rest-of-the-repo)

---

## Source documents

| Document | URL | Notes |
|---|---|---|
| Order Types and Functionality Guide | [tsx.com/ebooks/…/Order Types and Functionality Guide.pdf](https://www.tsx.com/ebooks/en/order-types-guide/files/assets/common/downloads/Order%20Types%20and%20Functionality%20Guide.pdf) | v1.77, 2026-09-14. The primary source. Also browsable at [tsx.com/ebooks/en/order-types-guide/](https://www.tsx.com/ebooks/en/order-types-guide/) |
| TSX MOC — The New MOC FAQ | [tsx.com/en/resource/2662](https://www.tsx.com/en/resource/2662) | 2021-09-29, 377 KB. **Settles the part-7 timing question.** Q&A by session |
| TSX MOC Modernization — Detailed Guide | [tsx.com/en/resource/2357](https://www.tsx.com/en/resource/2357) | 802 KB. Old-vs-new change table, rationale for each MOC rule |
| TSX Market on Open (web) | [tsx.com/…/market-on-open](https://www.tsx.com/en/trading/toronto-stock-exchange/order-types-and-features/market-on-open) | Summary only; defers to the guide |

**Fetch gotcha.** The two `tsx.com/en/resource/NNNN` URLs serve `application/pdf` directly
with no redirect, and a markdown-converting fetch returns binary noise rather than text.
Download and extract locally instead:

```bash
curl -sL -o moc_faq.pdf https://www.tsx.com/en/resource/2662
uv run --with pdfplumber python -c "
import pdfplumber
with pdfplumber.open('moc_faq.pdf') as p:
    print('\n'.join(pg.extract_text() or '' for pg in p.pages))"
```

---

## 1. The headline asymmetry

**The open has no submission deadline. The close has three.** This is the single most
important fact in this document, and everything else follows from it.

| | Open | Close |
|---|---|---|
| Session | Pre-Open 7:00 am – 9:30 am | MOC 3:50 pm – 4:00 pm (+ PME to 4:10 pm) |
| Entry cut-off | **none** — entry allowed to 9:30 | MOC orders to 3:56 pm; LOC to 4:00 pm |
| Cancel cut-off | **none** — cancel allowed to 9:30 | MOC at 3:50 pm; LOC at 3:50 pm |
| Amend cut-off | **none** | LOC price, more-aggressive only, 3:50–3:56 pm; nothing after |
| Book visibility | COP displayed and continuously updated | MOC book **not disseminated publicly** |
| Imbalance feed | paired volume + odd-lot imbalance, on change | full imbalance message every 10 seconds |

There is **no 9:28 cut-off** on TSX/TSXV. That is a US convention (NYSE/Nasdaq MOO
deadlines) and does not apply here. §2.1.1 of the guide gives the Pre-Open one line —
"Orders may be entered, but will not be executed. The COP is displayed and continuously
updated" — with no carve-out, and §2.3.3 goes further: during an opening *delay*,
"orders can still be entered and/or cancelled until the opening takes place."

**The trading consequence.** A Calculated Opening Price displayed at 9:29:59 carries
zero commitment behind it — every order forming it can be pulled in the last second. A
closing imbalance published at 3:57 pm is backed by orders that *cannot* be cancelled.
Opening auction data is an indication; closing auction data is information.

## 2. The opening auction

### 2.1 Calculated Opening Price (§2.2.1)

COP is chosen by three tests, in order:

1. the price where the most shares can trade;
2. if tied, the price leaving the least imbalance;
3. if still tied, the price closest to the previous day's close.

Participating in COP formation: previously booked GTC/GTD orders, board-lot market and
limit orders entered in the pre-open, LOO orders, and the full board-lot disclosed *and*
undisclosed portions of icebergs. **Odd lots do not contribute to COP formation.**

Orders priced more aggressively than the COP are displayed *at* the COP rather than
revealing their true limit — as are market orders. So the pre-open book understates how
aggressive the resting interest actually is.

### 2.2 Guaranteed orders and the delayed open (§2.3.2, §2.3.3)

Displayed market orders and displayed limit orders priced better than the COP are
**guaranteed a complete fill** at the COP. The guarantee has teeth:

> "A guarantee means that the security will not open unless the guaranteed portions of
> these orders are completely filled. In the event that the guaranteed portions of orders
> are not filled the security will move into a Delayed Open state."

Non-displayed portions contribute to COP formation but are **not** guaranteed.

Three delay causes: a systematic price-movement delay (for an ETF, measured against the
midpoint of the protected NBBO just before the prior close), a manual delay by TMX staff,
and an automatic delay from an unfilled guaranteed-order imbalance. Most are systematic
and "typically cleared within a few minutes."

**Practical reading:** a market order at the open on a thin TSXV name can itself delay
the opening, because the stock cannot open until that order is filled in full.

### 2.3 Opening allocation (§2.3.1)

Six steps, each starting from the imbalance side:

1. offsetting guaranteed-fill orders, **same PO** (broker preferencing), time priority;
2. offsetting guaranteed-fill orders;
3. offsetting disclosed limit orders at the COP, **same PO**, time priority;
4. offsetting disclosed limit orders at the COP, price/time priority;
5. undisclosed volume of offsetting guaranteed-fill orders, time priority;
6. undisclosed volume of offsetting limit orders at the COP, time priority.

Broker preferencing does not apply if either side is marked Anonymous or Jitney.
**There is no Active/Passive distinction in the opening allocation.**

If a mixed lot's round-lot portion fills completely, the odd-lot remainder auto-executes
at the opposite side of the protected NBBO immediately after the auction — suspended
while the NBBO is locked or crossed. If no trades occur at the open, the previous day's
close sets the open price.

## 3. MOO and LOO in detail

### 3.1 The two types side by side (§4.3, §4.5)

| | MOO (§4.3) | LOO (§4.5) |
|---|---|---|
| Price | market | limit |
| Scope | opening auction only | opening auction only |
| Unfilled portion | cancelled before continuous trading | cancelled before continuous trading |
| Lot sizes | board, odd, mixed | board, odd, mixed |
| Allocation standing | guaranteed fill (market-priced) | **same as a regular limit order** |

**LOO buys you exactly one thing: the unfilled portion does not rest.** The guide is
explicit that a LOO "will have the same standing in the opening allocation priority as a
regular limit order participating in the opening auction." There is no queue advantage,
no price-formation advantage, no fee difference stated. It is a risk-control type — use
it when you want the auction print or nothing, and do not want to discover at 9:31 that
you are long a resting bid in a stock that gapped away.

Contrast the default: a plain limit order entered in the pre-open **carries into the
CLOB** unfilled and trades all day.

**MOO participates in halt reopenings.** This is the detail with the most value for
event-driven work:

> "MOO orders are also accepted during a trading halt, making them eligible to participate
> in the subsequent reopening auction."

Reopening prints are tagged in the feed — `OpeningAuction` = `'O'` for the regular or
delayed open, `'R'` for a post-halt reopening. An **Opening Auction Notification Message**
carrying symbol, COP and paired volume is disseminated on every change in paired volume
or odd-lot imbalance, during pre-open hours *and* during any post-halt reopening. Odd-lot
imbalance notifications are only sent for symbols that have both a COP and a Registered
Trader / odd-lot dealer.

On TSX, Must Be Filled (MBF) orders for option expiry fill as part of the opening and are
treated as ordinary market-priced orders; the MBF marker is not publicized.

### 3.2 A LOO is lit — size and all

**The opening auction book is public; the closing auction book is not.** This is the
reverse of what the freeze rules would suggest, and it is the single most important thing
to know before posting a LOO on a thin name.

| | Open | Close |
|---|---|---|
| §2.3 | "a **visible** single price opening call market" | — |
| §2.6.2 | — | the MOC book "is independent and runs in parallel with the CLOB. Orders in the MOC book are **not disseminated publically**" |

A LOO is not a special hidden type. It rests in the ordinary pre-open book and is
disseminated on the Level 2 feed (full depth of book) for as long as you leave it there.

| Attribute | Visible to other participants? |
|---|---|
| **Size** | **Yes, in full** — no masking mechanism other than iceberg |
| **Limit price** | **Partially masked** (below) |
| **Your broker ID** | Yes, unless marked anonymous |

The price masking is real but does not protect you where it matters. §2.2.1: orders
"priced more aggressively than the current COP are displayed **at the COP price** instead
of revealing their true limit price", and market orders likewise. So the book cannot see
*how* aggressive you are — but your **full size is displayed sitting at the COP**, which
is the part that moves a thin name.

On attribution, §4.10: an attributed order has "the Participating Organization's unique
numeric ID … publicly displayed on all associated market data feeds", while an anonymous
order carries the non-specific "001" for the life of the order, "including after
execution". Anonymity hides *who*, never *how much*.

### 3.3 Therefore: price the LOO aggressively, and enter it late

Combine the visibility above with part 1 — the pre-open has no commitment from anyone. A LOO posted at
7:00 am on a name that trades 80k shares a day is visible with full size for two and a
half hours, during which the book can reprice around it and still pull at 9:29:59.

The usual reason to post early is time priority. For an aggressively priced LOO,
**time priority is worth nothing**:

- §2.3.2 — displayed limit orders priced **better than the COP are guaranteed to trade
  fully** in the opening, and the stock will not open until they do.
- §2.3.1 — guaranteed-fill orders are allocated at steps 1–2, *ahead of* the at-COP limit
  orders in steps 3–4 where price/**time** priority actually applies.
- Allocation is at the COP, not at your limit, so pricing through the COP costs nothing
  when the auction clears better than your price.

**So price the LOO at the worst price you would accept and enter it late in the pre-open.**
You keep the guaranteed fill and the COP price improvement, and cut the leakage window
from hours to minutes. Posting early buys time priority you do not need and advertises
size to a book that can see every share.

**The cost of aggression,** from the same §2.3.2 guarantee: if the guaranteed portion
cannot be filled, the symbol goes into a **Delayed Open**. On an illiquid name your own
order can be the thing that delays it.

### 3.4 Size-masking: what is unverified

- **Whether a LOO can carry an iceberg attribute.** Iceberg is the only size-masking tool
  in the pre-open, and §2.2.1 makes it attractive — reserve volume contributes to COP
  formation, but "the remaining imbalance will not include the reserve volume of any
  icebergs", so it shapes the price without advertising the size. But §4.5 describes a LOO
  as supporting "board lot, odd lot and mixed lot" and says nothing about iceberg.
  **Unstated, therefore unverified.**
- **Whether Questrade exposes iceberg or anonymous marking at all.** Given it offers only
  LOO and LOC of the auction-capable types (part 7), assume not until checked.
- **Whether dark (DRK) orders participate in the opening.** DRK appears explicitly in the
  closing allocation (§2.6.7, steps 8–9) and **nowhere** in the opening allocation's six
  steps (§2.3.1), which suggests dark is continuous-and-close only. That is an inference
  from an omission, not a stated rule.

## 4. The closing auction

### 4.1 Eligibility — the gate most TSXV names fail (§2.6.1)

- **TSX:** all listed equities **except** ETFs, rights, warrants, notes, debentures,
  sustainable bonds and exchangeables.
- **TSXV:** only constituents of recognized indices, plus symbols added on participant
  demand.
- **TSX Alpha:** no MOC session at all.

So for a typical TSXV microcap — the `/div-screen` universe — **there is no closing
auction.** The close is the last board-lot sale from the continuous book. Do not reason
about a closing imbalance for a name that has no MOC facility.

### 4.2 The timetable (§2.1.1, §2.6)

| Time | State | What is allowed |
|---|---|---|
| 7:00 am – 3:50 pm | **Pre-Imbalance** (MOC book open) | enter MOC and LOC freely; cancel or CFO both freely, no restrictions |
| 3:50 pm | **Imbalance published** | — |
| 3:50 – ~3:56 pm | Imbalance Period | new MOC accepted, **no cancels or amends**. New LOC accepted either side, any volume, **no cancels**, price amends **to a more aggressive price only** |
| ~3:56 – 4:00 pm | Freeze Period | new LOC accepted either side, any volume, **no cancels or amends** — entered as Pegged LOC. No new MOC |
| 4:00 pm | CCP validated against PME range | trades publish unless a PME is triggered |
| 4:00 – 4:10 pm | Price Movement Extension | contra-side limit orders into the MOC book, not displayed. Pre-4pm MOC market/limit cannot be cancelled or modified; post-imbalance LOC can |
| 4:10 – 4:15 pm | Post Market Cancel | cancel only |

The Freeze "begins simultaneously across all symbols at a random point between 3:56 pm
and 3:57 pm" — randomised specifically so it cannot be gamed to the millisecond.

### 4.3 Imbalance messages (§2.6.4)

From 3:50 pm, every **10 seconds**: symbol, reference price, imbalance side, imbalance
volume, paired volume, market-order imbalance volume, market-order imbalance side, near
indicative closing price, far indicative closing price, price variation.

The reference price is the TSX/TSXV **BBO midpoint** for the 3:50–4:00 pm messages, and
the **last sale price** for the 4:00 pm calculation. The imbalance is the difference
between aggregate eligible buy and sell MOC/LOC volume, counting only orders priced at or
more aggressive than the reference price at calculation time.

A PME imbalance message is published once at 4:00 pm, carrying only symbol, reference
price, imbalance side and imbalance volume.

### 4.4 Price controls (§2.6.5, §2.6.8)

The **PME range** is the greater of five trading increments or the PME percentage, applied
from *both* the VWAP of the last 20 minutes of regular trading and the last board-lot sale.
Breach it and the symbol goes into a 4:00–4:10 pm extension. **CPA** then accepts or
rejects the recalculated CCP at 4:10 pm; on a CPA violation the symbol closes at the price
matching the most volume with the least imbalance *within* the CPA range.

| Market / product | PME % | CPA |
|---|---|---|
| TSX | 3% or five trading increments | 10% |
| TSX Venture | 5% or five trading increments | 15% |
| **Preferreds** | **1%** | **5%** |

The preferred-share row is much tighter than the common-share rows. Relevant to the
split-corp preferreds in `trade_ideas.md` Idea 2 — a closing print that would be routine
in the common will trigger an extension in the pref.

## 5. LOC in detail

### 5.1 What it is (§2.6.2)

A limit order that **only trades at the calculated closing price**. Board, mixed or odd
lot. "Accepted up to the close on either side of the order book without restrictions on
their limit price."

It lives in the **MOC book**, which "is independent and runs in parallel with the CLOB"
and is **not disseminated publicly**. This is the structural difference from LOO: a LOO
sits in the ordinary pre-open book contributing to a published COP, while an LOC sits in a
hidden parallel book and only its *aggregate* effect reaches the tape, through the
imbalance message.

### 5.2 A LOC is dark — the mirror image of part 3.2

Where a LOO rests in a public book, **an LOC is never individually visible to anyone**.
§2.6.2: the MOC book "is independent and runs in parallel with the CLOB. Orders in the MOC
book are **not disseminated publically**." There is no quote, no depth entry, no broker
number — anonymous marking is moot because nothing individual is published in the first
place.

**Before 3:50 pm, nothing at all is published about the MOC book.** An LOC entered at
10:00 am leaks precisely nothing for the next five hours and fifty minutes.

**From 3:50 pm it leaks only in aggregate**, through the imbalance message every 10
seconds. What that message lets an observer derive is more than it first appears:

| Field | What it gives away |
|---|---|
| Paired Volume | "The number of MOC and LOC shares that are able be matched at the Reference Price" |
| Imbalance Volume / Side | net of **all** eligible on-close interest, MOC *and* LOC |
| Market Order Imbalance Volume / Side | the imbalance "when considering **MOC orders only**" |
| Far Indicative Closing Price | the clearing price on "**closing interest only** (MOC, LOC)", CLOB excluded |
| Near Indicative Closing Price | the same including visible CLOB — "the price at which the closing print would occur at the time of publication" |

**The MOC-only field is the leak.** Publishing both the total imbalance and the
MOC-only imbalance means the difference between them is the aggregate LOC contribution.
Combined with the Far Indicative Closing Price — which is computed from on-close interest
alone — a watcher gets a clean read on the shape of the LOC book from 3:50 pm onward,
without ever seeing a single order.

Two limits on that leak, both in your favour:

- **A passively priced LOC does not count.** §2.6.3 — only MOC and LOC orders "priced
  equal to or more aggressive than the reference price at the time of the calculation" are
  considered in the imbalance. An LOC priced away from the reference contributes nothing to
  the published figures until the reference moves onto it.
- **Hidden volume is deliberately excluded.** TMX designed the Near Indicative Closing
  Price to leave out dark and iceberg volume, in its own words, "in order to not leak
  information on our hidden order volumes, which are not currently published anywhere
  pre-trade" (FAQ its §2.4), and the field definition repeats that undisplayed volume is
  excluded "to prevent information leakage."

### 5.3 Pegged LOC — the late-entry trap

An LOC entered during the Freeze Period (~3:56–4:00 pm) becomes a **Pegged LOC**: if its
price is more aggressive than the MOC reference price (buy above, sell below), it is
**repriced to the reference price**. Less aggressive than the reference price, and nothing
changes.

This closes the obvious hole. Having watched six minutes of imbalance messages, you cannot
enter a wildly aggressive LOC at 3:58 and be certain of the fill — you get repriced to the
midpoint-derived reference and take your chances in the allocation.

And there is a second penalty. At the close, if the reference price turns out to be *less*
aggressive than the closing price and the closing price is still inside your limit, the
Pegged LOC is repriced to the closing price and becomes a **"Passive Pegged LOC"** —
which the guide's footnote states is **"last in priority for allocation."** That is steps
10 and 11 of eleven.

**So late LOC liquidity fills last.** The commitment windows are not just about
cancellation; entering late costs you queue position too.

### 5.4 LOC competes with the resting CLOB

Regular limit orders and non-pegged dark orders still open in the CLOB at 4:00 pm are
drawn into the MOC facility to satisfy the imbalance, and the guide is explicit: "LOC
orders and CLOB orders compete equally to satisfy the MOC imbalance." Iceberg reserve
volume is allocated after visible CLOB or LOC at the same price, but ahead of dark.

An LOC is therefore not a privileged way to supply closing liquidity. Its only advantage
over leaving a limit resting in the CLOB is that it is invisible and cannot trade
intraday.

### 5.5 Closing call allocation (§2.6.7)

Eleven steps. Compressed, and with same-PO broker-preference steps folded into their pair:

1–2. MOC market vs offsetting MOC market, time priority.
3–4. MOC market vs offsetting limits (LOC, Pegged LOC, dark, disclosed CLOB), price/time.
5–6. LOC / Pegged LOC / disclosed CLOB vs offsetting limits, price/time.
7. Undisclosed CLOB volume vs offsetting limits, price/time.
8–9. Dark limit orders vs offsetting limits, price/time.
10–11. **Passive Pegged LOC** vs offsetting limits, price/time.

**MOC market orders are paid first and in full.** An LOC never jumps an MOC.

### 5.6 Therefore: enter the LOC early — the opposite of the LOO advice

The two auctions push in opposite directions, and the reason is visibility.

| | Open (LOO) | Close (LOC) |
|---|---|---|
| Is the order individually visible? | **yes**, full size, from entry | **no**, ever |
| Cost of entering early | leaks size for hours | **none** — the book is dark until 3:50 pm either way |
| Cost of entering late | none mechanically | repriced (Pegged) **and** demoted to steps 10–11 (Passive Pegged) |
| Cancel/CFO rights | free until 9:30 | free **only until 3:50 pm** |
| **Conclusion** | **enter late** | **enter early** |

At the open, being early buys you time priority that an aggressive limit does not need
(part 3.3) and costs you continuous exposure — so wait. At the close, being early costs
nothing in information, preserves unrestricted cancel and CFO rights that vanish at
3:50 pm, and keeps you out of the Pegged/Passive Pegged penalty box entirely — so do not
wait.

**The rule of thumb: LOO late, LOC before 3:50 pm.**

## 6. Order-type selection

| You want | Open | Close | At Questrade |
|---|---|---|---|
| Fill at the auction price, size certain, price not | MOO | MOC | **not available** |
| Fill only inside a price, auction only, no residue | **LOO** | **LOC** | **both available** |
| Fill at the auction and keep working after | plain limit (rests into CLOB) | plain limit (drawn in at 4:00 pm, keeps working next day if GTC) | available |

**Questrade exposes LOO and LOC but not MOO or MOC** (account holder, confirmed
2026-10-01). So the price-certain row is the only one reachable, and every auction order
placed from this stack carries a limit. Three consequences follow:

- **No guaranteed fill at the open.** The §2.3.2 guarantee attaches to displayed *market*
  orders and to limits priced better than the COP. Without MOO, the only route to
  guaranteed-fill standing is a deliberately aggressive LOO limit — which also means a LOO
  priced through the COP can put the stock into a Delayed Open.
- **No top-of-allocation standing at the close.** Steps 1–4 of the closing call are MOC
  market orders. An LOC starts at step 5, behind every MOC in the book.
- **A late LOC is the worst of both.** No MOC alternative exists to enter before the 3:50 pm
  lock-in, so an LOC entered after the imbalance is published is both repriced (Pegged) and
  demoted (Passive Pegged, steps 10–11). Enter LOC **before 3:50 pm** or accept last place.

Duration interaction (§4.6): Day orders expire at 5 pm and participate in all sessions.
GTC expires at 5 pm 90 calendar days after entry and participates in **all** sessions
including MOO and MOC — the guide warns to "verify all open orders each morning to
identify any orders that may have expired the night before." GTD takes no time-of-day
component.

## 7. Caveats and open items

- **A dating error in the Order Types Guide — resolved.** §2.6.2 of the
  [Order Types and Functionality Guide](https://www.tsx.com/ebooks/en/order-types-guide/files/assets/common/downloads/Order%20Types%20and%20Functionality%20Guide.pdf)
  labels the free LOC cancel/modify window "Post Open (9:00 am – 3:50 pm)".
  **The correct start is 7:00 am.** The
  [TSX MOC — The New MOC FAQ](https://www.tsx.com/en/resource/2662) (2021-09-29, its §1) names
  the period *Pre-Imbalance (7:00am – 3:50pm)* and states that "the market states in the
  pre-Imbalance Period are: **Pre-Open and Post-Open**" — so "Post Open" is only the second
  of the window's two market states, and 9:00 am matches neither of them (the Pre-Open
  starts at 7:00, continuous trading at 9:30). The FAQ is explicit on the permission at
  its §1.2: "MOC and LOC orders can be cancelled, or CFO'd, during the pre-Imbalance period
  **with no restrictions**." The Order Types Guide corroborates the 7:00 am figure against
  itself two sentences earlier, where MOC orders are "entered into the MOC book during Post
  Open and Imbalance period (**7:00 am** - 3:56 pm)". The
  [MOC Modernization Detailed Guide](https://www.tsx.com/en/resource/2357) (§2.4, §2.5)
  carries the same model without restating the start time. Treat 7:00 am – 3:50 pm as the
  free window; the 9:00 am figure is an error in the guide.
- **Broker access — Questrade offers LOO and LOC, not MOO or MOC.** Confirmed by the
  account holder on 2026-10-01. Not independently verified against Questrade
  documentation, which sits behind Cloudflare and returned 404 to a plain client; re-check
  if it starts to matter, since a broker's order-type menu can change without notice. See
  part 6 for what the missing market-priced types cost.
- **Fees are not covered here.** The guide defers opening fees to the TSX Markets Fee
  Schedule, which was not pulled.
- **No measurement.** Everything above is documented mechanics. Nothing here is measured
  against realized fills or auction prints.

## 8. Where this touches the rest of the repo

- **`/pre-open-checks` runs ~07:00 ET**, which is the moment the Pre-Open session opens.
  Anything that sweep flags can be acted on in the auction for the following two and a half
  hours, with no deadline and full cancellation rights — but also with no commitment from
  anyone else, so the COP it would see at 07:00 is nearly meaningless on a thin name.
- **`/div-screen` hits are mostly TSXV microcaps**, which are mostly **MOC-ineligible**
  (part 4.1). Closing-auction reasoning does not transfer to them. The opening auction does.
- **Illiquid `/div-screen` names are exactly where part 3.2 bites.** On a book doing tens
  of thousands of shares a day, a LOO posted at 07:00 advertises full size for two and a
  half hours to participants who are under no obligation to leave their own orders in
  place. Price it at the worst acceptable price and enter it late (part 3.3).
- **Due bills** (`special_dividend_screen.md` §5) interact with the open, not the close:
  entitlement turns on the ex-date, and the opening auction is where a corrected ex-date
  gets repriced.
- **Split-corp preferreds** (`trade_ideas.md` Idea 2) sit in the 1% / 5% PME/CPA bucket —
  materially tighter price controls than the common shares they are compared against.
