# TLM REST API reference: certificate pools

This reference lists every Trust Lifecycle Manager (TLM) REST call a certificate pool order form needs, in the order of the user stories: check, create, change, use and delete a pool. Each call has a short explanation, an example request and response, and a curl command.

The calls are the ones the Certificate Pool Portal demo makes; where the text says "the portal", read "your order form". The examples use placeholder IDs and example.com names: replace them with the values of your tenant.

## Before you start

Set the host and read the API key hidden once per terminal. Every curl below uses these two variables.

```bash
export TLM="https://<your-tlm-host>"      # your TLM host
read -rs -p "API key: " KEY; echo
```

Status of each call:

| Status | Meaning |
|---|---|
| Tested live | Run on a real TLM tenant (lab, November 2026) |
| Public spec | In the public API reference, not yet run live |
| Console endpoint | Used by the TLM console itself. Not part of the public API; can change between releases |

A pool is not a TLM object. Its data lives on the TLM profiles: tags `pool:<name>`, `cc:<cost center>`, `owner:<e-mail>`, and the namespace in the profile's allowed list. TLM copies the tags onto every certificate.

## Overview

| # | Call | Method and path | Status |
|---|---|---|---|
| 1.1 | Who am I | `GET /account/api/v1/user/me` | Tested live |
| 1.2 | List business units | `GET /mpki/api/v1/business-unit` | Tested live |
| 1.3 | List custom attributes (cost centers) | `GET /mpki/api/v1/custom-attributes` | Tested live |
| 1.4 | List certificate owners | `GET /mpki/api/v1/certificate-owners` | Tested live |
| 1.5 | List the CAs (issuing CA dropdown) | `GET /certificate-authority/api/v1/ca` | Tested live |
| 2.1 | Read all profiles (duplicate check) | `GET /mpki/api/v2/profile` | Tested live |
| 3.1 | Create the pool's business unit | `POST /mpki/api/v1/business-unit` | Tested live |
| 3.2 | Give the BU licensed seats | `PUT /mpki/api/v1/business-unit/{id}/licensed-seats` | Public spec |
| 3.3 | Create the certificate owner | `POST /mpki/api/v1/certificate-owners` | Tested live |
| 3.4 | Read the reference profile (clone) | `GET /mpki/ui-api/v1/profile/{id}` | Console endpoint |
| 3.5 | Find the default template (reference profile: none) | `GET /mpki/ui-api/v1/template` | Console endpoint |
| 3.6 | Read the template's default settings | `GET /mpki/ui-api/v1/template/{id}` | Console endpoint |
| 3.7 | Create the pool profile | `POST /mpki/api/v1/profile` | Tested live |
| 3.8 | ACME directory URL and EAB | `POST /mpki/api/v1/acme-credentials/recreate` | Tested live |
| 3.9 | Create an API key for the pool (optional) | `POST /account/api/v1/user` | Tested live |
| 3.10 | Read the profile back | `GET /mpki/api/v2/profile/{id}` | Tested live |
| 4.1 | Update the pool profile | `PUT /mpki/api/v1/profile/{id}` | Tested live |
| 5.1 | Issue a certificate | `POST /mpki/api/v1/certificate` | Tested live |
| 5.2 | Set the cost center on the certificate | `PUT /mpki/api/v1/custom-attributes/certificate/{id}` | Tested live |
| 5.3 | Certificates of a pool profile | `GET /mpki/api/v1/certificate-search` | Tested live |
| 5.4 | Custom attributes of a certificate | `GET /mpki/api/v1/custom-attributes/certificate/{id}` | Tested live |
| 5.5 | Revoke a certificate | `PUT /mpki/api/v1/certificate/{serial}/revoke` | Tested live |
| 5.6 | Find a certificate by serial number | `GET /mpki/api/v1/certificate/{serial}` | Tested live |
| 5.7 | Seats used by the pool | `GET /mpki/api/v1/business-unit/{id}` | Tested live |
| 6.1 | Delete a pool profile | `DELETE /mpki/ui-api/v1/profile/{id}` | Console endpoint |
| 6.2 | Delete the pool's business unit | `DELETE /mpki/api/v1/business-unit/{id}` | Tested live |
| 7.1 | Import a certificate with its private key (PKCS#12) | `POST /mpki/api/v1/certificate-import` | Tested live |
| 7.2 | Import a certificate only (no key) | `POST /mpki/api/v1/certificate-import` | Tested live |
| 7.3 | List imported certificates | `GET /mpki/api/v1/certificate-search` | Tested live |
| 7.4 | Recover the escrowed private key | `POST /mpki/api/v1/certificate/escrow/recover/{serial}` | Tested live |
| 7.5 | Approve a key recovery | `POST /mpki/api/v1/certificate/escrow/approve/{serial}` | Public spec |

## 1. Connect and settings

What the portal reads to fill Settings and the order form.

### 1.1 Who am I

`GET /account/api/v1/user/me` · **Tested live**

Checks the API key and returns the user behind it, with its account. Settings → Test connection.

**Example response**

```json
{
  "id": "0c0ffee0-…",
  "email": "pki-portal@example.com",
  "access_scope": "account",
  "accounts": [
    {
      "id": "a1b2c3d4-0000-4000-8000-000000000001",
      "name": "Example Corp"
    }
  ]
}
```

**curl**

```bash
curl -sS "$TLM/account/api/v1/user/me" \
  -H "x-api-key: $KEY"
```

### 1.2 List business units

`GET /mpki/api/v1/business-unit` · **Tested live**

Fills the business unit dropdowns (order form and Settings).

**Example response**

```json
{
  "total": 2,
  "items": [
    {
      "id": "0de0fa17-…",
      "name": "Default Business Unit"
    },
    {
      "id": "b2c3d4e5-0000-4000-8000-00000000b001",
      "name": "POOL-webshop"
    }
  ]
}
```

**curl**

```bash
curl -sS -G "$TLM/mpki/api/v1/business-unit" \
  -H "x-api-key: $KEY" \
  --data-urlencode "limit=100"
```

### 1.3 List custom attributes (cost centers)

`GET /mpki/api/v1/custom-attributes` · **Tested live**

The values of the cost-center attribute fill the cost center dropdown.

> Live TLM returns the list under "results" (the public spec says "items"). The portal reads both.

**Example response**

```json
{
  "total": 1,
  "results": [
    {
      "id": "f6a7b8c9-0000-4000-8000-0000000000e1",
      "name": "Cost center",
      "type": "drop_down_list",
      "required": false,
      "items": [
        "CC-1001 IT Infrastructure",
        "CC-3003 Research",
        "CC-4711 Web Shop"
      ]
    }
  ]
}
```

**curl**

```bash
curl -sS -G "$TLM/mpki/api/v1/custom-attributes" \
  -H "x-api-key: $KEY" \
  --data-urlencode "account_id=a1b2c3d4-0000-4000-8000-000000000001"
```

### 1.4 List certificate owners

`GET /mpki/api/v1/certificate-owners` · **Tested live**

Fills the owner dropdown.

**Example response**

```json
{
  "total": 1,
  "items": [
    {
      "id": "e5f6a7b8-0000-4000-8000-0000000000c1",
      "first_name": "Anna",
      "last_name": "Berger",
      "email": "anna.berger@example.com"
    }
  ]
}
```

**curl**

```bash
curl -sS -G "$TLM/mpki/api/v1/certificate-owners" \
  -H "x-api-key: $KEY" \
  --data-urlencode "account_id=a1b2c3d4-0000-4000-8000-000000000001" \
  --data-urlencode "limit=100"
```

### 1.5 List the CAs (issuing CA dropdown)

`GET /certificate-authority/api/v1/ca` · **Tested live**

CA Manager list of all CAs in the account. Settings shows the active intermediate CAs as the Issuing CA dropdown; the id is the ica.id of the pool profiles.

> Same API key as TLM. If the key can't read CA Manager, the portal falls back to the issuing CAs of the newest certificates (GET /mpki/api/v1/certificate-search, ica.id and issuing_ca_name).

**Example response**

```json
{
  "total": 2,
  "offset": 0,
  "limit": 100,
  "items": [
    {
      "id": "7A1C3E5F0B2D4F6A8C0E2A4C6E8F0A1B",
      "name": "Example Issuing CA",
      "cert_type": "intermediate",
      "status": "active"
    },
    {
      "id": "0F1E2D3C4B5A69788796A5B4C3D2E1F0",
      "name": "Example Root CA",
      "cert_type": "root",
      "status": "active"
    }
  ]
}
```

**curl**

```bash
curl -sS -G "$TLM/certificate-authority/api/v1/ca" \
  -H "x-api-key: $KEY" \
  --data-urlencode "account_id=a1b2c3d4-0000-4000-8000-000000000001" \
  --data-urlencode "limit=100" \
  --data-urlencode "offset=0"
```

## 2. Onboarding – additional checks

Before anything is created: no pool name or namespace may be used twice.

### 2.1 Read all profiles (duplicate check)

`GET /mpki/api/v2/profile` · **Tested live**

Every profile comes with its name, tags and allowed list. The portal compares the order with all of them: same pool name (tag pool:<name>) or overlapping DNS names / IPs → refused.

> No server-side filter by domain or tag exists, so the portal pages through all profiles (200 per call; 1,000 profiles = 5 calls). Live TLM returns a plain list.

**Example response**

```json
[
  {
    "id": "c3d4e5f6-0000-4000-8000-0000000000a1",
    "name": "POOL-webshop-REST",
    "enrollment_method": "rest_api",
    "status": "Active",
    "business_unit_name": "POOL-webshop",
    "allowed_list": [
      "shop.example.com",
      "*.shop.example.com"
    ],
    "tags": [
      "pool:webshop",
      "cc:CC-4711 Web Shop",
      "owner:anna.berger@example.com"
    ]
  }
]
```

**curl**

```bash
curl -sS -G "$TLM/mpki/api/v2/profile" \
  -H "x-api-key: $KEY" \
  --data-urlencode "limit=200" \
  --data-urlencode "offset=0"
```

## 3. Onboarding – green field

Create the pool: business unit, owner, one profile per enrollment method, credentials.

### 3.1 Create the pool's business unit

`POST /mpki/api/v1/business-unit` · **Tested live**

A BU per pool keeps rights and seats separate. Optional: the order can also use an existing (team) BU.

> For up to about a minute after creation TLM answers 403 "not among allowed profiles" for the BU's profiles. The portal retries.

**Request body**

```json
{
  "name": "POOL-webshop",
  "account": {
    "id": "a1b2c3d4-0000-4000-8000-000000000001"
  }
}
```

**Example response**

```json
{
  "id": "b2c3d4e5-0000-4000-8000-00000000b001",
  "name": "POOL-webshop",
  "account": {
    "id": "a1b2c3d4-0000-4000-8000-000000000001"
  }
}
```

**curl**

```bash
curl -sS -X POST "$TLM/mpki/api/v1/business-unit" \
  -H "x-api-key: $KEY" -H "Content-Type: application/json" \
  -d @- <<'EOF'
{
  "name": "POOL-webshop",
  "account": {
    "id": "a1b2c3d4-0000-4000-8000-000000000001"
  }
}
EOF
```

### 3.2 Give the BU licensed seats

`PUT /mpki/api/v1/business-unit/b2c3d4e5-0000-4000-8000-00000000b001/licensed-seats` · **Public spec, not yet run live**

Certificates use seats of their BU. Only sent when Settings → Licensed seats per new pool BU > 0.

> On real tenants the seats must first be taken from the Default BU.

**Request body**

```json
[
  {
    "id": "SERVER_SEAT",
    "licensed_amount": 10
  }
]
```

**Example response**

```json
{
  "id": "b2c3d4e5-0000-4000-8000-00000000b001",
  "licensed_seats": [
    {
      "id": "SERVER_SEAT",
      "licensed_amount": 10
    }
  ]
}
```

**curl**

```bash
curl -sS -X PUT \
  "$TLM/mpki/api/v1/business-unit/b2c3d4e5-0000-4000-8000-00000000b001/licensed-seats" \
  -H "x-api-key: $KEY" -H "Content-Type: application/json" \
  -d @- <<'EOF'
[
  {
    "id": "SERVER_SEAT",
    "licensed_amount": 10
  }
]
EOF
```

### 3.3 Create the certificate owner

`POST /mpki/api/v1/certificate-owners` · **Tested live**

Only when the order enters a new owner e-mail. The owner is linked to the profiles and shows on every certificate.

**Request body**

```json
{
  "account_id": "a1b2c3d4-0000-4000-8000-000000000001",
  "certificate_owner": {
    "email": "new.owner@example.com"
  }
}
```

**Example response**

```json
{
  "id": "e5f6a7b8-0000-4000-8000-0000000000c1",
  "email": "new.owner@example.com"
}
```

**curl**

```bash
curl -sS -X POST "$TLM/mpki/api/v1/certificate-owners" \
  -H "x-api-key: $KEY" -H "Content-Type: application/json" \
  -d @- <<'EOF'
{
  "account_id": "a1b2c3d4-0000-4000-8000-000000000001",
  "certificate_owner": {
    "email": "new.owner@example.com"
  }
}
EOF
```

### 3.4 Read the reference profile (clone)

`GET /mpki/ui-api/v1/profile/d4e5f6a7-0000-4000-8000-0000000000f1` · **Console endpoint (not public API)**

The PKI team builds one reference profile per enrollment method in the console. The portal copies its enrollment method, authentication, seat ID mapping and field definitions.

> Console endpoint: the public GET leaves out the field definitions. To avoid it, Settings → Profile creation → Stored JSON template (exported once).

**Example response**

```json
{
  "id": "d4e5f6a7-0000-4000-8000-0000000000f1",
  "name": "REF-TLS-REST",
  "enrollment_method": "rest_api",
  "authentication_method": "third_party_app",
  "seat_id_mapping": "common_name",
  "template": {
    "id": "tpl-generic-private-server",
    "name": "Generic Private Server Certificate"
  },
  "fields": [
    "… 19 field definitions …"
  ]
}
```

**curl**

```bash
curl -sS "$TLM/mpki/ui-api/v1/profile/d4e5f6a7-0000-4000-8000-0000000000f1" \
  -H "x-api-key: $KEY"
```

### 3.5 Find the default template (reference profile: none)

`GET /mpki/ui-api/v1/template` · **Console endpoint (not public API)**

Only when the order picks no reference profile for a method (or Settings has none): the portal looks up the certificate template by name. REST API: "Generic Private Server Certificate"; ACME: "CA Manager Private Server Certificate".

> Console endpoint: the public API has no template list.

**Example response**

```json
{
  "total": 21,
  "items": [
    {
      "id": "eeabacee-0000-4000-8000-0000000000a2",
      "name": "CA Manager Private Server Certificate",
      "trust_type": "private",
      "cert_type": "end_entity"
    }
  ]
}
```

**curl**

```bash
curl -sS -G "$TLM/mpki/ui-api/v1/template" \
  -H "x-api-key: $KEY" \
  --data-urlencode "account_id=a1b2c3d4-0000-4000-8000-000000000001" \
  --data-urlencode "limit=100" \
  --data-urlencode "offset=0"
```

### 3.6 Read the template's default settings

`GET /mpki/ui-api/v1/template/eeabacee-0000-4000-8000-0000000000a2` · **Console endpoint (not public API)**

The new profile gets the template's required fields: 365 days, sha256WithRSA, RSA 2048, key usage digital signature, extended key usage server authentication. ACME: CN and SAN DNS names from the ACME request, authentication no_auth. REST API: CN (required), SAN DNS names and IPs from the REST request, authentication third_party_app (API key). Tested live: both profiles created, the REST one issued a certificate inside the namespace and refused one outside.

> Console endpoint. flows must list the enrollment method; otherwise the portal asks for a reference profile. The REST template has no default for key usage and extended key usage, so the portal sets digital_signature and server_authentication.

**Example response**

```json
{
  "id": "eeabacee-0000-4000-8000-0000000000a2",
  "name": "CA Manager Private Server Certificate",
  "flows": [
    {
      "enrollment_method": {
        "id": "acme"
      },
      "authentication_methods": [
        {
          "id": "no_auth"
        }
      ]
    }
  ],
  "fields": [
    "… 32 field definitions, required ones marked optional: false …"
  ]
}
```

**curl**

```bash
curl -sS "$TLM/mpki/ui-api/v1/template/eeabacee-0000-4000-8000-0000000000a2" \
  -H "x-api-key: $KEY"
```

### 3.7 Create the pool profile

`POST /mpki/api/v1/profile` · **Tested live**

One per enrollment method: settings from the reference, plus the pool's name, BU, CA, namespace, tags and owner.

> Tested live: allowed_list (TLM's console calls it allowed_ip_fqdn) + tags + certificate_owner_ids are stored. TLM refuses allowed list and allowed_fqdn_regex together, so subdomains are "*.<domain>" entries. Custom attributes on the profile are silently ignored.

**Request body**

```json
{
  "name": "POOL-webshop-REST",
  "account_id": "a1b2c3d4-0000-4000-8000-000000000001",
  "business_unit_id": "b2c3d4e5-0000-4000-8000-00000000b001",
  "template_id": "tpl-generic-private-server",
  "ica": {
    "id": "7A1C3E5F0B2D4F6A8C0E2A4C6E8F0A1B"
  },
  "enrollment_method": "rest_api",
  "authentication_method": "third_party_app",
  "seat_id_mapping": "common_name",
  "renewal_window_days": 30,
  "cert_delivery_format": "x509",
  "fields": [
    "… copied from the reference …"
  ],
  "allowed_list": [
    "shop.example.com",
    "*.shop.example.com",
    "10.20.0.0/16"
  ],
  "allowed_ip_fqdn": [
    "shop.example.com",
    "*.shop.example.com",
    "10.20.0.0/16"
  ],
  "tags": [
    "pool:webshop",
    "cc:CC-4711 Web Shop",
    "owner:anna.berger@example.com"
  ],
  "certificate_owner_ids": [
    "e5f6a7b8-0000-4000-8000-0000000000c1"
  ],
  "description": "Certificate pool 'webshop' · cost center CC-4711 · owner anna.berger@…"
}
```

**Example response**

```json
{
  "id": "c3d4e5f6-0000-4000-8000-0000000000a1",
  "name": "POOL-webshop-REST",
  "status": "Active"
}
```

**curl**

```bash
curl -sS -X POST "$TLM/mpki/api/v1/profile" \
  -H "x-api-key: $KEY" -H "Content-Type: application/json" \
  -d @- <<'EOF'
{
  "name": "POOL-webshop-REST",
  "account_id": "a1b2c3d4-0000-4000-8000-000000000001",
  "business_unit_id": "b2c3d4e5-0000-4000-8000-00000000b001",
  "template_id": "tpl-generic-private-server",
  "ica": {
    "id": "7A1C3E5F0B2D4F6A8C0E2A4C6E8F0A1B"
  },
  "enrollment_method": "rest_api",
  "authentication_method": "third_party_app",
  "seat_id_mapping": "common_name",
  "renewal_window_days": 30,
  "cert_delivery_format": "x509",
  "fields": [
    "… copied from the reference …"
  ],
  "allowed_list": [
    "shop.example.com",
    "*.shop.example.com",
    "10.20.0.0/16"
  ],
  "allowed_ip_fqdn": [
    "shop.example.com",
    "*.shop.example.com",
    "10.20.0.0/16"
  ],
  "tags": [
    "pool:webshop",
    "cc:CC-4711 Web Shop",
    "owner:anna.berger@example.com"
  ],
  "certificate_owner_ids": [
    "e5f6a7b8-0000-4000-8000-0000000000c1"
  ],
  "description": "Certificate pool 'webshop' · cost center CC-4711 · owner anna.berger@…"
}
EOF
```

### 3.8 ACME directory URL and EAB

`POST /mpki/api/v1/acme-credentials/recreate` · **Tested live**

For the ACME profile: the credentials the owner's ACME clients (certbot, win-acme …) register with. Shown once.

> Tested live with certbot: the directory URL is the same for all profiles (the EAB key ID selects the profile). Regenerating the EAB DELETES the ACME accounts registered with the old one (renewal fails: accountDoesNotExist) and the old EAB is refused (Invalid KID); certificates already issued stay valid. Rotation = re-register every ACME client of the profile. A brand-new profile answers 403 for a short time; the portal retries. The test profile only allowed RSA keys (certbot: --key-type rsa).

**Request body**

```json
{
  "profileId": "c3d4e5f6-0000-4000-8000-0000000000a1"
}
```

**Example response**

```json
{
  "directory_url": "https://<your-tlm-host>/mpki/api/v1/acme/v2/directory/…",
  "eab_kid": "<eab-key-id>",
  "eab_hmac": "<eab-hmac-key (secret)>"
}
```

**curl**

```bash
curl -sS -X POST "$TLM/mpki/api/v1/acme-credentials/recreate" \
  -H "x-api-key: $KEY" -H "Content-Type: application/json" \
  -d @- <<'EOF'
{
  "profileId": "c3d4e5f6-0000-4000-8000-0000000000a1"
}
EOF
```

### 3.9 Create an API key for the pool (optional)

`POST /account/api/v1/user` · **Tested live**

A service user whose key the owner's REST clients use. The key is returned once.

> Roles are per account; restrict the user to the pool's BU in the console if needed.

**Request body**

```json
{
  "friendly_name": "pool-webshop-20261125-0930",
  "email": "anna.berger@example.com",
  "description": "API access for certificate pool webshop",
  "roles": [
    "EM_EPKI_USER_&_CERT_MANAGER"
  ],
  "accounts": [
    "a1b2c3d4-0000-4000-8000-000000000001"
  ]
}
```

**Example response**

```json
{
  "id": "<new-user-id>",
  "friendly_name": "pool-webshop-20261125-0930",
  "api_token": {
    "id": "…",
    "token": "(new API key, shown once)"
  }
}
```

**curl**

```bash
curl -sS -X POST "$TLM/account/api/v1/user" \
  -H "x-api-key: $KEY" -H "Content-Type: application/json" \
  -d @- <<'EOF'
{
  "friendly_name": "pool-webshop-20261125-0930",
  "email": "anna.berger@example.com",
  "description": "API access for certificate pool webshop",
  "roles": [
    "EM_EPKI_USER_&_CERT_MANAGER"
  ],
  "accounts": [
    "a1b2c3d4-0000-4000-8000-000000000001"
  ]
}
EOF
```

### 3.10 Read the profile back

`GET /mpki/api/v2/profile/c3d4e5f6-0000-4000-8000-0000000000a1` · **Tested live**

Proves that TLM stored the namespace and tags. Done for profiles in an existing BU; for a new BU the Pools page shows the same data a minute later.

**Example response**

```json
{
  "id": "c3d4e5f6-0000-4000-8000-0000000000a1",
  "name": "POOL-webshop-REST",
  "allowed_list": [
    "shop.example.com",
    "*.shop.example.com"
  ],
  "tags": [
    "pool:webshop",
    "cc:CC-4711 Web Shop",
    "owner:anna.berger@example.com"
  ],
  "custom_attributes_fields": []
}
```

**curl**

```bash
curl -sS "$TLM/mpki/api/v2/profile/c3d4e5f6-0000-4000-8000-0000000000a1" \
  -H "x-api-key: $KEY"
```

## 4. Change

Change namespace, cost center or owner of an existing pool.

### 4.1 Update the pool profile

`PUT /mpki/api/v1/profile/c3d4e5f6-0000-4000-8000-0000000000a1` · **Tested live**

Writes the new namespace, cost center tag and owner to every profile of the pool, after the duplicate check against the other pools.

> PUT needs the full body (as on create), not only the changed fields. The portal first reads the profile (console endpoint) and rebuilds the body.

**Request body**

```json
{
  "name": "POOL-webshop-REST",
  "business_unit_id": "b2c3d4e5-0000-4000-8000-00000000b001",
  "ica": {
    "id": "7A1C3E5F0B2D4F6A8C0E2A4C6E8F0A1B"
  },
  "…": "full body as on create",
  "allowed_list": [
    "shop.example.com",
    "*.shop.example.com",
    "*.shop2.example.com"
  ],
  "tags": [
    "pool:webshop",
    "cc:CC-1001 IT Infrastructure",
    "owner:anna.berger@example.com"
  ]
}
```

**Example response**

```json
{
  "id": "c3d4e5f6-0000-4000-8000-0000000000a1",
  "name": "POOL-webshop-REST"
}
```

**curl**

```bash
curl -sS -X PUT "$TLM/mpki/api/v1/profile/c3d4e5f6-0000-4000-8000-0000000000a1" \
  -H "x-api-key: $KEY" -H "Content-Type: application/json" \
  -d @- <<'EOF'
{
  "name": "POOL-webshop-REST",
  "business_unit_id": "b2c3d4e5-0000-4000-8000-00000000b001",
  "ica": {
    "id": "7A1C3E5F0B2D4F6A8C0E2A4C6E8F0A1B"
  },
  "…": "full body as on create",
  "allowed_list": [
    "shop.example.com",
    "*.shop.example.com",
    "*.shop2.example.com"
  ],
  "tags": [
    "pool:webshop",
    "cc:CC-1001 IT Infrastructure",
    "owner:anna.berger@example.com"
  ]
}
EOF
```

## 5. Use the pool

Issue, look up, tag and revoke certificates inside the pool.

### 5.1 Issue a certificate

`POST /mpki/api/v1/certificate` · **Tested live**

What the owner's REST clients do. TLM checks CN and SANs against the profile's allowed list and refuses names outside the pool.

> Outside the pool: HTTP 400 "… is not allowed …". Custom attributes are only accepted here if the profile lists them, so the cost center is set in the next call.

**Request body**

```json
{
  "profile": {
    "id": "c3d4e5f6-0000-4000-8000-0000000000a1"
  },
  "seat": {
    "seat_id": "www.shop.example.com"
  },
  "csr": "-----BEGIN CERTIFICATE REQUEST-----…",
  "delivery_format": "x509",
  "include_ca_chain": true,
  "attributes": {
    "subject": {
      "common_name": "www.shop.example.com"
    },
    "extensions": {
      "san": {
        "dns_names": [
          "www.shop.example.com"
        ]
      }
    }
  }
}
```

**Example response**

```json
{
  "serial_number": "5E2F0A11C0DE0000000000000000000000000001",
  "delivery_format": "x509",
  "certificate": "-----BEGIN CERTIFICATE-----…"
}
```

**curl**

```bash
curl -sS -X POST "$TLM/mpki/api/v1/certificate" \
  -H "x-api-key: $KEY" -H "Content-Type: application/json" \
  -d @- <<'EOF'
{
  "profile": {
    "id": "c3d4e5f6-0000-4000-8000-0000000000a1"
  },
  "seat": {
    "seat_id": "www.shop.example.com"
  },
  "csr": "-----BEGIN CERTIFICATE REQUEST-----…",
  "delivery_format": "x509",
  "include_ca_chain": true,
  "attributes": {
    "subject": {
      "common_name": "www.shop.example.com"
    },
    "extensions": {
      "san": {
        "dns_names": [
          "www.shop.example.com"
        ]
      }
    }
  }
}
EOF
```

### 5.2 Set the cost center on the certificate

`PUT /mpki/api/v1/custom-attributes/certificate/a7b8c9d0-0000-4000-8000-0000000000d1` · **Tested live**

Maps the cost-center custom attribute onto one certificate. The portal does it right after issuance and with "Apply cost center to all" (covers ACME certificates).

> Needs the certificate ID (not the serial): GET /mpki/api/v1/certificate/{serial} → id.

**Request body**

```json
{
  "account_id": "a1b2c3d4-0000-4000-8000-000000000001",
  "custom_attributes_request": [
    {
      "id": "f6a7b8c9-0000-4000-8000-0000000000e1",
      "value": "CC-4711 Web Shop"
    }
  ]
}
```

**Response:** empty body (HTTP 200 or 204).

**curl**

```bash
curl -sS -X PUT \
  "$TLM/mpki/api/v1/custom-attributes/certificate/a7b8c9d0-0000-4000-8000-0000000000d1" \
  -H "x-api-key: $KEY" -H "Content-Type: application/json" \
  -d @- <<'EOF'
{
  "account_id": "a1b2c3d4-0000-4000-8000-000000000001",
  "custom_attributes_request": [
    {
      "id": "f6a7b8c9-0000-4000-8000-0000000000e1",
      "value": "CC-4711 Web Shop"
    }
  ]
}
EOF
```

### 5.3 Certificates of a pool profile

`GET /mpki/api/v1/certificate-search` · **Tested live**

Lists the pool's certificates (Pools → pool). Other filters: common_name, serial_number, status, business_unit_id, seat_id.

> The search result has no custom attribute values; the portal reads them per certificate (next call).

**Example response**

```json
{
  "total": 1,
  "items": [
    {
      "id": "a7b8c9d0-0000-4000-8000-0000000000d1",
      "serial_number": "5E2F0A11C0DE0000000000000000000000000001",
      "common_name": "www.shop.example.com",
      "status": "issued",
      "valid_to": "2027-11-25T09:30:00Z",
      "profile": {
        "id": "c3d4e5f6-0000-4000-8000-0000000000a1",
        "name": "POOL-webshop-REST"
      }
    }
  ]
}
```

**curl**

```bash
curl -sS -G "$TLM/mpki/api/v1/certificate-search" \
  -H "x-api-key: $KEY" \
  --data-urlencode "profile_id=c3d4e5f6-0000-4000-8000-0000000000a1" \
  --data-urlencode "sort=valid_from:desc" \
  --data-urlencode "limit=50"
```

### 5.4 Custom attributes of a certificate

`GET /mpki/api/v1/custom-attributes/certificate/a7b8c9d0-0000-4000-8000-0000000000d1` · **Tested live**

Shows the cost center of each certificate in the pool view.

**Example response**

```json
[
  {
    "id": "f6a7b8c9-0000-4000-8000-0000000000e1",
    "name": "Cost center",
    "type": "drop_down_list",
    "values": [
      "CC-4711 Web Shop"
    ]
  }
]
```

**curl**

```bash
curl -sS -G \
  "$TLM/mpki/api/v1/custom-attributes/certificate/a7b8c9d0-0000-4000-8000-0000000000d1" \
  -H "x-api-key: $KEY" \
  --data-urlencode "account_id=a1b2c3d4-0000-4000-8000-000000000001"
```

### 5.5 Revoke a certificate

`PUT /mpki/api/v1/certificate/5E2F0A11C0DE0000000000000000000000000001/revoke` · **Tested live**

Revoke from the pool view. certificate_hold suspends instead; DELETE on the same path resumes a suspended certificate.

**Request body**

```json
{
  "revocation_reason": "superseded"
}
```

**Response:** empty body (HTTP 200 or 204).

**curl**

```bash
curl -sS -X PUT \
  "$TLM/mpki/api/v1/certificate/5E2F0A11C0DE0000000000000000000000000001/revoke" \
  -H "x-api-key: $KEY" -H "Content-Type: application/json" \
  -d @- <<'EOF'
{
  "revocation_reason": "superseded"
}
EOF
```

### 5.6 Find a certificate by serial number

`GET /mpki/api/v1/certificate/5E2F0A11C0DE0000000000000000000000000001` · **Tested live**

"Which pool, system and profile does my certificate belong to?" The certificate carries its profile, business unit, seat (= system), owners and custom attributes; the pool comes from the profile's pool: tag.

> By DNS name: GET /mpki/api/v1/certificate-search?common_name=<name> (exact match).

**Example response**

```json
{
  "id": "a7b8c9d0-0000-4000-8000-0000000000d1",
  "serial_number": "5E2F0A11C0DE0000000000000000000000000001",
  "common_name": "www.shop.example.com",
  "status": "issued",
  "profile": {
    "id": "c3d4e5f6-0000-4000-8000-0000000000a1",
    "name": "POOL-webshop-REST"
  },
  "business_unit": {
    "id": "b2c3d4e5-0000-4000-8000-00000000b001",
    "name": "POOL-webshop"
  },
  "seat": {
    "seat_id": "www.shop.example.com"
  },
  "cert_owners": [
    {
      "email": "anna.berger@example.com"
    }
  ],
  "custom_attribute_details": [
    {
      "id": "f6a7b8c9-0000-4000-8000-0000000000e1",
      "name": "Cost center",
      "values": [
        "CC-4711 Web Shop"
      ]
    }
  ],
  "issuing_ca_name": "Example Issuing CA",
  "valid_to": "2027-11-25T09:30:00Z"
}
```

**curl**

```bash
curl -sS "$TLM/mpki/api/v1/certificate/5E2F0A11C0DE0000000000000000000000000001" \
  -H "x-api-key: $KEY"
```

### 5.7 Seats used by the pool

`GET /mpki/api/v1/business-unit/b2c3d4e5-0000-4000-8000-00000000b001` · **Tested live**

available_seats_stats shows per seat type how many seats are licensed and created in the business unit. With a BU per pool this is the pool's seat consumption.

> Live finding: TLM creates a seat for every requested name, also when it then refuses the request (namespace rule). Refused requests count too.

**Example response**

```json
{
  "id": "b2c3d4e5-0000-4000-8000-00000000b001",
  "name": "POOL-webshop",
  "available_seats_stats": [
    {
      "type": "SERVER_SEAT",
      "display_name": "Server seat",
      "licensed_amount": 10,
      "allocated_amount": 0,
      "created_amount": 4
    }
  ]
}
```

**curl**

```bash
curl -sS "$TLM/mpki/api/v1/business-unit/b2c3d4e5-0000-4000-8000-00000000b001" \
  -H "x-api-key: $KEY"
```

## 6. Delete a pool

Remove a pool: certificates, profiles, business unit.

### 6.1 Delete a pool profile

`DELETE /mpki/ui-api/v1/profile/c3d4e5f6-0000-4000-8000-0000000000a1` · **Console endpoint (not public API)**

Deletes the pool's profiles after their certificates are revoked (reason cessation_of_operation).

> The public API has no profile delete (DELETE /mpki/api/v1/profile/{id} → 405). This console endpoint accepts the API key: tested live (204), after revoking the profile's certificates with reason cessation_of_operation (204).

**Response:** empty body (HTTP 200 or 204).

**curl**

```bash
curl -sS -X DELETE "$TLM/mpki/ui-api/v1/profile/c3d4e5f6-0000-4000-8000-0000000000a1" \
  -H "x-api-key: $KEY"
```

### 6.2 Delete the pool's business unit

`DELETE /mpki/api/v1/business-unit/b2c3d4e5-0000-4000-8000-00000000b001` · **Tested live**

Only the BU created for the pool (POOL-<name>) and only once it has no profiles. Shared BUs are never touched.

> Tested live: a BU with seats can't be deleted (400 internal_service_error, no message). Release its seats first: GET /mpki/api/v1/seat?business_unit_id=<id>, then DELETE /mpki/api/v1/seat/{seat_id}?seat_type_id=SERVER_SEAT&business_unit_id=<id> per seat.

**Response:** empty body (HTTP 200 or 204).

**curl**

```bash
curl -sS -X DELETE "$TLM/mpki/api/v1/business-unit/b2c3d4e5-0000-4000-8000-00000000b001" \
  -H "x-api-key: $KEY"
```

## 7. Import and recover

Bring S/MIME and TLS certificates from another PKI into TLM, and recover their escrowed private keys.

### 7.1 Import a certificate with its private key (PKCS#12)

`POST /mpki/api/v1/certificate-import` · **Tested live**

Brings an S/MIME or TLS certificate from another PKI into TLM. With the key inside, TLM escrows it (escrow: true), so it can be recovered later.

> The body is an array (bulk import). cert = base64 of the PKCS#12, password = its password. Tested live: works for S/MIME and TLS; the certificate lands on a DISCOVERY_SEAT without profile, issuer EXTERNAL_CA. Import the end-entity certificate only: a PKCS#12 that bundles CA certificates fails (invalid_hosted_type), and a CA that is registered in CA Manager makes the import fail with 500. Use a unique seat_id per certificate (e.g. <email>_<thumbprint>): an existing seat with another e-mail fails; TLM keeps the certificate's own e-mail.

**Request body**

```json
[
  {
    "cert_type": "pkcs12",
    "business_unit_id": "b2c3d4e5-0000-4000-8000-00000000b001",
    "seat_id": "anna.berger@example.com_b2d361faf555",
    "cert": "<base64 of the PKCS#12>",
    "password": "<PKCS#12 password>",
    "notes": "Migrated from the old PKI"
  }
]
```

**Example response**

```json
[
  {
    "cert_type": "pkcs12",
    "issuing_ca": "EXTERNAL_CA",
    "import_status": "SUCCESS",
    "cert_status": "issued",
    "seat": {
      "seat_id": "anna.berger@example.com_b2d361faf555",
      "type": "DISCOVERY_SEAT",
      "email": "anna.berger@example.com"
    },
    "business_unit": {
      "id": "b2c3d4e5-0000-4000-8000-00000000b001",
      "name": "Default Business Unit"
    }
  }
]
```

**curl**

```bash
curl -sS -G "$TLM/mpki/api/v1/certificate-import" \
  -H "x-api-key: $KEY" \
  --data-urlencode "trap_seat_duplicate_error=false"
```

### 7.2 Import a certificate only (no key)

`POST /mpki/api/v1/certificate-import` · **Tested live**

For certificates whose key stays on the server: TLM inventories and monitors them (expiry, owner), but has nothing to recover.

> cert = base64 of the PEM (or DER) certificate. Tested live: SUCCESS, escrow: false.

**Request body**

```json
[
  {
    "cert_type": "x509",
    "business_unit_id": "b2c3d4e5-0000-4000-8000-00000000b001",
    "seat_id": "legacy-web.example.com",
    "cert": "LS0tLS1CRUdJTiBDRVJUSUZJQ0FURS0tLS0tCk1JSUQ…",
    "notes": "Inventory only"
  }
]
```

**Example response**

```json
[
  {
    "cert_type": "x509",
    "issuing_ca": "EXTERNAL_CA",
    "import_status": "SUCCESS",
    "cert_status": "issued",
    "seat": {
      "seat_id": "legacy-web.example.com",
      "type": "DISCOVERY_SEAT"
    },
    "business_unit": {
      "id": "b2c3d4e5-0000-4000-8000-00000000b001",
      "name": "Default Business Unit"
    }
  }
]
```

**curl**

```bash
curl -sS -G "$TLM/mpki/api/v1/certificate-import" \
  -H "x-api-key: $KEY" \
  --data-urlencode "trap_seat_duplicate_error=false"
```

### 7.3 List imported certificates

`GET /mpki/api/v1/certificate-search` · **Tested live**

Imported certificates sit on discovery seats. escrow tells whether TLM holds the private key.

> seat_type_id takes the seat type name (DISCOVERY_SEAT), not an ID. Certificates found by sensors are discovery seats too. To check one import: ?serial_number=<serial>.

**Example response**

```json
{
  "total": 1,
  "items": [
    {
      "id": "a7b8c9d0-0000-4000-8000-0000000000d1",
      "serial_number": "1E6AC70000000000000000000000000000000002",
      "common_name": "Anna Berger",
      "status": "issued",
      "escrow": true,
      "extended_key_usage": "Email Protection",
      "issuing_ca_name": "Legacy Demo CA",
      "seat": {
        "seat_id": "anna.berger@example.com_b2d361faf555"
      },
      "seat_type": {
        "name": "DISCOVERY_SEAT"
      },
      "profile": {},
      "business_unit": {
        "id": "b2c3d4e5-0000-4000-8000-00000000b001",
        "name": "Default Business Unit"
      },
      "notes": "Migrated from the old PKI"
    }
  ]
}
```

**curl**

```bash
curl -sS -G "$TLM/mpki/api/v1/certificate-search" \
  -H "x-api-key: $KEY" \
  --data-urlencode "business_unit_id=b2c3d4e5-0000-4000-8000-00000000b001" \
  --data-urlencode "seat_type_id=DISCOVERY_SEAT" \
  --data-urlencode "sort=valid_from:desc" \
  --data-urlencode "limit=50"
```

### 7.4 Recover the escrowed private key

`POST /mpki/api/v1/certificate/escrow/recover/1E6AC70000000000000000000000000000000002` · **Tested live**

Returns certificate and private key as a new PKCS#12 with a one-time password. For a user who needs the key on a new device, offboarding, or a bulk migration.

> No request body. The API user needs the permission to recover escrowed certificates. Tested live: the recovered key is the imported one. Users can also recover their own key in the authenticated self-service portal when the SAML NameID equals the certificate e-mail.

**Example response**

```json
{
  "delivery_format": "pkcs12",
  "certificate": "<base64 PKCS#12: certificate + private key>",
  "pkcs12_password": "<one-time password>"
}
```

**curl**

```bash
curl -sS -X POST \
  "$TLM/mpki/api/v1/certificate/escrow/recover/1E6AC70000000000000000000000000000000002" \
  -H "x-api-key: $KEY"
```

### 7.5 Approve a key recovery

`POST /mpki/api/v1/certificate/escrow/approve/1E6AC70000000000000000000000000000000002` · **Public spec, not yet run live**

Only for profiles with dual-admin key recovery: a second administrator approves before the recover call returns the key.

> Not needed for imported certificates (no profile): the recover call returned the key directly.

**Response:** empty body (HTTP 200 or 204).

**curl**

```bash
curl -sS -X POST \
  "$TLM/mpki/api/v1/certificate/escrow/approve/1E6AC70000000000000000000000000000000002" \
  -H "x-api-key: $KEY"
```
