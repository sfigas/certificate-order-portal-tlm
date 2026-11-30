/* Certificate Pool Portal – front end (no build step, no external libraries). */
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const store = {
  get(k, d) { try { const v = localStorage.getItem(k); return v === null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* private mode */ } },
};

let META = null;        // dropdown data for the order form
let SETTINGS = null;    // connection listing

/* ================================================================== API + console */
async function api(method, url, body, label, opts = {}) {
  let res, data;
  try {
    res = await fetch(url, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
    data = await res.json();
  } catch (e) {
    throw new Error("The portal did not answer: " + e.message);
  }
  if (data.calls && data.calls.length) Console.add(label || `${method} ${url}`, data.calls, opts.select !== false);
  if (!res.ok || data.error) throw new Error(data.error || `HTTP ${res.status}`);
  return data.result;
}

function toast(msg, kind = "") {
  const t = $("#toast");
  t.textContent = msg; t.className = "toast show " + kind;
  clearTimeout(toast._t); toast._t = setTimeout(() => (t.className = "toast " + kind), 3800);
}

async function busy(btn, fn) {
  const html = btn.innerHTML; btn.disabled = true; btn.innerHTML = `<span class="spin"></span>${html}`;
  try { return await fn(); } finally { btn.disabled = false; btn.innerHTML = html; }
}

function hl(obj) {
  const s = esc(JSON.stringify(obj, null, 2) ?? "");
  return s.replace(/(&quot;(?:\\.|[^&]|&(?!quot;))*?&quot;)(\s*:)?|\b(true|false|null)\b|(-?\d+(?:\.\d+)?(?:e[+-]?\d+)?)/gi,
    (m, str, colon, lit, num) => {
      if (str) return colon ? `<span class="j-k">${str}</span>${colon}` : `<span class="j-s">${str}</span>`;
      if (lit) return `<span class="j-b">${lit}</span>`;
      return `<span class="j-n">${num}</span>`;
    });
}

const Console = {
  groups: store.get("console.groups", []).slice(0, 30),
  sel: null,
  tab: "response",
  add(label, calls, select = true) {
    this.groups.unshift({ label, time: new Date().toLocaleTimeString(), calls });
    this.groups = this.groups.slice(0, 30);
    store.set("console.groups", this.groups);
    if (select || !this.sel) {
      // show the most important call: the first error, else the first changing call, else the last one
      const pickCall = calls.find((c) => c.error) || calls.find((c) => c.method !== "GET" && !c.waiting) || calls[calls.length - 1];
      this.sel = pickCall.id;
    }
    this.render();
  },
  find(id) { for (const g of this.groups) for (const c of g.calls) if (c.id === id) return c; return null; },
  render() {
    const n = this.groups.reduce((a, g) => a + g.calls.length, 0);
    $("#c-count").textContent = n;
    $("#c-calls").innerHTML = this.groups.map((g) => `
      <div class="group">${esc(g.label)} · ${esc(g.time)}</div>
      ${g.calls.map((c) => `
        <div class="call ${c.id === this.sel ? "sel" : ""}" data-id="${c.id}">
          <span class="m ${esc(c.method)}">${esc(c.method)}</span>
          <div style="min-width:0"><div class="purpose">${esc(c.purpose || c.method)}</div>
            <span class="path">${esc(pathOf(c.url))}</span></div>
          ${statusChip(c)}
        </div>`).join("")}`).join("") || `<div class="detail"><div class="empty-c">No calls yet.</div></div>`;
    $$("#c-calls .call").forEach((el) => el.addEventListener("click", () => { this.sel = el.dataset.id; this.render(); }));
    this.renderDetail();
  },
  renderDetail() {
    const c = this.sel && this.find(this.sel);
    const d = $("#c-detail");
    if (!c) { d.innerHTML = `<div class="empty-c">Select a call to see the request and the response.</div>`; return; }
    const kf = keyFields(c);
    let content;
    if (this.tab === "request") {
      content = `<pre class="json">${hl({ method: c.method, url: c.url, headers: c.request_headers })}</pre>` +
        (c.request_body != null ? `<div class="faint small" style="margin:10px 0 6px">Body</div><pre class="json">${hl(c.request_body)}</pre>` : "");
    } else if (this.tab === "curl") {
      content = `<pre class="json">${esc(curlOf(c))}</pre>`;
    } else {
      content = c.error && c.response_body == null
        ? `<pre class="json">${esc(c.error)}</pre>`
        : `<pre class="json">${hl(c.response_body)}</pre>${c.response_headers ? `<div class="faint small" style="margin:10px 0 6px">Response headers</div><pre class="json">${hl(c.response_headers)}</pre>` : ""}`;
    }
    d.innerHTML = `
      <div class="dhead"><span class="m ${esc(c.method)}" style="padding:2px 8px">${esc(c.method)}</span>
        <span class="url">${esc(c.url)}</span>${statusChip(c)}<span class="ms">${c.ms != null ? c.ms + " ms" : ""}</span></div>
      <div class="small" style="color:#a9bde3;margin:-4px 0 10px">${esc(c.purpose || "")}</div>
      ${kf.length ? `<div class="keyfields">${kf.map(([k, v, err]) => `<div class="kf ${err ? "err" : ""}"><span>${esc(k)}</span><b>${esc(v)}</b></div>`).join("")}</div>` : ""}
      <div class="dtabs">
        ${["response", "request", "curl"].map((t) => `<button data-t="${t}" class="${this.tab === t ? "on" : ""}">${{ response: "Response", request: "Request", curl: "curl" }[t]}</button>`).join("")}
        <span class="sp"></span><button data-copy="1">Copy</button>
      </div>${content}`;
    $$(".dtabs button[data-t]", d).forEach((b) => b.addEventListener("click", () => { this.tab = b.dataset.t; this.renderDetail(); }));
    $(".dtabs button[data-copy]", d).addEventListener("click", () => {
      const txt = this.tab === "curl" ? curlOf(c) : JSON.stringify(this.tab === "request" ? { method: c.method, url: c.url, body: c.request_body } : c.response_body, null, 2);
      navigator.clipboard?.writeText(txt).then(() => toast("Copied"), () => toast("Copy failed", "bad"));
    });
  },
};

function pathOf(url) { try { const u = new URL(url); return u.pathname + u.search; } catch { return url; } }
function statusChip(c) {
  const s = c.status;
  if (s === "DRY RUN") return `<span class="sc sD">DRY RUN</span>`;
  if (c.waiting) return `<span class="sc sW" title="TLM not ready yet, retried">${esc(s)} · wait</span>`;
  if (s === "ERROR" || s == null) return `<span class="sc sE">${s == null ? "…" : "ERR"}</span>`;
  return `<span class="sc s${String(s)[0]}">${esc(s)}</span>`;
}
function keyFields(c) {
  const out = [];
  if (c.dry_run) out.push(["Not sent", "dry run is on"]);
  if (c.error) out.push(["Error", c.error, true]);
  if (c.waiting) out.push(["Waiting", "TLM is not ready yet (new business unit). The portal retried: " + c.waiting]);
  const r = c.response_body;
  const pick = (o, label) => {
    if (!o || typeof o !== "object" || Array.isArray(o)) return;
    const keys = ["id", "name", "status", "enrollment_method", "serial_number", "common_name", "valid_to",
      "directory_url", "eab_kid", "eab_hmac", "friendly_name", "email", "total"];
    for (const k of keys) if (o[k] != null && typeof o[k] !== "object") out.push([label + k, String(o[k])]);
    if (Array.isArray(o.items)) out.push([label + "items returned", String(o.items.length)]);
    if (Array.isArray(o.allowed_list) && o.allowed_list.length) out.push([label + "allowed_list", o.allowed_list.join(", ")]);
    if (o.api_token && o.api_token.token) out.push([label + "api_token", String(o.api_token.token)]);
  };
  if (!c.dry_run) pick(r, "");
  if (!c.dry_run && Array.isArray(r) && r[0] && r[0].import_status) {
    const x = r[0];
    out.push(["import_status", x.import_status]);
    if (x.error_message) out.push(["error_message", x.error_message, true]);
    if (x.seat) out.push(["seat", `${x.seat.seat_id} (${x.seat.type || ""})`]);
    if (x.issuing_ca) out.push(["issuing_ca", x.issuing_ca]);
  }
  if (!c.dry_run && r && r.delivery_format) { out.push(["delivery_format", r.delivery_format]); out.push(["pkcs12_password", "hidden in the console"]); }
  if (c.method !== "GET" && c.request_body && typeof c.request_body === "object") {
    const b = c.request_body;
    if (b.name) out.push(["→ name", b.name]);
    if (b.business_unit_id) out.push(["→ business_unit_id", b.business_unit_id]);
    if (Array.isArray(b.allowed_list)) out.push(["→ allowed_list", b.allowed_list.join(", ")]);
    if (Array.isArray(b.tags)) out.push(["→ tags", b.tags.join(", ")]);
    if (b.attributes?.subject?.common_name) out.push(["→ common_name", b.attributes.subject.common_name]);
    if (b.revocation_reason) out.push(["→ reason", b.revocation_reason]);
    if (Array.isArray(b) && b[0] && b[0].cert_type) {
      out.push(["→ cert_type", b[0].cert_type]); out.push(["→ seat_id", b[0].seat_id]); out.push(["→ business_unit_id", b[0].business_unit_id]);
    }
  }
  return out.slice(0, 14);
}
function curlOf(c) {
  const lines = [`curl -sS -X ${c.method} "${c.url.replace(/^https:\/\/[^/]+/, "$TLM")}"`, `  -H "x-api-key: $KEY"`];
  if (c.request_body != null) {
    lines.push(`  -H "Content-Type: application/json"`);
    lines.push(`  -d '${JSON.stringify(c.request_body).replace(/'/g, "'\\''")}'`);
  }
  return `export TLM="${(c.url.match(/^https:\/\/[^/]+/) || [""])[0]}"   # read KEY hidden: read -rs KEY\n` + lines.join(" \\\n") +
    (c.request_body != null ? "\n\n# Long or secret values in the body are shortened/masked in this view." : "");
}

function initConsole() {
  const el = $("#console");
  const h = store.get("console.h", 300);
  document.documentElement.style.setProperty("--console-h", h + "px");
  if (store.get("console.collapsed", false)) { el.classList.add("collapsed"); $("#c-toggle").textContent = "Show ▴"; document.documentElement.style.setProperty("--console-h", "42px"); }
  $("#c-toggle").addEventListener("click", () => {
    const col = el.classList.toggle("collapsed");
    $("#c-toggle").textContent = col ? "Show ▴" : "Hide ▾";
    document.documentElement.style.setProperty("--console-h", (col ? 42 : store.get("console.h", 300)) + "px");
    store.set("console.collapsed", col);
  });
  $("#c-clear").addEventListener("click", () => { Console.groups = []; Console.sel = null; store.set("console.groups", []); Console.render(); });
  let drag = null;
  $("#console-grip").addEventListener("mousedown", (e) => { drag = { y: e.clientY, h: el.offsetHeight }; e.preventDefault(); });
  window.addEventListener("mousemove", (e) => {
    if (!drag || el.classList.contains("collapsed")) return;
    const nh = Math.max(160, Math.min(window.innerHeight - 140, drag.h + (drag.y - e.clientY)));
    document.documentElement.style.setProperty("--console-h", nh + "px");
    store.set("console.h", nh);
  });
  window.addEventListener("mouseup", () => (drag = null));
  Console.render();
}

/* ================================================================== navigation + connection pill */
function showPage(name) {
  $$(".nav button").forEach((b) => b.classList.toggle("active", b.dataset.page === name));
  $$(".page").forEach((p) => p.classList.toggle("active", p.id === "page-" + name));
  store.set("page", name);
  if (name === "pools") loadPools();
  if (name === "settings") loadSettings();
  if (name === "import") loadImports(true);
}

function renderConn() {
  const a = SETTINGS && SETTINGS.configs[SETTINGS.active];
  if (!a) { $("#conn").innerHTML = ""; return; }
  $("#conn").innerHTML = `
    <span class="pill ${a.mode === "mock" ? "mock" : "live"}" title="Active connection"><span class="dot"></span>${esc(SETTINGS.active)} · ${esc(a.host)}</span>
    ${a.send_changes ? `<span class="pill send" title="POST/PUT calls are sent to TLM">Sends changes</span>`
      : `<span class="pill dry" title="POST/PUT calls are shown in the API console but not sent">Dry run</span>`}`;
}

/* ================================================================== namespace editor */
function nsEditor(dnsBox, ipBox, addDns, addIp, onChange) {
  const dnsRow = (v = { domain: "", subdomains: true }) => {
    const r = document.createElement("div"); r.className = "ns-row";
    r.innerHTML = `<input type="text" placeholder="app1.example.com" value="${esc(v.domain)}" autocomplete="off">
      <select><option value="1">Name + all subdomains</option><option value="0">Only this exact name</option></select>
      <button class="icon-btn" title="Remove">×</button>`;
    $("select", r).value = v.subdomains ? "1" : "0";
    $("button", r).addEventListener("click", () => { r.remove(); onChange(); });
    r.addEventListener("input", onChange); r.addEventListener("change", onChange);
    dnsBox.appendChild(r);
  };
  const ipRow = (v = "") => {
    const r = document.createElement("div"); r.className = "ns-row ip";
    r.innerHTML = `<input type="text" placeholder="10.20.0.0/16" value="${esc(v)}" autocomplete="off"><button class="icon-btn" title="Remove">×</button>`;
    $("button", r).addEventListener("click", () => { r.remove(); onChange(); });
    r.addEventListener("input", onChange);
    ipBox.appendChild(r);
  };
  addDns.addEventListener("click", () => { dnsRow(); onChange(); });
  addIp.addEventListener("click", () => { ipRow(); onChange(); });
  return {
    get() {
      return {
        dns: $$(".ns-row:not(.ip)", dnsBox).map((r) => ({ domain: $("input", r).value.trim(), subdomains: $("select", r).value === "1" })).filter((x) => x.domain),
        ips: $$(".ns-row.ip input", ipBox).map((i) => i.value.trim()).filter(Boolean),
      };
    },
    set(dns, ips) {
      dnsBox.innerHTML = ""; ipBox.innerHTML = "";
      (dns.length ? dns : [{ domain: "", subdomains: true }]).forEach(dnsRow);
      ips.forEach(ipRow);
    },
  };
}
function nsFromLabels(labels) {
  const dns = [], ips = [];
  for (const l of labels) {
    if (/^[\d.:/\-a-f]+$/i.test(l) && /\d/.test(l) && !/[g-z]/i.test(l)) ips.push(l);
    else dns.push({ domain: l.replace(/^\*\./, ""), subdomains: l.startsWith("*.") });
  }
  return { dns, ips };
}

/* ================================================================== pool tags */
// Row editor like the DNS names: "+ Add tag" adds key + value. Keys defined in Settings → Pool tags
// get their value list as a dropdown (required ones can't be removed); any other key is free text.
// No value = plain tag. Stored in TLM as profile tags key:value.
function tagEditor(box, addBtn, onChange) {
  let fields = [], fieldsSig = "";
  const listId = box.id + "-keys";
  const fieldOf = (k) => fields.find((f) => f.key === k);
  const valueCtl = (k, v) => {
    const f = fieldOf(k);
    if (f && f.values.length) {
      return `<select class="tag-val"><option value="">${esc(f.label)}${f.required ? " (required)" : ""}…</option>
        ${v && !f.values.includes(v) ? `<option value="${esc(v)}" selected>${esc(v)} (not in the list)</option>` : ""}
        ${f.values.map((x) => `<option ${x === v ? "selected" : ""}>${esc(x)}</option>`).join("")}</select>`;
    }
    return `<input type="text" class="tag-val" value="${esc(v)}" maxlength="100" autocomplete="off"
      placeholder="${esc(f ? f.label : "value (optional)")}${f && f.required ? " (required)" : ""}">`;
  };
  const markDupes = () => {
    const seen = {};
    $$(".tag-key", box).forEach((i) => { const k = i.value.trim().toLowerCase(); seen[k] = (seen[k] || 0) + (k ? 1 : 0); });
    $$(".tag-key", box).forEach((i) => i.classList.toggle("invalid", seen[i.value.trim().toLowerCase()] > 1));
  };
  const row = (k = "", v = "", fixed = false) => {
    const r = document.createElement("div"); r.className = "ns-row tag";
    r.innerHTML = `<input type="text" class="tag-key mono" list="${listId}" placeholder="key, e.g. env" value="${esc(k)}"
        ${fixed ? `readonly title="${esc(fieldOf(k)?.label || k)}: required in Settings"` : ""} autocomplete="off" maxlength="32">
      ${valueCtl(k, v)}
      <button class="icon-btn" title="Remove" ${fixed ? `style="visibility:hidden"` : ""}>×</button>`;
    $("button", r).addEventListener("click", () => { r.remove(); markDupes(); onChange(); });
    $(".tag-key", r).addEventListener("change", () => {      // key picked: switch the value to its dropdown
      const key = $(".tag-key", r).value.trim().toLowerCase();
      $(".tag-key", r).value = key;
      const old = $(".tag-val", r).value;
      $(".tag-val", r).outerHTML = valueCtl(key, old);
      markDupes(); onChange();
    });
    r.addEventListener("input", () => { markDupes(); onChange(); });
    r.addEventListener("change", onChange);
    box.appendChild(r);
    return r;
  };
  const api = {
    get() {
      const out = {};
      $$(".ns-row.tag", box).forEach((r) => {
        const k = $(".tag-key", r).value.trim().toLowerCase(), v = $(".tag-val", r).value.trim();
        if (k || v) out[k] = v;
      });
      return out;
    },
    // current: {key: value}; presets: also show empty rows for the optional Settings keys
    set(current = {}, presets = false) {
      box.innerHTML = `<datalist id="${listId}">${fields.map((f) => `<option value="${esc(f.key)}">${esc(f.label)}</option>`).join("")}</datalist>`;
      fields.filter((f) => f.required).forEach((f) => row(f.key, current[f.key] || "", true));
      if (presets) fields.filter((f) => !f.required && !(f.key in current)).forEach((f) => row(f.key, ""));
      Object.entries(current).filter(([k]) => !fieldOf(k)?.required).forEach(([k, v]) => row(k, v));
      markDupes();
    },
    setFields(list, presets = false) {
      const sigNew = JSON.stringify(list || []);
      if (sigNew === fieldsSig) return;
      // keep what the user typed; drop the empty preset rows of the old Settings keys
      const keep = Object.fromEntries(Object.entries(fieldsSig ? api.get() : {}).filter(([k, v]) => v !== "" || !fieldOf(k)));
      fields = list || []; fieldsSig = sigNew;
      api.set(keep, presets);
    },
  };
  addBtn.addEventListener("click", () => { $(".tag-key", row()).focus(); onChange(); });
  return api;
}
const tagChips = (tags) => Object.entries(tags || {}).map(([k, v]) => `<span class="chip">${esc(v ? `${k}:${v}` : k)}</span>`).join("");

/* ================================================================== order page */
let ORDER_NS, ORDER_TAGS, CHECKED_SIG = null;

function orderData() {
  const ns = ORDER_NS.get();
  const owner = $("#o-owner").value;
  return {
    pool: $("#o-pool").value.trim().toLowerCase(),
    cost_center: $("#o-cc").value,
    tags: ORDER_TAGS.get(),
    owner_id: owner && owner !== "__new" ? owner : "",
    owner_email: owner === "__new" ? $("#o-owner-email").value.trim() : "",
    dns: ns.dns, ips: ns.ips,
    methods: $$("#o-methods input:checked").map((i) => i.value),
    bu_mode: $("#o-bu").value === "__new" ? "new" : "existing",
    bu_id: $("#o-bu").value === "__new" ? "" : $("#o-bu").value,
    service_user: $("#o-svc").checked,
    refs: Object.fromEntries($$("#o-methods input:checked").map((i) => [i.value, $(`#o-ref-${i.value}`)?.value ?? "__stored"])
      .filter(([, v]) => v !== "__stored")),
  };
}

// What a method's new profile is based on, for the summary
function refLabel(method) {
  const sel = $(`#o-ref-${method}`);
  if (!sel) return "";
  if (sel.value === "__stored") return "stored JSON template";
  if (!sel.value) return "new, TLM defaults";
  return "copy of " + (sel.selectedOptions[0]?.text || sel.value).replace(" (Settings)", "");
}
const refHint = (x, v) => v === ""
  ? `New profile from the template <i>${esc(x?.defaults_template || "")}</i> with TLM's default settings.`
  : "The pool profile copies this profile's certificate settings.";
const sig = (o) => JSON.stringify(o);

function renderOrderForm() {
  const m = META || { cost_centers: [], owners: [], business_units: [], methods: [], connection: {} };
  const keep = (id) => $(id).value;
  const cc = keep("#o-cc"), ow = keep("#o-owner"), bu = keep("#o-bu");
  $("#o-cc").innerHTML = `<option value="">Choose a cost center…</option>` + m.cost_centers.map((c) => `<option>${esc(c)}</option>`).join("");
  $("#o-owner").innerHTML = `<option value="">Choose an owner…</option>` +
    m.owners.map((o) => `<option value="${esc(o.id)}">${esc(o.name ? `${o.name} · ${o.email}` : o.email)}</option>`).join("") +
    `<option value="__new">+ New owner…</option>`;
  $("#o-bu").innerHTML = `<option value="__new">New business unit for this pool</option>` +
    m.business_units.map((b) => `<option value="${esc(b.id)}">${esc(b.name)}</option>`).join("");
  if (cc) $("#o-cc").value = cc; if (ow) $("#o-owner").value = ow; if (bu) $("#o-bu").value = bu || "__new";
  ORDER_TAGS.setFields(m.tag_fields || [], true);
  const sel = $$("#o-methods input:checked").map((i) => i.value);
  const desc = { rest_api: "Servers or scripts call the TLM REST API with an API key.", acme: "Any ACME client (certbot, win-acme …) with EAB credentials." };
  $("#o-methods").innerHTML = m.methods.map((x) => `
    <label class="choice ${x.ready ? "" : "disabled"} ${sel.includes(x.id) ? "on" : ""}" title="${esc(x.hint)}">
      <input type="checkbox" value="${esc(x.id)}" ${x.ready ? "" : "disabled"} ${sel.includes(x.id) ? "checked" : ""}>
      <b>${esc(x.label)}</b><span>${esc(x.ready ? desc[x.id] : x.hint)}</span></label>`).join("") ||
    `<div class="notice warn">No enrollment methods available. Configure the reference profiles in Settings.</div>`;
  // Reference profile per method: preselected from Settings; "none" = new profile with TLM defaults
  const prevRefs = Object.fromEntries(m.methods.map((x) => [x.id, $(`#o-ref-${x.id}`)?.value]));
  $("#o-refs").innerHTML = m.methods.map((x) => {
    const cur = prevRefs[x.id] !== undefined ? prevRefs[x.id] : (x.ref_default || "");
    const refs = x.refs || [];
    const missing = cur && cur !== "__stored" && !refs.some((r) => r.id === cur);
    return `<div class="field" id="o-ref-wrap-${esc(x.id)}"><label for="o-ref-${esc(x.id)}">Reference profile · ${esc(x.label)}</label>
      <select id="o-ref-${esc(x.id)}">
        ${x.ref_default === "__stored" ? `<option value="__stored" ${cur === "__stored" ? "selected" : ""}>Stored JSON template (Settings)</option>` : ""}
        ${missing ? `<option value="${esc(cur)}" selected>${esc(cur)} (not found in TLM)</option>` : ""}
        ${refs.map((r) => `<option value="${esc(r.id)}" ${r.id === cur ? "selected" : ""}>${esc(r.name)}${r.id === x.ref_default ? " (Settings)" : ""}</option>`).join("")}
        <option value="" ${cur === "" ? "selected" : ""}>None: create new with TLM defaults</option>
      </select>
      <div class="hint">${refHint(x, cur)}</div></div>`;
  }).join("");
  $$("#o-refs select").forEach((sel) => sel.addEventListener("change", () => {
    const x = m.methods.find((y) => `o-ref-${y.id}` === sel.id);
    sel.parentElement.querySelector(".hint").innerHTML = refHint(x, sel.value);
    orderChanged();
  }));
  $$("#o-methods input").forEach((i) => i.addEventListener("change", () => { i.closest(".choice").classList.toggle("on", i.checked); orderChanged(); }));
  if (m.warnings && m.warnings.length) $("#o-check-result").innerHTML = `<div class="notice warn"><b>Connection</b>${m.warnings.map(esc).join("<br>")}</div>`;
  orderChanged(true);
}

function orderChanged(keepResult) {
  const o = orderData();
  $("#o-pool-prefix").textContent = `POOL-${o.pool || "…"}`;
  $("#o-owner-email").style.display = $("#o-owner").value === "__new" ? "" : "none";
  $("#o-svc-wrap").style.display = o.methods.includes("rest_api") ? "" : "none";
  $$("#o-refs [id^=o-ref-wrap-]").forEach((w) => (w.style.display = o.methods.includes(w.id.replace("o-ref-wrap-", "")) ? "" : "none"));
  $("#o-bu-hint").textContent = o.bu_mode === "new" ? `TLM business unit "POOL-${o.pool || "…"}", only for this pool.` : "The pool's profiles are created in this existing business unit.";
  const allowed = [];
  o.dns.forEach((d) => { allowed.push(d.domain); if (d.subdomains) allowed.push("*." + d.domain); });
  allowed.push(...o.ips);
  const profiles = o.methods.map((x) => [`POOL-${o.pool || "…"}-${x === "rest_api" ? "REST" : "ACME"}`, refLabel(x)]);
  const ownerTxt = o.owner_email || ($("#o-owner").selectedOptions[0]?.value ? $("#o-owner").selectedOptions[0].text : "");
  const tags = [`pool:${o.pool || "…"}`, o.cost_center && `cc:${o.cost_center}`, ownerTxt && `owner:${(ownerTxt.split(" · ").pop())}`,
    ...Object.entries(o.tags).filter(([k, v]) => k && (v || !(META?.tag_fields || []).some((f) => f.key === k))).map(([k, v]) => (v ? `${k}:${v}` : k))].filter(Boolean);
  const dry = SETTINGS && !SETTINGS.configs[SETTINGS.active]?.send_changes;
  $("#o-summary").innerHTML = `
    <dt>Profiles</dt><dd>${profiles.length ? `${profiles.map(([p, r]) => `<div style="margin-bottom:4px"><span class="chip accent">${esc(p)}</span>${r ? `<div class="faint small">${esc(r)}</div>` : ""}</div>`).join("")}` : `<span class="faint">pick a method</span>`}</dd>
    <dt>Namespace</dt><dd>${allowed.length ? `<div class="chips">${allowed.map((a) => `<span class="chip mono">${esc(a)}</span>`).join("")}</div>
      <div class="faint small" style="margin-top:4px">${o.ips.length ? "TLM allowed list (needed for IPs)" : "TLM regex rule (strict) + ns: tags"}</div>` : `<span class="faint">add DNS names</span>`}</dd>
    <dt>Tags</dt><dd><div class="chips">${tags.map((t) => `<span class="chip">${esc(t)}</span>`).join("")}</div></dd>
    <dt>Business unit</dt><dd>${esc(o.bu_mode === "new" ? `new: POOL-${o.pool || "…"}` : $("#o-bu").selectedOptions[0]?.text || "")}</dd>
    ${dry ? `<dt>Mode</dt><dd><span class="chip dry">Dry run: calls are shown, not sent</span></dd>` : ""}`;
  const ready = CHECKED_SIG && CHECKED_SIG === sig(o);
  $("#o-create").disabled = !ready;
  if (!keepResult && CHECKED_SIG && !ready) {
    CHECKED_SIG = null;
    $("#o-check-result").innerHTML = `<div class="notice">The order changed. Check availability again.</div>`;
  }
}

function renderCheck(res) {
  if (res.ok && res.resume) {
    return `<div class="notice warn"><b>Pool exists partly</b>An earlier order stopped half way. Already in TLM: ${res.resume.existing.map(esc).join(", ")}
      (business unit ${esc(res.resume.bu_name || "")}).<br>${res.resume.missing.length ? `<b style="display:inline">Create pool</b> adds the missing: ${res.resume.missing.map(esc).join(", ")}.` : "Nothing is missing."}</div>`;
  }
  if (res.ok) {
    return `<div class="notice ok"><b>✓ Available</b>Compared with ${res.profiles_checked} existing profiles: no pool name or namespace overlap.</div>` +
      (res.warning ? `<div class="notice warn mt-s">${esc(res.warning)}</div>` : "");
  }
  return `<div class="notice bad"><b>✗ Not available</b>The order conflicts with ${res.findings.length} existing profile(s):
    <ul>${res.findings.map((f) => `<li><b style="display:inline">${esc(f.profile)}</b>${f.pool ? ` (pool ${esc(f.pool)})` : ""}: ${f.reasons.map(esc).join("; ")}</li>`).join("")}</ul></div>`;
}

function renderSteps(steps) {
  const icon = { ok: "✓", fail: "✗", warn: "!", dry: "◌" };
  return `<ul class="steps">${steps.map((s) => `<li><span class="st ${esc(s.status)}">${icon[s.status] || "•"}</span>
    <div><b>${esc(s.title)}</b><small>${esc(s.detail)}${s.id ? ` · <code>${esc(s.id)}</code>` : ""}</small></div></li>`).join("")}</ul>`;
}

function renderCredentials(list) {
  if (!list || !list.length) return "";
  return list.map((g) => `<div class="secret-box"><h3>🔑 ${esc(g.title)}</h3>
    <div class="kv">${g.items.map(([k, v]) => `<span class="muted">${esc(k)}</span><span class="v">${esc(v)}</span>
      <button class="btn ghost sm" data-copy="${esc(v)}">Copy</button>`).join("")}</div>
    <div class="small muted mt-s">Shown once. Hand it to the owner through your password vault, not by e-mail or chat.</div></div>`).join("");
}
function bindCopy(root) {
  $$("[data-copy]", root).forEach((b) => b.addEventListener("click", () =>
    navigator.clipboard?.writeText(b.dataset.copy).then(() => toast("Copied"), () => toast("Copy failed", "bad"))));
}

function initOrder() {
  ORDER_NS = nsEditor($("#o-dns"), $("#o-ips"), $("#o-add-dns"), $("#o-add-ip"), () => orderChanged());
  ORDER_NS.set([], []);
  ORDER_TAGS = tagEditor($("#o-tags"), $("#o-add-tag"), () => orderChanged());
  ["#o-pool", "#o-cc", "#o-owner", "#o-owner-email", "#o-bu", "#o-svc"].forEach((id) => {
    $(id).addEventListener("input", () => orderChanged()); $(id).addEventListener("change", () => orderChanged());
  });
  $("#o-check").addEventListener("click", (e) => busy(e.currentTarget, async () => {
    const o = orderData();
    $("#o-create-result").innerHTML = "";
    try {
      const res = await api("POST", "/api/pools/check", o, `Check order "${o.pool}"`);
      $("#o-check-result").innerHTML = renderCheck(res);
      CHECKED_SIG = res.ok ? sig(o) : null;
    } catch (err) {
      CHECKED_SIG = null;
      $("#o-check-result").innerHTML = `<div class="notice bad"><b>Order incomplete</b>${esc(err.message)}</div>`;
    }
    orderChanged(true);
  }));
  $("#o-create").addEventListener("click", (e) => busy(e.currentTarget, async () => {
    const o = orderData();
    try {
      const res = await api("POST", "/api/pools", o, `Create pool "${o.pool}"`);
      if (!res.ok) { $("#o-check-result").innerHTML = renderCheck(res.check); CHECKED_SIG = null; orderChanged(true); return; }
      $("#o-create-result").innerHTML = `<div class="notice ${res.dry_run ? "dry" : "ok"} mt"><b>${res.dry_run ? "Dry run complete" : "✓ Pool created"}</b>
        ${res.dry_run ? "Nothing was sent to TLM. The API console shows every call the order would make." : "The owner can now request certificates for the namespace."}</div>
        ${renderSteps(res.steps)}${renderCredentials(res.credentials)}`;
      bindCopy($("#o-create-result"));
      CHECKED_SIG = null; $("#o-create").disabled = true;
      if (!res.dry_run) { toast(`Pool ${o.pool} created`, "ok"); loadMeta(true); }
      $("#o-create-result").scrollIntoView({ behavior: "smooth", block: "nearest" });
    } catch (err) {
      $("#o-create-result").innerHTML = `<div class="notice bad mt"><b>Order failed</b>${esc(err.message)}<br><span class="small">The API console shows which call failed. Steps before it may already exist in TLM:
        click <b>Check availability</b> and <b>Create pool</b> again, and the portal adds only what is missing.</span></div>`;
    }
  }));
}

/* ================================================================== pools page */
let POOL_CACHE = null;

async function loadPools() {
  $("#pool-detail").style.display = "none"; $("#pools-list").style.display = "";
  const a = SETTINGS && SETTINGS.configs[SETTINGS.active];
  $("#pools-reset").style.display = a && a.mode === "mock" ? "" : "none";
  $("#pools-grid").innerHTML = `<div class="card empty">Loading pools from TLM…</div>`;
  try {
    const r = await api("GET", "/api/pools", null, "Load pools");
    POOL_CACHE = r;
    $("#pools-stats").innerHTML = `<span class="chip accent">${r.pools.length} pools</span><span class="chip">${r.profiles_total} profiles in TLM</span><span class="chip">${r.other_profiles} not in a pool</span>`;
    $("#pools-grid").innerHTML = r.pools.map((p) => `
      <div class="card pool-card" data-pool="${esc(p.name)}">
        <div class="title"><b>${esc(p.name)}</b><div class="chips">${p.profiles.map((x) => `<span class="chip accent">${esc(x.method_label)}</span>`).join("")}</div></div>
        <div class="meta"><span>Cost center</span><span>${esc(p.cost_center || "—")}</span>
          <span>Owner</span><span>${esc(p.owner || "—")}</span>
          <span>Business unit</span><span>${esc(p.business_units.join(", ") || "—")}</span></div>
        <div class="chips">${p.namespace.map((n) => `<span class="chip mono">${esc(n)}</span>`).join("")}</div>
        ${Object.keys(p.tags || {}).length ? `<div class="chips mt-s">${tagChips(p.tags)}</div>` : ""}
      </div>`).join("") || `<div class="card empty">No pools yet. Order the first one on the <b>Order a pool</b> page.</div>`;
    $$(".pool-card").forEach((c) => c.addEventListener("click", () => openPool(c.dataset.pool)));
  } catch (err) {
    $("#pools-grid").innerHTML = `<div class="card empty">${esc(err.message)}</div>`;
  }
}

async function findCertificate() {
  const q = $("#find-q").value.trim();
  if (!q) return;
  try {
    const r = await api("GET", `/api/find?q=${encodeURIComponent(q)}`, null, `Find certificate ${q}`);
    $("#find-result").innerHTML = r.results.length ? r.results.map((x) => `
      <div class="find-hit">
        <div class="row" style="justify-content:space-between"><b>${esc(x.common_name)}</b>
          <span class="chip ${String(x.status).toLowerCase() === "issued" ? "ok" : "bad"}">${esc(x.status)}</span></div>
        <dl class="find-dl">
          <dt>Pool</dt><dd>${x.pool ? `<a href="#" data-open-pool="${esc(x.pool)}">${esc(x.pool)}</a>` : `<span class="faint">not in a pool</span>`}</dd>
          <dt>System (seat)</dt><dd>${esc(x.system || "—")}</dd>
          <dt>Profile</dt><dd>${esc(x.profile || "—")}${x.profile_exists ? "" : ` <span class="chip warn">profile deleted</span>`}</dd>
          <dt>Business unit</dt><dd>${esc(x.business_unit || "—")}</dd>
          <dt>Cost center</dt><dd>${esc(x.cost_center || "—")}</dd>
          <dt>Owner</dt><dd>${esc(x.owner || "—")}</dd>
          ${Object.keys(x.tags || {}).length ? `<dt>Tags</dt><dd><div class="chips">${tagChips(x.tags)}</div></dd>` : ""}
          <dt>Valid</dt><dd>${esc((x.valid_from || "").slice(0, 10))} → ${esc((x.valid_to || "").slice(0, 10))}</dd>
          <dt>Serial</dt><dd class="mono small">${esc(x.serial_number)}</dd>
          <dt>Issuing CA</dt><dd>${esc(x.issuing_ca || "—")}</dd>
        </dl></div>`).join("") : `<div class="notice mt-s">No certificate found for "${esc(q)}". DNS names must match the common name exactly.</div>`;
    $$("[data-open-pool]", $("#find-result")).forEach((a) => a.addEventListener("click", (e) => { e.preventDefault(); openPool(a.dataset.openPool); }));
  } catch (err) { $("#find-result").innerHTML = `<div class="notice bad mt-s">${esc(err.message)}</div>`; }
}

async function openPool(name) {
  $("#pools-list").style.display = "none";
  const box = $("#pool-detail"); box.style.display = "";
  box.innerHTML = `<div class="card empty">Loading pool ${esc(name)}…</div>`;
  let p;
  try { p = await api("GET", `/api/pools/${encodeURIComponent(name)}`, null, `Open pool "${name}"`); }
  catch (err) { box.innerHTML = `<div class="card empty">${esc(err.message)} <button class="btn ghost sm" id="pd-back">Back</button></div>`; $("#pd-back").onclick = loadPools; return; }
  const restProfiles = p.profiles.filter((x) => x.method === "rest_api");
  const firstDomain = (p.namespace.find((n) => !/^[\d.]/.test(n)) || "example.com").replace(/^\*\./, "");
  box.innerHTML = `
    <div class="detail-head"><button class="btn ghost sm" id="pd-back">← Pools</button><h1>${esc(p.name)}</h1>
      <span class="chip">${esc(p.cost_center || "no cost center")}</span><span class="chip">${esc(p.owner || "no owner")}</span>${tagChips(p.tags)}</div>
    <div class="stats" style="margin:-6px 0 16px">
      <span class="chip ok">${p.counts?.issued ?? 0} issued</span><span class="chip bad">${p.counts?.revoked ?? 0} revoked</span>
      ${(p.seats || []).map((s) => `<span class="chip accent" title="${s.shared ? "Shared business unit: seats of all its profiles" : "Business unit of this pool"}">
        ${esc(s.created ?? 0)} server seats used${s.licensed ? ` of ${esc(s.licensed)} licensed` : ""} · ${esc(s.business_unit)}${s.shared ? " (shared BU)" : ""}</span>`).join("")}
    </div>
    <div class="detail-grid">
      <div>
        <div class="card"><h2>Namespace and profiles</h2>
          <div class="chips mt-s">${p.namespace.map((n) => `<span class="chip mono">${esc(n)}</span>`).join("")}</div>
          <table class="tbl mt"><tr><th>Profile</th><th>Method</th><th>Status</th><th>ID</th></tr>
            ${p.profiles.map((x) => `<tr><td>${esc(x.name)}</td><td>${esc(x.method_label)}</td><td><span class="chip ${String(x.status).toLowerCase() === "active" ? "ok" : "warn"}">${esc(x.status)}</span></td><td class="mono">${esc(x.id)}</td></tr>`).join("")}</table>
        </div>
        <div class="card"><h2>Change the pool</h2>
          <p class="lead">Story "Change": new namespace, cost center, owner or tags. Checked against the other pools, then written to every profile of the pool.</p>
          <div class="sub-title">DNS names</div><div class="ns-list" id="pc-dns"></div><button class="add-link" id="pc-add-dns">+ Add DNS name</button>
          <div class="sub-title">IP addresses</div><div class="ns-list" id="pc-ips"></div><button class="add-link" id="pc-add-ip">+ Add IP address or range</button>
          <div class="fields mt">
            <div class="field"><label>Cost center</label><select id="pc-cc"></select></div>
            <div class="field"><label>Owner</label><select id="pc-owner"></select><input type="email" id="pc-owner-email" class="mt-s" placeholder="owner@example.com" style="display:none"></div>
          </div>
          <div class="sub-title">Tags</div><div class="ns-list" id="pc-tags"></div><button class="add-link" id="pc-add-tag">+ Add tag</button>
          <div class="row end mt"><button class="btn primary" id="pc-apply">Check and apply</button></div>
          <div id="pc-result"></div>
        </div>
      </div>
      <div>
        <div class="card"><h2>Test a certificate</h2>
          <p class="lead">Issue a test certificate by REST API to see the namespace rule work. A name outside the pool is refused by TLM.</p>
          ${restProfiles.length ? `
          <div class="fields">
            <div class="field"><label>Profile</label><select id="pt-prof">${restProfiles.map((x) => `<option value="${esc(x.id)}">${esc(x.name)}</option>`).join("")}</select></div>
            <div class="field"><label>DNS name</label><input type="text" id="pt-fqdn" value="test01.${esc(firstDomain)}"></div>
          </div>
          <div class="row mt"><button class="btn ghost sm" data-try="test01.${esc(firstDomain)}">Inside: test01.${esc(firstDomain)}</button>
            <button class="btn ghost sm" data-try="test01.not-my-pool.example.org">Outside: test01.not-my-pool.example.org</button>
            <span class="sp" style="flex:1"></span><button class="btn primary" id="pt-go">Issue test certificate</button></div>
          <div id="pt-result"></div>` : `<div class="notice">This pool has no REST API profile. ACME pools are tested with an ACME client.</div>`}
        </div>
        <div class="card"><h2>Certificates <span class="chip">${p.certificates.length}</span>
            <span style="flex:1"></span>${p.certificates.length ? `<button class="btn ghost sm" id="pcc-apply" title="Sets the pool's cost center custom attribute on every active certificate that doesn't have it (also ACME certificates)">Apply cost center to all</button>` : ""}</h2>
          <div id="pcc-result"></div>
          ${p.certificates.length ? `<table class="tbl mt-s"><tr><th>Common name</th><th>Cost center</th><th>Status</th><th>Valid to</th><th></th></tr>
            ${p.certificates.map((c) => `<tr><td>${esc(c.common_name)}<div class="faint small mono">${esc(c.serial_number)}</div></td>
              <td>${c.cost_center ? `<span class="chip ok">${esc(c.cost_center)}</span>` : `<span class="faint small">—</span>`}</td>
              <td><span class="chip ${String(c.status).toLowerCase() === "issued" ? "ok" : "bad"}">${esc(c.status)}</span></td><td class="small">${esc((c.valid_to || "").slice(0, 10))}</td>
              <td>${String(c.status).toLowerCase() === "issued" ? `<button class="btn danger sm" data-revoke="${esc(c.serial_number)}">Revoke</button>` : ""}</td></tr>`).join("")}</table>`
          : `<div class="faint">No certificates issued from this pool yet.</div>`}
        </div>
        <div class="card" style="border-color:#f2c4c8"><h2 style="color:var(--bad)">Delete the pool</h2>
          <p class="lead">Revokes the pool's certificates, deletes its profiles and, if it was created for this pool and is now empty, its business unit.
            The certificate owner and any pool API key stay.</p>
          <label class="check-line"><input type="checkbox" id="pdel-revoke" checked>
            <div><b>Revoke the pool's certificates first</b><span>Reason: cessation of operation. Can't be undone.</span></div></label>
          <div class="fields mt"><div class="field"><label for="pdel-name">Type the pool name to confirm</label>
            <input type="text" id="pdel-name" placeholder="${esc(p.name)}" autocomplete="off"></div></div>
          <div class="row end mt"><button class="btn danger" id="pdel-go" disabled>Delete pool ${esc(p.name)}</button></div>
          <div id="pdel-result"></div>
        </div>
      </div>
    </div>`;
  $("#pd-back").onclick = loadPools;

  // delete
  $("#pdel-name").addEventListener("input", () => ($("#pdel-go").disabled = $("#pdel-name").value.trim() !== p.name));
  $("#pdel-go").addEventListener("click", (e) => busy(e.currentTarget, async () => {
    const revoke = $("#pdel-revoke").checked;
    try {
      const r = await api("DELETE", `/api/pools/${encodeURIComponent(p.name)}?revoke=${revoke}`, null, `Delete pool "${p.name}"`);
      const warn = r.steps.some((x) => x.status === "warn");
      $("#pdel-result").innerHTML = `<div class="notice ${r.dry_run ? "dry" : warn ? "warn" : "ok"} mt"><b>${r.dry_run ? "Dry run: nothing deleted"
        : warn ? "Pool partly deleted" : "✓ Pool deleted"}</b>${r.dry_run ? "The API console shows the calls a real run would make." : warn ? "Finish the steps marked ! in the TLM console." : ""}</div>${renderSteps(r.steps)}`;
      if (!r.dry_run) { toast(`Pool ${p.name} deleted`, warn ? "" : "ok"); loadMeta(true); }
      $("#pdel-go").disabled = true;
    } catch (err) { $("#pdel-result").innerHTML = `<div class="notice bad mt"><b>Delete failed</b>${esc(err.message)}</div>`; }
  }));

  // change form
  const ns = nsFromLabels(p.namespace);
  const ed = nsEditor($("#pc-dns"), $("#pc-ips"), $("#pc-add-dns"), $("#pc-add-ip"), () => {});
  ed.set(ns.dns, ns.ips);
  const tagEd = tagEditor($("#pc-tags"), $("#pc-add-tag"), () => {});
  tagEd.setFields((META || {}).tag_fields || []);
  tagEd.set(p.tags || {});
  const m = META || { cost_centers: [], owners: [] };
  const ccs = m.cost_centers.includes(p.cost_center) || !p.cost_center ? m.cost_centers : [p.cost_center, ...m.cost_centers];
  $("#pc-cc").innerHTML = ccs.map((c) => `<option ${c === p.cost_center ? "selected" : ""}>${esc(c)}</option>`).join("");
  const ownerMatch = m.owners.find((o) => o.email === p.owner);
  $("#pc-owner").innerHTML = m.owners.map((o) => `<option value="${esc(o.id)}" ${ownerMatch && o.id === ownerMatch.id ? "selected" : ""}>${esc(o.email)}</option>`).join("") + `<option value="__new">+ New owner…</option>`;
  $("#pc-owner").addEventListener("change", () => ($("#pc-owner-email").style.display = $("#pc-owner").value === "__new" ? "" : "none"));
  $("#pc-apply").addEventListener("click", (e) => busy(e.currentTarget, async () => {
    const v = ed.get(); const ow = $("#pc-owner").value;
    const body = { dns: v.dns, ips: v.ips, cost_center: $("#pc-cc").value, tags: tagEd.get(), owner_id: ow !== "__new" ? ow : "", owner_email: ow === "__new" ? $("#pc-owner-email").value : "" };
    try {
      const r = await api("PUT", `/api/pools/${encodeURIComponent(p.name)}`, body, `Change pool "${p.name}"`);
      $("#pc-result").innerHTML = (r.ok ? `<div class="notice ${r.dry_run ? "dry" : "ok"} mt"><b>${r.dry_run ? "Dry run complete" : "✓ Pool updated"}</b></div>` : renderCheck(r.check)) + renderSteps(r.steps);
      if (r.ok && !r.dry_run) toast("Pool updated", "ok");
    } catch (err) { $("#pc-result").innerHTML = `<div class="notice bad mt"><b>Change failed</b>${esc(err.message)}</div>`; }
  }));

  // test issuance
  $$("[data-try]", box).forEach((b) => b.addEventListener("click", () => ($("#pt-fqdn").value = b.dataset.try)));
  $("#pt-go")?.addEventListener("click", (e) => busy(e.currentTarget, async () => {
    const fqdn = $("#pt-fqdn").value;
    $("#pt-result").innerHTML = `<div class="notice mt">Issuing… If the pool is brand new, TLM may need up to a minute to open it; the portal waits.</div>`;
    try {
      const r = await api("POST", "/api/test-issue", { profile_id: $("#pt-prof").value, fqdn, cost_center: p.cost_center }, `Test certificate ${fqdn}`);
      $("#pt-result").innerHTML = (r.issued
        ? `<div class="notice ${r.dry_run ? "dry" : "ok"} mt"><b>${r.dry_run ? "Dry run: not sent" : "✓ Issued"}</b>${esc(r.fqdn)} · serial <code>${esc(r.serial_number)}</code>${r.cost_center_sent ? ` · cost center <b style="display:inline">${esc(p.cost_center)}</b> set on the certificate` : ""}${r.dry_run ? "" : `<div class="row mt-s"><button class="btn danger sm" data-revoke="${esc(r.serial_number)}">Revoke it again</button></div>`}</div>`
        : `<div class="notice bad mt"><b>✗ Refused by TLM</b>${esc(r.reason)}</div>`) +
        (r.note ? `<div class="notice warn mt">${esc(r.note)}</div>` : "");
      bindRevoke($("#pt-result"), name);
    } catch (err) { $("#pt-result").innerHTML = `<div class="notice bad mt"><b>Failed</b>${esc(err.message)}</div>`; }
  }));
  bindRevoke(box, name);
  $("#pcc-apply")?.addEventListener("click", (e) => busy(e.currentTarget, async () => {
    try {
      const r = await api("POST", `/api/pools/${encodeURIComponent(name)}/cost-center`, {}, `Apply cost center to "${name}"`);
      $("#pcc-result").innerHTML = `<div class="notice ${r.dry_run ? "dry" : "ok"} mt-s">${r.dry_run ? "Dry run: " : "✓ "}${r.updated} certificate(s) set to <b style="display:inline">${esc(r.cost_center)}</b>${r.already_set ? `, ${r.already_set} already had it` : ""}.</div>`;
      if (!r.dry_run && r.updated) setTimeout(() => openPool(name), 900);
    } catch (err) { $("#pcc-result").innerHTML = `<div class="notice bad mt-s">${esc(err.message)}</div>`; }
  }));
}

function bindRevoke(root, poolName) {
  $$("[data-revoke]", root).forEach((b) => b.addEventListener("click", (e) => {
    if (!confirm(`Revoke certificate ${b.dataset.revoke}? This can't be undone.`)) return;
    busy(e.currentTarget, async () => {
      try {
        const r = await api("POST", "/api/revoke", { serial: b.dataset.revoke }, `Revoke ${b.dataset.revoke}`);
        toast(r.dry_run ? "Dry run: revoke not sent" : "Certificate revoked", r.dry_run ? "" : "ok");
        if (!r.dry_run) openPool(poolName);
      } catch (err) { toast(err.message, "bad"); }
    });
  }));
}

/* ================================================================== settings page */
const HOSTS = [["one.digicert.com", "US · one.digicert.com"], ["one.nl.digicert.com", "EU · one.nl.digicert.com"]];
let EDIT = null; // {original, cfg, discovered}

async function loadSettings() {
  SETTINGS = await api("GET", "/api/settings");
  renderConn(); renderTiles();
  if (EDIT) renderEditor();
}

function renderTiles() {
  const s = SETTINGS;
  $("#set-tiles").innerHTML = Object.entries(s.configs).map(([n, c]) => `
    <div class="tile ${n === s.active ? "active" : ""} ${EDIT && EDIT.original === n ? "editing" : ""}" data-name="${esc(n)}">
      <div class="tname">${esc(n)}${n === s.active ? `<span class="chip ok">active</span>` : ""}</div>
      <div class="tinfo">${c.mode === "mock" ? "Simulated TLM, no tenant needed" : esc(c.host)}<br>
        ${c.api_key_set ? `API key ✓ <span class="faint">${esc(c.api_key_hint)}</span>` : `<span style="color:var(--bad)">no API key</span>`}
        · ${c.send_changes ? "sends changes" : "dry run"}</div>
      <div class="tact"><button class="btn ghost sm" data-edit="${esc(n)}">${s.builtin.includes(n) ? "View" : "Edit"}</button>
        ${s.builtin.includes(n) ? "" : `<button class="btn danger sm" data-del="${esc(n)}">Delete</button>`}</div>
    </div>`).join("") + `<div class="tile add" id="set-add">+ New connection</div>`;
  $$(".tile[data-name]").forEach((t) => t.addEventListener("click", async (e) => {
    if (e.target.closest("button")) return;
    if (t.dataset.name === s.active) return;
    SETTINGS = await api("POST", "/api/settings/select", { name: t.dataset.name });
    renderConn(); renderTiles(); toast(`Active: ${t.dataset.name}`); loadMeta();
  }));
  $$("[data-edit]").forEach((b) => b.addEventListener("click", () => openEditor(b.dataset.edit)));
  $$("[data-del]").forEach((b) => b.addEventListener("click", async () => {
    if (!confirm(`Delete connection "${b.dataset.del}"? The stored API key is removed.`)) return;
    SETTINGS = await api("POST", "/api/settings/delete", { name: b.dataset.del });
    if (EDIT && EDIT.original === b.dataset.del) { EDIT = null; $("#set-editor").style.display = "none"; }
    renderConn(); renderTiles(); loadMeta();
  }));
  $("#set-add").addEventListener("click", () => openEditor(null));
}

function openEditor(name) {
  const base = name ? { ...SETTINGS.configs[name] } : { mode: "live", host: "one.nl.digicert.com", profile_source: "clone", send_changes: false, seats_per_pool: 0 };
  EDIT = { original: name, name: name || "", cfg: base, discovered: null, loading: false, loadError: "",
    readonly: name ? SETTINGS.builtin.includes(name) : false };
  renderTiles(); renderEditor();
  $("#set-editor").scrollIntoView({ behavior: "smooth", block: "start" });
  if (name && base.api_key_set) discoverTLM();
}

// Dropdown filled from TLM. No free text: values only come from what TLM returns.
function pick(id, label, options, value, hint, ro, opts = {}) {
  const e = EDIT, list = options || [];
  const names = {};
  list.forEach((o) => { const k = String(o.name || "").toLowerCase(); names[k] = (names[k] || 0) + 1; });
  const text = (o) => {
    let t = o.name || o.id;
    if (names[String(o.name || "").toLowerCase()] > 1) t += o.bu ? ` · ${o.bu}` : ` · ${String(o.id).slice(0, 8)}…`;
    if (o.status && String(o.status).toLowerCase() !== "active") t += ` (${String(o.status).toLowerCase()})`;
    return t;
  };
  let ctl;
  if (e.loading) {
    ctl = `<select id="${id}" disabled><option>Loading from TLM…</option></select>`;
  } else if (!e.discovered) {
    ctl = `<select id="${id}" disabled><option>${value ? esc(value) : "—"}</option></select>`;
  } else if (!list.length && !value) {
    ctl = `<div class="notice small">${esc(opts.empty || "Nothing found in TLM")}</div>`;
  } else {
    const has = list.some((o) => o.id === value);
    ctl = `<select id="${id}" ${ro ? "disabled" : ""}><option value="">${esc(opts.none || "— choose —")}</option>
      ${!has && value ? `<option value="${esc(value)}" selected>${esc(value)} (not found in TLM)</option>` : ""}
      ${list.map((o) => `<option value="${esc(o.id)}" ${o.id === value ? "selected" : ""}>${esc(text(o))}</option>`).join("")}</select>`;
  }
  const count = e.discovered && list.length ? ` <span class="faint">(${list.length})</span>` : "";
  return `<div class="field"><label for="${id}">${esc(label)}${count}</label>${ctl}${hint ? `<div class="hint">${hint}</div>` : ""}</div>`;
}

function readEditor() {
  if (!EDIT) return;
  const v = (id) => ($(id) ? $(id).value : undefined);
  const c = EDIT.cfg;
  if (EDIT.readonly) {
    if (v("#s-src") !== undefined) c.profile_source = v("#s-src");
    if ($("#s-seats")) c.seats_per_pool = parseInt($("#s-seats").value || "0", 10);
    if ($("#s-send")) c.send_changes = $("#s-send").checked;
    if ($("#s-tags")) c.tag_fields = $("#s-tags").value;
    return;
  }
  EDIT.name = v("#s-name") ?? EDIT.name;
  const hostSel = v("#s-host");
  if (hostSel !== undefined) c.host = hostSel === "__custom" ? v("#s-host-custom") : hostSel;
  c.api_key_new = v("#s-key") || "";
  if (v("#s-account") !== undefined) c.account_id = v("#s-account").trim();
  // Dropdowns: read only when they are live selects (not while loading)
  for (const [k, id] of [["ica_id", "#s-ica"], ["bu_id", "#s-bu"], ["ref_rest_profile_id", "#s-ref-rest"],
    ["ref_acme_profile_id", "#s-ref-acme"], ["cost_center_attr_id", "#s-ccattr"]]) {
    const el = $(id);
    if (el && el.tagName === "SELECT" && !el.disabled) c[k] = el.value;
  }
  if (v("#s-ccs") !== undefined) c.cost_centers = v("#s-ccs");
  if (v("#s-src") !== undefined) c.profile_source = v("#s-src");
  if ($("#s-seats")) c.seats_per_pool = parseInt($("#s-seats").value || "0", 10);
  if ($("#s-send")) c.send_changes = $("#s-send").checked;
  if ($("#s-tags")) c.tag_fields = $("#s-tags").value;
}

function editorPayload() {
  readEditor();
  const c = { ...EDIT.cfg };
  c.api_key = c.api_key_new || ""; delete c.api_key_new;
  ["api_key_set", "api_key_hint", "name"].forEach((k) => delete c[k]);
  return { name: EDIT.name, original: EDIT.original, config: c };
}

async function discoverTLM() {
  if (!EDIT) return;
  readEditor();
  EDIT.loading = true; EDIT.loadError = ""; renderEditor();
  const me = EDIT;
  try {
    const r = await api("POST", "/api/settings/discover", editorPayload(), "Load values from TLM", { select: false });
    if (EDIT !== me) return;
    EDIT.discovered = r;
  } catch (err) {
    if (EDIT !== me) return;
    EDIT.loadError = err.message;
  }
  EDIT.loading = false; renderEditor();
}

function renderEditor() {
  const e = EDIT, c = e.cfg, d = e.discovered || {}, ro = e.readonly, mock = c.mode === "mock";
  const saved = !!e.original && (c.api_key_set || mock);
  const box = $("#set-editor"); box.style.display = "";
  const knownHost = HOSTS.some(([h]) => h === c.host);
  const req = `<span class="req" title="required">*</span>`;
  const accWarn = e.discovered && !d.account_ok
    ? `<div class="hint" style="color:var(--bad)">This API key doesn't belong to this account. Accounts of the key: ${esc((d.accounts || []).map((a) => `${a.name || ""} ${a.id}`.trim()).join(", "))}</div>` : "";
  const status = e.loading ? `<span class="small muted"><span class="spin"></span>Reading business units, CAs, profiles and custom attributes…</span>`
    : e.loadError ? `<span class="small" style="color:var(--bad)">✗ ${esc(e.loadError)}</span>`
    : e.discovered ? `<span class="small" style="color:var(--ok)">✓ Loaded from TLM${d.user ? ` as ${esc(d.user)}` : ""}</span>` : "";
  const ccEmpty = "No custom attributes in this account. Use the cost center list instead.";

  box.innerHTML = `
    <h2>${e.original ? (ro ? "Connection" : "Edit connection") : "New connection"}${ro ? ` <span class="chip">built in</span>` : ""}</h2>
    <p class="lead">${mock ? "The mock simulates TLM inside this container with demo data: business units, reference profiles, two pools, cost centers and owners. Use it to show the flow without a tenant." :
      "Use a service user's API key with rights to create business units, profiles and users (for example Trust Lifecycle Manager admin). Test on a lab tenant first."}</p>

    <div class="sub-title"><span class="num">1</span> Connect</div>
    <div class="fields">
      ${mock ? `<div class="field"><label for="s-name">Name</label><input type="text" id="s-name" value="${esc(e.name)}" disabled></div>` : `
      <div class="field"><label for="s-key">API key ${req}</label>
        <div class="secret"><input type="password" id="s-key" autocomplete="new-password" ${ro ? "disabled" : ""}
          placeholder="${c.api_key_set ? `stored (${esc(c.api_key_hint)}). Leave empty to keep it` : "paste the service user's API key"}">
          <button class="eye" type="button" title="Show/hide">👁</button></div></div>
      <div class="field"><label for="s-account">Account ID ${req}</label>
        <input type="text" id="s-account" class="mono" value="${esc(c.account_id || "")}" ${ro ? "disabled" : ""} autocomplete="off" placeholder="Account ID">
        ${accWarn}</div>
      <div class="field"><label for="s-host">TLM host</label>
        <select id="s-host" ${ro ? "disabled" : ""}>${HOSTS.map(([h, l]) => `<option value="${h}" ${h === c.host ? "selected" : ""}>${l}</option>`).join("")}
          <option value="__custom" ${knownHost ? "" : "selected"}>Other host…</option></select>
        <input type="text" id="s-host-custom" class="mt-s" value="${esc(knownHost ? "" : c.host)}" placeholder="tlm.example.com" style="${knownHost ? "display:none" : ""}" ${ro ? "disabled" : ""}></div>
      <div class="field"><label for="s-name">Name <span class="faint">(optional)</span></label>
        <input type="text" id="s-name" value="${esc(e.name)}" ${ro ? "disabled" : ""} placeholder="Default: the host name"></div>`}
    </div>
    ${ro ? "" : `<div class="row mt">
      <button class="btn ghost" id="s-test">Test connection</button>
      <button class="btn primary" id="s-save1">${saved ? "Save and reload from TLM" : "Save and load from TLM"}</button>
      <span class="small muted" id="s-probe"></span></div>`}

    <hr class="section-sep">
    <div class="row" style="justify-content:space-between;align-items:center">
      <div class="sub-title" style="margin:0"><span class="num">2</span> TLM objects for new pools</div>
      ${saved ? `<div class="row">${status}<button class="btn ghost sm" id="s-reload" ${e.loading ? "disabled" : ""}>Reload from TLM</button></div>` : ""}
    </div>
    ${!saved ? `<div class="notice mt-s">Save the connection first. The portal then reads the business units, CAs, reference profiles
      and custom attributes from TLM, and you pick them from lists.</div>` : `
    <div class="fields mt-s">
      ${pick("s-ref-rest", "Reference profile · REST API", d.rest_profiles, c.ref_rest_profile_id, "Profiles with enrollment method REST API (pool profiles left out). Preselected on the order page; none = TLM's default settings.", ro, { empty: "No REST API profiles in this account: REST pools use TLM's default settings", none: "— none: use TLM's default REST settings —" })}
      ${pick("s-ref-acme", "Reference profile · ACME", d.acme_profiles, c.ref_acme_profile_id, "Profiles with enrollment method ACME (pool profiles left out). Preselected on the order page; none = TLM's default settings.", ro, { empty: "No ACME profiles in this account: ACME pools use TLM's default settings", none: "— none: use TLM's default ACME settings —" })}
      ${pick("s-ica", "Issuing CA", d.cas, c.ica_id, d.cas_source === "certificates" ? "From recent certificates: this API key can't read the CA list in CA Manager." : "Active intermediate CAs from CA Manager. Signs the pool certificates.", ro, { empty: "No issuing CA found" })}
      ${pick("s-bu", "Default business unit", d.business_units, c.bu_id, "Optional. Used when the order picks no BU, and for imports.", ro, { empty: "No business units", none: "— none —" })}
      ${pick("s-ccattr", "Cost center custom attribute", d.custom_attributes, c.cost_center_attr_id, e.discovered && !(d.custom_attributes || []).length ? "" : "Optional. Its values fill the cost center dropdown.", ro, { empty: ccEmpty, none: "— none (use the list) —" })}
      <div class="field"><label for="s-ccs">Cost centers without custom attribute</label><input type="text" id="s-ccs" value="${esc(c.cost_centers || "")}" ${ro ? "disabled" : ""} placeholder="CC-1001, CC-2002"><div class="hint">Comma separated. Used when no custom attribute is set.</div></div>
    </div>

    <hr class="section-sep"><div class="sub-title">How pools are created</div>
    <div class="fields">
      <div class="field"><label for="s-src">Profile creation</label>
        <select id="s-src"><option value="clone" ${c.profile_source !== "template" ? "selected" : ""}>Copy the reference profile (clone)</option>
          <option value="template" ${c.profile_source === "template" ? "selected" : ""}>Stored JSON template</option></select>
        <div class="hint">Clone reads the reference on every order (console endpoint). Template uses only public API calls; export it again after changing the reference.</div></div>
      <div class="field"><label for="s-seats">Licensed seats per new pool BU</label><input type="number" min="0" id="s-seats" value="${esc(c.seats_per_pool || 0)}"><div class="hint">0 = don't move seats</div></div>
      <div class="field" style="align-self:end"><button class="btn ghost" id="s-export">Export templates from the reference profiles</button></div>
    </div>
    <hr class="section-sep"><div class="sub-title">Pool tags</div>
    <div class="field"><label for="s-tags">Predefined tags on the order form</label>
      <textarea id="s-tags" rows="4" class="mono" spellcheck="false" placeholder="env | Environment | prod, test, dev | required&#10;app | Application ID">${esc(c.tag_fields || "")}</textarea>
      <div class="hint">One tag per line: <code>key | Label | value1, value2 | required</code>. These keys are offered on the order form
        (with values as a dropdown); users can also add their own tags there with <b>+ Add tag</b>. Stored as <code>key:value</code> tags on the
        pool's profiles; TLM copies them onto every certificate issued. <code>pool</code>, <code>cc</code>, <code>owner</code> and <code>ns</code> are used by the portal.</div></div>
    <div class="mt"><label class="switch"><input type="checkbox" id="s-send" ${c.send_changes ? "checked" : ""}>
      <span><b>Send changing calls to TLM</b><br><span class="small muted">Off = dry run: POST and PUT calls are shown in the API console but not sent. Read calls always run.</span></span></label></div>`}
    <div class="row end mt"><button class="btn ghost" id="s-cancel">${saved ? "Close" : "Cancel"}</button>
      ${saved ? `<button class="btn primary" id="s-save">Save and activate</button>` : ""}</div>`;

  $(".eye", box)?.addEventListener("click", () => { const i = $("#s-key"); i.type = i.type === "password" ? "text" : "password"; });
  $("#s-host")?.addEventListener("change", () => ($("#s-host-custom").style.display = $("#s-host").value === "__custom" ? "" : "none"));
  $("#s-cancel")?.addEventListener("click", () => { EDIT = null; box.style.display = "none"; renderTiles(); });
  $("#s-reload")?.addEventListener("click", () => discoverTLM());

  // Step 1: save the connection (API key + account ID), then load the lists from TLM
  $("#s-save1")?.addEventListener("click", (ev) => busy(ev.currentTarget, async () => {
    readEditor();
    if (!EDIT.cfg.api_key_new && !EDIT.cfg.api_key_set) { $("#s-key").classList.add("invalid"); toast("API key is required", "bad"); return; }
    if (!EDIT.cfg.account_id) { $("#s-account").classList.add("invalid"); toast("Account ID is required", "bad"); return; }
    try {
      const res = await api("POST", "/api/settings", editorPayload());
      SETTINGS = res;
      const n = res.saved_as || EDIT.name;
      EDIT.original = n; EDIT.name = n; EDIT.cfg = { ...SETTINGS.configs[n] };
      renderConn(); renderTiles(); loadMeta();
      toast("Saved. Now pick the TLM objects from the lists", "ok");
      await discoverTLM();
    } catch (err) { toast(err.message, "bad"); }
  }));
  // Step 2: save the picked objects
  $("#s-save")?.addEventListener("click", (ev) => busy(ev.currentTarget, async () => {
    try {
      SETTINGS = await api("POST", "/api/settings", editorPayload());
      EDIT = null; box.style.display = "none"; renderConn(); renderTiles(); toast("Saved and activated", "ok"); loadMeta();
    } catch (err) { toast(err.message, "bad"); }
  }));
  $("#s-test")?.addEventListener("click", (ev) => busy(ev.currentTarget, async () => {
    try {
      const r = await api("POST", "/api/settings/test", editorPayload(), "Test connection");
      $("#s-probe").innerHTML = `<span style="color:var(--ok)">✓ Connected as ${esc(r.friendly_name || r.email || r.id)}</span>`;
    } catch (err) { $("#s-probe").innerHTML = `<span style="color:var(--bad)">✗ ${esc(err.message)}</span>`; }
  }));
  $("#s-export")?.addEventListener("click", (ev) => busy(ev.currentTarget, async () => {
    if (SETTINGS.active !== (EDIT.original || "")) { toast("Save and activate this connection first", "bad"); return; }
    try { const r = await api("POST", "/api/settings/export-templates", {}, "Export templates"); toast(`Templates stored: ${r.exported.join(", ")}`, "ok"); loadMeta(); }
    catch (err) { toast(err.message, "bad"); }
  }));
}

/* ================================================================== API reference page */
let REF_FILTER = "all";
const REF_OPEN = new Set();
const REF_STATUS = { live: ["ok", "tested live"], spec: ["", "public spec"], console: ["warn", "console endpoint"] };

function refUrl(c) {
  const q = c.query ? "?" + Object.entries(c.query).map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join("&") : "";
  return c.path + q;
}
function refCurl(c) {
  const lines = [`curl -sS -X ${c.method} "$TLM${refUrl(c)}"`, `  -H "x-api-key: $KEY"`];
  if (c.body !== undefined) {
    lines.push(`  -H "Content-Type: application/json"`);
    lines.push(`  -d '${JSON.stringify(c.body).split("'").join("'\\''")}'`);
  }
  return lines.join(" \\\n");
}

function renderReference() {
  if (typeof API_CALLS === "undefined") return;
  const q = $("#ref-search").value.trim().toLowerCase();
  $("#ref-filter").innerHTML = [["all", "All calls"], ...API_STORIES.map(([id, t]) => [id, t])].map(([id, t]) =>
    `<button class="chip ${REF_FILTER === id ? "accent" : ""}" data-f="${id}" style="cursor:pointer">${esc(t)}</button>`).join("");
  $$("#ref-filter [data-f]").forEach((b) => b.addEventListener("click", () => { REF_FILTER = b.dataset.f; renderReference(); }));
  const match = (c) => !q || JSON.stringify(c).toLowerCase().includes(q);
  $("#ref-list").innerHTML = API_STORIES.filter(([id]) => REF_FILTER === "all" || REF_FILTER === id).map(([id, title, lead]) => {
    const calls = API_CALLS.map((c, i) => [c, i]).filter(([c]) => c.story === id && match(c));
    if (!calls.length) return "";
    return `<div class="ref-story"><h2>${esc(title)}</h2><p class="lead">${esc(lead)}</p>${calls.map(([c, i]) => {
      const open = REF_OPEN.has(i);
      const [cls, label] = REF_STATUS[c.status] || ["", c.status];
      const headers = `${esc(c.method)} https://&lt;tenant&gt;${esc(refUrl(c))}\nx-api-key: &lt;API key&gt;` +
        (c.body !== undefined ? "\nContent-Type: application/json" : "");
      const resp = c.response === null || c.response === undefined
        ? `<div class="faint small">${c.method === "GET" ? "" : "Empty body (HTTP 200/204)."}</div>`
        : `<pre class="ref-pre">${hl(c.response)}</pre>`;
      return `<div class="ref-call ${open ? "open" : ""}" data-i="${i}">
        <div class="ref-head"><span class="rm ${esc(c.method)}">${esc(c.method)}</span>
          <div class="ref-title"><b>${esc(c.title)}</b><code>${esc(refUrl(c))}</code></div>
          <span class="chip ${cls}">${esc(label)}</span><span class="ref-caret">${open ? "▾" : "▸"}</span></div>
        ${open ? `<div class="ref-body">
          <p>${esc(c.why)}</p>
          ${c.notes ? `<div class="notice ${c.status === "console" ? "warn" : ""}">${esc(c.notes)}</div>` : ""}
          <div class="ref-grid">
            <div><div class="sub-title">Request</div><pre class="ref-pre">${headers}</pre>
              ${c.body !== undefined ? `<pre class="ref-pre mt-s">${hl(c.body)}</pre>` : `<div class="faint small mt-s">No body.</div>`}</div>
            <div><div class="sub-title">Example response</div>${resp}</div>
          </div>
          <div class="sub-title">curl <button class="btn ghost sm" data-copy-curl="${i}" style="margin-left:8px">Copy</button></div>
          <pre class="ref-pre">export TLM="https://&lt;your-tlm-host&gt;"; read -rs -p "API key: " KEY; echo\n${esc(refCurl(c))}</pre>
        </div>` : ""}
      </div>`;
    }).join("")}</div>`;
  }).join("") || `<div class="card empty">No call matches "${esc(q)}".</div>`;
  $$(".ref-call .ref-head").forEach((hd) => hd.addEventListener("click", () => {
    const i = +hd.parentElement.dataset.i;
    if (REF_OPEN.has(i)) REF_OPEN.delete(i); else REF_OPEN.add(i);
    renderReference();
  }));
  $$("[data-copy-curl]").forEach((b) => b.addEventListener("click", (e) => {
    e.stopPropagation();
    navigator.clipboard?.writeText(refCurl(API_CALLS[+b.dataset.copyCurl])).then(() => toast("curl copied"), () => toast("Copy failed", "bad"));
  }));
  $("#ref-expand").textContent = REF_OPEN.size ? "Collapse all" : "Expand all";
}

function initReference() {
  $("#ref-search").addEventListener("input", renderReference);
  $("#ref-expand").addEventListener("click", () => {
    if (REF_OPEN.size) REF_OPEN.clear(); else API_CALLS.forEach((_, i) => REF_OPEN.add(i));
    renderReference();
  });
  renderReference();
}

/* ================================================================== import + recover */
const imKind = () => $("#im-kind input:checked").value;
const KIND_LABEL = { smime: "S/MIME", tls: "TLS", other: "Other" };

function renderImportForm() {
  const m = META || { business_units: [] };
  const has = (id) => id && m.business_units.some((b) => b.id === id);
  const byName = (m.business_units.find((b) => /^default business unit$/i.test(b.name)) || {}).id;
  const keep = [$("#im-bu").value, store.get("im.bu", ""), m.connection?.bu_id, byName].find(has);
  $("#im-bu").innerHTML = m.business_units.length
    ? m.business_units.map((b) => `<option value="${esc(b.id)}">${esc(b.name)}</option>`).join("")
    : `<option value="">No business units (check Settings)</option>`;
  if (keep) $("#im-bu").value = keep;
  importFormChanged();
}

function importFormChanged() {
  const kind = imKind(), demo = $("#im-source").value === "demo";
  $$("#im-kind .choice").forEach((c) => c.classList.toggle("on", $("input", c).checked));
  $("#im-demo").style.display = demo ? "" : "none";
  $("#im-upload").style.display = demo ? "none" : "";
  $("#im-name-wrap").style.display = kind === "smime" ? "" : "none";
  $("#im-ident-label").textContent = kind === "smime" ? "E-mail address" : "DNS name";
  $("#im-ident").placeholder = kind === "smime" ? "anna.berger@example.com" : "legacy-web.example.com";
  $("#im-source-hint").textContent = demo
    ? "The portal plays your old PKI: its own Legacy Demo CA issues the certificate with a new key. TLM doesn't know that CA."
    : "Your own file. The portal imports the end-entity certificate only and leaves out bundled CA certificates.";
}

function readFileB64(file) {
  return new Promise((ok, fail) => {
    const r = new FileReader();
    r.onload = () => ok(String(r.result).split(",")[1] || "");
    r.onerror = () => fail(new Error("The file could not be read"));
    r.readAsDataURL(file);
  });
}

async function doImport() {
  const demo = $("#im-source").value === "demo";
  const req = { source: demo ? "demo" : "upload", kind: imKind(), business_unit_id: $("#im-bu").value, notes: $("#im-notes").value };
  if (demo) { req.identity = $("#im-ident").value; req.display_name = $("#im-name").value; }
  else {
    const f = $("#im-file").files[0];
    if (!f) { toast("Choose a file first", "bad"); return; }
    req.filename = f.name; req.file_b64 = await readFileB64(f); req.password = $("#im-pw").value;
  }
  store.set("im.bu", req.business_unit_id);
  const box = $("#im-result");
  try {
    const r = await api("POST", "/api/imports", req, `Import ${KIND_LABEL[req.kind]} ${req.identity || req.filename || ""}`.trim());
    const s = r.certificate || {};
    box.innerHTML = `<div class="notice ${r.ok ? (r.dry_run ? "dry" : "ok") : "bad"} mt"><b>${r.ok ? (r.dry_run ? "Dry run: nothing imported" : "✓ Imported") : "✗ Import failed"}</b>
        ${esc(KIND_LABEL[s.kind] || "")} · ${esc(s.email || s.common_name || "")} · issued by ${esc(s.issuer || "")}</div>
      ${renderSteps(r.steps || [])}
      ${s.serial_number ? `<dl class="find-dl mt-s"><dt>Serial</dt><dd class="mono small">${esc(s.serial_number)}</dd>
        <dt>Seat</dt><dd class="mono small">${esc(r.seat_id || "")}</dd>
        <dt>Valid</dt><dd>${esc(s.valid_from)} → ${esc(s.valid_to)}</dd></dl>` : ""}
      ${r.ok && r.escrow ? `<div class="row mt-s"><button class="btn ghost sm" data-recover="${esc(s.serial_number)}">Recover this key →</button></div>` : ""}`;
    bindRecoverButtons(box);
    if (r.ok && !r.dry_run) { if (demo) $("#im-ident").value = ""; loadImports(true); }
  } catch (err) { box.innerHTML = `<div class="notice bad mt">${esc(err.message)}</div>`; }
}

function bindRecoverButtons(root) {
  $$("[data-recover]", root).forEach((b) => b.addEventListener("click", () => {
    $("#rc-serial").value = b.dataset.recover;
    $("#rc-serial").scrollIntoView({ behavior: "smooth", block: "center" });
    $("#rc-go").click();
  }));
}

let RECOVERED = null;   // last recovered PKCS#12, kept in memory only
async function doRecover() {
  const serial = $("#rc-serial").value.trim();
  if (!serial) return;
  const box = $("#rc-result");
  RECOVERED = null;
  try {
    const r = await api("POST", "/api/recover", { serial }, `Recover key ${serial.slice(0, 12)}…`);
    if (r.dry_run) { box.innerHTML = `<div class="notice dry mt">Dry run is on: the recovery call is shown in the API console but not sent.</div>`; return; }
    RECOVERED = r;
    const s = r.certificate || {};
    box.innerHTML = `<div class="notice ok mt"><b>✓ Key recovered</b>${esc(KIND_LABEL[s.kind] || "")} · ${esc(s.email || s.common_name || "")}</div>
      <ul class="steps">${r.checks.map(([t, ok]) => `<li><span class="st ${ok ? "ok" : "fail"}">${ok ? "✓" : "✗"}</span><div><b>${esc(t)}</b></div></li>`).join("")}
        ${r.known_import ? "" : `<li><span class="st warn">!</span><div><b>Not imported by this portal</b><small>No original key fingerprint to compare with</small></div></li>`}</ul>
      <div class="secret-box"><h3>🔑 PKCS#12 with the private key</h3>
        <div class="rc-line"><span class="muted">File</span><span class="v">${esc(r.filename)}</span></div>
        <div class="rc-line"><span class="muted">Password</span><span class="v" id="rc-pw">••••••••••••</span></div>
        <div class="row mt-s" style="gap:6px"><button class="btn primary sm" id="rc-dl">Download .p12</button>
          <button class="btn ghost sm" id="rc-show">Show password</button><button class="btn ghost sm" id="rc-copy">Copy password</button></div>
        <div class="small muted mt-s">One-time password from TLM. Treat the file like the key itself: don't send file and password through the same channel.</div></div>`;
    $("#rc-dl").addEventListener("click", () => {
      const bin = Uint8Array.from(atob(RECOVERED.p12_b64), (ch) => ch.charCodeAt(0));
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([bin], { type: "application/x-pkcs12" }));
      a.download = RECOVERED.filename; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 2000);
    });
    $("#rc-show").addEventListener("click", (e) => {
      const shown = e.currentTarget.textContent === "Hide password";
      $("#rc-pw").textContent = shown ? "••••••••••••" : RECOVERED.password;
      e.currentTarget.textContent = shown ? "Show password" : "Hide password";
    });
    $("#rc-copy").addEventListener("click", () => navigator.clipboard?.writeText(RECOVERED.password).then(() => toast("Password copied"), () => toast("Copy failed", "bad")));
  } catch (err) { box.innerHTML = `<div class="notice bad mt">${esc(err.message)}</div>`; }
}

