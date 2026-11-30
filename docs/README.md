# Docs

| File | What |
|---|---|
| `api-reference.md` | TLM REST API reference for certificate pools: every call of the portal per user story, with explanation, example request/response and curl. Generated, don't edit by hand |
| `build-api-reference.mjs` | Builds the Markdown from `app/static/api_reference.js`, the same data as the **API reference** tab |

Regenerate after changing `app/static/api_reference.js`:

```bash
node docs/build-api-reference.mjs
```
