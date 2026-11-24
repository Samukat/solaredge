"""SolarEdge monitoring API v2 client (OAuth). Credentials and tokens live in ``.env``.

.env keys: SOLAREDGE_CLIENT_ID, SOLAREDGE_CLIENT_SECRET, SOLAREDGE_ACCESS_TOKEN,
SOLAREDGE_REFRESH_TOKEN, SOLAREDGE_TOKEN_TYPE, SOLAREDGE_EXPIRES_IN, SOLAREDGE_SITE_ID,
SOLAREDGE_OBTAINED_AT. Refreshed tokens are written back to ``.env`` (the old refresh
token stops working after a refresh). Never print these values.
"""

import secrets
import time
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import polars as pl
import requests
from dotenv import dotenv_values, set_key

API = "https://monitoringapi.solaredge.com/v2"
AUTH_URL = "https://connect.solaredge.com/authorize"
TOKEN_URL = f"{API}/oauth2/token"
REDIRECT_URI = "http://localhost:8080/callback"  # must match the app registration
SCOPE = "SITE_DATA DEVICE_DATA"
PREFIX = "SOLAREDGE_"
PAUSE_SECONDS = 6.5  # free tier allows 10 calls per minute
TOKEN_MARGIN_SECONDS = 120
DEFAULT_EXPIRES_IN = 7200
UNIT = {"WH": "Wh", "W": "W", "VOLT": "V", "AMPERE": "A", "HERTZ": "Hz"}


class Credentials:
    """Reads and updates SOLAREDGE_* values in a .env file."""

    def __init__(self, env_path: Path):
        self.path = Path(env_path)
        self.values = {
            k.removeprefix(PREFIX).lower(): v
            for k, v in dotenv_values(self.path).items()
            if k.startswith(PREFIX)
        }

    def __getitem__(self, key: str) -> str:
        return self.values[key]

    def get(self, key: str, default=None):
        return self.values.get(key, default)

    def update(self, **values) -> None:
        for key, value in values.items():
            self.values[key] = str(value)
            set_key(self.path, PREFIX + key.upper(), str(value), quote_mode="never")

    def save_token(self, token: dict) -> None:
        keep = ("access_token", "refresh_token", "token_type", "expires_in")
        self.update(**{k: token[k] for k in keep if k in token}, obtained_at=int(time.time()))


# ---------- OAuth: first-time connect ----------
def _wait_for_redirect() -> dict:
    result: dict = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            url = urlparse(self.path)
            q = parse_qs(url.query)
            if url.path != urlparse(REDIRECT_URI).path or not ({"code", "error"} & q.keys()):
                self.send_response(404)
                self.end_headers()
                return
            result.update({k: v[0] for k, v in q.items()})
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<h2>Done - you can close this tab.</h2>")

        def log_message(self, *args):
            pass

    server = HTTPServer(("localhost", urlparse(REDIRECT_URI).port), Handler)
    while not result:
        server.handle_request()
    server.server_close()
    return result


def connect(creds: Credentials) -> None:
    """Interactive OAuth: open the consent page, catch the redirect, store tokens."""
    state = secrets.token_urlsafe(16)
    url = (
        AUTH_URL
        + "?"
        + urlencode(
            {
                "client_id": creds["client_id"],
                "scope": SCOPE,
                "redirect_uri": REDIRECT_URI,
                "state": state,
                "response_type": "code",
            }
        )
    )
    print("Opening browser - sign in with your mySolarEdge login and click Approve.")
    webbrowser.open(url)
    result = _wait_for_redirect()
    if "error" in result:
        raise SystemExit(f"Authorization failed: {result.get('error')}")
    # SolarEdge doesn't echo `state` back, so only reject a state that is present and wrong.
    if "state" in result and result["state"] != state:
        raise SystemExit("State mismatch - aborting.")
    r = requests.post(
        TOKEN_URL,
        json={
            "grant_type": "authorization_code",
            "code": result["code"],
            "client_id": creds["client_id"],
            "client_secret": creds["client_secret"],
            "redirect_uri": REDIRECT_URI,
        },
        timeout=30,
    )
    if r.status_code != 200:
        raise SystemExit(f"Token exchange failed: HTTP {r.status_code}")
    creds.save_token(r.json())
    creds.update(site_id=result.get("site_id"))
    print("Connected. Tokens saved to .env.")


