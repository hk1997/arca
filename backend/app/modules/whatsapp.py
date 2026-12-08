"""Meta WhatsApp Cloud API selective capture integration.

Allows household members to forward selected messages, photos, and documents to
their own WhatsApp Cloud API number. Meta pushes signed webhooks to
`/webhooks/whatsapp`; Arca verifies HMAC-SHA256 (`X-Hub-Signature-256`), enforces
a strict E.164 sender phone allowlist, deduplicates by `wamid`, stores images/docs
in Arca's private S3 bucket, and creates a Second Brain entry.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
import uuid
from datetime import UTC, datetime
from typing import Any, Literal
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from app.config import get_settings
from app.db import get_item, put_item
from app.deps import AuthContext, get_auth_context
from app.models import utc_now_iso
from app.services.media import MAX_MEDIA_BYTES, upload_brain_media
from app.services.research_signals import extract_research_signals

logger = logging.getLogger(__name__)

router = APIRouter(tags=["whatsapp"])

META_GRAPH_VERSION = "v22.0"
META_GRAPH_BASE = f"https://graph.facebook.com/{META_GRAPH_VERSION}"

# Strict SSRF allowlist for Meta CDN media downloads before sending Bearer token.
_ALLOWED_MEDIA_HOST_SUFFIXES = (
    ".fbsbx.com",
    ".facebook.com",
    ".whatsapp.net",
    ".fbcdn.net",
)

_TAG_RE = re.compile(r"(?:^|\s)#([a-zA-Z0-9_-]{2,32})")
_PREFIX_RE = re.compile(r"^\s*(todo|task|note|workout|memory)\s*:\s*", re.IGNORECASE)

_http_client: httpx.Client | None = None


def _get_http_client() -> httpx.Client:
    global _http_client
    if _http_client is None or _http_client.is_closed:
        _http_client = httpx.Client(timeout=15.0, follow_redirects=False)
    return _http_client


def _require_browser_session(request: Request) -> None:
    """Integration credentials are strictly browser-session only (no API keys)."""
    msg = "WhatsApp integration settings require browser sign-in (API keys blocked)."
    if request.scope.get("arca_api_key_route") or request.headers.get("x-api-key"):
        raise HTTPException(status_code=403, detail=msg)
    auth_hdr = (request.headers.get("authorization") or "").strip()
    if auth_hdr.lower().startswith("bearer arca_"):
        raise HTTPException(status_code=403, detail=msg)


def _normalize_phone(raw: str) -> str:
    return re.sub(r"\D+", "", str(raw or ""))


def _mask_secret(raw: str) -> str:
    if not raw:
        return ""
    if len(raw) <= 8:
        return "•" * len(raw)
    return f"{raw[:4]}…{raw[-4:]}"


def _is_meta_media_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    if parsed.scheme != "https":
        return False
    host = (parsed.hostname or "").lower()
    if not host:
        return False
    return any(host.endswith(suffix) for suffix in _ALLOWED_MEDIA_HOST_SUFFIXES)


def _get_global_config() -> dict[str, Any] | None:
    return get_item("WEBHOOK#WHATSAPP", "CONFIG")


def _get_or_init_config(ctx: AuthContext) -> dict[str, Any]:
    existing = _get_global_config()
    if existing and str(existing.get("household_id") or "") == ctx.household_id:
        return existing
    if existing and str(existing.get("household_id") or "") != ctx.household_id:
        raise HTTPException(
            status_code=403,
            detail="WhatsApp webhook is already bound to another household.",
        )
    now = utc_now_iso()
    cfg: dict[str, Any] = {
        "pk": "WEBHOOK#WHATSAPP",
        "sk": "CONFIG",
        "household_id": ctx.household_id,
        "owner_user_id": ctx.user_id,
        "verify_token": f"arca_wa_{secrets.token_urlsafe(18)}",
        "phone_number_id": "",
        "display_phone": "",
        "access_token": "",
        "app_secret": "",
        "allowed_senders": [],
        "default_visibility": "solo",
        "reply_confirmations": True,
        "total_captured": 0,
        "last_captured_at": "",
        "last_ignored_sender": "",
        "last_ignored_at": "",
        "created_at": now,
        "updated_at": now,
    }
    return put_item(cfg)


def _sanitize_config(cfg: dict[str, Any]) -> dict[str, Any]:
    settings = get_settings()
    base = settings.public_base_url.rstrip("/") if settings.public_base_url else ""
    webhook_url = f"{base}/webhooks/whatsapp" if base else "/webhooks/whatsapp"
    access_token = str(cfg.get("access_token") or "")
    app_secret = str(cfg.get("app_secret") or "")
    allowed = cfg.get("allowed_senders") or []
    return {
        "webhook_url": webhook_url,
        "verify_token": str(cfg.get("verify_token") or ""),
        "phone_number_id": str(cfg.get("phone_number_id") or ""),
        "display_phone": str(cfg.get("display_phone") or ""),
        "has_access_token": bool(access_token),
        "access_token_hint": _mask_secret(access_token),
        "has_app_secret": bool(app_secret),
        "allowed_senders": allowed,
        "default_visibility": str(cfg.get("default_visibility") or "solo"),
        "reply_confirmations": bool(cfg.get("reply_confirmations", True)),
        "ready": bool(app_secret and access_token and allowed),
        "stats": {
            "total_captured": int(cfg.get("total_captured") or 0),
            "last_captured_at": str(cfg.get("last_captured_at") or ""),
            "last_ignored_sender": str(cfg.get("last_ignored_sender") or ""),
            "last_ignored_at": str(cfg.get("last_ignored_at") or ""),
        },
        "updated_at": str(cfg.get("updated_at") or ""),
    }


class AllowedSenderInput(BaseModel):
    phone: str = Field(min_length=6, max_length=32)
    name: str = Field(default="", max_length=80)
    user_id: str = Field(default="", max_length=120)
    visibility: Literal["solo", "household"] | None = None


class WhatsAppConfigUpdate(BaseModel):
    phone_number_id: str | None = Field(default=None, max_length=64)
    display_phone: str | None = Field(default=None, max_length=40)
    access_token: str | None = Field(default=None, max_length=1024)
    app_secret: str | None = Field(default=None, max_length=256)
    allowed_senders: list[AllowedSenderInput] | None = None
    default_visibility: Literal["solo", "household"] | None = None
    reply_confirmations: bool | None = None
    regenerate_verify_token: bool = False


@router.get("/api/v1/integrations/whatsapp")
def get_whatsapp_config(
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Fetch sanitized WhatsApp capture settings (browser session only)."""
    _require_browser_session(request)
    cfg = _get_or_init_config(ctx)
    return _sanitize_config(cfg)


