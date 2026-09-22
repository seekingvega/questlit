---
name: fund-yield-screen
description: "Screen high-distribution Canadian funds and stocks for a momentum entry: names whose distribution is large relative to their daily range that are weak on the daily chart but turning up on the weekly. Use when the user wants to find high-yield funds or income names worth buying now, time an entry into a distribution payer, or invokes /fund-yield-screen. Highlights split corps, closed-end funds and ETFs separately."
---

Screen high-distribution Canadian securities for a **momentum entry** — names whose
distribution is large relative to their daily range, that are weak today but turning up on
the weekly chart. This is the setup documented in `docs/fund_yield_screen.md`. Read that doc
if you need the reasoning behind the thresholds; it is the source of truth for this skill.

Run:

```
uv run python -m scripts.tv_fund_yield_screen --links
```

**It must be `python -m`, not a path.** The script imports `questlit` and
`scripts.tv_dividend_calendar`, and the project is not installed into the venv, so running
it by path puts `scripts/` on `sys.path` instead of the repo root and every import fails.
This differs from `/div-screen` on purpose.

The three conditions, all required:

- **Weak now** — daily MACD histogram below `--daily-hist-max`, divided by daily ATR. The
  default is +0.25, which admits mildly positive names, so a hit may be an early
  continuation rather than a true pullback. Check the sign of `dh_norm` per row and say
  which it is.
- **Turning up** — weekly MACD histogram higher than the prior weekly bar.
- **Trend is up** — weekly market structure reads `trending-up` (higher highs and higher lows).

Notes on the defaults, so they are not "tuned" away by mistake:

- **The yield gate runs before the div/ATR ranking and must stay that way.** Unfiltered,
  money-market funds own the top of a div/ATR ranking because their daily range is near
  zero: 11 of the top 12 Canadian funds by div/ATR are cash funds. The 7% floor is what
  makes the ranking mean anything.
- **The 15% ceiling is a real filter.** Above it the median fund destroys capital and above
  30% every one did. That cohort is single-stock covered-call ETFs paying out their own net
  asset value.
- **Both histogram thresholds are normalised by the ATR of their own timeframe.** A raw MACD
  histogram is not comparable between a $2 stock and a $60 one; only its sign is. Setting a
  threshold to 0.0 reduces that test to a plain sign test.
- **The liquidity floor is 100k CAD/day.** Below that a position of any size moves the
  price, which matters more here than in the special-dividend screen because these are
  positions held for income rather than a few days across an ex-date.
- Preferred shares are excluded by default because their momentum reads differently from
  income equities. `--include-prefs` keeps them.

**An empty result is a valid outcome and the common one.** The screen wants daily weakness
inside a weekly uptrend, which is uncommon. When nothing passes, report the funnel counts
that the script logs and stop. Do **not** loosen the thresholds to manufacture a hit. If the
user asks for a wider net, prefer `--weekly-hist-min` (lower toward -0.25 to catch weekly
turns that begin below zero), because it keeps the daily test honest. Raising
`--daily-hist-max` beyond its 0.25 default stops finding pullbacks at all. Say which knob
you changed and why.

Present the surviving rows as a markdown table:

`symbol` · `qt_symbol` · `class` · `description` · `dividends_yield` · `div/atr` · `atr%` ·
`dh_norm` · `wh_norm` · `w_structure` · `Perf.Y` · `avg_dollar_traded_10d` · `candles_link`

Then, for each row, add a short line of interpretation:

- Lead with the `class`. A **split-corp** is leveraged around 2x with a covenant that zeroes
  its distribution if net asset value per unit falls below $15; a **CEF** trades away from
  net asset value and TradingView publishes none for Canadian ones; an **ETF** is the plain
  case. Say which applies rather than treating every row the same.
- Note how far `dh_norm` sits below the threshold. A value near zero is a shallow pullback;
  deeply negative is a real drawdown and a weaker signal that the weekly turn will hold.
- Flag any row whose `avg_dollar_traded_10d` is within about 2x of the floor, since these
  are hard to size into.
- Mention `Perf.Y`. A weekly uptrend on a name down over the year is a recovery, not a
  continuation, and those behave differently.

Close by reminding the user what this screen does **not** check: whether the distribution is
actually earned rather than returned capital, and whether a closed-end fund or split corp
trades at a discount to net asset value. Those are covered in `docs/trade_ideas.md`, and
both need checking by hand before acting.

Keep it to the table plus the per-row notes. Do not recommend a trade.