# ---------- authenticated HTTP ----------
class Client:
    def __init__(self, creds: Credentials):
        self.creds = creds

    @property
    def site(self) -> str:
        return self.creds["site_id"]

    def _expired(self) -> bool:
        expires = int(self.creds.get("expires_in", DEFAULT_EXPIRES_IN))
        return time.time() > int(self.creds["obtained_at"]) + expires - TOKEN_MARGIN_SECONDS

    def refresh(self) -> None:
        r = requests.post(
            TOKEN_URL,
            json={
                "grant_type": "refresh_token",
                "refresh_token": self.creds["refresh_token"],
                "client_id": self.creds["client_id"],
                "client_secret": self.creds["client_secret"],
            },
            timeout=30,
        )
        if r.status_code != 200:
            raise SystemExit(f"Refresh failed: HTTP {r.status_code}. Run fetch_data.py --connect.")
        self.creds.save_token(r.json())
        print("  (token refreshed)")

    def _request(self, path: str, params: dict) -> requests.Response:
        return requests.get(
            f"{API}/sites/{self.site}{path}",
            params=params,
            timeout=90,
            headers={"Authorization": f"Bearer {self.creds['access_token']}"},
        )

    def get(self, path: str, params: dict) -> dict:
        fails = 0
        while True:
            if self._expired():
                self.refresh()
            try:
                r = self._request(path, params)
            except (requests.ConnectionError, requests.Timeout) as ex:
                fails += 1
                wait = min(30 * fails, 300)
                print(f"  network error ({type(ex).__name__}), retry {fails} in {wait}s")
                time.sleep(wait)
                continue
            if r.status_code == 401:
                self.refresh()
                continue
            if r.status_code == 429:
                if r.headers.get("x-ratelimit-remaining-minute") == "0":
                    wait = int(r.headers.get("retry-after", 60))
                    print(f"  rate limited, waiting {wait}s")
                    time.sleep(wait)
                    continue
                raise SystemExit("Monthly credit limit reached - finished weeks are cached.")
            if r.status_code >= 500:
                print(f"  server error {r.status_code}, retrying in 30s")
                time.sleep(30)
                continue
            if r.status_code != 200:
                raise SystemExit(f"HTTP {r.status_code} on {path}: {r.text[:300]}")
            time.sleep(PAUSE_SECONDS)
            return r.json()


# ---------- parsing ----------
def _series(values: list[dict], name: str) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "timestamp": [v["timestamp"] for v in values],
            name: [v["value"] for v in values],
        },
        schema={"timestamp": pl.String, name: pl.Float64},
    )


def _device_columns(block: dict, prefix: str) -> list[pl.DataFrame]:
    """block = {device_id: {metric: {unit, values}}} -> one frame per metric."""
    out, seen = [], set()
    for dev, metrics in block.items():
        for metric, m in metrics.items():
            if not isinstance(m, dict) or "values" not in m:
                continue
            name = f"{prefix}{metric}"
            if (prefix, metric) in seen:
                name = f"{name}_{dev}"
            seen.add((prefix, metric))  # add the device id only if two devices share a metric
            out.append(_series(m["values"], f"{name}_{UNIT.get(m.get('unit'), m.get('unit'))}"))
    return out


def _join(frames: list[pl.DataFrame]) -> pl.DataFrame:
    df = frames[0]
    for f in frames[1:]:
        df = df.join(f, on="timestamp", how="full", coalesce=True)
    return df.sort("timestamp")


def fetch_week(client: Client, start: datetime, end: datetime) -> pl.DataFrame:
    """All 15-minute data between two tz-aware datetimes (max one week per call)."""
    p = {"from": start.isoformat(), "to": end.isoformat(), "resolution": "QUARTER_HOUR"}
    e = client.get("/energy", p)
    unit = UNIT.get(e.get("unit"), e.get("unit"))
    frames = [_series(e.get("values", []), f"production_{unit}")]
    frames += _device_columns(client.get("/meters/telemetry", p).get("meters", {}), "")
    inverters = client.get("/inverters/telemetry", p).get("inverters", {})
    frames += _device_columns(inverters, "inverter_")
    return _join(frames)
