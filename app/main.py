"""Certificate Pool Portal – order, check and manage TLM certificate pools.

Every API response of this app has the shape
    {"result": ..., "calls": [...]}            on success
    {"error": "...", "calls": [...]}           on failure
where "calls" are the TLM REST calls made for that request (for the API console).
"""
from __future__ import annotations

import ipaddress
import logging
import os
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import import_service as IM
from . import mock_tlm
from . import pool_service as S
from . import settings_store as ST
from .tlm_client import TLMClient, TLMError

STATIC = Path(__file__).resolve().parent / "static"
app = FastAPI(title="Certificate Pool Portal", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


# ------------------------------------------------------------------ client allowlist
def _docker_gateway() -> str | None:
    """Host-side bridge IP: requests from the Docker host itself arrive from here."""
    try:
        for line in Path("/proc/net/route").read_text().splitlines()[1:]:
            f = line.split()
            if f[1] == "00000000":
                return str(ipaddress.IPv4Address(bytes.fromhex(f[2])[::-1]))
    except (OSError, ValueError, IndexError):
        pass
    return None


ALLOWED = [ipaddress.ip_network(x.strip(), strict=False)
           for x in os.environ.get("PORTAL_ALLOWED_IPS", "").split(",") if x.strip()]
_GW = _docker_gateway()


@app.middleware("http")
async def no_stale_ui(request: Request, call_next):
    """Browsers must re-check the page and its scripts (ETag), so an update shows without a hard reload."""
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.middleware("http")
async def allowlist(request: Request, call_next):
    """PORTAL_ALLOWED_IPS (comma separated IPs/CIDRs) limits who may use the portal.
    Empty = no limit (the default compose file binds to 127.0.0.1 only).
    The Docker host itself (loopback / bridge gateway) is always allowed."""
    if ALLOWED:
        ip = request.client.host if request.client else ""
        try:
            a = ipaddress.ip_address(ip)
            ok = a.is_loopback or ip == _GW or any(a in n for n in ALLOWED)
        except ValueError:
            ok = False
        if not ok:
            return JSONResponse({"error": f"Forbidden: {ip} is not in PORTAL_ALLOWED_IPS"}, status_code=403)
    return await call_next(request)


def client(cfg: dict | None = None) -> TLMClient:
    cfg = cfg or ST.current()
    transport = httpx.ASGITransport(app=mock_tlm.app) if cfg.get("mode") == "mock" else None
    return TLMClient(cfg, transport=transport)


log = logging.getLogger("portal")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def _log_failures(c: TLMClient, where: str) -> None:
    for x in c.calls:
        if x.get("error"):
            log.warning("%s: %s %s -> %s %s (%s)", where, x["method"], x["url"], x["status"], x["error"], x.get("purpose"))


async def run(fn, *args, cfg: dict | None = None):
    c = client(cfg)
    where = getattr(fn, "__name__", "call")
    try:
        result = await fn(c, *args)
        _log_failures(c, where)
        return JSONResponse({"result": result, "calls": c.calls})
    except S.PortalError as e:
        log.warning("%s: %s", where, e)
        _log_failures(c, where)
        return JSONResponse({"error": str(e), "calls": c.calls}, status_code=400)
    except TLMError as e:
        log.warning("%s failed: TLM %s %s", where, e.status, e.message)
        _log_failures(c, where)
        return JSONResponse({"error": f"TLM: {e.message}", "status": e.status, "calls": c.calls},
                            status_code=502 if e.status in (0, 500, 502, 503) else 400)
    finally:
        await c.close()


async def body(request: Request) -> dict:
    try:
        return await request.json()
    except ValueError:
        return {}


# ------------------------------------------------------------------ pages
def _versioned_index() -> str:
    """index.html with ?v=<content hash> on the CSS and scripts: a new version is a new URL,
    so no browser keeps running an old cached app.js after an update."""
    import hashlib
    html = (STATIC / "index.html").read_text()
    for name in ("style.css", "api_reference.js", "app.js"):
        v = hashlib.sha256((STATIC / name).read_bytes()).hexdigest()[:10]
        html = html.replace(f'"/static/{name}"', f'"/static/{name}?v={v}"')
    return html


@app.get("/")
def index():
    return HTMLResponse(_versioned_index(), headers={"Cache-Control": "no-cache"})


@app.get("/healthz")
def health():
    return {"ok": True}


# ------------------------------------------------------------------ portal API
@app.get("/api/meta")
async def api_meta():
    return await run(S.meta)


@app.get("/api/pools")
async def api_pools():
    return await run(S.list_pools)


@app.get("/api/find")
async def api_find(q: str = ""):
    return await run(S.find_certificate, q)


@app.get("/api/pools/{name}")
async def api_pool(name: str):
    return await run(S.pool_detail, name)


@app.post("/api/pools/check")
async def api_check(request: Request):
    order = await body(request)
    return await run(S.check, order, bool(order.get("change")))


@app.post("/api/pools")
async def api_create(request: Request):
    return await run(S.create, await body(request))


@app.put("/api/pools/{name}")
async def api_change(name: str, request: Request):
    order = await body(request)
    order["pool"] = name
    return await run(S.change, order)


@app.delete("/api/pools/{name}")
async def api_delete(name: str, revoke: bool = True):
    return await run(S.delete_pool, name, revoke)


@app.post("/api/pools/{name}/cost-center")
async def api_apply_cc(name: str):
    return await run(S.apply_cost_center, name)


@app.post("/api/test-issue")
async def api_test_issue(request: Request):
    b = await body(request)
    return await run(S.test_issue, b.get("profile_id", ""), b.get("fqdn", ""), b.get("cost_center", ""))


@app.post("/api/revoke")
async def api_revoke(request: Request):
    b = await body(request)
    return await run(S.revoke, b.get("serial", ""))


# ------------------------------------------------------------------ import + recover
@app.get("/api/imports")
async def api_imports(bu: str = ""):
    return await run(IM.list_imported, bu)


@app.post("/api/imports")
async def api_import(request: Request):
    return await run(IM.import_cert, await body(request))


@app.post("/api/recover")
async def api_recover(request: Request):
    return await run(IM.recover, (await body(request)).get("serial", ""))


@app.post("/api/mock/reset")
def api_mock_reset():
    mock_tlm.reset()
    return {"result": "Mock TLM reset to its demo data", "calls": []}


# ------------------------------------------------------------------ settings
@app.get("/api/settings")
def api_settings():
    return {"result": ST.listing(), "calls": []}


@app.post("/api/settings")
async def api_settings_save(request: Request):
    b = await body(request)
    data = b.get("config") or {}
    name = str(b.get("name") or "").strip()
    original = b.get("original")
    if not ST.builtin(name or original or ""):
        # Live connection: only the API key and the account ID are required; the rest is picked after saving.
        stored = ST._all().get(original or name or "", {}) if (original or name) else {}
        if not (str(data.get("api_key") or "").strip() or stored.get("api_key")):
            return JSONResponse({"error": "API key is required", "calls": []}, status_code=400)
        if not str(data.get("account_id", stored.get("account_id", "")) or "").strip():
            return JSONResponse({"error": "Account ID is required", "calls": []}, status_code=400)
        if not name:
            host = str(data.get("host") or stored.get("host") or ST.FIELDS["host"])
            name = host.replace("https://", "").replace("http://", "").strip("/")
            taken = set(ST._all()) - {original}
            base, n = name, 2
            while name in taken:
                name, n = f"{base} ({n})", n + 1
    try:
        res = ST.save(name, data, original)
        res["saved_as"] = name
        return {"result": res, "calls": []}
    except ValueError as e:
        return JSONResponse({"error": str(e), "calls": []}, status_code=400)


@app.post("/api/settings/select")
async def api_settings_select(request: Request):
    try:
        return {"result": ST.select((await body(request)).get("name", "")), "calls": []}
    except ValueError as e:
        return JSONResponse({"error": str(e), "calls": []}, status_code=400)


@app.post("/api/settings/delete")
async def api_settings_delete(request: Request):
    try:
        return {"result": ST.delete((await body(request)).get("name", "")), "calls": []}
    except ValueError as e:
        return JSONResponse({"error": str(e), "calls": []}, status_code=400)


def _cfg_for_probe(b: dict) -> dict:
    """Use the form values (unsaved) with the stored key when the key field is empty."""
    name = b.get("original") or b.get("name") or ""
    stored = ST._all().get(name, {})
    cfg = dict(ST.FIELDS)
    cfg.update(stored)
    for k, v in (b.get("config") or {}).items():
        if k in ST.FIELDS and (k not in ST.SECRET or v):
            cfg[k] = v
    cfg["host"] = str(cfg.get("host", "")).replace("https://", "").replace("http://", "").strip("/")
    cfg["name"] = name or "unsaved"
    return cfg


@app.post("/api/settings/test")
async def api_settings_test(request: Request):
    cfg = _cfg_for_probe(await body(request))
    return await run(lambda c: c.me(), cfg=cfg)


@app.post("/api/settings/discover")
async def api_settings_discover(request: Request):
    cfg = _cfg_for_probe(await body(request))
    return await run(S.discover, cfg=cfg)


@app.post("/api/settings/export-templates")
async def api_export_templates():
    return await run(S.export_templates)


if os.environ.get("PORTAL_DEV"):
    @app.get("/api/debug/config")
    def debug_cfg():
        return ST.public(ST.current())
