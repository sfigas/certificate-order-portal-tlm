// Builds docs/api-reference.md from app/static/api_reference.js (the data behind the
// "API reference" tab), so the document and the tab always show the same calls.
//
//   node docs/build-api-reference.mjs            # writes docs/api-reference.md
import fs from "node:fs";
import vm from "node:vm";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const src = fs.readFileSync(path.join(here, "..", "app", "static", "api_reference.js"), "utf8");
const ctx = {};
vm.runInNewContext(src + ";this.API_CALLS = API_CALLS; this.API_STORIES = API_STORIES;", ctx);
const { API_CALLS, API_STORIES } = ctx;

const STATUS = { live: "Tested live", spec: "Public spec, not yet run live", console: "Console endpoint (not public API)" };
const j = (o) => JSON.stringify(o, null, 2);

function curl(c) {
  const out = [];
  if (c.query) {
    const g = `curl -sS -G "$TLM${c.path}" \\`;
    if (g.length > 90) out.push("curl -sS -G \\", `  "$TLM${c.path}" \\`, `  -H "x-api-key: $KEY" \\`);
    else out.push(g, `  -H "x-api-key: $KEY" \\`);
    const q = Object.entries(c.query);
    q.forEach(([k, v], i) => out.push(`  --data-urlencode "${k}=${v}"${i < q.length - 1 ? " \\" : ""}`));
    return out.join("\n");
  }
  const head = c.method === "GET" ? `curl -sS "$TLM${c.path}"` : `curl -sS -X ${c.method} "$TLM${c.path}"`;
  if (head.length > 88) out.push(`curl -sS${c.method === "GET" ? "" : ` -X ${c.method}`} \\`, `  "$TLM${c.path}" \\`);
  else out.push(`${head} \\`);
  if (c.body === undefined) {
    out.push(`  -H "x-api-key: $KEY"`);
  } else {
    out.push(`  -H "x-api-key: $KEY" -H "Content-Type: application/json" \\`, `  -d @- <<'EOF'`, j(c.body), "EOF");
  }
  return out.join("\n");
}

const md = [];
md.push("# TLM REST API reference: certificate pools", "");
md.push("This reference lists every Trust Lifecycle Manager (TLM) REST call a certificate pool " +
  "order form needs, in the order of the user stories: check, create, change, use and delete a pool. " +
  "Each call has a short explanation, an example request and response, and a curl command.", "");
md.push("The calls are the ones the Certificate Pool Portal demo makes; where the text says \"the portal\", " +
  "read \"your order form\". The examples use placeholder IDs and example.com names: replace them with " +
  "the values of your tenant.", "");
md.push("## Before you start", "");
md.push("Set the host and read the API key hidden once per terminal. Every curl below uses these two variables.", "");
md.push("```bash", 'export TLM="https://<your-tlm-host>"      # your TLM host', 'read -rs -p "API key: " KEY; echo', "```", "");
md.push("Status of each call:", "");
md.push("| Status | Meaning |", "|---|---|");
md.push("| Tested live | Run on a real TLM tenant (lab, November 2026) |");
md.push("| Public spec | In the public API reference, not yet run live |");
md.push("| Console endpoint | Used by the TLM console itself. Not part of the public API; can change between releases |", "");
md.push("A pool is not a TLM object. Its data lives on the TLM profiles: tags `pool:<name>`, `cc:<cost center>`, " +
  "`owner:<e-mail>`, and the namespace in the profile's allowed list. TLM copies the tags onto every certificate.", "");

md.push("## Overview", "");
md.push("| # | Call | Method and path | Status |", "|---|---|---|---|");
let n = 0;
const numbers = new Map();
API_STORIES.forEach(([id], si) => {
  let k = 0;
  API_CALLS.forEach((c, i) => {
    if (c.story !== id) return;
    k++; n++;
    const num = `${si + 1}.${k}`;
    numbers.set(i, num);
    const p = c.path.replace(/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/gi, "{id}")
      .replace(/[0-9A-F]{32,40}/g, "{serial}");
    md.push(`| ${num} | ${c.title} | \`${c.method} ${p}\` | ${STATUS[c.status].split(",")[0].split(" (")[0]} |`);
  });
});
md.push("");

API_STORIES.forEach(([id, title, lead], si) => {
  md.push(`## ${si + 1}. ${title}`, "", lead, "");
  API_CALLS.forEach((c, i) => {
    if (c.story !== id) return;
    md.push(`### ${numbers.get(i)} ${c.title}`, "");
    md.push(`\`${c.method} ${c.path}\` · **${STATUS[c.status]}**`, "");
    md.push(c.why, "");
    if (c.notes) md.push(`> ${c.notes}`, "");
    if (c.body !== undefined) md.push("**Request body**", "", "```json", j(c.body), "```", "");
    if (c.response !== undefined && c.response !== null) md.push("**Example response**", "", "```json", j(c.response), "```", "");
    else if (c.method !== "GET") md.push("**Response:** empty body (HTTP 200 or 204).", "");
    md.push("**curl**", "", "```bash", curl(c), "```", "");
  });
});

const out = path.join(here, "api-reference.md");
fs.writeFileSync(out, md.join("\n"));
const long = md.join("\n").split("\n").filter((l) => l.length > 90 && !l.startsWith("|") && !l.startsWith(">") && !/^[A-Z`*]/.test(l));
console.log(`wrote ${out}: ${n} calls; code lines over 90 chars: ${long.length}`);
long.slice(0, 10).forEach((l) => console.log("  " + l.length + ": " + l.slice(0, 120)));
