"""Download all 15-minute SolarEdge data for your site into solar_data.csv.

Per 15-minute slot it collects:
  production_Wh                      site solar production            (/energy)
  import/export/consumption Wh + W   grid import, export, house use   (/meters/telemetry)
  inverter power, energy, own AC use, voltage, current, frequency     (/inverters/telemetry)

Needs tokens.json from se_connect.py.
Run:  python fetch_solar.py [START_DATE] [END_DATE]     (defaults: 2024-01-01 .. now)

- QUARTER_HOUR allows max 1 week per call, so it walks week by week (3 calls per week).
- Each finished week is cached in data_weeks/, so re-running resumes without re-spending credits.
- Refreshes the access token when it expires (asks for the Client Secret, or reads SOLAREDGE_CLIENT_SECRET).
"""
import json, os, sys, time, getpass
from pathlib import Path
import pandas as pd
import requests

CLIENT_ID = "f0b5a200-8211-41d6-90c6-cabfe20bbf1f"
API = "https://monitoringapi.solaredge.com/v2"
TOKENS = Path("tokens.json")
CACHE = Path("data_weeks")
OUT = "solar_data.csv"
TZ = "Australia/Sydney"
PAUSE = 6.5  # free tier: 10 calls/minute

tok = json.loads(TOKENS.read_text())
SITE = tok["site_id"]
_secret = os.environ.get("SOLAREDGE_CLIENT_SECRET")


# ---------- auth + HTTP ----------
def refresh():
    global _secret
    if not _secret:
        _secret = getpass.getpass("Access token expired - paste Client Secret to refresh (hidden): ").strip()
    r = requests.post(f"{API}/oauth2/token", json={
        "grant_type": "refresh_token", "refresh_token": tok["refresh_token"],
        "client_id": CLIENT_ID, "client_secret": _secret,
    }, timeout=30)
    if r.status_code != 200:
        raise SystemExit(f"Refresh failed: HTTP {r.status_code} - {r.text[:300]}\nRe-run se_connect.py.")
    tok.update(r.json(), obtained_at=int(time.time()))
    TOKENS.write_text(json.dumps(tok, indent=2))  # old refresh token is now invalid - always keep the newest
    print("  (token refreshed)")


def get(path, params):
    fails = 0
    while True:
        if time.time() > tok["obtained_at"] + tok.get("expires_in", 7200) - 120:
            refresh()
        try:
            r = requests.get(f"{API}/sites/{SITE}{path}", params=params, timeout=90,
                             headers={"Authorization": f"Bearer {tok['access_token']}"})
        except (requests.ConnectionError, requests.Timeout) as ex:
            # Internet dropped / DNS hiccup / Wi-Fi sleep: wait and retry instead of crashing.
            fails += 1
            wait = min(30 * fails, 300)
            print(f"  network error ({type(ex).__name__}), retry {fails} in {wait}s")
            time.sleep(wait)
            continue
        if r.status_code == 401:
            refresh(); continue
        if r.status_code == 429:
            if r.headers.get("x-ratelimit-remaining-minute") == "0":
                wait = int(r.headers.get("retry-after", 60))
                print(f"  rate limited, waiting {wait}s"); time.sleep(wait); continue
            raise SystemExit("Monthly credit limit reached - re-run after it resets; finished weeks are cached.")
        if r.status_code >= 500:
            print(f"  server error {r.status_code}, retrying in 30s"); time.sleep(30); continue
        if r.status_code != 200:
            raise SystemExit(f"HTTP {r.status_code} on {path} {params}: {r.text[:300]}")
        time.sleep(PAUSE)
        return r.json()


# ---------- parsing ----------
UNIT = {"WH": "Wh", "W": "W", "VOLT": "V", "AMPERE": "A", "HERTZ": "Hz"}


def series(values, name):
    return pd.Series({v["timestamp"]: v["value"] for v in values}, name=name, dtype="float64")


def device_columns(block, prefix):
    """block = {device_id: {metric: {unit, values}}} -> list of Series."""
    out, seen = [], set()
    for dev, metrics in block.items():
        for metric, m in metrics.items():
            if not isinstance(m, dict) or "values" not in m:
                continue
            name = f"{prefix}{metric}" if (prefix, metric) not in seen else f"{prefix}{metric}_{dev}"
            seen.add((prefix, metric))  # only add the device id if two devices report the same metric
            out.append(series(m["values"], f"{name}_{UNIT.get(m.get('unit'), m.get('unit'))}"))
    return out


def fetch_week(start, end):
    p = {"from": start.isoformat(), "to": end.isoformat(), "resolution": "QUARTER_HOUR"}
    e = get("/energy", p)
    cols = [series(e.get("values", []), f"production_{UNIT.get(e.get('unit'), e.get('unit'))}")]
    cols += device_columns(get("/meters/telemetry", p).get("meters", {}), "")
    cols += device_columns(get("/inverters/telemetry", p).get("inverters", {}), "inverter_")
    df = pd.concat(cols, axis=1)
    df.index.name = "timestamp"
    return df.sort_index()


# ---------- main ----------
def main():
    start_arg = sys.argv[1] if len(sys.argv) > 1 else "2024-01-01"
    now = pd.Timestamp.now(tz=TZ).floor("15min")
    stop = min(pd.Timestamp(sys.argv[2], tz=TZ), now) if len(sys.argv) > 2 else now
    CACHE.mkdir(exist_ok=True)
    weeks = pd.date_range(pd.Timestamp(start_arg, tz=TZ), stop, freq="7D", inclusive="left")
    todo = [w for w in weeks if not (CACHE / f"{w:%Y-%m-%d}.csv").exists() or w + pd.Timedelta(days=7) > now]
    print(f"Site {SITE}: {len(weeks)} weeks, {len(todo)} to download (~{len(todo) * 3 * PAUSE / 60:.0f} min)")

    for i, start in enumerate(todo, 1):
        end = min(start + pd.Timedelta(days=7), stop)
        df = fetch_week(start, end)
        complete = start + pd.Timedelta(days=7) <= stop
        df.to_csv(CACHE / (f"{start:%Y-%m-%d}.csv" if complete else "_current.csv"))
        print(f"[{i}/{len(todo)}] {start:%Y-%m-%d}: {len(df)} rows, {df.shape[1]} columns")

    files = sorted(CACHE.glob("*.csv"))
    if not files:
        return print("Nothing downloaded.")
    out = pd.concat([pd.read_csv(f, index_col="timestamp") for f in files])
    out = out[~out.index.duplicated(keep="last")].sort_index()
    out.to_csv(OUT)
    print(f"Saved {len(out)} rows x {out.shape[1]} columns to {OUT}")


if __name__ == "__main__":
    main()
