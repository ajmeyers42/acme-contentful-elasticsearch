#!/usr/bin/env python3
"""Stand-in Page Shell graph for a test space (until you import your types).

Types (under the Free 25-type cap):
  seoMetadata, articlePage, productDetailsPage, genericLandingPage,
  officeDetailPage, pageShell

  python3 scripts/seed_pages.py
"""

from __future__ import annotations

import json
import os
import ssl
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
LOCALE_DEFAULT = "en-US"


def load_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key, val = key.strip(), val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


load_dotenv(HERE / ".env")

SPACE_ID = os.environ.get("CONTENTFUL_SPACE_ID", "").strip()
CMA_TOKEN = os.environ.get("CONTENTFUL_CMA_TOKEN", "").strip()
ENVIRONMENT = os.environ.get("CONTENTFUL_ENVIRONMENT", "master").strip()
LOCALE = os.environ.get("CONTENTFUL_LOCALE", LOCALE_DEFAULT).strip()
API_BASE = f"https://api.contentful.com/spaces/{SPACE_ID}/environments/{ENVIRONMENT}"


def _ssl_context() -> ssl.SSLContext:
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


PAGE_CONTENT_TYPES = [
    "articlePage",
    "productDetailsPage",
    "genericLandingPage",
    "officeDetailPage",
]


def die(msg: str, code: int = 1) -> None:
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


def request(
    method: str,
    path: str,
    body: dict | None = None,
    *,
    version: int | None = None,
    content_type_header: str | None = None,
    allow_404: bool = False,
) -> dict | None:
    url = f"{API_BASE}{path}"
    data = None if body is None else json.dumps(body).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {CMA_TOKEN}",
        "Content-Type": "application/vnd.contentful.management.v1+json",
    }
    if version is not None:
        headers["X-Contentful-Version"] = str(version)
    if content_type_header:
        headers["X-Contentful-Content-Type"] = content_type_header
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, context=_ssl_context()) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        if allow_404 and e.code == 404:
            return None
        detail = e.read().decode("utf-8", errors="replace")
        die(f"{method} {path} -> HTTP {e.code}\n{detail}")
        return None


def put_content_type(type_id: str, name: str, display_field: str, fields: list[dict], description: str) -> None:
    payload = {
        "name": name,
        "description": description,
        "displayField": display_field,
        "fields": fields,
    }
    existing = request("GET", f"/content_types/{type_id}", allow_404=True)
    if existing:
        print(f"Updating content type '{type_id}' v{existing['sys']['version']}…")
        ct = request("PUT", f"/content_types/{type_id}", payload, version=existing["sys"]["version"])
    else:
        print(f"Creating content type '{type_id}'…")
        ct = request("PUT", f"/content_types/{type_id}", payload)
    pub = request("PUT", f"/content_types/{type_id}/published", version=ct["sys"]["version"])
    print(f"  published '{type_id}' v{pub['sys']['version']}")


def link_field(fid: str, name: str, content_types: list[str], required: bool = False) -> dict:
    return {
        "id": fid,
        "name": name,
        "type": "Link",
        "linkType": "Entry",
        "required": required,
        "localized": False,
        "validations": [{"linkContentType": content_types}],
    }


def symbol(fid: str, name: str, required: bool = False, unique: bool = False, max_len: int | None = None) -> dict:
    validations = []
    if unique:
        validations.append({"unique": True})
    if max_len is not None:
        validations.append({"size": {"max": max_len}})
    return {
        "id": fid,
        "name": name,
        "type": "Symbol",
        "required": required,
        "localized": False,
        "validations": validations,
    }


def text_field(fid: str, name: str, required: bool = False) -> dict:
    return {
        "id": fid,
        "name": name,
        "type": "Text",
        "required": required,
        "localized": False,
        "validations": [],
    }


def ensure_types() -> None:
    put_content_type(
        "seoMetadata",
        "SEO Metadata",
        "title",
        [
            symbol("title", "Title", required=True),
            symbol("description", "Description", required=True, max_len=255),
        ],
        "Stand-in SEO type until you import your model",
    )
    put_content_type(
        "articlePage",
        "Article Page",
        "title",
        [
            symbol("title", "Title", required=True),
            symbol("summary", "Summary", required=True, max_len=255),
            text_field("body", "Body", required=True),
        ],
        "pageContent stand-in for ArticlePageContainer",
    )
    put_content_type(
        "productDetailsPage",
        "Product Details Page",
        "title",
        [
            symbol("title", "Title", required=True),
            symbol("productName", "Product Name", required=True),
            symbol("summary", "Summary", required=True, max_len=255),
            text_field("body", "Body", required=True),
        ],
        "pageContent stand-in for ProductDetailsContainer",
    )
    put_content_type(
        "genericLandingPage",
        "Generic Landing Page",
        "title",
        [
            symbol("title", "Title", required=True),
            symbol("headline", "Headline", required=True),
            text_field("body", "Body", required=True),
        ],
        "pageContent stand-in for GenericLandingPageContainer",
    )
    put_content_type(
        "officeDetailPage",
        "Office Detail Page",
        "title",
        [
            symbol("title", "Title", required=True),
            symbol("officeName", "Office Name", required=True),
            symbol("city", "City", required=True),
            text_field("body", "Body", required=True),
        ],
        "pageContent stand-in for Office Detail",
    )
    put_content_type(
        "pageShell",
        "Page Shell",
        "internalName",
        [
            symbol("internalName", "Internal Name", required=True),
            symbol("slug", "Slug", required=True, unique=True),
            symbol("navigationName", "Navigation Name", required=True),
            link_field("seo", "SEO", ["seoMetadata"]),
            link_field("breadcrumbParent", "Breadcrumb Parent", ["pageShell"]),
            link_field("pageContent", "Page Content", PAGE_CONTENT_TYPES, required=True),
        ],
        "URL container — slug is the public path and Elasticsearch _id",
    )


