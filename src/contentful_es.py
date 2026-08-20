#!/usr/bin/env python3
"""Assemble Contentful Page Shells into Elasticsearch search documents.

Same contract for the sandbox workbook and for production backfill:

  - One Elasticsearch document per public URL (`_id` = Page Shell slug)
  - Nested pageContent / SEO / breadcrumb are denormalized onto that document
  - Policy PDFs linked via fileWrapper / assetList are extracted like Open Crawler
    binary URLs and indexed as sibling documents (`_id` = fileWrapper id)

Webhook CMA payloads are link stubs. Do not index them as search documents.
Resolve the graph (this module) then PUT / DELETE.

Override GraphQL type names via env if IDs differ from the live model:

  CONTENTFUL_PAGE_COLLECTION   default pageCollection
  CONTENTFUL_ID_FIELD          default slug
"""

from __future__ import annotations

import json
import os
import ssl
from pathlib import Path
from typing import Any, Iterable

import requests

HERE = Path(__file__).resolve().parent.parent
DEFAULT_PAGE_COLLECTION = "pageCollection"
DEFAULT_ID_FIELD = "slug"
DEFAULT_INDEX = "search-contentful"

# Fragments match the live Page Shell model (content type id: page).
# Nested pageContent / hero / intro / components are denormalized in assemble_page.
PRODUCT_COMPONENT_FIELDS = """
        __typename
        ... on AccordionSet {
          header
          itemsCollection(limit: 20) {
            items { closedText openedText { json } }
          }
        }
        ... on CardPanel { headline description }
        ... on FeatureBlock {
          textBlock { headline bodyText { json } }
        }
        ... on AssetList {
          title
          description
          filesCollection(limit: 45) {
            items {
              title
              sys { id }
              file { url contentType fileName }
            }
          }
        }
        ... on HeroBanner { headline subHeadline }
        ... on VideoWrapper { headline description }
"""

LANDING_COMPONENT_FIELDS = """
        __typename
        ... on TextBlock { headline bodyText { json } }
        ... on AccordionSet {
          header
          itemsCollection(limit: 20) {
            items { closedText openedText { json } }
          }
        }
        ... on CardPanel { headline description }
        ... on FeatureBlock {
          textBlock { headline bodyText { json } }
        }
        ... on AssetList {
          title
          description
          filesCollection(limit: 45) {
            items {
              title
              sys { id }
              file { url contentType fileName }
            }
          }
        }
        ... on VideoWrapper { headline description }
        ... on BlogNewsPanel { headline }
"""

GET_PAGE_BY_SLUG = """
query GetPageBySlug($slug: String!) {
  PAGE_COLLECTION(where: { slug: $slug }, limit: 1) {
    items {
      slug
      navigationName
      internalName
      pageContent {
        __typename
        ... on ArticlePage {
          title
          summary { json }
          body { json }
          author
          type
          publishDate
          sys { id }
        }
        ... on ProductDetailPage {
          onlineQuoteAvailable
          bestSellingProduct
          heroBanner { headline subHeadline }
          pageIntro { pageTitle pageIntro { json } }
          pageComponentsCollection(limit: 30) {
            items {
              PRODUCT_COMPONENT_FIELDS
            }
          }
          sys { id }
        }
        ... on GenericLandingPage {
          heroBanner { headline subHeadline }
          pageIntro { pageTitle pageIntro { json } }
          pageComponentsCollection(limit: 30) {
            items {
              LANDING_COMPONENT_FIELDS
            }
          }
          sys { id }
        }
      }
      seo { __typename ... on SeoMetadata { title description keywords } }
      breadcrumbParent { slug navigationName }
      sys { id publishedAt firstPublishedAt }
    }
  }
}
""".replace("PRODUCT_COMPONENT_FIELDS", PRODUCT_COMPONENT_FIELDS).replace(
    "LANDING_COMPONENT_FIELDS", LANDING_COMPONENT_FIELDS
)

LIST_SLUGS = """
query ListPageShells($limit: Int!, $skip: Int!) {
  PAGE_COLLECTION(limit: $limit, skip: $skip) {
    total
    items {
      slug
      navigationName
      pageContent { __typename }
      sys { id publishedAt }
    }
  }
}
"""

# Child publish → reindex every shell that links this entry.
PARENTS_OF_CHILD = """
query ParentsOfChild($id: String!) {
  PAGE_COLLECTION(
    where: {
      OR: [
        { pageContent: { sys: { id: $id } } }
        { seo: { sys: { id: $id } } }
        { breadcrumbParent: { sys: { id: $id } } }
      ]
    }
    limit: 100
  ) {
    total
    items { slug }
  }
}
"""


