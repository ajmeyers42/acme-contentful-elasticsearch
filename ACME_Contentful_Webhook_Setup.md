# Contentful webhook → Elasticsearch (PUT/DELETE proof)

The marketplace webhook template proves **transport**: publish → `PUT _doc/{slug}`, unpublish → `DELETE`. JSON pointers **cannot** assemble nested Page Shells. Production assemble lives in [`src/contentful_es.py`](src/contentful_es.py); see [docs/production-path.md](docs/production-path.md). Contentful Functions are an optional host of that code, not a requirement.

Sources:

- [Elastic Search webhook](https://www.contentful.com/marketplace/elastic-search/)
- [Webhook transformations](https://www.contentful.com/developers/docs/extensibility/webhooks/transformations/)
- [Webhook headers](https://www.contentful.com/developers/docs/webhooks/headers/)
- Elasticsearch [Index API](https://www.elastic.co/docs/api/doc/elasticsearch/operation/operation-index)

URL = **Page Shell slug**. Elasticsearch `_id` must be that slug.

---

## What the marketplace webhook does

By default:

- First publish → create ES document
- Republish → update
- Unpublish → remove
- Scoped to `master`

That is `PUT` / `DELETE` on `{ES}/{index}/_doc/{id}`, not `_connector/_sync_job`.

**Gap on Page Shell:** the webhook body is CMA-shaped with **link stubs** for `pageContent`, SEO, breadcrumb. JSON pointers cannot denormalize nested types. This path still proves PUT/DELETE + `_id`=slug. Assembled search docs need GraphQL `GetPageBySlug` in [`src/contentful_es.py`](src/contentful_es.py).

---

## Prerequisites

1. Index `search-contentful` (Dev Tools **A1 + A2**, or `python3 scripts/deploy_index.py`). Keyword fields first; `semantic_text` is additive.
2. **Index-only** API key (`create`, `index`, `delete` on `search-contentful`) — Dev Tools A1. Store as a Contentful **secret** header.
3. If the ECH deployment uses traffic filters, allowlist [Contentful static webhook IPs](https://www.contentful.com/help/faq/webhooks/) (Premium) or send the webhook to an assemble service on Kubernetes with known egress.

---

## UI: Elastic Search webhook template

In the Contentful space: **Settings → Webhooks → Add webhook → Templates → Elastic Search**.

After create, split/edit into two definitions (or create them via CMA below).

### Publish / republish (index)

| Setting | Value |
|---|---|
| URL | `https://<ES_HOST>/search-contentful/_doc/{ /payload/fields/slug/en-US }` |
| Method | `PUT` (transformation) |
| Topics | `Entry.publish` |
| Filter | environment `master`; optionally content type Page Shell |
| Header | `Authorization` = `ApiKey <encoded>` (**secret**) |
| Content-Type | `application/json` |

Transformation body (Page Shell scalars only):

```json
{
  "slug": "{ /payload/fields/slug/en-US }",
  "navigationName": "{ /payload/fields/navigationName/en-US }",
  "internalName": "{ /payload/fields/internalName/en-US }",
  "pageContentId": "{ /payload/fields/pageContent/en-US/sys/id }",
  "sys": {
    "id": "{ /payload/sys/id }",
    "publishedAt": "{ /payload/sys/publishedAt }"
  }
}
```

### Unpublish (delete)

Same URL template, method `DELETE`, topic `Entry.unpublish`. Empty body is fine.

---

## CMA equivalent

`POST https://api.contentful.com/spaces/<SPACE_ID>/webhook_definitions`

Publish webhook (shape):

```json
{
  "name": "ES index Page Shell",
  "url": "https://<ES_HOST>/search-contentful/_doc/{ /payload/fields/slug/en-US }",
  "topics": ["Entry.publish"],
  "filters": [
    { "equals": [{ "doc": "sys.environment.sys.id" }, "master"] }
  ],
  "headers": [
    { "key": "Authorization", "value": "ApiKey <ENCODED>", "secret": true }
  ],
  "transformation": {
    "method": "PUT",
    "contentType": "application/json",
    "body": {
      "slug": "{ /payload/fields/slug/en-US }",
      "navigationName": "{ /payload/fields/navigationName/en-US }",
      "internalName": "{ /payload/fields/internalName/en-US }",
      "pageContentId": "{ /payload/fields/pageContent/en-US/sys/id }",
      "sys": {
        "id": "{ /payload/sys/id }",
        "publishedAt": "{ /payload/sys/publishedAt }"
      }
    }
  }
}
```

Unpublish: `"topics": ["Entry.unpublish"]`, `"transformation": { "method": "DELETE" }`.

Timeout is **30 seconds**. Non-2xx retries. Do not wait on `semantic_text` inference in this request.

---

## Child publishes

Publishing an Article / Product / SEO entry does **not** include the parent slug unless you resolve links. The assemble service must find parent Page Shells (`parents_of_child` in `src/contentful_es.py`) and re-`PUT` those slugs. Pointer-webhook POC: trigger on **Page Shell** only.

---

## Appendix — production assemble

JSON pointers are not enough for ACME page assembly. Production webhook should send entry id + type + topic to the assemble service — [docs/production-path.md](docs/production-path.md). Contentful Functions can host that same logic if you already have Premium; they are not required.
