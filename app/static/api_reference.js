/* Static reference of every TLM REST call the portal makes. Nothing here is sent anywhere.
   status: "live"    = tested on a real TLM tenant
           "spec"    = public OpenAPI spec, not yet run live
           "console" = endpoint the TLM console itself uses (not public API, may change) */
"use strict";

const ACC = "a1b2c3d4-0000-4000-8000-000000000001";
const BU = "b2c3d4e5-0000-4000-8000-00000000b001";
const PROF = "c3d4e5f6-0000-4000-8000-0000000000a1";
const REF = "d4e5f6a7-0000-4000-8000-0000000000f1";
const OWNER = "e5f6a7b8-0000-4000-8000-0000000000c1";
const ATTR = "f6a7b8c9-0000-4000-8000-0000000000e1";
const CERT = "a7b8c9d0-0000-4000-8000-0000000000d1";
const SERIAL = "5E2F0A11C0DE0000000000000000000000000001";
const ICA = "7A1C3E5F0B2D4F6A8C0E2A4C6E8F0A1B";
const LEGACY_SERIAL = "1E6AC70000000000000000000000000000000002";

const API_STORIES = [
  ["connect", "Connect and settings", "What the portal reads to fill Settings and the order form."],
  ["check", "Onboarding – additional checks", "Before anything is created: no pool name or namespace may be used twice."],
  ["create", "Onboarding – green field", "Create the pool: business unit, owner, one profile per enrollment method, credentials."],
  ["change", "Change", "Change namespace, cost center or owner of an existing pool."],
  ["use", "Use the pool", "Issue, look up, tag and revoke certificates inside the pool."],
  ["delete", "Delete a pool", "Remove a pool: certificates, profiles, business unit."],
  ["import", "Import and recover", "Bring S/MIME and TLS certificates from another PKI into TLM, and recover their escrowed private keys."],
];

