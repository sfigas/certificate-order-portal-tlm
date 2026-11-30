"""Simulated Trust Lifecycle Manager for offline demos.

Implements the subset of TLM REST endpoints the portal uses, with the same
paths and JSON shapes the portal expects from the real API. State lives in
memory and is reset with POST /mock/reset (or a container restart).

What it enforces like TLM does:
  * issuance is refused when a CN/SAN is outside the profile's allowed list
    (allowed_list entries and allowed_fqdn_regex rules)
  * the profile list has no filters: only limit/offset (max 200)
  * revoke / suspend / resume
  * certificate import (PKCS#12 with key -> escrowed, x509 -> no key), discovery seats,
    escrow recovery that returns a new PKCS#12 with a one-time password
What it does NOT simulate: seat licensing limits, roles and permissions,
rate limits, public CAs, approval workflows.
"""
from __future__ import annotations

import base64
import datetime as dt
import re
import secrets
import threading
import uuid

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from .pool_logic import namespace_from_allowed_list

app = FastAPI(title="Mock TLM", docs_url=None, redoc_url=None, openapi_url=None)
_lock = threading.RLock()

ACCOUNT = {"id": "acc-0001", "name": "Example Corp"}
TEMPLATES = {
    "rest_api": {"id": "tpl-generic-private-server", "name": "Generic Private Server Certificate"},
    "acme": {"id": "tpl-camgr-private-server", "name": "CA Manager Private Server Certificate"},
}
ICA = {"id": "7A1C3E5F0B2D4F6A8C0E2A4C6E8F0A1B", "name": "Example Issuing CA G1"}


def _err(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"errors": [{"code": code, "message": message}]}, status_code=status)


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------- mock CA
_ca_key = ec.generate_private_key(ec.SECP256R1())
_ca_name = x509.Name([x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Example Corp (mock)"),
                      x509.NameAttribute(NameOID.COMMON_NAME, ICA["name"])])
_ca_cert = (x509.CertificateBuilder().subject_name(_ca_name).issuer_name(_ca_name)
            .public_key(_ca_key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=1))
            .not_valid_after(dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=3650))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .sign(_ca_key, hashes.SHA256()))
CA_PEM = _ca_cert.public_bytes(serialization.Encoding.PEM).decode()


def _sign(csr_pem: str | None, cn: str, sans: list[str], days: int = 365):
    if csr_pem:
        csr = x509.load_pem_x509_csr(csr_pem.encode())
        pub = csr.public_key()
    else:
        pub = ec.generate_private_key(ec.SECP256R1()).public_key()
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)]))
            .issuer_name(_ca_name).public_key(pub).serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(minutes=5)).not_valid_after(now + dt.timedelta(days=days))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(s) for s in sans]), critical=False)
            .sign(_ca_key, hashes.SHA256()))
    return cert


# ---------------------------------------------------------------- state
STATE: dict = {}


def _profile(pid, name, method, bu, allowed=None, tags=None, regex=None, status="ACTIVE"):
    tpl = TEMPLATES[method]
    return {
        "id": pid, "name": name, "status": status, "enrollment_method": method,
        "authentication_method": "3rd_party_app" if method == "rest_api" else "none",
        "account_id": ACCOUNT["id"], "business_unit": {"id": bu["id"], "name": bu["name"]},
        "business_unit_id": bu["id"], "template": dict(tpl), "template_id": tpl["id"],
        "ica": dict(ICA), "seat_id_mapping": {"seat_id_source": "common_name"},
        "renewal_window_days": 30, "cert_delivery_format": "x509",
        "allowed_list": list(allowed or []), "allowed_fqdn_regex": list(regex or []),
        "tags": [{"name": t} for t in (tags or [])], "certificate_owner_ids": [],
        "custom_attributes_fields": [],
        "fields": [
            {"key": "common_name", "type": "subject", "required": True,
             "sources": [{"type": "request"}]},
            {"key": "dns_names", "type": "san", "multiple": True, "required": False,
             "sources": [{"type": "request"}]},
            {"key": "key_algorithm", "type": "key", "possible_values": ["RSA_2048", "RSA_3072", "EC_P256"]},
        ],
        "created_at": _now(),
    }


