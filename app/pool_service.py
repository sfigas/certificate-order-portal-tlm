"""Pool flows on top of the TLM REST API (order, check, create, change, test)."""
from __future__ import annotations

import asyncio
import json
import re
from urllib.parse import quote
import time
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from . import pool_logic as PL
from .settings_store import DATA_DIR
from .tlm_client import TLMClient, TLMError

TEMPLATE_ROOT = DATA_DIR / "templates"


def _tpl_dir(cfg: dict) -> Path:
    """Stored templates are kept per connection (mock and live never mix)."""
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", cfg.get("name", "default")).strip("_") or "default"
    return TEMPLATE_ROOT / safe
METHODS = {"rest_api": "REST API", "acme": "ACME"}
BASE_KEYS = ("enrollment_method", "authentication_method", "seat_id_mapping", "fields")


class PortalError(Exception):
    pass


def _step(steps: list, title: str, status: str, detail: str = "", **extra):
    steps.append({"title": title, "status": status, "detail": detail, **extra})


# ------------------------------------------------------------------ dropdown data
async def meta(c: TLMClient) -> dict:
    cfg = c.cfg
    out = {"connection": {"name": cfg["name"], "mode": cfg["mode"], "host": cfg["host"],
                          "dry_run": c.dry_run, "profile_source": cfg.get("profile_source", "clone"),
                          "bu_id": cfg.get("bu_id", "")},
           "business_units": [], "cost_centers": [], "owners": [], "methods": [], "warnings": [],
           "tag_fields": []}
    try:
        out["tag_fields"] = PL.parse_tag_fields(cfg.get("tag_fields", ""))
    except ValueError as e:
        out["warnings"].append(str(e))
    if not cfg.get("api_key"):
        out["warnings"].append("No API key configured. Open Settings.")
        return out
    try:
        out["business_units"] = [{"id": b["id"], "name": b["name"]} for b in await c.business_units()]
    except TLMError as e:
        out["warnings"].append(f"Business units: {e.message}")
    out["cost_centers"] = await _cost_centers(c, out["warnings"])
    try:
        out["owners"] = [{"id": o.get("id"), "email": o.get("email"),
                          "name": f"{o.get('first_name', '')} {o.get('last_name', '')}".strip()}
                         for o in await c.certificate_owners(cfg.get("account_id", ""))]
    except TLMError as e:
        out["warnings"].append(f"Certificate owners: {e.message}")
    # Reference profiles per method for the order form (pool profiles left out)
    refs: dict = {"rest_api": [], "acme": []}
    try:
        for p in await c.all_profiles(purpose="List profiles (reference profiles for the order)"):
            if p.get("enrollment_method") in refs and not _is_pool(p):
                refs[p["enrollment_method"]].append({"id": p["id"], "name": p["name"]})
    except TLMError as e:
        out["warnings"].append(f"Profiles: {e.message}")
    src = cfg.get("profile_source", "clone")
    for m in ("rest_api", "acme"):
        default_ref = "" if _settings_uses_defaults(cfg, m) else (cfg.get(_ref_key(m)) if src == "clone" else "__stored")
        out["methods"].append({"id": m, "label": METHODS[m], "ready": True, "hint": "",
                               "refs": sorted(refs[m], key=lambda x: x["name"].lower()),
                               "ref_default": default_ref, "defaults_template": DEFAULTS[m]["template"]})
    return out


async def _cost_centers(c: TLMClient, warnings: list) -> list[str]:
    cfg = c.cfg
    if cfg.get("cost_center_attr_id"):
        try:
            for a in await c.custom_attributes(cfg.get("account_id", "")):
                if a.get("id") == cfg["cost_center_attr_id"]:
                    vals = []
                    for i in a.get("items") or []:
                        vals.append(i if isinstance(i, str) else (i.get("value") or i.get("name") or ""))
                    if vals:
                        return [v for v in vals if v]
        except TLMError as e:
            warnings.append(f"Custom attributes: {e.message}")
    return [x.strip() for x in (cfg.get("cost_centers") or "").split(",") if x.strip()]


# ------------------------------------------------------------------ pools
def _pool_view(profiles: list[dict]) -> list[dict]:
    pools: dict[str, dict] = {}
    for p in profiles:
        name = PL.read_tag(p, PL.TAG_POOL)
        if not name:
            continue
        pool = pools.setdefault(name, {"name": name, "cost_center": PL.read_tag(p, PL.TAG_CC),
                                       "owner": PL.read_tag(p, PL.TAG_OWNER), "namespace": [],
                                       "tags": PL.extra_tags(p), "profiles": [], "business_units": []})
        ns = PL.namespace_of_profile(p)
        for label in ns.labels():
            if label not in pool["namespace"]:
                pool["namespace"].append(label)
        bu = (p.get("business_unit") or {}).get("name") or p.get("business_unit_id", "")
        if bu and bu not in pool["business_units"]:
            pool["business_units"].append(bu)
        pool["profiles"].append({"id": p.get("id"), "name": p.get("name"), "status": p.get("status"),
                                 "method": p.get("enrollment_method"),
                                 "method_label": METHODS.get(p.get("enrollment_method"), p.get("enrollment_method"))})
    return sorted(pools.values(), key=lambda x: x["name"])


async def _cert_cost_center(c: TLMClient, cert: dict, budget: list | None = None) -> list[str]:
    """Cost center values on a certificate. The live search result has no attribute values
    (only the certificate detail does), so they are fetched per certificate when missing."""
    attr = c.cfg.get("cost_center_attr_id")
    if not attr:
        return []
    details = cert.get("custom_attribute_details")
    if details is None and cert.get("id") and (budget is None or budget[0] > 0):
        if budget is not None:
            budget[0] -= 1
        try:
            details = await c.get(f"/mpki/api/v1/custom-attributes/certificate/{cert['id']}",
                                  params={"account_id": c.cfg.get("account_id")},
                                  purpose=f"Custom attributes of {cert.get('common_name') or cert['id']}")
        except TLMError:
            details = []
    details = c.items(details) if isinstance(details, dict) else (details or [])
    return [v for a in details if isinstance(a, dict) and str(a.get("id")) == attr for v in (a.get("values") or [])]


