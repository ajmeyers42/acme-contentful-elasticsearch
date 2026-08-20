# ACME Contentful → Elasticsearch

This repo is a handoff pack. It shows how to pull Page Shells from Contentful, assemble the same graph a Next.js `[[...slug]]` site uses, and index one Elasticsearch document per public URL (`_id` = slug).

Read [README.md](README.md) for the human path. Follow this file when running as Cursor or Claude Code.

## Do not

- Commit, print, or copy `.env`. It is local credentials only. Use `.env.example` as the template.
- Invent Contentful field IDs. The live Page Shell type is `page`. Map from `docs/contentful-exports/live-content-types.json` (or a new snapshot) — do not recreate the old stand-in `pageShell` types.
- Use the Elastic GraphQL connector or Open Crawler against the Next.js site.
- Treat Contentful Functions as required. They are an optional host of the same assemble + PUT logic.

## Layout

| Path | Role |
|---|---|
| `src/contentful_es.py` | GraphQL assemble, parent lookup, PUT/DELETE, bulk |
| `scripts/seed_pages.py` | Sample entries against the live `page` model (does not create types) |
| `scripts/deploy_index.py` | Create `search-contentful` (keyword + `semantic_text` on EIS) |
| `scripts/backfill.py` | skip/limit pagination + `_bulk` |
| `scripts/snapshot_model.py` | CMA content-type dump/diff |
| `ACME_Search_Workbook.ipynb` | Interactive test: discover → assemble → search ladder |
| `ACME_Contentful_DevTools.console.txt` | Same mapping and queries in Kibana |
| `docs/ACME_Ingest_Architecture.md` | ARB options: CMS ingest vs Open Crawler |
| `docs/search-from-app-search.md` | Keyword → semantic → hybrid |
| `docs/production-path.md` | Webhooks, scaling, security |
| `docs/sandbox-setup.md` | Empty Contentful space walkthrough |

## How to test

1. Confirm `.env` has `CONTENTFUL_SPACE_ID`, `CONTENTFUL_CDA_TOKEN`, `ES_URL`, `ES_API_KEY`. CMA token only if seeding or snapshotting.
2. If the space has no Page Shells: `python3 scripts/seed_pages.py` (uses existing types; will not PUT content types)
3. `python3 scripts/deploy_index.py` (add `--recreate` only when replacing the index is intended)
4. `python3 scripts/backfill.py --dry-run` then `python3 scripts/backfill.py`
5. Run [ACME_Search_Workbook.ipynb](ACME_Search_Workbook.ipynb) top to bottom, or the queries in `docs/search-from-app-search.md`

Expected sample slugs after seed: `auto-policy-coverage-basics`, `homeowners-storm-damage-guide`, `philadelphia-claims-news`, `auto-claims-checklist`, `flood-vs-homeowners-water`, `commercial-property-product`, `business-owners-policy`, `workers-compensation`, `umbrella-liability`, `cyber-liability-product`, `inland-marine-product`, `report-a-claim`, `philadelphia-office`, `producer-appointments`, `policy-forms`, `find-an-agent`. Policy PDFs are sibling docs (`pageType=PdfDocument`) linked from `policy-forms` and `commercial-property-product`.

Keyword `commercial property coverage` should rank the product page first. Semantic `storm water damage` should still return a useful page even when those words are not in the CMS title.

## Write contract

One Elasticsearch document per Page Shell. `_id` = slug. Denormalize `pageContent`, SEO, and breadcrumb. Linked `fileWrapper` PDFs are extra documents (`_id` = fileWrapper id, `pageType` = `PdfDocument`) with extracted text, same unit Open Crawler would use for a binary URL. Webhook CMA bodies are link stubs — never index them as the search document.

## Inference

Prefer EIS (`.elser-2-elastic` on Elastic Cloud) for `semantic_text`. Do not pin cluster-local `.elser-2-elasticsearch` when EIS is available. Keyword fields must work even if embeddings lag.