def loc(value: str) -> dict:
    return {LOCALE: value}


def link_entry(entry_id: str) -> dict:
    return {
        LOCALE: {
            "sys": {"type": "Link", "linkType": "Entry", "id": entry_id},
        }
    }


def upsert_entry(entry_id: str, type_id: str, fields: dict) -> None:
    payload = {"fields": fields}
    existing = request("GET", f"/entries/{entry_id}", allow_404=True)
    if existing:
        print(f"  Updating {type_id} {entry_id}…")
        entry = request(
            "PUT",
            f"/entries/{entry_id}",
            payload,
            version=existing["sys"]["version"],
            content_type_header=type_id,
        )
    else:
        print(f"  Creating {type_id} {entry_id}…")
        entry = request("PUT", f"/entries/{entry_id}", payload, content_type_header=type_id)
    request("PUT", f"/entries/{entry_id}/published", version=entry["sys"]["version"])
    print(f"  Published {entry_id}")


def seed_pages() -> None:
    pages = [
        {
            "slug": "auto-policy-coverage-basics",
            "nav": "Auto coverage",
            "seo_title": "Auto Policy Coverage Basics | ACME",
            "seo_desc": "Liability, collision, and comprehensive for personal auto.",
            "content_type": "articlePage",
            "content_id": "content-auto-policy",
            "content_fields": {
                "title": loc("Auto Policy Coverage Basics"),
                "summary": loc("Liability, collision, and comprehensive explained for personal auto."),
                "body": loc(
                    "Policyholders often confuse liability limits with collision deductibles. "
                    "This overview covers bodily injury and property damage liability."
                ),
            },
        },
        {
            "slug": "commercial-property-product",
            "nav": "Commercial property",
            "seo_title": "Commercial Property | ACME",
            "seo_desc": "Product details for commercial property coverage.",
            "content_type": "productDetailsPage",
            "content_id": "content-comm-property",
            "content_fields": {
                "title": loc("Commercial Property Coverage"),
                "productName": loc("Commercial Property"),
                "summary": loc("COPE, construction class, and business interruption worksheets."),
                "body": loc(
                    "Brokers placing commercial property need construction class, protection class, "
                    "occupancy, and neighboring exposures before submission."
                ),
            },
        },
        {
            "slug": "report-a-claim",
            "nav": "Report a claim",
            "seo_title": "Report a Claim | ACME",
            "seo_desc": "First notice of loss and claims intake.",
            "content_type": "genericLandingPage",
            "content_id": "content-report-claim",
            "content_fields": {
                "title": loc("Report a Claim"),
                "headline": loc("File a claim and track status"),
                "body": loc(
                    "Use this landing page for FNOL, adjuster contact, and document upload guidance."
                ),
            },
        },
        {
            "slug": "philadelphia-office",
            "nav": "Philadelphia office",
            "seo_title": "Philadelphia Office | ACME",
            "seo_desc": "Office hours, address, and contacts.",
            "content_type": "officeDetailPage",
            "content_id": "content-phl-office",
            "content_fields": {
                "title": loc("Philadelphia Office"),
                "officeName": loc("ACME Philadelphia"),
                "city": loc("Philadelphia"),
                "body": loc("Regional office for agency appointments and claims walk-in support."),
            },
        },
    ]

    print("Seeding SEO, pageContent, and Page Shells…")
    for p in pages:
        seo_id = f"seo-{p['slug']}"[:64]
        upsert_entry(
            seo_id,
            "seoMetadata",
            {"title": loc(p["seo_title"]), "description": loc(p["seo_desc"])},
        )
        upsert_entry(p["content_id"], p["content_type"], p["content_fields"])
        upsert_entry(
            f"shell-{p['slug']}"[:64],
            "pageShell",
            {
                "internalName": loc(p["nav"]),
                "slug": loc(p["slug"]),
                "navigationName": loc(p["nav"]),
                "seo": link_entry(seo_id),
                "pageContent": link_entry(p["content_id"]),
            },
        )
        time.sleep(0.15)

    # breadcrumb: report-a-claim parent of philadelphia-office
    child_id = "shell-philadelphia-office"
    existing = request("GET", f"/entries/{child_id}", allow_404=True)
    if existing:
        fields = existing.get("fields") or {}
        fields["breadcrumbParent"] = link_entry("shell-report-a-claim")
        print("  Linking breadcrumb philadelphia-office -> report-a-claim…")
        entry = request(
            "PUT",
            f"/entries/{child_id}",
            {"fields": fields},
            version=existing["sys"]["version"],
            content_type_header="pageShell",
        )
        request("PUT", f"/entries/{child_id}/published", version=entry["sys"]["version"])


def main() -> None:
    if not SPACE_ID or not CMA_TOKEN:
        die("Set CONTENTFUL_SPACE_ID and CONTENTFUL_CMA_TOKEN (see .env.example).")
    print(f"Space={SPACE_ID} env={ENVIRONMENT} locale={LOCALE}")
    ensure_types()
    time.sleep(1)
    seed_pages()
    print("\nDone. GraphQL: pageShellCollection / slug. Next: python3 scripts/snapshot_model.py")
    print("When your CLI JSON arrives, snapshot, import those IDs, and retire these stand-in types.")


if __name__ == "__main__":
    main()
