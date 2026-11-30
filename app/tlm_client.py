"""TLM REST client that records every call for the API console.

Each call is logged with method, URL, masked headers, request body, status,
duration and response body. Secrets (API key, EAB HMAC, new API tokens,
private keys) are masked in the log; the real values are only returned to the
caller that needs them.

Dry run: when the connection has send_changes = False, POST/PUT/DELETE calls
are logged but not sent; the caller receives a placeholder response so the
flow can continue and show every call it would make.
"""
from __future__ import annotations

import copy
import json
import time
import uuid
from typing import Any

import httpx

from .settings_store import mask

SECRET_KEYS = {"eab_hmac", "token", "api_key", "private_key"}
HIDDEN_KEYS = {"password", "pkcs12_password"}          # never shown, not even partly
LONG_KEYS = {"csr", "certificate", "chain", "pem", "cert"}


class TLMError(Exception):
    def __init__(self, status: int, message: str, body: Any = None):
        super().__init__(message)
        self.status, self.message, self.body = status, message, body


def _redact(obj: Any, hide: tuple = ()) -> Any:
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if (k in HIDDEN_KEYS or k in hide) and isinstance(v, str) and v:
                out[k] = f"••••••  (hidden, {len(v)} characters)"
            elif k in SECRET_KEYS and isinstance(v, str) and v:
                out[k] = mask(v) + "  (masked)"
            elif k in LONG_KEYS and isinstance(v, str) and len(v) > 160:
                out[k] = v[:90] + f"…  ({len(v)} characters)"
            else:
                out[k] = _redact(v, hide)
        return out
    if isinstance(obj, list):
        if len(obj) > 25:
            return [_redact(x, hide) for x in obj[:25]] + [f"… {len(obj) - 25} more items"]
        return [_redact(x, hide) for x in obj]
    return obj


def _error_text(body: Any, status: int) -> str:
    if isinstance(body, dict):
        errs = body.get("errors")
        if isinstance(errs, list) and errs:
            e = errs[0]
            if isinstance(e, dict):
                return f"{e.get('code', status)}: {e.get('message', '')}".strip(": ")
        for k in ("message", "error", "detail"):
            if body.get(k):
                return str(body[k])
    return f"HTTP {status}"


