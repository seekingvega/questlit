# Special-dividend screen

A **daily** hunt for **special dividends that are large relative to the stock's
daily range**. Run it with `/div-screen`, or directly via
`scripts/tv_dividend_calendar.py`. The cadence is load-bearing: §5 records a
flagged row that was visible at default settings for roughly one day.

## 1. What the screen looks for

| Criterion | Default | Why |
|---|---|---|
| `div/atr` ≥ 1.5 | `--min-div-atr 1.5` | The dividend must be big next to the stock's normal daily movement, or the drop on the ex-date swamps it. |
| Out of rhythm with the regular payout | `special == yes` | A regular dividend is already priced in. A one-off is the opportunity. |
| Liquidity ≥ 10k CAD/day | `--min-dollar-traded 10000` | Below this you cannot get filled without moving the price. |
| Ex-date in the next 14 days | `--days-ahead 14` | Enough lead time to buy before the ex-date — **for an ordinary dividend**. A due-bill name's corrected ex-date can fall outside this window while the trade is still live (§5 → Due bills). |

### The motivating trade

ORC.B.VN (Orca Energy, TSX Venture) declared a **$0.50 special** on a ~$2.69
stock with ATR ≈ $0.14, so `div/atr` ≈ 3.6 and the dividend was **5x** the
regular $0.10 quarterly.

| Leg | Date | Detail |
|---|---|---|
| Buy 400 @ 2.69 | 2026-08-26 | −$1,076 |
| Sell 400 @ 2.62 | 2026-08-31 (ex-date) | +$1,048 |
| Dividend 400 × 0.50 | credited 2026-09-15 | +$197.08 |
| **Net** | | **+$169.08** |

The shares lost $28 while the dividend paid $197.08. That gap is the edge the
`div/atr` filter is trying to find.

**The dividend credited $197.08, not the nominal 400 × 0.50 = $200** — a 1.46%
haircut, read from the TFSA activity feed rather than assumed. It should not be
withholding tax: the account is registered and Orca is BVI-incorporated, which
its own filings say carries none. Most likely a broker FX or handling fee.
Unexplained, and worth asking Questrade — every `div/atr` figure in this
document is a **nominal** amount, so a haircut of this size on every payment
would quietly shave the edge on every row.

**And read the rest of this trade before copying it.** The shares kept falling
after the ex-date: 2.65 at the ex-close, 2.32 three sessions later. Measured
against the last cum close the price took back 1.5x the distribution by T+3.
The gain above came from the **run-up into** the ex-date, not from the dividend
surviving the drop — see `blog/exdiv_capture-202610.qmd`, which measures 220
such events and finds the price takes back 97% of a distribution above 25% of
share price.

## 2. What DPS means

**DPS = dividends per share**: cash dividends paid on the common stock over a
reporting period, divided by shares outstanding. TradingView's scanner exposes
two, both named `dps_common_stock_prim_issue_*` (primary issue = the main share
class):

- **`fq`** — summed over the most recent **fiscal quarter**.
- **`fy`** — summed over the most recent **fiscal year**.

Because they are *sums over a window*, the same per-cheque dividend looks
different depending on how often a company pays:

| Rhythm | Per cheque | `dps_fq` holds | `dps_fy` holds | cheque / fq | cheque / fy |
|---|---|---|---|---|---|
| Quarterly | 0.25 | 1 cheque = 0.25 | 4 cheques = 1.00 | 1.0 | 0.25 |
| Monthly | 0.10 | 3 cheques = 0.30 | 12 cheques = 1.20 | 0.33 | 0.08 |
| Semi-annual | 0.50 | 1 or 0 cheques | 2 cheques = 1.00 | 1.0 or n/a | 0.50 |
| Annual | 2.00 | 0 cheques (null) | 1 cheque = 2.00 | n/a | 1.0 |

The right-hand columns are the whole trick: for a **normal** payment of any
rhythm, cheque/fq never meaningfully exceeds 1.0 and cheque/fy never exceeds
1.0. DPS is the company's heartbeat; the calendar amount is the next beat; the
ratio asks whether that beat is arrhythmic.

TradingView has **no** special-dividend flag. These fields are all we get.
Confirmed absent (always `None` on Canadian names): `dividend_declaration_date`,
`dividend_type`, `dividend_special`, `dividend_frequency`,
`dividend_record_date_upcoming`. That is also why the screen cannot check how
the stock reacted on the announcement day — look that up by hand.

