#!/usr/bin/env python3
"""Seed sample Page Shells into the customer's live Contentful model.

Does not create or overwrite content types. Expects the space already to have:

  page (Page Shell) → articlePage | productDetailPage | genericLandingPage
  seoMetadata, heroBanner, productDetailsIntroAndContact, imageWrapper, …
  nested searchable blocks (textBlock, accordionSet, featureBlock)
  policy PDFs via fileWrapper + assetList (same types the site uses for forms)

  python3 scripts/seed_pages.py
"""

from __future__ import annotations

import json
import os
import ssl
import struct
import sys
import time
import urllib.error
import urllib.request
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
LOCALE_DEFAULT = "en-US"

PAGE_TYPE = "page"
PAGE_CONTENT_TYPES = ("articlePage", "productDetailPage", "genericLandingPage")
REQUIRED_TYPES = (
    PAGE_TYPE,
    "seoMetadata",
    "articlePage",
    "productDetailPage",
    "genericLandingPage",
    "heroBanner",
    "productDetailsIntroAndContact",
    "imageWrapper",
    "textBlock",
    "accordionSet",
    "accordionItem",
    "featureBlock",
    "fileWrapper",
    "assetList",
)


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
UPLOAD_BASE = f"https://upload.contentful.com/spaces/{SPACE_ID}"


def _ssl_context() -> ssl.SSLContext:
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def die(msg: str, code: int = 1) -> None:
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


def request(
    method: str,
    path: str,
    body: dict | bytes | None = None,
    *,
    version: int | None = None,
    content_type_header: str | None = None,
    allow_404: bool = False,
    base: str | None = None,
    raw_content_type: str | None = None,
) -> dict | None:
    url = f"{base or API_BASE}{path}"
    if body is None:
        data = None
    elif isinstance(body, (bytes, bytearray)):
        data = body
    else:
        data = json.dumps(body).encode("utf-8")
    headers = {"Authorization": f"Bearer {CMA_TOKEN}"}
    if raw_content_type:
        headers["Content-Type"] = raw_content_type
    elif not isinstance(body, (bytes, bytearray)):
        headers["Content-Type"] = "application/vnd.contentful.management.v1+json"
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


def loc(value) -> dict:
    return {LOCALE: value}


def link_entry(entry_id: str) -> dict:
    return {LOCALE: {"sys": {"type": "Link", "linkType": "Entry", "id": entry_id}}}


def link_asset(asset_id: str) -> dict:
    return {LOCALE: {"sys": {"type": "Link", "linkType": "Asset", "id": asset_id}}}


def link_list(entry_ids: list[str]) -> dict:
    return {
        LOCALE: [
            {"sys": {"type": "Link", "linkType": "Entry", "id": eid}} for eid in entry_ids
        ]
    }


def rich_text(*paragraphs: str) -> dict:
    content = []
    for para in paragraphs:
        content.append(
            {
                "nodeType": "paragraph",
                "data": {},
                "content": [
                    {"nodeType": "text", "value": para, "marks": [], "data": {}}
                ],
            }
        )
    if not content:
        content.append(
            {
                "nodeType": "paragraph",
                "data": {},
                "content": [{"nodeType": "text", "value": "", "marks": [], "data": {}}],
            }
        )
    return loc({"nodeType": "document", "data": {}, "content": content})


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
        entry = request(
            "PUT", f"/entries/{entry_id}", payload, content_type_header=type_id
        )
    request("PUT", f"/entries/{entry_id}/published", version=entry["sys"]["version"])
    print(f"  Published {entry_id}")


def simple_pdf(title: str, paragraphs: list[str]) -> bytes:
    """Minimal PDF with extractable text (Open Crawler / pypdf both read this)."""

    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    commands = [f"BT /F1 16 Tf 72 720 Td ({esc(title)}) Tj ET"]
    y = 688
    for para in paragraphs:
        words = para.split()
        line = ""
        for word in words:
            trial = f"{line} {word}".strip()
            if len(trial) > 86 and line:
                commands.append(f"BT /F1 11 Tf 72 {y} Td ({esc(line)}) Tj ET")
                y -= 16
                line = word
            else:
                line = trial
        if line:
            commands.append(f"BT /F1 11 Tf 72 {y} Td ({esc(line)}) Tj ET")
            y -= 16
        y -= 8
        if y < 72:
            break
    stream = "\n".join(commands).encode("latin-1", "replace")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>"
        ),
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{i} 0 obj\n".encode())
        out.extend(obj)
        out.extend(b"\nendobj\n")
    xref = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode())
    out.extend(
        (
            f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref}\n%%EOF\n"
        ).encode()
    )
    return bytes(out)


