"""Certificate pool rules: namespace parsing, overlap checks and pool metadata.

A pool is not a TLM object. The portal stores everything about a pool in TLM
itself, so TLM stays the only source of truth (no portal database):

  profile.tags          pool:<name>, cc:<cost center>, owner:<email>, plus the
                        admin-defined tag fields (Settings → Pool tags), e.g. env:prod
  profile.allowed_list  the DNS namespace and IPs (read back by the duplicate check)
  profile.allowed_fqdn_regex  subdomain rule enforced by TLM at issuance
"""
from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass, field

POOL_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$")
LABEL_RE = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")

TAG_POOL, TAG_CC, TAG_OWNER, TAG_NS = "pool:", "cc:", "owner:", "ns:"


# --------------------------------------------------------------------------- namespace
@dataclass(frozen=True)
class DnsEntry:
    domain: str            # e.g. app1.example.com (no leading "*.")
    subdomains: bool       # True: the domain and everything below it
    loose: bool = False    # TLM allowed-list wildcard: matches any name ENDING in the domain
                           # (live: "*.testweb.x" accepted "xtestweb.x"); regex rules are strict

    def label(self) -> str:
        return f"*.{self.domain}" if self.subdomains else self.domain

    def covers(self, fqdn: str) -> bool:
        fqdn = fqdn.lower().rstrip(".")
        if fqdn == self.domain:
            return True
        if self.subdomains and self.loose:
            return fqdn.endswith(self.domain)
        return self.subdomains and fqdn.endswith("." + self.domain)


@dataclass(frozen=True)
class IpEntry:
    text: str
    start: int
    end: int
    version: int

    def covers(self, ip: str) -> bool:
        try:
            a = ipaddress.ip_address(ip)
        except ValueError:
            return False
        return a.version == self.version and self.start <= int(a) <= self.end


@dataclass
class Namespace:
    dns: list[DnsEntry] = field(default_factory=list)
    ips: list[IpEntry] = field(default_factory=list)

    def allowed_list(self) -> list[str]:
        """Value for profile.allowed_list. A subdomain entry also allows the domain itself."""
        out: list[str] = []
        for d in self.dns:
            out.append(d.domain)
            if d.subdomains:
                out.append(f"*.{d.domain}")
        out += [i.text for i in self.ips]
        return out

    def fqdn_regex_rules(self) -> list[dict]:
        """Value for profile.allowed_fqdn_regex: ONE rule covering every DNS entry (exact names and
        subdomain zones), with a dot boundary. Strict, unlike the allowed-list wildcard."""
        if not self.dns:
            return []
        parts = [(r"([a-z0-9-]+\.)*" if d.subdomains else "") + re.escape(d.domain) for d in self.dns]
        names = ", ".join(d.label() for d in self.dns)
        return [{"pattern": "^(" + "|".join(parts) + ")$",
                 "message": f"FQDN must be within the pool namespace: {names}"}]

    def tags(self) -> list[str]:
        """ns: tags. The public profile list returns tags but not regex rules, so the duplicate check
        and the pool view read the namespace from here."""
        return [TAG_NS + d.label() for d in self.dns] + [TAG_NS + i.text for i in self.ips]

    def labels(self) -> list[str]:
        return sorted([d.label() for d in self.dns] + [i.text for i in self.ips])

    def covers(self, name: str) -> bool:
        return any(d.covers(name) for d in self.dns) or any(i.covers(name) for i in self.ips)

    def is_empty(self) -> bool:
        return not self.dns and not self.ips


def parse_ip(text: str) -> IpEntry:
    t = text.strip()
    if "-" in t:
        a, b = (ipaddress.ip_address(x.strip()) for x in t.split("-", 1))
        if a.version != b.version or int(a) > int(b):
            raise ValueError(f"invalid IP range: {t}")
        return IpEntry(t, int(a), int(b), a.version)
    if "/" in t:
        n = ipaddress.ip_network(t, strict=False)
        return IpEntry(str(n), int(n.network_address), int(n.broadcast_address), n.version)
    a = ipaddress.ip_address(t)
    return IpEntry(str(a), int(a), int(a), a.version)


def parse_domain(text: str, subdomains: bool) -> DnsEntry:
    t = text.strip().lower().rstrip(".")
    if t.startswith("*."):
        t, subdomains = t[2:], True
    labels = t.split(".")
    if len(labels) < 2 or not all(LABEL_RE.match(x) for x in labels):
        raise ValueError(f"invalid DNS name: {text.strip()}")
    return DnsEntry(t, subdomains)


def looks_like_ip(text: str) -> bool:
    try:
        parse_ip(text)
        return True
    except ValueError:
        return False