class TLMClient:
    def __init__(self, cfg: dict, transport: httpx.AsyncBaseTransport | None = None):
        self.cfg = cfg
        self.base = f"https://{cfg['host']}"
        self.dry_run = not cfg.get("send_changes", False)
        self.calls: list[dict] = []
        self._client = httpx.AsyncClient(base_url=self.base, transport=transport, timeout=60.0,
                                         headers={"x-api-key": cfg.get("api_key", ""),
                                                  "Accept": "application/json"})

    async def close(self) -> None:
        await self._client.aclose()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self.close()

    # ------------------------------------------------------------------ core
    async def request(self, method: str, path: str, *, params: dict | None = None,
                      body: Any = None, purpose: str = "", expect: tuple = (200, 201, 204),
                      dry_value: Any = None, waiting: tuple = (), hide: tuple = ()) -> Any:
        method = method.upper()
        url = self.base + path
        if params:
            url += "?" + str(httpx.QueryParams({k: v for k, v in params.items() if v not in (None, "")}))
        entry = {
            "id": uuid.uuid4().hex[:8], "purpose": purpose, "method": method, "url": url,
            "request_headers": {"x-api-key": mask(self.cfg.get("api_key", "")) + "  (masked)",
                                "Accept": "application/json",
                                **({"Content-Type": "application/json"} if body is not None else {})},
            "request_body": _redact(copy.deepcopy(body), hide) if body is not None else None,
            "status": None, "ms": None, "response_body": None, "dry_run": False, "error": None,
            "ts": time.strftime("%H:%M:%S"),
        }
        self.calls.append(entry)

        if self.dry_run and method != "GET":
            entry.update(status="DRY RUN", dry_run=True, ms=0,
                         response_body={"note": "Not sent: dry run is on (Settings → Send changing calls)."})
            return dry_value if dry_value is not None else {}

        t0 = time.perf_counter()
        try:
            r = await self._client.request(method, path, params={k: v for k, v in (params or {}).items()
                                                                 if v not in (None, "")},
                                           json=body if body is not None else None)
        except httpx.HTTPError as e:
            entry.update(status="ERROR", ms=round((time.perf_counter() - t0) * 1000),
                         error=f"{type(e).__name__}: {e}")
            raise TLMError(0, f"Connection to {self.base} failed: {e}") from e
        entry["ms"] = round((time.perf_counter() - t0) * 1000)
        entry["status"] = r.status_code
        entry["response_headers"] = {k: v for k, v in r.headers.items()
                                     if k.lower() in ("content-type", "retry-after", "x-request-id", "date")}
        try:
            data = r.json() if r.content else None
        except ValueError:
            data = r.text[:2000]
        entry["response_body"] = _redact(copy.deepcopy(data), hide)
        if r.status_code not in expect:
            msg = _error_text(data, r.status_code)
            if r.status_code in waiting:
                entry["waiting"] = msg        # expected while TLM catches up; the caller retries
            else:
                entry["error"] = msg
            raise TLMError(r.status_code, msg, data)
        return data

    async def get(self, path, **kw):
        return await self.request("GET", path, **kw)

    async def post(self, path, body, **kw):
        return await self.request("POST", path, body=body, **kw)

    async def put(self, path, body, **kw):
        return await self.request("PUT", path, body=body, **kw)

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def items(data: Any) -> list:
        # Most TLM lists use "items"; custom-attributes answers with "results"
        # (seen live, Nov 2026; the public spec says "items").
        if isinstance(data, dict):
            return data.get("items") or data.get("results") or []
        return data or []

    async def me(self):
        return await self.get("/account/api/v1/user/me", purpose="Check the API key: who am I")

    async def business_units(self):
        return self.items(await self.get("/mpki/api/v1/business-unit", params={"limit": 100},
                                         purpose="List business units"))

    async def all_profiles(self, purpose="Read all profiles (names, tags, allowed lists)") -> list[dict]:
        out, offset = [], 0
        while True:
            page = self.items(await self.get("/mpki/api/v2/profile",
                                             params={"limit": 200, "offset": offset}, purpose=purpose))
            out += page
            if len(page) < 200:
                return out
            offset += 200

    async def profile_full(self, profile_id: str, purpose="Read the reference profile (full settings)"):
        # Console endpoint: returns the full field definitions the public GET leaves out.
        return await self.get(f"/mpki/ui-api/v1/profile/{profile_id}", purpose=purpose)

    async def cas(self, account_id: str) -> list[dict]:
        # CA Manager list (tested live Nov 2026: same API key, roots and ICAs with cert_type/status).
        out, offset = [], 0
        while True:
            params = {"limit": 100, "offset": offset}
            if account_id:
                params["account_id"] = account_id
            page = self.items(await self.get("/certificate-authority/api/v1/ca", params=params,
                                             purpose="List CAs (CA Manager)"))
            out += page
            if len(page) < 100:
                return out
            offset += 100

    async def custom_attributes(self, account_id: str):
        return self.items(await self.get("/mpki/api/v1/custom-attributes",
                                         params={"account_id": account_id},
                                         purpose="List custom attributes (cost center values)"))

    async def certificate_owners(self, account_id: str):
        return self.items(await self.get("/mpki/api/v1/certificate-owners",
                                         params={"account_id": account_id, "limit": 100},
                                         purpose="List certificate owners"))

    async def search_certificates(self, profile_id: str, limit: int = 50):
        return await self.get("/mpki/api/v1/certificate-search",
                              params={"profile_id": profile_id, "sort": "valid_from:desc", "limit": limit},
                              purpose="Certificates issued from this profile")


def dumps(obj: Any) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False)
