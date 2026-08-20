# Sample Contentful space

Stand up a **Page Shell** graph in a test Contentful space so you can prove GraphQL access, assemble, and (optionally) Index/Delete. Production uses the same assemble module — [production-path.md](production-path.md).

Do **not** import a full production content model into a Free Starter space (25 content-type cap). Use a CLI JSON **subset**: Page Shell, SEO, and 3–4 page types.

## 1. Space + CMA token

1. Create a test space that already has the live `page` model (or import the CLI subset). Community/free is enough if you stay under the 25-type cap.
2. Copy **Space ID** from Settings → General settings.
3. Create a CMA personal access token (User settings → CMA tokens).

Put both in `.env` (see `.env.example`). Do not commit `.env`.

## 2. Seed sample Page Shells

```bash
python3 scripts/seed_pages.py
```

Publishes 16 sample Page Shells (`page`) plus linked SEO, article, product, landing, and policy PDF (`fileWrapper` / `assetList`) entries. Does **not** create or overwrite content types. Idempotent.

## 3. CDA token (delivery, not CMA)

Settings → API keys → Add API key. Copy the **Content Delivery API** token into `.env` as `CONTENTFUL_CDA_TOKEN`.

## 4. Verify GraphQL

```bash
python3 scripts/backfill.py --dry-run
```

Or Contentful’s GraphQL explorer:

`https://graphql.contentful.com/content/v1/spaces/<SPACE_ID>/explore?access_token=<CDA_TOKEN>`

Query `pageCollection`. Expect unique `slug` values.

## 5. Workbook

1. `python3 scripts/deploy_index.py`
2. Open [ACME_Search_Workbook.ipynb](../ACME_Search_Workbook.ipynb)
3. Ping + discover collections
4. Assemble one Page Shell (the search document)
5. Set `WRITE_TO_ES = True` after the index exists
6. Keyword search (parity), then semantic, then hybrid

Dev Tools equivalent: [ACME_Contentful_DevTools.console.txt](../ACME_Contentful_DevTools.console.txt).

## Snapshot types between imports

```bash
python3 scripts/snapshot_model.py
```

Writes `docs/model-snapshots/<utc>.json` and diffs vs the previous file. Snapshot JSON is structure-only (type ids, field names, counts).

## What this validates vs what it does not

| Validates | Does not validate |
|---|---|
| Real CDA GraphQL auth | Full production content-type graph (25-type Free cap) |
| Unique `_id` (`slug`) + nested assemble | Contentful Functions (optional production host) |
| Keyword / semantic query shapes | Static webhook IPs / Elastic Cloud IP filters |

## Teardown

Delete the sample entries or the test space in the Contentful UI. Revoke CMA / CDA tokens created only for this run.