def reset() -> None:
    with _lock:
        default = {"id": "bu-default", "name": "Default Business Unit", "account": dict(ACCOUNT)}
        web = {"id": "bu-web", "name": "Team Web", "account": dict(ACCOUNT)}
        infra = {"id": "bu-infra", "name": "Team Infrastructure", "account": dict(ACCOUNT)}
        STATE.clear()
        STATE.update(
            bus={b["id"]: dict(b, admins=[], licensed_seats={"SERVER_SEAT": s})
                 for b, s in ((default, 500), (web, 50), (infra, 50))},
            profiles={},
            certs={},
            owners={o["id"]: o for o in (
                {"id": "own-anna", "first_name": "Anna", "last_name": "Berger", "email": "anna.berger@example.com"},
                {"id": "own-max", "first_name": "Max", "last_name": "Weber", "email": "max.weber@example.com"},
                {"id": "own-pki", "first_name": "PKI", "last_name": "Team", "email": "pki-team@example.com"},
            )},
            users={},
            seats={},          # bu_id -> {seat_id: {...}}
            custom_attributes=[{
                "id": "ca-costcenter", "name": "Cost center", "type": "DROP_DOWN_LIST", "required": False,
                "multi_select": False,
                "items": ["CC-1001 IT Infrastructure", "CC-2002 Manufacturing", "CC-3003 Research",
                          "CC-4711 Web Shop", "CC-5005 Logistics"],
            }],
        )
        P = STATE["profiles"]
        for p in (
            dict(_profile("ref-rest-0001", "REF-TLS-REST (reference)", "rest_api", default, tags=["reference"]),
                 custom_attributes_fields=[{"id": "ca-costcenter", "name": "Cost center", "type": "DROP_DOWN_LIST"}]),
            _profile("ref-acme-0001", "REF-TLS-ACME (reference)", "acme", default, tags=["reference"]),
            _profile("prof-webshop-rest", "POOL-webshop-REST", "rest_api", web,
                     allowed=["shop.example.com", "*.shop.example.com"],
                     tags=["pool:webshop", "cc:CC-4711 Web Shop", "owner:anna.berger@example.com"]),
            _profile("prof-webshop-acme", "POOL-webshop-ACME", "acme", web,
                     allowed=["shop.example.com", "*.shop.example.com"],
                     tags=["pool:webshop", "cc:CC-4711 Web Shop", "owner:anna.berger@example.com"]),
            _profile("prof-intranet-rest", "POOL-intranet-REST", "rest_api", infra,
                     allowed=["intranet.example.com", "*.intranet.example.com", "10.20.0.0/16"],
                     tags=["pool:intranet", "cc:CC-1001 IT Infrastructure", "owner:max.weber@example.com"]),
            _profile("prof-legacy", "Legacy-Servers", "rest_api", infra,
                     allowed=["legacy01.example.com", "mail.example.com"]),
        ):
            P[p["id"]] = p
        for cn, pid in (("www.shop.example.com", "prof-webshop-rest"), ("api.shop.example.com", "prof-webshop-rest"),
                        ("cdn.shop.example.com", "prof-webshop-acme"), ("wiki.intranet.example.com", "prof-intranet-rest")):
            _issue_record(pid, cn, [cn], None, [])
        for kind, ident in (("smime", "anna.berger@example.com"), ("smime", "max.weber@example.com"),
                            ("tls", "legacy-mail.example.com")):
            key, cert = _legacy_leaf(kind, ident)
            _import_record(cert, key, STATE["bus"]["bu-default"], f"{ident}_seed", "Seed: legacy PKI")


# ---------------------------------------------------------------- imported certificates (old PKI)
_legacy_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_legacy_name = x509.Name([x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Old Corporate PKI (mock)"),
                          x509.NameAttribute(NameOID.COMMON_NAME, "Old Corporate CA")])


def _legacy_leaf(kind: str, ident: str):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = dt.datetime.now(dt.timezone.utc)
    if kind == "smime":
        subj = [x509.NameAttribute(NameOID.COMMON_NAME, ident.split("@")[0].replace(".", " ").title()),
                x509.NameAttribute(NameOID.EMAIL_ADDRESS, ident)]
        san, eku = x509.RFC822Name(ident), ExtendedKeyUsageOID.EMAIL_PROTECTION
    else:
        subj, san, eku = [x509.NameAttribute(NameOID.COMMON_NAME, ident)], x509.DNSName(ident), ExtendedKeyUsageOID.SERVER_AUTH
    cert = (x509.CertificateBuilder().subject_name(x509.Name(subj)).issuer_name(_legacy_name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(days=200)).not_valid_after(now + dt.timedelta(days=165))
            .add_extension(x509.SubjectAlternativeName([san]), critical=False)
            .add_extension(x509.ExtendedKeyUsage([eku]), critical=False)
            .sign(_legacy_key, hashes.SHA256()))
    return key, cert