async def list_pools(c: TLMClient) -> dict:
    profiles = await c.all_profiles()
    pools = _pool_view(profiles)
    return {"pools": pools, "profiles_total": len(profiles),
            "other_profiles": len(profiles) - sum(len(p["profiles"]) for p in pools)}


async def pool_detail(c: TLMClient, name: str) -> dict:
    profiles = [p for p in await c.all_profiles(purpose="Read all profiles to find the pool")
                if PL.read_tag(p, PL.TAG_POOL) == name]
    if not profiles:
        raise PortalError(f"Pool '{name}' not found")
    pool = _pool_view(profiles)[0]
    certs = []
    lookups = [25]          # max. per-certificate attribute lookups per page view
    for p in profiles:
        data = await c.search_certificates(p["id"])
        for x in c.items(data):
            cc_vals = await _cert_cost_center(c, x, lookups)
            certs.append({"serial_number": x.get("serial_number"), "common_name": x.get("common_name"),
                          "status": x.get("status"), "valid_to": x.get("valid_to"),
                          "cost_center": ", ".join(cc_vals),
                          "profile": (x.get("profile") or {}).get("name") or p.get("name")})
    pool["certificates"] = certs
    pool["counts"] = {k: sum(1 for x in certs if str(x["status"]).lower() == k) for k in ("issued", "revoked", "suspended")}
    pool["seats"] = await _pool_seats(c, profiles, name)
    return pool


async def _pool_seats(c: TLMClient, profiles: list[dict], name: str) -> list[dict]:
    """Server seats per business unit of the pool (GET /business-unit/{id} → available_seats_stats)."""
    out = []
    for bu_id in {p.get("business_unit_id") or (p.get("business_unit") or {}).get("id") for p in profiles} - {None}:
        try:
            bu = await c.get(f"/mpki/api/v1/business-unit/{bu_id}", purpose="Seats of the pool's business unit")
        except TLMError:
            continue
        stats = next((x for x in bu.get("available_seats_stats") or [] if x.get("type") == "SERVER_SEAT"), {})
        out.append({"business_unit": bu.get("name"), "shared": bu.get("name") != f"POOL-{name}",
                    "licensed": stats.get("licensed_amount"), "allocated": stats.get("allocated_amount"),
                    "created": stats.get("created_amount")})
    return out


# ------------------------------------------------------------------ check
def _namespace_from_order(order: dict) -> PL.Namespace:
    try:
        ns = PL.parse_namespace(order.get("dns") or [], order.get("ips") or [])
    except ValueError as e:
        raise PortalError(str(e))
    if ns.is_empty():
        raise PortalError("Add at least one DNS name or IP address")
    return ns


def _validate_order(order: dict, change: bool = False, cfg: dict | None = None) -> PL.Namespace:
    if not change:
        err = PL.validate_pool_name(order.get("pool", ""))
        if err:
            raise PortalError(err)
        if not order.get("methods"):
            raise PortalError("Pick at least one enrollment method")
    if not order.get("cost_center"):
        raise PortalError("Pick a cost center")
    if not (order.get("owner_id") or order.get("owner_email")):
        raise PortalError("Pick or enter an owner")
    if not change or "tags" in order:          # a change without "tags" keeps the pool's tags
        _order_tags(cfg or {}, order)
    return _namespace_from_order(order)


def _order_tags(cfg: dict, order: dict) -> dict:
    """The order's values for the tag fields in Settings (dropdown or free text), checked."""
    try:
        return PL.validate_tag_values(PL.parse_tag_fields(cfg.get("tag_fields", "")), order.get("tags"))
    except ValueError as e:
        raise PortalError(str(e))


async def check(c: TLMClient, order: dict, change: bool = False) -> dict:
    ns = _validate_order(order, change, c.cfg)
    profiles = await c.all_profiles()
    pool = order.get("pool", "")
    res = PL.check_order(pool, ns, profiles, exclude_pool=pool if change else None)
    res["namespace"] = ({"allowed_list": ns.allowed_list()} if ns.ips else
                        {"allowed_fqdn_regex": ns.fqdn_regex_rules()})
    res["namespace"]["tags"] = ns.tags()
    if ns.ips and any(d.subdomains for d in ns.dns):
        res["warning"] = ("With IP addresses TLM uses the allowed list, where a wildcard *.<domain> also accepts "
                          "names that only end with <domain> (e.g. x<domain>). Without IPs the portal uses a "
                          "strict regex rule instead.")
    if not change and not res["ok"]:
        # Only the same pool, same namespace (e.g. an earlier order stopped half way)? Then resume it.
        own = [p for p in profiles if PL.read_tag(p, PL.TAG_POOL) == pool]
        conflict_ids = {f["profile_id"] for f in res["findings"]}
        same_ns = all(PL.namespace_of_profile(p).labels() == ns.labels() for p in own)
        if own and same_ns and conflict_ids == {p["id"] for p in own}:
            have = {p.get("enrollment_method") for p in own}
            missing = [m for m in order.get("methods") or [] if m not in have]
            res.update(ok=True, findings=[], resume={
                "existing": [p["name"] for p in own], "missing": [METHODS.get(m, m) for m in missing],
                "bu_id": own[0].get("business_unit_id") or (own[0].get("business_unit") or {}).get("id"),
                "bu_name": own[0].get("business_unit_name") or (own[0].get("business_unit") or {}).get("name")})
    return res


# ------------------------------------------------------------------ profile bodies
def _base_from_full(ref: dict) -> dict:
    missing = [k for k in BASE_KEYS if k not in ref]
    if missing:
        raise PortalError(f"Reference profile is missing {', '.join(missing)}")
    b = {k: ref[k] for k in BASE_KEYS}
    b["template_id"] = (ref.get("template") or {}).get("id") or ref.get("template_id")
    return b


