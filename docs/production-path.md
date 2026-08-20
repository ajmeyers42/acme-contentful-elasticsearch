# Production ingest path

**Architecture in one line:** Contentful owns publish events. A small assemble service (the same code as this pack) owns the search document and is the **only component you host** (Kubernetes). Elasticsearch on **Elastic Cloud Hosted (ECH)** owns mappings, embeddings, and query. Not ECK.

ARB options analysis (CMS vs Open Crawler, support, 1× daily): [ACME_Ingest_Architecture.md](ACME_Ingest_Architecture.md).

Contentful Functions are an **optional host** of that service if you already pay for Premium. They are not required.

---

## Write contract

| Elasticsearch | Source |
|---|---|
| `_id` | Page Shell **slug**, or `fileWrapper` id for PDFs |
| `pageType` | `pageContent.__typename`, or `PdfDocument` for extracted files |
| `title`, `summary`, `body` | Concrete page type, plus extracted PDF text when files are linked |
| `assetUrl`, `parentSlug`, `source` | CDN URL, listing page, and `pdf` on file documents |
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
- **Child types** used as `pageContent`, SEO, breadcrumb, `fileWrapper` / `assetList` — look up parent shells (`parents_of_child`) and re-`PUT` each slug. Nested file publishes may still need a backfill if GraphQL `where` cannot see through `pageComponents`.

Send the service a small JSON body (`sys.id`, `sys.contentType`, topic). Do not try to build the search document in the webhook transformation UI.

**Timeout:** Contentful webhooks wait **30 seconds**. Keep the handler to GraphQL + keyword index. Do not wait on embedding inference in that request.

