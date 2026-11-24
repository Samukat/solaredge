"""Connect your SolarEdge site to your app (OAuth) and save tokens to tokens.json.

Run:  python se_connect.py
It opens the consent page, catches the redirect on localhost:8080, and swaps the code for tokens.
"""
import json, secrets, time, webbrowser, getpass
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlencode, urlparse, parse_qs
import requests

CLIENT_ID = "f0b5a200-8211-41d6-90c6-cabfe20bbf1f"
REDIRECT_URI = "http://localhost:8080/callback"   # must match the app exactly
SCOPE = "SITE_DATA DEVICE_DATA"
AUTH_URL = "https://connect.solaredge.com/authorize"
TOKEN_URL = "https://monitoringapi.solaredge.com/v2/oauth2/token"

client_secret = getpass.getpass("Paste your Client Secret (hidden): ").strip()
state = secrets.token_urlsafe(16)
result = {}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        q = parse_qs(urlparse(self.path).query)
        if urlparse(self.path).path != urlparse(REDIRECT_URI).path or "code" not in q and "error" not in q:
            self.send_response(404); self.end_headers(); return
        result.update({k: v[0] for k, v in q.items()})
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(b"<h2>Done - you can close this tab and go back to the terminal.</h2>")

    def log_message(self, *a):
        pass


server = HTTPServer(("localhost", urlparse(REDIRECT_URI).port), Handler)
url = AUTH_URL + "?" + urlencode({
    "client_id": CLIENT_ID, "scope": SCOPE, "redirect_uri": REDIRECT_URI,
    "state": state, "response_type": "code",
})
print("Opening browser - sign in with your mySolarEdge login and click Approve.")
print("If it doesn't open, visit:\n" + url)
webbrowser.open(url)
while not result:
    server.handle_request()
server.server_close()

if "error" in result:
    raise SystemExit(f"Authorization failed: {result}")
# SolarEdge doesn't echo `state` back, so only reject a state that is present and wrong.
if "state" in result and result["state"] != state:
    raise SystemExit("State mismatch - aborting.")

r = requests.post(TOKEN_URL, json={
    "grant_type": "authorization_code",
    "code": result["code"],
    "client_id": CLIENT_ID,
    "client_secret": client_secret,
    "redirect_uri": REDIRECT_URI,
}, timeout=30)
if r.status_code != 200:
    raise SystemExit(f"Token exchange failed: HTTP {r.status_code} - {r.text[:500]}")

tok = r.json()
tok["site_id"] = result.get("site_id")
tok["obtained_at"] = int(time.time())
with open("tokens.json", "w") as f:
    json.dump(tok, f, indent=2)
print(f"Connected site {tok['site_id']}. Tokens saved to tokens.json (keep this file private).")