# No reference profile: a new profile from TLM's own defaults of the certificate template
# (tested live Nov 2026). Template list and template read are console endpoints.
DEFAULTS = {
    # ACME: the lab ACME reference profile is exactly these defaults.
    "acme": {"template": "CA Manager Private Server Certificate", "auth": "no_auth",
             "user_source": "entered_by_user_during_enrollment", "include": set(), "required": set()},
    # REST API: request fields come from the REST call, like the lab REST reference profile.
    "rest_api": {"template": "Generic Private Server Certificate", "auth": "third_party_app",
                 "user_source": "rest_request",
                 "include": {"subject.common_name", "extensions.san.dns_names", "extensions.san.ip_addresses"},
                 "required": {"subject.common_name"}},
}
EKU_KEY = "extensions.extended_key_usage.additional_values"
# Fields the REST template leaves without a default value: the values of the ACME template's defaults
# and of the lab REST reference profile (tested live).
FIXED_WHEN_EMPTY = {"extensions.key_usage.additional_values": "digital_signature",
                    EKU_KEY: "server_authentication"}
MULTI = {"extensions.san.dns_names", "extensions.san.ip_addresses"}
DEFAULT_ACME_TEMPLATE = DEFAULTS["acme"]["template"]


def _is_pool(p: dict) -> bool:
    """Profiles created by the portal are never offered as reference profiles."""
    return bool(PL.read_tag(p, PL.TAG_POOL)) or str(p.get("name", "")).startswith("POOL-")


def _ref_key(method: str) -> str:
    return "ref_rest_profile_id" if method == "rest_api" else "ref_acme_profile_id"


def _settings_uses_defaults(cfg: dict, method: str) -> bool:
    if cfg.get("profile_source") == "template":
        return not (_tpl_dir(cfg) / f"{method}.json").exists()
    return not cfg.get(_ref_key(method))


async def _default_base(c: TLMClient, method: str) -> dict:
    d = DEFAULTS[method]
    items, offset = [], 0
    while True:
        page = c.items(await c.get("/mpki/ui-api/v1/template",
                                   params={"account_id": c.cfg.get("account_id", ""), "limit": 100, "offset": offset},
                                   purpose=f"List certificate templates (default {METHODS[method]} settings, console endpoint)"))
        items += page
        if len(page) < 100:
            break
        offset += 100
    tpl = next((t for t in items if t.get("name") == d["template"]), None)
    if not tpl:
        raise PortalError(f"The template '{d['template']}' was not found. Pick a {METHODS[method]} reference profile.")
    full = await c.get(f"/mpki/ui-api/v1/template/{tpl['id']}",
                       purpose=f"Read the default settings of '{d['template']}' (console endpoint)")
    flows = {(f.get("enrollment_method") or {}).get("id"): f for f in full.get("flows") or []}
    if method not in flows:
        raise PortalError(f"The template '{d['template']}' doesn't allow {METHODS[method]}. Pick a reference profile.")
    auths = [a.get("id") for a in flows[method].get("authentication_methods") or []]
    fields = []
    for f in full.get("fields") or []:
        key = f.get("key")
        if f.get("optional") and key not in d["include"] and key != EKU_KEY:
            continue
        f = json.loads(json.dumps(f))
        src = dict((f.get("sources") or [{}])[0])
        if not src.get("source") and key in FIXED_WHEN_EMPTY:  # template gives no default (REST template)
            src = {"source": "fixed_value", "optional": False, "multi_value": False, "value": FIXED_WHEN_EMPTY[key]}
        elif not src.get("source"):
            continue
        if src.get("source") == "entered_by_user_during_enrollment":
            src["source"] = d["user_source"]
        if key in d["required"]:
            f["optional"] = False
            src["optional"] = False
        elif key in d["include"]:
            src["optional"] = True
        if key in MULTI and method == "rest_api":
            f["multiple"] = True
            src["multi_value"] = True
        f["sources"] = [src]
        fields.append(f)
    return {"enrollment_method": method,
            "authentication_method": d["auth"] if d["auth"] in auths or not auths else auths[0],
            "seat_id_mapping": "common_name", "fields": fields, "template_id": full.get("id") or tpl["id"]}


async def _base_body(c: TLMClient, method: str, ref_override: str | None = None) -> tuple[dict, str]:
    """Profile settings for a new pool profile, and where they came from.

    ref_override: None = as in Settings; "" = TLM defaults; an id = copy that profile."""
    cfg = c.cfg
    if ref_override == "" or (ref_override is None and _settings_uses_defaults(cfg, method)):
        return await _default_base(c, method), f"TLM defaults ({DEFAULTS[method]['template']})"
    if ref_override is None and cfg.get("profile_source") == "template":
        f = _tpl_dir(cfg) / f"{method}.json"
        return json.loads(f.read_text()), "stored JSON template"
    ref_id = ref_override or cfg.get(_ref_key(method))
    ref = await c.profile_full(ref_id, purpose=f"Read the {METHODS[method]} reference profile (clone)")
    return _base_from_full(ref), f"copy of {ref.get('name') or ref_id}"


def _pool_body(base: dict, cfg: dict, *, name: str, bu_id: str, pool: str, ns: PL.Namespace,
               cost_center: str, owner_email: str, owner_id: str | None, extra: dict | None = None) -> dict:
    b = dict(base)
    b.update(name=name, business_unit_id=bu_id, account_id=cfg.get("account_id"),
             ica={"id": cfg.get("ica_id")}, renewal_window_days=30, cert_delivery_format="x509",
             description=f"Certificate pool '{pool}' · cost center {cost_center} · owner {owner_email}",
             )
    # Namespace (live findings): the allowed-list wildcard "*.d" is loose (any name ending in "d"),
    # allowed_fqdn_regex is strict, and TLM refuses both together. Without IPs: regex rule (strict) and
    # the namespace as ns: tags, because the public profile list doesn't return regex rules.
    # With IPs: allowed list (public list returns it as "allowed_list", the console calls it
    # "allowed_ip_fqdn"; both are sent).
    if ns.ips:
        b["allowed_list"] = ns.allowed_list()
        b["allowed_ip_fqdn"] = ns.allowed_list()
    else:
        b["allowed_fqdn_regex"] = ns.fqdn_regex_rules()
    b["tags"] = PL.pool_tags(pool, cost_center, owner_email, extra) + ns.tags()
    if owner_id:
        b["certificate_owner_ids"] = [owner_id]
    return b