def _eku_text(cert) -> str:
    try:
        eku = cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    except x509.ExtensionNotFound:
        return ""
    names = {ExtendedKeyUsageOID.EMAIL_PROTECTION: "Email Protection",
             ExtendedKeyUsageOID.SERVER_AUTH: "Server Authentication",
             ExtendedKeyUsageOID.CLIENT_AUTH: "Client Authentication"}
    return ", ".join(names.get(o, o.dotted_string) for o in eku)


def _import_record(cert, key, bu: dict, seat_id: str, notes: str) -> dict:
    serial = format(cert.serial_number, "X")
    cn = cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
    issuer = cert.issuer.get_attributes_for_oid(NameOID.COMMON_NAME)
    try:
        emails = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.RFC822Name)
    except x509.ExtensionNotFound:
        emails = []
    rec = {
        "id": uuid.uuid4().hex, "serial_number": serial, "common_name": str(cn[0].value) if cn else "",
        "status": "issued",
        "valid_from": cert.not_valid_before_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "valid_to": cert.not_valid_after_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "profile": {}, "business_unit": {"id": bu["id"], "name": bu["name"]},
        "seat": {"seat_id": seat_id}, "seat_type": {"name": "DISCOVERY_SEAT"},
        "escrow": key is not None, "extended_key_usage": _eku_text(cert), "notes": notes,
        "issuing_ca_name": str(issuer[0].value) if issuer else cert.issuer.rfc4514_string(),
        "ca_vendor": "", "cert_owners": [], "custom_attribute_details": [], "email": emails[0] if emails else None,
        "certificate": cert.public_bytes(serialization.Encoding.PEM).decode(),
        "_key": key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                  serialization.NoEncryption()) if key is not None else None,
    }
    STATE["certs"][serial] = rec
    return rec


def _public_cert(c: dict, drop=()) -> dict:
    return {k: v for k, v in c.items() if not k.startswith("_") and k not in drop}


def _issue_record(pid, cn, sans, csr, custom_attributes):
    p = STATE["profiles"][pid]
    cert = _sign(csr, cn, sans)
    serial = format(cert.serial_number, "X")
    rec = {
        "id": uuid.uuid4().hex, "serial_number": serial, "common_name": cn, "status": "issued",
        "valid_from": cert.not_valid_before_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "valid_to": cert.not_valid_after_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "profile": {"id": pid, "name": p["name"]}, "business_unit": dict(p["business_unit"]),
        "seat": {"seat_id": cn}, "seat_type": {"name": "SERVER_SEAT"}, "escrow": False,
        "extended_key_usage": "Server Authentication", "issuing_ca_name": ICA["name"], "ica": {"id": ICA["id"]},
        "cert_owners": [{"id": o, "email": STATE["owners"].get(o, {}).get("email")} for o in p.get("certificate_owner_ids") or []],
        "dns_names": sans, "custom_attribute_details": [],
        "certificate": cert.public_bytes(serialization.Encoding.PEM).decode(),
        "delivery_format": "x509",
    }
    STATE["certs"][serial] = rec
    STATE.setdefault("seats", {}).setdefault(p["business_unit_id"], {}).setdefault(cn, {
        "id": uuid.uuid4().hex, "identifier": cn, "seat_type_name": "Server seat", "active": True,
        "business_unit": {"id": p["business_unit_id"], "name": p["business_unit"]["name"]}})
    return rec


reset()


# ---------------------------------------------------------------- helpers
def _public_profile(p):
    keys = ("id", "name", "status", "enrollment_method", "authentication_method", "business_unit",
            "business_unit_id", "template", "ica", "allowed_list", "tags", "created_at", "account_id",
            "custom_attributes_fields")
    out = {k: p.get(k) for k in keys}
    out["business_unit_name"] = (p.get("business_unit") or {}).get("name")
    return out


def _allowed(p, name: str) -> bool:
    allowed = p.get("allowed_list") or []
    rules = p.get("allowed_fqdn_regex") or []
    if not allowed and not rules:
        return True  # no restriction configured
    if namespace_from_allowed_list(allowed).covers(name):
        return True
    for r in rules:
        try:
            if re.fullmatch(r.get("pattern", ""), name):
                return True
        except re.error:
            continue
    return False


async def _json(request: Request):
    try:
        return await request.json()
    except ValueError:
        return None


