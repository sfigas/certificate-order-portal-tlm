# Certificate Pool Portal

A small local web app that simulates an enterprise **"certificate pool" order form** on top of the
**Trust Lifecycle Manager (TLM) REST API**.

The tool uses the DigiCert REST API to connect to DigiCert ONE (DC1).

A *pool* is a DNS namespace (plus optional IPs) delegated to an owner, with a cost center and the
allowed enrollment methods. After the order, the owner's servers request certificates for that
namespace on their own (REST API or ACME); TLM refuses names outside it.

Every TLM call the portal makes is shown in the **API console** at the bottom: request, response,
key fields, and a ready-to-copy `curl`.

## Quick start

Two ways to run it. Both need outbound HTTPS to your TLM host (directly or through a proxy,
see [Behind a proxy](#behind-a-proxy)). The mock connection works fully offline.

### A. With Docker

```bash
git clone https://github.com/sfigas/certificate-order-portal-tlm.git
cd certificate-order-portal-tlm
cp .env.example .env              # optional: port, proxy, remote access
docker compose up -d --build
# browse to http://localhost:8095
```

Settings are kept in the Docker volume `portal-data`. Stop with `docker compose down` (the volume stays).

### B. Without Docker (plain Python)

For machines where Docker isn't allowed. Needs **Python 3.12** (tested; 3.10+ should work) and four
packages from `requirements.txt` (FastAPI, uvicorn, httpx, cryptography).

Windows (PowerShell):

```powershell
git clone https://github.com/sfigas/certificate-order-portal-tlm.git
cd certificate-order-portal-tlm
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:PORTAL_DATA_DIR = "$PWD\data"
uvicorn app.main:app --host 127.0.0.1 --port 8095
```

Linux / macOS:

```bash
git clone https://github.com/sfigas/certificate-order-portal-tlm.git
cd certificate-order-portal-tlm
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
PORTAL_DATA_DIR=./data uvicorn app.main:app --host 127.0.0.1 --port 8095
```

Browse to http://localhost:8095. Stop with Ctrl+C.

- `data/` holds the connections (API keys) and the demo CA. Keep it out of shared folders; it's in `.gitignore`.
- The `.env` file is **not** read in this mode: set the variables (`HTTPS_PROXY`, `PORTAL_ALLOWED_IPS`, …) in the
  shell before starting `uvicorn`.
- If PowerShell blocks `Activate.ps1`: `Set-ExecutionPolicy -Scope Process Bypass`, or run
  `.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8095` without activating.
- Keep `--host 127.0.0.1`: the portal has no login.

### First steps in the portal

It starts on the built-in **Mock (offline demo)** connection: a simulated TLM inside the container with
demo data (business units, reference profiles, two pools, cost centers, owners). No tenant needed.

To use a real tenant: **Settings → New connection** → API key and account ID (the only required fields;
host defaults to the EU region, name to the host) → *Save and load from TLM*. The portal then reads the
tenant and you pick everything else from dropdowns: reference profiles per enrollment method (REST API,
ACME; preselected on the order page, where each order can pick another one or *None*: a new profile with
the default settings of the TLM template, *Generic Private Server Certificate* for REST,
*CA Manager Private Server Certificate* for ACME), issuing CA (active intermediate CAs from CA Manager), default business unit by name, and the
cost-center custom attribute if the account has one → *Save and activate*.
New live connections start in **dry run**: changing calls are shown in the console but not sent,
until you switch on *Send changing calls to TLM*.

## Behind a proxy

The proxy matters in two places: **installing** (pip, Docker image pull) and **running** (the portal's
calls to the TLM API). The browser talks to `localhost` only.

| Step | Docker | Plain Python |
|---|---|---|
| Install | Docker Desktop → Settings → Resources → Proxies, or `"proxies"` in `~/.docker/config.json` (also used for the `pip install` inside the build) | `pip install --proxy http://proxy.example.com:8080 -r requirements.txt` |
| Run | `HTTPS_PROXY` / `NO_PROXY` in `.env` (passed into the container) | `HTTPS_PROXY` / `NO_PROXY` in the shell before `uvicorn` |

```bash
# .env (Docker) – or export / $env: these before uvicorn (plain Python)
HTTPS_PROXY=http://proxy.example.com:8080
NO_PROXY=localhost,127.0.0.1
# only if the proxy inspects TLS (re-signs HTTPS with a company root CA):
SSL_CERT_FILE=/path/to/ca-bundle.pem
```

PowerShell: `$env:HTTPS_PROXY = "http://proxy.example.com:8080"`, `$env:NO_PROXY = "localhost,127.0.0.1"`.

Tested: the portal's TLM calls go through `HTTPS_PROXY` (forward proxy, `CONNECT <tenant>:443`).

**Check the proxy first**, with the same values, before installing anything:

```bash
curl -sS -x http://proxy.example.com:8080 -H "x-api-key: $KEY" "https://<your TLM host>/account/api/v1/user/me"
```

| Result | Meaning | Fix |
|---|---|---|
| JSON with your API user | Proxy and key work | Use the same `HTTPS_PROXY` for the portal |
| `CERTIFICATE_VERIFY_FAILED` / `self-signed certificate in chain` | The proxy inspects TLS with a company root CA | `SSL_CERT_FILE` = a PEM bundle with the public roots **plus** the company root (for Docker, mount it into the container and point `SSL_CERT_FILE` at the container path) |
| `407 Proxy Authentication Required` | The proxy wants a login | Basic auth: `http://user:password@proxy:8080` (URL-encode special characters). Windows-integrated login (NTLM/Kerberos) isn't supported by the portal: run a local helper proxy (e.g. Px or CNTLM) and use `HTTPS_PROXY=http://127.0.0.1:3128` |
| Timeout / `403` from the proxy | The TLM host isn't allowed | Ask for the host to be allowlisted on the proxy |

PAC files (automatic proxy scripts) aren't read: use the proxy host and port the PAC file returns.

## What it covers

| User story | In the portal | TLM REST calls |
|---|---|---|
| Onboarding (green field) | **Order a pool**: name, cost center, owner, DNS names / IPs, methods, BU | `POST /business-unit`, `PUT …/licensed-seats`, `POST /certificate-owners`, `POST /profile` (per method), `POST /acme-credentials/recreate`, optional `POST /account/api/v1/user` |
| Onboarding – additional checks | **Check availability** before creating: pool name and namespace overlap (incl. subdomains, CIDR, IP ranges) against **every** profile | `GET /mpki/api/v2/profile?limit=200&offset=…` (pages of 200) |
| Change | **Pools → pool → Change the pool**: namespace, cost center, owner; checked against the other pools | `GET /ui-api/v1/profile/{id}`, `PUT /profile/{id}` (full body) |
| Visibility | **Pools**: all pools read live from TLM, profiles, certificates | `GET /v2/profile`, `GET /certificate-search?profile_id=…` |
| Proof of the namespace rule | **Test a certificate** inside / outside the pool; revoke | `POST /certificate`, `PUT /certificate/{serial}/revoke` |
| Delete a pool | **Pools → pool → Delete the pool** (type the name): revoke its certificates, delete its profiles, delete its own BU when empty | `PUT …/revoke`, `DELETE /mpki/ui-api/v1/profile/{id}` (console endpoint: the public API has no profile delete, 405), `DELETE /business-unit/{id}` |
| Import and recover | **Import & recover**: import an S/MIME or TLS certificate (demo certificate from the portal's own *Legacy Demo CA*, or upload .p12/.pfx/.pem/.cer) into a BU; list imported certificates; recover an escrowed key as PKCS#12 with a one-time password | `POST /certificate-import`, `GET /certificate-search?business_unit_id=…&seat_type_id=DISCOVERY_SEAT`, `POST /certificate/escrow/recover/{serial}` |

**No portal database.** Everything about a pool is stored in TLM itself, so TLM stays the single
source of truth:

| Pool data | Stored in the TLM profile as |
|---|---|
| Pool name | tag `pool:<name>` and profile name `POOL-<name>-REST` / `-ACME` |
| Cost center | tag `cc:<value>` on the profiles (TLM copies tags onto each certificate) + the cost-center custom attribute set on each certificate |
| Owner | tag `owner:<email>` + `certificate_owner_ids` |
| DNS namespace / IPs | `allowed_list` (`*.<domain>` for subdomains; read back by the duplicate check) |
| Extra tags | tag `<key>:<value>` (or just `<key>`), e.g. `env:prod`, `region:emea`; added on the order form with **+ Add tag** like the DNS names, shown on Pools and Find, editable under *Change the pool* |

Profiles are created either by **cloning a reference profile** (read on every order) or from a
**stored JSON template** exported once from the reference (public API calls only). Switch under
*Settings → How pools are created*.

**Pool tags.** The order form has a tag list like the DNS names: **+ Add tag** adds a key and a value
(value optional), × removes it, at most 20 per pool. Keys are lowercase letters, digits, `-` and `_`.

Under *Settings → Pool tags*, predefine keys the form offers, one per line:

```
env  | Environment     | prod, test, dev | required
bu   | Business area   | Mobility, Industrial, Consumer
app  | Application ID
```

`key | Label | values | required`: the label, values and `required` are optional. Predefined keys appear
as rows on a new order (required ones can't be removed); a key with values gets a dropdown. Keys `pool`,
`cc`, `owner` and `ns` are the portal's own. *Change the pool* sends the full tag list (removed rows are
removed in TLM); an API change without `tags` keeps the existing ones.

## Verification status

Built from the public TLM OpenAPI spec and calls tested on a lab tenant.

| Item | Status |
|---|---|
| BU create, profile create from reference (clone), ACME EAB, certificate issue/search/revoke | Tested on a real tenant (Nov 2026) |
| `allowed_fqdn_regex` in `POST /profile` | **Tested live: can't be combined with the allowed list** ("Only one of allowedIpFqdn or allowedFqdnRegex can be provided"). The portal uses the list only; subdomains as `*.<domain>` entries |
| Does `*.<domain>` in the allowed list cover multi-level names (`a.b.<domain>`)? | **To test live** with Test a certificate (the mock assumes yes) |
| Pool delete (console endpoint, revoke reason `cessation_of_operation`) | **Tested live:** certificates revoked (204), profile deleted via `DELETE /mpki/ui-api/v1/profile/{id}` (204) |
| Namespace strictness | **Tested live:** an allowed-list wildcard `*.d` accepts any name ending in `d` (e.g. `xd`), exact entries are exact, regex rules are strict. The portal uses a regex rule + `ns:` tags for pools without IPs, the allowed list only when IPs are needed (and the duplicate check uses TLM's loose wildcard behaviour there) |
| Seats | **Tested live:** TLM creates a seat per requested name, also for refused requests; a BU with seats can't be deleted, so the pool delete releases them first (`DELETE /seat/{id}`) |
| Find a certificate | **Tested live:** by serial (`GET /certificate/{serial}`) or exact common name (`certificate-search?common_name=`); pool from the profile's `pool:` tag |
| ACME EAB regeneration | **Tested live with certbot:** same directory URL for all profiles; regenerating deletes the existing ACME accounts (`accountDoesNotExist`), old EAB refused (`Invalid KID`), issued certificates stay valid, new EAB registers fine. A new profile answers 403 briefly → the portal retries fetching the EAB |
| Namespace in `POST /profile` | **Tested live:** stored when sent as `allowed_list` + `allowed_ip_fqdn` (console name); the portal reads every new profile back. A new BU's profiles answer 403 for up to ~1 min, so the read-back retries |
| `tags`, `certificate_owner_ids` in `POST /profile` | **Tested live:** stored |
| Extra pool tags (Settings → Pool tags) | Tested on the mock. **To test live:** tags changed via `PUT /profile` are stored, and whether certificates issued *before* the change get the new tags (expected: no, TLM copies profile tags at issuance) |
| Cost center as a profile-level custom attribute | **Not in the public profile API.** Set per certificate (`custom_attributes` on issue) |
| Cost center on a certificate | **Tested live:** `PUT /custom-attributes/certificate/{id}` sets it on any certificate. Adding the attribute to a profile via `POST/PUT /profile` is silently ignored, and TLM refuses it in the issue request unless the profile lists it, so the portal sets it right after issuance; **Apply cost center to all** covers ACME certificates. The search result has no attribute values (fetched per certificate) |
| `GET /custom-attributes` | Tested live: the list comes back under `results` (spec says `items`); the portal reads both |
| `PUT …/licensed-seats` for a new BU | In the spec; real tenants need the Default BU reduced first |
| Clone reads `/mpki/ui-api/v1/profile/{id}` | Console endpoint, not public API; may change. Use *Stored JSON template* to avoid it |
| API token binding to the pool profiles | Not implemented yet (`api_token_binding_enabled` exists in the spec) |
| Certificate import | **Tested live (Nov 2026):** leaf-only PKCS#12 for S/MIME and TLS → `import_status: SUCCESS`, issuer `EXTERNAL_CA`, `DISCOVERY_SEAT`, no profile, `escrow: true`; `cert_type: x509` (certificate only) → `escrow: false`. A chain from a CA that is not in CA Manager works. Known failures (earlier lab runs): CA certificates bundled in the PKCS#12 (`invalid_hosted_type`, so the portal imports the leaf only), an issuing CA registered in CA Manager (500), an existing seat with another e-mail (500, so the portal uses `<email or DNS>_<thumbprint>` as seat ID) |
| Key recovery | **Tested live:** `POST /certificate/escrow/recover/{serial}` returns a new PKCS#12 + one-time password; the recovered key equals the imported key (S/MIME and TLS). No approval step for imported certificates. Password and PKCS#12 never appear in the API console |

The mock enforces the allowed list at issuance like TLM; it does not simulate roles, seat limits or rate limits.

## Settings and secrets

- Connections are stored in the Docker volume `portal-data` (`/data/settings.json`, mode 600).
- The API key is never sent back to the browser (masked hint only). Saving with an empty key keeps it.
- Secrets in responses (EAB HMAC, new API keys) are masked in the console; the real values are shown
  **once** in the order result.
- Recovered keys: the PKCS#12 and its one-time password go only to the browser that asked (download + show/copy);
  the API console shows them as hidden. Uploaded files are used in memory only and re-packed with a random password
  for the import. The *Legacy Demo CA* key lives in the volume (`/data/legacy-ca`, mode 600); `/data/imports/` keeps only
  public-key fingerprints of imports, to prove a recovery returned the same key.
- Optional: `TLM_HOST`, `TLM_API_KEY`, `TLM_ACCOUNT_ID` in `.env` create a read-only *Live (environment)* connection.
- The portal has **no login** and binds to `127.0.0.1` only. Don't expose it.

## Development

```bash
docker build -t tlm-cert-pool-portal:local .
docker run --rm -v "$PWD:/src:ro" -w /src -e PORTAL_DATA_DIR=/tmp/pd tlm-cert-pool-portal:local \
  sh -c "pip install -q --user pytest && python -m pytest -q -p no:cacheprovider tests"
```

| Path | What |
|---|---|
| `app/main.py` | FastAPI routes; every response carries the TLM `calls` for the console |
| `app/pool_service.py` | Order, check, create, change, test issue, settings discovery |
| `app/pool_logic.py` | Namespace parsing and overlap rules, pool tags |
| `app/tlm_client.py` | TLM REST client with call log, secret masking and dry run |
| `app/import_service.py` | Import (demo Legacy CA or upload, leaf-only re-pack) and key recovery |
| `app/mock_tlm.py` | Simulated TLM (same paths and JSON shapes) with a mock CA |
| `app/static/` | UI (plain HTML/CSS/JS, no build step, no external libraries) |

## License

[MIT](LICENSE). Not an official product: provided as is, without warranty. Test against a lab tenant first.
