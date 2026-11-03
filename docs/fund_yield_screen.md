# Fund yield screen

Finds high-distribution Canadian securities whose payout is large relative to their daily
range, then waits for a specific entry: **weak today, turning up on the weekly chart.**
Run it with `/fund-yield-screen`.

Companion to [special_dividend_screen.md](special_dividend_screen.md), which is an event
screen. This one is a universe screen with an entry filter.

## 1. The strategy

Elder-style triple screen. The weekly chart sets the direction, the daily chart finds the
pullback. Buying a name that is strong on both timeframes means chasing; buying one weak on
both means catching a falling knife. The setup is the disagreement between them.

| Condition | Timeframe | Test | Source |
|---|---|---|---|
| Weak now | Daily | MACD histogram ÷ daily ATR below `--daily-hist-max` (default +0.25) | TradingView |
| Turning up | Weekly | MACD histogram above the prior weekly bar | Questrade candles |
| Trend is up | Weekly | Market structure reads `trending-up` | Questrade candles |

All three are required. The output is strict: a row prints only if it passes every one.

### Why the histograms are normalised

A raw MACD histogram is an absolute price quantity. A value of 0.05 is a large swing on a
$2 fund and noise on a $60 one, so raw values cannot be compared between rows and a raw
threshold would mean something different for every security. Dividing by the ATR of the same
timeframe makes the number dimensionless. Across the screened band the daily ratio spans
roughly −0.85 to +0.85 with a median near zero, so thresholds between −0.25 and +0.25 are
the useful range. Setting a threshold to 0.0 reduces that test to a plain sign test.

### What the +0.25 default actually selects

The daily threshold defaults to **+0.25, not 0.0**, which admits names whose daily histogram
is mildly *positive*. That is a deliberate widening, and it changes what the screen finds:
at 0.0 every hit is a genuine pullback, while at +0.25 a hit may instead be an early
continuation that has just crossed up.

Check the sign of `dh_norm` on each row to tell which you are looking at. A run at +0.25
that returns only positive `dh_norm` values has found no pullbacks at all — that happened on
the first live run at this setting, where all three hits were positive.

To widen the screen without losing the pullback property, lower `--weekly-hist-min` toward
−0.25 instead. That catches weekly turns beginning below zero while leaving the daily test
strict.

### Why both weekly conditions

A steadily falling price produces a *rising* MACD histogram, because the histogram converges
toward zero from below. The turn test alone would therefore buy downtrends. Requiring
`trending-up` as well is what prevents it. There is a doctest in the script covering exactly
this case.

## 2. Why the yield gate runs first

**div/ATR does not work on funds unfiltered.** Of the top 12 liquid Canadian funds ranked by
distribution ÷ ATR, 11 are money-market funds. Ranked by yield ÷ ATR percent, all 12 are.

The cause is arithmetic. A cash fund holds a near-constant value, so its daily range is
0.02% to 0.03% against 0.6% to 3% for a real income fund. That is a 30-to-100x gap in the
denominator, and no distribution can overcome it. The ranking ends up sorting by *lowest
volatility*, which is the opposite of what it looks like it is doing.

Gating on yield first removes the whole category structurally, because a money-market fund
cannot pay more than short-term rates. At a 7% floor no cash-like fund survives.

**Note the tension with the research.** [trade_ideas.md](trade_ideas.md) Idea 1 argues the
right general floor is rate-relative, roughly risk-free plus 2 points, about 4.4% today. This
screen uses 7% because the gate is doing a second job here: at 4.4% the div/ATR ranking is
still dominated by CLO, ultra-short bond and TIPS funds at 0.08% to 0.18% daily range. Those
are legitimate holdings but there is no momentum signal in a flat line, so they cannot be
traded the way this screen intends. Different job, different floor.

## 3. Why there is a ceiling at 15%

Median one-year price return climbs with yield up to about 15% and then falls off a cliff.
Above 30%, every fund in the sample lost money. That cohort is single-stock covered-call
ETFs distributing their own net asset value. The full table is in
[trade_ideas.md](trade_ideas.md) Idea 1.

`--max-yield` excludes them rather than flagging them.

## 4. Why it takes two stages

Stage 1 is a single TradingView scanner call covering the whole universe. Stage 2 fetches
weekly candles from Questrade, one call per candidate.

Stage 2 exists because of a specific data limitation. The scanner serves indicators on
multiple timeframes via a suffix, so `MACD.hist` and `MACD.hist|1W` both work. It also
serves a previous bar via `MACD.hist[1]`. But **the two do not combine**:
`MACD.hist|1W[1]` returns null. There is therefore no way to see last week's histogram from
the snapshot, and "turning up" is a comparison between two bars. Weekly market structure
needs the high/low series regardless.

`--weekly-hist-min` is the pre-filter that decides which candidates are worth a Questrade
call, and `--momentum-top` caps how many get one. Roughly 0.5 seconds per symbol.

## 5. Data gotchas

**Questrade does not use the `.NE` suffix.** TradingView lists many funds under NEO, but
Questrade carries them on TSX: `DXCO.TO`, `PAYF.TO`, `HPYM.TO`, `ESPX.B.TO`, `OILY.TO`. An
early prototype lost 7 of 30 candidates to this. Two defences are in place:

- `dedupe_listings` prefers TSX over TSXV, CSE and NEO when the same ticker is quoted on
  several venues, regardless of which shows more volume.
- `questrade_candidates` returns a fallback chain, so a NEO row still tries `.NE`, then
  `.TO`, then the bare ticker.

**Dedupe is by ticker, never by company.** ORC.A and ORC.B are separate securities with very
different liquidity, and TradingView marks the illiquid class as primary. Collapsing share
classes would hide the tradeable one. There is a regression test for this.

**Preferred shares are excluded by default.** They inherit the common stock's dividend
fundamentals and behave as rate instruments, so their momentum reads differently.
`--include-prefs` keeps them.

**The liquidity floor is 100k CAD/day.** Higher than the special-dividend screen's, because
these are positions held for income rather than a few days across an ex-date, so the ability
to build and exit a real position matters more. `--min-dollar-traded` lowers it, but treat
anything within about 2x of the floor as hard to size into.

**Recently launched funds have too little weekly history.** MACD needs about 35 bars and the
market-structure test needs more than its lookback period, so `--min-weekly-bars` skips
anything under 45. Skipped symbols are counted in the funnel line, not silently dropped.

## 6. Security classification

Each row is labelled, because these instruments are not interchangeable:

| Label | Meaning | What to remember |
|---|---|---|
| `split-corp` | Closed-end, "Split" in the name | ~2x leveraged; distribution goes to zero if unit net asset value falls below $15 |
| `CEF` | Other closed-end fund | Trades away from net asset value; TradingView publishes none for Canadian ones |
| `ETF` | Exchange-traded fund | The plain case |
| `stock` | Common equity | No fund structure to reason about |

## 7. Reading the output

The screen logs a funnel line to stderr on every run, for example:

```
scanned 406 -> liquid 361 -> deduped 207 -> after excludes 196
  -> daily-weak 109 -> weekly pre-filter 35 -> weekly checked 30 -> complete setups 0
```

**An empty result is normal**, not a failure. Daily weakness inside a weekly uptrend is
uncommon: a representative run produced one setup from 50 candidates. The funnel line is how
you tell an empty screen from a broken one. Resist widening the thresholds to manufacture a
hit; if you do widen them, know which one you moved.

Two knobs, in order of preference:

- `--daily-hist-max` toward +0.25 catches names sitting just above the zero line. Note that
  most names in that band have *just crossed up* rather than being about to cross down.
- `--weekly-hist-min` toward −0.25 catches weekly turns that begin below zero, at the cost
  of more Questrade calls.

## 8. What this screen does not check

It is an **entry-timing tool**. It says nothing about whether the security is worth owning.
Before acting on a hit, check by hand:

- **Is the distribution earned?** A high yield is often return of capital. Compare the
  trailing yield to the forward rate implied by the most recent distribution; a large gap
  means the payout is shrinking or the price has collapsed. See
  [trade_ideas.md](trade_ideas.md) Idea 1.
- **For a CEF or split corp, what is the discount to net asset value?** Not available from
  TradingView for Canadian names. Idea 2 and Idea 3 in the trade ideas doc cover where to
  find it and why it matters.
- **For a split corp, how far is unit net asset value above $15?** That is the distance to a
  suspended distribution, and the leverage cuts both ways.

## 9. Possible future improvements

Not built. Recorded on 2026-11-03 after a run where all 12 weekly candidates failed stage 2.

### The turn test probably reads a partial week

`_fetch_weekly` requests candles up to `now`, and nothing drops the bar still in progress.
If Questrade includes the current week, which is unverified, then `hist[-1]` in
`weekly_momentum` reflects only the sessions so far. Run on a Tuesday, it compares two days
of this week against all of last week, so the same week can pass on Tuesday and fail on
Friday. The `wh_norm` pre-filter has the same issue: TradingView's `MACD.hist|1W` also
includes the current week.

**Proposed fix:** before computing MACD, drop any weekly candle whose `end` is still in the
future, as `drop_incomplete_bar` in `scripts/position_risk.py` does for daily bars. Keep
`hist[-1] > hist[-2]` unchanged, so it then compares the last two completed weeks. This
makes the answer stable across the week. It also moves the `trending-up` structure test back
one bar, so results will differ from the current behaviour. Confirm from a mid-week weekly
payload that the partial bar is actually present before building it.

### The turn has no tolerance and no window

`turning_up` compares one bar against one bar, with no minimum size and no flag to control
it. A histogram that flattens by a hair fails. The 2026-11-03 run lost all four
trending-up candidates (OILY, EMAX, SUHI, CQHI) that way. Two options, both of which
**loosen** the screen and so belong with `--weekly-hist-min` in §7 rather than replacing the
strict default:

- `--weekly-turn-min`: pass when `(hist[-1] − hist[-2]) / weekly ATR` is above this value,
  normalised like the other two histogram tests. A slightly negative value admits a
  histogram that is flattening rather than falling.
- `--weekly-turn-bars N`: pass if the histogram rose on any of the last N steps. Default
  **1**, which is today's test. This does **not** fix the partial-bar problem: N=2 still
  lets the partial bar pass a row on its own. Make the bar-drop fix first. After that,
  N=1 compares the last two completed weeks and N=2 means "turned within the last two
  completed weeks".
