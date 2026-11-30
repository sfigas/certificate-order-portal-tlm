"""Import + recover against the built-in mock TLM."""
import base64
import datetime as dt
import json

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from fastapi.testclient import TestClient

from app import main, mock_tlm, settings_store as ST

BU = "bu-default"


@pytest.fixture(autouse=True)
def fresh():
    mock_tlm.reset()
    ST.select(ST.MOCK_NAME)
    ST.save(ST.MOCK_NAME, {"send_changes": True})
    yield


@pytest.fixture
def c():
    return TestClient(main.app)


def _cert(cn, ca=False, eku=ExtendedKeyUsageOID.SERVER_AUTH, issuer_key=None, issuer_name=None):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    now = dt.datetime.now(dt.timezone.utc)
    b = (x509.CertificateBuilder().subject_name(name).issuer_name(issuer_name or name).public_key(key.public_key())
         .serial_number(x509.random_serial_number()).not_valid_before(now).not_valid_after(now + dt.timedelta(days=30))
         .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True))
    if not ca:
        b = b.add_extension(x509.ExtendedKeyUsage([eku]), critical=False)
        b = b.add_extension(x509.SubjectAlternativeName([x509.DNSName(cn)]), critical=False)
    return key, b.sign(issuer_key or key, hashes.SHA256())


def test_demo_smime_import_and_recover(c):
    r = c.post("/api/imports", json={"source": "demo", "kind": "smime", "identity": "Eva.Klein@example.com",
                                     "display_name": "Eva Klein", "business_unit_id": BU}).json()
    res = r["result"]
    assert res["ok"] and res["escrow"], res
    assert res["certificate"]["kind"] == "smime" and res["certificate"]["email"] == "eva.klein@example.com"
    assert res["seat_id"].startswith("eva.klein@example.com_")
    imp = next(x for x in r["calls"] if x["url"].endswith("/certificate-import?trap_seat_duplicate_error=false"))
    body = imp["request_body"][0]
    assert body["cert_type"] == "pkcs12" and "hidden" in body["password"] and "characters" in body["cert"]

    serial = res["certificate"]["serial_number"]
    listing = c.get(f"/api/imports?bu={BU}").json()["result"]
    row = next(x for x in listing["items"] if x["serial_number"] == serial)
    assert row["escrow"] and row["by_portal"] and row["kind"] == "smime"

    rr = c.post("/api/recover", json={"serial": serial}).json()
    rec = rr["result"]
    assert all(ok for _, ok in rec["checks"]) and len(rec["checks"]) == 3, rec["checks"]
    key, cert, _ = pkcs12.load_key_and_certificates(base64.b64decode(rec["p12_b64"]), rec["password"].encode())
    assert key is not None and format(cert.serial_number, "X") == serial
    # the console never shows the PKCS#12 or its password
    logged = json.dumps(rr["calls"])
    assert rec["password"] not in logged and rec["p12_b64"][:200] not in logged


def test_upload_p12_with_ca_bundle_imports_leaf_only(c):
    ca_key, ca = _cert("Old Root", ca=True)
    key, leaf = _cert("legacy-web.example.com", issuer_key=ca_key, issuer_name=ca.subject)
    p12 = pkcs12.serialize_key_and_certificates(b"x", key, leaf, [ca], serialization.BestAvailableEncryption(b"pw123"))
    res = c.post("/api/imports", json={"source": "upload", "filename": "web.p12", "password": "pw123",
                                       "file_b64": base64.b64encode(p12).decode(), "business_unit_id": BU}).json()["result"]
    assert res["ok"] and res["escrow"] and res["certificate"]["kind"] == "tls"
    assert any("CA certificates left out" in s["title"] for s in res["steps"])


def test_upload_wrong_password(c):
    key, leaf = _cert("x.example.com")
    p12 = pkcs12.serialize_key_and_certificates(b"x", key, leaf, None, serialization.BestAvailableEncryption(b"right"))
    r = c.post("/api/imports", json={"source": "upload", "filename": "x.p12", "password": "wrong",
                                     "file_b64": base64.b64encode(p12).decode(), "business_unit_id": BU})
    assert r.status_code == 400 and "Wrong password" in r.json()["error"]


def test_upload_pem_certificate_only_has_no_recovery(c):
    _, leaf = _cert("inventory.example.com")
    pem = leaf.public_bytes(serialization.Encoding.PEM)
    res = c.post("/api/imports", json={"source": "upload", "filename": "c.pem", "file_b64": base64.b64encode(pem).decode(),
                                       "business_unit_id": BU}).json()["result"]
    assert res["ok"] and not res["escrow"]
    r = c.post("/api/recover", json={"serial": res["certificate"]["serial_number"]})
    assert r.status_code == 400 and "escrowed" in r.json()["error"]


def test_ca_certificate_refused(c):
    _, ca = _cert("Some CA", ca=True)
    r = c.post("/api/imports", json={"source": "upload", "filename": "ca.pem", "business_unit_id": BU,
                                     "file_b64": base64.b64encode(ca.public_bytes(serialization.Encoding.PEM)).decode()})
    assert r.status_code == 400 and "CA certificate" in r.json()["error"]


def test_dry_run_sends_nothing(c):
    ST.save(ST.MOCK_NAME, {"send_changes": False})
    r = c.post("/api/imports", json={"source": "demo", "kind": "tls", "identity": "dry.example.com",
                                     "business_unit_id": BU}).json()
    assert r["result"]["dry_run"] and r["calls"][-1]["status"] == "DRY RUN"
    assert not any(x["common_name"] == "dry.example.com" for x in mock_tlm.STATE["certs"].values())


def test_seeded_legacy_certs_listed(c):
    items = c.get(f"/api/imports?bu={BU}").json()["result"]["items"]
    assert {x["kind"] for x in items} == {"smime", "tls"} and all(x["escrow"] for x in items)
    assert not any(x["seat_id"] == "www.shop.example.com" for x in items)   # pool certs are not discovery seats