# ---------------------------------------------------------------- account
@app.get("/account/api/v1/user/me")
def me(request: Request):
    if request.headers.get("x-api-key") in (None, ""):
        return _err(401, "unauthorized", "Missing API key")
    return {"id": "usr-0001", "friendly_name": "Pool portal (mock)", "email": "pki-team@example.com",
            "type": "service", "accounts": [dict(ACCOUNT)], "access_scope": "account",
            "roles": ["EM_EPKI_ACCOUNT_ADMIN"]}


@app.post("/account/api/v1/user", status_code=201)
async def create_user(request: Request):
    b = await _json(request) or {}
    if not b.get("friendly_name"):
        return _err(400, "invalid_input", "friendly_name is required")
    uid = uuid.uuid4().hex
    u = {"id": uid, "friendly_name": b["friendly_name"], "email": b.get("email"), "roles": b.get("roles", []),
         "accounts": b.get("accounts", []), "api_token": {"id": uuid.uuid4().hex,
                                                          "token": secrets.token_hex(24)}}
    STATE["users"][uid] = u
    return u


# ---------------------------------------------------------------- certificate templates (console endpoints)
def _tpl_field(key, optional, source, value=None, multiple=False):
    src = {"source": source, "optional": optional, "multi_value": multiple}
    if value is not None:
        src["value"] = value
    return {"key": key, "optional": optional, "multiple": multiple, "type": "string", "sources": [src]}


def _template_full(t: dict) -> dict:
    acme = t["id"] == TEMPLATES["acme"]["id"]
    fields = [_tpl_field("subject.common_name", False, "entered_by_user_during_enrollment"),
              _tpl_field("subject.organization_name", True, "fixed_value"),
              _tpl_field("extensions.san.dns_names", False, "entered_by_user_during_enrollment", multiple=True),
              _tpl_field("extensions.san.ip_addresses", True, "entered_by_user_during_enrollment", multiple=True),
              _tpl_field("validity.duration_unit", False, "fixed_value", "days"),
              _tpl_field("validity.duration_value", False, "fixed_value", 365),
              _tpl_field("csr", False, "entered_by_user_during_enrollment"),
              _tpl_field("key_size", False, "fixed_value", "RSA 2048"),
              _tpl_field("extensions.extended_key_usage.additional_values", True, "fixed_value", "server_authentication"),
              _tpl_field("extensions.microsoft_certificate_template_name.additional_values", True, "fixed_value", "DomainController")]
    flows = [{"enrollment_method": {"id": "rest_api"}, "authentication_methods": [{"id": "third_party_app"}]}]
    if acme:
        flows.append({"enrollment_method": {"id": "acme"}, "authentication_methods": [{"id": "no_auth"}]})
    return {**t, "cert_type": "end_entity", "trust_type": "private", "flows": flows, "fields": fields}


@app.get("/mpki/ui-api/v1/template")
def list_templates(limit: int = 20, offset: int = 0, account_id: str = ""):
    items = [_template_full(t) for t in TEMPLATES.values()]
    return {"total": len(items), "offset": offset, "limit": limit, "items": items[offset:offset + limit]}


@app.get("/mpki/ui-api/v1/template/{tid}")
def get_template(tid: str):
    t = next((t for t in TEMPLATES.values() if t["id"] == tid), None)
    return _template_full(t) if t else _err(404, "entity_not_found", "Template not found")


# ---------------------------------------------------------------- CA Manager
@app.get("/certificate-authority/api/v1/ca")
def list_cas(limit: int = 20, offset: int = 0, account_id: str = ""):
    items = [{"id": "0F1E2D3C4B5A69788796A5B4C3D2E1F0", "name": "Example Root CA", "cert_type": "root", "status": "active"},
             {**ICA, "cert_type": "intermediate", "status": "active"},
             {"id": "5B6C7D8E9FA0B1C2D3E4F5061728394A", "name": "Example Device CA G1", "cert_type": "intermediate",
              "status": "active"}]
    return {"total": len(items), "offset": offset, "limit": limit, "items": items[offset:offset + limit]}


# ---------------------------------------------------------------- business units
@app.get("/mpki/api/v1/business-unit")
def list_bus(limit: int = 100):
    items = [{k: v for k, v in b.items() if k != "admins"} for b in STATE["bus"].values()]
    return {"total": len(items), "items": items[:limit]}


