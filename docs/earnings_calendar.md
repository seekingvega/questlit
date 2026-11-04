# Earnings calendar (TradingView scanner)

`scripts/tv_earnings_calendar.py` — run as a module:
`uv run python -m scripts.tv_earnings_calendar`. Two modes:

- **Calendar**: who reports in a window, per market (`--country ca|us|hk`).
- **Held positions** (`--positions-csv`): which of *your* positions report in
  the next few sessions, next to their stop cushion. Backs step 6 of
  `/pre-open-checks`.
- **Open entry orders** (`--orders-csv`): which resting buy limits sit in front
  of a report, next to their distance below price. Backs step 7. See §4b.

Everything below was measured against the live scanner on 2026-11-03/04.
Read it before probing the API again.

## 1. Field decode

TradingView's earnings calendar page is fed by the same
`POST https://scanner.tradingview.com/{market}/scan` endpoint as the dividend
calendar. Two families, queried separately and merged:

| Family | Date field (filtered on) | Time field | Status field |
|---|---|---|---|
| upcoming | `earnings_release_next_date` | `earnings_release_next_time` | `earnings_publication_type_next_fq` |
| reported | `earnings_release_date` | `earnings_release_time` | `earnings_publication_type_fq` |

**Time code** (`*_time`): `-1` before the open, `1` after the close, `0` not
given. A `0` row's timestamp is a 12:00 UTC placeholder.

**Publication type**, from its correlation with the time code and the horizon:

| Code | Meaning | Evidence |
|---|---|---|
| `10` | **estimated** date, time unknown | always time `0`; 707 of 825 US rows 30–90 days out |
| `11` | confirmed, before open | always time `-1` |
| `12` | confirmed, after close | always time `1` |
| `13` | confirmed date, no time | time `0` |
| `21` / `22` | reported (before open / after close) | seen on last-report rows |

An estimated date can move. The script carries it as `status = estimated` and
the held mode flags it `date-estimated`.

**Estimates and actuals**: `earnings_per_share_forecast_next_fq`,
`revenue_forecast_next_fq` (upcoming). For half-year reporters (most of Hong
Kong) the `_fq` forecast can be null, so the script falls back to
`earnings_per_share_forecast_next_fh` / `revenue_forecast_next_fh`. Last report:
`earnings_per_share_fq`, `earnings_per_share_forecast_fq`,
`eps_surprise_percent_fq`, `revenue_fq`, `revenue_forecast_fq`,
`revenue_surprise_percent_fq`.

**Trap: `earnings_release_next_calendar_date` is not a release date.** It is
the fiscal **period end**: 2026-09-30 on 1,091 of 1,093 Canadian rows. The
script outputs it as `period_end`.

## 2. Dates are local, not UTC

The timestamps carry a time of day, and the time code is relative to the
listing's own market. A Hong Kong before-open report is stamped **21:00 UTC on
the previous UTC day** (05:00 HKT). Read in UTC, every HK before-open report
lands a day early. The script converts every timestamp in the exchange's zone
(`MARKET_TZ`: `America/Toronto`, `America/New_York`, `Asia/Hong_Kong`). The
query window is built the same way (`local_window`).

The dividend calendar's `_to_date` reads UTC. That is fine there because
ex-dates are midnight-stamped. Don't reuse it here.

`gap_session` is the first session whose open can gap on the news. A
before-open report gaps on the report date. An after-close report gaps on the
next weekday. An unknown time takes the report date, the earliest the risk can
land. **Exchange holidays are not modelled**, so a report on the eve of a
holiday reads one session early.

## 3. Per-market universe (`MARKET_DEFAULTS`)

| | Raw rows / 14 days | Default filter | Why |
|---|---|---|---|
| Canada | 1,093 (TSX 513, **NEO 506**, TSXV 63, CSE 11) | dedupe by ticker preferring TSX; mcap ≥ 500M | NEO cross-lists most TSX names, so every report would appear twice. Reuses `dedupe_listings` from the fund screen. |
| US | 3,133 (**OTC 931**, NASDAQ 1,299, NYSE 799, AMEX 104) | exchanges `NYSE,NASDAQ,AMEX`; mcap ≥ 2B | OTC rows are foreign ordinaries (e.g. TOYOF next to NYSE:TM) |
| Hong Kong | 31 | `--currency HKD`; mcap ≥ 5B HKD | dual counters (`80388` in CNY beside `388`) repeat the issuer |

**Preferred shares are dropped server-side in every market**
(`typespecs has_none_of ["preferred"]`). They come back as `type == "stock"`,
carry the parent's report date and market cap, and are 211 of 702 Canadian rows
in a 7-day window, so a `type` filter cannot catch them. `--include-preferred`
keeps them.

Canada also lists a handful of US-company **CDRs** (`type == "dr"`: QCOM, APPS,
COHR on TSX). They report on the US parent's schedule and stay in by default.
`--stocks-only` removes them along with funds and ADRs.

