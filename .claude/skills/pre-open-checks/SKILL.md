---
name: pre-open-checks
description: "Pre-market sweep before the TSX open: runs the daily position-risk check, the special-dividend screen for both Canada and Hong Kong, and the ex-dividend and earnings checks on both held positions and open entry orders, then reports one combined summary of what is worth flagging and what changed since the last run. Use when the user wants their morning or pre-open check, asks what needs attention before the market opens, wants all the daily screens run at once, or invokes /pre-open-checks."
---

The once-a-morning sweep, meant to run **around 07:00 EST** — well before the TSX
open, and after Hong Kong has closed. It is a wrapper: it runs seven checks —
three existing skills plus four checks spelled out below — and merges them into
**one summary that leads with what changed**.

## Run it

Seven checks, in this order. The first three are existing skills:

1. `/position-risk`
2. `/div-screen canada`
3. `/div-screen hong kong`
4. The ex-dividend check on held positions — see the section below.
5. The ex-dividend check on open entry orders — see the section after it.
6. The earnings check on held positions — see "Earnings on held positions and
   open entries".
7. The earnings check on open entry orders — same section.

**Naming the market on lines 2 and 3 is load-bearing.** `/div-screen` normally
asks which market before running, and its own instructions permit skipping that
question only when the invocation names one. So:

- **Do not ask the user which market.** The answer is always both.
- **Do not run a branch twice**, and do not collapse the two into one call. They
  use different thresholds and a different special-dividend rule.
- If a run fails, report that section as failed and still deliver the rest.
  A Questrade timeout on position risk is not a reason to withhold the screens.

This is the only skill in the repo that calls other skills rather than repeating
their commands. That is deliberate: for steps 1–3 the `uv run` invocations and
their load-bearing flags stay single-sourced in `div-screen/SKILL.md` and
`position-risk/SKILL.md`. **If you find yourself copying one of those commands
in here, stop** — change it there instead.

Steps 4–7 are the deliberate exceptions, because no existing skill
produces what they need. Their commands are spelled out below with the reasoning
for each.

**Run steps 1, 4 and 5 one after another, never in parallel.** All three hit
Questrade's account-scoped endpoints (positions, orders, candles) across every
account, and together they exceed its per-account burst limit. On 2026-10-29
five parallel runs produced `429 Too Many Requests` on all three, and the
penalty lingered for minutes, lifting account by account — retrying inside it
only extended it. Steps 2 and 3 are TradingView calls and can run alongside
anything. If a 429 does hit: do not retry blind; deliver steps 2–3, then wait
for the penalty to lift before re-running — and test for that correctly. **A
spaced probe proves nothing**: calls ≥ 1 s apart return 200 the whole time the
penalty is live, because what it throttles is the *gap*, not the count. The
only valid test is **two account-scoped calls back-to-back** (e.g. positions
on two accounts with no sleep between); the penalty has lifted when both
return 200. Probe that pair no more than every few minutes — each probe is two
calls and a tight loop re-arms what you are waiting out.

To halve the load, run `position_risk --format csv --all` **once**, saving it
to a file in the scratchpad, and derive step 1 from it (the rows with any flag)
rather than running the script twice; `/position-risk` documents `--all` as its
own override, so this is still that skill's behaviour. Steps 4 and 6 both read
that same file. Step 5 follows the same pattern: run `open_orders_exdiv --all`
**once**, save it, and step 7 reads that file too. **Steps 6 and 7 make no
Questrade calls** (they read the saved CSVs and query TradingView), so each can
run alongside steps 2–3 once its input file exists.

## Ex-dividend on held positions

**Why:** a stock drops by roughly the dividend on its ex-date, and **Canadian
exchanges do not adjust open stop orders for an ordinary dividend.** So a
mechanical ex-drop can trigger a stop that nothing else would have touched. This
section exists to catch that while there is still time to move the stop.

Two inputs:

```
uv run python -m scripts.position_risk --format csv --all
uv run python scripts/tv_dividend_calendar.py --country ca --days-ahead 3 \
  --min-dollar-traded 0 --min-atr-pct 0 --min-div-atr 0 \
  --links --format csv
```

The first is `/position-risk`'s own documented `--all` override — step 1 prints
exceptions only, and this join needs **every** position's `close`, `atr`, `stop`
and `stop_atr`, including the quiet ones.

**The second is not a copy of `/div-screen`'s command** — it answers a different
question and must not be routed through that skill:

- **No `--stocks-only`.** Most of the book is funds (ZMI, ZRE, DGRC, EIT.UN, DIV,
  DFN). `--stocks-only` would hide every one of them.
- **No `--exclude`, and all thresholds at 0.** This is a lookup of what is held,
  not a screen for what is worth buying. A position's dividend matters however
  small its `div/atr` and however thin its volume.
- `--links` is what adds `qt_symbol`, the join key.

### The join and the verdict

Match the calendar's `qt_symbol` to the position `symbol`. For each match:

