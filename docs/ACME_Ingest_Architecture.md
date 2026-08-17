# ACME search ingest — Open Crawler vs Contentful → Elasticsearch

**Audience:** Contentful and search engineering  
**Request:** Architecture for Open Crawler **and** pulling directly from the CMS into Elasticsearch.

Page assembly: URL is the **Page Shell slug**; GraphQL `GetPageBySlug` loads the page collection; `pageContent.__typename` selects the page container. See [Contentful_FE_PageFlow.png](Contentful_FE_PageFlow.png) and [ACME_PageShell.png](ACME_PageShell.png).

Production mechanics: [production-path.md](production-path.md).  
Search queries: [search-from-app-search.md](search-from-app-search.md).

---

## Why ingest must follow the CMS, not HTML

ACME.com is a Next.js application. `src/app/[[...slug]]/page.tsx` resolves the public URL against Contentful, not against a static file tree. GraphQL `GetPageBySlug` returns a **Page Shell**; `getPageContainerPropsFromPageData()` reads `pageContent.__typename` and routes to a container (Product Details, Generic Landing, Article, and additional templates).

The HTML a crawler would fetch is a **render of that graph**, not the source of truth. Editorial publish/unpublish happens on Page Shell **and** on linked types (SEO, article body, product modules). Search must stay aligned with that graph.

**Search document:** one Elasticsearch document per public URL. Document `_id` = Page Shell **slug**. Fields are denormalized from Page Shell + `pageContent` + SEO + breadcrumb so keyword search (App Search parity) and later semantic search see the same page the site assembled.

---

## Approach A — Open Crawler (not recommended for the site)

```mermaid
flowchart LR
  Browser[Browser URL slug]
  Next[Next.js catchAll page.tsx]
  Gql[Contentful GraphQL GetPageBySlug]
  Html[Rendered HTML]
  Crawl[Elastic Open Crawler]
  Es[(Elasticsearch)]
  Browser --> Next --> Gql --> Html
  Crawl -->|fetches public URLs| Html
  Crawl --> Es
```

Open Crawler discovers public URLs, fetches HTML, extracts text, and indexes documents.

It does not fit ACME.com **pages**:

- A page is a **composite** (Page Shell, `pageContent`, SEO, breadcrumb, cards). The crawler indexes a render, not the CMS graph, so a republish of a linked Article or Product does not map to a stable `_id`.
- Catch-all routing and server/client assembly make coverage, canonical URLs, and delete detection lag editorial unpublish.
- This is the same reason an App Search crawler fails on a dynamically assembled site.

**Exception:** policy *forms* / PDFs that are **not** in Contentful can still use file ingest or a crawler scoped to that file host. Do not crawl ACME.com to get them.

---

## Approach B — Contentful → Elasticsearch (recommended)

Contentful owns **events**. A small assemble service owns the **search document** (same GraphQL the frontend uses). Elasticsearch owns the index, optional embeddings, and query.

```mermaid
flowchart TB
  subgraph contentful [Contentful]
    Shell[Page Shell slug]
    Child[pageContent SEO breadcrumb]
    Pub[Entry.publish / unpublish]
    Wh[Webhook: id type topic]
    Bulk[CDA GraphQL skip/limit backfill]
    Shell --> Pub
    Child --> Pub
    Pub --> Wh
  end
  subgraph service [Assemble service — same code as this pack]
    Fn[Resolve GetPageBySlug]
    Flat[Flatten locales and Rich Text]
    Wh --> Fn
    Bulk --> Fn
    Fn --> Flat
  end
  subgraph elastic [Elasticsearch]
    Idx[PUT DELETE _doc slug]
    Kw[Keyword fields — App Search parity]
    Sem[semantic_text via EIS — additive]
    Search[multi_match then hybrid RRF]
    Flat --> Idx --> Kw
    Idx --> Sem
    Kw --> Search
    Sem --> Search
  end
```

### Live updates

1. Editors publish or unpublish a Page Shell **or** a linked child.
2. Contentful webhook fires with the entry id, type, and topic — not a finished search document. Marketplace JSON-pointer templates cannot denormalize nested types; they are a transport proof of PUT/DELETE only.
3. The assemble service loads the same graph as `GetPageBySlug`, flattens Rich Text, and writes `PUT /search-contentful/_doc/{slug}` or `DELETE /search-contentful/_doc/{slug}`.
4. Child publishes **re-index every Page Shell** that references that child (`parents_of_child` in `src/contentful_es.py`).

Keep this request inside Contentful’s **30 second** webhook timeout. Index keyword fields on the publish path. Generate `semantic_text` embeddings via EIS asynchronously so inference latency cannot fail the editorial save.

### Initial load

Webhooks do not backfill history. Paginate published Page Shells with CDA GraphQL `skip`/`limit` and `_bulk` index — [scripts/backfill.py](../scripts/backfill.py). Contentful GraphQL is not Relay-style; that is why the Elastic GraphQL connector cannot page this catalog.

### Where the assemble code runs

| Host | When to use |
|---|---|
| Python service (Cloud Run, Lambda, existing API) | **Default.** Same module as the workbook. Testable. |
| Contentful Functions (Premium) | Optional if you already have Functions and want no extra runtime. Same assemble + PUT. |

Elastic owns mappings and search either way.

### What not to run in production

- Elastic GraphQL connector (Technical Preview, `no_pagination` only, every sync rewrites all documents)
- Open Crawler against the Next.js site
- Cluster-local ELSER (`.elser-2-elasticsearch`) when EIS is available
- Indexing the raw CMA webhook body as the search document

---

## Index shape (minimum)

| Elasticsearch | Source |
|---|---|
| `_id` / `slug` / `url` | Page Shell slug |
| `navigationName` | Page Shell |
| `pageType` | `pageContent.__typename` (frontend PageType switch) |
| `title`, `summary`, `body` | Concrete page type (Article, Product Details, Landing, …) |
| `seo.title`, `seo.description` | SEO Metadata |
| `sys.id`, `sys.publishedAt` | Page Shell sys |

Field IDs on each `pageContent` type follow your Contentful model. Map them in `src/contentful_es.py` after the content-type export — do not guess.

Console: [ACME_Contentful_DevTools.console.txt](../ACME_Contentful_DevTools.console.txt).