**Hong Kong is sparse outside March and August.** Most HK issuers report
half-yearly, so a quiet November calendar (31 rows in 14 days) is expected. It
does not mean the scan broke.

`market_cap_basic` is in the listing's reporting currency, so the floors are
rough per-market heuristics, not a cross-market yardstick. `--min-market-cap 0`
disables them.

## 4. Held-position mode

```
uv run python -m scripts.position_risk --format csv --all > risk.csv   # once
uv run python -m scripts.tv_earnings_calendar --positions-csv risk.csv --days-ahead 7 --format csv
```

- **No Questrade calls.** It reads the CSV that `position_risk` already
  printed, so the rate-limit rules in `CLAUDE.md` are untouched.
- Markets come from the held tickers: `.TO/.VN/.CN/.NE` → Canada, a bare ticker
  → US. Hong Kong is not covered because Questrade holds no HK securities.
- The window starts **one session back**, using both families, so an
  after-close report from yesterday (which gaps at today's open) is still
  caught. Gaps already in the price are dropped.
- The join key is `to_questrade_symbol(tv_symbol)`, tried against
  `calendar_key_candidates(position)`, so a `.TO` holding matches a `NEO:`
  calendar row and vice versa. Non-NEO rows win a tie.
- **No floors, no `--stocks-only`.** The book is mostly funds, and a lookup
  of what you hold must not be screened.

### Flags

| Flag | Meaning |
|---|---|
| `gaps-this-session` | the next open trades on the report: before-open today, or after-close yesterday |
| `gaps-next-session` | one session out (e.g. after-close today) |
| `reports-soon` | two or more sessions out |
| `stop-in-gap-range` | `stop_atr ≤ --gap-atr` (default 2.0); includes a stop already breached |
| `no-stop` | no StopLimit, so nothing to trigger, but the gap is still unhedged |
| `no-data` | a stop exists but position-risk had no ATR |
| `date-estimated` | publication type 10, so the date may move |
| `time-unknown` | before/after not given; `gap_session` assumes the earlier |

**Why a StopLimit matters here.** An earnings gap can open straight through
both the stop and the limit, and the order then rests unfilled below the
market. A stop protects against drift, not against a gap.

**`--gap-atr 2.0` is a heuristic, not a measured earnings move.** The script
does not yet compute each name's historical earnings-day reaction. Treat the
flag as "inside the range where a normal earnings gap can reach," not as
"will trigger."

`stop_atr` and `atr` are position-risk's (13-period simple), never the
calendar's 14-day ATR. This is the same rule as the ex-dividend join in
`/pre-open-checks`.

## 4b. Open entry orders

```
uv run python -m scripts.open_orders_exdiv --all --format csv --links > entries.csv   # once
uv run python -m scripts.tv_earnings_calendar --orders-csv entries.csv --days-ahead 7 --format csv
```

The mirror of §4, as `open_orders_exdiv` is the mirror of the held
ex-dividend check. **A buy limit below the market gets filled by an earnings
gap down**, so you buy at the open right after bad news, at a price set before
it. A gap up can't fill a buy limit, so only the downside is measured.

- **The input is the whole `--all` file**, not the `ex-soon` subset that step 5
  shows. An entry with no dividend coming can still sit in front of a report.
- Scope is inherited from `open_orders_exdiv`: buy-limit entries only (plain
  bids and bracket entry legs), with accounts enumerated from `get_accounts()`
  so an account holding nothing (the FHSA) is included, and order chains
  collapsed before dead states are dropped. No change to that script was
  needed.
- Covers **Canada and US**, unlike the Canada-only ex-dividend version.
- `gap_atr` = `(close − limit) / atr` comes straight from the CSV (Questrade
  candles, 13-period simple ATR). It is recomputed from `close`/`limit`/`atr`
  only when the cell is blank.
- Same join (`_index_calendar` / `_match`), same one-session-back window and
  same timing flags (`timing_flags`) as held mode.

| Cushion flag | Rule |
|---|---|
| `marketable` | `gap_atr ≤ 0`: the limit is at or above the last close, so it fills at the open whatever the report says |
| `limit-in-gap-range` | `0 < gap_atr ≤ --gap-atr` (default 2.0): an ordinary earnings gap down reaches it |
| `no-data` | the order had no candles, so there is no `gap_atr` |

Rows sort soonest first, then threatened, then the nearest limit.

First live run, 2026-11-04: 8 entry orders, 4 with a report inside 7 days
(CNQ and RUS gapping Nov 5, KPT and BDT the week after), none within 2 ATR.
SHOP.TO, whose limit was closest at 2.04 ATR, reported **before the open on
Nov 3**. That gap is already in the price, so the row is correctly absent:
`_index_calendar` drops gap sessions before today.

## 5. Not built

- Historical earnings-day move per name (would replace the fixed `--gap-atr`).
- Holiday calendars per exchange.
- A Streamlit page.
