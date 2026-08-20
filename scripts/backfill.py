#!/usr/bin/env python3
"""Backfill published Page Shells into Elasticsearch (production-shaped).

Paginates Contentful GraphQL with skip/limit (not Relay) and writes with _bulk.
Use this for initial load and periodic reconcile. Webhooks cover live edits.

  python3 scripts/backfill.py
  python3 scripts/backfill.py --dry-run
  python3 scripts/backfill.py --page-size 50
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from contentful_es import ContentfulES  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Bulk-index Page Shells into Elasticsearch")
    parser.add_argument("--dry-run", action="store_true", help="Assemble only; do not write ES")
    parser.add_argument("--page-size", type=int, default=100)
    args = parser.parse_args()

    client = ContentfulES()
    slugs = list(client.iter_slugs(page_size=args.page_size))
    print(f"Contentful Page Shells: {len(slugs)}")
    if not slugs:
        sys.exit(0)

    if args.dry_run:
        shown = 0
        total_docs = 0
        for slug in slugs:
            docs = client.assemble_search_docs(slug)
            total_docs += len(docs)
            for doc in docs:
                if shown < 8:
                    print(
                        f"  {doc.get('slug'):40} source={doc.get('source')} "
                        f"pageType={doc.get('pageType')} title={doc.get('title')!r}"
                    )
                    shown += 1
        if total_docs > shown:
            print(f"  … {total_docs - shown} more search documents")
        print(
            f"Dry run — {len(slugs)} Page Shells → {total_docs} search documents, "
            "no Elasticsearch writes."
        )
        return

    n = client.bulk_index(slugs)
    requests.post(
        f"{client.es_url}/{client.es_index}/_refresh",
        headers=client._es_headers(),
        timeout=30,
    )
    print(f"Indexed {n}. Elasticsearch _count={client.es_count()}")


if __name__ == "__main__":
    main()
