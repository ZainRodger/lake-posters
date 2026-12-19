"""Etsy OAuth 2.0 (authorization code + PKCE), done once. Tokens live outside the repo.

    python -m lake_posters.etsy_auth start            # prints the link to approve
    python -m lake_posters.etsy_auth finish '<the URL Etsy sent you to after approving>'
    python -m lake_posters.etsy_auth check            # refreshes and shows the granted scopes

Flow from developers.etsy.com/documentation/essentials/authentication (read 2026-12-19): authorize at
www.etsy.com/oauth/connect, exchange at openapi.etsy.com/v3/public/oauth/token (the spec's tokenUrl; the guide shows api.etsy.com). Access tokens last 1 hour,
refresh tokens 90 days; every refresh returns a new refresh token, which replaces the stored one.

The redirect URI must be registered exactly (https) on the app at etsy.com/developers/your-apps.
It never needs to load: after approving, copy the address the browser lands on and pass it to finish.

Keys come from the environment only (ETSY_API_KEY = keystring, ETSY_SHARED_SECRET); nothing secret is
printed or logged. Token file: $LAKE_POSTERS_SECRETS_DIR or ~/.config/lake-posters (mode 600).
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import sys
import time
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import requests

AUTH_URL = "https://www.etsy.com/oauth/connect"
TOKEN_URL = "https://openapi.etsy.com/v3/public/oauth/token"  # tokenUrl in the Open API spec
REDIRECT_URI = os.environ.get("ETSY_REDIRECT_URI", "https://localhost/etsy-callback")
SCOPES = ["listings_r", "listings_w", "shops_r", "shops_w"]


def secrets_dir() -> Path:
    d = Path(os.environ.get("LAKE_POSTERS_SECRETS_DIR", "~/.config/lake-posters")).expanduser()
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    return d


def _write_private(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
    tmp.replace(path)


def keystring() -> str:
    k = os.environ.get("ETSY_API_KEY", "").strip()
    if not k:
        raise SystemExit("ETSY_API_KEY is not set.")
    return k


def api_key_header() -> str:
    """x-api-key is 'keystring:shared_secret' (Open API spec, securitySchemes.api_key)."""
    s = os.environ.get("ETSY_SHARED_SECRET", "").strip()
    if not s:
        raise SystemExit("ETSY_SHARED_SECRET is not set.")
    return f"{keystring()}:{s}"


def start() -> str:
    verifier = secrets.token_urlsafe(64)[:96]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(24)
    _write_private(secrets_dir() / "etsy_oauth_pending.json",
                   {"verifier": verifier, "state": state, "redirect_uri": REDIRECT_URI, "created": time.time()})
    q = {"response_type": "code", "client_id": keystring(), "redirect_uri": REDIRECT_URI,
         "scope": " ".join(SCOPES), "state": state, "code_challenge": challenge, "code_challenge_method": "S256"}
    return f"{AUTH_URL}?{urlencode(q).replace('+', '%20')}"


def _save_token(tok: dict) -> dict:
    tok = {**tok, "obtained_at": time.time()}
    _write_private(secrets_dir() / "etsy_token.json", tok)
    return tok


def finish(redirected: str) -> dict:
    pend_path = secrets_dir() / "etsy_oauth_pending.json"
    pend = json.loads(pend_path.read_text())
    q = parse_qs(urlparse(redirected.strip()).query) if "?" in redirected else {"code": [redirected.strip()]}
    if "error" in q:
        raise SystemExit(f"Etsy returned an error: {q.get('error')} {q.get('error_description')}")
    if "state" in q and q["state"][0] != pend["state"]:
        raise SystemExit("State mismatch: this URL is not from the link I generated. Run start again.")
    r = requests.post(TOKEN_URL, data={"grant_type": "authorization_code", "client_id": keystring(),
                                       "redirect_uri": pend["redirect_uri"], "code": q["code"][0],
                                       "code_verifier": pend["verifier"]}, timeout=30)
    if r.status_code != 200:
        raise SystemExit(f"Token exchange failed: HTTP {r.status_code} {r.text[:300]}")
    pend_path.unlink()
    return _save_token(r.json())


def access_token() -> str:
    """A valid access token, refreshing (and storing the new refresh token) when needed."""
    path = secrets_dir() / "etsy_token.json"
    if not path.exists():
        raise SystemExit("No Etsy token yet: run python -m lake_posters.etsy_auth start")
    tok = json.loads(path.read_text())
    if time.time() < tok["obtained_at"] + tok.get("expires_in", 3600) - 300:
        return tok["access_token"]
    r = requests.post(TOKEN_URL, data={"grant_type": "refresh_token", "client_id": keystring(),
                                       "refresh_token": tok["refresh_token"]}, timeout=30)
    if r.status_code != 200:
        raise SystemExit(f"Token refresh failed: HTTP {r.status_code} {r.text[:300]}")
    return _save_token(r.json())["access_token"]


def main(argv=None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    cmd = argv[0] if argv else "start"
    if cmd == "start":
        print(start())
        print(f"\nRedirect URI used (must be registered on the Etsy app): {REDIRECT_URI}")
    elif cmd == "finish":
        tok = finish(argv[1])
        print(f"Saved. Scopes granted: {tok.get('scope')}. Etsy user id: {tok['access_token'].split('.')[0]}")
    elif cmd == "check":
        access_token()
        tok = json.loads((secrets_dir() / "etsy_token.json").read_text())
        print(f"OK. Scopes: {tok.get('scope')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
