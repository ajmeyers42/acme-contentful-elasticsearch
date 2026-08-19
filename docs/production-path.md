# Production ingest path

**Architecture in one line:** Contentful owns publish events. A small assemble service (the same code as this pack) owns the search document. Elasticsearch owns mappings, embeddings, and query.

Contentful Functions are an **optional host** of that service if you already pay for Premium. They are not required.

---

## Write contract

| Elasticsearch | Source |
|---|---|
| `_id` | Page Shell **slug** (public URL). PDFs use `file-{wrapperId}` |
| `pageType` | `pageContent.__typename`, or `FileWrapper` for extracted PDFs |
| `title`, `summary`, `body` | Concrete page type, or PDF text for files |
| `fileUrl`, `parentSlug` | CDN URL and listing page, PDF docs only |
| `seo.*` | SEO Metadata |
| `breadcrumbParent` | Parent shell slug + nav name |
| `sys.id`, `sys.publishedAt` | Page Shell |

Webhook CMA bodies are **link stubs**. JSON pointers cannot assemble this document. Always resolve `GetPageBySlug` (or the equivalent CDA include) in code: [src/contentful_es.py](../src/contentful_es.py).

---

## Components

```
Editor publish/unpublish
        │
        ▼
Contentful webhook  ──entry id, content type, topic──►  assemble service
        │                                               (Python: contentful_es.py)
        │                                                      │
        │                                                      ├ GraphQL GetPageBySlug
        │                                                      ├ flatten rich text
        │                                                      └ PUT/DELETE _doc/{slug}
        │
   CDA/Sync backfill  ──────────────────────────────────────────┘
                                                               ▼
                                                        search-contentful
                                                        keyword fields (fast)
                                                        semantic_text (EIS, async)
```

### 1. Live updates (webhook)

Subscribe to `Entry.publish` / `Entry.unpublish` on:

- **Page Shell** — assemble that slug; `DELETE` on unpublish
- **Child types** used as `pageContent`, SEO, breadcrumb — look up parent shells (`parents_of_child`) and re-`PUT` each slug

Send the service a small JSON body (`sys.id`, `sys.contentType`, topic). Do not try to build the search document in the webhook transformation UI.

**Timeout:** Contentful webhooks wait **30 seconds**. Keep the handler to GraphQL + keyword index. Do not wait on embedding inference in that request.

**Network:** Index-only Elasticsearch API key (`create`, `index`, `delete` on `search-contentful`). Store it as a secret. If Elastic Cloud has IP filters, allowlist [Contentful static webhook IPs](https://www.contentful.com/help/faq/webhooks/) (Premium) **or** put the assemble service on a known egress and allowlist that instead.

Pointer-webhook (proves PUT/DELETE only): [ACME_Contentful_Webhook_Setup.md](../ACME_Contentful_Webhook_Setup.md).

### 2. Initial load and catch-up

Webhooks do not backfill history and can miss events.

```bash
python3 scripts/backfill.py
```

That script paginates Contentful GraphQL with `skip`/`limit` (Contentful is **not** Relay — the stock GraphQL connector cannot page this catalog) and writes with the **Bulk API**.

Optionally run Contentful Sync API on a schedule to catch missed deletes.

### 3. Optional: Contentful Functions

If you already have Functions and want zero extra runtime, the Function handler should call the **same assemble + PUT** logic. Constraints: Functions do not provide Node `http`; use `fetch`. Kill is not retried. Payload &lt; 32MB. Still keep embeddings off the 30s path.

Do not treat Functions as the only production design.

---

## Scaling

| Concern | Practice |
|---|---|
| Catalog size | GraphQL `limit` ≤ 1000; loop `skip` until `skip >= total` |
| Index throughput | `_bulk` (see `ContentfulES.bulk_index`), not `PUT` + `refresh=wait_for` |
| Child fan-out | One child may be linked from many shells — reindex those slugs only, not the whole catalog |
| Idempotency | `_id` = slug; re-PUT is safe |
| Rate limits | Contentful GraphQL query cost + CMA; backoff on 429 |
| Embeddings | EIS (`service: elastic`, not cluster ELSER). Keyword docs searchable even if inference lags |
| Rich Text | Flatten in assemble (`flatten_rich_text`); do not store the CMA node tree as `body` |
| Locales | Sample data is `en-US` only; production should key `_id` as `{locale}/{slug}` or separate indices if you search per locale |
| Orphans | Periodic reconcile: Contentful slug set vs ES `_id` set; delete extras |

What **not** to run in production:

- Elastic GraphQL connector (Technical Preview, `no_pagination`, full rewrite every sync)
- Open Crawler against ACME.com
- `refresh=wait_for` on every editorial publish
- Cluster-local `.elser-2-elasticsearch` if EIS is available

---

## Mapping (minimum)

Keyword-capable fields first so App Search parity works with no ML. Add `semantic_text` with `copy_to` for the hybrid step. Exact console: [ACME_Contentful_DevTools.console.txt](../ACME_Contentful_DevTools.console.txt).

Page Shell type id is `page`. `pageContent` links `articlePage`, `productDetailPage`, or `genericLandingPage`. See `docs/contentful-exports/live-content-types.json`.

---

## Security

- Elasticsearch API key scoped to the search index only (no `manage_connector`, no cluster manage)
- Contentful CDA token for GraphQL; CMA only for snapshots/import, rotated if shared
- Rotate any token used in a test space before production