## 3. The rule

Implemented by `special_flag()` in `scripts/tv_dividend_calendar.py`:

1. If `dps_fq` is present → **special when `amount ≥ 2.0 × dps_fq`** (`--fq-mult`).
2. Else if `dps_fy` is present → **special when `amount ≥ 1.2 × dps_fy`** (`--fy-mult`).
3. Else → **`unknown`**, needs a human look.

`0`, `None` and `NaN` all count as missing, so nothing ever divides by zero.
The quarterly test wins when available because it is sharper. The fallback
multiplier **must** stay above 1.0, or every annual payer trips it.

Worked examples, all verified against live scanner data:

| Company | Amount | `dps_fq` | `dps_fy` | Ratio used | Flag | Reality |
|---|---|---|---|---|---|---|
| ORC.B | 0.50 | 0.10 | 0.40 | 5.0x fq | **yes** | special, asset-sale funded |
| Frontera FEC | 8.34 | — | 0.25 | 33.4x fy | **yes** | huge one-off return of capital |
| BCE | 0.4375 | 0.4375 | 2.31 | 1.0x fq | no | regular quarterly |
| Exchange Income | 0.24 | 0.69 | 2.66 | 0.35x fq | no | regular monthly |
| Fairfax | 20.84 | — | 20.84 | 1.0x fy | no | regular annual |

**The ratio is a flag, not a filter.** `div/atr` does the real narrowing: over a
120-day back-scan, Canadian *stocks* above 10k CAD/day with prefs excluded gave
291 ex-dividend rows, of which only **5 companies** cleared `div/atr ≥ 1.5`
(FEC, Laurentian Bank, Alphamin, Caribbean Utilities, Cogeco). At roughly one
candidate a week, filtering harder buys nothing and loses context, so every hit
is shown with its ratios and the flag sorted to the top.

## 4. Where the rule breaks

Check these by hand before acting on any flagged row.

1. **Dividend initiations.** A first-ever dividend has no history, so `fq`/`fy`
   are null or zero and the row reads `unknown`. Not a special, but often worth
   knowing about.
2. **Semi-annual payers.** `fq` alternates between the full cheque and nothing
   depending on which quarter was last reported. In the empty quarter a normal
   cheque falls through to the `fy` test at ~0.5x and correctly reads `no`.
3. **Base-plus-variable policies.** Energy names (Tourmaline-style) pay a fixed
   base plus a variable top-up most quarters. Past top-ups are already baked
   into `fq`/`fy`, so the run rate is inflated and a genuine special may only
   reach 1.5x–2x. **This is the most common false negative.**
4. **Reporting lag.** `fq` is the last *reported* quarter and can be two to four
   months stale. A company that just tripled its regular dividend will flag as
   special when it has really only reset its run rate.
5. **Currency mismatch.** Fairfax reports in USD while its TSX dividend is
   quoted in CAD. If the DPS and the calendar amount are in different
   currencies the ratio is off by the FX rate. Watch US-reporting Canadian
   listings.
6. **Share-class mismatch.** DPS belongs to the *primary issue*. Preferred
   shares inherit the common's DPS, so a pref's fixed 0.37 cheque gets compared
   to the common's 0.07 and fakes a 5x special. Prefs are excluded by default
   for exactly this reason.
7. **Non-cash and structural distributions.** Spin-offs in kind, return-of-capital
   liquidations and stock dividends can carry a large notional amount. They flag
   as special but trade very differently. Confirm it is cash.
8. **Stale calendar entries.** The upcoming amount is sometimes an estimate
   carried over from the previous payment, so a declared special can show up a
   day or two late. Running the screen more than weekly catches more — §5 →
   Due bills measures a case where the visible window was about one day.
9. **Per-10-shares declarations.** Mainland-incorporated issuers (H-shares)
   declare "RMB x per 10 shares" and the calendar's `dividend_amount` carries
   that figure as though it were per share, inflating `div/atr` and both DPS
   ratios **tenfold**. Shenwan Hongyuan (6806) screened as a 27%-of-price
   special on 2026-11-02; the EF001 read "HKD 0.583871 per 10 share" — an
   ordinary 2.7% interim. The tell is the `Dividend declared` line in the
   EF001, and an implied yield no ordinary payer could sustain. **This is the
   most common false positive on the Hong Kong branch** and it preferentially
   hits the largest, most liquid names.