@app.post("/mpki/api/v1/business-unit", status_code=201)
async def create_bu(request: Request):
    b = await _json(request) or {}
    name = (b.get("name") or "").strip()
    if not name or not (b.get("account") or {}).get("id"):
        return _err(400, "invalid_input", "name and account.id are required")
    if any(x["name"].lower() == name.lower() for x in STATE["bus"].values()):
        return _err(400, "duplicate_name", f"Business unit '{name}' already exists")
    bu = {"id": "bu-" + uuid.uuid4().hex[:12], "name": name, "account": dict(ACCOUNT),
          "admins": [], "licensed_seats": {"SERVER_SEAT": 0}}
    STATE["bus"][bu["id"]] = bu
    return {k: v for k, v in bu.items() if k != "admins"}


@app.put("/mpki/api/v1/business-unit/{bu_id}/admin")
async def bu_admin(bu_id: str, request: Request):
    b = await _json(request) or {}
    if bu_id not in STATE["bus"]:
        return _err(404, "not_found", "Business unit not found")
    STATE["bus"][bu_id]["admins"].append(b.get("id"))
    return Response(status_code=204)


@app.put("/mpki/api/v1/business-unit/{bu_id}/licensed-seats")
async def bu_seats(bu_id: str, request: Request):
    b = await _json(request) or []
    if bu_id not in STATE["bus"]:
        return _err(404, "not_found", "Business unit not found")
    for s in b:
        STATE["bus"][bu_id]["licensed_seats"][s.get("id", "SERVER_SEAT")] = int(s.get("licensed_amount", 0))
    return {"id": bu_id, "licensed_seats": [{"id": k, "licensed_amount": v}
                                            for k, v in STATE["bus"][bu_id]["licensed_seats"].items()]}


# ---------------------------------------------------------------- profiles
@app.get("/mpki/api/v2/profile")
def list_profiles(limit: int = 20, offset: int = 0):
    if limit > 200:
        return _err(400, "pagination_limit_exceeded", "limit must be 200 or less")
    items = [_public_profile(p) for p in STATE["profiles"].values()]
    return {"total": len(items), "offset": offset, "limit": limit, "items": items[offset:offset + limit]}


@app.get("/mpki/api/v2/profile/{pid}")
def get_profile_v2(pid: str):
    p = STATE["profiles"].get(pid)
    return _public_profile(p) if p else _err(404, "not_found", "Profile not found")


@app.get("/mpki/ui-api/v1/profile/{pid}")
def get_profile_full(pid: str):
    p = STATE["profiles"].get(pid)
    return p if p else _err(404, "not_found", "Profile not found")


def _validate_profile_body(b: dict):
    if (b.get("allowed_list") or b.get("allowed_ip_fqdn")) and b.get("allowed_fqdn_regex"):
        return "Only one of allowedIpFqdn or allowedFqdnRegex can be provided"   # live TLM rule
    for k in ("name", "template_id", "enrollment_method", "business_unit_id", "fields"):
        if not b.get(k):
            return f"{k} is required"
    if not (b.get("ica") or {}).get("id"):
        return "ica.id is required"
    if b["business_unit_id"] not in STATE["bus"]:
        return "business_unit_id: business unit not found"
    for r in b.get("allowed_fqdn_regex") or []:
        try:
            re.compile(r.get("pattern", ""))
        except re.error:
            return f"allowed_fqdn_regex: invalid pattern {r.get('pattern')}"
    return None


def _store_profile(pid: str, b: dict, created_at: str | None = None):
    bu = STATE["bus"][b["business_unit_id"]]
    method = b["enrollment_method"]
    p = _profile(pid, b["name"], method if method in TEMPLATES else "rest_api",
                 bu, allowed=b.get("allowed_list") or b.get("allowed_ip_fqdn"), regex=b.get("allowed_fqdn_regex"),
                 tags=[t if isinstance(t, str) else t.get("name") for t in (b.get("tags") or [])])
    p.update(fields=b["fields"], seat_id_mapping=b.get("seat_id_mapping") or p["seat_id_mapping"],
             custom_attributes_fields=b.get("custom_attributes_fields") or [],
             certificate_owner_ids=b.get("certificate_owner_ids") or [], description=b.get("description", ""))
    if created_at:
        p["created_at"] = created_at
    STATE["profiles"][pid] = p
    return p


# Tests: the next N profile POSTs into a BU answer like live TLM right after the BU was created
# (404 "not found in allowed businessUnits", nothing stored).
NEW_BU_LAG = {"profile_posts": 0}