def load_dotenv(path: Path | None = None) -> Path:
    """Load .env without overriding existing process env. Returns the path used."""
    env_path = path or (HERE / ".env")
    if not env_path.is_file():
        return env_path
    for raw in env_path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key, val = key.strip(), val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val
    return env_path


def ssl_context() -> ssl.SSLContext:
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def require_env(*names: str) -> None:
    missing = [n for n in names if not os.environ.get(n, "").strip()]
    if missing:
        raise RuntimeError(
            f"Missing {', '.join(missing)}. Copy .env.example to .env and fill values."
        )


class ContentfulES:
    def __init__(self) -> None:
        load_dotenv()
        require_env("CONTENTFUL_SPACE_ID", "CONTENTFUL_CDA_TOKEN")
        self.space_id = os.environ["CONTENTFUL_SPACE_ID"].strip()
        self.environment = os.environ.get("CONTENTFUL_ENVIRONMENT", "master").strip()
        self.cda_token = os.environ["CONTENTFUL_CDA_TOKEN"].strip()
        self.page_collection = os.environ.get(
            "CONTENTFUL_PAGE_COLLECTION", DEFAULT_PAGE_COLLECTION
        ).strip()
        self.id_field = os.environ.get("CONTENTFUL_ID_FIELD", DEFAULT_ID_FIELD).strip()
        self.graphql_endpoint = (
            f"https://graphql.contentful.com/content/v1/spaces/"
            f"{self.space_id}/environments/{self.environment}"
        )
        self.es_url = os.environ.get("ES_URL", "").strip().rstrip("/")
        self.es_api_key = os.environ.get("ES_API_KEY", "").strip()
        self.es_index = os.environ.get("ES_INDEX", DEFAULT_INDEX).strip()
        self._session = requests.Session()

    def _gql_query(self, template: str) -> str:
        return template.replace("PAGE_COLLECTION", self.page_collection)

    def gql(self, query: str, variables: dict | None = None, *, quiet: bool = True) -> dict:
        r = self._session.post(
            self.graphql_endpoint,
            headers={
                "Authorization": f"Bearer {self.cda_token}",
                "Content-Type": "application/json",
            },
            json={"query": self._gql_query(query), "variables": variables or {}},
            timeout=30,
        )
        if not quiet:
            print(
                f"HTTP {r.status_code} graphql-cost="
                f"{r.headers.get('X-Contentful-Graphql-Query-Cost')}"
            )
        r.raise_for_status()
        body = r.json()
        if body.get("errors"):
            raise RuntimeError(body["errors"])
        return body["data"]

    def ping(self) -> str:
        data = self.gql("{ __schema { queryType { name } } }", quiet=False)
        return data["__schema"]["queryType"]["name"]

    def collections(self) -> list[str]:
        data = self.gql("{ __schema { queryType { fields { name } } } }")
        names = [
            f["name"]
            for f in data["__schema"]["queryType"]["fields"]
            if f["name"].endswith("Collection")
        ]
        return sorted(names)

    def list_pages(self, *, limit: int = 100, skip: int = 0) -> dict:
        """One GraphQL page. Contentful is skip/limit, not Relay — loop in backfill."""
        if limit > 1000:
            raise ValueError("Contentful GraphQL limit max is 1000")
        data = self.gql(LIST_SLUGS, {"limit": limit, "skip": skip})
        return data[self.page_collection]

    def iter_slugs(self, *, page_size: int = 100) -> Iterable[str]:
        skip = 0
        total = None
        while True:
            coll = self.list_pages(limit=page_size, skip=skip)
            if total is None:
                total = int(coll.get("total") or 0)
            items = coll.get("items") or []
            for item in items:
                slug = item.get(self.id_field)
                if isinstance(slug, str) and slug:
                    yield slug
            skip += len(items)
            if skip >= total or not items:
                break

    def assemble_page(self, slug: str) -> dict[str, Any]:
        return self.assemble_search_docs(slug)[0]

    def assemble_search_docs(self, slug: str) -> list[dict[str, Any]]:
        """Page document plus one document per linked PDF (Open Crawler unit: one URL per file)."""
        data = self.gql(GET_PAGE_BY_SLUG, {"slug": slug})
        items = (data.get(self.page_collection) or {}).get("items") or []
        if not items:
            raise ValueError(f"No {self.page_collection} item with slug={slug!r}")
        p = items[0]
        pc = p.get("pageContent") or {}
        seo = p.get("seo") or {}
        crumb = p.get("breadcrumbParent") or {}
        hero = pc.get("heroBanner") or {}
        intro = pc.get("pageIntro") or {}
        components = (pc.get("pageComponentsCollection") or {}).get("items") or []
        file_docs = extract_linked_files(components, parent_slug=p.get("slug") or slug)
        title = (
            pc.get("title")
            or intro.get("pageTitle")
            or hero.get("headline")
            or p.get("navigationName")
        )
        summary = (
            flatten_rich_text(pc.get("summary"))
            or hero.get("subHeadline")
            or flatten_rich_text(intro.get("pageIntro"))
            or seo.get("description")
        )
        body_parts = [
            flatten_rich_text(pc.get("body")),
            flatten_rich_text(intro.get("pageIntro")),
            flatten_components(components),
        ]
        for fdoc in file_docs:
            if fdoc.get("body"):
                body_parts.append(str(fdoc["body"]))
        body = " ".join(part for part in body_parts if part) or None
        page = drop_empty(
            {
                "slug": p.get("slug") or slug,
                "url": f"/{p.get('slug') or slug}",
                "navigationName": p.get("navigationName"),
                "internalName": p.get("internalName"),
                "pageType": pc.get("__typename"),
                "pageContentId": (pc.get("sys") or {}).get("id"),
                "source": "page",
                "title": title,
                "summary": summary,
                "body": body,
                "productName": intro.get("pageTitle") or hero.get("headline"),
                "headline": hero.get("headline") or pc.get("headline"),
                "author": pc.get("author"),
                "articleType": pc.get("type"),
                "linkedFiles": [
                    drop_empty(
                        {
                            "slug": f.get("slug"),
                            "title": f.get("title"),
                            "fileName": f.get("fileName"),
                        }
                    )
                    for f in file_docs
                ]
                or None,
                "seo": drop_empty(
                    {
                        "title": seo.get("title"),
                        "description": seo.get("description"),
                        "keywords": seo.get("keywords"),
                    }
                )
                or None,
                "breadcrumbParent": drop_empty(
                    {"slug": crumb.get("slug"), "navigationName": crumb.get("navigationName")}
                )
                or None,
                "sys": p.get("sys") or {},
            }
        )
        seen = {page.get("slug")}
        out = [page]
        for fdoc in file_docs:
            fid = fdoc.get("slug")
            if fid and fid not in seen:
                seen.add(fid)
                out.append(fdoc)
        return out

    def parents_of_child(self, entry_id: str) -> list[str]:
        """Slugs of Page Shells that reference this child. Call on child publish."""
        try:
            data = self.gql(PARENTS_OF_CHILD, {"id": entry_id})
        except RuntimeError as exc:
            # Production schema may not allow this where-clause until field IDs are mapped.
            raise RuntimeError(
                f"Parent lookup failed for {entry_id}. "
                "Adjust PARENTS_OF_CHILD to your field IDs."
            ) from exc
        items = (data.get(self.page_collection) or {}).get("items") or []
        return [i["slug"] for i in items if i.get("slug")]

    # --- Elasticsearch -------------------------------------------------

    def _es_headers(self) -> dict[str, str]:
        require_env("ES_URL", "ES_API_KEY")
        return {
            "Authorization": f"ApiKey {self.es_api_key}",
            "Content-Type": "application/json",
        }

    def index_page(self, slug: str, *, refresh: bool = False) -> dict:
        docs = self.assemble_search_docs(slug)
        params = {"refresh": "wait_for"} if refresh else {}
        for doc in docs:
            r = self._session.put(
                f"{self.es_url}/{self.es_index}/_doc/{doc['slug']}",
                headers=self._es_headers(),
                params=params,
                json=doc,
                timeout=60,
            )
            r.raise_for_status()
        return docs[0]

    def delete_page(self, slug: str) -> None:
        r = self._session.delete(
            f"{self.es_url}/{self.es_index}/_doc/{slug}",
            headers=self._es_headers(),
            timeout=30,
        )
        if r.status_code not in (200, 404):
            r.raise_for_status()

    def bulk_index(self, slugs: Iterable[str], *, chunk_size: int = 50) -> int:
        """Index API in bulk. Production backfill should use this, not one PUT with refresh."""
        require_env("ES_URL", "ES_API_KEY")
        buf: list[str] = []
        count = 0

        def flush() -> None:
            nonlocal buf, count
            if not buf:
                return
            r = self._session.post(
                f"{self.es_url}/{self.es_index}/_bulk",
                headers={
                    "Authorization": f"ApiKey {self.es_api_key}",
                    "Content-Type": "application/x-ndjson",
                },
                data="".join(buf).encode("utf-8"),
                timeout=120,
            )
            r.raise_for_status()
            body = r.json()
            if body.get("errors"):
                raise RuntimeError(f"Bulk had item errors: {json.dumps(body)[:800]}")
            count += len(buf) // 2
            buf = []

        for slug in slugs:
            for doc in self.assemble_search_docs(slug):
                buf.append(json.dumps({"index": {"_id": doc["slug"]}}) + "\n")
                buf.append(json.dumps(doc) + "\n")
                if len(buf) >= chunk_size * 2:
                    flush()
        flush()
        return count

    def es_count(self) -> int:
        r = self._session.get(
            f"{self.es_url}/{self.es_index}/_count",
            headers=self._es_headers(),
            timeout=30,
        )
        r.raise_for_status()
        return int(r.json()["count"])

    def search(self, body: dict) -> list[dict]:
        r = self._session.post(
            f"{self.es_url}/{self.es_index}/_search",
            headers=self._es_headers(),
            json=body,
            timeout=30,
        )
        r.raise_for_status()
        return r.json()["hits"]["hits"]