async def _save_profile(c: TLMClient, method: str, path: str, body: dict, purpose: str, steps: list,
                        new_bu: bool = False) -> dict:
    """POST (with the new-BU retry) or PUT a profile."""
    if method == "POST":
        return await _post_profile_with_retry(c, body, purpose, steps, new_bu)
    return await c.put(path, body, purpose=purpose)


def _new_bu_not_ready(e: TLMError) -> bool:
    """TLM hasn't opened a brand-new BU to this API key yet (seen in the lab, Nov 2026):
    403 no_access, or 404 entity_not_found "Profile with id {…} not found in allowed businessUnits: […]"
    (the new profile is rolled back, the list of allowed BUs is stale)."""
    return e.status == 403 or (e.status == 404 and "allowed businessunits" in (e.message or "").lower())


async def _profile_by_name(c: TLMClient, name: str) -> dict | None:
    for p in await c.all_profiles(purpose=f"Check whether {name} was created anyway"):
        if p.get("name") == name:
            return p
    return None


async def _post_profile_with_retry(c: TLMClient, body: dict, purpose: str, steps: list, new_bu: bool):
    # A new BU can answer 403 no_access, or 404 "not found in allowed businessUnits",
    # for a while after it is created (lab: up to a few minutes). Retry for up to NEW_BU_RETRIES × 10 s.
    attempts = NEW_BU_RETRIES if new_bu and not c.dry_run else 1
    waited = False
    for i in range(attempts):
        try:
            return await c.post("/mpki/api/v1/profile", body, purpose=purpose + (f" · attempt {i + 1}" if i else ""),
                                dry_value={"id": f"<new-profile-id:{body['name']}>", "name": body["name"]},
                                waiting=(403, 404) if attempts > 1 else ())
        except TLMError as e:
            if _new_bu_not_ready(e) and i < attempts - 1:
                if not waited:
                    waited = True
                    _step(steps, "Waited for TLM to open the new business unit", "ok",
                          "Right after a BU is created TLM can refuse its profiles for a few minutes "
                          f"(403, or 404 \"not found in allowed businessUnits\"). The portal retries every {NEW_BU_RETRY_WAIT} s.")
                await asyncio.sleep(NEW_BU_RETRY_WAIT)
                if e.status == 404:                      # never create the same profile twice
                    found = await _profile_by_name(c, body["name"])
                    if found:
                        return found
                continue
            raise


async def _resolve_owner(c: TLMClient, order: dict, steps: list) -> tuple[str, str | None]:
    if order.get("owner_id"):
        owners = await c.certificate_owners(c.cfg.get("account_id", ""))
        o = next((x for x in owners if x.get("id") == order["owner_id"]), None)
        if not o:
            raise PortalError("Selected owner not found")
        _step(steps, "Owner", "ok", o.get("email", ""))
        return o.get("email", ""), o["id"]
    email = order["owner_email"].strip().lower()
    res = await c.post("/mpki/api/v1/certificate-owners",
                       {"account_id": c.cfg.get("account_id"), "certificate_owner": {"email": email}},
                       purpose="Create the certificate owner", dry_value={"id": "<new-owner-id>"})
    if isinstance(res, list):
        res = res[0] if res else {}
    _step(steps, "Owner created", "dry" if c.dry_run else "ok", email)
    return email, (res or {}).get("id")


NEW_BU_RETRY_WAIT = 10     # TLM opens a brand-new BU for its profiles within a few minutes
NEW_BU_RETRIES = 25        # 25 × 10 s ≈ 4 minutes


async def _verify_profile(c: TLMClient, profile_id: str, body: dict, steps: list, new_bu: bool = False) -> None:
    """Read the profile back and report what TLM really stored (namespace, tags, owner)."""
    got = None
    for i in range(7 if new_bu else 1):
        try:
            got = await c.get(f"/mpki/api/v2/profile/{profile_id}",
                              purpose="Read back the profile (did TLM store the pool data?)"
                                      + (f" · attempt {i + 1}" if i else ""), waiting=(403,))
            break
        except TLMError as e:
            if e.status == 403 and new_bu and i < 6:
                # Same delay as for a new BU: access to its profiles takes up to about a minute.
                await asyncio.sleep(NEW_BU_RETRY_WAIT)
                continue
            _step(steps, "Read-back", "warn", e.message)
            return
    stored = PL.namespace_of_profile(got).labels()
    want = PL.namespace_of_profile(body).labels()
    tags = sorted(PL.tag_names(got))
    problems = []
    if stored != want:
        problems.append(f"namespace stored as {stored or 'empty'} (sent {want})")
    missing_tags = [t for t in body.get("tags") or [] if t not in tags]
    if missing_tags:
        problems.append(f"tags missing: {', '.join(missing_tags)}")
    if problems:
        _step(steps, "Read-back: TLM stored less than sent", "warn",
              "; ".join(problems) + ". Set it in the console or adjust the body.")
    else:
        _step(steps, "Read-back OK", "ok", f"namespace {', '.join(stored)} and tags stored")


