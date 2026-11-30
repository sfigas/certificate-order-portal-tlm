"""End-to-end against the built-in mock TLM (what the demo shows)."""
import pytest
from fastapi.testclient import TestClient

from app import main, mock_tlm, settings_store as ST


@pytest.fixture(autouse=True)
def fresh():
    mock_tlm.reset()
    ST.select(ST.MOCK_NAME)
    ST.save(ST.MOCK_NAME, {"send_changes": True, "profile_source": "clone",
                           "tag_fields": ST._mock_config()["tag_fields"]})
    yield


@pytest.fixture
def c():
    return TestClient(main.app)


ORDER = {"pool": "payments", "cost_center": "CC-3003 Research", "owner_id": "own-max",
         "dns": [{"domain": "pay.example.com", "subdomains": True}], "ips": ["10.30.0.0/24"],
         "methods": ["rest_api", "acme"], "bu_mode": "new", "service_user": True}


def test_meta(c):
    r = c.get("/api/meta").json()
    m = r["result"]
    assert "CC-4711 Web Shop" in m["cost_centers"]
    assert {x["id"] for x in m["methods"] if x["ready"]} == {"rest_api", "acme"}
    assert any(call["url"].endswith("/mpki/api/v1/business-unit?limit=100") for call in r["calls"])


def test_check_conflicts(c):
    bad = dict(ORDER, pool="webshop", dns=[{"domain": "api.shop.example.com", "subdomains": False}], ips=["10.20.1.1"])
    res = c.post("/api/pools/check", json=bad).json()["result"]
    assert not res["ok"]
    text = str(res["findings"])
    assert "already used" in text and "shop.example.com" in text and "10.20.0.0/16" in text


def test_non_pool_profile_overlap(c):
    res = c.post("/api/pools/check", json=dict(ORDER, dns=["mail.example.com"], ips=[])).json()["result"]
    assert not res["ok"] and res["findings"][0]["profile"] == "Legacy-Servers"


def test_create_issue_change_revoke(c):
    r = c.post("/api/pools", json=ORDER).json()
    res = r["result"]
    assert res["ok"], res
    assert [p["name"] for p in res["profiles"]] == ["POOL-payments-REST", "POOL-payments-ACME"]
    assert any(s["title"] == "Check what TLM stored" for s in res["steps"])     # new BU: no read-back wait
    titles = [g["title"] for g in res["credentials"]]
    assert any("ACME" in t for t in titles) and any("API key" in t for t in titles)
    # secrets are masked in the console log
    assert all("(masked)" in str(x["response_body"]) for x in r["calls"] if "acme-credentials" in x["url"])

    pools = c.get("/api/pools").json()["result"]["pools"]
    pay = next(p for p in pools if p["name"] == "payments")
    assert "*.pay.example.com" in pay["namespace"] and pay["cost_center"] == "CC-3003 Research"
    rest_id = next(p["id"] for p in pay["profiles"] if p["method"] == "rest_api")

    ok = c.post("/api/test-issue", json={"profile_id": rest_id, "fqdn": "a.b.pay.example.com",
                                         "cost_center": "CC-3003 Research"}).json()["result"]
    assert ok["issued"]
    no = c.post("/api/test-issue", json={"profile_id": rest_id, "fqdn": "x.shop.example.com"}).json()["result"]
    assert not no["issued"] and "allowed list" in no["reason"]

    # the same order again creates nothing (pool is complete)
    again = c.post("/api/pools", json=ORDER).json()["result"]
    assert again["ok"] and again["profiles"] == [] and again["check"]["resume"]["missing"] == []

    ch = c.put("/api/pools/payments", json={"dns": [{"domain": "pay2.example.com", "subdomains": True}], "ips": [],
                                            "cost_center": "CC-5005 Logistics", "owner_email": "new.owner@example.com"}).json()
    assert ch["result"]["ok"], ch
    pay = next(p for p in c.get("/api/pools").json()["result"]["pools"] if p["name"] == "payments")
    assert pay["namespace"] == ["*.pay2.example.com"] and pay["owner"] == "new.owner@example.com"
    # no IPs -> strict regex rule, namespace kept in ns: tags
    from app import mock_tlm as M
    pp = next(x for x in M.STATE["profiles"].values() if x["name"] == "POOL-payments-REST")
    assert pp["allowed_list"] == [] and pp["allowed_fqdn_regex"] and "ns:*.pay2.example.com" in [t["name"] for t in pp["tags"]]

    # change into another pool's namespace is refused
    bad = c.put("/api/pools/payments", json={"dns": ["intranet.example.com"], "ips": [], "cost_center": "x",
                                             "owner_id": "own-max"}).json()["result"]
    assert not bad["ok"]

    rv = c.post("/api/revoke", json={"serial": ok["serial_number"]}).json()
    assert rv["result"]["revoked"]