def drop_empty(d: Any) -> Any:
    if not isinstance(d, dict):
        return d
    out = {}
    for k, v in d.items():
        if v is None or v == {} or v == "":
            continue
        out[k] = v
    return out


def flatten_components(items: Any) -> str | None:
    """Pull searchable text out of landing/product pageComponents."""
    if not items:
        return None
    parts: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        nested = item.get("textBlock") or {}
        acc_items = ((item.get("itemsCollection") or {}).get("items")) or []
        files = ((item.get("filesCollection") or {}).get("items")) or []
        for value in (
            item.get("headline"),
            item.get("subHeadline"),
            item.get("header"),
            item.get("description"),
            item.get("title"),
            nested.get("headline"),
            flatten_rich_text(item.get("bodyText")),
            flatten_rich_text(nested.get("bodyText")),
        ):
            if value:
                parts.append(str(value))
        for acc in acc_items:
            if not isinstance(acc, dict):
                continue
            if acc.get("closedText"):
                parts.append(str(acc["closedText"]))
            opened = flatten_rich_text(acc.get("openedText"))
            if opened:
                parts.append(opened)
        for fw in files:
            if isinstance(fw, dict) and fw.get("title"):
                parts.append(str(fw["title"]))
    text = " ".join(p.strip() for p in parts if p and str(p).strip())
    return text or None


