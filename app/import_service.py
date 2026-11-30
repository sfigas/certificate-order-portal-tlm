"""Import existing certificates into TLM and recover their escrowed private keys.

Tested live (demo tenant, Nov 2026):
  * POST /mpki/api/v1/certificate-import with a leaf-only PKCS#12 (S/MIME or TLS)
    -> import_status SUCCESS, issuing CA "EXTERNAL_CA", DISCOVERY_SEAT, no profile,
       escrow: true (TLM keeps the private key)
  * cert_type x509 (certificate only) imports too, escrow: false (nothing to recover)
  * a chain from a CA that is NOT registered in CA Manager works; a PKCS#12 that
    bundles CA certificates fails (invalid_hosted_type), so the portal imports the leaf only
  * POST /mpki/api/v1/certificate/escrow/recover/{serial} returns a new PKCS#12 with a
    one-time password; the recovered key is the imported one
"""
from __future__ import annotations

import asyncio
import base64
import datetime as dt
import json
import re
import secrets
import time

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from .pool_service import PortalError, _step
from .settings_store import DATA_DIR
from .tlm_client import TLMClient, TLMError

CA_DIR = DATA_DIR / "legacy-ca"
REGISTRY_DIR = DATA_DIR / "imports"
MAX_UPLOAD = 256 * 1024
KINDS = {"smime": "S/MIME", "tls": "TLS", "other": "Other"}


# ------------------------------------------------------------------ demo legacy CA
def _legacy_ca():
    """The portal's own "old PKI": a CA that TLM doesn't know, created once and kept in /data."""
    CA_DIR.mkdir(parents=True, exist_ok=True)
    kf, cf = CA_DIR / "ca-key.pem", CA_DIR / "ca-cert.pem"
    if kf.exists() and cf.exists():
        key = serialization.load_pem_private_key(kf.read_bytes(), None)
        return key, x509.load_pem_x509_certificate(cf.read_bytes())
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    name = x509.Name([x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Legacy PKI (demo)"),
                      x509.NameAttribute(NameOID.COMMON_NAME, "Legacy Demo CA")])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(days=1)).not_valid_after(now + dt.timedelta(days=3650))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=False, content_commitment=False, key_encipherment=False,
                                         data_encipherment=False, key_agreement=False, key_cert_sign=True,
                                         crl_sign=True, encipher_only=False, decipher_only=False), critical=True)
            .sign(key, hashes.SHA256()))
    kf.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                     serialization.NoEncryption()))
    kf.chmod(0o600)
    cf.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return key, cert


def _demo_cert(kind: str, identity: str, display_name: str):
    ca_key, ca = _legacy_ca()
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = dt.datetime.now(dt.timezone.utc)
    b = (x509.CertificateBuilder().issuer_name(ca.subject).public_key(key.public_key())
         .serial_number(x509.random_serial_number())
         .not_valid_before(now - dt.timedelta(hours=1)).not_valid_after(now + dt.timedelta(days=365))
         .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True))
    if kind == "smime":
        attrs = [x509.NameAttribute(NameOID.COMMON_NAME, display_name or identity.split("@")[0]),
                 x509.NameAttribute(NameOID.EMAIL_ADDRESS, identity)]
        b = (b.subject_name(x509.Name(attrs))
             .add_extension(x509.SubjectAlternativeName([x509.RFC822Name(identity)]), critical=False)
             .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.EMAIL_PROTECTION]), critical=False))
        usage = dict(digital_signature=True, key_encipherment=True)
    else:
        b = (b.subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, identity)]))
             .add_extension(x509.SubjectAlternativeName([x509.DNSName(identity)]), critical=False)
             .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False))
        usage = dict(digital_signature=True, key_encipherment=True)
    b = b.add_extension(x509.KeyUsage(content_commitment=False, data_encipherment=False, key_agreement=False,
                                      key_cert_sign=False, crl_sign=False, encipher_only=False,
                                      decipher_only=False, **usage), critical=True)
    return key, b.sign(ca_key, hashes.SHA256())


# ------------------------------------------------------------------ certificate helpers
def _kind(cert: x509.Certificate) -> str:
    try:
        eku = cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    except x509.ExtensionNotFound:
        return "other"
    if ExtendedKeyUsageOID.EMAIL_PROTECTION in eku:
        return "smime"
    if ExtendedKeyUsageOID.SERVER_AUTH in eku:
        return "tls"
    return "other"


