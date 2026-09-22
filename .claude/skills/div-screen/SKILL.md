---
name: div-screen
description: "Screen an ex-dividend calendar for special dividends that are large relative to the stock's daily range, in Canada (TSX/TSXV/CSE/NEO) or Hong Kong (HKEX). Use when the user wants to hunt for special dividends, run the weekly dividend screen, check the ex-dividend calendar for opportunities, or invokes /div-screen. Always asks which market first, then runs only that branch, because the two use different thresholds and a different special-dividend rule."
---

Screen an ex-dividend calendar for **dividends that are large relative to the
stock's daily range and out of rhythm with the regular payout** — the setup
documented in `docs/special_dividend_screen.md`. Read that doc if you need the
reasoning behind the thresholds; it is the source of truth for this skill.
§7 covers the Hong Kong branch specifically.

## Preflight — always ask which market

Before running anything, ask with `AskUserQuestion`:

> **Which market?** — options: **Canada** (TSX/TSXV/CSE/NEO) and
> **Hong Kong** (HKEX).

Ask even when it seems obvious. The two branches use different thresholds and a
different special-dividend rule, and silently defaulting to Canada has been the
failure mode worth guarding against. The only time you may skip the question is
when the invocation already names a market explicitly (`/div-screen hk`).

Then run **only** the branch for the chosen market.

---

## Branch A — Canada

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
- The default `--dps-basis auto` is correct here: 77% of Canadian payers are
  quarterly, so `dps_fq` is a genuine one-cheque run rate.
- If the result is empty, retry once with `--min-div-atr 1.0` and say that the
  threshold was relaxed.

`div/atr ≥ 1.5` does the narrowing in Canada — it yields roughly one candidate a
week — so **present every surviving row**, with the flagged ones sorted first.

Table columns:

`symbol` · `description` · `ex_date` · `payment_date` · `dividend_amount` ·
`div/atr` · `div/dps_fq` · `div/dps_fy` · `special` · `avg_dollar_traded_10d` ·
`qt_symbol` · `candles_link`

---

## Branch B — Hong Kong

```
uv run python scripts/tv_dividend_calendar.py --country hk --days-ahead 14 \
  --stocks-only --currency HKD \
  --dps-basis fy --fy-mult 1.5 \
  --min-dollar-traded 60000 --min-atr-pct 0 --min-div-atr 3.0 \
  --sorted --links --link-target tv --format csv
```

Every difference from Branch A is load-bearing. Do not port Canadian flags over:

- **`--currency HKD` is a correctness filter, not a preference.** HKEX dual
  counters quote the dividend in HKD but `close`/`atr` in the counter's own
  currency, so `div/atr` comes back inflated by the FX rate — the same ETF read
  2.39 on its HKD counter and 7.79 on its USD counter. Without this filter the
  USD counters own the top of a `--sorted` ranking.
  **Do not replace it with a symbol-pattern exclusion.** RMB counters are
  `8xxxx` and USD counters are `9xxx`, but `9988` is Alibaba's ordinary HKD
  listing, so a `9\d{3}` pattern would drop a real name.
- **`--dps-basis fy` is required.** Hong Kong companies report half-yearly, so
  `dps_fq` holds a single cheque; the routinely unequal interim/final pair then
  trips the default `--fq-mult 2.0` on every ordinary final dividend. The
  fingerprint of the bug: flags cluster in May–June, which is final-dividend
  season, not a special-dividend distribution. `--fy-mult 1.5` (above the
  Canadian 1.2) is set because Hong Kong normal cheques sit much closer to the
  line — median `amount/dps_fy` is 0.83 there against 0.25 in Canada.
- `--exclude .PR.,.PF.` is omitted because it is a no-op: HKEX tickers are
  numeric.
- `--link-target tv` is required. Questrade resolves **no** Hong Kong ticker in
  any spelling, so `candles_link` would be dead and a bare numeric `qt_symbol`
  false-matches unrelated index codes. The branch emits `tv_link` instead and
  omits `qt_symbol` entirely.
- `--min-dollar-traded 60000` is the HKD equivalent of the Canadian 10k CAD
  floor. The column is raw local currency; nothing FX-normalises it.
- `--min-div-atr 3.0` rather than 1.5, because a semi-annual cheque is roughly
  twice a quarterly one and so carries a structurally higher `div/atr`. At 1.5
  the filter stopped discriminating — a test window returned 14 rows of which 13
  were ordinary dividends.

**Lead with the rows flagged `yes` or `unknown`.** Unlike Canada, `div/atr` is
not a sufficient narrowing filter in Hong Kong, so the flag has to carry more of
the weight. List the `no` rows underneath, compactly, as context only — and say
plainly that they are regular dividends that merely clear the size test.

Table columns:

`symbol` · `description` · `ex_date` · `payment_date` · `dividend_amount` ·
`div/atr` · `div/dps_fq` · `div/dps_fy` · `special` · `avg_dollar_traded_10d` ·
`tv_link`

If the result is empty, retry once with `--min-div-atr 2.0` and say that the
threshold was relaxed.

---

## Both branches — interpretation

Present the surviving rows as a markdown table (columns per branch above),
flagged rows first. Then, for every row flagged `yes` or `unknown`, add a short
line of interpretation:

- `dps_fq` empty means the company reported no dividend last quarter, so the
  flag came from the annual figure. Say whether that points to an annual or
  semi-annual payer, or a newly initiated dividend. *(Canada branch — on the
  Hong Kong branch the annual figure is always what was used.)*
- `special == unknown` means no DPS run rate is on record at all. Call it out as
  needing a manual check rather than presenting it as a find.
- Note any row whose `avg_dollar_traded_10d` is within about 2x of the branch's
  floor. Volume swells around a special and fades afterwards, so these are
  borderline for position sizing.
- Mention the relevant failure mode from §4 of the doc when one clearly applies,
  for example a base-plus-variable energy payer whose ratio is understated.
- On the Hong Kong branch, add the §7 caveats: check whether the payment is a
  **scrip dividend** with a cash option rather than straight cash, and remember
  that `div/dps_fy` near 1.0 may just mean the fiscal-year figure is stale
  rather than that the cheque is outsized.

Close with the manual checks from §6 of the doc: confirm the declaration in a
press release, confirm the distribution is cash rather than in kind, look at the
announcement-day price and volume reaction (Canada: the Candles page deep link;
Hong Kong: the TradingView link, since Questrade has no data for these names),
and remember that entitlement requires holding through the ex-date open.

Keep it to the table plus the per-row notes. Do not recommend a trade.