def tiny_png(width: int = 1200, height: int = 630, rgb: tuple[int, int, int] = (0, 82, 155)) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    row = b"\x00" + bytes(rgb) * width
    raw = row * height
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def ensure_asset(
    asset_id: str,
    *,
    title: str,
    description: str,
    filename: str,
    content_type: str,
    data: bytes,
) -> str:
    existing = request("GET", f"/assets/{asset_id}", allow_404=True)
    file_meta = (existing or {}).get("fields", {}).get("file", {}).get(LOCALE) or {}
    if existing and file_meta.get("url"):
        if not (existing.get("sys") or {}).get("publishedVersion"):
            request(
                "PUT",
                f"/assets/{asset_id}/published",
                version=existing["sys"]["version"],
            )
        print(f"  Reusing asset {asset_id}")
        return asset_id

    print(f"  Uploading asset {asset_id} ({filename})…")
    upload = request(
        "POST",
        "/uploads",
        data,
        base=UPLOAD_BASE,
        raw_content_type="application/octet-stream",
    )
    upload_id = upload["sys"]["id"]
    payload = {
        "fields": {
            "title": loc(title),
            "description": loc(description),
            "file": loc(
                {
                    "contentType": content_type,
                    "fileName": filename,
                    "uploadFrom": {
                        "sys": {"type": "Link", "linkType": "Upload", "id": upload_id}
                    },
                }
            ),
        }
    }
    version = existing["sys"]["version"] if existing else None
    asset = request("PUT", f"/assets/{asset_id}", payload, version=version)
    request(
        "PUT",
        f"/assets/{asset_id}/files/{LOCALE}/process",
        version=asset["sys"]["version"],
    )
    url = None
    for _ in range(20):
        time.sleep(0.4)
        asset = request("GET", f"/assets/{asset_id}")
        url = ((asset.get("fields") or {}).get("file") or {}).get(LOCALE, {}).get("url")
        if url:
            break
    if not url:
        die(f"Asset {asset_id} did not finish processing")
    request("PUT", f"/assets/{asset_id}/published", version=asset["sys"]["version"])
    print(f"  Published asset {asset_id}")
    return asset_id


def require_live_types() -> None:
    raw = request("GET", "/content_types?limit=100")
    present = {ct["sys"]["id"] for ct in (raw.get("items") or [])}
    missing = [t for t in REQUIRED_TYPES if t not in present]
    if missing:
        die(
            "This space does not match the customer Page Shell model. Missing types: "
            + ", ".join(missing)
            + "\nDo not run the old stand-in type creator against this space."
        )
    if "pageShell" in present:
        print("NOTE: leftover type 'pageShell' is present; seeding uses 'page'.")
    page = next(ct for ct in raw["items"] if ct["sys"]["id"] == PAGE_TYPE)
    pc = next((f for f in page.get("fields") or [] if f.get("id") == "pageContent"), None)
    allowed = []
    for val in (pc or {}).get("validations") or []:
        allowed.extend(val.get("linkContentType") or [])
    if allowed and set(PAGE_CONTENT_TYPES) - set(allowed):
        die(f"page.pageContent allows {allowed}, expected {list(PAGE_CONTENT_TYPES)}")
    print(f"Live model OK: {len(present)} types, pageContent → {allowed or list(PAGE_CONTENT_TYPES)}")


