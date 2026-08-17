# ACME Contentful → Elasticsearch

This repo is a handoff pack. It shows how to pull Page Shells from Contentful, assemble the same graph a Next.js `[[...slug]]` site uses, and index one Elasticsearch document per public URL (`_id` = slug).

Read [README.md](README.md) for the human path. Follow this file when running as Cursor or Claude Code.

## Do not

- Commit, print, or copy `.env`. It is local credentials only. Use `.env.example` as the template.
- Invent production Contentful field IDs. Stand-in types live in `scripts/seed_pages.py`. Map real IDs in `src/contentful_es.py` after a CLI export lands in `docs/contentful-exports/`.
- Use the Elastic GraphQL connector or Open Crawler against the Next.js site.
- Treat Contentful Functions as required. They are an optional host of the same assemble + PUT logic.

## Layout

| Path | Role |
|---|---|
| `src/contentful_es.py` | GraphQL assemble, parent lookup, PUT/DELETE, bulk |
| `scripts/seed_pages.py` | Stand-in Page Shell + 4 page types |
| `scripts/deploy_index.py` | Create `search-contentful` (keyword + `semantic_text` on EIS) |
| `scripts/backfill.py` | skip/limit pagination + `_bulk` |
| `scripts/snapshot_model.py` | CMA content-type dump/diff |
| `ACME_Search_Workbook.ipynb` | Interactive test: discover → assemble → search ladder |
| `ACME_Contentful_DevTools.console.txt` | Same mapping and queries in Kibana |
| `docs/ACME_Ingest_Architecture.md` | CMS vs crawler |
| `docs/search-from-app-search.md` | Keyword → semantic → hybrid |
| `docs/production-path.md` | Webhooks, scaling, security |
| `docs/sandbox-setup.md` | Empty Contentful space walkthrough |

## How to test

1. Confirm `.env` has `CONTENTFUL_SPACE_ID`, `CONTENTFUL_CDA_TOKEN`, `ES_URL`, `ES_API_KEY`. CMA token only if seeding or snapshotting.
2. If the space has no Page Shells: `python3 scripts/seed_pages.py`
3. `python3 scripts/deploy_index.py` (add `--recreate` only when replacing the index is intended)
4. `python3 scripts/backfill.py --dry-run` then `python3 scripts/backfill.py`
5. Run [ACME_Search_Workbook.ipynb](ACME_Search_Workbook.ipynb) top to bottom, or the queries in `docs/search-from-app-search.md`

Expected sample slugs after seed: `auto-policy-coverage-basics`, `commercial-property-product`, `report-a-claim`, `philadelphia-office`.

Keyword `commercial property coverage` should rank the product page first. Semantic `storm water damage` should still return a useful page even when those words are not in the CMS title.

## Write contract

One Elasticsearch document per Page Shell. `_id` = slug. Denormalize `pageContent`, SEO, and breadcrumb. Webhook CMA bodies are link stubs — never index them as the search document.

## Inference

Prefer EIS (`.elser-2-elastic` on Elastic Cloud) for `semantic_text`. Do not pin cluster-local `.elser-2-elasticsearch` when EIS is available. Keyword fields must work even if embeddings lag.