@router.put("/api/v1/integrations/whatsapp")
def update_whatsapp_config(
    payload: WhatsAppConfigUpdate,
    request: Request,
    ctx: AuthContext = Depends(get_auth_context),
) -> dict[str, Any]:
    """Update WhatsApp Cloud API credentials and sender allowlist (browser session only)."""
    _require_browser_session(request)
    cfg = _get_or_init_config(ctx)

    if payload.phone_number_id is not None:
        cfg["phone_number_id"] = payload.phone_number_id.strip()
    if payload.display_phone is not None:
        cfg["display_phone"] = payload.display_phone.strip()
    if payload.access_token is not None and payload.access_token.strip():
        cfg["access_token"] = payload.access_token.strip()
    if payload.app_secret is not None and payload.app_secret.strip():
        cfg["app_secret"] = payload.app_secret.strip()
    if payload.default_visibility is not None:
        cfg["default_visibility"] = payload.default_visibility
    if payload.reply_confirmations is not None:
        cfg["reply_confirmations"] = payload.reply_confirmations
    if payload.regenerate_verify_token:
        cfg["verify_token"] = f"arca_wa_{secrets.token_urlsafe(18)}"
    if payload.allowed_senders is not None:
        cleaned: list[dict[str, Any]] = []
        seen: set[str] = set()
        for entry in payload.allowed_senders:
            digits = _normalize_phone(entry.phone)
            if len(digits) < 7 or digits in seen:
                continue
            seen.add(digits)
            row: dict[str, Any] = {
                "phone": digits,
                "name": entry.name.strip() or digits,
                "user_id": entry.user_id.strip() or ctx.user_id,
            }
            if entry.visibility:
                row["visibility"] = entry.visibility
            cleaned.append(row)
        cfg["allowed_senders"] = cleaned

    cfg["updated_at"] = utc_now_iso()
    saved = put_item(cfg)
    return _sanitize_config(saved)


def _verify_meta_signature(raw_body: bytes, sig_header: str, app_secret: str) -> bool:
    if not app_secret or not sig_header:
        return False
    if not sig_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(app_secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, sig_header)


