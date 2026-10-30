---
name: pre-open-checks
description: "Pre-market sweep before the TSX open: runs the daily position-risk check and the special-dividend screen for both Canada and Hong Kong, then reports one combined summary of what is worth flagging and what changed since the last run. Use when the user wants their morning or pre-open check, asks what needs attention before the market opens, wants all the daily screens run at once, or invokes /pre-open-checks."
---

The once-a-morning sweep, meant to run **around 07:00 EST** — well before the TSX
open, and after Hong Kong has closed. It is a wrapper: it runs three checks that
already exist and merges them into **one summary that leads with what changed**.

## Run it

Five checks, in this order. The first three are existing skills:

1. `/position-risk`
2. `/div-screen canada`
3. `/div-screen hong kong`
4. The ex-dividend check on held positions — see the section below.
5. The ex-dividend check on open entry orders — see the section after it.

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

Steps 4 and 5 are the deliberate exceptions, because no existing skill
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

To halve the load, run `position_risk --format csv --all` **once** and derive
step 1 from it (the rows with any flag) rather than running the script twice;
`/position-risk` documents `--all` as its own override, so this is still that
skill's behaviour. Then run step 5 on its own.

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

One command, its own script:

```
uv run python -m scripts.open_orders_exdiv --format csv --links
```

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

> *2 new stop-near alerts · 1 ex-date threatens a stop · 1 buy limit reachable by an ex-drop · 1 new special in Canada · Hong Kong unchanged*

Then five sections in fixed order — **Position risk**, **Ex-dividend on held
positions**, **Ex-dividend on open entry orders**, **Canada**, **Hong Kong** —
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
