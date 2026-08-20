#!/usr/bin/env python3
"""Create search-contentful (keyword + semantic_text) on the demo cluster.

  python3 scripts/deploy_index.py
  python3 scripts/deploy_index.py --recreate
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from contentful_es import load_dotenv, require_env  # noqa: E402

INDEX_BODY = {
    "settings": {
        "number_of_shards": 1,
        "number_of_replicas": 1,
    },
    "mappings": {
        "_meta": {"demo_slug": "acme-contentful", "index_prefix": "search-contentful"},
        "dynamic": False,
        "properties": {
            "slug": {"type": "keyword"},
            "url": {"type": "keyword"},
            "navigationName": {
                "type": "text",
                "fields": {"keyword": {"type": "keyword"}},
            },
            "internalName": {"type": "text"},
            "pageType": {"type": "keyword"},
            "pageContentId": {"type": "keyword"},
            "title": {"type": "text", "copy_to": "content_semantic"},
            "summary": {"type": "text", "copy_to": "content_semantic"},
            "body": {"type": "text", "copy_to": "content_semantic"},
            "productName": {
                "type": "text",
                "fields": {"keyword": {"type": "keyword"}},
            },
            "headline": {"type": "text"},
            "author": {
                "type": "text",
                "fields": {"keyword": {"type": "keyword"}},
            },
            "articleType": {"type": "keyword"},
            "source": {"type": "keyword"},
            "parentSlug": {"type": "keyword"},
            "mimeType": {"type": "keyword"},
            "fileName": {"type": "keyword"},
            "assetUrl": {"type": "keyword"},
            "linkedFiles": {
                "properties": {
                    "slug": {"type": "keyword"},
                    "title": {"type": "text"},
                    "fileName": {"type": "keyword"},
                }
            },
            "content_semantic": {
                "type": "semantic_text",
                "inference_id": ".elser-2-elastic",
            },
            "seo": {
                "properties": {
                    "title": {"type": "text", "copy_to": "content_semantic"},
                    "description": {"type": "text", "copy_to": "content_semantic"},
                }
            },
            "breadcrumbParent": {
                "properties": {
                    "slug": {"type": "keyword"},
                    "navigationName": {"type": "text"},
                }
            },
            "sys": {
                "properties": {
                    "id": {"type": "keyword"},
                    "publishedAt": {"type": "date"},
                    "firstPublishedAt": {"type": "date"},
                }
            },
        },
    },
}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--recreate",
        action="store_true",
        help="Delete search-contentful if it exists, then create",
    )
    args = parser.parse_args()

    load_dotenv(ROOT / ".env")
    require_env("ES_URL", "ES_API_KEY")
    es_url = os.environ["ES_URL"].strip().rstrip("/")
    index = os.environ.get("ES_INDEX", "search-contentful").strip()
    headers = {
        "Authorization": f"ApiKey {os.environ['ES_API_KEY'].strip()}",
        "Content-Type": "application/json",
    }

    info = requests.get(f"{es_url}/", headers=headers, timeout=30)
    info.raise_for_status()
    body = info.json()
    print(
        f"cluster={body.get('cluster_name')} version={body.get('version', {}).get('number')} "
        f"flavor={body.get('version', {}).get('build_flavor')}"
    )

    exists = requests.head(f"{es_url}/{index}", headers=headers, timeout=30)
    if exists.status_code == 200:
        if not args.recreate:
            print(f"{index} already exists — leaving it. Re-run with --recreate to replace.")
            return
        d = requests.delete(f"{es_url}/{index}", headers=headers, timeout=30)
        d.raise_for_status()
        print(f"deleted {index}")

    r = requests.put(f"{es_url}/{index}", headers=headers, json=INDEX_BODY, timeout=60)
    if r.status_code >= 400:
        print(r.text[:800], file=sys.stderr)
        r.raise_for_status()
    print(f"created {index}")
    print(json.dumps(r.json(), indent=2)[:400])


if __name__ == "__main__":
    main()