def _download_meta_media(media_id: str, access_token: str) -> tuple[bytes, str] | None:
    """Download WhatsApp media binary via Graph API with strict Meta CDN host allowlist."""
    if not media_id or not access_token:
        return None
    client = _get_http_client()
    headers = {"Authorization": f"Bearer {access_token}"}
    meta_resp = client.get(f"{META_GRAPH_BASE}/{media_id}", headers=headers)
    if meta_resp.status_code != 200:
        logger.warning("Meta media lookup failed (%s) for %s", meta_resp.status_code, media_id)
        return None
    info = meta_resp.json()
    download_url = str(info.get("url") or "")
    mime_type = str(info.get("mime_type") or "")
    if not _is_meta_media_url(download_url):
        logger.warning("Blocked non-Meta media download URL host for media_id=%s", media_id)
        return None

    # Stream-check size cap to prevent OOM on Lambda
    with client.stream("GET", download_url, headers=headers) as dl_resp:
        if dl_resp.status_code != 200:
            logger.warning("Meta media download failed (%s) for %s", dl_resp.status_code, media_id)
            return None
        content_type = dl_resp.headers.get("content-type", mime_type)
        chunks: list[bytes] = []
        total = 0
        for chunk in dl_resp.iter_bytes():
            total += len(chunk)
            if total > MAX_MEDIA_BYTES:
                logger.warning("Skipping media %s exceeding %s bytes", media_id, MAX_MEDIA_BYTES)
                return None
            chunks.append(chunk)
        return b"".join(chunks), content_type or mime_type


def _send_whatsapp_reply(
    *,
    phone_number_id: str,
    access_token: str,
    to_phone: str,
    text: str,
) -> None:
    """Best-effort short confirmation reply back to the sender on WhatsApp."""
    if not phone_number_id or not access_token or not to_phone:
        return
    try:
        client = _get_http_client()
        resp = client.post(
            f"{META_GRAPH_BASE}/{phone_number_id}/messages",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
            },
            json={
                "messaging_product": "whatsapp",
                "to": to_phone,
                "type": "text",
                "text": {"body": text[:500]},
            },
        )
        if resp.status_code >= 300:
            logger.warning("WhatsApp reply failed (%s): %s", resp.status_code, resp.text[:200])
    except Exception as exc:
        logger.warning("WhatsApp reply error: %s", exc)


def _parse_routing(
    raw_text: str,
    *,
    default_visibility: str,
    has_media: bool,
    media_kind: str = "",
) -> tuple[str, str, str, str, list[str]]:
    """Extract (item_type, title, content, visibility, tags) from WhatsApp message text."""
    text = raw_text.strip()
    item_type = "memory"

    prefix_match = _PREFIX_RE.match(text)
    if prefix_match:
        kw = prefix_match.group(1).lower()
        item_type = "todo" if kw in {"todo", "task"} else kw
        text = text[prefix_match.end() :].strip()

    visibility = default_visibility if default_visibility in {"solo", "household"} else "solo"
    extracted_tags: list[str] = ["whatsapp"]
    if has_media:
        if media_kind == "image":
            extracted_tags.append("photo")
        elif media_kind:
            extracted_tags.append(media_kind)

    for match in _TAG_RE.finditer(text):
        tag = match.group(1).lower()
        if tag in {"shared", "household"}:
            visibility = "household"
        elif tag in {"private", "solo"}:
            visibility = "solo"
        elif tag not in extracted_tags:
            extracted_tags.append(tag)

    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if lines:
        first_line = lines[0]
        title = first_line[:90] + ("…" if len(first_line) > 90 else "")
        content = text if len(text) > len(first_line) or len(first_line) > 90 else ""
    else:
        today_label = datetime.now(UTC).strftime("%b %d")
        kind_label = media_kind.capitalize() if media_kind else "Message"
        title = f"WhatsApp {kind_label} ({today_label})"
        content = ""

    return item_type, title, content, visibility, extracted_tags[:20]