def parse_namespace(dns_entries: list[dict] | list[str], ip_entries: list[str]) -> Namespace:
    """dns_entries: [{"domain": "app1.example.com", "subdomains": true}] or plain strings."""
    ns = Namespace()
    for e in dns_entries or []:
        if isinstance(e, str):
            if e.strip():
                ns.dns.append(parse_domain(e, e.strip().startswith("*.")))
        elif e.get("domain", "").strip():
            ns.dns.append(parse_domain(e["domain"], bool(e.get("subdomains"))))
    for t in ip_entries or []:
        if t.strip():
            ns.ips.append(parse_ip(t))
    return ns


def namespace_from_allowed_list(items: list, loose: bool = True) -> Namespace:
    """Rebuild a namespace from an existing profile's allowed_list (TLM wildcard semantics: loose)."""
    ns = Namespace()
    seen: dict[str, bool] = {}
    for raw in items or []:
        t = str(raw).strip()
        if not t:
            continue
        try:
            if looks_like_ip(t):
                ns.ips.append(parse_ip(t))
                continue
            d = parse_domain(t, False)
            seen[d.domain] = seen.get(d.domain, False) or d.subdomains
        except ValueError:
            continue
    ns.dns = [DnsEntry(k, v, loose and v) for k, v in seen.items()]
    return ns


def namespace_of_profile(profile: dict) -> Namespace:
    """Namespace of an existing profile: its allowed list (loose wildcards) plus its ns: tags (strict)."""
    ns = namespace_from_allowed_list(profile.get("allowed_list") or profile.get("allowed_ip_fqdn") or [])
    have = {d.label() for d in ns.dns} | {i.text for i in ns.ips}
    for t in tag_names(profile):
        if not t.startswith(TAG_NS):
            continue
        v = t[len(TAG_NS):]
        try:
            if looks_like_ip(v):
                e = parse_ip(v)
                if e.text not in have:
                    ns.ips.append(e)
            else:
                d = parse_domain(v, v.startswith("*."))
                if d.label() not in have:
                    ns.dns.append(d)
        except ValueError:
            continue
    return ns


def _dns_overlap(a: DnsEntry, b: DnsEntry) -> bool:
    if a.domain == b.domain:
        return True
    # a loose TLM wildcard also covers names that merely end with its domain
    if a.subdomains and a.loose and b.domain.endswith(a.domain):
        return True
    if b.subdomains and b.loose and a.domain.endswith(b.domain):
        return True
    if a.subdomains and b.domain.endswith("." + a.domain):
        return True
    if b.subdomains and a.domain.endswith("." + b.domain):
        return True
    return False


def overlaps(a: Namespace, b: Namespace) -> list[str]:
    """Human-readable list of overlapping entries between two namespaces."""
    hits = []
    for x in a.dns:
        for y in b.dns:
            if _dns_overlap(x, y):
                hits.append(f"{x.label()} ↔ {y.label()}")
    for x in a.ips:
        for y in b.ips:
            if x.version == y.version and x.start <= y.end and y.start <= x.end:
                hits.append(f"{x.text} ↔ {y.text}")
    return hits


# --------------------------------------------------------------------------- tags
def tag_names(profile: dict) -> list[str]:
    out = []
    for t in profile.get("tags") or []:
        if isinstance(t, dict):
            t = t.get("name") or t.get("value") or ""
        if t:
            out.append(str(t))
    return out


def pool_tags(pool: str, cost_center: str, owner: str, extra: dict | None = None) -> list[str]:
    tags = [TAG_POOL + pool]
    if cost_center:
        tags.append(TAG_CC + cost_center)
    if owner:
        tags.append(TAG_OWNER + owner)
    for k, v in (extra or {}).items():
        tags.append(f"{k}:{v}" if v else k)       # no value = plain tag
    return tags


# --------------------------------------------------------------------------- tag fields
# Admin-defined pool tags (Settings → Pool tags), one per line:
#   key | Label | value1, value2, … | required
# Label, values and "required" are optional. No values = free text field.
RESERVED_TAG_KEYS = {TAG_POOL[:-1], TAG_CC[:-1], TAG_OWNER[:-1], TAG_NS[:-1]}
TAG_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
TAG_VALUE_MAX = 100
MAX_EXTRA_TAGS = 20