# ------------------------------------------------------------------ create
async def create(c: TLMClient, order: dict) -> dict:
    cfg = c.cfg
    steps: list = []
    secrets_out: list = []
    for k in ("account_id", "ica_id"):
        if not cfg.get(k):
            raise PortalError(f"Settings: {k.replace('_', ' ')} is missing")

    res = await check(c, order)
    if not res["ok"]:
        return {"ok": False, "check": res, "steps": [{"title": "Duplicate check", "status": "fail",
                                                       "detail": "The order conflicts with existing pools"}]}
    ns = _namespace_from_order(order)
    pool = order["pool"]
    resume = res.get("resume")
    if resume:
        _step(steps, "Resuming the pool", "ok",
              f"Already in TLM: {', '.join(resume['existing'])}. Adding: {', '.join(resume['missing']) or 'nothing'}")
        if not resume["missing"]:
            return {"ok": True, "dry_run": c.dry_run, "steps": steps, "profiles": [], "credentials": [], "check": res}
    else:
        _step(steps, "Duplicate check", "ok", f"{res['profiles_checked']} profiles compared, no conflict")

    # 1. business unit
    new_bu = order.get("bu_mode", "new") == "new" and not resume
    leftover = None
    if resume:
        order = dict(order, bu_mode="existing", bu_id=resume["bu_id"],
                     methods=[m for m in order["methods"] if METHODS.get(m, m) in resume["missing"]])
    if new_bu:
        leftover = next((b for b in await c.business_units() if b.get("name") == f"POOL-{pool}"), None)
        if leftover and any((p.get("business_unit_id") or (p.get("business_unit") or {}).get("id")) == leftover["id"]
                            for p in await c.all_profiles(purpose="Is the existing BU POOL-%s empty?" % pool)):
            raise PortalError(f"Business unit POOL-{pool} already exists and has profiles")
    if leftover:
        bu_id = leftover["id"]
        new_bu = False          # it exists already, so no access delay
        _step(steps, "Business unit reused", "ok", f"POOL-{pool} (empty, left from an earlier attempt)", id=bu_id)
    elif new_bu:
        bu = await c.post("/mpki/api/v1/business-unit",
                          {"name": f"POOL-{pool}", "account": {"id": cfg["account_id"]}},
                          purpose="Create the business unit for the pool",
                          dry_value={"id": "<new-bu-id>", "name": f"POOL-{pool}"})
        bu_id = bu["id"]
        _step(steps, "Business unit created", "dry" if c.dry_run else "ok", f"POOL-{pool}", id=bu_id)
        seats = int(cfg.get("seats_per_pool") or 0)
        if seats:
            try:
                await c.put(f"/mpki/api/v1/business-unit/{bu_id}/licensed-seats",
                            [{"id": "SERVER_SEAT", "licensed_amount": seats}],
                            purpose="Give the pool BU its licensed server seats")
                _step(steps, "Licensed seats", "dry" if c.dry_run else "ok", f"{seats} server seats")
            except TLMError as e:
                _step(steps, "Licensed seats", "warn",
                      f"{e.message}. Move seats from the Default BU first (console or API).")
    else:
        bu_id = order.get("bu_id") or cfg.get("bu_id")
        if not bu_id:
            raise PortalError("Pick a business unit")
        _step(steps, "Business unit", "ok", "existing", id=bu_id)

    # 2. owner
    owner_email, owner_id = await _resolve_owner(c, order, steps)

    # 3. profiles
    created = []
    for m in order["methods"]:
        refs = order.get("refs") or {}
        base, source = await _base_body(c, m, refs.get(m) if m in refs else None)
        body = _pool_body(base, cfg, name=PL.profile_name(pool, m), bu_id=bu_id, pool=pool, ns=ns,
                          cost_center=order["cost_center"], owner_email=owner_email, owner_id=owner_id,
                          extra=_order_tags(cfg, order))
        prof = await _save_profile(c, "POST", "/mpki/api/v1/profile", body, f"Create the {METHODS[m]} profile",
                                   steps, new_bu)
        created.append({"id": prof.get("id"), "name": body["name"], "method": m})
        _step(steps, f"{METHODS[m]} profile created", "dry" if c.dry_run else "ok", f"{body['name']} · {source}", id=prof.get("id"))
        if not c.dry_run and not new_bu:
            # A new BU's profiles answer 403 for up to a minute, so no read-back there:
            # the Pools page shows what TLM stored (it reads allowed_list and tags from TLM).
            await _verify_profile(c, prof.get("id"), body, steps)
        if m == "acme":
            eab = None
            for i in range(10):   # a brand-new profile answers 403 "No access to requested Profile" for a while
                try:
                    eab = await c.post("/mpki/api/v1/acme-credentials/recreate", {"profileId": prof.get("id")},
                                       purpose="Get the ACME directory URL and EAB credentials" + (f" · attempt {i + 1}" if i else ""),
                                       dry_value={"directory_url": "<directory-url>", "eab_kid": "<eab-kid>",
                                                  "eab_hmac": "<eab-hmac>"}, waiting=(403,))
                    break
                except TLMError as e:
                    if e.status == 403 and i < 9:
                        await asyncio.sleep(NEW_BU_RETRY_WAIT)
                        continue
                    raise
            secrets_out.append({"title": f"ACME credentials · {body['name']}",
                                "items": [["Directory URL", eab.get("directory_url")],
                                          ["EAB key ID", eab.get("eab_kid")],
                                          ["EAB HMAC key", eab.get("eab_hmac")]]})
            _step(steps, "ACME credentials", "dry" if c.dry_run else "ok", "shown once below")

    # 4. optional service user for REST
    if order.get("service_user") and "rest_api" in order["methods"]:
        u = await c.post("/account/api/v1/user", {
            "friendly_name": f"pool-{pool}-{time.strftime('%Y%m%d-%H%M%S')}", "email": owner_email,
            "description": f"API access for certificate pool {pool}",
            "roles": ["EM_EPKI_USER_&_CERT_MANAGER"], "accounts": [cfg["account_id"]]},
            purpose="Create a service user (API key) for the pool",
            dry_value={"id": "<new-user-id>", "api_token": {"token": "<new-api-key>"}})
        secrets_out.append({"title": "API key for the pool's REST clients",
                            "items": [["Service user ID", u.get("id")],
                                      ["API key", (u.get("api_token") or {}).get("token")]]})
        _step(steps, "Service user created", "dry" if c.dry_run else "ok",
              "Role: User and certificate manager (whole account; scope it in the console if needed)")

    if new_bu and not c.dry_run:
        _step(steps, "Check what TLM stored", "ok",
              f"Open Pools → {pool} in about a minute: namespace and tags are read from TLM there.")
    return {"ok": True, "dry_run": c.dry_run, "steps": steps, "profiles": created,
            "credentials": secrets_out, "check": res}