const API_CALLS = [
  // ------------------------------------------------------------------ connect
  {
    story: "connect", status: "live", method: "GET", path: "/account/api/v1/user/me",
    title: "Who am I",
    why: "Checks the API key and returns the user behind it, with its account. Settings → Test connection.",
    response: { id: "0c0ffee0-…", email: "pki-portal@example.com", access_scope: "account",
      accounts: [{ id: ACC, name: "Example Corp" }] },
  },
  {
    story: "connect", status: "live", method: "GET", path: "/mpki/api/v1/business-unit", query: { limit: 100 },
    title: "List business units",
    why: "Fills the business unit dropdowns (order form and Settings).",
    response: { total: 2, items: [{ id: "0de0fa17-…", name: "Default Business Unit" }, { id: BU, name: "POOL-webshop" }] },
  },
  {
    story: "connect", status: "live", method: "GET", path: "/mpki/api/v1/custom-attributes", query: { account_id: ACC },
    title: "List custom attributes (cost centers)",
    why: "The values of the cost-center attribute fill the cost center dropdown.",
    notes: "Live TLM returns the list under \"results\" (the public spec says \"items\"). The portal reads both.",
    response: { total: 1, results: [{ id: ATTR, name: "Cost center", type: "drop_down_list", required: false,
      items: ["CC-1001 IT Infrastructure", "CC-3003 Research", "CC-4711 Web Shop"] }] },
  },
  {
    story: "connect", status: "live", method: "GET", path: "/mpki/api/v1/certificate-owners", query: { account_id: ACC, limit: 100 },
    title: "List certificate owners",
    why: "Fills the owner dropdown.",
    response: { total: 1, items: [{ id: OWNER, first_name: "Anna", last_name: "Berger", email: "anna.berger@example.com" }] },
  },
  {
    story: "connect", status: "live", method: "GET", path: "/certificate-authority/api/v1/ca",
    query: { account_id: ACC, limit: 100, offset: 0 },
    title: "List the CAs (issuing CA dropdown)",
    why: "CA Manager list of all CAs in the account. Settings shows the active intermediate CAs as the Issuing CA dropdown; the id is the ica.id of the pool profiles.",
    notes: "Same API key as TLM. If the key can't read CA Manager, the portal falls back to the issuing CAs of the newest certificates (GET /mpki/api/v1/certificate-search, ica.id and issuing_ca_name).",
    response: { total: 2, offset: 0, limit: 100, items: [
      { id: ICA, name: "Example Issuing CA", cert_type: "intermediate", status: "active" },
      { id: "0F1E2D3C4B5A69788796A5B4C3D2E1F0", name: "Example Root CA", cert_type: "root", status: "active" }] },
  },
  // ------------------------------------------------------------------ check
  {
    story: "check", status: "live", method: "GET", path: "/mpki/api/v2/profile", query: { limit: 200, offset: 0 },
    title: "Read all profiles (duplicate check)",
    why: "Every profile comes with its name, tags and allowed list. The portal compares the order with all of them: same pool name (tag pool:<name>) or overlapping DNS names / IPs → refused.",
    notes: "No server-side filter by domain or tag exists, so the portal pages through all profiles (200 per call; 1,000 profiles = 5 calls). Live TLM returns a plain list.",
    response: [{ id: PROF, name: "POOL-webshop-REST", enrollment_method: "rest_api", status: "Active",
      business_unit_name: "POOL-webshop", allowed_list: ["shop.example.com", "*.shop.example.com"],
      tags: ["pool:webshop", "cc:CC-4711 Web Shop", "owner:anna.berger@example.com"] }],
  },
  // ------------------------------------------------------------------ create
  {
    story: "create", status: "live", method: "POST", path: "/mpki/api/v1/business-unit",
    title: "Create the pool's business unit",
    why: "A BU per pool keeps rights and seats separate. Optional: the order can also use an existing (team) BU.",
    notes: "For up to about a minute after creation TLM answers 403 \"not among allowed profiles\" for the BU's profiles. The portal retries.",
    body: { name: "POOL-webshop", account: { id: ACC } },
    response: { id: BU, name: "POOL-webshop", account: { id: ACC } },
  },
  {
    story: "create", status: "spec", method: "PUT", path: `/mpki/api/v1/business-unit/${BU}/licensed-seats`,
    title: "Give the BU licensed seats",
    why: "Certificates use seats of their BU. Only sent when Settings → Licensed seats per new pool BU > 0.",
    notes: "On real tenants the seats must first be taken from the Default BU.",
    body: [{ id: "SERVER_SEAT", licensed_amount: 10 }],
    response: { id: BU, licensed_seats: [{ id: "SERVER_SEAT", licensed_amount: 10 }] },
  },
  {
    story: "create", status: "live", method: "POST", path: "/mpki/api/v1/certificate-owners",
    title: "Create the certificate owner",
    why: "Only when the order enters a new owner e-mail. The owner is linked to the profiles and shows on every certificate.",
    body: { account_id: ACC, certificate_owner: { email: "new.owner@example.com" } },
    response: { id: OWNER, email: "new.owner@example.com" },
  },
  {
    story: "create", status: "console", method: "GET", path: `/mpki/ui-api/v1/profile/${REF}`,
    title: "Read the reference profile (clone)",
    why: "The PKI team builds one reference profile per enrollment method in the console. The portal copies its enrollment method, authentication, seat ID mapping and field definitions.",
    notes: "Console endpoint: the public GET leaves out the field definitions. To avoid it, Settings → Profile creation → Stored JSON template (exported once).",
    response: { id: REF, name: "REF-TLS-REST", enrollment_method: "rest_api", authentication_method: "third_party_app",
      seat_id_mapping: "common_name", template: { id: "tpl-generic-private-server", name: "Generic Private Server Certificate" },
      fields: ["… 19 field definitions …"] },
  },
  {
    story: "create", status: "console", method: "GET", path: "/mpki/ui-api/v1/template", query: { account_id: ACC, limit: 100, offset: 0 },
    title: "Find the default template (reference profile: none)",
    why: "Only when the order picks no reference profile for a method (or Settings has none): the portal looks up the certificate template by name. REST API: \"Generic Private Server Certificate\"; ACME: \"CA Manager Private Server Certificate\".",
    notes: "Console endpoint: the public API has no template list.",
    response: { total: 21, items: [{ id: "eeabacee-0000-4000-8000-0000000000a2", name: "CA Manager Private Server Certificate", trust_type: "private", cert_type: "end_entity" }] },
  },
  {
    story: "create", status: "console", method: "GET", path: "/mpki/ui-api/v1/template/eeabacee-0000-4000-8000-0000000000a2",
    title: "Read the template's default settings",
    why: "The new profile gets the template's required fields: 365 days, sha256WithRSA, RSA 2048, key usage digital signature, extended key usage server authentication. ACME: CN and SAN DNS names from the ACME request, authentication no_auth. REST API: CN (required), SAN DNS names and IPs from the REST request, authentication third_party_app (API key). Tested live: both profiles created, the REST one issued a certificate inside the namespace and refused one outside.",
    notes: "Console endpoint. flows must list the enrollment method; otherwise the portal asks for a reference profile. The REST template has no default for key usage and extended key usage, so the portal sets digital_signature and server_authentication.",
    response: { id: "eeabacee-0000-4000-8000-0000000000a2", name: "CA Manager Private Server Certificate",
      flows: [{ enrollment_method: { id: "acme" }, authentication_methods: [{ id: "no_auth" }] }],
      fields: ["… 32 field definitions, required ones marked optional: false …"] },
  },
  {
    story: "create", status: "live", method: "POST", path: "/mpki/api/v1/profile",
    title: "Create the pool profile",
    why: "One per enrollment method: settings from the reference, plus the pool's name, BU, CA, namespace, tags and owner.",
    notes: "Tested live: allowed_list (TLM's console calls it allowed_ip_fqdn) + tags + certificate_owner_ids are stored. TLM refuses allowed list and allowed_fqdn_regex together, so subdomains are \"*.<domain>\" entries. Custom attributes on the profile are silently ignored.",
    body: { name: "POOL-webshop-REST", account_id: ACC, business_unit_id: BU, template_id: "tpl-generic-private-server",
      ica: { id: ICA }, enrollment_method: "rest_api", authentication_method: "third_party_app",
      seat_id_mapping: "common_name", renewal_window_days: 30, cert_delivery_format: "x509",
      fields: ["… copied from the reference …"],
      allowed_list: ["shop.example.com", "*.shop.example.com", "10.20.0.0/16"],
      allowed_ip_fqdn: ["shop.example.com", "*.shop.example.com", "10.20.0.0/16"],
      tags: ["pool:webshop", "cc:CC-4711 Web Shop", "owner:anna.berger@example.com"],
      certificate_owner_ids: [OWNER],
      description: "Certificate pool 'webshop' · cost center CC-4711 · owner anna.berger@…" },
    response: { id: PROF, name: "POOL-webshop-REST", status: "Active" },
  },
  {
    story: "create", status: "live", method: "POST", path: "/mpki/api/v1/acme-credentials/recreate",
    title: "ACME directory URL and EAB",
    why: "For the ACME profile: the credentials the owner's ACME clients (certbot, win-acme …) register with. Shown once.",
    notes: "Tested live with certbot: the directory URL is the same for all profiles (the EAB key ID selects the profile). Regenerating the EAB DELETES the ACME accounts registered with the old one (renewal fails: accountDoesNotExist) and the old EAB is refused (Invalid KID); certificates already issued stay valid. Rotation = re-register every ACME client of the profile. A brand-new profile answers 403 for a short time; the portal retries. The test profile only allowed RSA keys (certbot: --key-type rsa).",
    body: { profileId: PROF },
    response: { directory_url: "https://<your-tlm-host>/mpki/api/v1/acme/v2/directory/…", eab_kid: "<eab-key-id>", eab_hmac: "<eab-hmac-key (secret)>" },
  },
  {
    story: "create", status: "live", method: "POST", path: "/account/api/v1/user",
    title: "Create an API key for the pool (optional)",
    why: "A service user whose key the owner's REST clients use. The key is returned once.",
    notes: "Roles are per account; restrict the user to the pool's BU in the console if needed.",
    body: { friendly_name: "pool-webshop-20261125-0930", email: "anna.berger@example.com",
      description: "API access for certificate pool webshop", roles: ["EM_EPKI_USER_&_CERT_MANAGER"], accounts: [ACC] },
    response: { id: "<new-user-id>", friendly_name: "pool-webshop-20261125-0930", api_token: { id: "…", token: "(new API key, shown once)" } },
  },
  {
    story: "create", status: "live", method: "GET", path: `/mpki/api/v2/profile/${PROF}`,
    title: "Read the profile back",
    why: "Proves that TLM stored the namespace and tags. Done for profiles in an existing BU; for a new BU the Pools page shows the same data a minute later.",
    response: { id: PROF, name: "POOL-webshop-REST", allowed_list: ["shop.example.com", "*.shop.example.com"],
      tags: ["pool:webshop", "cc:CC-4711 Web Shop", "owner:anna.berger@example.com"], custom_attributes_fields: [] },
  },
  // ------------------------------------------------------------------ change
  {
    story: "change", status: "live", method: "PUT", path: `/mpki/api/v1/profile/${PROF}`,
    title: "Update the pool profile",
    why: "Writes the new namespace, cost center tag and owner to every profile of the pool, after the duplicate check against the other pools.",
    notes: "PUT needs the full body (as on create), not only the changed fields. The portal first reads the profile (console endpoint) and rebuilds the body.",
    body: { name: "POOL-webshop-REST", business_unit_id: BU, ica: { id: ICA }, "…": "full body as on create",
      allowed_list: ["shop.example.com", "*.shop.example.com", "*.shop2.example.com"],
      tags: ["pool:webshop", "cc:CC-1001 IT Infrastructure", "owner:anna.berger@example.com"] },
    response: { id: PROF, name: "POOL-webshop-REST" },
  },
  // ------------------------------------------------------------------ use
  {
    story: "use", status: "live", method: "POST", path: "/mpki/api/v1/certificate",
    title: "Issue a certificate",
    why: "What the owner's REST clients do. TLM checks CN and SANs against the profile's allowed list and refuses names outside the pool.",
    notes: "Outside the pool: HTTP 400 \"… is not allowed …\". Custom attributes are only accepted here if the profile lists them, so the cost center is set in the next call.",
    body: { profile: { id: PROF }, seat: { seat_id: "www.shop.example.com" }, csr: "-----BEGIN CERTIFICATE REQUEST-----…",
      delivery_format: "x509", include_ca_chain: true,
      attributes: { subject: { common_name: "www.shop.example.com" }, extensions: { san: { dns_names: ["www.shop.example.com"] } } } },
    response: { serial_number: SERIAL, delivery_format: "x509", certificate: "-----BEGIN CERTIFICATE-----…" },
  },
  {
    story: "use", status: "live", method: "PUT", path: `/mpki/api/v1/custom-attributes/certificate/${CERT}`,
    title: "Set the cost center on the certificate",
    why: "Maps the cost-center custom attribute onto one certificate. The portal does it right after issuance and with \"Apply cost center to all\" (covers ACME certificates).",
    notes: "Needs the certificate ID (not the serial): GET /mpki/api/v1/certificate/{serial} → id.",
    body: { account_id: ACC, custom_attributes_request: [{ id: ATTR, value: "CC-4711 Web Shop" }] },
    response: null,
  },
  {
    story: "use", status: "live", method: "GET", path: "/mpki/api/v1/certificate-search",
    query: { profile_id: PROF, sort: "valid_from:desc", limit: 50 },
    title: "Certificates of a pool profile",
    why: "Lists the pool's certificates (Pools → pool). Other filters: common_name, serial_number, status, business_unit_id, seat_id.",
    notes: "The search result has no custom attribute values; the portal reads them per certificate (next call).",
    response: { total: 1, items: [{ id: CERT, serial_number: SERIAL, common_name: "www.shop.example.com", status: "issued",
      valid_to: "2027-11-25T09:30:00Z", profile: { id: PROF, name: "POOL-webshop-REST" } }] },
  },
  {
    story: "use", status: "live", method: "GET", path: `/mpki/api/v1/custom-attributes/certificate/${CERT}`, query: { account_id: ACC },
    title: "Custom attributes of a certificate",
    why: "Shows the cost center of each certificate in the pool view.",
    response: [{ id: ATTR, name: "Cost center", type: "drop_down_list", values: ["CC-4711 Web Shop"] }],
  },
  {
    story: "use", status: "live", method: "PUT", path: `/mpki/api/v1/certificate/${SERIAL}/revoke`,
    title: "Revoke a certificate",
    why: "Revoke from the pool view. certificate_hold suspends instead; DELETE on the same path resumes a suspended certificate.",
    body: { revocation_reason: "superseded" },
    response: null,
  },
  {
    story: "use", status: "live", method: "GET", path: `/mpki/api/v1/certificate/${SERIAL}`,
    title: "Find a certificate by serial number",
    why: "\"Which pool, system and profile does my certificate belong to?\" The certificate carries its profile, business unit, seat (= system), owners and custom attributes; the pool comes from the profile's pool: tag.",
    notes: "By DNS name: GET /mpki/api/v1/certificate-search?common_name=<name> (exact match).",
    response: { id: CERT, serial_number: SERIAL, common_name: "www.shop.example.com", status: "issued",
      profile: { id: PROF, name: "POOL-webshop-REST" }, business_unit: { id: BU, name: "POOL-webshop" },
      seat: { seat_id: "www.shop.example.com" }, cert_owners: [{ email: "anna.berger@example.com" }],
      custom_attribute_details: [{ id: ATTR, name: "Cost center", values: ["CC-4711 Web Shop"] }],
      issuing_ca_name: "Example Issuing CA", valid_to: "2027-11-25T09:30:00Z" },
  },
  {
    story: "use", status: "live", method: "GET", path: `/mpki/api/v1/business-unit/${BU}`,
    title: "Seats used by the pool",
    why: "available_seats_stats shows per seat type how many seats are licensed and created in the business unit. With a BU per pool this is the pool's seat consumption.",
    notes: "Live finding: TLM creates a seat for every requested name, also when it then refuses the request (namespace rule). Refused requests count too.",
    response: { id: BU, name: "POOL-webshop", available_seats_stats: [{ type: "SERVER_SEAT", display_name: "Server seat",
      licensed_amount: 10, allocated_amount: 0, created_amount: 4 }] },
  },
  // ------------------------------------------------------------------ delete
  {
    story: "delete", status: "console", method: "DELETE", path: `/mpki/ui-api/v1/profile/${PROF}`,
    title: "Delete a pool profile",
    why: "Deletes the pool's profiles after their certificates are revoked (reason cessation_of_operation).",
    notes: "The public API has no profile delete (DELETE /mpki/api/v1/profile/{id} → 405). This console endpoint accepts the API key: tested live (204), after revoking the profile's certificates with reason cessation_of_operation (204).",
    response: null,
  },
  {
    story: "delete", status: "live", method: "DELETE", path: `/mpki/api/v1/business-unit/${BU}`,
    title: "Delete the pool's business unit",
    why: "Only the BU created for the pool (POOL-<name>) and only once it has no profiles. Shared BUs are never touched.",
    notes: "Tested live: a BU with seats can't be deleted (400 internal_service_error, no message). Release its seats first: GET /mpki/api/v1/seat?business_unit_id=<id>, then DELETE /mpki/api/v1/seat/{seat_id}?seat_type_id=SERVER_SEAT&business_unit_id=<id> per seat.",
    response: null,
  },
  // ------------------------------------------------------------------ import + recover
  {
    story: "import", status: "live", method: "POST", path: "/mpki/api/v1/certificate-import",
    query: { trap_seat_duplicate_error: "false" },
    title: "Import a certificate with its private key (PKCS#12)",
    why: "Brings an S/MIME or TLS certificate from another PKI into TLM. With the key inside, TLM escrows it (escrow: true), so it can be recovered later.",
    notes: "The body is an array (bulk import). cert = base64 of the PKCS#12, password = its password. Tested live: works for S/MIME and TLS; the certificate lands on a DISCOVERY_SEAT without profile, issuer EXTERNAL_CA. Import the end-entity certificate only: a PKCS#12 that bundles CA certificates fails (invalid_hosted_type), and a CA that is registered in CA Manager makes the import fail with 500. Use a unique seat_id per certificate (e.g. <email>_<thumbprint>): an existing seat with another e-mail fails; TLM keeps the certificate's own e-mail.",
    body: [{ cert_type: "pkcs12", business_unit_id: BU, seat_id: "anna.berger@example.com_b2d361faf555",
      cert: "<base64 of the PKCS#12>", password: "<PKCS#12 password>",
      notes: "Migrated from the old PKI" }],
    response: [{ cert_type: "pkcs12", issuing_ca: "EXTERNAL_CA", import_status: "SUCCESS", cert_status: "issued",
      seat: { seat_id: "anna.berger@example.com_b2d361faf555", type: "DISCOVERY_SEAT", email: "anna.berger@example.com" },
      business_unit: { id: BU, name: "Default Business Unit" } }],
  },
  {
    story: "import", status: "live", method: "POST", path: "/mpki/api/v1/certificate-import",
    query: { trap_seat_duplicate_error: "false" },
    title: "Import a certificate only (no key)",
    why: "For certificates whose key stays on the server: TLM inventories and monitors them (expiry, owner), but has nothing to recover.",
    notes: "cert = base64 of the PEM (or DER) certificate. Tested live: SUCCESS, escrow: false.",
    body: [{ cert_type: "x509", business_unit_id: BU, seat_id: "legacy-web.example.com",
      cert: "LS0tLS1CRUdJTiBDRVJUSUZJQ0FURS0tLS0tCk1JSUQ…", notes: "Inventory only" }],
    response: [{ cert_type: "x509", issuing_ca: "EXTERNAL_CA", import_status: "SUCCESS", cert_status: "issued",
      seat: { seat_id: "legacy-web.example.com", type: "DISCOVERY_SEAT" }, business_unit: { id: BU, name: "Default Business Unit" } }],
  },
  {
    story: "import", status: "live", method: "GET", path: "/mpki/api/v1/certificate-search",
    query: { business_unit_id: BU, seat_type_id: "DISCOVERY_SEAT", sort: "valid_from:desc", limit: 50 },
    title: "List imported certificates",
    why: "Imported certificates sit on discovery seats. escrow tells whether TLM holds the private key.",
    notes: "seat_type_id takes the seat type name (DISCOVERY_SEAT), not an ID. Certificates found by sensors are discovery seats too. To check one import: ?serial_number=<serial>.",
    response: { total: 1, items: [{ id: CERT, serial_number: LEGACY_SERIAL, common_name: "Anna Berger", status: "issued",
      escrow: true, extended_key_usage: "Email Protection", issuing_ca_name: "Legacy Demo CA",
      seat: { seat_id: "anna.berger@example.com_b2d361faf555" }, seat_type: { name: "DISCOVERY_SEAT" }, profile: {},
      business_unit: { id: BU, name: "Default Business Unit" }, notes: "Migrated from the old PKI" }] },
  },
  {
    story: "import", status: "live", method: "POST", path: `/mpki/api/v1/certificate/escrow/recover/${LEGACY_SERIAL}`,
    title: "Recover the escrowed private key",
    why: "Returns certificate and private key as a new PKCS#12 with a one-time password. For a user who needs the key on a new device, offboarding, or a bulk migration.",
    notes: "No request body. The API user needs the permission to recover escrowed certificates. Tested live: the recovered key is the imported one. Users can also recover their own key in the authenticated self-service portal when the SAML NameID equals the certificate e-mail.",
    response: { delivery_format: "pkcs12", certificate: "<base64 PKCS#12: certificate + private key>",
      pkcs12_password: "<one-time password>" },
  },
  {
    story: "import", status: "spec", method: "POST", path: `/mpki/api/v1/certificate/escrow/approve/${LEGACY_SERIAL}`,
    title: "Approve a key recovery",
    why: "Only for profiles with dual-admin key recovery: a second administrator approves before the recover call returns the key.",
    notes: "Not needed for imported certificates (no profile): the recover call returned the key directly.",
    response: null,
  },
];
