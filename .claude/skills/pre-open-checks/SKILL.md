---
name: pre-open-checks
description: "Pre-market sweep before the TSX open: runs the daily position-risk check, the book's ex-dividend calendar, and the special-dividend screen for both Canada and Hong Kong, then reports one combined summary of what is worth flagging and what changed since the last run. Use when the user wants their morning or pre-open check, asks what needs attention before the market opens, wants all the daily screens run at once, or invokes /pre-open-checks."
---

The once-a-morning sweep, meant to run **around 07:00 EST** — well before the TSX
open, and after Hong Kong has closed. It is a wrapper: it runs four checks that
already exist and merges them into **one summary that leads with what changed**.

## Run it

Invoke these four skills, in this order — the two book-level checks first, then
the two market-wide screens:

1. `/position-risk`
2. `/holdings-ex-div`
3. `/div-screen canada`
4. `/div-screen hong kong`

**Naming the market on lines 3 and 4 is load-bearing.** `/div-screen` normally
asks which market before running, and its own instructions permit skipping that
question only when the invocation names one. So:

- **Do not ask the user which market.** The answer is always both.
- **Do not run a branch twice**, and do not collapse the two into one call. They
  use different thresholds and a different special-dividend rule.
- If a run fails, report that section as failed and still deliver the other
  three. A Questrade timeout on the Questrade-backed checks is not a reason to
  withhold the screens, and a TradingView failure is not a reason to withhold
  position risk.

This is the only skill in the repo that calls other skills rather than repeating
their commands. That is deliberate: the `uv run` invocations and their
load-bearing flags stay single-sourced in `div-screen/SKILL.md`,
`position-risk/SKILL.md` and `holdings-ex-div/SKILL.md`. **If you find yourself
copying a command in here, stop** — change it there instead.

## What changed

Lead with the delta. Compare against the previous `/pre-open-checks` run
**in this conversation**.

- If a prior run is in context, say what is **new** since it: new alert flags,
  positions that entered or left the book, an ex-date that has moved from
  "three sessions out" to "today", a `special` row that was not there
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

> *2 new stop-near alerts · 1 holding ex-div today · 1 new Canadian
> special · Hong Kong unchanged*

Then four sections in fixed order — **Position risk**, **Ex-dividend**,
**Canada**, **Hong Kong** — each following the presentation rules of the skill
that produced it. In particular:

- The CSVs already arrive sorted — loudest-first from the risk and dividend
  screens, earliest ex-date first from the ex-dividend check. **Do not re-sort
  them.**
- Keep the per-row interpretation lines those skills call for: dollar distance on
  a `stop-near`, a note when `move_atr` and `bar_atr` disagree in sign, the
  liquidity caveat when `avg_dollar_traded_10d` is within ~2x of the floor.
- Link symbols to their `candles_link` (Canada) or `tv_link` (Hong Kong). The
  ex-dividend check emits no link column; leave those symbols unlinked rather
  than inventing a URL.
- Keep the ex-dividend sections split the way that skill splits them —
  positions and working orders are different facts, and the CSV's `source`
  column is what carries the split.

**A quiet morning is one or two lines total.** Say nothing flagged, give the
unprotected count, and stop. Most mornings will be quiet — a 2-ATR daily bar is
roughly a once-a-month event per name, the Canadian screen yields about one
candidate a week, and on a book of this size the ex-dividend window is empty
most days. Padding a quiet day makes the loud ones harder to spot.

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
- The **ex-dividend** section is the one place where a *today* date is already
  settled rather than pending: entitlement was decided at yesterday's close, so
  a holding going ex today will gap at the open and the cheque is already
  earned or already missed. Say which, and do not present it as a decision.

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