def _ingest_single_message(
    *,
    cfg: dict[str, Any],
    msg: dict[str, Any],
    sender_name: str,
    metadata_phone_id: str,
) -> dict[str, Any] | None:
    household_id = str(cfg.get("household_id") or "")
    wamid = str(msg.get("id") or "").strip()
    sender_digits = _normalize_phone(str(msg.get("from") or ""))
    if not household_id or not wamid or not sender_digits:
        return None

    # 1. Strict sender allowlist check
    allowed_list = cfg.get("allowed_senders") or []
    matched_sender: dict[str, Any] | None = None
    for entry in allowed_list:
        if _normalize_phone(str(entry.get("phone") or "")) == sender_digits:
            matched_sender = entry
            break

    if matched_sender is None:
        cfg["last_ignored_sender"] = sender_digits
        cfg["last_ignored_at"] = utc_now_iso()
        put_item(cfg)
        logger.info("Ignored WhatsApp message from non-allowlisted sender %s", sender_digits)
        return None

    # 2. Idempotent deduplication by wamid (Meta retries webhooks)
    dedup_pk = f"HH#{household_id}"
    dedup_sk = f"WA_DEDUP#{wamid}"
    if get_item(dedup_pk, dedup_sk) is not None:
        return None

    msg_type = str(msg.get("type") or "unknown").lower()
    raw_text = ""
    media_id = ""
    media_filename = ""
    media_mime = ""
    media_kind = ""

    if msg_type == "text":
        raw_text = str((msg.get("text") or {}).get("body") or "")
    elif msg_type in {"image", "document", "audio", "video"}:
        media_obj = msg.get(msg_type) or {}
        media_id = str(media_obj.get("id") or "")
        raw_text = str(media_obj.get("caption") or "")
        media_filename = str(media_obj.get("filename") or "")
        media_mime = str(media_obj.get("mime_type") or "")
        media_kind = msg_type
    elif msg_type == "location":
        loc = msg.get("location") or {}
        name = str(loc.get("name") or loc.get("address") or "Shared Location")
        lat, lng = loc.get("latitude"), loc.get("longitude")
        raw_text = f"{name}\nhttps://maps.google.com/?q={lat},{lng}"
    else:
        logger.info("Unsupported WhatsApp message type=%s wamid=%s", msg_type, wamid)
        return None

    item_id = f"br_{uuid.uuid4().hex[:10]}"
    now = utc_now_iso()
    today_iso = datetime.now(UTC).strftime("%Y-%m-%d")

    attachments: list[dict[str, Any]] = []
    access_token = str(cfg.get("access_token") or "")
    if media_id and access_token:
        downloaded = _download_meta_media(media_id, access_token)
        if downloaded is not None:
            data, dl_mime = downloaded
            try:
                uploaded = upload_brain_media(
                    household_id=household_id,
                    item_id=item_id,
                    data=data,
                    content_type=dl_mime or media_mime,
                    filename=media_filename,
                )
                uploaded["wa_media_id"] = media_id
                if raw_text:
                    uploaded["caption"] = raw_text[:300]
                attachments.append(uploaded)
            except Exception as exc:
                logger.warning("Failed to store WhatsApp media %s: %s", media_id, exc)

    if not raw_text.strip() and not attachments:
        return None

    sender_default_vis = str(
        matched_sender.get("visibility") or cfg.get("default_visibility") or "solo"
    )
    item_type, title, content, visibility, tags = _parse_routing(
        raw_text,
        default_visibility=sender_default_vis,
        has_media=bool(attachments),
        media_kind=media_kind,
    )

    wa_ctx = msg.get("context") or {}
    is_forwarded = bool(wa_ctx.get("forwarded") or wa_ctx.get("frequently_forwarded"))
    if is_forwarded and "forwarded" not in tags:
        tags.append("forwarded")

    signals = extract_research_signals(raw_text)
    extracted_tickers = signals["tickers"]
    extracted_themes = signals["themes"]
    if extracted_tickers or extracted_themes:
        if "research" not in tags:
            tags.append("research")
        for theme in extracted_themes:
            if theme not in tags and len(tags) < 20:
                tags.append(theme)

    meta: dict[str, Any] = {
        "knowledge_layer": "raw",
        "wa_message_id": wamid,
        "wa_from": sender_digits,
        "wa_from_name": str(matched_sender.get("name") or sender_name or sender_digits),
        "wa_forwarded": is_forwarded,
    }
    if extracted_tickers:
        meta["tickers"] = extracted_tickers
    if extracted_themes:
        meta["themes"] = extracted_themes
    if item_type == "todo":
        meta["priority"] = "medium"
    if attachments:
        meta["attachments"] = attachments

    keywords = ["whatsapp"]
    if media_kind:
        keywords.append(media_kind)
    for t in extracted_tickers:
        keywords.append(t.lower())
    for th in extracted_themes:
        keywords.append(th)

    owner_id = str(matched_sender.get("user_id") or cfg.get("owner_user_id") or "")
    brain_item: dict[str, Any] = {
        "pk": f"HH#{household_id}",
        "sk": f"BRAIN#{item_id}",
        "id": item_id,
        "owner_id": owner_id,
        "type": item_type,
        "title": title,
        "content": content,
        "status": "open" if item_type == "todo" else "active",
        "date": today_iso,
        "pinned": False,
        "tags": tags,
        "search_keywords": list(dict.fromkeys(keywords))[:24],
        "visibility": visibility,
        "source": "whatsapp",
        "metadata": meta,
        "created_at": now,
        "updated_at": now,
    }
    put_item(brain_item)
    put_item(
        {
            "pk": dedup_pk,
            "sk": dedup_sk,
            "item_id": item_id,
            "created_at": now,
        }
    )

    cfg["total_captured"] = int(cfg.get("total_captured") or 0) + 1
    cfg["last_captured_at"] = now
    if metadata_phone_id and not cfg.get("phone_number_id"):
        cfg["phone_number_id"] = metadata_phone_id
    put_item(cfg)

    if cfg.get("reply_confirmations", True):
        phone_id = str(cfg.get("phone_number_id") or metadata_phone_id or "")
        att_suffix = f" + {len(attachments)} {media_kind or 'file'}" if attachments else ""
        vis_label = "Shared" if visibility == "household" else "Solo"
        _send_whatsapp_reply(
            phone_number_id=phone_id,
            access_token=access_token,
            to_phone=sender_digits,
            text=f"✓ Saved to Arca ({item_type.capitalize()}{att_suffix} · {vis_label})",
        )

    return brain_item