def seed_shared_media() -> tuple[str, str]:
    image_asset = ensure_asset(
        "seed-hero-image",
        title="Seed hero placeholder",
        description="Shared sample image for seeded Page Shells",
        filename="seed-hero.png",
        content_type="image/png",
        data=tiny_png(),
    )
    image_id = "seed-image-wrapper"
    upsert_entry(
        image_id,
        "imageWrapper",
        {
            "internalName": loc("Seed / shared hero image"),
            "image": link_asset(image_asset),
            "altText": loc("Philadelphia commercial building exterior"),
            "caption": loc("Sample media for seeded pages"),
        },
    )

    pdf_cp = ensure_asset(
        "seed-pdf-cp-specimen",
        title="Commercial Property Specimen Form",
        description="Sample CP special-form wording for search demos",
        filename="acme-cp-00-10-specimen.pdf",
        content_type="application/pdf",
        data=simple_pdf(
            "ACME Commercial Property Specimen CP 00 10",
            [
                "This specimen describes building, business personal property, and business income on special form.",
                "Underwriting uses COPE: construction class, occupancy, protection class, and exposure. Storm water damage from a failed roof drain is typically a covered cause of loss, subject to the water backup endorsement.",
                "Do not treat this PDF as a issued policy. Producers should attach the actual form edition when submitting a commercial property account.",
            ],
        ),
    )
    pdf_wc = ensure_asset(
        "seed-pdf-wc-manual",
        title="Workers Compensation Employer Manual Excerpt",
        description="Sample WC class-code and return-to-work language",
        filename="acme-wc-employer-manual.pdf",
        content_type="application/pdf",
        data=simple_pdf(
            "ACME Workers Compensation Employer Manual (excerpt)",
            [
                "Statutory workers compensation and employers liability are rated with payroll by class code and the current experience modification worksheet.",
                "Submit four years of loss runs. Highlight any return-to-work program; it changes the claim story the underwriter and the search index should both see.",
                "This excerpt exists so policy PDFs in Contentful (fileWrapper / assetList) extract like Open Crawler binary URLs, without crawling the Next.js site.",
            ],
        ),
    )
    file_cp = "seed-file-cp-specimen"
    file_wc = "seed-file-wc-manual"
    upsert_entry(
        file_cp,
        "fileWrapper",
        {
            "internalName": loc("File / CP specimen PDF"),
            "file": link_asset(pdf_cp),
            "title": loc("Commercial Property Specimen Form (CP 00 10)"),
        },
    )
    upsert_entry(
        file_wc,
        "fileWrapper",
        {
            "internalName": loc("File / WC employer manual PDF"),
            "file": link_asset(pdf_wc),
            "title": loc("Workers Compensation Employer Manual Excerpt"),
        },
    )
    forms_list_id = "seed-forms-list"
    upsert_entry(
        forms_list_id,
        "assetList",
        {
            "internalName": loc("File list / policy specimens"),
            "title": loc("Policy form PDFs"),
            "description": loc(
                "Specimen commercial property and workers compensation forms for producers."
            ),
            "files": link_list([file_cp, file_wc]),
        },
    )
    return image_id, forms_list_id


