import pytest

from app import pool_logic as PL


def ns(dns=(), ips=()):
    return PL.parse_namespace(list(dns), list(ips))


@pytest.mark.parametrize("a,b,hit", [
    (["*.shop.example.com"], ["api.shop.example.com"], True),      # subdomain of a delegated zone
    (["shop.example.com"], ["shop.example.com"], True),            # same name
    (["shop.example.com"], ["api.shop.example.com"], False),       # exact name only, no subdomains
    (["*.example.com"], ["*.shop.example.com"], True),             # parent zone covers child zone
    (["*.shop.example.com"], ["*.shop2.example.com"], False),      # similar names don't overlap
    (["*.shop.example.com"], ["myshop.example.com"], False),       # suffix without dot boundary
])
def test_dns_overlap(a, b, hit):
    assert bool(PL.overlaps(ns(a), ns(b))) is hit


@pytest.mark.parametrize("a,b,hit", [
    (["10.20.0.0/16"], ["10.20.5.7"], True),
    (["10.20.0.0/16"], ["10.21.0.1"], False),
    (["10.0.0.1-10.0.0.50"], ["10.0.0.40/29"], True),
    (["192.168.1.1"], ["192.168.1.2"], False),
])
def test_ip_overlap(a, b, hit):
    assert bool(PL.overlaps(ns(ips=a), ns(ips=b))) is hit


def test_allowed_list_roundtrip():
    n = PL.parse_namespace([{"domain": "app1.example.com", "subdomains": True}, "host.example.org"], ["10.1.0.0/24"])
    al = n.allowed_list()
    assert al == ["app1.example.com", "*.app1.example.com", "host.example.org", "10.1.0.0/24"]
    back = PL.namespace_from_allowed_list(al)
    assert {d.label() for d in back.dns} == {"*.app1.example.com", "host.example.org"}
    assert back.covers("a.b.app1.example.com") and back.covers("10.1.0.9") and not back.covers("x.host.example.org")


def test_regex_rules():
    import re
    rules = PL.parse_namespace([{"domain": "app1.example.com", "subdomains": True}, "host.example.org"], []).fqdn_regex_rules()
    assert len(rules) == 1
    pat = rules[0]["pattern"]
    for ok in ("app1.example.com", "a.b.app1.example.com", "host.example.org"):
        assert re.fullmatch(pat, ok)
    for bad in ("evilapp1.example.com", "x.host.example.org", "xhost.example.org"):
        assert not re.fullmatch(pat, bad)


def test_loose_tlm_wildcard_overlap():
    # TLM's allowed-list wildcard "*.shop.example.com" also accepts "myshop.example.com" (live finding)
    listed = PL.namespace_from_allowed_list(["shop.example.com", "*.shop.example.com"])
    assert listed.covers("xshop.example.com")
    assert PL.overlaps(listed, PL.parse_namespace(["myshop.example.com"], []))
    strict = PL.parse_namespace(["*.shop.example.com"], [])
    assert not PL.overlaps(strict, PL.parse_namespace(["myshop.example.com"], []))


def test_namespace_from_tags():
    prof = {"allowed_list": [], "tags": ["pool:x", "ns:*.a.example.com", "ns:b.example.com"]}
    assert PL.namespace_of_profile(prof).labels() == ["*.a.example.com", "b.example.com"]


@pytest.mark.parametrize("bad", ["", "a", "Upper", "-x-", "has space", "x" * 41])
def test_pool_name_validation(bad):
    assert PL.validate_pool_name(bad)


def test_invalid_entries():
    with pytest.raises(ValueError):
        PL.parse_namespace(["not a domain"], [])
    with pytest.raises(ValueError):
        PL.parse_namespace([], ["10.0.0.9-10.0.0.1"])


def test_list_shapes():
    from app.tlm_client import TLMClient
    assert TLMClient.items({"results": [1]}) == [1]
    assert TLMClient.items({"items": [2]}) == [2]
    assert TLMClient.items([3]) == [3]


def test_parse_tag_fields():
    f = PL.parse_tag_fields("# comment\n\nenv | Environment | prod, test | required\napp\n")
    assert f == [{"key": "env", "label": "Environment", "values": ["prod", "test"], "required": True},
                 {"key": "app", "label": "app", "values": [], "required": False}]
    assert PL.validate_tag_values(f, {"env": "prod", "app": " x ", "Other": "y", "flag": ""}) == \
        {"env": "prod", "app": "x", "other": "y", "flag": ""}
    assert PL.extra_tags({"tags": [{"name": "pool:a"}, {"name": "env:prod"}, {"name": "critical"}, "ns:*.x"]}) == \
        {"env": "prod", "critical": ""}
    assert PL.pool_tags("a", "", "", {"env": "prod", "critical": ""}) == ["pool:a", "env:prod", "critical"]
