# Canadian corporate actions

Research notes on the special-situations surface adjacent to
[special_dividend_screen.md](special_dividend_screen.md). **Nothing here is built.** This
document exists to record the taxonomy, the three architectures that could detect these
events, which data sources actually work, and — most importantly — which ones do not, so a
future session does not re-probe them.

It deliberately makes **no build recommendation**. §3 lays out the three options with their
costs and evidence; the choice is the reader's.

Scope constraints assumed throughout: Questrade-tradeable names only, a liquidity floor
applies, TSXV/CSE microcaps are in scope, and both registered and taxable accounts are in use
(see §7).

---

## 1. Why this is not another calendar screen

`/div-screen` works because ex-dividends are a **calendar**. TradingView publishes
`dividend_ex_date_upcoming` in bulk for the whole Canadian market, so the screen only has to
rank what it is handed.

Corporate actions are **events**, and no free source publishes them in bulk for Canada.

The evidence is conclusive. TradingView exposes an undocumented field catalogue:

```bash
curl -s https://scanner.tradingview.com/canada/metainfo   # no auth, no POST body
```

It returns **3,785 fields**. Grepping every one of them:

| Pattern | Hits |
|---|---|
| `merger` | **0** |
| `acqui` | **0** |
| `tender` | **0** |
| `delist` | **0** |
| `halt` | **0** |
| `repurchase` | **0** |
| `split` | 1 — and it is `ipo_splitfactor_to_offer`, an IPO field, not a split event |

**There is no "add three columns to the dividend screen" version of this feature.** Detection
has to come from one of three places: diffing the universe's state over time, parsing text
feeds, or computing a valuation that makes the action's payoff explicit. §3 covers all three.

> **Caveat on `metainfo`.** The field set is byte-identical across `canada`, `america` and
> `uk` — only `financial_currency` differs (`CAD` vs `USD`). It is a **global catalogue, not a
> per-market capability list.** A field appearing there does not mean it is populated for
> TSXV names. Always verify per-column with an actual scan.

---

## 2. The taxonomy

The column that matters most is **screenable**. A setup that is screenable from bulk
price/volume/fundamental data can be built cheaply on the existing stack. One that requires
reading filings or news needs infrastructure this repo does not have.

| # | Setup | Edge durability | Screenable? | Retail-accessible? | Note |
|---|---|---|---|---|---|
| 1 | SIB / Dutch-auction odd-lot tender | Very high — structural entitlement | **No** — but the population is ~10–25/yr, so a news filter gets ~100% recall | Excellent | Calendar, not a screen |
| 2 | Split-share corp actions | High — contractual | **Only with NAV** (§4.7) | Excellent | 4 trades from 1 variable |
| 3 | Plan-of-arrangement spinoffs / butterflies | Medium-high | **Yes** — new-ticker + volume | Excellent | Most scanner-friendly item here |
| 4 | CEF wind-up / annual redemption / ETF conversion | High — contractual | **Only with NAV** | Good, liquidity-capped | Same feed as #2 |
| 5 | S&P/TSX index rebalance | Medium, decaying | **Yes, uniquely** — rules are float/price/liquidity | Good | Compute the candidate list yourself |
| 6 | Merger arb on plans of arrangement | Medium | **No** — filings | Good | See the Canada-specific risk below |
| 7 | Rights offerings | Medium-high, adverse-selected | **No** — and see §6.1 | Good | Invisible to this stack |
| 8 | Share consolidation / TSXV→TSX graduation | Low-medium | **Yes** — diff exchange + share count | Good | Best used as an *exclusion* filter |
| 9 | Flow-through overhang / junior tax-loss seasonal | Medium, robust | **Yes** for the seasonal | Excellent | Pure calendar + price |
| 10 | NCIB | **Near zero as announced** | Announcement no; realized share-count yes | Good | Reframe, see below |
| 11 | CPC / qualifying transactions | Low post-listing | No | Poor — multi-month halts | Edge is in the seed round |
| 12 | Reverse-split decay (short) | High edge | Yes | **No** — no borrow | Invert into an exclusion filter |