# ------------------------------------------------------------------ change
async def change(c: TLMClient, order: dict) -> dict:
    steps: list = []
    res = await check(c, order, change=True)
    if not res["ok"]:
        return {"ok": False, "check": res, "steps": [{"title": "Duplicate check", "status": "fail",
                                                       "detail": "The change conflicts with other pools"}]}
    _step(steps, "Duplicate check", "ok", f"{res['profiles_checked']} profiles compared, no conflict")
    ns = _namespace_from_order(order)
    pool = order["pool"]
    profiles = [p for p in await c.all_profiles(purpose="Find the pool's profiles")
                if PL.read_tag(p, PL.TAG_POOL) == pool]
    if not profiles:
        raise PortalError(f"Pool '{pool}' not found")
    owner_email, owner_id = await _resolve_owner(c, order, steps)
    for p in profiles:
        full = await c.profile_full(p["id"], purpose=f"Read {p['name']} (full settings)")
        base = _base_from_full(full)
        bu_id = full.get("business_unit_id") or (full.get("business_unit") or {}).get("id")
        # The change form sends the pool's full tag list; without "tags" the existing ones stay.
        extra = _order_tags(c.cfg, order) if "tags" in order else PL.extra_tags(full)
        body = _pool_body(base, c.cfg, name=full["name"], bu_id=bu_id, pool=pool, ns=ns,
                          cost_center=order["cost_center"], owner_email=owner_email, owner_id=owner_id,
                          extra=extra)
        if (full.get("ica") or {}).get("id"):
            body["ica"] = {"id": full["ica"]["id"]}
        await _save_profile(c, "PUT", f"/mpki/api/v1/profile/{p['id']}", body, f"Update {p['name']} (full body)", steps)
        _step(steps, "Profile updated", "dry" if c.dry_run else "ok", full["name"])
        if not c.dry_run:
            await _verify_profile(c, p["id"], body, steps)
    return {"ok": True, "dry_run": c.dry_run, "steps": steps, "check": res}


# ------------------------------------------------------------------ test issuance
def _csr(cn: str) -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    csr = (x509.CertificateSigningRequestBuilder()
           .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)]))
           .add_extension(x509.SubjectAlternativeName([x509.DNSName(cn)]), critical=False)
           .sign(key, hashes.SHA256()))
    return csr.public_bytes(serialization.Encoding.PEM).decode()   # the key is discarded: test only


async def _get_waiting(c: TLMClient, path: str, purpose: str, tries: int = 7):
    """GET that waits while TLM still answers 403 for a profile in a brand-new BU."""
    for i in range(tries):
        try:
            return await c.get(path, purpose=purpose + (f" · attempt {i + 1}" if i else ""), waiting=(403,))
        except TLMError as e:
            if e.status == 403 and "not among allowed" in e.message and i < tries - 1:
                await asyncio.sleep(NEW_BU_RETRY_WAIT)
                continue
            raise


async def test_issue(c: TLMClient, profile_id: str, fqdn: str, cost_center: str) -> dict:
    fqdn = (fqdn or "").strip().lower()
    if not fqdn:
        raise PortalError("Enter a DNS name")
    body = {"profile": {"id": profile_id}, "seat": {"seat_id": fqdn}, "csr": _csr(fqdn),
            "delivery_format": "x509", "include_ca_chain": True,
            "attributes": {"subject": {"common_name": fqdn}, "extensions": {"san": {"dns_names": [fqdn]}}}}
    # In the issue request TLM only accepts attributes the profile lists ("Not expected custom
    # attribute ... from profile"), and the public profile API can't add them. So the cost center is
    # set on the certificate right after issuance (public API, works for any profile).
    await _get_waiting(c, f"/mpki/api/v2/profile/{profile_id}", "Is the profile reachable yet?")
    note = ""
    try:
        r = await c.post("/mpki/api/v1/certificate", body, purpose=f"Issue a test certificate for {fqdn}",
                         dry_value={"serial_number": "<serial>"})
        cc_set = False
        if c.cfg.get("cost_center_attr_id") and cost_center:
            try:
                cc_set = await set_cost_center(c, r.get("serial_number"), cost_center)
            except TLMError as e:
                note = f"Certificate issued, but the cost center was not set: {e.message}"
        return {"issued": True, "dry_run": c.dry_run, "serial_number": r.get("serial_number"), "fqdn": fqdn,
                "note": note, "cost_center_sent": cc_set}
    except TLMError as e:
        if e.status in (400, 403, 422, 500):
            return {"issued": False, "fqdn": fqdn, "reason": e.message, "note": note}
        raise


async def set_cost_center(c: TLMClient, serial: str, cost_center: str, cert_id: str | None = None) -> bool:
    """Map the cost-center custom attribute onto one certificate (tested live, Nov 2026)."""
    attr = c.cfg.get("cost_center_attr_id")
    if not (attr and cost_center and serial):
        return False
    if not cert_id and not c.dry_run:
        cert = await c.get(f"/mpki/api/v1/certificate/{serial}", purpose="Get the certificate ID")
        cert_id = cert.get("id")
    await c.put(f"/mpki/api/v1/custom-attributes/certificate/{cert_id or '<certificate-id>'}",
                {"account_id": c.cfg.get("account_id"),
                 "custom_attributes_request": [{"id": attr, "value": cost_center}]},
                purpose=f"Set the cost center on the certificate ({cost_center})")
    return True


async def apply_cost_center(c: TLMClient, name: str) -> dict:
    """Set the pool's cost center on every active certificate of the pool that doesn't have it yet
    (e.g. ACME certificates, which can't send custom attributes)."""
    attr = c.cfg.get("cost_center_attr_id")
    if not attr:
        raise PortalError("Settings: pick the cost center custom attribute first")
    profiles = [p for p in await c.all_profiles(purpose="Read all profiles to find the pool")
                if PL.read_tag(p, PL.TAG_POOL) == name]
    if not profiles:
        raise PortalError(f"Pool '{name}' not found")
    cc = PL.read_tag(profiles[0], PL.TAG_CC)
    done = skipped = 0
    for p in profiles:
        for cert in await _pool_certs(c, p["id"]):
            if str(cert.get("status", "")).lower() not in ("issued", "active", "valid"):
                continue
            if cc in await _cert_cost_center(c, cert):
                skipped += 1
                continue
            await set_cost_center(c, cert.get("serial_number"), cc, cert.get("id"))
            done += 1
    return {"cost_center": cc, "updated": done, "already_set": skipped, "dry_run": c.dry_run}