**Network:** Index-only Elasticsearch API key (`create`, `index`, `delete` on `search-contentful`), created in ECH. Store it as a k8s secret. If the ECH deployment has traffic filters, allowlist [Contentful static webhook IPs](https://www.contentful.com/help/faq/webhooks/) (Premium) **or** put the assemble service on known Kubernetes egress and allowlist that instead.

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

## Hosting (Kubernetes for assemble only)

Elasticsearch, Kibana, and EIS run on **Elastic Cloud Hosted**. Do not deploy them on Kubernetes (this is not ECK).

The only runtime you host is the Contentful → Elasticsearch **assemble worker**: HTTPS to Contentful GraphQL/CDN and HTTPS to the ECH endpoint. Kubernetes is the primary option.

| Workload | k8s shape | What it runs |
|---|---|---|
| Live publish | Deployment + Service/Ingress | Small HTTP handler: webhook JSON → `assemble_search_docs` / `index_page` / `delete_page` |
| Initial load + reconcile | CronJob (or Job) | `python3 scripts/backfill.py` |
| Model snapshot (optional) | Job after a CMS promote | `python3 scripts/snapshot_model.py` |

This repo does not ship a Dockerfile or chart yet. Production needs: a container with `requirements.txt`, env/secrets (`CONTENTFUL_SPACE_ID`, `CONTENTFUL_CDA_TOKEN`, `ES_URL`, `ES_API_KEY`), **egress** to `graphql.contentful.com`, `cdn.contentful.com` / `assets.ctfassets.net` (PDF bytes), and the **ECH** Elasticsearch endpoint. Inbound is only the webhook URL (allowlist Contentful webhook IPs if you filter). Keep the 30s webhook path to GraphQL + keyword index; do not wait on EIS embeddings in that request.

Do **not** run assemble as an Elasticsearch ingest plugin. ECH holds the index; Kubernetes holds the CMS client only.

---

## Content-type change and custom elements

Decide this before writing production assemble. Elasticsearch should stay a **stable search document** (`slug`, `title`, `summary`, `body`, `pageType`, SEO, PDF siblings). Most editorial edits need **no** cluster change. The maintenance surface is how you **read** Contentful.

Today’s sample uses **hand-written GraphQL fragments** in `src/contentful_es.py`. Contentful GraphQL only returns union members you name (`pageContent`, `pageComponents`). That is the same coupling as the Next.js `GetPageBySlug` query.

| Model change | Assemble (Python outside Elastic) | ES mapping |
|---|---|---|
| Copy in a field you already query | No | No |
| New **page type** on `page.pageContent` | Yes, unless reads are generated or REST `include` | No if it still flattens into `title` / `body` |
| New **block** on `pageComponents` | Same | No |
| Rename a selected field | Yes — GraphQL errors until the query matches | No |
| New **facet** you want to filter on | Yes | Yes — only then add a first-class field |
| PDF still `fileWrapper` → Asset | No | No |

**Recommendations for their custom code** (pick one; do not do all three):

1. **Freeze the ES contract.** New CMS structure dumps into `body` (`copy_to` → `content_semantic`). Do not add ingest pipelines that name Contentful field IDs — that is a second schema.
2. **Do not hand-maintain fragments in production.** After a model promote, generate the GraphQL query from a CMA dump (`scripts/snapshot_model.py` already diffs types). Include Rich Text / Symbol / Text on `page`, `pageContent`, and `pageComponents`, plus `fileWrapper.file`. Skip theme/layout fields.
3. **Lower brittleness: CDA REST `include` + walk JSON.** REST returns whatever fields exist without union fragments. New accordion/card types appear in `body` without a query edit. GraphQL can still identify the shell (`slug`, `__typename`); REST can flatten nested text and files.
4. **Fail loud.** If a snapshot adds a `pageContent` type or `pageComponents` link the query does not mention, fail CI or skip with a log. Silent omission is worse than a deploy.
5. **Keep extraction next to the Contentful client** (`pypdf` in assemble). Do not make Elasticsearch ingest-attachment the CMS adapter.

Webhook payloads stay **id + type + topic**. Custom elements should re-fetch the graph, not parse the CMA body. Contentful Functions, if used, host this same logic — they do not remove model coupling.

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

---

## Feature gaps vs App Search crawler

Board comparison lives in [ACME_Ingest_Architecture.md](ACME_Ingest_Architecture.md). This section is only what this pack has **not** shipped yet. Do not treat these as reasons to crawl ACME.com.

| Gap | Production action |
|---|---|
| Dockerfile / Helm / CronJob manifests | Containerize `requirements.txt` + `src/contentful_es.py` onto **customer Kubernetes**; CronJob for `backfill.py`; optional Deployment for the webhook handler. Elasticsearch stays on **ECH**. |
| HTTP webhook handler | Thin HTTPS service: Contentful JSON (`sys.id`, type, topic) → `assemble_search_docs` / `index_page` / `delete_page`. Allowlist Contentful webhook IPs if you filter ingress. Keep EIS embeddings off the 30s path. |
| Daily orphan reconcile | After backfill, diff Contentful published slug set vs ES `_id` set and `DELETE` extras (covers missed unpublish). |
| SEO `noindex` / `canonicalUrl` | Live SEO type has both. If `noindex` is true, skip PUT or `DELETE` that slug (crawler equivalent of robots/noindex). Do this in assemble, not an ingest pipeline. |
| Slug rename | `_id` is the slug. On publish, find any existing doc with the same `sys.id` and `DELETE` the previous slug so search does not keep the old URL. Daily reconcile is the backstop. |
| Word / Excel in `fileWrapper` | Sample extract is `pypdf` (PDF). For other office types add a Tika sidecar or expand extractors in assemble — do not crawl ACME.com for files already in Contentful. |
| Multi-locale | Sample is `en-US`. Key `_id` as `{locale}/{slug}` or use separate indices if search is per locale. |
| Search Application + query rules | App Search curations/API equivalent. Not ingest; wire after keyword parity. See [search-from-app-search.md](search-from-app-search.md). |
| Generated GraphQL or CDA REST flatten | Hand-written fragments match the sample model. Before production, pick generated queries from `snapshot_model.py` **or** REST `include` walk — [content-type change](#content-type-change-and-custom-elements). |
| Observability | Emit assemble/backfill logs (and optional EDOT) to the **ECH** deployment; alert on CronJob failures, Contentful 429s, and webhook non-2xx. |
| Contentful Functions | Optional host of this same code if you already pay for Premium. Not required; Kubernetes is the primary host for assemble. |

Already demonstrated (do not re-open as crawler requirements): Page Shell assemble, `_id` = slug, PDF sibling docs, GraphQL `skip`/`limit` + `_bulk`, keyword / semantic / hybrid queries, webhook PUT/DELETE transport.