## 5. Data gotchas

**`is_primary` is wrong for the case that matters.** TradingView marks
**ORC.A** (≈348 shares/day) as the primary issue and **ORC.B** (the liquid
class you can actually trade) as *not* primary. Passing `--primary-only` would
have hidden the trade that motivated this whole screen. The flag exists on the
script but the standard command does not use it. To dedupe cross-listings, prefer
keeping the row with the highest `avg_dollar_traded_10d`.

**Liquidity drifts around the event.** ORC.B averaged ~21k CAD/day when the
special was live and ~8k/day three weeks later. A hard 10k floor is marginal for
Venture names, so treat `avg_dollar_traded_10d` as a column to read, not just a
filter, and lower it when the list looks thin.

**Funds dominate the raw `div/atr` ranking.** Cash and money-market ETFs
(`HISU.U`, `PSU.U`, `MNU.U`, `UBIL.U` …) hold a near-constant NAV, so their ATR
is tiny and `div/atr` explodes into double digits on an ordinary monthly
distribution. They also have no DPS, so they all read `unknown`. In one test
window, keeping funds gave **309 fund rows against 1 stock row**. The standard
command therefore passes `--stocks-only`; drop that flag if you ever want to
screen funds deliberately.

**Preferred shares and split corps** are the other noise source, for the
share-class reason in §4.6. Excluded via `--exclude .PR.,.PF.`. Note that
`exclude_symbol_patterns` is a plain substring match, so a short pattern is
greedy: `.U` would also drop `.UN` and `.US` names.

**Symbol mapping.** Questrade and TradingView spell tickers differently;
`to_questrade_symbol()` converts.

| TradingView | Questrade |
|---|---|
| `TSX:BCE` | `BCE.TO` |
| `TSXV:ORC.B` | `ORC.B.VN` |
| `NEO:FEC` | `FEC.NE` |
| `CSE:XYZ` | `XYZ.CN` |

### Due bills

**When a due bill is in force, `ex_date` holds the *record* date and the real
ex-date is not reported at all.** This is the one data defect in the screen that
can cost you the entire distribution, and it hides because the two dates are
normally the same: under T+1 settlement the ex-date and the record date fall on
the same day, so it never matters which one a calendar means.

A due bill breaks that equality. When a distribution is larger than roughly
**25% of the share price**, the exchange defers the ex-date to the **first
trading day after the payment date**, so the stock does not gap down weeks
before anyone is actually paid. Through the gap — the **due bills period**,
running from the record date to the close on the payment date — the shares keep
trading *cum-distribution* with a due bill attached, and the entitlement moves
with the shares rather than staying with the record-date holder.

#### Worked example: ORC.B, September 2026