def _asset_url(url: str | None) -> str | None:
    if not url:
        return None
    if url.startswith("//"):
        return "https:" + url
    return url


def extract_pdf_text(url: str, *, max_chars: int = 50_000) -> str | None:
    """Download a Contentful asset and extract PDF text (Open Crawler equivalent)."""
    try:
        from io import BytesIO

        from pypdf import PdfReader
    except ImportError:
        return None
    resolved = _asset_url(url)
    if not resolved:
        return None
    try:
        r = requests.get(resolved, timeout=30)
        r.raise_for_status()
        reader = PdfReader(BytesIO(r.content))
        parts: list[str] = []
        for page in reader.pages:
            text = page.extract_text() or ""
            if text.strip():
                parts.append(text.strip())
        joined = "\n".join(parts).strip()
        return joined[:max_chars] or None
    except Exception:
        return None


def extract_linked_files(components: Any, *, parent_slug: str) -> list[dict[str, Any]]:
    """Sibling search docs for fileWrapper PDFs hanging off assetList (and similar)."""
    if not components:
        return []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in components:
        if not isinstance(item, dict):
            continue
        files = list((item.get("filesCollection") or {}).get("items") or [])
        if item.get("file") and item.get("sys"):
            files.append(item)
        for fw in files:
            if not isinstance(fw, dict):
                continue
            fid = (fw.get("sys") or {}).get("id")
            asset = fw.get("file") or {}
            mime = (asset.get("contentType") or "").lower()
            url = _asset_url(asset.get("url"))
            if not fid or fid in seen:
                continue
            seen.add(fid)
            body = None
            if "pdf" in mime or (asset.get("fileName") or "").lower().endswith(".pdf"):
                if url:
                    body = extract_pdf_text(url)
            title = fw.get("title") or asset.get("fileName") or fid
            out.append(
                drop_empty(
                    {
                        "slug": fid,
                        "url": url or f"/{parent_slug}#{fid}",
                        "parentSlug": parent_slug,
                        "pageType": "PdfDocument",
                        "source": "pdf",
                        "title": title,
                        "summary": item.get("description") or item.get("title"),
                        "body": body,
                        "fileName": asset.get("fileName"),
                        "mimeType": asset.get("contentType"),
                        "assetUrl": url,
                    }
                )
            )
    return out


def flatten_rich_text(value: Any) -> str | None:
    """Contentful Rich Text JSON → plain text. Plain strings pass through."""
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, dict) and "json" in value:
        value = value.get("json")
        if value is None:
            return None
        if isinstance(value, str):
            return value
    if isinstance(value, dict) and "content" in value:
        parts: list[str] = []

        def walk(node: Any) -> None:
            if not isinstance(node, dict):
                return
            if node.get("nodeType") == "text" and node.get("value"):
                parts.append(str(node["value"]))
            for child in node.get("content") or []:
                walk(child)

        walk(value)
        text = " ".join(p.strip() for p in parts if p and p.strip())
        return text or None
    return str(value)