def test_template_mode(c):
    ST.save(ST.MOCK_NAME, {"profile_source": "template", "send_changes": True})
    assert c.post("/api/settings/export-templates").json()["result"]["exported"] == ["REST API", "ACME"]
    r = c.post("/api/pools", json=dict(ORDER, pool="tpl", dns=["tpl.example.com"], ips=[], methods=["rest_api"],
                                       service_user=False)).json()
    assert r["result"]["ok"]
    assert not any("ui-api" in x["url"] for x in r["calls"])   # only public API calls


def test_dry_run_sends_nothing(c):
    ST.save(ST.MOCK_NAME, {"send_changes": False})
    r = c.post("/api/pools", json=ORDER).json()
    assert r["result"]["ok"] and r["result"]["dry_run"]
    assert {x["status"] for x in r["calls"] if x["method"] != "GET"} == {"DRY RUN"}
    assert not any(p["name"] == "payments" for p in c.get("/api/pools").json()["result"]["pools"])


def test_api_key_never_returned(c):
    ST.save("Lab", {"mode": "live", "host": "https://example.invalid/", "api_key": "SECRETKEY1234567890"})
    body = c.get("/api/settings").text
    assert "SECRETKEY1234567890" not in body and "SECR…7890" in body
    ST.save("Lab", {"api_key": ""})       # empty keeps the stored key
    assert ST._all()["Lab"]["api_key"] == "SECRETKEY1234567890"
    assert ST._all()["Lab"]["host"] == "example.invalid"


def test_delete_pool(c):
    assert c.post("/api/pools", json=ORDER).json()["result"]["ok"]
    pid = next(p["id"] for p in c.get("/api/pools").json()["result"]["pools"] if p["name"] == "payments"
               for p in p["profiles"] if p["method"] == "rest_api")
    assert c.post("/api/test-issue", json={"profile_id": pid, "fqdn": "x.pay.example.com"}).json()["result"]["issued"]
    r = c.delete("/api/pools/payments").json()
    titles = [s["title"] for s in r["result"]["steps"]]
    assert "Certificates revoked" in titles and titles.count("Profile deleted") == 2 and "Business unit deleted" in titles
    assert not any(p["name"] == "payments" for p in c.get("/api/pools").json()["result"]["pools"])
    assert not any(b["name"] == "POOL-payments" for b in c.get("/api/meta").json()["result"]["business_units"])


def test_delete_keeps_shared_bu(c):
    r = c.delete("/api/pools/webshop").json()["result"]
    assert any(s["title"] == "Business unit kept" for s in r["steps"])


def test_readback_in_existing_bu(c):
    r = c.post("/api/pools", json=dict(ORDER, pool="inbu", dns=["inbu.example.com"], ips=[], methods=["rest_api"],
                                       bu_mode="existing", bu_id="bu-web", service_user=False)).json()["result"]
    assert r["ok"] and any(s["title"] == "Read-back OK" for s in r["steps"])


def test_no_regex_with_list_and_bu_reuse(c):
    # leftover empty BU from a failed attempt is reused
    from app import mock_tlm as M
    M.STATE["bus"]["bu-left"] = {"id": "bu-left", "name": "POOL-payments", "account": dict(M.ACCOUNT), "admins": [],
                                 "licensed_seats": {"SERVER_SEAT": 0}}
    r = c.post("/api/pools", json=ORDER).json()
    assert r["result"]["ok"], r
    assert any(s["title"] == "Business unit reused" for s in r["result"]["steps"])
    for call in r["calls"]:
        if call["method"] == "POST" and call["url"].endswith("/profile"):
            assert "allowed_fqdn_regex" not in call["request_body"] and "*.pay.example.com" in call["request_body"]["allowed_list"]
    pid = next(x["id"] for p in c.get("/api/pools").json()["result"]["pools"] if p["name"] == "payments"
               for x in p["profiles"] if x["method"] == "rest_api")
    assert c.post("/api/test-issue", json={"profile_id": pid, "fqdn": "a.b.pay.example.com"}).json()["result"]["issued"]


