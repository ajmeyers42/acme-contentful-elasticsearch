# ACME — Contentful → Elasticsearch

Sample pack for a Next.js insurance site whose public URLs are **Page Shell slugs** in Contentful. Search should pull the same graph the site uses (`GetPageBySlug`), not crawl rendered HTML.

**Who this is for**

- You already know Contentful.
- You already have App Search–style **keyword** search of products, blogs, and policy pages.
- This pack translates that to Elasticsearch 9.x (mappings, retrievers, `semantic_text`, Search Applications) and shows why semantic / hybrid search is the next step.

Start here, in order:

| Read / run | Why |
|---|---|
| [docs/ACME_Ingest_Architecture.md](docs/ACME_Ingest_Architecture.md) | ARB options analysis: CMS ingest vs Open Crawler (support, k8s, 1× daily) |
| [docs/search-from-app-search.md](docs/search-from-app-search.md) | Keyword parity, then semantic and hybrid |
| [docs/production-path.md](docs/production-path.md) | Webhook events + assemble service, backfill, scaling |
| [ACME_Search_Workbook.ipynb](ACME_Search_Workbook.ipynb) | Run pull → assemble → keyword / semantic / hybrid |
| [scripts/backfill.py](scripts/backfill.py) | Production-shaped pagination + bulk index |

Agents (Cursor, Claude Code): read [AGENTS.md](AGENTS.md) first.

---

## Why not a crawler

The App Search crawler and Elastic Open Crawler both fetch HTML. On a `[[...slug]]` Next.js site, HTML is assembled at request time from Page Shell + `pageContent` + SEO + breadcrumb. A crawler cannot:

- Keep `_id` stable when a linked Article or product module is republished
- Delete on unpublish with the same confidence as a CMS event
- Index fields the page did not happen to render in that HTML snapshot

Pull from Contentful, assemble the page graph, write Elasticsearch. Diagrams: [docs/ACME_Ingest_Architecture.md](docs/ACME_Ingest_Architecture.md).

---

## Sample space vs your environment

| | Sample Contentful space | Your Contentful + Elasticsearch 9.x |
|---|---|---|
| Model | Live `page` shell + article / product / landing ([scripts/seed_pages.py](scripts/seed_pages.py)) | Same types; GraphQL names in `src/contentful_es.py` |
| Assemble | GraphQL in [src/contentful_es.py](src/contentful_es.py) | Same module |
| Write | Optional `WRITE_TO_ES` in the workbook | Webhook → service `PUT`/`DELETE` `_doc/{slug}` + [scripts/backfill.py](scripts/backfill.py) |
| Search | Workbook search ladder | Same queries, then Search Application + query rules |

Do **not** import an entire production content-type graph into a Free Starter space (25-type cap). A CLI JSON **subset** (Page Shell, SEO, 3–4 page types) is enough to prove assembly.

---

## Setup and test

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # your Space ID, CDA token, ES URL, ES API key
```

Never commit or share `.env`.

Optional — seed 16 sample Page Shells plus 2 policy PDFs (does not create types):

```bash
python3 scripts/seed_pages.py
```

Create the index, then open the workbook:

```bash
python3 scripts/deploy_index.py
```

Leave `WRITE_TO_ES = False` in [ACME_Search_Workbook.ipynb](ACME_Search_Workbook.ipynb) until `search-contentful` exists. Dev Tools equivalent: [ACME_Contentful_DevTools.console.txt](ACME_Contentful_DevTools.console.txt).

Production-shaped load:

```bash
python3 scripts/backfill.py --dry-run   # assemble only
python3 scripts/backfill.py             # skip/limit + _bulk
```

---

## What this pack is not

- Not the Elastic GraphQL connector (Technical Preview, cannot page Contentful catalogs).
- Not Open Crawler for the Next.js site. Policy PDFs **in Contentful** (`fileWrapper` / `assetList`) are extracted at assemble time. Crawler/file ingest remains relevant only if those files live **outside** Contentful.
- Not a requirement to run Contentful Functions. Functions can host the same assemble code later; they are not the architecture.