@router.get("/webhooks/whatsapp")
def verify_whatsapp_webhook(
    hub_mode: str = Query(default="", alias="hub.mode"),
    hub_verify_token: str = Query(default="", alias="hub.verify_token"),
    hub_challenge: str = Query(default="", alias="hub.challenge"),
) -> PlainTextResponse:
    """Meta WhatsApp Cloud API webhook verification handshake."""
    cfg = _get_global_config()
    expected = str((cfg or {}).get("verify_token") or "")
    if (
        hub_mode == "subscribe"
        and expected
        and hub_verify_token
        and hmac.compare_digest(hub_verify_token, expected)
    ):
        return PlainTextResponse(content=hub_challenge, status_code=200)
    raise HTTPException(status_code=403, detail="Invalid webhook verify token")


@router.post("/webhooks/whatsapp")
async def receive_whatsapp_webhook(request: Request) -> dict[str, Any]:
    """Receive signed inbound WhatsApp Cloud API message webhooks."""
    raw_body = await request.body()
    cfg = _get_global_config()
    if not cfg:
        raise HTTPException(status_code=403, detail="WhatsApp integration not configured")

    sig_header = request.headers.get("x-hub-signature-256", "")
    app_secret = str(cfg.get("app_secret") or "")
    if not _verify_meta_signature(raw_body, sig_header, app_secret):
        raise HTTPException(status_code=403, detail="Invalid webhook signature")

    try:
        payload = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON payload") from exc

    if payload.get("object") != "whatsapp_business_account":
        return {"status": "ignored", "saved": 0}

    saved_ids: list[str] = []
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            if change.get("field") != "messages":
                continue
            val = change.get("value") or {}
            metadata_phone_id = str((val.get("metadata") or {}).get("phone_number_id") or "")
            contacts = val.get("contacts") or []
            contact_names: dict[str, str] = {}
            for c in contacts:
                wa_id = _normalize_phone(str(c.get("wa_id") or ""))
                cname = str((c.get("profile") or {}).get("name") or "")
                if wa_id and cname:
                    contact_names[wa_id] = cname

            for msg in val.get("messages") or []:
                from_digits = _normalize_phone(str(msg.get("from") or ""))
                saved = _ingest_single_message(
                    cfg=cfg,
                    msg=msg,
                    sender_name=contact_names.get(from_digits, ""),
                    metadata_phone_id=metadata_phone_id,
                )
                if saved:
                    saved_ids.append(str(saved["id"]))

    return {"status": "ok", "saved": len(saved_ids), "item_ids": saved_ids}
