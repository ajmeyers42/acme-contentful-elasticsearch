#!/usr/bin/env python3
"""
Dump Contentful content types (and per-type published entry counts) for
iteration diffs. Writes docs/model-snapshots/<utc-timestamp>.json and
prints a summary vs the previous snapshot if one exists.

Verified: Contentful CMA list content types
  GET /spaces/{space}/environments/{env}/content_types
  GET /spaces/{space}/environments/{env}/entries?content_type={id}&limit=0
    (total is in the collection; limit=0 still returns total)

Usage:
  python3 scripts/snapshot_model.py

Optional:
  CONTENTFUL_ENVIRONMENT=master
  SNAPSHOT_DIR  — default: <this folder>/docs/model-snapshots
"""

from __future__ import annotations

import hashlib
import json
import os
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent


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
SNAPSHOT_DIR = Path(
    os.environ.get("SNAPSHOT_DIR", str(HERE / "docs" / "model-snapshots"))
)
API_BASE = f"https://api.contentful.com/spaces/{SPACE_ID}/environments/{ENVIRONMENT}"


def die(msg: str, code: int = 1) -> None:
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


def ssl_context() -> ssl.SSLContext:
    """Python.org macOS builds often lack a CA bundle; certifi (via requests) does not."""
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def cma(path: str) -> dict:
    url = f"{API_BASE}{path}"
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {CMA_TOKEN}",
            "Content-Type": "application/vnd.contentful.management.v1+json",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, context=ssl_context()) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")
        die(f"GET {path} -> HTTP {e.code}\n{detail}")
    except urllib.error.URLError as e:
        die(f"GET {path} -> {e.reason}")


def field_fingerprint(fields: list) -> str:
    slim = []
    for f in fields:
        slim.append(
            {
                "id": f.get("id"),
                "type": f.get("type"),
                "required": f.get("required"),
                "localized": f.get("localized"),
                "linkType": f.get("linkType"),
                "items": f.get("items"),
                "validations": f.get("validations"),
            }
        )
    blob = json.dumps(slim, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def summarize_type(ct: dict) -> dict:
    fields = ct.get("fields") or []
    return {
        "id": ct["sys"]["id"],
        "name": ct.get("name"),
        "displayField": ct.get("displayField"),
        "fieldCount": len(fields),
        "fieldIds": [f.get("id") for f in fields],
        "fieldFingerprint": field_fingerprint(fields),
        "fields": [
            {
                "id": f.get("id"),
                "name": f.get("name"),
                "type": f.get("type"),
                "required": bool(f.get("required")),
                "linkType": f.get("linkType"),
                "itemsType": (f.get("items") or {}).get("type"),
                "itemsLinkType": (f.get("items") or {}).get("linkType"),
            }
            for f in fields
        ],
    }


def entry_total(content_type_id: str) -> int | None:
    q = urllib.parse.urlencode({"content_type": content_type_id, "limit": 0})
    try:
        body = cma(f"/entries?{q}")
        return int(body.get("total", 0))
    except SystemExit:
        return None


def load_previous(skip_name: str) -> dict | None:
    files = sorted(p for p in SNAPSHOT_DIR.glob("*.json") if p.name != skip_name)
    if not files:
        return None
    return json.loads(files[-1].read_text())


def diff_snapshots(prev: dict, curr: dict) -> list[str]:
    lines: list[str] = []
    prev_types = {t["id"]: t for t in prev.get("contentTypes", [])}
    curr_types = {t["id"]: t for t in curr.get("contentTypes", [])}
    added = sorted(set(curr_types) - set(prev_types))
    removed = sorted(set(prev_types) - set(curr_types))
    if added:
        lines.append(f"  added types: {added}")
    if removed:
        lines.append(f"  removed types: {removed}")
    for tid in sorted(set(prev_types) & set(curr_types)):
        a, b = prev_types[tid], curr_types[tid]
        if a.get("fieldFingerprint") != b.get("fieldFingerprint"):
            old_ids, new_ids = set(a.get("fieldIds") or []), set(b.get("fieldIds") or [])
            lines.append(
                f"  changed {tid}: fields +{sorted(new_ids - old_ids)} "
                f"-{sorted(old_ids - new_ids)} fingerprint "
                f"{a.get('fieldFingerprint')} -> {b.get('fieldFingerprint')}"
            )
        pa, pb = a.get("publishedEntryCount"), b.get("publishedEntryCount")
        if pa != pb:
            lines.append(f"  count {tid}: {pa} -> {pb}")
    return lines


def main() -> None:
    if not SPACE_ID or not CMA_TOKEN:
        die(
            "Set CONTENTFUL_SPACE_ID and CONTENTFUL_CMA_TOKEN.\n"
            "See README.md and .env.example."
        )

    SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    raw = cma("/content_types?limit=100")
    items = raw.get("items") or []
    types = []
    for ct in items:
        row = summarize_type(ct)
        row["publishedEntryCount"] = entry_total(row["id"])
        types.append(row)

    types.sort(key=lambda t: t["id"])
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    snapshot = {
        "capturedAt": stamp,
        "spaceId": None,  # omitted so shared snapshots do not identify a private space
        "environment": ENVIRONMENT,
        "contentTypeCount": len(types),
        "contentTypes": types,
    }
    out_name = f"{stamp}.json"
    out_path = SNAPSHOT_DIR / out_name
    out_path.write_text(json.dumps(snapshot, indent=2) + "\n")
    print(f"Wrote {out_path} ({len(types)} content types)")
    for t in types:
        print(
            f"  {t['id']:40} fields={t['fieldCount']:2} "
            f"entries={t['publishedEntryCount']} fp={t['fieldFingerprint']}"
        )

    prev = load_previous(out_name)
    if not prev:
        print("No previous snapshot — this is the baseline.")
        return
    print(f"\nDiff vs {prev.get('capturedAt')}:")
    lines = diff_snapshots(prev, snapshot)
    if not lines:
        print("  (no content-type or count changes)")
    else:
        print("\n".join(lines))


if __name__ == "__main__":
    main()
