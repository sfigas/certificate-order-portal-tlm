"""Named connection settings, persisted to data/settings.json (mode 600).

* "Mock (offline demo)" is built in and always available; it talks to the
  simulated TLM inside this container.
* Live connections hold the TLM host, API key and IDs. The API key is
  never sent back to the browser: the UI only gets a masked hint, and saving
  with an empty key field keeps the stored key.
* Optional: TLM_API_KEY / TLM_HOST / TLM_ACCOUNT_ID in the environment create a
  read-only "Live (environment)" connection.
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

DATA_DIR = Path(os.environ.get("PORTAL_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
FILE = DATA_DIR / "settings.json"
MOCK_NAME = "Mock (offline demo)"
ENV_NAME = "Live (environment)"

FIELDS = {
    "mode": "live",                 # mock | live
    "host": "one.digicert.com",     # TLM host, no https://
    "api_key": "",                  # secret
    "account_id": "",
    "bu_id": "",                    # optional: BU for pools when "use existing BU" is the default
    "ica_id": "",                   # issuing CA for pool profiles
    "ref_rest_profile_id": "",      # reference profile, enrollment method REST API
    "ref_acme_profile_id": "",      # reference profile, enrollment method ACME
    "cost_center_attr_id": "",      # custom attribute that holds the cost center
    "cost_centers": "",             # fallback list (comma separated) if no custom attribute
    "profile_source": "clone",      # clone | template
    "send_changes": False,          # False = dry run: changing calls are shown, not sent
    "seats_per_pool": 0,            # licensed seats moved to a new pool BU (0 = skip)
    "tag_fields": "",               # pool tags with dropdowns, one per line: key | Label | v1, v2 | required
}
SECRET = {"api_key"}
BUILTIN_EDITABLE = {"profile_source", "send_changes", "seats_per_pool", "cost_centers", "tag_fields"}

_lock = threading.Lock()


def _mock_config() -> dict:
    c = dict(FIELDS)
    c.update(mode="mock", host="mock.tlm.local", api_key="mock-api-key-0000",
             account_id="acc-0001", ica_id="7A1C3E5F0B2D4F6A8C0E2A4C6E8F0A1B",
             ref_rest_profile_id="ref-rest-0001", ref_acme_profile_id="ref-acme-0001",
             cost_center_attr_id="ca-costcenter", send_changes=True, seats_per_pool=10,
             tag_fields="env | Environment | prod, test, dev\napp | Application ID")
    return c


def _env_config() -> dict | None:
    key = os.environ.get("TLM_API_KEY", "")
    if not key:
        return None
    c = dict(FIELDS)
    c.update(mode="live", host=os.environ.get("TLM_HOST", "one.digicert.com"), api_key=key,
             account_id=os.environ.get("TLM_ACCOUNT_ID", ""))
    return c


def _read() -> dict:
    try:
        return json.loads(FILE.read_text())
    except (OSError, ValueError):
        return {"active": MOCK_NAME, "configs": {}}


def _write(store: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(store, indent=2))
    os.chmod(tmp, 0o600)
    tmp.replace(FILE)


def _all() -> dict[str, dict]:
    out = {MOCK_NAME: _mock_config()}
    env = _env_config()
    if env:
        out[ENV_NAME] = env
    for name, ov in _read().get("overrides", {}).items():
        if name in out:
            out[name].update({k: v for k, v in ov.items() if k in BUILTIN_EDITABLE})
    for name, cfg in _read().get("configs", {}).items():
        merged = dict(FIELDS)
        merged.update({k: v for k, v in cfg.items() if k in FIELDS})
        out[name] = merged
    return out


def builtin(name: str) -> bool:
    return name in (MOCK_NAME, ENV_NAME)


def active_name() -> str:
    a = _read().get("active", MOCK_NAME)
    return a if a in _all() else MOCK_NAME


def current() -> dict:
    """Active config including the secret (server side only)."""
    cfg = dict(_all()[active_name()])
    cfg["name"] = active_name()
    return cfg


def mask(key: str) -> str:
    if not key:
        return ""
    return key[:4] + "…" + key[-4:] if len(key) > 10 else "••••"


def public(cfg: dict) -> dict:
    out = {k: v for k, v in cfg.items() if k not in SECRET}
    out["api_key_set"] = bool(cfg.get("api_key"))
    out["api_key_hint"] = mask(cfg.get("api_key", ""))
    return out


def listing() -> dict:
    configs = _all()
    return {"active": active_name(), "builtin": [n for n in configs if builtin(n)],
            "configs": {n: public(c) for n, c in configs.items()}}


def save(name: str, data: dict, original: str | None = None) -> dict:
    name = (name or "").strip()
    if not name:
        raise ValueError("Name is required")
    if "tag_fields" in data:
        from .pool_logic import parse_tag_fields
        parse_tag_fields(str(data["tag_fields"] or ""))     # raises ValueError with the line number
    if builtin(name):
        with _lock:
            store = _read()
            ov = store.setdefault("overrides", {}).setdefault(name, {})
            for k in BUILTIN_EDITABLE & set(data):
                d = FIELDS[k]
                ov[k] = bool(data[k]) if isinstance(d, bool) else (max(0, int(data[k] or 0)) if isinstance(d, int) else str(data[k] or "").strip())
            store["active"] = name
            _write(store)
        return listing()
    with _lock:
        store = _read()
        configs = store.setdefault("configs", {})
        old = configs.get(original or name) or configs.get(name) or {}
        cfg = dict(FIELDS)
        cfg.update({k: old.get(k, v) for k, v in FIELDS.items()})
        for k, default in FIELDS.items():
            if k not in data:
                continue
            v = data[k]
            if k in SECRET:
                if v:                       # empty = keep the stored key
                    cfg[k] = str(v).strip()
                continue
            if isinstance(default, bool):
                cfg[k] = bool(v)
            elif isinstance(default, int):
                try:
                    cfg[k] = max(0, int(v or 0))
                except (TypeError, ValueError):
                    cfg[k] = 0
            else:
                cfg[k] = str(v or "").strip()
        cfg["host"] = cfg["host"].replace("https://", "").replace("http://", "").strip("/")
        if original and original != name:
            configs.pop(original, None)
        configs[name] = cfg
        store["active"] = name
        _write(store)
    return listing()


def select(name: str) -> dict:
    if name not in _all():
        raise ValueError(f"Unknown connection: {name}")
    with _lock:
        store = _read()
        store["active"] = name
        _write(store)
    return listing()


def delete(name: str) -> dict:
    if builtin(name):
        raise ValueError("Built-in connections can't be deleted")
    with _lock:
        store = _read()
        store.get("configs", {}).pop(name, None)
        if store.get("active") == name:
            store["active"] = MOCK_NAME
        _write(store)
    return listing()