@app.post("/mpki/api/v1/profile", status_code=201)
async def create_profile(request: Request):
    b = await _json(request) or {}
    err = _validate_profile_body(b)
    if err:
        return _err(400, "invalid_input", err)
    if NEW_BU_LAG["profile_posts"] > 0:
        NEW_BU_LAG["profile_posts"] -= 1
        return _err(404, "entity_not_found", f"Profile with id {{{uuid.uuid4()}}} not found in allowed "
                                             f"businessUnits: [bu-default, bu-web, bu-infra]")
    if any(p["name"].lower() == b["name"].lower() for p in STATE["profiles"].values()):
        return _err(400, "duplicate_name", f"Profile name '{b['name']}' already exists")
    with _lock:
        return _store_profile("prof-" + uuid.uuid4().hex[:12], b)


@app.put("/mpki/api/v1/profile/{pid}")
async def update_profile(pid: str, request: Request):
    old = STATE["profiles"].get(pid)
    if not old:
        return _err(404, "not_found", "Profile not found")
    b = await _json(request) or {}
    err = _validate_profile_body(b)
    if err:
        return _err(400, "invalid_input", err)
    with _lock:
        return _store_profile(pid, b, old.get("created_at"))


@app.delete("/mpki/api/v1/profile/{pid}")
def delete_profile_public(pid: str):
    return _err(405, "client_error", "Method not allowed")


@app.delete("/mpki/ui-api/v1/profile/{pid}")
def delete_profile(pid: str):
    if pid not in STATE["profiles"]:
        return JSONResponse({"status": "ENTITY_NOT_FOUND", "message": f"Profile with id {{{pid}}} not found"}, 404)
    with _lock:
        STATE["profiles"].pop(pid)
    return Response(status_code=204)


@app.get("/mpki/api/v1/business-unit/{bu_id}")
def get_bu(bu_id: str):
    b = STATE["bus"].get(bu_id)
    if not b:
        return _err(404, "not_found", "Business unit not found")
    created = len(STATE["seats"].get(bu_id, {}))
    return {"id": bu_id, "name": b["name"], "active": True, "account": b["account"], "admins": [],
            "available_seats_stats": [{"type": "SERVER_SEAT", "display_name": "Server seat",
                                       "licensed_amount": b["licensed_seats"].get("SERVER_SEAT", 0),
                                       "allocated_amount": 0, "created_amount": created}]}


@app.get("/mpki/api/v1/seat")
def list_seats(business_unit_id: str = "", limit: int = 50):
    items = list(STATE["seats"].get(business_unit_id, {}).values())
    return {"total": len(items), "items": items[:limit]}


@app.delete("/mpki/api/v1/seat/{seat_id}")
def delete_seat(seat_id: str, business_unit_id: str = "", seat_type_id: str = ""):
    if STATE["seats"].get(business_unit_id, {}).pop(seat_id, None) is None:
        return _err(404, "not_found", "Seat not found")
    return Response(status_code=204)


@app.delete("/mpki/api/v1/business-unit/{bu_id}")
def delete_bu(bu_id: str):
    if bu_id not in STATE["bus"]:
        return _err(404, "not_found", "Business unit not found")
    if any(p["business_unit_id"] == bu_id for p in STATE["profiles"].values()):
        return _err(400, "bu_not_empty", "Business unit still has profiles")
    if STATE["seats"].get(bu_id):
        return _err(400, "internal_service_error", "")      # live TLM: BU with seats can't be deleted
    STATE["bus"].pop(bu_id)
    return Response(status_code=204)


@app.post("/mpki/api/v1/acme-credentials/recreate")
async def acme_recreate(request: Request):
    b = await _json(request) or {}
    p = STATE["profiles"].get(b.get("profileId", ""))
    if not p or p["enrollment_method"] != "acme":
        return _err(400, "invalid_input", "profileId must be an ACME profile")
    return {"eab_kid": secrets.token_urlsafe(24), "eab_hmac": secrets.token_urlsafe(48),
            "directory_url": f"https://mock.tlm.local/mpki/api/v1/acme/v2/directory/{uuid.uuid4().hex[:16]}"}


# ---------------------------------------------------------------- metadata
@app.get("/mpki/api/v1/custom-attributes")
def custom_attributes(account_id: str = ""):
    return {"total": len(STATE["custom_attributes"]), "items": STATE["custom_attributes"]}


@app.get("/mpki/api/v1/certificate-owners")
def owners(account_id: str = "", limit: int = 100):
    items = list(STATE["owners"].values())
    return {"total": len(items), "items": items[:limit]}