def test_cost_center_set_on_certificate_after_issue(c):
    assert c.post("/api/pools", json=ORDER).json()["result"]["ok"]
    rest = next(x["id"] for p in c.get("/api/pools").json()["result"]["pools"] if p["name"] == "payments"
                for x in p["profiles"] if x["method"] == "rest_api")
    r = c.post("/api/test-issue", json={"profile_id": rest, "fqdn": "a.pay.example.com", "cost_center": "CC-3003 Research"}).json()
    assert r["result"]["issued"] and r["result"]["cost_center_sent"]
    assert any("/custom-attributes/certificate/" in x["url"] and x["method"] == "PUT" for x in r["calls"])
    certs = c.get("/api/pools/payments").json()["result"]["certificates"]
    assert certs[0]["cost_center"] == "CC-3003 Research"


def test_apply_cost_center_to_pool(c):
    r = c.post("/api/pools/webshop/cost-center").json()["result"]
    assert r["updated"] == 3 and r["cost_center"] == "CC-4711 Web Shop"
    again = c.post("/api/pools/webshop/cost-center").json()["result"]
    assert again["updated"] == 0 and again["already_set"] == 3


def test_resume_half_created_pool(c):
    # first order: only REST
    assert c.post("/api/pools", json=dict(ORDER, methods=["rest_api"], service_user=False)).json()["result"]["ok"]
    chk = c.post("/api/pools/check", json=ORDER).json()["result"]
    assert chk["ok"] and chk["resume"]["missing"] == ["ACME"]
    r = c.post("/api/pools", json=ORDER).json()["result"]
    assert r["ok"] and r["steps"][0]["title"] == "Resuming the pool"
    assert [p["name"] for p in r["profiles"]] == ["POOL-payments-ACME"]
    pay = next(p for p in c.get("/api/pools").json()["result"]["pools"] if p["name"] == "payments")
    assert len(pay["profiles"]) == 2 and pay["business_units"] == ["POOL-payments"]
    # different namespace with the same name is still a conflict
    bad = c.post("/api/pools/check", json=dict(ORDER, dns=["other.example.com"], ips=[])).json()["result"]
    assert not bad["ok"]


def test_strict_regex_pool_refuses_suffix_names(c):
    order = dict(ORDER, pool="strict", dns=[{"domain": "strict.example.com", "subdomains": True}], ips=[],
                 methods=["rest_api"], service_user=False)
    assert c.post("/api/pools", json=order).json()["result"]["ok"]
    pid = next(x["id"] for p in c.get("/api/pools").json()["result"]["pools"] if p["name"] == "strict" for x in p["profiles"])
    ok = lambda n: c.post("/api/test-issue", json={"profile_id": pid, "fqdn": n}).json()["result"]["issued"]
    assert ok("a.b.strict.example.com") and ok("strict.example.com") and not ok("xstrict.example.com")
    # another pool can't take a name inside it, and the check sees it through the ns: tags
    assert not c.post("/api/pools/check", json=dict(order, pool="other", dns=["a.strict.example.com"])).json()["result"]["ok"]


def test_find_certificate_and_seats(c):
    r = c.get("/api/find", params={"q": "www.shop.example.com"}).json()["result"]["results"][0]
    assert r["pool"] == "webshop" and r["system"] == "www.shop.example.com" and r["profile"] == "POOL-webshop-REST"
    by_serial = c.get("/api/find", params={"q": r["serial_number"]}).json()["result"]["results"]
    assert by_serial and by_serial[0]["common_name"] == "www.shop.example.com"
    assert c.get("/api/find", params={"q": "nothing.example.org"}).json()["result"]["results"] == []
    pool = c.get("/api/pools/webshop").json()["result"]
    assert pool["counts"]["issued"] == 3 and pool["seats"][0]["created"] >= 3


