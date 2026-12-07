"""Private S3 media helper for Arca attachments (WhatsApp photos, receipts, docs).

Objects are stored encrypted (SSE-S3) in a private bucket with all public access
blocked, and served to authorized users via short-lived SigV4 presigned GET URLs.
"""

from __future__ import annotations

import logging
import mimetypes
import uuid
from typing import Any

import boto3
from botocore.config import Config

from app.config import get_settings

logger = logging.getLogger(__name__)

MAX_MEDIA_BYTES = 15 * 1024 * 1024  # 15 MB per attachment
PRESIGN_TTL_SECONDS = 900  # 15 minutes

ALLOWED_MIME_PREFIXES = ("image/", "audio/", "video/")
ALLOWED_DOC_MIMES = {
    "application/pdf",
    "text/plain",
    "text/csv",
    "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.ms-excel",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}

_EXT_MAP = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/heic": ".heic",
    "image/heif": ".heif",
    "application/pdf": ".pdf",
    "audio/ogg": ".ogg",
    "audio/mpeg": ".mp3",
    "audio/mp4": ".m4a",
    "video/mp4": ".mp4",
    "text/plain": ".txt",
    "text/csv": ".csv",
}

_s3_client: Any = None
_s3_client_region: str | None = None


def get_s3_client() -> Any:
    """Return a warm-cached SigV4 S3 client (uncached in test env for moto isolation)."""
    global _s3_client, _s3_client_region
    settings = get_settings()
    if settings.app_env == "test":
        return boto3.client(
            "s3",
            region_name=settings.aws_region,
            config=Config(signature_version="s3v4"),
        )
    if _s3_client is None or _s3_client_region != settings.aws_region:
        _s3_client = boto3.client(
            "s3",
            region_name=settings.aws_region,
            endpoint_url=f"https://s3.{settings.aws_region}.amazonaws.com",
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "virtual"},
                tcp_keepalive=True,
                max_pool_connections=15,
            ),
        )
        _s3_client_region = settings.aws_region
    return _s3_client


def is_allowed_mime(content_type: str) -> bool:
    base = content_type.split(";", 1)[0].strip().lower()
    if not base:
        return False
    if base.startswith(ALLOWED_MIME_PREFIXES):
        return True
    return base in ALLOWED_DOC_MIMES


def guess_extension(content_type: str, filename: str = "") -> str:
    base = content_type.split(";", 1)[0].strip().lower()
    if base in _EXT_MAP:
        return _EXT_MAP[base]
    if filename and "." in filename:
        ext = "." + filename.rsplit(".", 1)[-1].lower()[:10]
        if ext.replace(".", "").isalnum():
            return ext
    guessed = mimetypes.guess_extension(base)
    return guessed or ".bin"


def upload_brain_media(
    *,
    household_id: str,
    item_id: str,
    data: bytes,
    content_type: str,
    filename: str = "",
) -> dict[str, Any]:
    """Upload validated binary attachment into Arca's private S3 media bucket."""
    settings = get_settings()
    if not settings.media_bucket_name:
        raise RuntimeError("MEDIA_BUCKET_NAME is not configured")
    if len(data) == 0:
        raise ValueError("Empty media payload")
    if len(data) > MAX_MEDIA_BYTES:
        raise ValueError(f"Media exceeds {MAX_MEDIA_BYTES // (1024 * 1024)} MB limit")

    clean_mime = content_type.split(";", 1)[0].strip().lower() or "application/octet-stream"
    if not is_allowed_mime(clean_mime):
        raise ValueError(f"Unsupported media content type: {clean_mime}")

    ext = guess_extension(clean_mime, filename)
    obj_id = uuid.uuid4().hex[:12]
    s3_key = f"hh/{household_id}/brain/{item_id}/{obj_id}{ext}"
    safe_name = (filename.strip() or f"whatsapp_{obj_id}{ext}")[:160]

    client = get_s3_client()
    client.put_object(
        Bucket=settings.media_bucket_name,
        Key=s3_key,
        Body=data,
        ContentType=clean_mime,
        ServerSideEncryption="AES256",
    )
    return {
        "id": obj_id,
        "s3_key": s3_key,
        "mime_type": clean_mime,
        "filename": safe_name,
        "size_bytes": len(data),
    }


def presign_media_url(s3_key: str, *, expires_in: int = PRESIGN_TTL_SECONDS) -> str | None:
    """Generate a short-lived presigned GET URL for a stored private media object."""
    settings = get_settings()
    if not settings.media_bucket_name or not s3_key:
        return None
    try:
        client = get_s3_client()
        return str(
            client.generate_presigned_url(
                "get_object",
                Params={"Bucket": settings.media_bucket_name, "Key": s3_key},
                ExpiresIn=expires_in,
            )
        )
    except Exception as exc:
        logger.warning("Failed to presign media key %s: %s", s3_key, exc)
        return None


def delete_media_object(s3_key: str) -> None:
    """Best-effort deletion of a stored media object when its parent item is deleted."""
    settings = get_settings()
    if not settings.media_bucket_name or not s3_key:
        return
    try:
        get_s3_client().delete_object(Bucket=settings.media_bucket_name, Key=s3_key)
    except Exception as exc:
        logger.warning("Failed to delete media key %s: %s", s3_key, exc)


def attach_presigned_urls(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return shallow-copied items with fresh presigned `url` fields on metadata.attachments."""
    settings = get_settings()
    if not settings.media_bucket_name:
        return items

    enriched: list[dict[str, Any]] = []
    for item in items:
        raw_meta = item.get("metadata")
        if not isinstance(raw_meta, dict) or not isinstance(raw_meta.get("attachments"), list):
            enriched.append(item)
            continue

        new_attachments: list[dict[str, Any]] = []
        for att in raw_meta["attachments"]:
            if not isinstance(att, dict):
                continue
            att_copy = dict(att)
            key = str(att_copy.get("s3_key") or "")
            if key:
                url = presign_media_url(key)
                if url:
                    att_copy["url"] = url
            new_attachments.append(att_copy)

        meta_copy = dict(raw_meta)
        meta_copy["attachments"] = new_attachments
        item_copy = dict(item)
        item_copy["metadata"] = meta_copy
        enriched.append(item_copy)
    return enriched