async def revoke(c: TLMClient, serial: str) -> dict:
    await c.put(f"/mpki/api/v1/certificate/{serial}/revoke", {"revocation_reason": "superseded"},
                purpose="Revoke the certificate (superseded)")
    return {"revoked": True, "dry_run": c.dry_run}


# ------------------------------------------------------------------ settings helpers
async def discover(c: TLMClient) -> dict:
    """Values for the settings dropdowns, read from TLM."""
    me = await c.me()
    accounts = me.get("accounts") or []
    acc = c.cfg.get("account_id") or (accounts[0].get("id") if accounts and isinstance(accounts[0], dict) else "")
    profiles = await c.all_profiles(purpose="List profiles (reference profile candidates)")
    by_name = lambda xs: sorted(xs, key=lambda x: str(x.get("name") or "").lower())   # noqa: E731

    def prof(p):
        return {"id": p["id"], "name": p["name"],
                "bu": p.get("business_unit_name") or (p.get("business_unit") or {}).get("name") or "",
                "status": p.get("status", "")}
    acc_list = [{"id": a.get("id"), "name": a.get("name", "")} for a in accounts if isinstance(a, dict)]
    out = {"user": me.get("friendly_name") or me.get("email") or me.get("id"),
           "accounts": acc_list, "account_id": acc,
           "account_ok": not acc_list or any(a["id"] == acc for a in acc_list),
           "business_units": by_name([{"id": b["id"], "name": b["name"]} for b in await c.business_units()]),
           "rest_profiles": by_name([prof(p) for p in profiles if p.get("enrollment_method") == "rest_api" and not _is_pool(p)]),
           "acme_profiles": by_name([prof(p) for p in profiles if p.get("enrollment_method") == "acme" and not _is_pool(p)]),
           "custom_attributes": [], "cas": [], "cas_source": "ca_manager"}
    try:
        out["custom_attributes"] = by_name([{"id": a.get("id"), "name": a.get("name") or a.get("label") or a.get("id"),
                                             "type": a.get("type")} for a in await c.custom_attributes(acc)])
    except TLMError:
        pass
    # CA Manager list: active intermediate CAs are the ones a TLM profile can issue from.
    try:
        cas = await c.cas(acc)
        out["cas"] = by_name([{"id": x["id"], "name": x.get("name") or x["id"], "type": x.get("cert_type", "")}
                              for x in cas if x.get("id") and str(x.get("status", "active")).lower() == "active"
                              and str(x.get("cert_type", "intermediate")).lower() != "root"])
        if out["cas"]:
            return out
    except TLMError:
        pass
    # Fallback when the key can't read CA Manager: issuing CAs of the newest certificates.
    out["cas_source"] = "certificates"
    seen: dict = {}
    for off in (0, 100, 200):
        data = await c.get("/mpki/api/v1/certificate-search",
                           params={"sort": "valid_from:desc", "limit": 100, "offset": off},
                           purpose="Find issuing CAs from recent certificates")
        items = c.items(data)
        for x in items:
            i = (x.get("ica") or {}).get("id")
            if i and i != "EXTERNAL_CA":
                seen.setdefault(i, x.get("issuing_ca_name") or i)
        if len(items) < 100:
            break
    out["cas"] = by_name([{"id": k, "name": v} for k, v in seen.items()])
    return out


async def export_templates(c: TLMClient) -> dict:
    tdir = _tpl_dir(c.cfg)
    tdir.mkdir(parents=True, exist_ok=True)
    done = []
    for m, key in (("rest_api", "ref_rest_profile_id"), ("acme", "ref_acme_profile_id")):
        if not c.cfg.get(key):
            continue
        ref = await c.profile_full(c.cfg[key], purpose=f"Read the {METHODS[m]} reference profile (export)")
        (tdir / f"{m}.json").write_text(json.dumps(_base_from_full(ref), indent=2))
        done.append(METHODS[m])
    if not done:
        raise PortalError("Set at least one reference profile first")
    return {"exported": done, "folder": str(tdir)}


# ------------------------------------------------------------------ delete
async def _pool_certs(c: TLMClient, profile_id: str) -> list[dict]:
    out, offset = [], 0
    while True:
        data = await c.get("/mpki/api/v1/certificate-search",
                           params={"profile_id": profile_id, "limit": 100, "offset": offset},
                           purpose="Find the profile's certificates")
        page = c.items(data)
        out += page
        if len(page) < 100:
            return out
        offset += 100


