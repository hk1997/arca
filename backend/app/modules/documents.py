"""Arca Document Hub: S3-backed, facts-first family document index with BM25 search & expiry radar.

Stores document metadata in Arca's single-table DynamoDB under `pk = HH#{household_id}`,
`sk = DOC#{doc_id}` and binaries in the private `ArcaMediaBucket` at
`docs/{household_id}/{doc_id}/{filename}` with short-lived presigned upload/download URLs.
"""

from __future__ import annotations

import json
import math
import re
import uuid
from datetime import UTC, date, datetime
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile

from app.config import get_settings
from app.db import delete_item, get_item, put_item, query_prefix
from app.deps import AuthContext, get_auth_context
from app.models import (
    DocumentExtractorConfigUpdate,
    DocumentExtractRequest,
    DocumentPatch,
    DocumentPresignRequest,
    DocumentRegisterRequest,
    utc_now_iso,
)
from app.services.doc_extractor import (
    CATEGORY_PRESETS,
    OWNER_PRESETS,
    PARENTS_OWNERS,
    build_arca_ui_url,
    clean_str_list,
    extract_document_metadata,
    normalize_category,
    project_doc_for_mcp,
    sanitize_facts,
)
from app.services.media import (
    MAX_DOC_MULTIPART_BYTES,
    PRESIGN_TTL_SECONDS,
    build_doc_s3_key,
    delete_media_object,
    get_s3_object_bytes,
    head_s3_object,
    is_allowed_mime,
    presign_media_url,
    presign_upload_url,
    upload_doc_bytes,
)

router = APIRouter(prefix="/api/v1", tags=["documents"])

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_PARENTS_OWNER_SET = {p.lower() for p in PARENTS_OWNERS} | {"parents"}


def _require_browser_session(request: Request) -> None:
    """Extractor API credentials are strictly browser-session only (API keys blocked)."""
    msg = "Document extractor settings require browser sign-in (API keys blocked)."
    if request.scope.get("arca_api_key_route") or request.headers.get("x-api-key"):
        raise HTTPException(status_code=403, detail=msg)
    auth_hdr = (request.headers.get("authorization") or "").strip()
    if auth_hdr.lower().startswith("bearer arca_"):
        raise HTTPException(status_code=403, detail=msg)


def _mask_secret(raw: str) -> str:
    if not raw:
        return ""
    if len(raw) <= 8:
        return "•" * len(raw)
    return f"{raw[:4]}…{raw[-4:]}"


def _get_extractor_credentials(ctx: AuthContext) -> tuple[str, str, bool]:
    """Return `(gemini_api_key, gemini_model, enabled)` from household config or env settings."""
    settings = get_settings()
    cfg = get_item(f"HH#{ctx.household_id}", "DOC_EXTRACTOR#CONFIG")
    enabled = True
    key = ""
    model = settings.gemini_extract_model or "gemini-2.5-flash"
    if cfg:
        enabled = bool(cfg.get("enabled", True))
        key = str(cfg.get("gemini_api_key") or "").strip()
        if cfg.get("gemini_model"):
            model = str(cfg["gemini_model"]).strip()
    if not key and settings.gemini_api_key:
        key = settings.gemini_api_key.strip()
    return (key if enabled else ""), model, enabled


def days_until_expiry(expiry_date: str | None, *, today: date | None = None) -> int | None:
    if not expiry_date:
        return None
    ref = today or datetime.now(UTC).date()
    try:
        exp = date.fromisoformat(str(expiry_date)[:10])
    except ValueError:
        return None
    return (exp - ref).days


def compute_lifecycle(doc: dict[str, Any], *, today: date | None = None) -> str:
    if str(doc.get("lifecycle") or "") == "archived":
        return "archived"
    days = days_until_expiry(doc.get("expiry_date"), today=today)
    if days is None:
        return "active"
    if days < 0:
        return "expired"
    if days <= 90:
        return "expiring_soon"
    return "active"


def _hydrate_doc(
    raw: dict[str, Any],
    *,
    include_urls: bool = True,
    today: date | None = None,
) -> dict[str, Any]:
    doc = dict(raw)
    doc.pop("pk", None)
    doc.pop("sk", None)
    doc["lifecycle"] = compute_lifecycle(doc, today=today)
    doc["days_remaining"] = days_until_expiry(doc.get("expiry_date"), today=today)
    doc["packets"] = list(doc.get("packets") or [])
    doc["facts"] = dict(doc.get("facts") or {}) if isinstance(doc.get("facts"), dict) else {}
    doc["search_keywords"] = list(doc.get("search_keywords") or [])
    doc["sensitivity"] = str(doc.get("sensitivity") or "mcp_readable")
    doc["pinned_wallet"] = bool(doc.get("pinned_wallet", False))
    doc["verified"] = bool(doc.get("verified", False))
    if include_urls:
        s3_key = str(doc.get("s3_key") or "")
        fname = str(doc.get("filename") or "") or None
        if s3_key:
            doc["preview_url"] = presign_media_url(
                s3_key, expires_in=PRESIGN_TTL_SECONDS, download=False, filename=fname
            )
            doc["download_url"] = presign_media_url(
                s3_key, expires_in=PRESIGN_TTL_SECONDS, download=True, filename=fname
            )
        else:
            doc["preview_url"] = None
            doc["download_url"] = None
    return doc


