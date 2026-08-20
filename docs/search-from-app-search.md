# From App Search 8.13 to Elasticsearch 9.x search

ACME already has **keyword search** of insurance products, blogs, and policy documentation. That is the parity bar. Elasticsearch 9.x should match it first, then add semantic and hybrid search — capabilities App Search did not give you, and that a crawler-fed index cannot do well.

This is the search half of the pack. Ingest (why CMS, not crawler) is in [ACME_Ingest_Architecture.md](ACME_Ingest_Architecture.md).

---

## What maps from App Search

| App Search (8.13) | Elasticsearch 9.x |
|---|---|
| Engine | Index (`search-contentful`) |
| Document `id` | `_id` = Page Shell **slug** (same as the public URL) |
| Schema (text / date) | Mappings: `text` + `keyword` subfields, `date`, `keyword` for `pageType` |
| Relevance weights | `multi_match` field boosts (`title^3`, `summary^2`, `body`) |
| Synonyms | Synonyms API / analyzer |
| Curations / pins | [Query rules](https://www.elastic.co/docs/solutions/search/query-rules) |
| Search API | Query DSL, then a [Search Application](https://www.elastic.co/docs/solutions/search/search-applications) so the front end does not own the query |
| Crawler | **Not used for ACME.com pages.** CMS assemble instead |
| — | `semantic_text` + retrievers (hybrid / RRF) |

Run the queries in [ACME_Search_Workbook.ipynb](../ACME_Search_Workbook.ipynb) or paste them from [ACME_Contentful_DevTools.console.txt](../ACME_Contentful_DevTools.console.txt).

---

## Step 1 — Keyword parity (must work)

Insurance users type product names, form numbers, and coverage words. BM25 on the assembled page is the replacement for the App Search engine query.

```json
GET search-contentful/_search
{
  "query": {
    "multi_match": {
      "query": "commercial property coverage",
      "fields": ["title^3", "navigationName^2", "summary^2", "body", "seo.title", "seo.description"]
    }
  }
}
```

Filter the way you would facet an App Search engine:

```json
GET search-contentful/_search
{
  "query": {
    "bool": {
      "must": {
        "multi_match": {
          "query": "claim",
          "fields": ["title^3", "summary^2", "body"]
        }
      },
      "filter": [{ "term": { "pageType": "ArticlePage" } }]
    }
  }
}
```

`pageType` is `pageContent.__typename` from the same switch the Next.js app uses. That filter only exists because ingest assembled the CMS graph — a crawler would have to guess it from HTML.

**Success:** the same slugs a producer would expect from App Search today, for products, blogs/articles, and policy-related pages that live in Contentful.

---

## Step 2 — Semantic search (you should want this)

Producers and policyholders do not always use the words in the CMS. "What do I do after a pipe burst?" should still hit homeowners claim guidance.

Index mappings use `semantic_text` with embeddings generated **at ingest** (Elastic Inference Service — not an ML node in the cluster). Query:

```json
GET search-contentful/_search
{
  "retriever": {
    "standard": {
      "query": {
        "semantic": {
          "field": "content_semantic",
          "query": "what to do after storm water damage in a house"
        }
      }
    }
  }
}
```

This is not a replacement for keyword. It is the capability that makes CMS ingest worth more than "we got off the crawler."

Do **not** block Contentful publish on embedding latency. Index the keyword fields on the webhook path; let `semantic_text` inference run asynchronously. See [production-path.md](production-path.md).

---

## Step 3 — Hybrid (keyword + semantic)

Insurance search needs both exact product language **and** intent. Reciprocal rank fusion (RRF) combines the two lists:

```json
GET search-contentful/_search
{
  "retriever": {
    "rrf": {
      "retrievers": [
        {
          "standard": {
            "query": {
              "multi_match": {
                "query": "auto liability limits",
                "fields": ["title^3", "summary^2", "body"]
              }
            }
          }
        },
        {
          "standard": {
            "query": {
              "semantic": {
                "field": "content_semantic",
                "query": "auto liability limits"
              }
            }
          }
        }
      ]
    }
  }
}
```

Optional next: EIS reranker on the RRF window, then query rules for compliance pins (e.g. always surface FNOL on "file a claim").

---

## What to put in front of users

1. **Search Application** — store the hybrid retriever server-side so the public site does not embed Query DSL.
2. **Query rules** — App Search curations equivalent (required pages, suppress retired products).
3. **Search UI** — if you rebuild the search page; wire `multi_match` first, then swap in the retriever via `interceptSearchRequest`.

Conversational RAG is a later conversation. Parity is keyword. The step to feel in the workbook is hybrid on CMS-assembled pages.

---

## Policy PDFs

Contentful already has the types Open Crawler would have to discover as binary URLs:

- `fileWrapper` — one Asset (PDF / Word / Excel) plus a display title
- `assetList` — a list of file wrappers on product or landing `pageComponents`

Assemble downloads the asset, extracts text (`pypdf`, same idea as crawler Tika), and writes:

| Elasticsearch | Source |
|---|---|
| `_id` / `slug` | `fileWrapper` entry id |
| `pageType` | `PdfDocument` |
| `source` | `pdf` |
| `parentSlug` | Page Shell the list hangs off |
| `body` | Extracted PDF text |
| `url` / `assetUrl` | Contentful CDN URL for the file |

The parent Page Shell `body` also includes that text so a product/forms page search still hits. PDFs that are **not** in Contentful stay a second path (file ingest or a crawler on that host only). Do not crawl ACME.com to mix forms into page HTML.
