# AfterLaunch — Solana Launchpad Survival Index

*Most Solana tokens die in a week. We track exactly how many, how fast, and where.*

**Live demo:** https://wandicavtiaa-eng.github.io/afterlaunch/ — updated daily from the CoinGecko API.

Every day, thousands of tokens are born on Solana launchpads (Pump.fun,
LetsBonk, Moonshot, …). Price dashboards only show the tokens that are hot
*right now* — pure survivorship bias. **AfterLaunch follows entire launch
cohorts from day zero** and answers: what share of a launchpad's tokens are
still alive after 7 and 30 days, and which launchpad's tokens last longest?

A token counts as **alive** on a day when its pool holds at least
**$1,000 of liquidity** *and* it recorded **at least one trade** that day.
The definition is shown on the site itself, so every number can be audited.

## What it shows

- **Survival leaderboard** per launchpad: cohort size, % alive at day 7 and
  day 30, and **liquidity half-life** (days until the cohort's median
  liquidity falls to half of its launch-day median).
- **Survival curves** (days 0–30) per launchpad.
- **Per-token drill-down**: daily liquidity since launch, alive/dead status,
  day of death, link to the token on Solscan.

## Run it

Python 3.12, no third-party dependencies (collector is stdlib-only), and any
static file server for the site.

```bash
# 1. (Live data) copy the env template and paste your CoinGecko Pro API key
cp .env.example .env

# 2a. Live mode — pull from the CoinGecko API and build a snapshot
python3 collect.py

# 2b. …or sample mode — no key needed, builds a snapshot from the bundled
#     sample cohort (sample_input.json) so the whole pipeline runs offline
python3 collect.py --sample

# 3. Serve the site
python3 -m http.server 8000 --directory site
# open http://localhost:8000
```

`collect.py` writes `data/latest.json` (plus a dated copy under
`data/snapshots/`) and mirrors it to `site/data/latest.json`, which the page
renders. In live mode the collector also keeps `data/live_history.json`, so
each daily run appends one observation per tracked pool and true 7/30-day
cohort history accrues over time. The liveness threshold can be changed with
`--threshold <usd>`.

## How CoinGecko API is used

CoinGecko data is the core of the product, via the **Pro API**
(`https://pro-api.coingecko.com/api/v3`, header `x-cg-pro-api-key`):

| Endpoint | Used for |
|---|---|
| `GET /onchain/pools/megafilter?networks=solana` (sorted by `pool_created_at_desc`, pages 1–5) | Cohort intake — the newest Solana pools, i.e. tokens at birth; each pool's dex relationship identifies its launchpad |
| `GET /onchain/networks/solana/pools/multi/{addresses}` (batches of 30; single-pool `GET …/pools/{address}` as fallback) | Daily re-observation — every tracked token aged 1–30 days is re-fetched so survival curves get real day-7/day-30 readings, not just launch-day ones |
| `GET /onchain/networks/solana/tokens/{address}/info` | Token metadata; its GeckoTerminal category ids identify the launchpad for tokens born on shared bonding-curve infrastructure (e.g. Meteora DBC) |

From those responses the collector derives, per token and day: pool
liquidity and trade count — the two inputs of the survival definition — and
then aggregates survival rates, curves, and liquidity half-life per
launchpad. Every page carries the attribution **“Data by CoinGecko API”**.

## How Solana is used

AfterLaunch is built entirely on **Solana on-chain data**: the pools are
Solana DEX pools, the tokens are Solana tokens born on Solana launchpads,
and liquidity/trades are on-chain activity read through CoinGecko's Solana
onchain endpoints (network id `solana`). Each token in the drill-down links
to its page on Solscan, a Solana explorer. No wallet interaction is needed
for a read-only research tool, so none is forced.

## Built during the hackathon

This project was **written from scratch during the CoinGecko × Superteam
“Long Tail” hackathon period (1–15 Dec 2026)** — the initial framework
(collector, survival metrics, static site) was built on 4 Dec 2026, with
live-API integration and the weekly Survival Report generator following in
the same period. It is not based on any pre-existing project or Builder Kit
recipe.

## Layout

```
collect.py            collector + survival metrics (stdlib only)
sample_input.json     bundled sample cohort (raw, API-shaped) for --sample
.env.example          API key template (never commit a real .env)
data/                 snapshots written by collect.py (latest.json, snapshots/)
index.html            dashboard entry served at the site root
site/                 static site assets (index.html, app.js, style.css, data/)
screenshots/          dashboard screenshots
```

## Screenshots

![AfterLaunch dashboard — survival leaderboard and curves](screenshots/dashboard.svg)

![Token table — alive/dead status per token](screenshots/tokens.svg)

![Per-token drill-down — daily liquidity since launch](screenshots/token-drilldown.svg)