def _stem_token(tok: str) -> str:
    if len(tok) <= 3:
        return tok
    for suffix in ("ings", "ing", "ied", "ies", "ed", "es", "s"):
        if tok.endswith(suffix) and len(tok) - len(suffix) >= 3:
            return tok[: -len(suffix)]
    return tok


def _tokenize(text: str) -> list[str]:
    return [_stem_token(t) for t in _TOKEN_RE.findall(text.lower())]


def _extract_doc_search_fields(doc: dict[str, Any]) -> dict[str, list[str]]:
    facts = doc.get("facts") if isinstance(doc.get("facts"), dict) else {}
    facts_text = " ".join(f"{k} {v}" for k, v in facts.items())
    meta_text = " ".join(
        [
            str(doc.get("issuer") or ""),
            str(doc.get("owner") or ""),
            str(doc.get("category") or ""),
            str(doc.get("tax_year") or ""),
            " ".join(str(p) for p in (doc.get("packets") or [])),
            str(doc.get("filename") or ""),
        ]
    )
    return {
        "keywords": _tokenize(" ".join(str(k) for k in (doc.get("search_keywords") or []))),
        "facts": _tokenize(facts_text),
        "title": _tokenize(str(doc.get("title") or "")),
        "meta": _tokenize(meta_text),
        "summary": _tokenize(str(doc.get("summary") or "")),
    }


def _rank_documents(docs: list[dict[str, Any]], query: str) -> list[dict[str, Any]]:
    q_clean = query.strip().lower()
    q_tokens = _tokenize(q_clean)
    if not q_tokens:
        return docs

    field_weights = {
        "keywords": 3.5,
        "facts": 3.2,
        "title": 3.0,
        "meta": 2.2,
        "summary": 1.0,
    }
    tokenized = [_extract_doc_search_fields(d) for d in docs]
    n_docs = max(len(docs), 1)

    df: dict[str, int] = {}
    for fields in tokenized:
        uniq = set()
        for toks in fields.values():
            uniq.update(toks)
        for tok in uniq:
            df[tok] = df.get(tok, 0) + 1

    avg_lens = {
        fname: max(1.0, sum(len(f[fname]) for f in tokenized) / n_docs)
        for fname in field_weights
    }

    k1 = 1.5
    b = 0.75
    scored: list[tuple[float, dict[str, Any]]] = []
    for doc, fields in zip(docs, tokenized, strict=True):
        score = 0.0
        for qt in set(q_tokens):
            idf = math.log(1.0 + (n_docs - df.get(qt, 0) + 0.5) / (df.get(qt, 0) + 0.5))
            for fname, weight in field_weights.items():
                toks = fields[fname]
                if not toks:
                    continue
                tf = toks.count(qt)
                if tf > 0:
                    dl = len(toks)
                    score += weight * idf * (
                        (tf * (k1 + 1.0)) / (tf + k1 * (1.0 - b + b * dl / avg_lens[fname]))
                    )
                elif len(qt) >= 3 and any(t.startswith(qt) or qt in t for t in toks):
                    score += weight * idf * 0.45

        # Exact phrase/substring boost for IDs, policy numbers, titles & synonym keywords
        title_l = str(doc.get("title") or "").lower()
        kw_l = " ".join(str(k).lower() for k in (doc.get("search_keywords") or []))
        facts_l = " ".join(
            f"{str(k).lower()} {str(v).lower()}"
            for k, v in (doc.get("facts") or {}).items()
        )
        if q_clean in title_l:
            score += 4.0
        if q_clean in kw_l:
            score += 3.5
        if q_clean in facts_l:
            score += 3.5

        if score > 0:
            scored.append((score, doc))

    scored.sort(
        key=lambda pair: (
            pair[0],
            bool(pair[1].get("pinned_wallet", False)),
            str(pair[1].get("updated_at") or ""),
        ),
        reverse=True,
    )
    return [d for _, d in scored]


def _matches_owner(doc_owner: str, req_owner: str) -> bool:
    req = req_owner.strip().lower()
    if not req or req == "all":
        return True
    actual = doc_owner.strip().lower()
    if req == "parents":
        return actual in _PARENTS_OWNER_SET
    return actual == req