def seed_pages() -> None:
    image_id, forms_list_id = seed_shared_media()

    pages = [
        {
            "slug": "auto-policy-coverage-basics",
            "nav": "Auto coverage",
            "content_type": "articlePage",
            "seo_title": "Auto Policy Coverage Basics | ACME",
            "seo_desc": (
                "Liability, collision, and comprehensive coverage explained for personal auto "
                "policyholders comparing limits, deductibles, and typical exclusions."
            ),
            "article": {
                "title": "Auto Policy Coverage Basics",
                "summary": (
                    "Liability, collision, and comprehensive explained for personal auto, "
                    "including bodily injury limits and how deductibles apply after a crash."
                ),
                "author": "Alex Rivera",
                "type": "Blog",
                "publishDate": "2026-03-12T12:00:00.000Z",
                "tags": ["Product", "Risk Management"],
                "body": [
                    "Policyholders often confuse liability limits with collision deductibles.",
                    "Bodily injury and property damage liability pay others when you are at fault. Collision repairs your vehicle after a crash, subject to the deductible.",
                    "Comprehensive covers non-collision events such as theft, hail, and storm water damage to a parked car. Review stacked versus unstacked uninsured motorist limits with your agent.",
                ],
            },
        },
        {
            "slug": "homeowners-storm-damage-guide",
            "nav": "Storm damage guide",
            "content_type": "articlePage",
            "seo_title": "Homeowners Storm Damage Guide | ACME",
            "seo_desc": (
                "What to do after a pipe burst, windstorm, or flood-like water in the house, "
                "including first notice of loss, temporary repairs, and coverage questions."
            ),
            "article": {
                "title": "What To Do After Storm Water Damage",
                "summary": (
                    "A homeowner checklist after wind-driven rain, a pipe burst, or water in the "
                    "basement: safety, photos, temporary repairs, and when to call claims."
                ),
                "author": "Jordan Hale",
                "type": "Blog",
                "publishDate": "2026-04-02T12:00:00.000Z",
                "tags": ["Risk Management"],
                "body": [
                    "After storm water damage in a house, stop further loss if it is safe: shut off water, move belongings, and photograph rooms before cleanup.",
                    "Homeowners policies typically cover sudden pipe bursts and wind-driven rain through a damaged roof. Flood from rising groundwater is usually a separate flood policy.",
                    "Call the claims line for first notice of loss, keep receipts for temporary repairs, and do not discard damaged items until the adjuster confirms.",
                ],
            },
        },
        {
            "slug": "philadelphia-claims-news",
            "nav": "Claims news",
            "content_type": "articlePage",
            "seo_title": "Philadelphia Storm Claims Update | ACME",
            "seo_desc": (
                "Regional claims update for Philadelphia producers and policyholders after "
                "severe weather, including CAT response hours and document upload guidance."
            ),
            "article": {
                "title": "Philadelphia Storm Claims Update",
                "summary": (
                    "CAT response hours, walk-in support at the Philadelphia office, and how "
                    "producers should submit first notice of loss after the March windstorm."
                ),
                "author": "Taylor Nguyen",
                "type": "News",
                "publishDate": "2026-03-22T12:00:00.000Z",
                "tags": ["News", "Community"],
                "body": [
                    "The Philadelphia office is extending claims walk-in hours after the March windstorm.",
                    "Producers should file FNOL online, attach photos, and note any business interruption exposure on commercial property accounts.",
                ],
            },
        },
        {
            "slug": "commercial-property-product",
            "nav": "Commercial property",
            "content_type": "productDetailPage",
            "seo_title": "Commercial Property Coverage | ACME",
            "seo_desc": (
                "Product details for commercial property coverage including COPE, construction "
                "class, protection class, occupancy, and business interruption worksheets."
            ),
            "asset_list": True,
            "product": {
                "headline": "Commercial Property Coverage",
                "sub": "Buildings, contents, and business interruption for main street and middle-market risks.",
                "pageTitle": "Commercial Property",
                "intro": (
                    "Brokers placing commercial property need construction class, protection class, "
                    "occupancy, and neighboring exposures before submission. We underwrite COPE "
                    "and time-element worksheets on the same account."
                ),
                "online_quote": False,
                "best_selling": True,
                "body_headline": "What the form considers",
                "body": (
                    "Coverage is available for building, business personal property, and business "
                    "income. Storm water damage from a failed roof drain is typically a covered "
                    "cause of loss on special form, subject to the water backup endorsement."
                ),
            },
        },
        {
            "slug": "business-owners-policy",
            "nav": "Businessowners",
            "content_type": "productDetailPage",
            "seo_title": "Businessowners Policy | ACME",
            "seo_desc": (
                "Package property and liability for eligible small businesses, with optional "
                "cyber, hired auto, and equipment breakdown on the same BOP quote."
            ),
            "product": {
                "headline": "Businessowners Policy",
                "sub": "Property and liability packaged for eligible small commercial accounts.",
                "pageTitle": "Businessowners Policy (BOP)",
                "intro": (
                    "The BOP packages building, contents, business income, and general liability "
                    "for eligible occupancies. Use it when a standalone commercial property plus "
                    "CGL split is more work than the account needs."
                ),
                "online_quote": True,
                "best_selling": True,
                "body_headline": "Eligible classes",
                "body": (
                    "Offices, retail, and light services are in appetite. Restaurants, habitational, "
                    "and contractors generally belong on a commercial package, not the BOP."
                ),
            },
        },
        {
            "slug": "workers-compensation",
            "nav": "Workers compensation",
            "content_type": "productDetailPage",
            "seo_title": "Workers Compensation | ACME",
            "seo_desc": (
                "Statutory workers compensation and employers liability for Pennsylvania and "
                "neighboring states, with experience rating and return-to-work support."
            ),
            "product": {
                "headline": "Workers Compensation",
                "sub": "Statutory coverage and employers liability with claims advocacy.",
                "pageTitle": "Workers Compensation",
                "intro": (
                    "We write workers compensation alongside the commercial property or BOP account "
                    "so payroll, class codes, and experience mods stay with the same underwriting team."
                ),
                "online_quote": False,
                "best_selling": False,
                "body_headline": "What producers should send",
                "body": (
                    "Submit four years of loss runs, current experience mod worksheet, and payroll "
                    "by class. Highlight any return-to-work program; it affects the claim story."
                ),
            },
        },
        {
            "slug": "report-a-claim",
            "nav": "Report a claim",
            "content_type": "genericLandingPage",
            "seo_title": "Report a Claim | ACME",
            "seo_desc": (
                "File a first notice of loss, upload photos, and track claim status for auto, "
                "homeowners, and commercial property after an accident or storm."
            ),
            "landing": {
                "headline": "Report a Claim",
                "sub": "File a claim, talk to an adjuster, and upload documents in one place.",
                "pageTitle": "First notice of loss",
                "intro": (
                    "Use this page for FNOL, adjuster contact, and document upload guidance. "
                    "Have the policy number, loss date, and photos ready before you start."
                ),
                "faq": [
                    (
                        "What if there is storm water in the house?",
                        "Call the claims line, stop further damage if safe, and photograph each room. Flood versus sudden pipe burst determines which policy responds.",
                    ),
                    (
                        "How fast should I report?",
                        "Report as soon as you can. Delay can complicate liability auto claims and business interruption worksheets.",
                    ),
                ],
            },
        },
        {
            "slug": "philadelphia-office",
            "nav": "Philadelphia office",
            "content_type": "genericLandingPage",
            "parent": "report-a-claim",
            "seo_title": "Philadelphia Office | ACME",
            "seo_desc": (
                "Philadelphia regional office hours, address, agency appointments, and claims "
                "walk-in support for producers and policyholders in eastern Pennsylvania."
            ),
            "landing": {
                "headline": "Philadelphia Office",
                "sub": "Agency appointments, underwriting drop-in, and claims walk-in support.",
                "pageTitle": "Visit the Philadelphia office",
                "intro": (
                    "Regional office for agency appointments and claims walk-in support. Bring "
                    "a photo ID and your policy or claim number. Street parking is limited; use "
                    "the garage on Market Street."
                ),
                "body_headline": "Hours and services",
                "body": (
                    "Monday through Friday, 8:30 a.m. to 5:00 p.m. After a CAT event we publish "
                    "extended hours on the claims news page. Producers can schedule underwriting "
                    "meetings for commercial property and BOP submissions."
                ),
            },
        },
        {
            "slug": "umbrella-liability",
            "nav": "Umbrella liability",
            "content_type": "productDetailPage",
            "seo_title": "Commercial Umbrella Liability | ACME",
            "seo_desc": (
                "Follow-form commercial umbrella above the BOP or package, with scheduled "
                "underlying auto, CGL, and employers liability for middle-market accounts."
            ),
            "product": {
                "headline": "Commercial Umbrella",
                "sub": "Limits above the primary CGL, auto, and employers liability.",
                "pageTitle": "Commercial Umbrella Liability",
                "intro": (
                    "Use umbrella when the primary package or BOP cannot carry the limit the "
                    "contract or landlord requires. We schedule underlying auto and CGL on the same account."
                ),
                "online_quote": False,
                "best_selling": False,
                "body_headline": "Underlying requirements",
                "body": (
                    "Typical underlying is 1 million CGL and auto. Employers liability must sit "
                    "on the workers compensation policy before the umbrella will attach."
                ),
            },
        },
        {
            "slug": "cyber-liability-product",
            "nav": "Cyber liability",
            "content_type": "productDetailPage",
            "seo_title": "Cyber Liability Insurance | ACME",
            "seo_desc": (
                "First- and third-party cyber for ransomware, business email compromise, and "
                "privacy liability, with incident response and optional social engineering."
            ),
            "product": {
                "headline": "Cyber Liability",
                "sub": "Ransomware, privacy liability, and incident response for insureds.",
                "pageTitle": "Cyber Liability",
                "intro": (
                    "Cyber sits beside the BOP when a standalone endorsement is too thin. We want "
                    "MFA, backups, and a named incident-response firm on the application."
                ),
                "online_quote": True,
                "best_selling": False,
                "body_headline": "What the form covers",
                "body": (
                    "First-party ransomware, data restoration, and business interruption from a "
                    "security event. Third-party privacy liability and regulatory defense are optional."
                ),
            },
        },
        {
            "slug": "inland-marine-product",
            "nav": "Inland marine",
            "content_type": "productDetailPage",
            "seo_title": "Inland Marine Coverage | ACME",
            "seo_desc": (
                "Contractors equipment, installation floater, and goods in transit scheduled "
                "on inland marine when commercial property at a location is the wrong form."
            ),
            "product": {
                "headline": "Inland Marine",
                "sub": "Mobile equipment, installation, and transit away from the premises.",
                "pageTitle": "Inland Marine",
                "intro": (
                    "Commercial property stays at a location. Inland marine is for tools, "
                    "installation jobs, and cargo that move. Schedule the equipment list with values."
                ),
                "online_quote": False,
                "best_selling": False,
                "body_headline": "Typical schedules",
                "body": (
                    "Contractors equipment, installation floater, and motor truck cargo. Theft "
                    "from an unlocked vehicle is a common exclusion producers should explain."
                ),
            },
        },
        {
            "slug": "auto-claims-checklist",
            "nav": "Auto claims checklist",
            "content_type": "articlePage",
            "seo_title": "Auto Accident Claims Checklist | ACME",
            "seo_desc": (
                "What to photograph, who to call, and how liability limits apply after a crash, "
                "including rental reimbursement and uninsured motorist for personal auto."
            ),
            "article": {
                "title": "Auto Accident Claims Checklist",
                "summary": (
                    "A short list after a crash: safety, photos, police report, first notice of "
                    "loss, and when collision versus liability pays."
                ),
                "author": "Alex Rivera",
                "type": "Blog",
                "publishDate": "2026-05-08T12:00:00.000Z",
                "tags": ["Product", "Risk Management"],
                "body": [
                    "Move to a safe place if you can, photograph vehicles and the intersection, and exchange insurance information.",
                    "File first notice of loss the same day. Collision pays your vehicle subject to the deductible; liability pays the other party when you are at fault.",
                    "Ask about rental reimbursement and stacked uninsured motorist before you sign a repair authorization.",
                ],
            },
        },
        {
            "slug": "flood-vs-homeowners-water",
            "nav": "Flood vs homeowners",
            "content_type": "articlePage",
            "seo_title": "Flood vs Homeowners Water Damage | ACME",
            "seo_desc": (
                "Why wind-driven rain and a sudden pipe burst sit on homeowners while rising "
                "groundwater and storm surge usually need a separate flood policy."
            ),
            "article": {
                "title": "Flood Versus Homeowners Water Damage",
                "summary": (
                    "Homeowners covers sudden pipe bursts and wind-driven rain through a damaged "
                    "roof. Flood from rising water is a different policy."
                ),
                "author": "Jordan Hale",
                "type": "Blog",
                "publishDate": "2026-05-18T12:00:00.000Z",
                "tags": ["Risk Management", "Product"],
                "body": [
                    "Storm water in a house is not always a homeowners claim. Rising groundwater and storm surge are flood.",
                    "A failed roof drain or wind-driven rain after a covered opening is often special-form water damage, not flood.",
                    "If both policies might apply, report both. Do not wait for the adjuster to decide which form responds.",
                ],
            },
        },
        {
            "slug": "producer-appointments",
            "nav": "Producer appointments",
            "content_type": "genericLandingPage",
            "seo_title": "Producer Appointments | ACME",
            "seo_desc": (
                "How agencies request a commercial appointment, what loss runs to send, and "
                "where to schedule underwriting meetings for property, BOP, and umbrella."
            ),
            "landing": {
                "headline": "Producer Appointments",
                "sub": "Appointments, submissions, and underwriting office hours.",
                "pageTitle": "Work with ACME as a producer",
                "intro": (
                    "New appointments start with a book snapshot, E&O evidence, and two years of "
                    "loss runs. Commercial property and workers compensation can share a underwriter."
                ),
                "body_headline": "What to send",
                "body": (
                    "Email the agency profile, target classes, and whether you need BOP, package, "
                    "or umbrella. Philadelphia office walk-ins are for existing appointed agencies."
                ),
            },
        },
        {
            "slug": "policy-forms",
            "nav": "Policy forms",
            "content_type": "genericLandingPage",
            "seo_title": "Specimen Policy Forms | ACME",
            "seo_desc": (
                "Download specimen commercial property and workers compensation forms. These "
                "PDFs live in Contentful as file wrappers, not as crawled Next.js HTML."
            ),
            "asset_list": True,
            "landing": {
                "headline": "Policy Forms",
                "sub": "Specimen PDFs for commercial property and workers compensation.",
                "pageTitle": "Forms library",
                "intro": (
                    "Download specimen forms the same way the site renders an assetList of "
                    "fileWrapper entries. Search indexes the extracted PDF text, not the landing HTML."
                ),
                "body_headline": "How to use these files",
                "body": (
                    "These are specimens. Compare edition dates before you attach a form to a "
                    "submission. For issued policies, use the copy on the declarations page."
                ),
            },
        },
        {
            "slug": "find-an-agent",
            "nav": "Find an agent",
            "content_type": "genericLandingPage",
            "seo_title": "Find an Insurance Agent | ACME",
            "seo_desc": (
                "Find an appointed ACME agent for personal auto, homeowners, and small "
                "commercial accounts in Pennsylvania, starting with the Philadelphia office."
            ),
            "landing": {
                "headline": "Find an Agent",
                "sub": "Appointed agencies for personal and small commercial lines.",
                "pageTitle": "Talk to an appointed agent",
                "intro": (
                    "Personal auto, homeowners, and BOP quotes go through appointed agencies. "
                    "The Philadelphia office can route you if you do not already have a producer."
                ),
                "faq": [
                    (
                        "Can I buy a policy on this site?",
                        "Online quote is available on selected products such as the BOP and cyber. All other lines go through an appointed agent.",
                    ),
                    (
                        "Who handles storm water claims?",
                        "Report the claim first, then your agent can help with documents. Flood versus homeowners water damage is explained on the water-damage article.",
                    ),
                ],
            },
        },
    ]

    print("Seeding image, SEO, pageContent, and Page Shells…")
    for p in pages:
        slug = p["slug"]
        seo_id = f"seo-{slug}"[:64]
        shell_id = f"page-{slug}"[:64]
        content_id = f"content-{slug}"[:64]
        upsert_entry(
            seo_id,
            "seoMetadata",
            {
                "internalName": loc(f"Seed SEO / {slug}"),
                "title": loc(p["seo_title"]),
                "description": loc(p["seo_desc"]),
                "keywords": loc(p.get("keywords") or p["nav"]),
                "featuredImage": link_entry(image_id),
                "noindex": loc(False),
                "nofollow": loc(False),
            },
        )

        if p["content_type"] == "articlePage":
            art = p["article"]
            upsert_entry(
                content_id,
                "articlePage",
                {
                    "internalName": loc(f"Seed article / {slug}"),
                    "bannerImage": link_entry(image_id),
                    "title": loc(art["title"]),
                    "summary": rich_text(art["summary"]),
                    "publishDate": loc(art["publishDate"]),
                    "author": loc(art["author"]),
                    "tags": loc(art["tags"]),
                    "type": loc(art["type"]),
                    "body": rich_text(*art["body"]),
                },
            )
        elif p["content_type"] == "productDetailPage":
            prod = p["product"]
            hero_id = f"hero-{slug}"[:64]
            intro_id = f"intro-{slug}"[:64]
            text_id = f"text-{slug}"[:64]
            feature_id = f"feat-{slug}"[:64]
            upsert_entry(
                hero_id,
                "heroBanner",
                {
                    "internalName": loc(f"Seed hero / {slug}"),
                    "headline": loc(prod["headline"]),
                    "subHeadline": loc(prod["sub"]),
                    "media": link_entry(image_id),
                    "mediaPosition": loc("Right"),
                    "theme": loc("Tokio Blue"),
                    "height": loc("Tall"),
                },
            )
            upsert_entry(
                intro_id,
                "productDetailsIntroAndContact",
                {
                    "internalName": loc(f"Seed intro / {slug}"),
                    "pageTitle": loc(prod["pageTitle"]),
                    "pageIntro": rich_text(prod["intro"]),
                    "theme": loc("White"),
                },
            )
            upsert_entry(
                text_id,
                "textBlock",
                {
                    "internalName": loc(f"Seed text / {slug}"),
                    "headline": loc(prod["body_headline"]),
                    "bodyText": rich_text(prod["body"]),
                },
            )
            upsert_entry(
                feature_id,
                "featureBlock",
                {
                    "internalName": loc(f"Seed feature / {slug}"),
                    "textBlock": link_entry(text_id),
                    "media": link_entry(image_id),
                    "mediaAlignment": loc("right"),
                    "mediaRatio": loc("1:2"),
                    "theme": loc("White"),
                },
            )
            product_components = [feature_id]
            if p.get("asset_list"):
                product_components.append(forms_list_id)
            upsert_entry(
                content_id,
                "productDetailPage",
                {
                    "internalName": loc(f"Seed product / {slug}"),
                    "heroBanner": link_entry(hero_id),
                    "pageIntro": link_entry(intro_id),
                    "onlineQuoteAvailable": loc(prod["online_quote"]),
                    "bestSellingProduct": loc(prod["best_selling"]),
                    "pageComponents": link_list(product_components),
                },
            )
        else:
            land = p["landing"]
            hero_id = f"hero-{slug}"[:64]
            intro_id = f"intro-{slug}"[:64]
            component_ids: list[str] = []
            upsert_entry(
                hero_id,
                "heroBanner",
                {
                    "internalName": loc(f"Seed hero / {slug}"),
                    "headline": loc(land["headline"]),
                    "subHeadline": loc(land["sub"]),
                    "media": link_entry(image_id),
                    "mediaPosition": loc("Background"),
                    "theme": loc("Dark Blue"),
                    "height": loc("Short"),
                },
            )
            upsert_entry(
                intro_id,
                "productDetailsIntroAndContact",
                {
                    "internalName": loc(f"Seed intro / {slug}"),
                    "pageTitle": loc(land["pageTitle"]),
                    "pageIntro": rich_text(land["intro"]),
                    "theme": loc("Light Blue"),
                },
            )
            if land.get("faq"):
                item_ids = []
                for i, (closed, opened) in enumerate(land["faq"], start=1):
                    item_id = f"accitem-{slug}-{i}"[:64]
                    upsert_entry(
                        item_id,
                        "accordionItem",
                        {
                            "internalName": loc(f"Seed FAQ {i} / {slug}"),
                            "closedText": loc(closed[:140]),
                            "openedText": rich_text(opened),
                        },
                    )
                    item_ids.append(item_id)
                acc_id = f"acc-{slug}"[:64]
                upsert_entry(
                    acc_id,
                    "accordionSet",
                    {
                        "internalName": loc(f"Seed accordion / {slug}"),
                        "header": loc("Claims FAQ"),
                        "items": link_list(item_ids),
                    },
                )
                component_ids.append(acc_id)
            if land.get("body"):
                text_id = f"text-{slug}"[:64]
                upsert_entry(
                    text_id,
                    "textBlock",
                    {
                        "internalName": loc(f"Seed text / {slug}"),
                        "headline": loc(land["body_headline"]),
                        "bodyText": rich_text(land["body"]),
                    },
                )
                component_ids.append(text_id)
            if p.get("asset_list"):
                component_ids.append(forms_list_id)
            landing_fields = {
                "internalName": loc(f"Seed landing / {slug}"),
                "heroBanner": link_entry(hero_id),
                "pageIntro": link_entry(intro_id),
            }
            if component_ids:
                landing_fields["pageComponents"] = link_list(component_ids)
            upsert_entry(content_id, "genericLandingPage", landing_fields)

        shell_fields = {
            "internalName": loc(f"Seed page / {slug}"),
            "slug": loc(slug),
            "navigationName": loc(p["nav"]),
            "seo": link_entry(seo_id),
            "pageContent": link_entry(content_id),
        }
        if p.get("parent"):
            shell_fields["breadcrumbParent"] = link_entry(f"page-{p['parent']}"[:64])
        upsert_entry(shell_id, PAGE_TYPE, shell_fields)
        time.sleep(0.15)


def main() -> None:
    if not SPACE_ID or not CMA_TOKEN:
        die("Set CONTENTFUL_SPACE_ID and CONTENTFUL_CMA_TOKEN (see .env.example).")
    print(f"env={ENVIRONMENT} locale={LOCALE}")
    require_live_types()
    seed_pages()
    print("\nDone. GraphQL: pageCollection / slug. Next: python3 scripts/backfill.py --dry-run")
    print("Seeded slugs (16 pages + 2 policy PDFs on policy-forms / commercial-property-product):")
    print("  auto-policy-coverage-basics, homeowners-storm-damage-guide, philadelphia-claims-news")
    print("  auto-claims-checklist, flood-vs-homeowners-water")
    print("  commercial-property-product, business-owners-policy, workers-compensation")
    print("  umbrella-liability, cyber-liability-product, inland-marine-product")
    print("  report-a-claim, philadelphia-office, producer-appointments, policy-forms, find-an-agent")


if __name__ == "__main__":
    main()
