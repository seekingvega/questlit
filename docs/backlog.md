# Backlog

Engineering improvements noted during use and deliberately deferred. Each entry
records what was observed, what was ruled out, and what the fix should be, so a
future session can pick it up without rediscovering the evidence.

---

## Questrade client: retry on `429 Too Many Requests`

**Status:** not started · **Surfaced:** 2026-10-29 · **Where:** `questlit/questrade.py`, `QuestradeClient._get`

### What happened

`/pre-open-checks` launched its three Questrade-backed steps in parallel
(`position_risk`, `position_risk --all`, `open_orders_exdiv` — each fanning
positions/orders/candles across four accounts). Questrade answered
`429 Too Many Requests`, and for the rest of the morning **the second of any two
back-to-back account-scoped calls 429'd**, on every script, on every attempt:

- `GET /v1/accounts` → 200
- `GET /v1/accounts/26424023/positions` → 200
- `GET /v1/accounts/51406711/positions` → **429**, immediately after

The same four calls spaced **≥ 1 s apart** returned 200 every time. So the
per-second allowance had collapsed to roughly one account call, and the scripts
— which make their calls with no gap — could not get past the second account.

### What it was not

- **Not the hourly bucket.** `X-RateLimit-Remaining` read **3,581** at 06:20 and
  **3,595** at 08:00 against a ceiling of about **3,600/hour** on this token —
  nearly untouched both times. (It is not 30,000; reading it as 30,000 produced
  a wrong theory that a long-running Streamlit instance had consumed ~26k calls.
  It hadn't.)
- **Not lifted by the hourly reset.** Silence until `X-RateLimit-Reset` passed,
  then one clean run → 429 on the first account-scoped call. It is a different
  mechanism from the hourly bucket, most likely an adaptive penalty after the
  parallel burst.
- **Not fixed by retrying.** Every retry re-armed it. The only thing that ever
  worked was spacing.

### A second trap found alongside

`~/.questlit/token.json` is shared by every process. A Questrade refresh
invalidates the previous access token, so a 20-day-old Streamlit instance on
:8501 and the CLI scripts were refreshing over each other — that is the source
of the stray `401`s seen the same morning. `_get` already retries once on 401,
which masks this most of the time; it is still worth knowing when two things
run at once.

### Proposed change

In `_get`, on `429`:

1. Sleep `Retry-After` seconds if the header is present, else back off
   `1 → 2 → 4 → 8 s`.
2. Retry, up to 4 times. Re-raise on the last failure; leave every other status
   code's handling exactly as it is (the 401 refresh-and-retry stays).
3. Log each wait at `debug` so a throttled run is visible but not noisy.

Test it like `tests/test_questrade.py::test_get_retries_once_on_401` — mock
`requests.get` with a `429 → 200` sequence (and a `429 ×5` sequence that must
raise), patch `time.sleep` so the test stays instant, assert the call count.

A one-second inter-account delay in `get_all_positions` and in the order loops
would also work and is simpler, but it slows every run to pay for a rare
condition; the backoff only costs time when Questrade is actually pushing back.

### Until then

Documented in `.claude/skills/pre-open-checks/SKILL.md` and CLAUDE.md: run the
Questrade-backed steps **sequentially**, derive step 1 from a single
`position_risk --all` run, never retry a 429 in a loop, and if one hits, probe
**every** account at 1 req/s before trying again — the penalty is per account.