def _filter_documents(
    docs: list[dict[str, Any]],
    *,
    owner: str | None = None,
    category: str | None = None,
    tax_year: str | None = None,
    packet: str | None = None,
    lifecycle: str | None = None,
    verified: bool | None = None,
    pinned_wallet: bool | None = None,
    include_expired: bool = True,
    include_archived: bool = False,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for doc in docs:
        lc = str(doc.get("lifecycle") or "active")
        if not include_archived and lifecycle != "archived" and lc == "archived":
            continue
        if not include_expired and lifecycle != "expired" and lc == "expired":
            continue
        if owner and not _matches_owner(str(doc.get("owner") or ""), owner):
            continue
        if category and str(doc.get("category") or "").strip().lower() != category.strip().lower():
            continue
        if tax_year and str(doc.get("tax_year") or "").strip().lower() != tax_year.strip().lower():
            continue
        if packet:
            pkts = {str(p).strip().lower() for p in (doc.get("packets") or [])}
            if packet.strip().lower() not in pkts:
                continue
        if lifecycle and lc != lifecycle:
            continue
        if verified is not None and bool(doc.get("verified", False)) != verified:
            continue
        if pinned_wallet is not None and bool(doc.get("pinned_wallet", False)) != pinned_wallet:
            continue
        out.append(doc)
    return out


def _compute_facet_counts(docs: list[dict[str, Any]]) -> dict[str, Any]:
    non_archived = [d for d in docs if str(d.get("lifecycle") or "active") != "archived"]
    categories: dict[str, int] = {c: 0 for c in CATEGORY_PRESETS}
    packets: dict[str, int] = {}
    owners: dict[str, int] = {}
    unverified_count = 0
    expiring_count = 0
    expired_count = 0

    for d in non_archived:
        cat = str(d.get("category") or "Other")
        categories[cat] = categories.get(cat, 0) + 1
        own = str(d.get("owner") or "Household")
        owners[own] = owners.get(own, 0) + 1
        for p in d.get("packets") or []:
            ps = str(p).strip()
            if ps:
                packets[ps] = packets.get(ps, 0) + 1
        if not d.get("verified", False):
            unverified_count += 1
        lc = str(d.get("lifecycle") or "active")
        if lc == "expiring_soon":
            expiring_count += 1
        elif lc == "expired":
            expired_count += 1

    sorted_packets = dict(sorted(packets.items(), key=lambda x: (-x[1], x[0].lower())))
    return {
        "total": len(non_archived),
        "categories": categories,
        "packets": sorted_packets,
        "owners": owners,
        "unverified_count": unverified_count,
        "expiring_count": expiring_count,
        "expired_count": expired_count,
    }


def _load_household_docs(
    ctx: AuthContext,
    *,
    include_urls: bool = False,
    today: date | None = None,
) -> list[dict[str, Any]]:
    raw = query_prefix(f"HH#{ctx.household_id}", "DOC#")
    return [_hydrate_doc(item, include_urls=include_urls, today=today) for item in raw]


# ── Shared In-Process Helpers (used by MCP & Second Brain Briefing) ──────────


def get_expiring_documents_summary(
    ctx: AuthContext,
    *,
    days: int = 90,
    owner: str | None = None,
    public_base: str = "",
) -> dict[str, Any]:
    """Return active documents expiring within `days` (or already expired), metadata-only."""
    clamped_days = max(1, min(int(days), 730))
    today = datetime.now(UTC).date()
    docs = _load_household_docs(ctx, include_urls=False, today=today)
    base = public_base or get_settings().public_base_url

    alerts: list[dict[str, Any]] = []
    expired_count = 0
    within_30d_count = 0
    within_90d_count = 0

    for doc in docs:
        if doc["lifecycle"] == "archived":
            continue
        if owner and not _matches_owner(str(doc.get("owner") or ""), owner):
            continue
        rem = doc.get("days_remaining")
        if rem is None or rem > clamped_days:
            continue
        if rem < 0:
            urgency = "expired"
            expired_count += 1
        elif rem <= 30:
            urgency = "critical"
            within_30d_count += 1
            within_90d_count += 1
        elif rem <= 90:
            urgency = "soon"
            within_90d_count += 1
        else:
            urgency = "upcoming"

        alerts.append(
            {
                "id": doc["id"],
                "title": doc["title"],
                "owner": doc["owner"],
                "category": doc["category"],
                "tax_year": doc["tax_year"],
                "issuer": (
                    "" if doc["sensitivity"] == "vault_only" else str(doc.get("issuer") or "")
                ),
                "expiry_date": doc["expiry_date"],
                "days_remaining": rem,
                "lifecycle": doc["lifecycle"],
                "urgency": urgency,
                "sensitivity": doc["sensitivity"],
                "verified": doc["verified"],
                "arca_ui_url": build_arca_ui_url(str(doc["id"]), base),
            }
        )

    alerts.sort(key=lambda x: (x["days_remaining"], str(x["title"]).lower()))
    return {
        "days": clamped_days,
        "today": today.isoformat(),
        "count": len(alerts),
        "expired_count": expired_count,
        "within_30d_count": within_30d_count,
        "within_90d_count": within_90d_count,
        "items": alerts,
    }


def get_expiring_briefing_summary(
    ctx: AuthContext,
    *,
    days: int = 90,
    public_base: str = "",
) -> dict[str, Any]:
    """Compact expiry alert summary folded into `brain_briefing` and `get_daily_snapshot`."""
    full = get_expiring_documents_summary(ctx, days=days, public_base=public_base)
    return {
        "days": full["days"],
        "count": full["count"],
        "expired_count": full["expired_count"],
        "within_30d_count": full["within_30d_count"],
        "within_90d_count": full["within_90d_count"],
        "highlights": full["items"][:5],
    }


def search_documents_for_mcp(
    ctx: AuthContext,
    *,
    query: str = "",
    owner: str | None = None,
    category: str | None = None,
    tax_year: str | None = None,
    packet: str | None = None,
    include_expired: bool = False,
    limit: int = 20,
    public_base: str = "",
) -> dict[str, Any]:
    """Ranked BM25 + facet filter for MCP `docs_search`, enforcing sensitivity server-side."""
    docs = _load_household_docs(ctx, include_urls=False)
    filtered = _filter_documents(
        docs,
        owner=owner,
        category=category,
        tax_year=tax_year,
        packet=packet,
        include_expired=include_expired,
        include_archived=False,
    )
    if query.strip():
        ranked = _rank_documents(filtered, query)
    else:
        ranked = sorted(
            filtered,
            key=lambda d: (bool(d.get("pinned_wallet", False)), str(d.get("updated_at") or "")),
            reverse=True,
        )
    capped = max(1, min(int(limit), 50))
    base = public_base or get_settings().public_base_url
    projected = [
        project_doc_for_mcp(d, public_base=base, include_urls=False) for d in ranked[:capped]
    ]
    return {
        "query": query,
        "count": len(ranked),
        "returned": len(projected),
        "items": projected,
    }


def get_brief_for_mcp(
    ctx: AuthContext,
    *,
    owner: str | None = None,
    packet: str | None = None,
    topic: str | None = None,
    include_expired: bool = False,
    public_base: str = "",
) -> dict[str, Any]:
    """1-call aggregated dossier across matching documents with facts & 15-min S3 presigned URLs."""
    docs = _load_household_docs(ctx, include_urls=False)
    filtered = _filter_documents(
        docs,
        owner=owner,
        packet=packet,
        include_expired=include_expired,
        include_archived=False,
    )
    if topic and topic.strip():
        matched = _rank_documents(filtered, topic)
    else:
        matched = sorted(
            filtered,
            key=lambda d: (bool(d.get("pinned_wallet", False)), str(d.get("updated_at") or "")),
            reverse=True,
        )

    base = public_base or get_settings().public_base_url
    hydrated_top: list[dict[str, Any]] = []
    aggregated_facts: dict[str, Any] = {}
    expiring_alerts: list[dict[str, Any]] = []

    for doc in matched[:30]:
        doc_copy = dict(doc)
        # Only presign S3 URLs for mcp_readable documents so sensitive docs never expose links
        if doc_copy.get("sensitivity") == "mcp_readable" and doc_copy.get("s3_key"):
            fname = str(doc_copy.get("filename") or "") or None
            doc_copy["preview_url"] = presign_media_url(
                str(doc_copy["s3_key"]),
                expires_in=PRESIGN_TTL_SECONDS,
                download=False,
                filename=fname,
            )
            doc_copy["download_url"] = presign_media_url(
                str(doc_copy["s3_key"]),
                expires_in=PRESIGN_TTL_SECONDS,
                download=True,
                filename=fname,
            )
        projected = project_doc_for_mcp(doc_copy, public_base=base, include_urls=True)
        hydrated_top.append(projected)

        if projected.get("facts"):
            doc_key = f"{projected['owner']} · {projected['title']}"
            aggregated_facts[doc_key] = projected["facts"]

        rem = projected.get("days_remaining")
        if rem is not None and rem <= 90:
            expiring_alerts.append(
                {
                    "id": projected["id"],
                    "title": projected["title"],
                    "owner": projected["owner"],
                    "expiry_date": projected["expiry_date"],
                    "days_remaining": rem,
                }
            )

    return {
        "filters": {
            "owner": owner,
            "packet": packet,
            "topic": topic,
            "include_expired": include_expired,
        },
        "presign_ttl_seconds": PRESIGN_TTL_SECONDS,
        "count": len(hydrated_top),
        "aggregated_facts": aggregated_facts,
        "expiring_alerts": expiring_alerts,
        "documents": hydrated_top,
    }


# ── REST Endpoints ────────────────────────────────────────────────────────────


@router.post("/documents/presign-upload")
def presign_document_upload(
    payload: DocumentPresignRequest,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Allocate a doc_id & S3 key and return a 10-min presigned PUT URL for CLI/migration."""
    clean_mime = payload.mime_type.split(";", 1)[0].strip().lower()
    if not is_allowed_mime(clean_mime):
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported document MIME type: {clean_mime}",
        )
    doc_id = f"doc_{uuid.uuid4().hex[:10]}"
    s3_key, safe_name = build_doc_s3_key(ctx.household_id, doc_id, payload.filename, clean_mime)
    try:
        presigned = presign_upload_url(s3_key, content_type=clean_mime)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "doc_id": doc_id,
        "s3_key": s3_key,
        "filename": safe_name,
        "mime_type": clean_mime,
        "upload": presigned,
    }


@router.post("/documents/{doc_id}/register")
def register_document(
    doc_id: str,
    payload: DocumentRegisterRequest,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Verify uploaded S3 object, run auto-extraction, and save DOC#{doc_id} into Verify Queue."""
    expected_prefix = f"docs/{ctx.household_id}/{doc_id}/"
    if not payload.s3_key.startswith(expected_prefix):
        raise HTTPException(
            status_code=403,
            detail="s3_key does not match authorized household/document prefix",
        )

    head = head_s3_object(payload.s3_key)
    if head is None:
        raise HTTPException(
            status_code=404,
            detail="Uploaded S3 object not found; upload to presigned URL before registering",
        )

    size_bytes = head["size_bytes"] or (payload.size_bytes or 0)
    mime_type = (
        payload.mime_type.split(";", 1)[0].strip().lower()
        if payload.mime_type
        else head["mime_type"]
    )
    if not is_allowed_mime(mime_type):
        raise HTTPException(status_code=400, detail=f"Unsupported MIME type: {mime_type}")

    extracted: dict[str, Any] = {
        "title": payload.filename.rsplit(".", 1)[0],
        "owner": "Household",
        "category": "Other",
        "tax_year": "Evergreen",
        "issuer": "",
        "issue_date": None,
        "expiry_date": None,
        "packets": [],
        "facts": {},
        "summary": "",
        "search_keywords": [],
        "extraction_status": "manual",
        "extraction_provider": "manual",
        "extraction_error": "",
    }
    if payload.auto_extract:
        raw_bytes = get_s3_object_bytes(payload.s3_key)
        api_key, model, _ = _get_extractor_credentials(ctx)
        extracted = extract_document_metadata(
            data=raw_bytes,
            filename=payload.filename,
            mime_type=mime_type,
            source_path=payload.source_path,
            gemini_api_key=api_key,
            gemini_model=model,
        )

    now = utc_now_iso()
    merged_facts = {**dict(extracted.get("facts") or {}), **sanitize_facts(payload.facts)}
    merged_packets = clean_str_list(
        [*list(extracted.get("packets") or []), *payload.packets],
        limit=20,
        lower=False,
    )
    merged_keywords = clean_str_list(
        [*list(extracted.get("search_keywords") or []), *payload.search_keywords],
        limit=32,
        lower=True,
    )

    item: dict[str, Any] = {
        "pk": f"HH#{ctx.household_id}",
        "sk": f"DOC#{doc_id}",
        "id": doc_id,
        "owner_id": ctx.user_id,
        "title": (payload.title or extracted["title"] or payload.filename)[:240],
        "owner": (payload.owner or extracted["owner"] or "Household")[:80],
        "category": normalize_category(payload.category or extracted["category"]),
        "tax_year": (payload.tax_year or extracted["tax_year"] or "Evergreen")[:40],
        "lifecycle": "active",
        "issuer": (payload.issuer if payload.issuer is not None else extracted["issuer"])[:160],
        "issue_date": payload.issue_date or extracted.get("issue_date"),
        "expiry_date": payload.expiry_date or extracted.get("expiry_date"),
        "packets": merged_packets,
        "facts": dict(list(merged_facts.items())[:60]),
        "summary": (payload.summary or extracted.get("summary") or "")[:16000],
        "search_keywords": merged_keywords,
        "s3_key": payload.s3_key,
        "filename": payload.filename[:160],
        "mime_type": mime_type,
        "size_bytes": int(size_bytes),
        "sensitivity": payload.sensitivity,
        "pinned_wallet": payload.pinned_wallet,
        "verified": payload.verified,
        "extraction_status": extracted["extraction_status"],
        "extraction_provider": extracted["extraction_provider"],
        "extraction_error": extracted.get("extraction_error", ""),
        "source_path": payload.source_path[:500],
        "created_at": now,
        "updated_at": now,
    }
    saved = put_item(item)
    return _hydrate_doc(saved, include_urls=True)


@router.post("/documents/upload")
async def upload_document_multipart(
    file: UploadFile = File(...),
    metadata: str | None = Form(default=None),
    auto_extract: bool = Form(default=True),
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Single-step Web UI multipart upload -> S3 put_object + auto-extraction -> Verify Queue."""
    data = await file.read(MAX_DOC_MULTIPART_BYTES + 1)
    if len(data) == 0:
        raise HTTPException(status_code=400, detail="Uploaded file is empty")
    if len(data) > MAX_DOC_MULTIPART_BYTES:
        max_mb = MAX_DOC_MULTIPART_BYTES // (1024 * 1024)
        raise HTTPException(
            status_code=413,
            detail=f"File exceeds {max_mb} MB Web UI upload limit",
        )

    meta_dict: dict[str, Any] = {}
    if metadata and metadata.strip():
        try:
            parsed = json.loads(metadata)
            if isinstance(parsed, dict):
                meta_dict = parsed
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail="Invalid metadata JSON") from exc

    doc_id = f"doc_{uuid.uuid4().hex[:10]}"
    filename = file.filename or "document.pdf"
    content_type = file.content_type or "application/pdf"

    try:
        stored = upload_doc_bytes(
            household_id=ctx.household_id,
            doc_id=doc_id,
            data=data,
            content_type=content_type,
            filename=filename,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    source_path = str(meta_dict.get("source_path") or "")
    extracted: dict[str, Any] = {
        "title": stored["filename"].rsplit(".", 1)[0],
        "owner": "Household",
        "category": "Other",
        "tax_year": "Evergreen",
        "issuer": "",
        "issue_date": None,
        "expiry_date": None,
        "packets": [],
        "facts": {},
        "summary": "",
        "search_keywords": [],
        "extraction_status": "manual",
        "extraction_provider": "manual",
        "extraction_error": "",
    }
    if auto_extract:
        api_key, model, _ = _get_extractor_credentials(ctx)
        extracted = extract_document_metadata(
            data=data,
            filename=stored["filename"],
            mime_type=stored["mime_type"],
            source_path=source_path,
            gemini_api_key=api_key,
            gemini_model=model,
        )

    now = utc_now_iso()
    user_facts = sanitize_facts(meta_dict.get("facts"))
    merged_facts = {**dict(extracted.get("facts") or {}), **user_facts}
    user_packets = meta_dict.get("packets") if isinstance(meta_dict.get("packets"), list) else []
    user_kws = (
        meta_dict.get("search_keywords")
        if isinstance(meta_dict.get("search_keywords"), list)
        else []
    )
    sensitivity = str(meta_dict.get("sensitivity") or "mcp_readable")
    if sensitivity not in {"mcp_readable", "mcp_masked", "vault_only"}:
        sensitivity = "mcp_readable"

    item: dict[str, Any] = {
        "pk": f"HH#{ctx.household_id}",
        "sk": f"DOC#{doc_id}",
        "id": doc_id,
        "owner_id": ctx.user_id,
        "title": str(meta_dict.get("title") or extracted["title"] or stored["filename"])[:240],
        "owner": str(meta_dict.get("owner") or extracted["owner"] or "Household")[:80],
        "category": normalize_category(str(meta_dict.get("category") or extracted["category"])),
        "tax_year": str(meta_dict.get("tax_year") or extracted["tax_year"] or "Evergreen")[:40],
        "lifecycle": "active",
        "issuer": str(meta_dict.get("issuer") or extracted["issuer"] or "")[:160],
        "issue_date": meta_dict.get("issue_date") or extracted.get("issue_date"),
        "expiry_date": meta_dict.get("expiry_date") or extracted.get("expiry_date"),
        "packets": clean_str_list(
            [*list(extracted.get("packets") or []), *[str(p) for p in user_packets]],
            limit=20,
            lower=False,
        ),
        "facts": dict(list(merged_facts.items())[:60]),
        "summary": str(meta_dict.get("summary") or extracted.get("summary") or "")[:16000],
        "search_keywords": clean_str_list(
            [*list(extracted.get("search_keywords") or []), *[str(k) for k in user_kws]],
            limit=32,
            lower=True,
        ),
        "s3_key": stored["s3_key"],
        "filename": stored["filename"],
        "mime_type": stored["mime_type"],
        "size_bytes": stored["size_bytes"],
        "sensitivity": sensitivity,
        "pinned_wallet": bool(meta_dict.get("pinned_wallet", False)),
        "verified": bool(meta_dict.get("verified", False)),
        "extraction_status": extracted["extraction_status"],
        "extraction_provider": extracted["extraction_provider"],
        "extraction_error": extracted.get("extraction_error", ""),
        "source_path": source_path[:500],
        "created_at": now,
        "updated_at": now,
    }
    saved = put_item(item)
    return _hydrate_doc(saved, include_urls=True)


@router.get("/documents")
def list_and_search_documents(
    q: str = "",
    owner: str | None = None,
    category: str | None = None,
    tax_year: str | None = None,
    packet: str | None = None,
    lifecycle: str | None = None,
    verified: bool | None = None,
    pinned_wallet: bool | None = None,
    include_expired: bool = True,
    include_archived: bool = False,
    mcp_mode: bool = False,
    limit: int = 100,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """BM25 ranked search + 4-facet filtering with live facet counts for the Web UI."""
    if mcp_mode:
        return search_documents_for_mcp(
            ctx,
            query=q,
            owner=owner,
            category=category,
            tax_year=tax_year,
            packet=packet,
            include_expired=include_expired,
            limit=limit,
        )
    all_docs = _load_household_docs(ctx, include_urls=False)
    facets = _compute_facet_counts(all_docs)
    filtered = _filter_documents(
        all_docs,
        owner=owner,
        category=category,
        tax_year=tax_year,
        packet=packet,
        lifecycle=lifecycle,
        verified=verified,
        pinned_wallet=pinned_wallet,
        include_expired=include_expired,
        include_archived=include_archived,
    )
    if q.strip():
        ranked = _rank_documents(filtered, q)
    else:
        ranked = sorted(
            filtered,
            key=lambda d: (
                bool(d.get("pinned_wallet", False)),
                str(d.get("updated_at") or ""),
            ),
            reverse=True,
        )
    capped = max(1, min(limit, 200))
    hydrated = [_hydrate_doc(d, include_urls=True) for d in ranked[:capped]]
    return {
        "count": len(ranked),
        "items": hydrated,
        "facets": facets,
        "presets": {
            "owners": list(OWNER_PRESETS),
            "categories": list(CATEGORY_PRESETS),
        },
    }


@router.get("/documents/expiring")
def get_expiring_documents(
    days: int = 90,
    owner: str | None = None,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Active documents expiring within `days` (default 90) or already expired."""
    return get_expiring_documents_summary(ctx, days=days, owner=owner)


@router.get("/documents/brief")
def get_documents_brief(
    owner: str | None = None,
    packet: str | None = None,
    topic: str | None = None,
    include_expired: bool = False,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Single-call dossier filtered by owner, packet, and/or topic with 15-min presigned URLs."""
    return get_brief_for_mcp(
        ctx,
        owner=owner,
        packet=packet,
        topic=topic,
        include_expired=include_expired,
    )


@router.get("/documents/extractor-config")
def get_extractor_config(
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Read masked Gemini auto-extraction config (strictly browser-session only)."""
    _require_browser_session(request)
    settings = get_settings()
    cfg = get_item(f"HH#{ctx.household_id}", "DOC_EXTRACTOR#CONFIG") or {}
    stored_key = str(cfg.get("gemini_api_key") or "").strip()
    env_key = settings.gemini_api_key.strip()
    effective_key = stored_key or env_key
    model = str(cfg.get("gemini_model") or settings.gemini_extract_model or "gemini-2.5-flash")
    enabled = bool(cfg.get("enabled", True))
    return {
        "enabled": enabled,
        "gemini_model": model,
        "has_api_key": bool(effective_key),
        "api_key_source": "household" if stored_key else ("env" if env_key else "none"),
        "api_key_hint": _mask_secret(stored_key) if stored_key else "",
        "updated_at": str(cfg.get("updated_at") or ""),
    }


@router.put("/documents/extractor-config")
def update_extractor_config(
    request: Request,
    payload: DocumentExtractorConfigUpdate,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Update optional household Gemini API key & model (strictly browser-session only)."""
    _require_browser_session(request)
    existing = get_item(f"HH#{ctx.household_id}", "DOC_EXTRACTOR#CONFIG") or {}
    now = utc_now_iso()
    cfg: dict[str, Any] = {
        "pk": f"HH#{ctx.household_id}",
        "sk": "DOC_EXTRACTOR#CONFIG",
        "enabled": bool(existing.get("enabled", True)),
        "gemini_api_key": str(existing.get("gemini_api_key") or ""),
        "gemini_model": str(
            existing.get("gemini_model")
            or get_settings().gemini_extract_model
            or "gemini-2.5-flash"
        ),
        "updated_by": ctx.user_id,
        "updated_at": now,
    }
    if payload.enabled is not None:
        cfg["enabled"] = payload.enabled
    if payload.gemini_model is not None:
        cfg["gemini_model"] = payload.gemini_model
    if payload.gemini_api_key is not None:
        # Empty string clears stored key; non-empty updates it
        cfg["gemini_api_key"] = payload.gemini_api_key
    put_item(cfg)
    return get_extractor_config(request, ctx)


@router.get("/documents/{doc_id}")
def get_document(
    doc_id: str,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Fetch a single Document Hub item with fresh 15-min preview & download S3 URLs."""
    existing = get_item(f"HH#{ctx.household_id}", f"DOC#{doc_id}")
    if not existing:
        raise HTTPException(status_code=404, detail="Document not found")
    return _hydrate_doc(existing, include_urls=True)


@router.post("/documents/{doc_id}/extract")
def reextract_document(
    doc_id: str,
    payload: DocumentExtractRequest | None = None,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Re-run OCR/Vision extraction on the stored S3 object."""
    existing = get_item(f"HH#{ctx.household_id}", f"DOC#{doc_id}")
    if not existing:
        raise HTTPException(status_code=404, detail="Document not found")

    force = bool(payload.force_overwrite) if payload else False
    s3_key = str(existing.get("s3_key") or "")
    raw_bytes = get_s3_object_bytes(s3_key) if s3_key else None
    api_key, model, _ = _get_extractor_credentials(ctx)

    extracted = extract_document_metadata(
        data=raw_bytes,
        filename=str(existing.get("filename") or "document.pdf"),
        mime_type=str(existing.get("mime_type") or "application/pdf"),
        source_path=str(existing.get("source_path") or ""),
        gemini_api_key=api_key,
        gemini_model=model,
    )

    if force:
        existing["title"] = extracted["title"]
        existing["owner"] = extracted["owner"]
        existing["category"] = extracted["category"]
        existing["tax_year"] = extracted["tax_year"]
        existing["issuer"] = extracted["issuer"]
        existing["issue_date"] = extracted["issue_date"]
        existing["expiry_date"] = extracted["expiry_date"]
        existing["facts"] = dict(extracted["facts"])
        existing["summary"] = extracted["summary"]
        existing["packets"] = list(extracted["packets"])
        existing["search_keywords"] = list(extracted["search_keywords"])
    else:
        if not existing.get("issuer") and extracted["issuer"]:
            existing["issuer"] = extracted["issuer"]
        if not existing.get("issue_date") and extracted["issue_date"]:
            existing["issue_date"] = extracted["issue_date"]
        if not existing.get("expiry_date") and extracted["expiry_date"]:
            existing["expiry_date"] = extracted["expiry_date"]
        if not existing.get("summary") and extracted["summary"]:
            existing["summary"] = extracted["summary"]
        existing_facts = (
            dict(existing.get("facts") or {}) if isinstance(existing.get("facts"), dict) else {}
        )
        existing["facts"] = {**dict(extracted["facts"]), **existing_facts}
        existing["packets"] = clean_str_list(
            [*list(existing.get("packets") or []), *list(extracted["packets"])],
            limit=20,
            lower=False,
        )
        existing["search_keywords"] = clean_str_list(
            [*list(existing.get("search_keywords") or []), *list(extracted["search_keywords"])],
            limit=32,
            lower=True,
        )

    existing["extraction_status"] = extracted["extraction_status"]
    existing["extraction_provider"] = extracted["extraction_provider"]
    existing["extraction_error"] = extracted.get("extraction_error", "")
    existing["updated_at"] = utc_now_iso()
    saved = put_item(existing)
    return _hydrate_doc(saved, include_urls=True)


@router.patch("/documents/{doc_id}")
def patch_document(
    doc_id: str,
    payload: DocumentPatch,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Patch document metadata, facts, facets, packets, expiry, sensitivity, or verified flag."""
    existing = get_item(f"HH#{ctx.household_id}", f"DOC#{doc_id}")
    if not existing:
        raise HTTPException(status_code=404, detail="Document not found")

    fields_set = payload.model_fields_set

    if payload.title is not None:
        existing["title"] = payload.title
    if payload.owner is not None:
        existing["owner"] = payload.owner
    if payload.category is not None:
        existing["category"] = normalize_category(payload.category)
    if payload.tax_year is not None:
        existing["tax_year"] = payload.tax_year
    if payload.lifecycle is not None:
        existing["lifecycle"] = payload.lifecycle
    if payload.issuer is not None:
        existing["issuer"] = payload.issuer
    if "issue_date" in fields_set:
        existing["issue_date"] = payload.issue_date
    if "expiry_date" in fields_set:
        existing["expiry_date"] = payload.expiry_date
    if payload.packets is not None:
        existing["packets"] = clean_str_list(payload.packets, limit=20, lower=False)
    if payload.facts is not None:
        if payload.replace_facts:
            existing["facts"] = dict(payload.facts)
        else:
            raw_existing = existing.get("facts")
            merged = dict(raw_existing) if isinstance(raw_existing, dict) else {}
            merged.update(payload.facts)
            existing["facts"] = dict(list(merged.items())[:60])
    if payload.summary is not None:
        existing["summary"] = payload.summary
    if payload.search_keywords is not None:
        existing["search_keywords"] = clean_str_list(payload.search_keywords, limit=32, lower=True)
    if payload.sensitivity is not None:
        existing["sensitivity"] = payload.sensitivity
    if payload.pinned_wallet is not None:
        existing["pinned_wallet"] = payload.pinned_wallet
    if payload.verified is not None:
        existing["verified"] = payload.verified

    existing["updated_at"] = utc_now_iso()
    saved = put_item(existing)
    return _hydrate_doc(saved, include_urls=True)


@router.delete("/documents/{doc_id}")
def delete_document(
    doc_id: str,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, str]:
    """Delete Document Hub metadata from DynamoDB and best-effort remove its S3 object."""
    existing = get_item(f"HH#{ctx.household_id}", f"DOC#{doc_id}")
    if not existing:
        raise HTTPException(status_code=404, detail="Document not found")
    s3_key = str(existing.get("s3_key") or "")
    if s3_key:
        delete_media_object(s3_key)
    delete_item(str(existing["pk"]), str(existing["sk"]))
    return {"status": "deleted", "id": doc_id}