def test_delete_releases_seats_before_bu(c):
    assert c.post("/api/pools", json=ORDER).json()["result"]["ok"]
    pid = next(x["id"] for p in c.get("/api/pools").json()["result"]["pools"] if p["name"] == "payments"
               for x in p["profiles"] if x["method"] == "rest_api")
    c.post("/api/test-issue", json={"profile_id": pid, "fqdn": "a.pay.example.com"})
    c.post("/api/test-issue", json={"profile_id": pid, "fqdn": "outside.example.org"})     # refused, still a seat
    r = c.delete("/api/pools/payments").json()["result"]
    titles = {s["title"]: s["detail"] for s in r["steps"]}
    assert titles["Seats released"].startswith("2 of 2") and "Business unit deleted" in titles


def test_settings_require_key_and_account(c):
    r = c.post("/api/settings", json={"name": "", "config": {"mode": "live", "host": "tlm.example.com", "account_id": "acc-1"}})
    assert r.status_code == 400 and r.json()["error"] == "API key is required"
    r = c.post("/api/settings", json={"name": "", "config": {"mode": "live", "host": "tlm.example.com", "api_key": "K" * 20}})
    assert r.status_code == 400 and r.json()["error"] == "Account ID is required"
    r = c.post("/api/settings", json={"name": "", "config": {"mode": "live", "host": "tlm.example.com",
                                                            "api_key": "K" * 20, "account_id": "acc-1"}}).json()
    assert r["result"]["saved_as"] == "tlm.example.com"          # name defaults to the host
    # Second save of the same connection without the key keeps the stored key
    r = c.post("/api/settings", json={"name": "tlm.example.com", "original": "tlm.example.com",
                                      "config": {"account_id": "acc-1", "bu_id": "bu-x"}})
    assert r.status_code == 200 and ST._all()["tlm.example.com"]["bu_id"] == "bu-x"
    ST.delete("tlm.example.com")
    ST.select(ST.MOCK_NAME)


def test_discover_lists_for_dropdowns(c):
    r = c.post("/api/settings/discover", json={"name": ST.MOCK_NAME, "original": ST.MOCK_NAME, "config": {}}).json()["result"]
    assert r["cas_source"] == "ca_manager"
    assert [x["name"] for x in r["cas"]] == ["Example Device CA G1", "Example Issuing CA G1"]   # roots left out, sorted
    assert r["rest_profiles"] and all("bu" in p for p in r["rest_profiles"])
    assert r["acme_profiles"] and r["account_ok"]
    assert [b["name"] for b in r["business_units"]] == sorted((b["name"] for b in r["business_units"]), key=str.lower)


def test_new_bu_lag_404_is_retried(c, monkeypatch):
    from app import pool_service as PS
    monkeypatch.setattr(PS, "NEW_BU_RETRY_WAIT", 0)
    mock_tlm.NEW_BU_LAG["profile_posts"] = 2          # REST ok after 2 refusals, ACME ok at once
    r = c.post("/api/pools", json=ORDER).json()
    mock_tlm.NEW_BU_LAG["profile_posts"] = 0
    titles = [s["title"] for s in r["result"]["steps"]]
    assert r["result"]["ok"], r
    assert "Waited for TLM to open the new business unit" in titles
    assert titles.count("REST API profile created") == 1 and titles.count("ACME profile created") == 1
    names = [p["name"] for p in mock_tlm.STATE["profiles"].values()]
    assert names.count("POOL-payments-REST") == 1 and names.count("POOL-payments-ACME") == 1


def test_acme_without_reference_uses_defaults(c):
    ST.save(ST.MOCK_NAME, {"send_changes": True})
    import app.settings_store as SS
    orig = SS._mock_config
    SS._mock_config = lambda: {**orig(), "ref_acme_profile_id": ""}
    try:
        acme = next(m for m in c.get("/api/meta").json()["result"]["methods"] if m["id"] == "acme")
        assert acme["ready"] and acme["ref_default"] == "" and acme["defaults_template"] == "CA Manager Private Server Certificate"
        r = c.post("/api/pools", json=ORDER).json()
        assert r["result"]["ok"], r
        urls = [x.get("url", "") for x in r["calls"]]
        assert any("/mpki/ui-api/v1/template/tpl-camgr-private-server" in u for u in urls)
        p = next(p for p in mock_tlm.STATE["profiles"].values() if p["name"] == "POOL-payments-ACME")
        assert p["enrollment_method"] == "acme" and p["template_id"] == "tpl-camgr-private-server"
        keys = [f["key"] for f in p["fields"]]
        assert "subject.common_name" in keys and "extensions.extended_key_usage.additional_values" in keys
        assert "subject.organization_name" not in keys and not any("microsoft" in k for k in keys)
    finally:
        SS._mock_config = orig