def parse_tag_fields(text: str) -> list[dict]:
    """Parse the Settings text into tag fields. Raises ValueError with the line number on a bad line."""
    fields, seen = [], set()
    for n, raw in enumerate((text or "").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = [x.strip() for x in line.split("|")]
        key = parts[0].lower()
        if not TAG_KEY_RE.match(key):
            raise ValueError(f"Pool tags, line {n}: key '{parts[0]}' must be lowercase letters, digits, - or _ (max 32)")
        if key in RESERVED_TAG_KEYS:
            raise ValueError(f"Pool tags, line {n}: '{key}' is used by the portal itself")
        if key in seen:
            raise ValueError(f"Pool tags, line {n}: '{key}' is defined twice")
        seen.add(key)
        label = parts[1] if len(parts) > 1 and parts[1] else key
        values = [v.strip() for v in parts[2].split(",") if v.strip()] if len(parts) > 2 else []
        for v in values:
            if ":" in v or len(v) > TAG_VALUE_MAX:
                raise ValueError(f"Pool tags, line {n}: value '{v}' can't contain ':' or exceed {TAG_VALUE_MAX} characters")
        flags = {f.lower() for f in parts[3:] if f}
        fields.append({"key": key, "label": label, "values": values, "required": "required" in flags})
    return fields


def validate_tag_values(fields: list[dict], values: dict | None) -> dict:
    """Check the order's tags; returns the cleaned {key: value} ("" = plain tag without value).

    Keys defined in Settings follow their rules (value list, required). Any other key is a free tag
    added on the order form: lowercase key, optional value."""
    values = {str(k).strip().lower(): str(v if v is not None else "").strip() for k, v in (values or {}).items()}
    fmap = {f["key"]: f for f in fields}
    out = {}
    for f in fields:
        v = values.get(f["key"], "")
        if not v:
            if f["required"]:
                raise ValueError(f"Pick a value for {f['label']}")
            continue
        if f["values"] and v not in f["values"]:
            raise ValueError(f"{f['label']}: '{v}' is not one of {', '.join(f['values'])}")
        out[f["key"]] = v
    for k, v in values.items():
        if k in fmap:
            continue
        if not k:
            if v:
                raise ValueError(f"Tag value '{v}' has no key")
            continue
        if not TAG_KEY_RE.match(k):
            raise ValueError(f"Tag key '{k}': lowercase letters, digits, - or _ (max 32)")
        if k in RESERVED_TAG_KEYS:
            raise ValueError(f"Tag key '{k}' is used by the portal itself")
        out[k] = v
    for k, v in out.items():
        if ":" in v or len(v) > TAG_VALUE_MAX:
            raise ValueError(f"Tag {k}: the value can't contain ':' or exceed {TAG_VALUE_MAX} characters")
    if len(out) > MAX_EXTRA_TAGS:
        raise ValueError(f"At most {MAX_EXTRA_TAGS} extra tags per pool")
    return out


def extra_tags(profile: dict) -> dict:
    """Tags of a pool profile other than pool:/cc:/owner:/ns:, as {key: value} ("" = plain tag)."""
    out = {}
    for t in tag_names(profile):
        k, _, v = t.partition(":")
        if k not in RESERVED_TAG_KEYS and k not in out:
            out[k] = v
    return out


def read_tag(profile: dict, prefix: str) -> str:
    for t in tag_names(profile):
        if t.startswith(prefix):
            return t[len(prefix):]
    return ""


def profile_name(pool: str, method: str) -> str:
    return f"POOL-{pool}-{'REST' if method == 'rest_api' else method.upper()}"


def validate_pool_name(name: str) -> str | None:
    if not POOL_NAME_RE.match(name or ""):
        return "Pool name: 3–40 characters, lowercase letters, digits and hyphens"
    return None


# --------------------------------------------------------------------------- duplicate check
def check_order(pool: str, ns: Namespace, profiles: list[dict], exclude_pool: str | None = None) -> dict:
    """Compare a new (or changed) pool with every existing profile.

    Returns {"ok": bool, "findings": [...]} – one finding per conflicting profile.
    """
    findings = []
    for p in profiles:
        other_pool = read_tag(p, TAG_POOL)
        if exclude_pool and other_pool == exclude_pool:
            continue
        reasons = []
        if not exclude_pool and other_pool == pool:
            reasons.append(f"pool name '{pool}' is already used")
        if not exclude_pool and (p.get("name") or "").upper().startswith(f"POOL-{pool}-".upper()):
            if not reasons:
                reasons.append(f"profile name {p.get('name')} already exists")
        hits = overlaps(ns, namespace_of_profile(p))
        if hits:
            reasons.append("namespace overlaps: " + ", ".join(hits))
        if reasons:
            findings.append({"profile": p.get("name"), "profile_id": p.get("id"),
                             "pool": other_pool or None, "reasons": reasons})
    return {"ok": not findings, "findings": findings, "profiles_checked": len(profiles)}