### 2.1 Substantial issuer bids and the odd-lot tender

The issuer offers to buy a fixed dollar amount by modified Dutch auction. Oversubscribed
tenders are prorated — **except holders of fewer than 100 shares, who are taken up in full.**

The edge has two components, and the smaller one gets most of the attention. *Premium capture*
(clearing price vs. your entry) is usually modest, because the market prices toward the
expected clearing price during the ~35-day window. *Proration avoidance* is the real edge, and
**it scales inversely with take-up**: when Altus Group (TSX:AIF) prorated round lots to
~87.13% in April 2026, odd-lot status was worth only ~13% of the position. A bid clearing at
25% proration is worth several times more.

**The Canada-specific trap: NI 62-104 *permits* odd-lot preference but does not require it,
and it can be removed mid-bid.** Frontera Energy (TSX:FEC) amended its SIB in September 2024
specifically to remove the preferential acceptance of odd lots. Read the circular, not the
press-release summary, and re-check for amendments before expiry.

Honest sizing: 99 shares × ~$30 ≈ $3,000, a 3–7% capture is roughly **$90–210 per event**,
against ~10–25 Canadian events a year. This is a reliable annuity, not a portfolio driver —
and see §7, because in a taxable account the tax treatment can exceed the edge.

Confirmed 2026 events: Air Canada (C$800M, range C$29.00–33.00, expired 2026-09-24), Altus
Group (C$200M at C$52.00), D2L (C$20M), Docebo (US$70M).

**What kills you:** the odd-lot provision being absent or amended away; the stock falling
below the clearing price during the hold (this is the whole market risk); broker election
deadlines, which run 1–3 business days *ahead* of the stated expiry.

### 2.2 Split-share corporations

The corporate-action angles, all contractual and all computable **given NAV**:

- **The $15 NAV covenant.** Standard across the Brompton and Quadravest structures: no
  distribution is paid on the Class A shares if, after payment, NAV per unit would be below
  $15.00. This is not a discretionary cut — it is a published trigger. A screen for NAV
  approaching $15 is a **distribution-suspension predictor** for a security class whose entire
  retail bid is the distribution. Verified live: Brompton's DGS page states both the covenant
  and `NAV per Unit (Sep 17, 2026) $17.88` in static HTML (§4.7).
- **Monthly retraction.** Class A holders can retract monthly at a formula price. When Class A
  trades below its retraction value, that is a bounded arbitrage.
- **Annual concurrent retraction.** Retracting both classes together typically gets full NAV
  with no haircut — the only clean way to capture a Class A discount at full value.
- **Preferred pull-to-par.** The preferred is the bond leg: $10 redemption, stated term.
  Preferreds below $10 with high NAV coverage and a known term date are dated instruments, not
  perpetual yield trades.
- **Term extensions**, which come bundled with special retraction rights priced off a
  specified NAV date.

**What kills you:** the Class A is a leveraged, negatively-convex claim on a concentrated
basket — almost always Canadian financials. Distributions are frequently funded from capital,
so NAV erodes structurally in flat markets, and every split corp in a book is the same trade.

### 2.3 Spinoffs and butterfly reorganizations

A Canadian parent distributes a subsidiary under a s.55(3)(b) butterfly — tax-deferred,
requires a CRA advance ruling, implemented as a plan of arrangement. The edge is **forced
selling**: recipients did not choose to own the stub, and Canada's institutional base is far
more concentrated than the US, so selling pressure per dollar of stub float is higher. S&P/TSX
treats spin-offs as the sole exception to its additions-only-at-quarterly-rebalance rule, but
a stub failing Composite criteria is deleted almost immediately, forcing index funds out on a
known date.

This is **the most scanner-friendly item in the table** — see §3.1.

**What kills you:** sometimes the stub is genuinely the bad asset the parent wanted off its
balance sheet (common in Canadian energy and real estate), and Canadian stubs can be too small
to exit without moving the price.

### 2.4 Merger arbitrage — why Canada is *harder* than the US

Three structural deltas, all of which raise break risk rather than lower it:

1. **Supermajority.** A plan of arrangement typically requires **66⅔%** of votes cast, against
   a simple majority for a Delaware merger. A 10% activist block that would be irrelevant in
   the US can credibly threaten a Canadian deal.
2. **A second vote in insider deals.** Where an insider or controlling shareholder is on the
   buy side, **MI 61-101** adds a majority-of-minority vote (excluding the interested party)
   **plus** a mandatory independent formal valuation. Wide spreads on Canadian MBOs are usually
   correctly priced.
3. **Court fairness hearing and statutory dissent rights** (CBCA s.190 / OBCA s.185), with
   acquirers typically negotiating a walk-right above ~5–10% dissent.

On regulatory risk: for 2026 the **Investment Canada Act** net-benefit review triggers at
C$1.452bn enterprise value (WTO investors) and C$2.179bn (non-SOE FTA investors), so most
TSX/TSXV deals sit far below it. **The real tail risk is the national-security review, which
has no monetary threshold at all** and applies to an investment of any size; the March 2025
guidelines added an explicit economic-security factor. A small critical-minerals target with a
foreign acquirer carries unhedgeable block risk, and the wide spread is not free money.

**What kills you:** the payoff shape. You clip 5% and lose 35% on a break, so roughly one
break in twelve wipes the year — unforgiving without a filings pipeline.

### 2.5 NCIBs — reframe rather than build

**A live NCIB in Canada is close to zero information.** So many TSX issuers maintain a
standing bid, renewed annually as boilerplate, that its existence carries no signal, and
Canadian firms do not disclose a target repurchase proportion, making the announcement
discrete rather than informative about magnitude.

The foundational Canadian study (Ikenberry, Lakonishok & Vermaelen, NBER w7325, 1,060 Canadian
programs 1989–1997) found drift concentrated **almost entirely in value stocks**, with none in
glamour names — and that sample is now ~30 years old and heavily arbed.

**The tradeable reframe: screen realized share-count contraction, not announcements.** This is
free and works today — see §4.3.

---

## 3. The three possible architectures

They differ in kind, not degree. Each is presented with what it detects, what it costs, and
how it fails.

| | What it is | New data needed | Latency | Breakage risk |
|---|---|---|---|---|
| **Diff engine** | Snapshot the universe daily, diff it | **None** | **Accrual — nothing on day 1** | Very low |
| **Event feed** | Newswire RSS + keyword match | One RSS scraper | Immediate | Medium (text parsing) |
| **Valuation engine** | NAV for split corps / CEFs | One scraper, partly blocked | Immediate, exact | Medium-high (§4.7) |

### 3.1 Diff engine

Snapshot the Canadian universe daily and commit it; the signal is the delta between snapshots.