CAD 1.50 on a 2.38 stock — 63% of price, so well past the threshold.
([Orca press release, 2026-09-28](https://orcaenergygroup.com/wp-content/uploads/2026/09/News-Release-Q3-2026-Special-Cash-Distribution-Final.pdf))

| Event | Date | What the screen reported |
|---|---|---|
| Record date | 2026-10-05 | reported as `ex_date` |
| Due bills period | 2026-10-05 → close 2026-10-19 | not reported |
| Payment date | 2026-10-19 | reported correctly |
| **Ex-distribution date** | **2026-10-20** | **not reported at all** |

The `ex_date` column was **15 days early** and named a different event. Acting
on it — "buy by 2026-10-02, sell on the ex-date" — would have sold the
entitlement away on 2026-10-05 for nothing.

#### What it changes

The two consequences cut in opposite directions, which is why one rule of thumb
cannot cover both:

- **A buyer has longer than the calendar implies.** Any trade up to the close on
  the payment date carries the entitlement. A purchase on 2026-10-19 still
  collects the full CAD 1.50 — entitlement is binary, never pro-rated by holding
  period. There is no edge in it, though: the cum-distribution price already
  embeds the cash, and the stub trades ex at roughly `close − 1.50` the next day.
- **A holder must hold longer than the usual rule implies.** Selling during the
  due bills period sells the entitlement with the shares, **even for a
  record-date holder**. The familiar "you may sell on the ex-date and keep it"
  does not apply until the real ex-date, 2026-10-20.

#### How to detect it

The issuer's release is the authority; the exchange calendar is not. Grep it for
**"due bill"** — the phrasing is boilerplate, and Orca's is the pattern:

> "Any trades executed on the TSX Venture Exchange during the Due Bills Period
> will be identified to ensure that **purchasers** of Common Shares **receive
> entitlement** to the Special Distribution, whereby **sellers** of Common Shares
> during the Due Bills Period **will also sell their entitlement** to the Special
> Distribution to the respective purchasers of such Common Shares."

Wealthsimple's [Understanding due
bills](https://help.wealthsimple.com/hc/en-ca/articles/4453037331099-Understanding-due-bills)
adds two useful qualifications: the 25% figure is **typical rather than
binding** (a due bill can apply below it), and the transfer is **automatic** on
an electronic platform, so it is not counterparty risk to be managed.

#### Payment path, and the one open question

A buyer during the due bills period is **not paid by the issuer**. The company
pays the record-date holder on the payment date; the due bill claws that back
and redeems to the buyer on the redemption date — for ORC.B, 2026-10-20, which
is also the last settlement day for trades executed in the period.

That indirection has a tax consequence nobody has confirmed. A distribution
received directly from the issuer keeps its character on the slip; a due bill
payment is compensatory, from another shareholder. When the distribution may be
**return of capital** — Orca published the Class B paid-up capital (~CAD 46.0m)
but did **not** characterize the payment — that difference decides whether it
reduces ACB or is taxed as income. Ask the broker before choosing a side of the
record date.

#### The calendar corrects itself, and the correction hides the row

The defect above is **transient, not permanent**. TradingView publishes the
record date first and swaps in the true ex-date later. That sounds like good
news, except that the correction is what makes the row disappear.

Observed live on ORC.B, every point below from a real run:

| When (EST) | What the default screen showed |
|---|---|
| 2026-09-26 and 2026-09-28 runs | no ORC.B — declared 2026-09-28, not yet in the calendar |
| 2026-09-30 ~09:00 | `TSXV:ORC.B`, `ex_date` **2026-10-05**, `div/atr` 14.27, close 2.38, liquidity 15,136, `special == yes` |
| 2026-09-30 ~10:40 | **gone** — only the two Laurentian rows left |
| same run, `--days-ahead 30` | back, with `ex_date` **2026-10-20**, close 2.86, liquidity 38,503 |

30 September + 14 days = 14 October, so once `ex_date` moved to the 20th the row
fell outside the default window.

Two separate lessons, and the second is the one that is easy to miss:

1. **Run the screen daily.** The row was visible at default settings for about
   one day. A weekly cadence would have missed the only `special == yes` the
   Canadian screen has produced. This is §4.8 with a measurement attached.
2. **Daily is necessary but not sufficient.** The correction pushed the row out
   of view *because the opportunity got longer* — three weeks of lead time
   instead of five days. A corrected due-bill name stays invisible to
   `--days-ahead 14` for exactly as long as it remains actionable. The 09:00 run
   caught this one by about an hour, which is luck rather than method.

So: **when a row that was flagged previously disappears, re-run with a wider
`--days-ahead` before concluding it is gone**, and sweep wide periodically. A
vanished row may mean the trade is over, or it may mean the trade got better.

## 6. Daily workflow

Run it **daily**, not weekly — see the ORC.B timeline in §5 → Due bills for what
a weekly cadence would have cost. `/pre-open-checks` runs this alongside the
position check each morning.

Then, for each row flagged `yes` or `unknown`:

1. **Confirm the dividend is real and special.** Open the company's press
   release or TradingView's dividend history. A row flagged from `fy` alone
   (`dps_fq` empty) is an annual, semi-annual or newly initiating payer — check
   which before assuming a one-off.
2. **Confirm it is cash**, not a spin-off or in-kind distribution (§4.7).
3. **Check the announcement reaction yourself.** The screen cannot see the
   declaration date. Pull the symbol up on the Candles page (each row carries a
   deep link) and look at the day the dividend was announced. Little price or
   volume reaction suggests the market has not absorbed it.
4. **Check liquidity against your size**, remembering the drift in §5.
5. **Mind the ex-date — and check it is really the ex-date.** You must hold
   *through* the open on the ex-date to be entitled, and buying on the ex-date
   is too late. That rule is sound only when the date is right: for a
   distribution above ~25% of share price the reported `ex_date` is the record
   date and the true ex-date falls the day after payment, up to three weeks
   later. Read the issuer's release for the words "due bill" before trusting
   the column — see **§5 → Due bills**, which also covers why selling during
   the due bills period forfeits the distribution.

After trading, the **Closed Trades** page shows the round-trip. Expect it to sit
under **Losers** until the dividend actually pays, since only the share leg has
settled. Once the dividend lands it moves to **Winners**, provided the date
window in the sidebar spans the payment date. `closed_trade_pnl` computes
`realizedPnl = proceeds − cost + dividends`.

## 7. The Hong Kong branch

`/div-screen` asks which market first and then runs one of two branches. Hong
Kong is not the Canadian screen with a different `--country`: three of the four
load-bearing pieces need different settings, and one of them is a correctness
fix rather than a tuning choice.

### 7.1 Canada is a quarterly market; Hong Kong is semi-annual

Measured over 365 days of ex-dividend rows (`--stocks-only`):

| `dps_fy / dps_fq` | Hong Kong | Canada |
|---|---|---|
| median | **2.00** | **3.86** |
| share quarterly (3.5–4.5) | 7% | 77% |
| share semi-annual (1.5–2.5) | 43% | 3% |

So in Hong Kong `dps_fq` holds a *single cheque*, not a quarter of a four-cheque
year. §3's rule then compares the final dividend against the interim quarter —
and a Hong Kong final is routinely two to three times the interim by design.
The `--fq-mult 2.0` test fires on ordinary dividends.

The fingerprint is in the calendar: HK rows flagged `yes` under the default rule
cluster **32 of 51 in May–June**, which is exactly when December-year-end HK
companies go ex on their final dividend. A real special-dividend distribution
would not follow the reporting calendar that closely.

`--dps-basis fy` pins the test to the annual figure, which sums interim *and*
final and so is not fooled by the split.

### 7.2 Neither test has much separation in Hong Kong

Even on the annual basis the margin is thin. The 90th percentile of an ordinary
payer against the threshold it must clear:

| | HK q90 | CA q90 | threshold |
|---|---|---|---|
| `amount/dps_fq` | 1.50 | 1.09 | 2.0 (`--fq-mult`) |
| `amount/dps_fy` | 1.00 | 0.60 | 1.2 (`--fy-mult`) |

A Canadian quarterly payer sits at a quarter of its annual line; a Hong Kong
payer sits right on it. That is why the branch raises `--fy-mult` to **1.5** and
why a Hong Kong `yes` deserves more scepticism than a Canadian one. A stale
fiscal-year DPS is enough to push an ordinary final over the line.

### 7.3 Dual counters corrupt `div/atr`

HKEX lists many names on more than one counter: HKD (the main board code), RMB
(`8xxxx`) and USD (`9xxx`). TradingView returns the **dividend in HKD on every
counter** while `close` and `ATR` come back in the counter's own currency, so
`div/atr` is multiplied by the FX rate:

| Row | Currency | Dividend | Close | `div/atr` |
|---|---|---|---|---|
| `HKEX:3187` | HKD | 0.2668 | 15.77 | 2.39 |
| `HKEX:9187` | USD | 0.2668 | 2.012 | **7.79** |

Same dividend, same fund — inflated 3.3x by the ~7.8 HKD/USD rate. 51 non-HKD
rows appeared in one 120-day window. Left in, the USD counters own the top of
any `--sorted` ranking.

The fix is `--currency HKD`, applied in `main()` at the universe stage (before
the ratio filters) so the drop count reads against the full set. **Do not swap
it for a symbol pattern**: `9988` is Alibaba's ordinary HKD listing, so a
`9\d{3}` exclusion would drop a real name.

### 7.4 Questrade has no Hong Kong data

`to_questrade_symbol("HKEX:1187")` falls through to a bare `1187` — `HKEX` is
not in `TV_TO_QT_SUFFIX`, and there is no suffix worth adding, because
Questrade's symbol search returns **no match** for `1187`, `1187.HK` or
`0700.HK`. Worse, a bare numeric ticker false-matches unrelated codes (`700` →
`7000.IN`, `7000203.16`). So the Candles deep link is dead for Hong Kong and
`qt_symbol` is actively misleading.

`--link-target tv` emits a `tv_link` column (`tv_link()`) pointing at the
TradingView symbol page instead, and suppresses `qt_symbol`. The §6 workflow
step "check the announcement reaction on the Candles page" becomes "check it on
TradingView" for this branch.

### 7.5 Other differences

- **`--min-dollar-traded` is raw local currency.** The Canadian 10k CAD floor is
  60k HKD, not 10k HKD (≈ 1,800 CAD). Nothing FX-normalises this column.
- **`--min-div-atr 1.5` stops discriminating.** A semi-annual cheque is about
  twice a quarterly one, so `div/atr` is structurally doubled. At 1.5 a 14-day
  window returned 14 rows, 13 of them ordinary dividends; the branch uses 3.0.
- **`--exclude .PR.,.PF.` is a no-op** — HKEX tickers are numeric. There is no
  preferred-share noise class to strip.
- **Scrip dividends.** Hong Kong companies frequently offer shares in lieu of
  cash with a default election. That is §4.7 with a much higher base rate, so
  confirm cash before acting on any Hong Kong row.
- **H-shares declare per 10 shares, and the calendar reports it per share.**
  Divide every H-share ratio by 10 before believing it (§4.9). The first
  question on any mainland-incorporated name is whether the EF001 says
  "per 10 share"; 6806 is the worked example.
- **Timezone is fine.** HK ex-dates stamp at 11:59 UTC (19:59 HKT), so `_to_date`
  lands on the right calendar day and the window bounds do not clip. No change
  needed.

### 7.6 Entitlement dates

HKEX filings publish the **whole date chain**, which the screen's calendar does
not carry. An issuer's *Cash Dividend Announcement* (form **EF001**) states the
ex-date, the transfer-lodgement cutoff, the book-close period, the record date
and the payment date. Pull it from HKEXnews before acting on a Hong Kong row.

HKEX:2877 (China Shineway Pharmaceutical), September 2026, is the worked example
([EF001, 2026-09-18](https://www.hkexnews.hk/listedco/listconews/sehk/2026/0918/2026091800151.pdf)):

| Event | Date |
|---|---|
| Announcement | 2026-09-18 (Fri) |
| **Last cum-dividend trading day** | **2026-09-30 (Wed)** — derived, see below |
| Ex-dividend date | 2026-10-02 (Fri) |
| Latest time to lodge transfer documents | 2026-10-05 16:30 (Mon) |
| Book close period | 2026-10-06 → 2026-10-07 |
| Record date | 2026-10-07 (Wed) |
| Payment date | 2026-10-15 (Thu) |

**The ex-date precedes the record date by five days**, because HKEX settles
**T+2**. Three different shapes now appear in this doc, so do not carry an
intuition from one market to another:

| | ordering |
|---|---|
| Canada, normal | T+1 makes ex-date and record date **coincide** |
| Canada, due bill (§5) | ex-date falls **after** the payment date — inverted |
| **Hong Kong** | ex-date falls **before** the record date — textbook ordering, but with a visible gap |

**"Latest time to lodge transfer documents" is a registrar deadline, not an
entitlement deadline.** This is the line most likely to be misread, because it
looks like a cutoff to qualify. It is the cutoff for a holder of a *physical
share certificate* to register a transfer into their own name before the books
close. Shares held through a broker sit with **HKSCC Nominees** in CCASS, and
entitlement follows the CCASS position on the record date — nothing is lodged
with a registrar on your behalf. The ordinary rule in §6 step 5 applies
unchanged: buy before the ex-date, and selling on or after it keeps the dividend.

**The holiday calendar sets the last cum-dividend day, not the ex-date alone.**
Here the ex-date is Friday 2 October, but **1 October is China National Day and
HKEX is closed**, so the last session on which the shares trade cum-dividend is
**Wednesday 30 September** — two calendar days earlier than a naive reading
gives. The published chain corroborates the derivation: 30 Sep + T+2 lands on
5 October, exactly the lodgement cutoff, which is what that cutoff is for.
Confirm the holiday against the HKEX calendar rather than assuming it.

**The screen's `ex_date` was correct on this row** — it reported `2026-10-02`,
matching the filing. The due-bill defect in §5 is a *Canadian* observation about
large distributions; it is not a reason to distrust the field on every market.
Hong Kong's gap between ex-date and record date is ordinary settlement mechanics,
not a mislabelled column.
