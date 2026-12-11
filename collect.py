#!/usr/bin/env python3
"""AfterLaunch — Solana Launchpad Survival Index: data collector.

Pulls Solana launchpad cohort data from the CoinGecko API (Pro), computes
survival metrics, and writes a JSON snapshot the static site renders.

Modes:
  python3 collect.py            Live mode — needs COINGECKO_API_KEY in .env
  python3 collect.py --sample   Sample mode — uses local sample_input.json,
                                no API key needed (for judges / offline demo).

Stdlib only. No third-party dependencies.
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
API_BASE = "https://pro-api.coingecko.com/api/v3"
NETWORK = "solana"
LAUNCHPADS = ["Pump.fun", "LetsBonk", "Moonshot"]
MAX_DAY = 30  # survival curves are computed for days 0..30 after launch


# --------------------------------------------------------------------------- #
# Config
# --------------------------------------------------------------------------- #
def load_env() -> dict:
    """Minimal .env reader (KEY=VALUE lines). Real environment wins."""
    env = {}
    env_file = ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    for k, v in os.environ.items():
        env[k] = v
    return env


# --------------------------------------------------------------------------- #
# CoinGecko API client (live mode)
# --------------------------------------------------------------------------- #
class CoinGeckoClient:
    """Thin stdlib client for the CoinGecko Pro API onchain endpoints."""

    def __init__(self, api_key: str):
        self.api_key = api_key

    def get(self, path: str, params: dict | None = None) -> dict:
        url = f"{API_BASE}{path}"
        if params:
            qs = "&".join(f"{k}={v}" for k, v in params.items())
            url = f"{url}?{qs}"
        req = urllib.request.Request(
            url,
            headers={"x-cg-pro-api-key": self.api_key, "accept": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def megafilter_pools(self, page: int = 1) -> dict:
        """Newest Solana pools — the cohort intake (Analyst-exclusive).

        Verified live 2026-12-04: the working route is
        /onchain/pools/megafilter with the PLURAL `networks` param —
        the nested /networks/{n}/pools/megafilter path returns 404 and
        the singular `network` param is silently ignored.
        """
        return self.get(
            "/onchain/pools/megafilter",
            {"networks": NETWORK, "sort": "pool_created_at_desc", "page": page},
        )

    def pool_ohlcv_day(self, pool_address: str) -> dict:
        """Daily OHLCV history for one pool since creation."""
        return self.get(
            f"/onchain/networks/{NETWORK}/pools/{pool_address}/ohlcv/day",
            {"aggregate": 1},
        )

    def pools_multi(self, pool_addresses: list[str]) -> dict:
        """Current state of several pools at once (comma-separated, <=30).

        Used to re-observe tracked cohort tokens on later days — without
        this, only launch-day (day 0) observations would ever exist and
        day-7/day-30 survival could never be computed.
        """
        return self.get(
            f"/onchain/networks/{NETWORK}/pools/multi/{','.join(pool_addresses)}"
        )

    def pool(self, pool_address: str) -> dict:
        """Current state of one pool (fallback if the multi route fails)."""
        return self.get(f"/onchain/networks/{NETWORK}/pools/{pool_address}")

    def token_info(self, token_address: str) -> dict:
        return self.get(f"/onchain/networks/{NETWORK}/tokens/{token_address}/info")


def fetch_live(api_key: str) -> dict:
    """Build a raw cohort dataset from the live API.

    Returns the same shape as sample_input.json: {snapshot_date, network,
    tokens: [{token_address, pool_address, symbol, name, launchpad,
    launch_date, daily: [{day, liquidity_usd, trades}]}]}.

    Note: full 30-day cohort history accrues as this collector runs daily;
    each run appends today's observation for every tracked pool.
    """
    client = CoinGeckoClient(api_key)
    today = date.today().isoformat()
    history_path = ROOT / "data" / "live_history.json"
    history = {}
    if history_path.exists():
        history = json.loads(history_path.read_text())

    # Launchpad identity comes from the pool's dex relationship; bonding-curve
    # infra dexes (meteora-dbc) are shared by several launchpads, so for those
    # we fall back to the token's GeckoTerminal category ids.
    DEX_TO_LAUNCHPAD = {
        "pump-fun": "Pump.fun",
        "letsbonk": "LetsBonk",
        "moonshot": "Moonshot",
    }
    CATEGORY_TO_LAUNCHPAD = {
        "pump-fun": "Pump.fun",
        "letsbonk": "LetsBonk",
        "moonshot": "Moonshot",
    }
    info_cache: dict[str, dict] = {}

    def launchpad_for(item: dict, token_address: str) -> str | None:
        rel = item.get("relationships", {})
        dex_id = (rel.get("dex", {}).get("data") or {}).get("id", "")
        if dex_id in DEX_TO_LAUNCHPAD:
            return DEX_TO_LAUNCHPAD[dex_id]
        if token_address not in info_cache:
            try:
                info_cache[token_address] = (
                    client.token_info(token_address).get("data", {}).get("attributes", {})
                )
            except Exception:
                info_cache[token_address] = {}
        for cat in info_cache[token_address].get("gt_category_ids") or []:
            if cat in CATEGORY_TO_LAUNCHPAD:
                return CATEGORY_TO_LAUNCHPAD[cat]
        return None  # not a launchpad we track (yet)

    tokens = []
    seen_tokens = set()
    for page in range(1, 6):  # 5 pages x 20 pools = newest 100 Solana pools
        pools = client.megafilter_pools(page=page)
        for item in pools.get("data", []):
            attrs = item.get("attributes", {})
            pool_address = attrs.get("address", "")
            rel = item.get("relationships", {})
            token_address = (
                (rel.get("base_token", {}).get("data") or {}).get("id", "").replace("solana_", "")
            )
            if not token_address or token_address in seen_tokens:
                continue
            created = (attrs.get("pool_created_at") or "")[:10]
            launchpad = launchpad_for(item, token_address)
            if launchpad is None:
                continue
            seen_tokens.add(token_address)
            info = info_cache.get(token_address, {})
            symbol = info.get("symbol") or (attrs.get("name", "?").split(" / ")[0])
            name = info.get("name") or attrs.get("name", "?")
            reserve = float(attrs.get("reserve_in_usd") or 0)
            trades = int((attrs.get("transactions", {}).get("h24", {}) or {}).get("buys", 0)) + int(
                (attrs.get("transactions", {}).get("h24", {}) or {}).get("sells", 0)
            )
            key = token_address
            series = history.get(key, {"launch_date": created, "daily": []})
            # Persist identity so later runs can re-observe this token even
            # after it falls out of the newest-pools intake.
            series.update(
                {
                    "pool_address": pool_address,
                    "symbol": symbol,
                    "name": name,
                    "launchpad": launchpad,
                }
            )
            launch_day = date.fromisoformat(series["launch_date"])
            day_index = (date.today() - launch_day).days
            if not series["daily"] or series["daily"][-1]["day"] != day_index:
                series["daily"].append(
                    {"day": day_index, "liquidity_usd": reserve, "trades": trades}
                )
            history[key] = series
            seen_tokens.add(key)

    # --- Re-observe tracked cohorts -------------------------------------
    # Intake above only sees the newest pools, so without this step every
    # token would keep exactly one (day-0) observation forever. Re-fetch
    # the current pool state for every tracked token aged 1..MAX_DAY that
    # was not already observed today, oldest cohorts first (their day-7
    # readings are the most valuable). Failures here are non-fatal: the
    # snapshot is still written from whatever was observed.
    def pool_state(attrs: dict) -> tuple[float, int]:
        reserve = float(attrs.get("reserve_in_usd") or 0)
        h24 = (attrs.get("transactions", {}) or {}).get("h24", {}) or {}
        trades = int(h24.get("buys", 0)) + int(h24.get("sells", 0))
        return reserve, trades

    pending = []
    for key, series in history.items():
        if key in seen_tokens or not series.get("pool_address"):
            continue
        age = (date.today() - date.fromisoformat(series["launch_date"])).days
        if 1 <= age <= MAX_DAY and not any(r["day"] == age for r in series["daily"]):
            pending.append((series["launch_date"], key, age))
    pending.sort()

    observed = 0
    for start in range(0, len(pending), 30):
        batch = pending[start : start + 30]
        by_pool = {history[key]["pool_address"]: (key, age) for _, key, age in batch}
        states: dict[str, dict] = {}
        route_failed = False
        try:
            resp = client.pools_multi(list(by_pool))
            for item in resp.get("data", []) or []:
                attrs = item.get("attributes", {}) or {}
                if attrs.get("address") in by_pool:
                    states[attrs["address"]] = attrs
        except Exception as exc:  # multi route unavailable -> single-pool fallback
            route_failed = True
            print(f"warning: pools/multi failed ({type(exc).__name__}); "
                  "falling back to single-pool reads", file=sys.stderr)
            failures = 0
            for pool_address in by_pool:
                try:
                    item = client.pool(pool_address).get("data", {}) or {}
                    attrs = item.get("attributes", {}) or {}
                    if attrs:
                        states[pool_address] = attrs
                    failures = 0
                except Exception:
                    failures += 1
                    if failures >= 3:
                        print("warning: single-pool reads failing; "
                              "keeping partial re-observations", file=sys.stderr)
                        break
        if route_failed and not states:
            # Both routes failed for a whole batch: the endpoint is down or
            # unreachable. Stop here instead of hammering it batch by batch;
            # tomorrow's run re-observes at the next age.
            print("warning: re-observation unavailable this run; "
                  "snapshot uses intake + prior observations", file=sys.stderr)
            break
        for pool_address, attrs in states.items():
            key, age = by_pool[pool_address]
            reserve, trades = pool_state(attrs)
            history[key]["daily"].append(
                {"day": age, "liquidity_usd": reserve, "trades": trades}
            )
            history[key]["daily"].sort(key=lambda r: r["day"])
            observed += 1
    if pending:
        print(f"re-observed {observed}/{len(pending)} tracked cohort tokens")

    # Snapshot = every tracked token still inside the 30-day window, not
    # just today's intake, so survival curves span all cohorts.
    for key, series in history.items():
        age = (date.today() - date.fromisoformat(series["launch_date"])).days
        if age > MAX_DAY or not series.get("launchpad"):
            continue
        tokens.append(
            {
                "token_address": key,
                "pool_address": series.get("pool_address", ""),
                "symbol": series.get("symbol", "?"),
                "name": series.get("name", "?"),
                "launchpad": series["launchpad"],
                "launch_date": series["launch_date"],
                "daily": series["daily"],
                "observed_today": any(r["day"] == age for r in series["daily"]),
            }
        )
    history_path.parent.mkdir(parents=True, exist_ok=True)
    history_path.write_text(json.dumps(history, indent=1))
    return {"snapshot_date": today, "network": NETWORK, "tokens": tokens}


# --------------------------------------------------------------------------- #
# Survival metrics
# --------------------------------------------------------------------------- #
def is_alive(day_rec: dict, threshold: float) -> bool:
    """A token is alive on a day if its pool holds at least `threshold` USD
    of liquidity AND it traded at least once that day."""
    return day_rec["liquidity_usd"] >= threshold and day_rec["trades"] > 0


def compute_snapshot(raw: dict, threshold: float, mode: str) -> dict:
    tokens_out = []
    by_pad: dict[str, list[dict]] = {}
    for t in raw["tokens"]:
        daily = sorted(t["daily"], key=lambda r: r["day"])
        # death day = first day of the final dead streak (never recovered after)
        death_day = None
        for rec in reversed(daily):
            if is_alive(rec, threshold):
                break
            death_day = rec["day"]
        if daily and is_alive(daily[-1], threshold):
            death_day = None
        last = daily[-1] if daily else {"liquidity_usd": 0, "trades": 0, "day": 0}
        # A token not re-observed today has unknown current status; never
        # present its last (stale) reading as "alive now".
        observed_today = t.get("observed_today", True)
        entry = {
            "token_address": t["token_address"],
            "pool_address": t.get("pool_address", ""),
            "symbol": t["symbol"],
            "name": t["name"],
            "launchpad": t["launchpad"],
            "launch_date": t["launch_date"],
            "age_days": last["day"],
            "alive_now": bool(observed_today and is_alive(last, threshold)),
            "observed_today": bool(observed_today),
            "death_day": death_day if observed_today else None,
            "liquidity_now_usd": last["liquidity_usd"],
            "trades_24h": last["trades"],
            "daily": daily,
            "explorer_url": f"https://solscan.io/token/{t['token_address']}",
        }
        tokens_out.append(entry)
        by_pad.setdefault(t["launchpad"], []).append(entry)

    pads_out = []
    # Pads are whatever the data actually contains (live mode discovers them
    # from dex/category ids); LAUNCHPADS only sets the preferred order.
    pad_order = [p for p in LAUNCHPADS if p in by_pad] + sorted(
        p for p in by_pad if p not in LAUNCHPADS
    )
    for pad in pad_order:
        cohort = by_pad.get(pad, [])
        if not cohort:
            continue
        curve = []
        for d in range(0, MAX_DAY + 1):
            # A token counts for day d only if it has an observation that day
            # (live history can have gaps if the collector skipped a day).
            reached = []
            for t in cohort:
                rec = next((r for r in t["daily"] if r["day"] == d), None)
                if rec is not None:
                    reached.append((t, rec))
            if not reached:
                curve.append({"day": d, "survival_pct": None, "median_liquidity_usd": None, "n": 0})
                continue
            alive_n = sum(1 for _, rec in reached if is_alive(rec, threshold))
            med = statistics.median(rec["liquidity_usd"] for _, rec in reached)
            curve.append(
                {
                    "day": d,
                    "survival_pct": round(100.0 * alive_n / len(reached), 1),
                    "median_liquidity_usd": round(med, 2),
                    "n": len(reached),
                }
            )

        def rate(day: int):
            row = curve[day]
            return row["survival_pct"]

        half_life = None
        med0 = curve[0]["median_liquidity_usd"]
        if med0:
            for row in curve[1:]:
                if row["median_liquidity_usd"] is not None and row["median_liquidity_usd"] <= med0 / 2:
                    half_life = row["day"]
                    break
        pads_out.append(
            {
                "launchpad": pad,
                "cohort_size": len(cohort),
                "alive_now": sum(1 for t in cohort if t["alive_now"]),
                "survival_day7_pct": rate(7),
                "survival_day30_pct": rate(30),
                "liquidity_half_life_days": half_life,
                "curve": curve,
            }
        )

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "snapshot_date": raw["snapshot_date"],
        "network": raw.get("network", NETWORK),
        "mode": mode,
        "definition": {
            "alive": f"pool liquidity >= ${threshold:,.0f} AND at least 1 trade in the day",
            "liquidity_threshold_usd": threshold,
            "half_life": "first day the cohort's median liquidity falls to <= 50% of its launch-day median",
        },
        "launchpads": pads_out,
        "tokens": sorted(tokens_out, key=lambda t: (t["launchpad"], -t["liquidity_now_usd"])),
        "attribution": "Data by CoinGecko API",
    }


# --------------------------------------------------------------------------- #
def main() -> int:
    ap = argparse.ArgumentParser(description="AfterLaunch cohort collector")
    ap.add_argument("--sample", action="store_true", help="use local sample_input.json (no API key)")
    ap.add_argument("--threshold", type=float, default=1000.0, help="min liquidity USD for 'alive'")
    args = ap.parse_args()

    if args.sample:
        raw = json.loads((ROOT / "sample_input.json").read_text())
        mode = "sample"
    else:
        env = load_env()
        key = env.get("COINGECKO_API_KEY", "").strip()
        if not key:
            print(
                "ERROR: COINGECKO_API_KEY not set. Copy .env.example to .env and fill it in,\n"
                "or run with --sample to build a snapshot from local sample data.",
                file=sys.stderr,
            )
            return 2
        raw = fetch_live(key)
        mode = "live"

    snap = compute_snapshot(raw, args.threshold, mode)

    data_dir = ROOT / "data"
    snap_dir = data_dir / "snapshots"
    snap_dir.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(snap, indent=1)
    (snap_dir / f"{snap['snapshot_date']}.json").write_text(payload)
    (data_dir / "latest.json").write_text(payload)
    # The static site is served from site/, so mirror the snapshot there.
    site_data = ROOT / "site" / "data"
    site_data.mkdir(parents=True, exist_ok=True)
    (site_data / "latest.json").write_text(payload)

    total = len(snap["tokens"])
    alive = sum(1 for t in snap["tokens"] if t["alive_now"])
    print(f"[{mode}] snapshot {snap['snapshot_date']}: {total} tokens tracked, {alive} alive now")
    for p in snap["launchpads"]:
        print(
            f"  {p['launchpad']:<10} cohort={p['cohort_size']:>2}  "
            f"survival d7={p['survival_day7_pct']}%  d30={p['survival_day30_pct']}%  "
            f"liquidity half-life={p['liquidity_half_life_days']}d"
        )
    print(f"  wrote data/latest.json + site/data/latest.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