- **New ticker, no price history, no IPO** → spinoffs (taxonomy #3), CPC qualifying-transaction
  resumptions (#11).
- **`exchange` field changed** → TSXV→TSX graduation, CSE→TSXV (#8).
- **Ticker disappeared** → delisting, take-private completion.
- **Share count step-change** → consolidations (#8, #12), rights offerings *ex post* (#7).
- **Trailing share-count contraction** → the honest NCIB trade (#10).

*Cost:* lowest of the three. Everything needed is verified in §4.1–4.4 and the repo already
has the scanner plumbing (`SCANNER_URL`, `HEADERS`, `MAX_RANGE` in
`scripts/tv_dividend_calendar.py`, and `dedupe_listings` in `scripts/tv_fund_yield_screen.py`).

*How it fails:* **it is an accrual asset.** It produces nothing until snapshots accumulate, so
its value arrives weeks after the work. It also detects events *after* the fact — a share-count
jump tells you a rights offering happened, by which time the trade is over.

### 3.2 Event feed

Poll `newswire.ca` RSS (§4.5), filter to `(TSX:` / `(TSXV:` / `(CSE:`, keyword-match for
*substantial issuer bid*, *plan of arrangement*, *take-over bid*, *rights offering*,
*special distribution*. Optionally enrich per-symbol via TMX `getNewsForSymbol` (§4.4).

*Cost:* one scraper plus keyword rules. Immediate results — this is the only architecture that
produces a hit on day 1.

*How it fails:* text parsing. The feed mixes in substantial US content, headline phrasing
varies, and consideration terms are not structured — extracting "C$52.00 cash per share"
reliably needs either brittle regex or an LLM pass. Coverage is also incomplete: **Newsfile,
the dominant wire for TSXV/CSE juniors, is unreachable** (§5).

### 3.3 Valuation engine

Scrape split-corp and CEF NAV, then compute the payoff of each contractual right directly:
covenant distance to $15, Class A price vs. retraction value, preferred price vs. $10 par, and
discount-to-NAV for CEFs.

*Cost:* one scraper, but **only partly feasible** — see §4.7 for the measured verdict. It
covers ~8 of the ~18 distinct TSX split corps today; the rest need more work.

*How it fails:* the edge is contractual rather than predictive, which is its strength, but it
serves only taxonomy rows #2 and #4. It is also the narrowest of the three in universe terms:
99 closed-end names against 4,655 Canadian stocks.

---

## 4. Verified data sources

**Everything in this section was confirmed with plain `curl` from a normal shell**, not
WebFetch. That distinction matters: WebFetch has a browser-like TLS stack and different
egress, so "WebFetch retrieved it" is *not* evidence that a script can. This exact conflation
produced a wrong verdict during the research behind this document.

### 4.1 TradingView field catalogue

```bash
curl -s https://scanner.tradingview.com/canada/metainfo
```
3,785 fields, 193 KB, no auth. See the caveat in §1 — it is a global catalogue.

### 4.2 TradingView Canadian universe

`POST https://scanner.tradingview.com/canada/scan` returns **8,617 Canadian instruments**.
Composition with `{"left":"type","operation":"equal","right":"stock"}` (4,655 rows):

| Exchange | Stocks |
|---|---|
| NEO | 1,809 |
| TSXV | 1,316 |
| TSX | 958 |
| CSE | 572 |

`typespecs` census across the full 8,617: `stock/common` 4,154 · `fund/etf` 3,526 ·
`stock/preferred` 501 · `dr` 334 · `fund/closedend` 99 · `fund/unit` 2.

**NEO carries dual listings of TSX names**, so the same issuer appears twice with different
`relative_volume`. Dedupe by company — `dedupe_listings` in
`scripts/tv_fund_yield_screen.py:151` already does this, TSX-preferred.

### 4.3 Buyback and share-count fields — populated, and usable today

Measured across all 4,655 Canadian stocks:

| Field | Populated |
|---|---|
| `share_buyback_ratio_fy` | 4,275 (92%) |
| `total_shares_outstanding_current` | 4,312 (93%) |
| `float_shares_percent_current` | 4,241 (91%) |
| `share_buyback_ratio_fq` | 4,202 (90%) |
| `buyback_yield` | 4,130 (89%) |

Coverage holds down-market: `buyback_yield` is populated for **1,173 of 1,316 TSXV** and 457
of 572 CSE names. This is the only buyback signal that exists in any free source, and it is
the realized-contraction reframe of the NCIB trade from §2.5.

### 4.4 TMX Money GraphQL — a free, unauthenticated SEDI insider feed

```bash
curl -s -X POST https://app-money.tmx.com/graphql \
  -H "Content-Type: application/json" -H "locale: en" \
  -d '{"query":"{getInsiderTransactions(symbol:\"BCE\")}"}'
```

Returns raw SEDI records. A live 2026-09-22 pull for BCE returned a director's acquisition of
10,000 shares at $30.63 dated 2026-09-18 and filed 2026-09-21, with fields `date`,
`filingdate`, `filer`, `insiderNumber`, `relationship`, `type`, `transactionTypeCode`,
`amount`, `amountowned`, `pricefrom`, `marketvalue`, `securitydesignation`, `form: "sedi"`.
This is better than scraping SEDI directly. `getNewsForSymbol` also works (QuoteMedia/CNW
sourced), with all arguments non-null.

**Caveats.** Undocumented, unversioned and ToS-grey; introspection is disabled, so the schema
was enumerated via Apollo's "Did you mean …" error messages. **`getCompanyFilings` is
unreliable** — rich for RY, but an empty array for CNQ, BCE, TECK and HBM, and it exposes no
document URL. It is not a SEDAR+ replacement.

### 4.5 newswire.ca (Cision/CNW) RSS

```
https://www.newswire.ca/rss/financial-services-latest-news/financial-services-latest-news-list.rss
```
HTTP 200, `application/xml`, ~43 KB, plain curl. The URL pattern is
`/rss/<category-slug>/<category-slug>-list.rss` and is **undocumented** — guessing slugs mostly
404s, so harvest them from the anchors on `/news-releases/`.

This is the main channel for **TSX Venture Stock Maintenance Bulletins** (halts, delistings,
consolidations, name changes) and for **CIRO's halt press releases** — which matters because
CIRO's own site is blocked (§5). It carries substantial US content, so a
`(TSX:` / `(TSXV:` / `(CSE:` post-filter is mandatory.

### 4.6 TSX / TSXV listed-company directory

```
https://www.tsx.com/json/company-directory/search/tsx/%5E*     # ~2,280 entries, 321 KB
https://www.tsx.com/json/company-directory/search/tsxv/%5E*    # ~1,425 entries, 169 KB
```

Counts drift daily — TSXV read 1,425 and then 1,426 a day apart, which is precisely the
signal a diff engine is after.
Schema `{last_updated, length, results:[{symbol, name, instruments:[...]}]}`. The daily diff
of this is the cheapest delisting/new-listing detector available.

> **Trap: the market path segment is not validated.** `.../search/cse/%5E*` returns a
> byte-identical response to the `tsx` one (same MD5). Only `tsx` and `tsxv` exist. There is
> no CSE or NEO directory here.

### 4.7 Split-corp / CEF NAV — the verdict is *split by manager*

This resolves a direct contradiction. `trade_ideas.md`'s appendix recorded NAV as
"JavaScript-rendered … no consolidated Canadian source"; secondary research claimed manager
files were "free, structured, weekly/biweekly." **Both are partly right, and neither is right
in general.** Measured:

| Manager | Result | Evidence |
|---|---|---|
| **Brompton** | ✅ **Static HTML, plain curl** | The DGS product page serves `NAV per Unit (Sep 17, 2026) $17.88` *and* the $15.00 covenant text in the raw HTML |
| **Quadravest** | ❌ **Wix SPA, no NAV in HTML** | All 14 `NAV` matches on the homepage are the string `NAVIGATION` in Wix JS; fund pages contain zero dollar values; its 99-page sitemap has no NAV page |
| Global X | ⚠️ 403 to plain curl | Not pursued further |

**Parsing note for the Brompton case.** The label and the value are *sibling divs*:

```html
NAV per Unit (Sep 17, 2026)</strong></div><div class="fund-fact-value">$17.88</div>
```

A single regex spanning label-to-dollar-value will miss this and match the `$15.00` covenant
prose elsewhere on the page instead — which is exactly the false positive to guard against,
since the covenant figure and the NAV figure are the two numbers being compared. An inline
comment in their markup also notes that the share-class toggle swaps panels client-side, so
the Class A and preferred figures are both already present in the HTML.

The universe this applies to: **99 Canadian closed-end names, 30 with "Split" in the
description** (~18 distinct once NEO dual listings are deduped), about $51M/day traded in
total. Sponsor split by ticker:

- **Quadravest** (~10): DFN, DF, FTN, FFN, FTU, LFE, XMF.A, XTD, YCM, PGIC
- **Brompton** (~8): DGS, LBS, SBC, LCS, ESP, GDV, PRM, ENS

**The blocked half contains the largest names.** By dollar volume: DFN $3.37M/day (#1,
Quadravest), DGS $1.44M/day (#2, Brompton), FFN $1.43M/day (#3, Quadravest), FTN $1.26M/day
(#4, Quadravest).

One promising lead, unfinished: Wix page JSON is retrievable without a browser at
`https://static.wixstatic.com/sites/{pageJsonFileName}.json.z` (HTTP 200, **plain JSON despite
the `.z`**, no auth), and the `pageJsonFileName` ids are listed in the page HTML — 99 of them
for quadravest.com. The page sampled held prospectus boilerplate rather than live NAV, so it
is unresolved whether NAV lives in a page JSON or in a Wix dataset behind
`/_api/wix-code-public-dispatcher-ng/siteview`. See §8.

Also noted: **`brand` is null for all 99 closed-end names**, despite the appendix listing it as
populated. Sponsor must be mapped from the ticker or description.

---

## 5. Dead ends — do not re-probe

| Source | Failure mode |
|---|---|
| **CIRO halts** (`ciro.ca/newsroom/halts-and-resumptions`) | **403** Cloudflare to plain curl *and* to WebFetch, on `/api/halts`, `?format=json` and `/rss/...` alike. No public halt feed exists. Use the CIRO releases on newswire.ca instead (§4.5). |
| **SEDAR+** (`sedarplus.ca`) | Radware bot wall; reportedly needs a headed browser and manual CAPTCHA. Public users capped at 30 downloads. The CSA cease-trade-order database now lives inside it and inherits the block. |
| **Newsfile** (`newsfilecorp.com`) | **HTTP 202 with a 0-byte body** on every path tried, including the homepage — a bot wall that serves empty rather than erroring. No published feed URL. **This is the dominant wire for TSXV/CSE juniors, so this loss is the most damaging one here.** |
| **CSE** (`thecse.com`) | `/api/bulletins` 404, `/feed/` 404, `/wp-json/wp/v2/posts` **500**. Next.js SPA, no public JSON. |
| **Cboe Canada halts** | 404. `api.neo.inc` does not resolve in DNS. |
| **Alpha Vantage `LISTING_STATUS`** | Tested with the public demo key: returns valid CSV, but **every row is NASDAQ/NYSE — zero TSX/TSXV**. Useless for Canadian delisting detection. |
| **FMP M&A endpoints** | Explicitly SEC-filing-derived, so US-only deal coverage regardless of TSX equity coverage. |
| **InsideArbitrage** | Their own copy says "every announced **U.S.** deal." Subscription-gated. |
| **TMX / CDS bulletin feeds** | Exactly the right data (entitlements, corporate actions, NCIB daily activity) but **commercial**, behind TMX Datalinx. |

**No free third-party API has real Canadian M&A coverage.** Anything advertising "corporate
actions API, free tier" is almost certainly SEC-derived.

### 5.1 GlobeNewswire — reachable, but not useful for Canada

Worth recording precisely, because it was first reported here as TLS-fingerprint blocked.
**That was wrong.** Three consecutive plain-curl attempts on the subjectcode-27 M&A feed
returned HTTP 200 over HTTP/2, 26,616 bytes each — no `curl_cffi` or browser impersonation
needed.

The problem is the content, not the transport: that page of **20 items contained 0
Canadian-tagged releases**, and was dominated by UK Takeover Panel "Form 8.3" disclosures.
Subject codes are 27 M&A, 12 dividends, 13 earnings, 21 IPOs, 10 regulatory filings; the index
is at `globenewswire.com/rss/list`. Usable, but expect a low Canadian yield — newswire.ca
(§4.5) is the better channel.

---

## 6. Two negative findings worth stating outright

### 6.1 Rights and warrants are invisible to this stack

A sweep of the full 8,617-name Canadian universe found **zero `.RT` and zero `.WT` tickers**,
and `typespecs` carries no warrant or right value (see the census in §4.2). A ticker-suffix
filter would have been a free rights-offering detector — the same trick as
`exclude_symbol_patterns` run in reverse — and **it does not exist.**

Combined with the SEDAR+ block (§5), **rights offerings are not screenable at all** from the
current stack. Detecting one requires reading the Form 45-106F14 notice before the record
date, and by the time a share-count jump shows up in a diff, the trade is over. Taxonomy row
#7 is effectively closed unless a filings pipeline is built.

The only suffixes that do appear in quantity are `.PR.`/`.PF.` (preferreds, already excluded
by the dividend screen), `.UN` (trusts/REITs, 113), and `.U`/`.F` (USD and hedged ETF classes).

### 6.2 `.H` is the NEX board — 88 names, free signal either way

88 tickers carry an `.H` suffix, e.g. `TSXV:RRM.H` at $0.03. That is TSXV's **NEX board**,
where issuers that fail continued-listing requirements are moved. Useful in both directions:
as an exclusion filter for a long book, or read inverted, as the shell universe awaiting an
RTO or qualifying transaction.

---

## 7. Tax treatment, by account type

Relevant because both registered and taxable accounts are in use, and because for the
smallest-dollar trade in the taxonomy the tax treatment can exceed the edge.

**Issuer bids are redemptions, not market sales.** When an issuer takes up your shares under a
SIB, ITA **s.84(3)** applies: the excess of the purchase price over the shares' paid-up capital
is a **deemed dividend**, with a corresponding reduction to proceeds of disposition that
usually produces a **capital loss**. The deemed dividend is generally an eligible dividend
(gross-up plus dividend tax credit), so this is not automatically bad — but it is unpredictable
ahead of time, it can trigger superficial-loss complications if you re-buy, and it makes the
after-tax outcome of a ~$150 gross odd-lot trade genuinely unmodellable.

**Conclusion: odd-lot tenders belong in a registered account (TFSA/RRSP)**, where none of this
applies. The split-corp and diff-engine work in §3 is unaffected by account type.

Separately, **s.86.1**: a *foreign* spin-off received by a Canadian holder is a fully taxable
dividend unless CRA grants eligibility. This is itself a source of forced selling unrelated to
value — Canadian holders of US parents dump foreign spin-off shares for tax reasons — which is
part of why taxonomy row #3 has an edge at all.

---

## 8. Open questions

1. **Where Quadravest's live NAV actually lives.** The Wix page-JSON route
   (`static.wixstatic.com/sites/{pageJsonFileName}.json.z`) is reachable without a browser and
   the ids are enumerable from the site HTML, but the page sampled held prospectus text. The
   remaining candidate is the Wix dataset endpoint under
   `/_api/wix-code-public-dispatcher-ng/siteview`. Resolving this decides whether §3.3 covers
   ~8 or ~18 split corps — and the unresolved half contains DFN, the largest name in the
   category.
2. **Questrade's voluntary-corporate-action fee and election process** (online vs. phone).
   Could not be verified from public sources. A ~$30 per-event fee would roughly halve the
   odd-lot edge described in §2.1, so this gates that trade entirely.
3. **The true annual count of Canadian SIBs carrying odd-lot preference.** Four 2026 events
   confirmed plus the Frontera counter-example — enough to establish the pattern, not enough to
   size the annuity. Running the §4.5 news filter passively for a quarter would settle it.
4. **Whether GlobeNewswire exposes a Canada country feed.** `RssFeed/country/Canada/...` and
   `RssFeed/orgclass/1/...` were never cleanly tested. Given §5.1, the transport works, so this
   is worth one probe.
5. **Whether `getInsiderTransactions` supports bulk or date-range queries**, or only
   per-symbol. Per-symbol across 4,655 names is too slow for a daily sweep but fine for a
   positions-and-watchlist scan.

---

## 9. What this document does not cover

- **Any backtest.** No claim here is measured against realized returns; the edge arguments are
  structural and the numbers are current snapshots, not distributions.
- **Position sizing and portfolio fit**, beyond noting that split corps are all the same
  underlying trade (leveraged Canadian financials).
- **US corporate actions**, which are far better served — the SEC's structured filings make
  most of §5's dead ends non-problems south of the border.
- **Anything requiring a headless browser.** SEDAR+ and CIRO are both solvable with Playwright
  and are deliberately excluded.
- **Short-side setups.** Taxonomy row #12 has a real documented edge, but Questrade has
  effectively no borrow on TSXV/CSE microcaps, so it appears only as an exclusion filter.
