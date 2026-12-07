"""Tests for Meta WhatsApp Cloud API selective capture, media storage, and security."""

from __future__ import annotations

import hashlib
import hmac
import json

import boto3
import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.modules import whatsapp as wa_mod


def _sign(body: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def _wa_payload(messages: list[dict], *, phone_id: str = "1029384756") -> bytes:
    return json.dumps(
        {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "id": "waba_1",
                    "changes": [
                        {
                            "field": "messages",
                            "value": {
                                "messaging_product": "whatsapp",
                                "metadata": {"phone_number_id": phone_id},
                                "contacts": [
                                    {"wa_id": "447700900111", "profile": {"name": "Hardik"}}
                                ],
                                "messages": messages,
                            },
                        }
                    ],
                }
            ],
        }
    ).encode()


def test_whatsapp_handshake_hmac_allowlist_and_media_lifecycle(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Provision mock S3 media bucket in moto
    bucket = "arca-test-media"
    monkeypatch.setenv("MEDIA_BUCKET_NAME", bucket)
    get_settings.cache_clear()
    s3 = boto3.client("s3", region_name="eu-north-1")
    s3.create_bucket(
        Bucket=bucket,
        CreateBucketConfiguration={"LocationConstraint": "eu-north-1"},
    )

    # Bootstrap household & fetch initial WhatsApp config
    boot = client.get("/api/v1/bootstrap")
    assert boot.status_code == 200

    cfg_resp = client.get("/api/v1/integrations/whatsapp")
    assert cfg_resp.status_code == 200
    cfg = cfg_resp.json()
    verify_token = cfg["verify_token"]
    assert verify_token.startswith("arca_wa_")
    assert cfg["ready"] is False

    # 1. GET handshake verification
    ok_hs = client.get(
        "/webhooks/whatsapp",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": verify_token,
            "hub.challenge": "challenge_12345",
        },
    )
    assert ok_hs.status_code == 200
    assert ok_hs.text == "challenge_12345"

    bad_hs = client.get(
        "/webhooks/whatsapp",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": "wrong_token",
            "hub.challenge": "challenge_12345",
        },
    )
    assert bad_hs.status_code == 403

    # 2. Configure App Secret, Access Token, and Allowed Sender
    app_secret = "test_meta_app_secret_999"
    upd = client.put(
        "/api/v1/integrations/whatsapp",
        json={
            "phone_number_id": "1029384756",
            "display_phone": "+1 (555) 628-6234",
            "access_token": "EAATESTTOKEN1234567890",
            "app_secret": app_secret,
            "allowed_senders": [{"phone": "+44 7700 900111", "name": "Hardik"}],
            "default_visibility": "solo",
            "reply_confirmations": True,
        },
    )
    assert upd.status_code == 200
    upd_json = upd.json()
    assert upd_json["ready"] is True
    assert upd_json["has_app_secret"] is True
    assert upd_json["has_access_token"] is True
    assert "EAATESTTOKEN1234567890" not in json.dumps(upd_json)
    assert app_secret not in json.dumps(upd_json)

    # 3. Invalid or missing HMAC signature must fail closed (403)
    raw = _wa_payload(
        [
            {
                "id": "wamid.1",
                "from": "447700900111",
                "type": "text",
                "text": {"body": "todo: Renew UK passport #travel #shared"},
            }
        ]
    )
    assert client.post("/webhooks/whatsapp", content=raw).status_code == 403
    assert (
        client.post(
            "/webhooks/whatsapp",
            content=raw,
            headers={"X-Hub-Signature-256": "sha256=deadbeef"},
        ).status_code
        == 403
    )

    # Mock outbound confirmation reply & media download
    replies: list[str] = []
    monkeypatch.setattr(
        wa_mod,
        "_send_whatsapp_reply",
        lambda **kwargs: replies.append(kwargs["text"]),
    )
    monkeypatch.setattr(
        wa_mod,
        "_download_meta_media",
        lambda media_id, token: (b"\xff\xd8\xff\xe0fake-jpeg-bytes", "image/jpeg"),
    )

    # 4. Valid signed text message (todo prefix + #shared + #travel)
    res_ok = client.post(
        "/webhooks/whatsapp",
        content=raw,
        headers={"X-Hub-Signature-256": _sign(raw, app_secret)},
    )
    assert res_ok.status_code == 200
    assert res_ok.json()["saved"] == 1
    assert len(replies) == 1
    assert "Todo" in replies[0] and "Shared" in replies[0]

    # Duplicate delivery with same wamid is deduplicated
    res_dup = client.post(
        "/webhooks/whatsapp",
        content=raw,
        headers={"X-Hub-Signature-256": _sign(raw, app_secret)},
    )
    assert res_dup.status_code == 200
    assert res_dup.json()["saved"] == 0

    # 5. Non-allowlisted sender is ignored & recorded
    stranger_body = _wa_payload(
        [
            {
                "id": "wamid.stranger",
                "from": "447799887766",
                "type": "text",
                "text": {"body": "Spam message"},
            }
        ]
    )
    res_stranger = client.post(
        "/webhooks/whatsapp",
        content=stranger_body,
        headers={"X-Hub-Signature-256": _sign(stranger_body, app_secret)},
    )
    assert res_stranger.status_code == 200
    assert res_stranger.json()["saved"] == 0
    cfg_after = client.get("/api/v1/integrations/whatsapp").json()
    assert cfg_after["stats"]["last_ignored_sender"] == "447799887766"

    # 6. Image message -> S3 upload -> Brain item with presigned URL -> S3 cleanup on delete
    img_body = _wa_payload(
        [
            {
                "id": "wamid.img1",
                "from": "447700900111",
                "type": "image",
                "context": {"forwarded": True},
                "image": {
                    "id": "media_999",
                    "mime_type": "image/jpeg",
                    "caption": "Boiler service receipt #home",
                },
            }
        ]
    )
    res_img = client.post(
        "/webhooks/whatsapp",
        content=img_body,
        headers={"X-Hub-Signature-256": _sign(img_body, app_secret)},
    )
    assert res_img.status_code == 200
    assert res_img.json()["saved"] == 1
    img_item_id = res_img.json()["item_ids"][0]

    brain_resp = client.get("/api/v1/brain/items", params={"tags": "whatsapp"})
    assert brain_resp.status_code == 200
    items = brain_resp.json()["items"]
    assert len(items) == 2

    img_item = next(it for it in items if it["id"] == img_item_id)
    assert img_item["type"] == "memory"
    assert img_item["source"] == "whatsapp"
    assert "photo" in img_item["tags"]
    assert "forwarded" in img_item["tags"]
    assert "home" in img_item["tags"]
    atts = img_item["metadata"]["attachments"]
    assert len(atts) == 1
    assert atts[0]["mime_type"] == "image/jpeg"
    assert atts[0]["url"].startswith("https://")
    s3_key = atts[0]["s3_key"]

    # Verify object exists in S3, then gets deleted when Brain item is deleted
    objs = s3.list_objects_v2(Bucket=bucket).get("Contents", [])
    assert any(o["Key"] == s3_key for o in objs)

    del_resp = client.delete(f"/api/v1/brain/items/{img_item_id}")
    assert del_resp.status_code == 200
    objs_after = s3.list_objects_v2(Bucket=bucket).get("Contents", [])
    assert not any(o["Key"] == s3_key for o in objs_after)


def test_whatsapp_ssrf_host_check_and_api_key_block(client: TestClient) -> None:
    # SSRF allowlist only permits HTTPS Meta CDN hosts
    assert wa_mod._is_meta_media_url("https://lookaside.fbsbx.com/whatsapp_business/attachments/?mid=1")
    assert not wa_mod._is_meta_media_url("http://lookaside.fbsbx.com/a")
    assert not wa_mod._is_meta_media_url("https://169.254.169.254/latest/meta-data/")
    assert not wa_mod._is_meta_media_url("https://evil-fbsbx.com/steal")

    # Personal API keys must be rejected (403) on WhatsApp integration credentials
    client.get("/api/v1/bootstrap")
    key_resp = client.post("/api/v1/api-keys", json={"name": "test-mcp"})
    assert key_resp.status_code == 200
    api_key = key_resp.json()["api_key"]

    blocked = client.get(
        "/api/key/v1/integrations/whatsapp",
        headers={"X-API-Key": api_key},
    )
    assert blocked.status_code == 403