@app.post("/mpki/api/v1/certificate-owners", status_code=201)
async def create_owner(request: Request):
    b = await _json(request) or {}
    o = (b.get("certificate_owner") or {})
    email = (o.get("email") or "").strip().lower()
    if not email or "@" not in email:
        return _err(400, "invalid_input", "certificate_owner.email is required")
    for x in STATE["owners"].values():
        if x["email"] == email:
            return _err(400, "duplicate", f"Certificate owner {email} already exists")
    rec = {"id": "own-" + uuid.uuid4().hex[:8], "first_name": o.get("first_name", ""),
           "last_name": o.get("last_name", ""), "email": email}
    STATE["owners"][rec["id"]] = rec
    return rec


# ---------------------------------------------------------------- certificates
@app.post("/mpki/api/v1/certificate", status_code=201)
async def issue(request: Request):
    b = await _json(request) or {}
    pid = (b.get("profile") or {}).get("id", "")
    p = STATE["profiles"].get(pid)
    if not p:
        return _err(400, "invalid_input", "profile.id: profile not found")
    if p["status"] != "ACTIVE":
        return _err(400, "invalid_profile", "Profile is not active")
    attrs = b.get("attributes") or {}
    cn = ((attrs.get("subject") or {}).get("common_name") or "").lower()
    sans = [s.lower() for s in (((attrs.get("extensions") or {}).get("san") or {}).get("dns_names") or [])]
    if not cn:
        return _err(400, "invalid_input", "attributes.subject.common_name is required")
    sans = sans or [cn]
    STATE["seats"].setdefault(p["business_unit_id"], {}).setdefault(cn, {
        "id": uuid.uuid4().hex, "identifier": cn, "seat_type_name": "Server seat", "active": True,
        "business_unit": {"id": p["business_unit_id"], "name": p["business_unit"]["name"]}})
    allowed_attrs = {str(f.get("id")) for f in p.get("custom_attributes_fields") or []}
    for a in b.get("custom_attributes") or []:
        if str(a.get("id")) not in allowed_attrs:
            return _err(500, "internal_service_error", f"Not expected custom attribute id={a.get('id')} from profile")
    for name in [cn] + sans:
        if not _allowed(p, name):
            return _err(400, "invalid_attribute_value",
                        f"'{name}' is not allowed by the allowed list of profile {p['name']}")
    with _lock:
        rec = _issue_record(pid, cn, sans, b.get("csr"), b.get("custom_attributes") or [])
    out = {k: rec[k] for k in ("serial_number", "delivery_format", "certificate")}
    out["chain"] = [CA_PEM] if b.get("include_ca_chain") else None
    return out


@app.get("/mpki/api/v1/certificate-search")
def search(profile_id: str = "", common_name: str = "", status: str = "", limit: int = 20, offset: int = 0,
           sort: str = "", business_unit_id: str = "", seat_type_id: str = "", serial_number: str = ""):
    if limit > 100:
        return _err(400, "pagination_limit_exceeded", "limit must be 100 or less")
    items = [_public_cert(c, ("certificate", "custom_attribute_details"))
             for c in STATE["certs"].values()
             if (not profile_id or c["profile"].get("id") == profile_id)
             and (not common_name or c["common_name"].lower() == common_name.lower())
             and (not status or c["status"] == status)
             and (not business_unit_id or c["business_unit"]["id"] == business_unit_id)
             and (not seat_type_id or c.get("seat_type", {}).get("name") == seat_type_id)
             and (not serial_number or c["serial_number"] == serial_number.upper())]
    items.sort(key=lambda c: c["valid_from"], reverse=sort.endswith(":desc"))
    return {"total": len(items), "offset": offset, "limit": limit, "items": items[offset:offset + limit]}


def _cert_by_id(cid: str):
    return next((c for c in STATE["certs"].values() if c["id"] == cid), None)


@app.get("/mpki/api/v1/custom-attributes/certificate/{cid}")
def cert_attrs(cid: str, account_id: str = ""):
    c = _cert_by_id(cid)
    if not account_id or not c:
        return _err(400, "invalid_input_field", "Wrong input or input format.")
    return c["custom_attribute_details"]


@app.put("/mpki/api/v1/custom-attributes/certificate/{cid}")
async def cert_attrs_put(cid: str, request: Request):
    c = _cert_by_id(cid)
    b = await _json(request) or {}
    if not c or not b.get("account_id"):
        return _err(400, "invalid_input_field", "Wrong input or input format.")
    defs = {a["id"]: a for a in STATE["custom_attributes"]}
    for a in b.get("custom_attributes_request") or []:
        d = defs.get(a.get("id"))
        if not d:
            return _err(400, "invalid_input_field", f"Unknown custom attribute {a.get('id')}")
        if d.get("items") and a.get("value") not in d["items"]:
            return _err(400, "invalid_input_field", f"Value not allowed for {d['name']}")
        c["custom_attribute_details"] = [x for x in c["custom_attribute_details"] if x["id"] != d["id"]] + \
            [{"id": d["id"], "name": d["name"], "type": d["type"].lower(), "values": [a.get("value")]}]
    return Response(status_code=200)