def test_order_picks_reference_per_method(c):
    m = {x["id"]: x for x in c.get("/api/meta").json()["result"]["methods"]}
    assert m["rest_api"]["ref_default"] == "ref-rest-0001" and m["acme"]["ref_default"] == "ref-acme-0001"
    assert not any(r["name"].startswith("POOL-") for x in m.values() for r in x["refs"])   # pool profiles left out
    order = dict(ORDER, refs={"rest_api": "", "acme": "ref-acme-0001"})   # REST: TLM defaults, ACME: copy
    r = c.post("/api/pools", json=order).json()
    assert r["result"]["ok"], r
    details = {s["title"]: s["detail"] for s in r["result"]["steps"]}
    assert "TLM defaults (Generic Private Server Certificate)" in details["REST API profile created"]
    assert "copy of" in details["ACME profile created"]
    rest = next(p for p in mock_tlm.STATE["profiles"].values() if p["name"] == "POOL-payments-REST")
    assert rest["template_id"] == "tpl-generic-private-server"
    srcs = {f["key"]: f["sources"][0]["source"] for f in rest["fields"]}
    assert srcs["subject.common_name"] == "rest_request" and srcs["csr"] == "rest_request"
    assert srcs["extensions.san.dns_names"] == "rest_request"


def _profile_tags(name):
    from app import mock_tlm as M
    pp = next(x for x in M.STATE["profiles"].values() if x["name"] == name)
    return [t["name"] for t in pp["tags"]]


def test_tag_fields(c):
    ST.save(ST.MOCK_NAME, {"tag_fields": "env | Environment | prod, test, dev | required\napp | Application ID\nteam | Team | a, b"})
    fields = c.get("/api/meta").json()["result"]["tag_fields"]
    assert [f["key"] for f in fields] == ["env", "app", "team"]
    assert fields[0] == {"key": "env", "label": "Environment", "values": ["prod", "test", "dev"], "required": True}
    assert fields[1]["values"] == [] and not fields[1]["required"]

    order = dict(ORDER, ips=[], methods=["rest_api"], service_user=False)
    # required field missing, value not in the list
    assert "Environment" in c.post("/api/pools", json=order).json()["error"]
    assert "not one of" in c.post("/api/pools", json=dict(order, tags={"env": "staging"})).json()["error"]

    assert "used by the portal" in c.post("/api/pools", json=dict(order, tags={"env": "prod", "pool": "x"})).json()["error"]
    assert "Tag key" in c.post("/api/pools", json=dict(order, tags={"env": "prod", "Bad Key": "x"})).json()["error"]

    # Settings fields + free tags added on the order form (one plain tag without value)
    r = c.post("/api/pools", json=dict(order, tags={"env": "prod", "app": "APP-123", "Region": "emea",
                                                    "critical": ""})).json()["result"]
    assert r["ok"], r
    tags = _profile_tags("POOL-payments-REST")
    assert {"env:prod", "app:APP-123", "region:emea", "critical", "pool:payments"} <= set(tags)
    pay = next(p for p in c.get("/api/pools").json()["result"]["pools"] if p["name"] == "payments")
    assert pay["tags"] == {"env": "prod", "app": "APP-123", "region": "emea", "critical": ""}

    base = {"dns": order["dns"], "ips": [], "cost_center": order["cost_center"], "owner_id": "own-max"}
    # change without "tags": existing tags stay
    assert c.put("/api/pools/payments", json=base).json()["result"]["ok"]
    assert "region:emea" in _profile_tags("POOL-payments-REST")
    # change with the full list: replaced, removed rows are gone
    ch = c.put("/api/pools/payments", json=dict(base, tags={"env": "test", "team": "b", "region": "apac"})).json()
    assert ch["result"]["ok"], ch
    tags = set(_profile_tags("POOL-payments-REST"))
    assert {"env:test", "team:b", "region:apac"} <= tags and not tags & {"app:APP-123", "critical", "env:prod"}


def test_tag_fields_settings_rejected(c):
    for bad in ("cc | Cost", "Env Name | x", "env\nenv", "env | E | a:b"):
        r = c.post("/api/settings", json={"name": ST.MOCK_NAME, "original": ST.MOCK_NAME, "config": {"tag_fields": bad}})
        assert r.status_code == 400, bad