async def delete_pool(c: TLMClient, name: str, revoke_certs: bool = True) -> dict:
    """Revoke the pool's certificates, delete its profiles, then its own BU if it is empty.

    Profile delete uses the console endpoint DELETE /mpki/ui-api/v1/profile/{id}
    (the public API has none: DELETE /mpki/api/v1/profile/{id} answers 405).
    """
    steps: list = []
    every = await c.all_profiles(purpose="Read all profiles to find the pool")
    profiles = [p for p in every if PL.read_tag(p, PL.TAG_POOL) == name]
    if not profiles:
        raise PortalError(f"Pool '{name}' not found")
    bu_ids = {p.get("business_unit_id") or (p.get("business_unit") or {}).get("id") for p in profiles}
    deleted = []

    if revoke_certs:
        n = 0
        for p in profiles:
            for cert in await _pool_certs(c, p["id"]):
                if str(cert.get("status", "")).lower() not in ("issued", "suspended", "valid", "active"):
                    continue
                serial = cert.get("serial_number")
                for reason in ("cessation_of_operation", "superseded"):   # superseded: tested reason, fallback
                    try:
                        await c.put(f"/mpki/api/v1/certificate/{serial}/revoke", {"revocation_reason": reason},
                                    purpose=f"Revoke {cert.get('common_name') or serial} ({reason.replace('_', ' ')})")
                        n += 1
                        break
                    except TLMError as e:
                        if e.status == 400 and reason != "superseded":
                            continue
                        _step(steps, f"Revoke {serial}", "warn", e.message)
                        break
        _step(steps, "Certificates revoked", "dry" if c.dry_run else "ok", f"{n} certificate(s)")

    for p in profiles:
        try:
            await c.request("DELETE", f"/mpki/ui-api/v1/profile/{p['id']}",
                            purpose=f"Delete profile {p['name']} (console endpoint)")
            deleted.append(p["id"])
            _step(steps, "Profile deleted", "dry" if c.dry_run else "ok", p["name"], id=p["id"])
        except TLMError as e:
            _step(steps, f"Profile {p['name']} not deleted", "warn",
                  f"{e.message}. Delete or suspend it in the TLM console.")

    for bu_id in bu_ids:
        if not bu_id:
            continue
        others = [p for p in every if (p.get("business_unit_id") or (p.get("business_unit") or {}).get("id")) == bu_id
                  and p["id"] not in deleted]
        bu_name = next(((p.get("business_unit_name") or (p.get("business_unit") or {}).get("name"))
                        for p in profiles if (p.get("business_unit_id") or (p.get("business_unit") or {}).get("id")) == bu_id), "")
        if bu_name != f"POOL-{name}":
            _step(steps, "Business unit kept", "ok", f"{bu_name or bu_id} is shared, not created for this pool")
            continue
        if others:
            _step(steps, "Business unit kept", "warn", f"{bu_name} still has {len(others)} profile(s)")
            continue
        # A BU can only be deleted once its seats are released. TLM creates a seat per requested
        # name, also for requests it then refused (live finding).
        seats = c.items(await c.get("/mpki/api/v1/seat", params={"business_unit_id": bu_id, "limit": 100},
                                    purpose=f"Seats in {bu_name}"))
        released = 0
        for st in seats:
            sid = st.get("identifier") or st.get("seat_id")
            if not sid:
                continue
            try:
                await c.request("DELETE", f"/mpki/api/v1/seat/{quote(str(sid), safe='')}",
                                params={"seat_type_id": "SERVER_SEAT", "business_unit_id": bu_id},
                                purpose=f"Release seat {sid}")
                released += 1
            except TLMError as e:
                _step(steps, f"Seat {sid} not released", "warn", e.message)
        if seats:
            _step(steps, "Seats released", "dry" if c.dry_run else "ok", f"{released} of {len(seats)} in {bu_name}")
        for i in range(7):
            try:
                await c.request("DELETE", f"/mpki/api/v1/business-unit/{bu_id}",
                                purpose=f"Delete business unit {bu_name}" + (f" · attempt {i + 1}" if i else ""),
                                waiting=(400, 403, 409) if i < 6 else ())
                _step(steps, "Business unit deleted", "dry" if c.dry_run else "ok", bu_name, id=bu_id)
                break
            except TLMError as e:
                if e.status in (400, 403, 409) and i < 6 and not c.dry_run:
                    await asyncio.sleep(10)     # deleted profiles / new BU: TLM needs a moment
                    continue
                _step(steps, "Business unit not deleted", "warn", f"{e.message}. Delete it in the console.")
                break
    _step(steps, "Not removed", "ok",
          "Certificate owner and any pool service user stay (they may be used elsewhere).")
    return {"ok": True, "dry_run": c.dry_run, "steps": steps}


# ------------------------------------------------------------------ find a certificate
def _looks_like_serial(q: str) -> bool:
    return 16 <= len(q) <= 64 and all(ch in "0123456789abcdefABCDEF" for ch in q)


async def find_certificate(c: TLMClient, q: str) -> dict:
    """Answer "which pool, system and profile does my certificate belong to?" by DNS name or serial."""
    q = (q or "").strip()
    if not q:
        raise PortalError("Enter a DNS name or a serial number")
    if _looks_like_serial(q):
        try:
            hits = [await c.get(f"/mpki/api/v1/certificate/{q.upper()}", purpose="Certificate by serial number")]
        except TLMError as e:
            if e.status in (400, 404):
                return {"query": q, "results": []}
            raise
    else:
        hits = c.items(await c.get("/mpki/api/v1/certificate-search",
                                   params={"common_name": q.lower(), "sort": "valid_from:desc", "limit": 20},
                                   purpose="Certificates by common name"))
    profiles = {p["id"]: p for p in await c.all_profiles(purpose="Profiles (pool tags) for the certificates")}
    results = []
    for x in hits[:10]:
        prof = profiles.get((x.get("profile") or {}).get("id"), {})
        details = x.get("custom_attribute_details")
        if details is None and x.get("id"):
            try:
                details = await c.get(f"/mpki/api/v1/custom-attributes/certificate/{x['id']}",
                                      params={"account_id": c.cfg.get("account_id")},
                                      purpose=f"Custom attributes of {x.get('common_name')}")
            except TLMError:
                details = []
        attrs = {a.get("name"): ", ".join(a.get("values") or []) for a in (details or []) if isinstance(a, dict)}
        owners = []
        for o in x.get("cert_owners") or []:
            if isinstance(o, dict):
                full = " ".join(v for v in (o.get("first_name"), o.get("last_name")) if v)
                owners.append(o.get("email") or o.get("name") or full or o.get("id"))
            elif o:
                owners.append(str(o))
        results.append({
            "common_name": x.get("common_name"), "serial_number": x.get("serial_number"), "status": x.get("status"),
            "valid_from": x.get("valid_from"), "valid_to": x.get("valid_to"),
            "pool": PL.read_tag(prof, PL.TAG_POOL) or None,
            "profile": (x.get("profile") or {}).get("name"), "profile_exists": bool(prof),
            "business_unit": (x.get("business_unit") or {}).get("name"),
            "system": (x.get("seat") or {}).get("seat_id"),
            "cost_center": attrs.get("Cost center") or PL.read_tag(prof, PL.TAG_CC) or None,
            "owner": ", ".join(o for o in owners if o) or PL.read_tag(prof, PL.TAG_OWNER) or None,
            "issuing_ca": x.get("issuing_ca_name") or (x.get("ica") or {}).get("id"),
            "custom_attributes": attrs,
            "tags": PL.extra_tags(prof),
        })
    return {"query": q, "results": results}