@app.get("/mpki/api/v1/certificate/{serial}")
def get_cert(serial: str):
    c = STATE["certs"].get(serial.upper())
    return _public_cert(c) if c else _err(404, "not_found", "Certificate not found")


@app.post("/mpki/api/v1/certificate-import")
async def cert_import(request: Request, trap_seat_duplicate_error: str = "false"):
    body = await _json(request)
    if not isinstance(body, list) or not body:
        return _err(400, "invalid_input", "Body must be a JSON array of certificates")
    out = []
    for it in body:
        bu = STATE["bus"].get(it.get("business_unit_id", ""))
        if not bu:
            return _err(400, "invalid_input", "business_unit_id: business unit not found")
        try:
            raw = base64.b64decode(it.get("cert") or "")
            if it.get("cert_type") == "pkcs12":
                key, cert, extra = pkcs12.load_key_and_certificates(raw, (it.get("password") or "").encode() or None)
                if extra:
                    return JSONResponse({"status": "invalid_hosted_type"}, status_code=400)
            elif it.get("cert_type") == "x509":
                key, cert = None, (x509.load_pem_x509_certificate(raw) if raw.lstrip().startswith(b"-----")
                                   else x509.load_der_x509_certificate(raw))
            else:
                return _err(400, "invalid_input", "cert_type must be x509 or pkcs12")
        except ValueError:
            out.append({"cert_type": it.get("cert_type"), "import_status": "FAILED",
                        "error_message": "Certificate could not be read (wrong password or format)"})
            continue
        serial = format(cert.serial_number, "X")
        if serial in STATE["certs"]:
            out.append({"cert_type": it.get("cert_type"), "import_status": "FAILED",
                        "error_message": "Certificate already exists"})
            continue
        with _lock:
            rec = _import_record(cert, key, bu, it.get("seat_id") or serial, it.get("notes") or "")
        out.append({"cert_type": it.get("cert_type"), "issuing_ca": "EXTERNAL_CA",
                    "seat": {"seat_id": rec["seat"]["seat_id"], "type": "DISCOVERY_SEAT",
                             **({"email": rec["email"]} if rec.get("email") else {})},
                    "import_status": "SUCCESS", "business_unit": {"id": bu["id"], "name": bu["name"]},
                    "cert_status": "issued"})
    return out


@app.post("/mpki/api/v1/certificate/escrow/recover/{serial}")
def escrow_recover(serial: str):
    c = STATE["certs"].get(serial.upper())
    if not c:
        return _err(404, "not_found", "Certificate not found")
    if not c.get("_key"):
        return _err(400, "invalid_input", "No escrowed private key for this certificate")
    pw = secrets.token_urlsafe(12)
    key = serialization.load_pem_private_key(c["_key"], None)
    cert = x509.load_pem_x509_certificate(c["certificate"].encode())
    p12 = pkcs12.serialize_key_and_certificates(b"recovered", key, cert, None,
                                                serialization.BestAvailableEncryption(pw.encode()))
    return {"delivery_format": "pkcs12", "certificate": base64.b64encode(p12).decode(), "pkcs12_password": pw}


@app.put("/mpki/api/v1/certificate/{serial}/revoke")
async def revoke(serial: str, request: Request):
    c = STATE["certs"].get(serial.upper())
    if not c:
        return _err(404, "not_found", "Certificate not found")
    b = await _json(request) or {}
    reason = b.get("revocation_reason") or "unspecified"
    if c["status"] == "revoked":
        return _err(400, "invalid_status", "Certificate is already revoked")
    c["status"] = "suspended" if reason == "certificate_hold" else "revoked"
    c["revocation_reason"] = reason
    return Response(status_code=204)


@app.delete("/mpki/api/v1/certificate/{serial}/revoke")
def resume(serial: str):
    c = STATE["certs"].get(serial.upper())
    if not c:
        return _err(404, "not_found", "Certificate not found")
    if c["status"] != "suspended":
        return _err(400, "invalid_status", "Only suspended certificates can be resumed")
    c["status"] = "issued"
    c.pop("revocation_reason", None)
    return Response(status_code=204)