- `ex_drop_atr` = `dividend_amount` ÷ the **position's** `atr`.
- Compare against that position's `stop_atr`.
- **`ex_drop_atr` ≥ `stop_atr` means the ex-drop alone reaches the stop.**

**Use position-risk's `atr` on both sides of that comparison, never the
calendar's.** The calendar reports a 14-day ATR; position-risk uses 13-period
simple, and `stop_atr` is derived from it. Mixing the two makes the verdict
quietly wrong.

### Presenting it

List **every** held position going ex within the window, not just the threatened
ones — at three days the list stays short. One table: symbol, ex-date, dividend,
`ex_drop_atr`, cushion in both dollars and ATRs, verdict.

- Lead with any row where the drop reaches the stop. Give the dollar figures
  (`close − stop` against the dividend), not just the ATR ratio.
- Positions with **no stop** go in a quiet one-line list. Nothing can be
  triggered, but the drop still shows on the chart and should not be mistaken
  for a real decline.
- This covers **Canadian-listed positions only** (`--country ca`). A US or Hong
  Kong holding would need its own call; say so rather than implying the book is
  covered.

Report the numbers. **Do not recommend a stop level.**

## Ex-dividend on open entry orders

**Why:** the mirror image of step 4. A **buy limit resting below the market**
gets filled by the same mechanical ex-drop — you buy ex-dividend at a price set
while the stock was cum, and the "dip" that filled you was the dividend leaving.

One command, its own script, run with `--all` and **saved to a scratchpad
file** because step 7 reads the same output:

```
uv run python -m scripts.open_orders_exdiv --all --format csv --links > <scratchpad>/entries.csv
```

**Step 5's rows are the ones whose `flags` contain `ex-soon`.** That subset
is exactly what the script prints without `--all` (its loud and quiet tiers
are both `ex-soon` rows), already in the same severity order. The other rows
are entries with no ex-date in the window. They belong to step 7, not here.

It is a separate script rather than a `position_risk` flag for two reasons that
are easy to get wrong, both documented in its module docstring:

- **It enumerates accounts from `get_accounts()`, not from positions.** An entry
  order is by nature on a symbol you don't hold, and may sit in an account that
  holds nothing (the FHSA). `position_risk`'s account loop would never see it.
- **It collapses each order chain to its newest revision *before* dropping dead
  states.** The other order round resurrects an old `Activated` row after a
  cancellation — the ORC.B stop on 2026-10-05.

Scope is deliberately narrow: **Buy Limit entries only** (plain and bracket
entry legs), **Canadian listings only**, a **14-day** window. Buy-stop
breakouts, short entries and every exit order are out. A symbol with a
non-Canadian suffix is flagged `not-covered`, never silently skipped.

### Presenting it

The script's `flags` column carries the tiering — do not re-sort:

- **Loud:** `drop-reaches-limit` (`close − dividend ≤ limit`, the false-fill
  case) and `marketable` (the limit already sits at or above the market).
  Give the dollar figures — `close − limit` against the dividend — not just
  `ex_drop_atr`.
- **Quiet:** every other entry order going ex in the window (`ex-soon`), one
  compact line with symbol, account and ex-date.
- `no-data` means Questrade returned no candles; say so rather than letting the
  row read as clear.

Report the numbers. **Do not recommend a limit level.**

## Earnings on held positions and open entries

**Why, held positions (step 6):** an earnings report can gap a stock straight
through its StopLimit, past the limit too. The order then sits unfilled below
the market, so the stop protected against drift but not against the gap.

**Why, open entries (step 7):** the mirror image, as step 5 is to step 4. A
**buy limit resting below the market** gets filled by an earnings gap
**down**. You buy at the open right after bad news, at a price you set before
it. A gap up can't fill a buy limit, so only the downside counts.

Two commands, each reading a CSV already saved for an earlier step:

```
uv run python -m scripts.tv_earnings_calendar --positions-csv <saved position_risk csv> \
  --days-ahead 7 --format csv
uv run python -m scripts.tv_earnings_calendar --orders-csv <saved open_orders_exdiv csv> \
  --days-ahead 7 --format csv
```

The orders input is the **whole** `--all` file, not the `ex-soon` subset:
an entry order with no dividend coming can still sit in front of an earnings
report. Scope is the same as step 5: buy-limit entries only (plain and bracket
entry legs), with accounts from `get_accounts()` so the FHSA is included.

- **They make no Questrade calls.** They join the saved CSVs to TradingView's
  calendar. Don't make them re-fetch positions or orders.
- They cover **Canadian and US** listings (bare Questrade tickers map to the US
  calendar), wider than step 5's Canada-only ex-div check. Hong Kong is not
  covered; say so.
- They start one session back, so an **after-close report from yesterday**,
  which gaps at today's open, is included. That is the most urgent row at
  07:00.
- No floors and no `--stocks-only`. Funds simply don't report, so they don't
  appear. Don't add filters.

Each CSV arrives sorted soonest first, with threatened rows first within a
session. **Do not re-sort.** Flags are documented in `docs/earnings_calendar.md` §4.