async function loadImports(background = false) {
  const bu = $("#im-bu").value;
  if (!bu) { $("#im-list").innerHTML = `<div class="empty small muted">Choose a business unit.</div>`; return; }
  try {
    const r = await api("GET", `/api/imports?bu=${encodeURIComponent(bu)}`, null, "List imported certificates", { select: !background });
    $("#im-stats").textContent = `${r.items.length} of ${r.total} · ${r.items.filter((x) => x.escrow).length} with key`;
    $("#im-list").innerHTML = r.items.length ? `<div class="tbl-wrap"><table class="tbl im-tbl"><tr><th>Certificate</th><th>Type</th><th>Issuer</th><th>Seat</th><th>Valid to</th><th>Key</th><th></th></tr>
      ${r.items.map((x) => `<tr><td><b>${esc(x.common_name)}</b>${x.by_portal ? ` <span class="chip accent" title="Imported by this portal">portal</span>` : ""}
          <div class="faint small mono">${esc(x.serial_number)}</div></td>
        <td><span class="chip">${esc(KIND_LABEL[x.kind])}</span></td><td class="small">${esc(x.issuer || "")}</td>
        <td class="mono small">${esc(x.seat_id || "")}</td><td class="small">${esc(x.valid_to)}</td>
        <td>${x.escrow ? `<span class="chip ok">escrowed</span>` : `<span class="chip">none</span>`}</td>
        <td>${x.escrow ? `<button class="btn ghost sm" data-recover="${esc(x.serial_number)}">Recover</button>` : ""}</td></tr>`).join("")}</table></div>`
      : `<div class="empty small muted">No imported certificates in this business unit yet.</div>`;
    bindRecoverButtons($("#im-list"));
  } catch (err) { $("#im-list").innerHTML = `<div class="notice bad">${esc(err.message)}</div>`; }
}