def _san(cert: x509.Certificate) -> tuple[list[str], list[str]]:
    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        return san.get_values_for_type(x509.RFC822Name), san.get_values_for_type(x509.DNSName)
    except x509.ExtensionNotFound:
        return [], []


def _attr(name: x509.Name, oid) -> str:
    v = name.get_attributes_for_oid(oid)
    return str(v[0].value) if v else ""


def _summary(cert: x509.Certificate) -> dict:
    emails, dns = _san(cert)
    email = emails[0] if emails else _attr(cert.subject, NameOID.EMAIL_ADDRESS)
    return {
        "kind": _kind(cert), "common_name": _attr(cert.subject, NameOID.COMMON_NAME),
        "email": email, "dns_names": dns, "issuer": _attr(cert.issuer, NameOID.COMMON_NAME) or cert.issuer.rfc4514_string(),
        "serial_number": format(cert.serial_number, "X"),
        "valid_from": cert.not_valid_before_utc.strftime("%Y-%m-%d"),
        "valid_to": cert.not_valid_after_utc.strftime("%Y-%m-%d"),
        "thumbprint_sha1": cert.fingerprint(hashes.SHA1()).hex().upper(),
    }


def _spki(pub) -> str:
    der = pub.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    h = hashes.Hash(hashes.SHA256())
    h.update(der)
    return h.finalize().hex()


def _seat_id(s: dict) -> str:
    """Unique per certificate (an existing seat with another e-mail makes the import fail).
    TLM still stores the certificate's own e-mail."""
    base = s["email"] or (s["dns_names"] or [s["common_name"]])[0] or "imported"
    return f"{base}_{s['thumbprint_sha1'][:12].lower()}"


def _p12(key, cert, password: str) -> bytes:
    return pkcs12.serialize_key_and_certificates(b"imported", key, cert, None,
                                                  serialization.BestAvailableEncryption(password.encode()))