### Presenting it

Two sub-tables, held positions first.

- **Held, loud:** `gaps-this-session` or `gaps-next-session` together with
  `stop-in-gap-range`. Give the report date, before/after timing, the gap
  session, and the stop cushion in **both dollars and ATRs** (`close − stop`).
  Say plainly that a gap can skip a StopLimit.
- **Held, quiet:** every other match, one line each: symbol, account, gap
  session, stop_atr (or "no stop").
- **Entries, loud:** a `gaps-*-session` flag together with
  `limit-in-gap-range` (the limit sits within `--gap-atr` ATRs below close) or
  `marketable` (the limit is at or above the last close, so it fills at the open
  whatever the report says). Give `close − limit` in **dollars and ATRs**
  (`gap_atr`) and the report timing.
- **Entries, quiet:** every other matched entry, one line: symbol, account,
  gap session, `gap_atr`. `no-data` means the order had no candles; say so.
- Call out `date-estimated` (the date may move) and `time-unknown` (gap
  session assumes the earlier one) rather than presenting them as firm.
- `--gap-atr 2.0` is a heuristic, not a measured earnings move. Don't
  present the flag as "will trigger."
- An empty side is one line: "no held earnings in the next 7 days" or "no
  entry order's stock reports in the next 7 days."

Report the numbers. **Do not recommend a stop level, a limit level, or a
trade.**

## What changed

Lead with the delta. Compare against the previous `/pre-open-checks` run
**in this conversation**.

- If a prior run is in context, say what is **new** since it: new alert flags,
  positions that entered or left the book, a `special` row that was not there
  yesterday. Mark those clearly.
- If **no** prior run is in context — a fresh session, or an older run that has
  been compacted away — **say so** and present this run as a **baseline**. Never
  let "nothing new" stand in for "nothing known". These are different claims and
  the second one is the honest answer on a first run.
- Do not claim a comparison you cannot support. If you remember that a ticker was
  flagged but not its numbers, say that much and no more.
- Unchanged standing state gets one line, not a re-explanation. The unprotected
  list in particular is the same most days.

## How to present it

Open with **one headline line** naming the counts, so the whole thing can be read
in a glance:

> *2 new stop-near alerts · 1 ex-date threatens a stop · 1 buy limit reachable by an ex-drop · 1 holding reports after the close tonight, stop 1.4 ATR · 1 buy limit 0.7 ATR under a before-open report · 1 new special in Canada · Hong Kong unchanged*

Then six sections in fixed order — **Position risk**, **Ex-dividend on held
positions**, **Ex-dividend on open entry orders**, **Earnings on held
positions and open entries**, **Canada**, **Hong Kong** —
six sections for seven checks, because steps 6 and 7 share the Earnings section —
each following the presentation rules of the skill or section that produced it.
In particular:

- The CSVs already arrive sorted loudest-first. **Do not re-sort them.**
- Keep the per-row interpretation lines those skills call for: dollar distance on
  a `stop-near`, a note when `move_atr` and `bar_atr` disagree in sign, the
  liquidity caveat when `avg_dollar_traded_10d` is within ~2x of the floor.
- Link symbols to their `candles_link` (Canada) or `tv_link` (Hong Kong).

**A quiet morning is one or two lines total.** Say nothing flagged, give the
unprotected count, and stop. Most mornings will be quiet — a 2-ATR daily bar is
roughly a once-a-month event per name, and the Canadian screen yields about one
candidate a week. Padding a quiet day makes the loud ones harder to spot.

## Timing

State which session the numbers are for. At 07:00 EST:

- **Position risk** reports the **last completed daily bar** — the previous TSX
  session, since today's has not opened. Nothing from today is in these figures.
- **Hong Kong has already closed** (16:00 HKT ≈ 04:00 EST). Its session for today
  ended about three hours before this runs, which changes what is actionable: for
  an HK row going ex **tomorrow**, the last cum-dividend session was today's —
  already over. **An HK row is only actionable from this run if its ex-date is two
  or more sessions out.** Say so rather than presenting a missed row as a
  candidate.
- Canada is the straightforward one: the TSX has not opened, so an ex-date today
  is still actionable at the open.

Mind holidays on both sides — they move the last cum-dividend session earlier than
the ex-date implies (see `docs/special_dividend_screen.md` §7.6).

## Scope

**Surface only.** Report the flagged rows with their ratios, liquidity and
caveats. Do **not**, as part of this run:

- fetch issuer filings or press releases
- check whether a distribution is cash or scrip
- chase down due-bill wording or a real ex-date

Those are the right checks before acting, and they are documented in
`docs/special_dividend_screen.md` §5 and §6 — but they are slow, network-dependent
and prone to 403s, which is wrong for an unattended morning run. Close with a
one-line offer to verify any flagged row on request.

Report what the numbers say. **Do not recommend a trade.**

## Not built yet

If more checks get added here and the summary outgrows a terminal read, offer to
publish it as a shareable page instead. Noted at the user's request — this is a
note for a future session, not a licence to build it now.
