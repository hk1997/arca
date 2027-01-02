#!/usr/bin/env python3
"""Arca Document Hub CLI Migration Script.

Walks a local directory (default: ~/Documents), infers initial facets (owner, category,
tax_year, packets) from folder paths, requests short-lived presigned S3 upload URLs via
`/api/key/v1/documents/presign-upload`, uploads directly to S3 via PUT, and registers each
document via `/api/key/v1/documents/{doc_id}/register` (triggering auto-extraction into the
Verify Queue).

Usage:
  export ARCA_API_KEY="arca_..."
  python3 scripts/migrate_documents.py --root ~/Documents --dry-run
  python3 scripts/migrate_documents.py --root ~/Documents --skip-existing
"""

from __future__ import annotations

import argparse
import mimetypes
import os
import re
import sys
from pathlib import Path
from typing import Any

import httpx

DEFAULT_API_URL = "https://arca.hardikkhandelwal.com/api/key/v1"
MAX_FILE_BYTES = 25 * 1024 * 1024
ALLOWED_EXTENSIONS = {
    ".pdf",
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".gif",
    ".heic",
    ".heif",
    ".txt",
    ".csv",
    ".doc",
    ".docx",
    ".xls",
    ".xlsx",
}

_OWNER_PATTERNS: list[tuple[str, tuple[str, ...]]] = [
    ("Hardik", ("hardik",)),
    ("Saumya", ("saumya",)),
    ("Ram Khandelwal", ("ram", "papa", "dad", "father")),
    ("Anuradha Khandelwal", ("anuradha", "mom", "mum", "mother", "mummy")),
    ("Mataji", ("mataji", "dadi", "nani", "grandma")),
    ("Household", ("household", "family", "joint", "home")),
]

_WORD_RE = re.compile(r"[a-z0-9]+")
_FY_RE = re.compile(
    r"(?<![a-z0-9])fy[\s_-]*((?:20)?\d{2})[\s_-]*(\d{2,4})(?![a-z0-9])",
    re.IGNORECASE,
)
_YEAR_SPAN_RE = re.compile(r"(?<![a-z0-9])(20\d{2})[\s_-](\d{2})(?![a-z0-9])")


def infer_local_facets(rel_path: str) -> dict[str, Any]:
    """Infer owner, category, tax_year, and packets from a relative folder path."""
    lowered = rel_path.lower()
    tokens = set(_WORD_RE.findall(lowered))

    owner = "Household"
    for preset, aliases in _OWNER_PATTERNS:
        if any(a in tokens for a in aliases):
            owner = preset
            break

    category = "Other"
    if tokens & {"car", "vehicle", "sonet", "kia", "mot", "dvla", "v5c", "motor", "rc"}:
        category = "Vehicles"
    elif tokens & {"visa", "evisa", "brp", "ilr", "immigration", "cos"}:
        category = "Immigration & Visas"
    elif tokens & {"itr", "tax", "p60", "p45", "hmrc", "form16", "sa302", "26as"}:
        category = "Tax & ITR"
    elif tokens & {"passport", "pan", "aadhaar", "aadhar", "driving", "licence", "license", "ni"}:
        category = "Identity & Cards"
    elif tokens & {"offer", "payslip", "salary", "employment", "contract"}:
        category = "Employment"
    elif tokens & {"health", "medical", "blood", "lab", "hospital", "insurance", "ecard"}:
        category = "Health"
    elif tokens & {"rent", "tenancy", "lease", "council", "utility", "bill", "mortgage", "e65"}:
        category = "Housing & Bills"
    elif tokens & {"degree", "diploma", "transcript", "university", "ielts", "education"}:
        category = "Education"

    tax_year = "Evergreen"
    fy_m = _FY_RE.search(rel_path)
    if fy_m:
        y1_raw, y2_raw = fy_m.group(1), fy_m.group(2)
        y1 = f"20{y1_raw}" if len(y1_raw) == 2 else y1_raw
        tax_year = f"FY {y1}-{y2_raw[-2:]}"
    else:
        span_m = _YEAR_SPAN_RE.search(rel_path)
        if span_m:
            y1, y2 = span_m.group(1), span_m.group(2)
            tax_year = f"FY {y1}-{y2}" if category == "Tax & ITR" else f"{y1}-{y2}"

    packets: list[str] = []
    if category == "Tax & ITR" and tax_year != "Evergreen":
        packets.append(f"ITR {tax_year.replace('FY ', '')}")
    if "ilr" in tokens:
        packets.append("ILR 2028 Pack")

    return {
        "owner": owner,
        "category": category,
        "tax_year": tax_year,
        "packets": packets,
    }


def guess_mime(path: Path) -> str:
    guessed, _ = mimetypes.guess_type(path.name)
    if guessed:
        return guessed
    ext = path.suffix.lower()
    if ext == ".pdf":
        return "application/pdf"
    if ext in {".heic", ".heif"}:
        return f"image/{ext[1:]}"
    return "application/octet-stream"


def iter_candidate_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if any(part.startswith(".") for part in path.relative_to(root).parts):
            continue
        if path.suffix.lower() not in ALLOWED_EXTENSIONS:
            continue
        size = path.stat().st_size
        if size == 0 or size > MAX_FILE_BYTES:
            continue
        files.append(path)
    return files


