# ACME search ingest — options analysis for architectural review

**Audience:** Architectural review board, Contentful and search engineering  
**Baseline:** Enterprise Search / App Search web crawler (8.x; removed in Elastic 9.x)  
**Elasticsearch:** Elastic Cloud Hosted (ECH). Not ECK; the cluster is not on customer Kubernetes.  
**What the customer hosts:** only the small worker between Contentful and Elasticsearch. Kubernetes is the primary runtime for that worker.  
**Operating assumption:** one scheduled load per day.  
**Production mechanics:** [production-path.md](production-path.md)  
**Search queries:** [search-from-app-search.md](search-from-app-search.md)

Page assembly: URL is the **Page Shell slug**; GraphQL `GetPageBySlug` loads the page collection; `pageContent.__typename` selects the page container. See [Contentful_FE_PageFlow.png](Contentful_FE_PageFlow.png) and [ACME_PageShell.png](ACME_PageShell.png).

---

## Recommendation (Elastic)

**Ingest from Contentful (CMS assemble → Elasticsearch APIs), not crawl ACME.com.**

There is **no first-party Elastic Contentful connector**. Elastic’s documented ingest methods for search are native APIs / language clients, [content connectors](https://www.elastic.co/docs/reference/search-connectors), and [Open Crawler](https://github.com/elastic/crawler). For this site the connector *alternative* is the API path this pack already runs: Contentful CDA/GraphQL + webhooks, a small assemble service, Elasticsearch Index/`_bulk`/Delete.

That path is the one to take to the board:

| Vendor | What is supported | What is not |
|---|---|---|
| **Contentful** | CDA, GraphQL Content API, and Asset CDN are GA delivery APIs (Contentful SLA includes `cdn.contentful.com` and `graphql.contentful.com`). Webhooks are a documented platform feature (Premium static source IPs, 30s wait, retry on non-2xx). The marketplace [Elastic Search webhook](https://www.contentful.com/marketplace/elastic-search/) is a Contentful-listed template for PUT/DELETE transport. | Contentful does not support Elastic Open Crawler, the Elastic GraphQL connector, or a customer assemble service as a Contentful product. Support covers API/webhook *behavior*, not application code. |
| **Elastic** | Elasticsearch Index/`_bulk`/Delete, mappings, `semantic_text`, EIS, and the official Python client are GA on **ECH**. Open Crawler 1.0 is an Elastic ingest product ([Support guide](https://github.com/elastic/crawler/blob/main/docs/SUPPORT.md): subscription customers use Elastic Support). Unmodified GA self-managed connectors are supported. | Elastic does not list a Contentful connector. The [GraphQL connector](https://www.elastic.co/docs/reference/search-connectors/es-connectors-graphql) is **Technical Preview** (not under the GA support SLA) and cannot page Contentful’s `skip`/`limit` catalogs. A **custom** connector on the framework is not Elastic-supported until it is contributed and accepted; a *customized* connector is explicitly unsupported. Customer assemble code on Kubernetes is supported the same way any client of the ES APIs is: ECH cluster and API behavior, not app bugs. ECK is out of scope. |

You do **not** need Open Crawler or an open/custom connector to have a supportable design. Contentful supports the APIs the assemble service calls; Elastic supports the APIs it writes on **ECH**. If the board later insists on an Elastic-branded worker instead of this pack’s Python, Open Crawler is the Elastic-supported product — and it is the wrong architecture for ACME.com pages (same failure mode as the App Search crawler). That worker would still run on customer Kubernetes and still write to ECH; Elasticsearch itself stays off-cluster.

**Hosting split (recommended path)**

| Layer | Who runs it |
|---|---|
| Contentful (CDA, GraphQL, webhooks, Asset CDN) | Contentful SaaS (already in place) |
| Assemble + daily backfill | **Customer Kubernetes** — the only new runtime |
| Elasticsearch, Kibana, EIS, snapshots, traffic filters | **Elastic Cloud Hosted** |

Do not run in production: Elastic GraphQL connector; Open Crawler against the Next.js site; cluster-local `.elser-2-elasticsearch` when EIS is available; indexing the raw CMA webhook body as the search document.

---

## Why ingest must follow the CMS, not HTML

ACME.com is a Next.js application. `src/app/[[...slug]]/page.tsx` resolves the public URL against Contentful, not against a static file tree. GraphQL `GetPageBySlug` returns a **Page Shell**; `getPageContainerPropsFromPageData()` reads `pageContent.__typename` and routes to a container (Product Details, Generic Landing, Article, and additional templates).

The HTML a crawler would fetch is a **render of that graph**, not the source of truth. Editorial publish/unpublish happens on Page Shell **and** on linked types (SEO, article body, product modules). Search must stay aligned with that graph.

**Search document:** one Elasticsearch document per public URL. Document `_id` = Page Shell **slug**. Fields are denormalized from Page Shell + `pageContent` + SEO + breadcrumb so keyword search (App Search parity) and later semantic search see the same page the site assembled. Linked policy PDFs (`fileWrapper` on `assetList`) are extra documents (`_id` = file wrapper id, `pageType` = `PdfDocument`).

---

## Options at a glance

| | Baseline: App Search / Enterprise Search crawler | Option A: Open Crawler on ACME.com | Option B: Contentful → assemble → Elasticsearch (**recommended**) |
|---|---|---|---|
| Elastic 9.x | Removed with Enterprise Search | GA replacement for the *web* crawler | Native ES APIs (documented ingest method) |
| Source of truth | Rendered HTML | Rendered HTML | CMS graph (same as Next.js) |
| `_id` stability | URL / crawl hash; linked-entry republish does not re-key cleanly | Same | Page Shell **slug** (and fileWrapper id for PDFs) |
| Unpublish / delete | Purge crawl; lags catch-all routing | Purge crawl | Webhook `DELETE` + daily slug-set reconcile |
| CMS fields (`pageType`, SEO, breadcrumb) | Guessed from HTML | Guessed from HTML | First-class from GraphQL |
| Binary PDFs in Contentful | Tika on discovered file URLs | Tika on discovered file URLs | `pypdf` at assemble from `fileWrapper` (demonstrated) |
| Customer k8s (1× daily) | N/A (Enterprise Search process) | Open Crawler CronJob only (still writes to ECH) | Assemble CronJob `backfill.py` (optional webhook Deployment) |
| Elasticsearch | Was Enterprise Search–hosted | **ECH** (not ECK) | **ECH** (not ECK) |
| Contentful support | None (crawls the site) | None (crawls the site) | CDA / GraphQL / webhooks / Asset CDN |
| Elastic support | Historical 8.x only | Yes (Open Crawler product) | Yes (ES APIs, mappings, EIS) |
| Fit for this site | Poor (why App Search already failed) | Same architectural miss | Designed for Page Shells |
| Incremental (“only what changed”) | Scheduled recrawl, not CMS events | **No** — each run is a full crawl + purge | **Yes** with webhooks; 1× daily backfill is a full upsert reconcile |

---

## Option A — Open Crawler (not recommended for ACME.com pages)

```mermaid
flowchart LR
  Browser[Browser URL slug]
  Next[Next.js catchAll page.tsx]
  Gql[Contentful GraphQL GetPageBySlug]
  Html[Rendered HTML]
  Crawl[Open Crawler on customer k8s]
  Es[(ECH Elasticsearch)]
  Browser --> Next --> Gql --> Html
  Crawl -->|fetches public URLs| Html
  Crawl --> Es
```

Open Crawler discovers public URLs, fetches HTML, extracts text, and indexes documents. It is Elastic’s replacement for the App Search / Elastic web crawler ([feature comparison](https://github.com/elastic/crawler/blob/main/docs/FEATURE_COMPARISON.md)). It does not fix the reason that crawler failed here.

It does not fit ACME.com **pages**:

- A page is a **composite** (Page Shell, `pageContent`, SEO, breadcrumb, cards). The crawler indexes a render, not the CMS graph, so a republish of a linked Article or Product does not map to a stable `_id`.
- Catch-all routing and server/client assembly make coverage, canonical URLs, and delete detection lag editorial unpublish.
- This is the same reason an App Search crawler fails on a dynamically assembled site.

**Exception:** policy *forms* / PDFs that are **not** in Contentful can still use file ingest or a crawler scoped to that file host. Do not crawl ACME.com to get them.

PDFs that **are** in Contentful are not a second pipeline on the recommended path. The assemble service already has the asset URL from GraphQL (`fileWrapper` + `assetList`): it downloads the file, extracts text with `pypdf` (same job Open Crawler/Tika does for a binary URL), and PUTs a sibling document. That is **not** Contentful Functions and **not** an Elasticsearch ingest-attachment pipeline. Functions remain an optional host of this same Python assemble code. The attachment processor is an alternate extraction implementation if you later want Tika on the cluster instead of `pypdf` in the service.

### Deployment (customer Kubernetes → ECH)

| Item | Detail |
|---|---|
| Artifact | Official image `docker.elastic.co/integrations/crawler` + `crawler.yml` ConfigMap/Secret |
| Workload | CronJob (1× daily). Optional second Job for a purge crawl. This is the only customer-hosted process for Option A. |
| Elasticsearch | **ECH** holds `search-contentful` (or a crawl index). Crawler is a client of the ECH endpoint, not an ES plugin and not on ECK. |
| Config | Domain = public ACME.com origin; sitemap if one exists; crawl rules; extraction rules; binary extraction for PDFs; `_bulk` sink |
| This pack | Does **not** ship a crawler chart. Open Crawler is CLI/config, not Kibana GUI (gap vs Enterprise Search UI — see feature gaps) |

### Operations (1× daily)

1. Cron fires; crawler discovers URLs (sitemap + HTML links) and fetches rendered pages from Next.js.
2. Text (and binaries, if enabled) index via `_bulk`.
3. Purge pass removes URLs no longer seen — only if the crawl actually reached them.
4. Operators inspect container logs and optional crawler event index. No Contentful publish signal.

RPO under this cadence is up to 24 hours. A missed or partial crawl leaves stale or orphaned documents until the next successful run. Next.js SSR/ISR, WAF/bot challenges, and missing sitemaps all reduce coverage.

### Infrastructure

- 1–N crawler pods on **customer Kubernetes** (CPU/network bound; scale by crawl concurrency, not by ECH size).
- Requests hit the **public site**, so crawl load is application load on ACME.com (cache, origin, WAF).
- Secrets: ECH API key only. No Contentful token (and therefore no CMS field fidelity).
- Disk: ephemeral; Open Crawler is stateless vs the old crawler’s ES-backed crawl state.
- Elasticsearch compute, storage, and EIS stay on **ECH**.

### Networking

| Direction | Requirement |
|---|---|
| Egress | HTTPS to ACME.com (and any CDN/asset hosts the HTML references); HTTPS to the **ECH** Elasticsearch endpoint |
| Ingress | None for a CronJob |
| DNS / TLS | Public site certs; ECH endpoint (`*.es.*.aws.elastic.cloud` or equivalent) |
| Special | WAF allowlist for crawler egress IPs and User-Agent; robots.txt / noindex / canonical handling; no inbound from Contentful |
| ECH traffic filters | Allowlist **crawler pod egress**, not the public site |

### Security

- Index-only ECH API key (write/create/monitor on the crawl index).
- Crawler sees whatever a public GET returns — including chrome, personalization, and any URL the HTML links. Preview or non-canonical hosts must be excluded by crawl rules.
- No CMS auth; cannot distinguish “published Page Shell” from “HTML that happened to render.”
- Bot-management exceptions are a standing security review item (allowing a crawler is allowing automated GETs).

---

## Option B — Contentful → Elasticsearch (recommended)

Contentful owns **events** and the **content graph**. A small assemble service owns the **search document** (same GraphQL the frontend uses). **ECH** owns the index, optional embeddings, and query. The customer does not host Elasticsearch.

This is Elastic’s **Contentful connector alternative**: not a listed connector, a supported API integration on both sides. Kubernetes hosts **only** that assemble service.

```mermaid
flowchart TB
  subgraph contentful [Contentful]
    Shell[Page Shell slug]
    Child[pageContent SEO breadcrumb assetList fileWrapper]
    Asset[PDF Asset CDN URL]
    Pub[Entry.publish / unpublish]
    Wh[Webhook: id type topic]
    Bulk[CDA GraphQL skip/limit backfill]
    Child --> Asset
    Shell --> Pub
    Child --> Pub
    Pub --> Wh
  end
  subgraph service [Assemble on customer Kubernetes]
    Fn[Resolve GetPageBySlug]
    Flat[Flatten locales and Rich Text]
    Pdf[Download fileWrapper PDF and extract with pypdf]
    Wh --> Fn
    Bulk --> Fn
    Fn --> Flat
    Fn --> Pdf
  end
  subgraph elastic [Elastic Cloud Hosted]
    Idx[PUT DELETE _doc slug or fileWrapper id]
    Kw[Keyword fields — App Search parity]
    Sem[semantic_text via EIS — additive]
    Search[multi_match then hybrid RRF]
    Flat --> Idx --> Kw
    Pdf --> Idx
    Idx --> Sem
    Kw --> Search
    Sem --> Search
  end
```

### Live updates (optional on top of 1× daily)

1. Editors publish or unpublish a Page Shell **or** a linked child.
2. Contentful webhook fires with the entry id, type, and topic — not a finished search document. Marketplace JSON-pointer templates cannot denormalize nested types; they are a transport proof of PUT/DELETE only.
3. The assemble service loads the same graph as `GetPageBySlug`, flattens Rich Text, downloads linked PDFs and extracts text in-process (`pypdf` in `src/contentful_es.py`), then writes `PUT /search-contentful/_doc/{slug}` (page) and `PUT /search-contentful/_doc/{fileWrapperId}` (PDF).
4. Child publishes **re-index every Page Shell** that references that child (`parents_of_child` in `src/contentful_es.py`).

Keep this request inside Contentful’s **30 second** webhook timeout. Index keyword fields on the publish path. Generate `semantic_text` embeddings via EIS asynchronously so inference latency cannot fail the editorial save.

### Initial load and the 1× daily job

Webhooks do not backfill history and can miss events. Paginate published Page Shells with CDA GraphQL `skip`/`limit` and `_bulk` index — [scripts/backfill.py](../scripts/backfill.py). Contentful GraphQL is not Relay-style; that is why the Elastic GraphQL connector cannot page this catalog.

Under the board’s **1× daily** assumption, that same backfill **is** the production load: a CronJob reconciles the published slug set to Elasticsearch. Webhooks are an additive near-real-time path, not a second product.

### Where the assemble code runs

Kubernetes is the **primary** host. It runs only this worker; ECH already hosts Elasticsearch.

| Host | When to use |
|---|---|
| Kubernetes CronJob + optional Deployment | **Primary.** Daily `backfill.py`; Deployment only if webhooks are enabled. See [production-path.md](production-path.md#hosting-kubernetes-for-assemble-only). |
| Contentful Functions (Premium) | Optional if you already have Functions and want no extra k8s workload. Same assemble + PUT. Contentful-supported *runtime* if you are on that SKU; still customer-owned handler code. |

Do **not** run assemble inside Elasticsearch or as an ingest plugin. Do **not** put Elasticsearch on Kubernetes (not ECK).

### Deployment (customer Kubernetes → ECH)

| Item | Detail |
|---|---|
| Artifact | Container from this repo’s `requirements.txt` + `src/contentful_es.py` (Dockerfile/chart not in the pack yet — [production-path.md](production-path.md#feature-gaps-vs-app-search-crawler)) |
| Daily load | CronJob: `python3 scripts/backfill.py` (`skip`/`limit` + `_bulk`) |
| Live path | Deployment + Service/Ingress: webhook JSON → `assemble_search_docs` / `index_page` / `delete_page` |
| Model change | Optional Job: `scripts/snapshot_model.py` after a CMS promote |
| Elasticsearch | **ECH** holds `search-contentful`. Assemble is an HTTPS client of the ECH endpoint |
| Secrets | `CONTENTFUL_SPACE_ID`, `CONTENTFUL_CDA_TOKEN`, `ES_URL`, `ES_API_KEY` (CMA only for snapshots/seed, not the daily job) |

### Operations (1× daily)

1. CronJob starts; GraphQL `pageCollection` pages with `limit` ≤ 1000 until `skip >= total`.
2. Each Page Shell is assembled (nested `pageContent`, SEO, breadcrumb, linked `fileWrapper` PDFs).
3. `_bulk` upserts by `_id` = slug (and PDF sibling ids). Idempotent.
4. Reconcile: published slug set vs ES `_id` set; delete orphans (unpublish/delete missed by webhooks).
5. Keyword fields are searchable immediately. `semantic_text` via EIS may lag; that must not fail the job.

RPO up to 24 hours if webhooks are off. With webhooks, RPO is seconds for keyword docs; daily job remains the safety net. Job duration is Contentful query-cost + PDF download/extract + bulk, not Next.js render time.

Contentful rate limits (GraphQL cost, 429) need backoff — already the scaling note in [production-path.md](production-path.md#scaling).

### Infrastructure

- Customer Kubernetes: one CronJob pod for daily load; 2 replicas only if the webhook Deployment is on. That is the full customer compute for ingest.
- CPU spikes on PDF extract, not on crawl concurrency.
- No extra load on ACME.com (does not GET the site).
- Elasticsearch, replicas, snapshots, and EIS (`.elser-2-elastic`) stay on **ECH**. No ML node and no ECK cluster.

### Networking

| Direction | Requirement |
|---|---|
| Egress | `graphql.contentful.com`, `cdn.contentful.com` / `assets.ctfassets.net` (PDF bytes), **ECH** Elasticsearch HTTPS |
| Ingress | **None** for CronJob-only (1× daily). Webhook mode: HTTPS endpoint on the assemble Service; allowlist [Contentful webhook IPs](https://www.contentful.com/help/faq/webhooks/) (Premium) |
| DNS / TLS | Public Contentful APIs; ECH Elasticsearch endpoint |
| ECH traffic filters | Allowlist **assemble pod egress**. Do not point Contentful’s marketplace webhook at ECH unless you also allowlist Contentful IPs (not recommended for Page Shells) |

### Security

- Elasticsearch API key scoped to `search-contentful` only (`create`, `index`, `delete` — no `manage_connector`, no cluster manage). Created in ECH.
- Contentful **CDA** token (published content). CMA stays in a separate secret for snapshots/import and is rotated if it was used in a test space.
- Webhook secrets as header credentials; TLS 1.2+; no raw CMA body stored as the search document.
- Search index holds public-site copy (titles, body, extracted policy text). Treat it as public content replica; do not mix preview/unpublished.
- Locales: sample is `en-US`; production should key `_id` as `{locale}/{slug}` or split indices if search is per locale.

---

## Incremental changes and crawler-style events

Crawlers invent work that a CMS graph does not: they discover URLs, guess identity, and then extra-process HTML. Under a **1× daily** load both options can *look* like a full replace. They are not the same: Open Crawler still has no change feed, and several Enterprise Search crawler behaviors are missing unless you add **ingest pipelines** or **custom code**.

### Does the option do incremental?

| | Baseline: App Search / Enterprise Search crawler | Option A: Open Crawler | Option B: CMS assemble |
|---|---|---|---|
| Change signal | None from the CMS. Next scheduled crawl (and whatever the old crawler cached). | **None.** Open Crawler is [stateless](https://github.com/elastic/crawler/blob/main/docs/FEATURE_COMPARISON.md): a CronJob run is a **full primary crawl**, then a **purge crawl** of URLs whose `last_crawled_at` is older than this run. | Contentful `Entry.publish` / `Entry.unpublish` (Page Shell **and** linked children). |
| 1× daily with no webhooks | Full recrawl of discovered URLs | Full recrawl + purge. Linked-entry edits are picked up **only if** that URL is fetched again. | Full GraphQL `skip`/`limit` upsert (`backfill.py`). Idempotent `_id` = slug. Cheaper than HTML crawl; still not a delta. |
| True incremental | Not really | **Does not.** There is no “only changed URLs” mode and no Contentful topic. | **Does**, when the webhook Deployment is on: assemble that slug (or `parents_of_child` then re-`PUT` each parent). Daily job remains the missed-event net. |
| Child / module republish | Invisible until that page’s HTML is recrawled | Same | Incremental in **assemble code** (`parents_of_child`). Not an ingest pipeline. |
| Elastic GraphQL connector (rejected) | — | — | Full rewrite of every document every sync; no incremental sync. |

Do not add a `fingerprint` or “changed-only” ingest pipeline to fake crawler incrementals on Option B. The webhook *is* the incremental. The daily CronJob is a reconcile, not a crawl cache.

### Events crawlers extra-process — where the work goes

| Event | Why the old crawler needed extra logic | Option A — Open Crawler | Option B — CMS assemble | Extra processing |
|---|---|---|---|---|
| **Duplicate URLs** (`www` / trailing slash / query string / catch-all) | Same page at many URLs → many `_id`s | Crawl rules + canonical / robots directives. Open Crawler has **no** duplicate-content feature ([comparison](https://github.com/elastic/crawler/blob/main/docs/FEATURE_COMPARISON.md)). | One Page Shell slug = one `_id`. Catch-all URLs that are not shells are never indexed. | **A:** crawl rules and/or an ingest `fingerprint` + drop. **B:** none — identity is the slug (demonstrated). |
| **Duplicate *content*** (same body, different URLs) | Enterprise Search crawler collapsed these | **Gap.** Would need a pipeline (`fingerprint` on `body`, or custom collapse) or accept duplicate hits. | Two slugs are two public URLs; both should search. Shared modules are denormalized into each parent, not stored as a second page `_id`. PDFs use `_id` = `fileWrapper` id so the same file is not indexed per listing URL. | **A:** ingest pipeline (not built-in). **B:** already in assemble code; **do not** fingerprint-drop legitimate sibling URLs. |
| **Canonical / `noindex` / robots** | Honor meta tags so chrome URLs stay out | Yes — [crawler directives](https://github.com/elastic/crawler/blob/main/docs/features/CRAWLER_DIRECTIVES.md) | Canonical **is** the slug. Live SEO type has `canonicalUrl` and `noindex`. Sample assemble maps title/description only — **does not yet skip `noindex`**. | **A:** crawler config. **B:** **assemble code** (if `seo.noindex`, `DELETE` / skip PUT). Not an ingest pipeline. [production-path](production-path.md#feature-gaps-vs-app-search-crawler). |
| **Redirects / slug rename** | Follow 301; purge old URL | Primary + purge: destination indexed, old URL dropped if not seen | `sys.id` is stable; `_id` is the **new** slug. A publish after rename would PUT the new id and **leave the old slug** until reconcile. | **A:** crawler follows HTTP. **B:** **assemble code** — on publish, lookup existing doc by `sys.id`, `DELETE` previous slug if it changed. Daily orphan reconcile is the backstop. |
| **Delete / unpublish** | Purge crawl re-GETs unseen URLs | [Purge crawl](https://github.com/elastic/crawler/blob/main/docs/ADVANCED.md#the-purge-crawl): re-fetch stale `last_crawled_at`; delete if non-200 / excluded. Misses pages the primary crawl never discovered. | Webhook `DELETE` by slug; daily slug-set vs ES `_id` set. | **A:** second crawl job. **B:** webhook handler + reconcile job (production-path). No pipeline. |
| **Nav / footer / chrome in every HTML** | Duplicate boilerplate pollutes BM25 | Extraction rules and/or ingest `html_strip` / drop fields | GraphQL fields only — chrome is never in `body`. | **A:** extraction rules **or** ingest pipeline. **B:** none (this is the point of CMS ingest). |
| **Binary at many URLs** | Tika per discovered file URL | Binary extraction; same PDF can appear as many docs | One `fileWrapper` → one doc; text also copied onto the parent page. | **A:** Tika + possible fingerprint. **B:** `pypdf` in assemble (demonstrated). |
| **If-Modified-Since / ETag skip** | Avoid refetching unchanged HTML | **Not a delta crawler**; each primary crawl fetches again | Irrelevant — CDA returns the published graph; webhook only fires on publish. | **A:** would be custom crawler work. **B:** none. |
| **Boilerplate field mapping** | CSS/XPath extraction rules | Extraction rules → extra fields; predefined crawl schema cannot be overwritten | Hand-written (or generated) GraphQL flatten | **A:** crawler YAML. **B:** Python, not ingest pipelines that name Contentful field IDs. |

**Ingest pipelines (ECH):** Open Crawler can attach a pipeline ([docs](https://github.com/elastic/crawler/blob/main/docs/features/INGEST_PIPELINES.md)) — that is where Option A would recreate duplicate checking, HTML strip, and attachment extract. Option B should **not** use pipelines as a CMS adapter. Keep `semantic_text` `copy_to` on the mapping; keep `noindex`, slug rename, and parent fan-out in assemble.

---

## Other ARB items (both options)

| Topic | Option A — Open Crawler | Option B — CMS assemble |
|---|---|---|
| **HA** | Job can retry; crawler worker is not HA in the Enterprise Search sense. **ECH** provides Elasticsearch HA. | CronJob restartPolicy OnFailure; webhook Deployment 2 replicas on customer k8s. **ECH** provides Elasticsearch HA. |
| **DR / rebuild** | Rebuild = recrawl the live site. If ACME.com is down, search cannot be rebuilt. ECH snapshots restore the last crawl only. | Rebuild = CDA GraphQL backfill into ECH. Source of truth is Contentful (same as the site). ECH snapshots are a convenience, not the CMS backup. |
| **Observability** | Crawler logs; optional event index. Site metrics show crawl traffic. | Assemble logs + Contentful webhook call log; ES indexing metrics; optional EDOT on the Python service. |
| **Change management** | Extraction/crawl rules when HTML templates change. | GraphQL fragments / generated query when **content types** change; ES mapping only for new facets. See [production-path.md](production-path.md#content-type-change-and-custom-elements). |
| **Environments** | Separate crawl configs per site origin (dev/stage/prod); each writes to an ECH index. | Separate Contentful env + CDA key + **ECH** index (or deployment) per stage. |
| **Cost drivers** | Next.js/WAF traffic + crawl duration + **ECH** storage. | Contentful GraphQL units + PDF egress + **ECH** storage + EIS. No site-crawl tax. Customer k8s is a small CronJob, not an ES cluster. |
| **Identity** | Crawler UA + ES API key. | CDA + ES API key (+ webhook auth). |
| **Compliance / audit** | Crawl log of URLs visited. | Contentful webhook history + ES `_id`/publishedAt; editorial audit stays in CMS. |
| **Data residency** | Indexed HTML follows the **ECH** region. | Same ECH region; Contentful delivery is multi-region (MRDI) independently. |
| **Secrets rotation** | ECH API key in k8s Secret. | CDA + ECH API key (and webhook secret) in k8s Secret; Contentful key rotation in space settings. |
| **Capacity** | Bound by site politeness and HTML size. | Bound by GraphQL `limit` 1000 and bulk chunk size (this pack uses 50). |
| **Failure mode** | WAF block, JS-only content, unpublished-in-HTML vs published-in-CMS drift. | 429 from Contentful, webhook timeout if embeddings are on the hot path, GraphQL union miss on a new page type (fail loud — production-path). |

---

## Feature gaps vs App Search / Enterprise Search crawler

Every gap is either **demonstrated in this pack** or **called out on the production path**. Gaps that exist only because a crawler is the wrong tool are closed by CMS fields, not by recreating CSS extraction.

| Baseline crawler capability | Option A (Open Crawler) | Option B (CMS assemble) | Where it lives |
|---|---|---|---|
| Scheduled full ingest | Yes (cron / k8s CronJob) | Yes — `backfill.py` 1× daily | Demonstrated: [scripts/backfill.py](../scripts/backfill.py), workbook |
| Kibana GUI for crawl config | **Gap** (CLI/YAML; no Enterprise Search UI) | N/A — no crawl. Kibana on **ECH** for index, query rules, Search Application | Production: ops runbook, not a crawl UI |
| Domain / sitemap discovery | Yes | Replaced by `pageCollection` pagination | Demonstrated |
| Crawl rules / robots / canonical | Yes | N/A (not fetching HTML). Canonical = Page Shell slug | Architecture (this file) |
| CSS / XPath extraction rules | Yes | Replaced by GraphQL fields (`title`, `summary`, `body`, SEO) | Demonstrated: [src/contentful_es.py](../src/contentful_es.py) |
| Binary extraction (PDF) | Yes (Tika) | Yes (`pypdf` on `fileWrapper`) | Demonstrated |
| Word / Excel in `fileWrapper` | Tika handles office types | **Gap** — extract is PDF-only today | [production-path.md](production-path.md#feature-gaps-vs-app-search-crawler) |
| Duplicate URL handling | **Gap** vs old crawler (Open Crawler: no). Pipeline `fingerprint` would be extra | `_id` = slug; duplicates cannot exist | Demonstrated |
| Duplicate *content* collapse | **Gap** (Enterprise Search had this; Open Crawler does not). Extra ingest `fingerprint` if you want it | Two URLs stay two docs; PDF `_id` = fileWrapper | Architecture (incremental / crawler events) |
| Incremental / changed-only | **No** — full primary crawl + purge each CronJob | Webhooks + `parents_of_child`; daily upsert if webhooks off | Architecture (this file) |
| `noindex` / canonical | Honor HTML / robots / crawl directives | SEO `noindex` / `canonicalUrl` on the live type; sample does not skip yet | [production-path.md](production-path.md#feature-gaps-vs-app-search-crawler) |
| Slug rename / 301 | Follow redirect + purge | PUT new `_id`; DELETE old by `sys.id` not in sample | Same |
| Delete / unpublish | Purge crawl | Webhook `DELETE` + daily orphan reconcile | Webhook transport demonstrated; daily reconcile specified in production-path |
| Ingest pipelines | Yes — where you would recreate duplicate check, `html_strip`, attachment | Optional only; do **not** name Contentful field IDs | Production-path (freeze ES contract) |
| Crawl result history | **Gap** vs old crawler | Job logs + ES docs + Contentful webhook log | Production observability |
| Auth to “private site” | Proxy / headers | Replaced by CDA token | Demonstrated |
| App Search schema / boosts / synonyms / curations | Engine features, not crawler | Index mappings + `multi_match` boosts; synonyms API; query rules | Demonstrated query ladder: [search-from-app-search.md](search-from-app-search.md). Search Application + query rules: production-path |
| Semantic / hybrid search | Possible on crawled body | `semantic_text` + RRF on assembled fields | Demonstrated in workbook / Dev Tools |
| Webhook near-real-time | No | Yes (Contentful platform) | Transport: [ACME_Contentful_Webhook_Setup.md](../ACME_Contentful_Webhook_Setup.md); assemble: production-path |
| Dockerfile / Helm | Community patterns | **Not in this pack yet** | [production-path.md](production-path.md#feature-gaps-vs-app-search-crawler) |
| HTTP webhook handler Deployment | N/A | Library exists; container/Ingress not shipped | Same |
| Multi-locale `_id` | Crawl each locale host | **Not in sample** (`en-US` only) | Production-path scaling table |
| Elastic GraphQL connector | N/A | **Rejected** — Technical Preview, no Contentful pagination, full rewrite each sync | This file + production-path |

---

## Pro / con (baseline = App Search crawler)

### Option A — Open Crawler

**Pros**

- Elastic-supported 9.x replacement for the *web* crawler; Docker image and Support guide exist.
- Familiar mental model for teams coming from Enterprise Search (domains, rules, Tika, schedule).
- `_bulk` indexing and unrestricted index names are better than the old crawler.
- Reasonable for **static file hosts** that are not in Contentful.

**Cons (vs baseline and vs ACME needs)**

- Same architectural miss as App Search on a `[[...slug]]` CMS site: HTML is not the graph.
- Feature regressions vs Enterprise Search: no Kibana crawl GUI, no duplicate-content handling, no crawl-result history.
- Puts crawl load and bot-exception risk on ACME.com.
- Cannot faithfully delete on CMS unpublish or reindex when a *linked* entry publishes.
- `pageType` / SEO / breadcrumb are inferred, so App Search facet parity is weaker.
- Contentful Support does not cover this path.

### Option B — Contentful → Elasticsearch

**Pros**

- Matches how the site already works (`GetPageBySlug`).
- Contentful-supported APIs + Elastic-supported write APIs (the supportable connector alternative).
- Stable `_id` = slug; child publish fan-out; unpublish delete; PDF siblings without crawling the site.
- Keyword parity plus semantic/hybrid on the same document (demonstrated).
- 1× daily CronJob is enough for the board’s load assumption; webhooks are optional and use a Contentful-listed Elastic webhook *pattern* (with assemble in the middle).
- No WAF/crawler exception; no Next.js crawl tax.
- Rebuild does not depend on the public site being up.

**Cons (vs baseline crawler comfort)**

- Not a Kibana “connector tile.” Engineering owns a small Python service on Kubernetes (same class of app as any CDA client). Elasticsearch stays on ECH.
- GraphQL union fragments couple to the content model (same coupling as Next.js). Mitigate with snapshot-generated queries or CDA REST `include` — [production-path.md](production-path.md#content-type-change-and-custom-elements).
- Dockerfile/Helm and the webhook HTTP wrapper are not in this pack yet (path to production).
- `pypdf` does not replace Tika for Word/Excel (path to production).
- Marketplace webhook **alone** is insufficient (link stubs); that is a documented limitation, not a support blocker.

---

## What not to confuse with Option B

| Thing | Role |
|---|---|
| Contentful marketplace Elastic Search webhook | Proves PUT/DELETE transport. **Cannot** assemble Page Shells. Do not index its CMA body in production. |
| Elastic GraphQL connector | Technical Preview; Relay cursors only; rewrites every doc every sync. **Out.** |
| Custom connector on `elastic/connectors` | Possible later for Kibana sync UI. **Not Elastic-supported** until contributed/GA; not required for 1× daily. |
| Contentful Functions | Optional host of the **same** assemble + PUT. Premium SKU; not the architecture. |
| Open Crawler | Elastic-supported, for HTML/file hosts **outside** this Next.js graph. |

---

## Index shape (minimum)

| Elasticsearch | Source |
|---|---|
| `_id` / `slug` / `url` | Page Shell slug, or `fileWrapper` id for PDFs |
| `navigationName` | Page Shell |
| `pageType` | `pageContent.__typename`, or `PdfDocument` for extracted files |
| `title`, `summary`, `body` | Concrete page type; PDF `body` is extracted text (also copied onto the parent page) |
| `source` | `page` or `pdf` |
| `parentSlug`, `assetUrl`, `fileName` | PDF docs only |
| `seo.title`, `seo.description` | SEO Metadata |
| `sys.id`, `sys.publishedAt` | Page Shell sys |

Field IDs on each `pageContent` type follow the live model in `docs/contentful-exports/live-content-types.json`. Map them in `src/contentful_es.py` — do not guess.

Console: [ACME_Contentful_DevTools.console.txt](../ACME_Contentful_DevTools.console.txt).
