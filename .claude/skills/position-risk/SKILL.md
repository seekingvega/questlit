---
name: position-risk
description: "Daily risk check over open Questrade positions — flags any that moved more than a set number of ATRs on the last completed daily bar, or whose StopLimit order is now close to price or already breached, and lists positions holding no stop at all. Use when the user wants their daily position check, asks whether anything moved, whether any stop is about to trigger, which positions are unprotected, or invokes /position-risk."
---

The once-a-day look at the book: **what moved, and what is about to stop out.**
Backed by `scripts/position_risk.py`, which joins Questrade positions to that
account's open orders and to daily candles.

## Run it

```
uv run python -m scripts.position_risk --format csv --links
```

That is the whole preflight. Unlike `/div-screen` there is no question to ask —
the check covers every account with the defaults the user set: a move of more
than **2 ATRs** and a stop within **0.7 ATRs**.

Override only when the invocation says to:

- `/position-risk 1.5` or "use 1.5 ATR" → add `--atr-mult 1.5`
- "how close are my stops" → tighten with `--stop-atr` (e.g. `--stop-atr 1.0`
  to see more)
- a named account → `--account 12345678`
- "show me everything" → add `--all`, which prints every position instead of
  the flagged ones

Run it as a **module** (`python -m`). Invoking it by path puts `scripts/` on
`sys.path` instead of the repo root and the `questlit` imports fail.

## What the columns mean

`account` · `type` · `symbol` · `qty` · `close` · `atr` · `move_atr` ·
`bar_atr` · `stop` · `stop_atr` · `flags` · `candles_link`

- **`move_atr`** — close-to-close move in ATRs, signed. Includes the overnight
  gap.
- **`bar_atr`** — the bar's own open-to-close body, in ATRs, signed. It differs
  from `move_atr` exactly when a gap was faded or extended.
- **`stop_atr`** — distance from price to the StopLimit's `stopPrice` in ATRs.
  **Negative means price has already closed through the stop.**
- **`atr`** — 13-period simple ATR on daily bars, the same one the Candles page
  draws.

Flags, in order of how loudly they should be reported:

| flag | means |
| --- | --- |
| `stop-breached` | price closed past the stop and the order is *still open* |
| `stop-near` | stop within the `--stop-atr` threshold of price |
| `move-up` / `move-down` | close-to-close move beyond `--atr-mult` |
| `bar-up` / `bar-down` | open-to-close body beyond `--atr-mult` |
| `stop-contingent` | the stop is a bracket leg still waiting on its entry fill — intended cover, not yet working at the exchange |
| `no-stop` | no StopLimit order protects this position |
| `no-data` | Questrade returned no usable candles for the symbol |

Either move test trips on its own, so a row can carry both or just one.

## How to present it

Render the alert rows as a markdown table in the column order above, loudest
first — the CSV already arrives sorted that way, so **do not re-sort it**.

Then, per flagged row, one short line of interpretation:

- `stop-breached` is the lead item every time. Say plainly that the stop did not
  fill and the position is still open — a stop-limit whose limit was jumped
  leaves the position unprotected exactly when it matters. Do not speculate why.
- For `stop-near`, give the dollar distance too (`close - stop`), not just the
  ATR figure. A 0.4-ATR cushion on a quiet name is a much smaller dollar move
  than the same figure on a volatile one.
- When `move_atr` and `bar_atr` disagree in sign, say so — that is a gap that
  reversed, and the close-to-close number alone hides it.
- When a flagged row has no stop, pair the two facts: it moved *and* it is
  unprotected.
- Link the symbol to its `candles_link` so the chart is one click away.

Close with the **unprotected** section: a compact count plus the symbol list
grouped by account. Report it as standing state, not as a new finding — on a
book that runs without stops it is the same list every day, so keep it to one or
two lines and do not repeat the point.

If nothing is flagged, say so in one line and still give the unprotected count.
A quiet day is the normal outcome — a 2-ATR daily bar is roughly a once-a-month
event per name.

## Reading the numbers honestly

- Everything is measured on the **last completed daily bar**. If the run happens
  while the market is open, today's action is not in these numbers — say which
  session date the figures are for (the run skips any bar that has not closed).
- Only `orderType == "StopLimit"` counts as a stop. A plain Stop, a trailing
  stop or a mental stop shows up as `no-stop`. If the user expects a stop on a
  name reported unprotected, that is the first thing to check — not a bug in the
  ATR math.
- **If a large share of positions report `no-stop`, suspect the order window
  before believing it.** Questrade scopes its orders endpoint to today unless
  given an explicit range, so old GTC stops vanish. The script passes a 730-day
  window; a stop whose chain has not been touched inside it is still missed.
  Raise `--order-lookback-days` and re-run before reporting a book as
  unprotected.
- When several StopLimits protect one position, the script reports the tightest:
  the highest stop under a long, the lowest above a short.
- The same ticker held in two accounts is two rows. Stops live in one account,
  so the risk has to be managed there.
- `no-data` means the ticker did not resolve or has under two bars of history.
  Call it out rather than letting the row read as quiet.

Report what the numbers say. Do not recommend a trade, a stop level or a size.
