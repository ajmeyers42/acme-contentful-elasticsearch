# Incoming Contentful CLI exports

Drop a `contentful space export` JSON here (content types only if possible).

**Do not import the full production graph** into a Free Starter space (25 content-type cap). Import:

- Page Shell
- SEO Metadata
- Article Page, Product Details Page, Generic Landing Page, Office Detail Page (as they fit)

After import:

```bash
python3 scripts/snapshot_model.py
```

Then map real type IDs in `src/contentful_es.py` (or `CONTENTFUL_PAGE_COLLECTION` in `.env`) and run `ACME_Search_Workbook.ipynb`.