function initImport() {
  $$("#im-kind input").forEach((i) => i.addEventListener("change", importFormChanged));
  $("#im-source").addEventListener("change", importFormChanged);
  $("#im-bu").addEventListener("change", () => { store.set("im.bu", $("#im-bu").value); loadImports(); });
  $("#im-go").addEventListener("click", (e) => busy(e.currentTarget, doImport));
  $("#rc-go").addEventListener("click", (e) => busy(e.currentTarget, doRecover));
  $("#rc-serial").addEventListener("keydown", (e) => { if (e.key === "Enter") $("#rc-go").click(); });
  $("#im-refresh").addEventListener("click", (e) => busy(e.currentTarget, () => loadImports()));
  $("#page-import .eye").addEventListener("click", () => { const i = $("#im-pw"); i.type = i.type === "password" ? "text" : "password"; });
  importFormChanged();
}

/* ================================================================== boot */
async function loadMeta(background = false) {
  try { META = await api("GET", "/api/meta", null, "Load order form data", { select: !background }); }
  catch (err) { META = null; toast(err.message, "bad"); }
  renderOrderForm();
  renderImportForm();
}

document.addEventListener("DOMContentLoaded", async () => {
  initConsole();
  initOrder();
  initReference();
  initImport();
  $$(".nav button").forEach((b) => b.addEventListener("click", () => showPage(b.dataset.page)));
  $("#pools-refresh").addEventListener("click", loadPools);
  $("#find-go").addEventListener("click", (e) => busy(e.currentTarget, findCertificate));
  $("#find-q").addEventListener("keydown", (e) => { if (e.key === "Enter") $("#find-go").click(); });
  $("#pools-reset").addEventListener("click", async () => { await api("POST", "/api/mock/reset"); toast("Demo data restored"); loadPools(); loadMeta(); });
  try { SETTINGS = await api("GET", "/api/settings"); } catch (err) { toast(err.message, "bad"); }
  renderConn();
  await loadMeta();
  showPage(store.get("page", "order"));
});
