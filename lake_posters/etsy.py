"""Thin Etsy Open API v3 client (spec: www.etsy.com/openapi/generated/oas/3.0.0.json, read 2026-12-19).

Every request carries x-api-key 'keystring:shared_secret' and a Bearer token from etsy_auth.
Nothing here touches receipts, payments or billing.
"""
from __future__ import annotations

import time

import requests

from .etsy_auth import access_token, api_key_header

BASE = "https://openapi.etsy.com/v3/application"


class EtsyError(RuntimeError):
    pass


def call(method: str, path: str, *, params=None, data=None, json=None, files=None, auth=True):
    for attempt in range(5):
        headers = {"x-api-key": api_key_header()}
        if auth:
            headers["Authorization"] = f"Bearer {access_token()}"
        r = requests.request(method, BASE + path, params=params, data=data, json=json, files=files,
                             headers=headers, timeout=120)
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(2 ** attempt + 1)
            continue
        if not r.ok:
            raise EtsyError(f"{method} {path}: HTTP {r.status_code} {r.text[:500]}")
        return r.json() if r.content else {}
    raise EtsyError(f"{method} {path}: gave up after retries (HTTP {r.status_code})")


def user_id() -> int:
    return int(access_token().split(".")[0])


def shop() -> dict:
    res = call("GET", f"/users/{user_id()}/shops")
    return res["results"][0] if "results" in res else res


def all_listings(shop_id: int, state: str = "active") -> list[dict]:
    out, offset = [], 0
    while True:
        res = call("GET", f"/shops/{shop_id}/listings", params={"state": state, "limit": 100, "offset": offset})
        out += res["results"]
        offset += 100
        if offset >= res["count"]:
            return out