def _parse_upload(data: bytes, filename: str, password: str):
    """Return (key or None, leaf certificate, dropped CA certificate count)."""
    if len(data) > MAX_UPLOAD:
        raise PortalError("File too large (max. 256 KB)")
    text = data.lstrip()
    if text.startswith(b"-----BEGIN"):
        certs = [c for c in x509.load_pem_x509_certificates(text)] if b"CERTIFICATE" in text else []
        if not certs:
            raise PortalError("No certificate found in the PEM file")
        key = None
        m = re.search(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", text, re.S)
        if m:
            try:
                key = serialization.load_pem_private_key(m.group(0), password.encode() if password else None)
            except (ValueError, TypeError) as e:
                raise PortalError(f"The private key in the PEM file can't be read: {e}") from e
        leaf = _pick_leaf(certs, key)
        return key, leaf, len(certs) - 1
    try:
        key, cert, extra = pkcs12.load_key_and_certificates(data, password.encode() if password else None)
    except ValueError:
        try:
            return None, x509.load_der_x509_certificate(data), 0
        except ValueError:
            raise PortalError("Wrong password, or the file is not a PKCS#12 / PEM / DER certificate") from None
    if cert is None:
        raise PortalError("The PKCS#12 has no certificate")
    return key, cert, len(extra or [])


def _pick_leaf(certs: list, key) -> x509.Certificate:
    if key is not None:
        for c in certs:
            if _spki(c.public_key()) == _spki(key.public_key()):
                return c
    for c in certs:
        try:
            if not c.extensions.get_extension_for_class(x509.BasicConstraints).value.ca:
                return c
        except x509.ExtensionNotFound:
            return c
    return certs[0]


def _is_ca(cert: x509.Certificate) -> bool:
    try:
        return cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
    except x509.ExtensionNotFound:
        return False


# ------------------------------------------------------------------ registry (no secrets)
def _registry_file(cfg: dict):
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", cfg.get("name", "default")).strip("_") or "default"
    return REGISTRY_DIR / f"{safe}.json"


def _registry(cfg: dict) -> dict:
    try:
        return json.loads(_registry_file(cfg).read_text())
    except (OSError, ValueError):
        return {}


def _remember(cfg: dict, serial: str, entry: dict) -> None:
    """Public key fingerprint of each import, so a recovery can prove it got the same key back."""
    REGISTRY_DIR.mkdir(parents=True, exist_ok=True)
    reg = _registry(cfg)
    reg[serial.upper()] = entry
    _registry_file(cfg).write_text(json.dumps(reg, indent=1))


# ------------------------------------------------------------------ flows
async def import_cert(c: TLMClient, req: dict) -> dict:
    steps: list = []
    source = req.get("source", "demo")
    bu = (req.get("business_unit_id") or "").strip()
    if not bu:
        raise PortalError("Choose a business unit")

    # 1. the certificate
    dropped = 0
    if source == "demo":
        kind = req.get("kind", "smime")
        ident = (req.get("identity") or "").strip().lower()
        if kind == "smime" and not re.fullmatch(r"[^@\s]+@[a-z0-9.-]+\.[a-z]{2,}", ident):
            raise PortalError("Enter an e-mail address for the S/MIME certificate")
        if kind == "tls" and not re.fullmatch(r"(?=.{4,253}$)([a-z0-9-]{1,63}\.)+[a-z]{2,63}", ident):
            raise PortalError("Enter a DNS name for the TLS certificate")
        key, cert = _demo_cert(kind, ident, (req.get("display_name") or "").strip())
        _step(steps, "Legacy certificate created", "ok",
              f"{KINDS[kind]} certificate for {ident}, issued by the portal's Legacy Demo CA (a CA TLM "
              f"doesn't know, like your old PKI)")
    else:
        try:
            data = base64.b64decode(req.get("file_b64") or "", validate=True)
        except ValueError:
            raise PortalError("The uploaded file could not be read") from None
        if not data:
            raise PortalError("Choose a file to upload")
        key, cert, dropped = _parse_upload(data, req.get("filename", ""), req.get("password") or "")
        if _is_ca(cert):
            raise PortalError("This is a CA certificate. Import end-entity (S/MIME or TLS) certificates only.")
        _step(steps, "File read", "ok",
              f"{req.get('filename') or 'upload'}: {'certificate and private key' if key else 'certificate only, no private key'}")
    s = _summary(cert)
    if dropped:
        _step(steps, "CA certificates left out", "warn",
              f"{dropped} CA certificate(s) removed from the upload: TLM imports the end-entity certificate only "
              f"(a bundled CA makes the import fail)")

    # 2. the import call
    seat = _seat_id(s)
    item = {"business_unit_id": bu, "seat_id": seat,
            "notes": (req.get("notes") or "").strip() or f"Imported via Certificate Pool Portal ({KINDS[s['kind']]})"}
    if key is not None:
        pw = secrets.token_urlsafe(18)
        item.update(cert_type="pkcs12", cert=base64.b64encode(_p12(key, cert, pw)).decode(), password=pw)
    else:
        item.update(cert_type="x509", cert=base64.b64encode(cert.public_bytes(serialization.Encoding.PEM)).decode())
    dry = [{"import_status": "DRY RUN", "cert_type": item["cert_type"], "seat": {"seat_id": seat}}]
    try:
        res = await c.post("/mpki/api/v1/certificate-import", [item],
                           params={"trap_seat_duplicate_error": "false"}, dry_value=dry,
                           purpose=f"Import {KINDS[s['kind']]} certificate {s['email'] or s['common_name']}"
                                   f" ({'with private key' if key is not None else 'certificate only'})")
    except TLMError as e:
        hint = ""
        if e.status >= 500:
            hint = (" TLM answers 500 when the issuing CA is registered in CA Manager, or when the seat already "
                    "exists with another e-mail.")
        _step(steps, "Import refused", "fail", e.message + hint)
        return {"ok": False, "steps": steps, "certificate": s}
    r0 = (res or [{}])[0] if isinstance(res, list) else (res or {})
    if c.dry_run:
        _step(steps, "Import not sent", "dry", "Dry run is on (Settings → Send changing calls)")
        return {"ok": True, "dry_run": True, "steps": steps, "certificate": s, "seat_id": seat}
    if str(r0.get("import_status", "")).upper() != "SUCCESS":
        _step(steps, "Import refused", "fail", r0.get("error_message") or json.dumps(r0)[:300])
        return {"ok": False, "steps": steps, "certificate": s}
    _step(steps, "Imported into TLM", "ok",
          f"seat {r0.get('seat', {}).get('seat_id', seat)} ({r0.get('seat', {}).get('type', '')}), "
          f"issuer {r0.get('issuing_ca', '')}, status {r0.get('cert_status', '')}")

    _remember(c.cfg, s["serial_number"], {"spki_sha256": _spki(cert.public_key()), "kind": s["kind"],
                                          "source": source, "has_key": key is not None,
                                          "name": s["email"] or s["common_name"],
                                          "imported_at": time.strftime("%Y-%m-%d %H:%M")})

    # 3. read back: is the key escrowed?
    found = None
    for i in range(5):
        hits = c.items(await c.get("/mpki/api/v1/certificate-search", params={"serial_number": s["serial_number"]},
                                   purpose="Read the imported certificate back (escrow, seat)"))
        if hits:
            found = hits[0]
            break
        await asyncio.sleep(2)
    if found:
        esc = bool(found.get("escrow"))
        _step(steps, "Private key escrowed" if esc else "No private key in TLM", "ok" if esc else "warn",
              "TLM keeps the key: it can be recovered" if esc else
              "Certificate only: TLM shows and monitors it, nothing to recover")
    else:
        _step(steps, "Not yet in the certificate search", "warn", "TLM indexes new imports within a few seconds")
    return {"ok": True, "steps": steps, "certificate": s, "seat_id": seat,
            "escrow": bool(found and found.get("escrow")), "tlm": r0}


def _eku_kind(text: str) -> str:
    t = (text or "").lower()
    if "email" in t:
        return "smime"
    if "server" in t:
        return "tls"
    return "other"


async def list_imported(c: TLMClient, bu: str) -> dict:
    if not bu:
        return {"items": [], "total": 0}
    data = await c.get("/mpki/api/v1/certificate-search",
                       params={"business_unit_id": bu, "seat_type_id": "DISCOVERY_SEAT",
                               "sort": "valid_from:desc", "limit": 50},
                       purpose="Imported and discovered certificates in this business unit")
    reg = _registry(c.cfg)
    items = []
    for x in c.items(data):
        serial = str(x.get("serial_number") or "").upper()
        items.append({
            "common_name": x.get("common_name"), "serial_number": serial, "status": x.get("status"),
            "kind": _eku_kind(x.get("extended_key_usage")), "seat_id": (x.get("seat") or {}).get("seat_id"),
            "issuer": x.get("issuing_ca_name"), "valid_to": (x.get("valid_to") or "")[:10],
            "escrow": bool(x.get("escrow")), "notes": x.get("notes"), "by_portal": serial in reg,
        })
    total = data.get("total", len(items)) if isinstance(data, dict) else len(items)
    return {"items": items, "total": total}


async def recover(c: TLMClient, serial: str) -> dict:
    serial = re.sub(r"[^0-9A-Fa-f]", "", serial or "").upper()
    if len(serial) < 8:
        raise PortalError("Enter the certificate serial number (hex)")
    data = await c.post(f"/mpki/api/v1/certificate/escrow/recover/{serial}", None,
                        purpose="Recover the escrowed private key (PKCS#12)", hide=("certificate",))
    if c.dry_run:
        return {"dry_run": True, "serial_number": serial}
    p12_b64, pw = (data or {}).get("certificate", ""), (data or {}).get("pkcs12_password", "")
    try:
        key, cert, _ = pkcs12.load_key_and_certificates(base64.b64decode(p12_b64), pw.encode() if pw else None)
    except ValueError as e:
        raise PortalError(f"TLM returned a PKCS#12 the portal can't open: {e}") from e
    checks = [("Private key in the PKCS#12", key is not None)]
    if key is not None and cert is not None:
        checks.append(("Key belongs to the certificate", _spki(key.public_key()) == _spki(cert.public_key())))
    orig = _registry(c.cfg).get(serial)
    if key is not None and orig and orig.get("spki_sha256"):
        checks.append(("Same key the portal imported", _spki(key.public_key()) == orig["spki_sha256"]))
    s = _summary(cert) if cert is not None else {"common_name": serial}
    fname = re.sub(r"[^A-Za-z0-9@._-]+", "_", s.get("email") or s.get("common_name") or serial) + "-recovered.p12"
    return {"serial_number": serial, "certificate": s, "checks": checks, "p12_b64": p12_b64,
            "password": pw, "filename": fname, "known_import": bool(orig)}
