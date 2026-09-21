Screen this week's Canadian ex-dividend calendar for **special dividends that
are large relative to the stock's daily range** — the setup documented in
`docs/special_dividend_screen.md`. Read that doc if you need the reasoning
behind the thresholds; it is the source of truth for this command.

Run:

```
uv run python scripts/tv_dividend_calendar.py --country ca --days-ahead 14 \
  --stocks-only --exclude .PR.,.PF. \
  --min-dollar-traded 10000 --min-atr-pct 0 --min-div-atr 1.5 \
  --sorted --links --format csv
```

Notes on the flags, so they are not "cleaned up" by mistake:

- **Never add `--primary-only`.** TradingView marks the illiquid ORC.A as the
  primary issue and the liquid ORC.B as not, so the flag would hide exactly the
  kind of trade this screen exists to find.
- `--stocks-only` is what keeps cash and money-market ETFs out. Their near-flat
  NAV gives them a tiny ATR, so an ordinary monthly distribution shows a
  double-digit div/atr. Without the flag one test window returned 309 fund rows
  against a single stock. Drop it only if the user asks to screen funds.
- `--exclude .PR.,.PF.` drops preferred shares, which inherit the common
  stock's DPS and therefore fake large ratios.
- If the result is empty, retry once with `--min-div-atr 1.0` and say that the
  threshold was relaxed.

Present the surviving rows as a markdown table, flagged rows first:

`symbol` · `description` · `ex_date` · `payment_date` · `dividend_amount` ·
`div/atr` · `div/dps_fq` · `div/dps_fy` · `special` · `avg_dollar_traded_10d` ·
`qt_symbol` · `candles_link`

Then, for every row flagged `yes` or `unknown`, add a short line of
interpretation:

- `dps_fq` empty means the company reported no dividend last quarter, so the
  flag came from the annual figure. Say whether that points to an annual or
  semi-annual payer, or a newly initiated dividend.
- `special == unknown` means no DPS run rate is on record at all. Call it out as
  needing a manual check rather than presenting it as a find.
- Note any row whose `avg_dollar_traded_10d` is within about 2x of the 10k
  floor. Volume swells around a special and fades afterwards, so these are
  borderline for position sizing.
- Mention the relevant failure mode from §4 of the doc when one clearly applies,
  for example a base-plus-variable energy payer whose ratio is understated.

Close with the manual checks from §6 of the doc: confirm the declaration in a
press release, confirm the distribution is cash rather than in kind, look at the
announcement-day price and volume reaction on the Candles page (the screen
cannot see declaration dates), and remember that entitlement requires holding
through the ex-date open.

Keep it to the table plus the per-row notes. Do not recommend a trade.
