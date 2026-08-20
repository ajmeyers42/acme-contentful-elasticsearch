# Incoming Contentful CLI exports

Drop a `contentful space export` JSON here (content types only if possible).

A CMA dump of the live space is already here:

- [live-content-types.json](live-content-types.json) — 22 types, captured 2026-08-19

Page Shell is content type **`page`** (`pageCollection` in GraphQL). `pageContent` may be `articlePage`, `productDetailPage`, or `genericLandingPage`. There is no `officeDetailPage`; office URLs are generic landing pages. Policy PDFs are `fileWrapper` assets collected on `assetList`.

After a later import or model change:

```bash
python3 scripts/snapshot_model.py
```

Then confirm field IDs in `src/contentful_es.py` (or `CONTENTFUL_PAGE_COLLECTION` in `.env`) and run `ACME_Search_Workbook.ipynb`.