def fetch_existing_source_paths(
    client: httpx.Client, api_base: str, headers: dict[str, str]
) -> set[str]:
    resp = client.get(
        f"{api_base}/documents",
        headers=headers,
        params={"include_expired": "true", "include_archived": "true", "limit": 200},
    )
    resp.raise_for_status()
    data = resp.json()
    return {
        str(item.get("source_path") or "").strip()
        for item in (data.get("items") or [])
        if item.get("source_path")
    }


def migrate_file(
    *,
    client: httpx.Client,
    api_base: str,
    headers: dict[str, str],
    file_path: Path,
    rel_path: str,
    auto_extract: bool,
    sensitivity: str,
) -> dict[str, Any]:
    mime_type = guess_mime(file_path)
    raw_bytes = file_path.read_bytes()
    hints = infer_local_facets(rel_path)

    presign_resp = client.post(
        f"{api_base}/documents/presign-upload",
        headers=headers,
        json={
            "filename": file_path.name,
            "mime_type": mime_type,
            "size_bytes": len(raw_bytes),
        },
    )
    presign_resp.raise_for_status()
    presign = presign_resp.json()
    doc_id = presign["doc_id"]
    upload = presign["upload"]

    put_resp = client.put(
        upload["url"],
        content=raw_bytes,
        headers=upload.get("headers") or {"Content-Type": mime_type},
        timeout=60.0,
    )
    put_resp.raise_for_status()

    reg_resp = client.post(
        f"{api_base}/documents/{doc_id}/register",
        headers=headers,
        json={
            "s3_key": presign["s3_key"],
            "filename": presign["filename"],
            "mime_type": presign["mime_type"],
            "size_bytes": len(raw_bytes),
            "owner": hints["owner"],
            "category": hints["category"],
            "tax_year": hints["tax_year"],
            "packets": hints["packets"],
            "source_path": rel_path,
            "sensitivity": sensitivity,
            "auto_extract": auto_extract,
            "verified": False,
        },
        timeout=45.0,
    )
    reg_resp.raise_for_status()
    return reg_resp.json()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Migrate local documents into Arca Document Hub")
    parser.add_argument(
        "--root",
        default="~/Documents",
        help="Root directory to walk (default: ~/Documents)",
    )
    parser.add_argument(
        "--api-url",
        default=os.environ.get("ARCA_API_URL", DEFAULT_API_URL),
        help="Arca API key base URL (default: $ARCA_API_URL)",
    )
    parser.add_argument(
        "--sensitivity",
        choices=["mcp_readable", "mcp_masked", "vault_only"],
        default="mcp_readable",
        help="Default MCP sensitivity tier (default: mcp_readable)",
    )
    parser.add_argument(
        "--no-extract",
        action="store_true",
        help="Skip server-side auto-extraction during registration",
    )
    parser.add_argument(
        "--skip-existing",
        action="store_true",
        help="Skip files whose relative source_path is already indexed in Arca",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Optional max number of files to upload (0 = unlimited)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print inferred facets without uploading or making network calls",
    )
    args = parser.parse_args(argv)

    root = Path(args.root).expanduser().resolve()
    if not root.is_dir():
        print(f"Error: root directory not found: {root}", file=sys.stderr)
        return 1

    candidates = iter_candidate_files(root)
    if args.limit > 0:
        candidates = candidates[: args.limit]

    print(f"Found {len(candidates)} candidate document(s) under {root}")
    if args.dry_run:
        for fp in candidates:
            rel = fp.relative_to(root).as_posix()
            hints = infer_local_facets(rel)
            print(
                f"[DRY-RUN] {rel} -> owner={hints['owner']} | category={hints['category']} | "
                f"year={hints['tax_year']} | packets={hints['packets']}"
            )
        return 0

    api_key = os.environ.get("ARCA_API_KEY", "").strip()
    if not api_key:
        print("Error: ARCA_API_KEY environment variable is required.", file=sys.stderr)
        return 1

    api_base = args.api_url.rstrip("/")
    headers = {"X-API-Key": api_key, "User-Agent": "ArcaDocMigrator/0.1"}

    uploaded = 0
    skipped = 0
    failed = 0

    with httpx.Client(timeout=30.0) as client:
        existing_paths: set[str] = set()
        if args.skip_existing:
            existing_paths = fetch_existing_source_paths(client, api_base, headers)

        for fp in candidates:
            rel = fp.relative_to(root).as_posix()
            if args.skip_existing and rel in existing_paths:
                skipped += 1
                print(f"[SKIP] {rel}")
                continue
            try:
                doc = migrate_file(
                    client=client,
                    api_base=api_base,
                    headers=headers,
                    file_path=fp,
                    rel_path=rel,
                    auto_extract=not args.no_extract,
                    sensitivity=args.sensitivity,
                )
                uploaded += 1
                print(
                    f"[OK] {rel} -> {doc['id']} ({doc['owner']} / {doc['category']} / "
                    f"status={doc.get('extraction_status')})"
                )
            except Exception as exc:
                failed += 1
                print(f"[FAIL] {rel}: {exc}", file=sys.stderr)

    print(f"Migration complete: uploaded={uploaded}, skipped={skipped}, failed={failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
