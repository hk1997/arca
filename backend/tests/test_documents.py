"""Unit & integration tests for Arca Document Hub (S3 + DynamoDB + BM25 + Extraction + Security)."""

from __future__ import annotations

import json
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import boto3
import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.services import doc_extractor


def _setup_s3_bucket(monkeypatch: pytest.MonkeyPatch, bucket: str = "arca-test-docs") -> None:
    monkeypatch.setenv("MEDIA_BUCKET_NAME", bucket)
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://arca.hardikkhandelwal.com")
    get_settings.cache_clear()
    s3 = boto3.client("s3", region_name="eu-north-1")
    s3.create_bucket(
        Bucket=bucket,
        CreateBucketConfiguration={"LocationConstraint": "eu-north-1"},
    )


def _iso_offset(days: int) -> str:
    return (datetime.now(UTC).date() + timedelta(days=days)).isoformat()


def test_presign_register_and_s3_security_guards(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _setup_s3_bucket(monkeypatch)
    assert client.get("/api/v1/bootstrap").status_code == 200

    # 1. Presign upload for CLI/migration
    presign_resp = client.post(
        "/api/v1/documents/presign-upload",
        json={
            "filename": "../../papa_kia_sonet_insurance.pdf",
            "mime_type": "application/pdf",
            "size_bytes": 1024,
        },
    )
    assert presign_resp.status_code == 200
    pre = presign_resp.json()
    doc_id = pre["doc_id"]
    s3_key = pre["s3_key"]
    assert doc_id.startswith("doc_")
    assert s3_key.startswith("docs/")
    assert ".." not in s3_key
    assert pre["filename"] == "papa_kia_sonet_insurance.pdf"
    assert pre["upload"]["method"] == "PUT"
    assert pre["upload"]["expires_in"] == 600
    assert pre["upload"]["headers"]["x-amz-server-side-encryption"] == "AES256"

    # 2. Registering before uploading to S3 fails with 404
    missing_reg = client.post(
        f"/api/v1/documents/{doc_id}/register",
        json={
            "s3_key": s3_key,
            "filename": pre["filename"],
            "mime_type": "application/pdf",
        },
    )
    assert missing_reg.status_code == 404

    # 3. Cross-household / tampered s3_key fails closed with 403
    bad_key_reg = client.post(
        f"/api/v1/documents/{doc_id}/register",
        json={
            "s3_key": f"docs/other-household/{doc_id}/evil.pdf",
            "filename": "evil.pdf",
            "mime_type": "application/pdf",
        },
    )
    assert bad_key_reg.status_code == 403

    # 4. Put object directly into mock S3 (simulating CLI PUT to presigned URL)
    s3 = boto3.client("s3", region_name="eu-north-1")
    s3.put_object(
        Bucket="arca-test-docs",
        Key=s3_key,
        Body=b"%PDF-1.4 fake pdf bytes",
        ContentType="application/pdf",
        ServerSideEncryption="AES256",
    )

    # 5. Register -> heuristic path extraction -> lands in Verify Queue (verified=False)
    exp_date = _iso_offset(20)
    reg = client.post(
        f"/api/v1/documents/{doc_id}/register",
        json={
            "s3_key": s3_key,
            "filename": pre["filename"],
            "mime_type": "application/pdf",
            "source_path": "Parents/Papa/Vehicles/papa_kia_sonet_insurance.pdf",
            "expiry_date": exp_date,
            "facts": {"policy_number": "HDFC-2309-88412", "registration": "RJ14CX4490"},
            "auto_extract": True,
        },
    )
    assert reg.status_code == 200
    doc = reg.json()
    assert doc["id"] == doc_id
    assert doc["owner"] == "Ram Khandelwal"
    assert doc["category"] == "Vehicles"
    assert doc["lifecycle"] == "expiring_soon"
    assert doc["verified"] is False
    assert doc["sensitivity"] == "mcp_readable"
    assert doc["facts"]["policy_number"] == "HDFC-2309-88412"
    assert "papa" in doc["search_keywords"]
    assert doc["preview_url"] and "X-Amz-Signature" in doc["preview_url"]
    assert doc["download_url"] and "attachment" in doc["download_url"]


def test_multipart_upload_gemini_mock_and_fallback(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _setup_s3_bucket(monkeypatch)
    assert client.get("/api/v1/bootstrap").status_code == 200

    # Mock Gemini REST response (zero live network)
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    get_settings.cache_clear()

    def fake_post(url: str, **kwargs):  # type: ignore[no-untyped-def]
        assert "generativelanguage.googleapis.com" in url
        assert kwargs["headers"]["x-goog-api-key"] == "test-gemini-key"
        ai_json = {
            "title": "Hardik UK Skilled Worker eVisa",
            "owner": "Hardik",
            "category": "Immigration & Visas",
            "tax_year": "2026-27",
            "issuer": "UK Home Office",
            "issue_date": "2023-08-01",
            "expiry_date": _iso_offset(45),
            "packets": ["ILR 2028 Pack"],
            "facts": {"ukvi_id": "UKVI-9842-1120", "visa_route": "Skilled Worker"},
            "summary": "Digital UKVI status for ILR 2028.",
            "search_keywords": ["evisa", "ilr", "hardik", "ukvi"],
        }
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={"candidates": [{"content": {"parts": [{"text": json.dumps(ai_json)}]}}]},
        )

    monkeypatch.setattr(doc_extractor.httpx, "post", fake_post)

    up = client.post(
        "/api/v1/documents/upload",
        files={"file": ("evisa.pdf", b"%PDF-1.4 visa", "application/pdf")},
        data={"auto_extract": "true"},
    )
    assert up.status_code == 200
    d = up.json()
    assert d["extraction_provider"] == "gemini"
    assert d["extraction_status"] == "extracted"
    assert d["title"] == "Hardik UK Skilled Worker eVisa"
    assert d["facts"]["ukvi_id"] == "UKVI-9842-1120"
    assert d["verified"] is False
    assert "ILR 2028 Pack" in d["packets"]

    # Now simulate Gemini timeout -> gracefully falls back to heuristic draft without losing file
    def failing_post(url: str, **kwargs):  # type: ignore[no-untyped-def]
        raise httpx.TimeoutException("simulated timeout")

    monkeypatch.setattr(doc_extractor.httpx, "post", failing_post)
    txt_payload = (
        b"Issuer: Income Tax Department\n"
        b"PAN Number: ABCDE1234F\n"
        b"Expiry Date: 2029-10-01\n"
    )
    up2 = client.post(
        "/api/v1/documents/upload",
        files={"file": ("hardik_itr_fy24_25.txt", txt_payload, "text/plain")},
        data={"auto_extract": "true"},
    )
    assert up2.status_code == 200
    d2 = up2.json()
    assert d2["extraction_status"] == "failed"
    assert d2["extraction_provider"] == "heuristic"
    assert d2["category"] == "Tax & ITR"
    assert d2["tax_year"] == "FY 2024-25"
    assert d2["facts"]["pan_number"] == "ABCDE1234F"
    assert d2["expiry_date"] == "2029-10-01"


def test_bm25_facets_sensitivity_expiry_and_briefing(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _setup_s3_bucket(monkeypatch)
    assert client.get("/api/v1/bootstrap").status_code == 200

    # Upload 4 documents with different owners, sensitivities, packets, and expiry states
    docs_spec = [
        (
            "papa_sonet.pdf",
            {
                "title": "Kia Sonet Motor Policy",
                "owner": "Ram Khandelwal",
                "category": "Vehicles",
                "tax_year": "2026-27",
                "expiry_date": _iso_offset(18),
                "packets": ["Parents Essentials"],
                "facts": {"policy_number": "HDFC-99887766", "reg": "RJ14CX4490"},
                "search_keywords": ["papa", "sonet", "car"],
                "sensitivity": "mcp_readable",
                "verified": True,
            },
        ),
        (
            "saumya_pan.pdf",
            {
                "title": "Saumya PAN Card",
                "owner": "Saumya",
                "category": "Identity & Cards",
                "tax_year": "Evergreen",
                "packets": ["ITR 2024-25"],
                "facts": {"pan_number": "ABCDE5678F", "pin": "123"},
                "summary": "Sensitive PAN card details",
                "search_keywords": ["saumya", "pan", "kyc"],
                "sensitivity": "mcp_masked",
                "pinned_wallet": True,
                "verified": True,
            },
        ),
        (
            "secret_deed.pdf",
            {
                "title": "Property Deed Vault",
                "owner": "Household",
                "category": "Housing & Bills",
                "tax_year": "Evergreen",
                "issuer": "HM Land Registry",
                "expiry_date": _iso_offset(50),
                "facts": {"title_number": "NGL991122"},
                "summary": "Vault only deed details",
                "search_keywords": ["e65", "deed", "property"],
                "sensitivity": "vault_only",
                "verified": True,
            },
        ),
        (
            "old_visa.pdf",
            {
                "title": "Old BRP Card",
                "owner": "Hardik",
                "category": "Immigration & Visas",
                "tax_year": "2024-25",
                "expiry_date": _iso_offset(-15),
                "facts": {"brp_number": "RZ1234567"},
                "search_keywords": ["brp", "old", "visa"],
                "sensitivity": "mcp_readable",
                "verified": True,
            },
        ),
    ]

    created_ids: dict[str, str] = {}
    for fname, meta in docs_spec:
        r = client.post(
            "/api/v1/documents/upload",
            files={"file": (fname, b"%PDF-1.4 content", "application/pdf")},
            data={"metadata": json.dumps(meta), "auto_extract": "false"},
        )
        assert r.status_code == 200
        created_ids[fname] = r.json()["id"]

    # 1. BM25 search via synonym "papa sonet" + Parents group filter
    res = client.get("/api/v1/documents", params={"q": "papa sonet", "owner": "Parents"})
    assert res.status_code == 200
    body = res.json()
    assert body["count"] == 1
    assert body["items"][0]["id"] == created_ids["papa_sonet.pdf"]
    assert body["facets"]["categories"]["Vehicles"] == 1
    assert body["facets"]["packets"]["ITR 2024-25"] == 1

    # 2. MCP mode search enforces sensitivity server-side
    masked_res = client.get(
        "/api/v1/documents", params={"q": "saumya pan", "mcp_mode": "true"}
    )
    assert masked_res.status_code == 200
    masked_doc = masked_res.json()["items"][0]
    assert masked_doc["facts"]["pan_number"] == "****678F"
    assert masked_doc["facts"]["pin"] == "****"
    assert masked_doc["summary"] == ""
    assert masked_doc["masked"] is True
    assert "arca.hardikkhandelwal.com/?tab=documents&doc=" in masked_doc["arca_ui_url"]

    vault_res = client.get("/api/v1/documents", params={"q": "e65", "mcp_mode": "true"})
    assert vault_res.status_code == 200
    vault_doc = vault_res.json()["items"][0]
    assert vault_doc["facts"] == {}
    assert vault_doc["summary"] == ""
    assert vault_doc["issuer"] == ""
    assert vault_doc["vault_only"] is True

    # Expired doc excluded when include_expired=false
    no_exp = client.get(
        "/api/v1/documents",
        params={"q": "brp", "mcp_mode": "true", "include_expired": "false"},
    )
    assert no_exp.json()["count"] == 0

    with_exp = client.get(
        "/api/v1/documents",
        params={"q": "brp", "mcp_mode": "true", "include_expired": "true"},
    )
    assert with_exp.json()["count"] == 1

    # 3. Single-call brief returns presigned URLs for mcp_readable ONLY (none for masked/vault_only)
    brief = client.get("/api/v1/documents/brief", params={"include_expired": "false"}).json()
    by_id = {d["id"]: d for d in brief["documents"]}
    assert by_id[created_ids["papa_sonet.pdf"]]["preview_url"] is not None
    assert by_id[created_ids["papa_sonet.pdf"]]["download_url"] is not None
    assert by_id[created_ids["saumya_pan.pdf"]]["preview_url"] is None
    assert by_id[created_ids["saumya_pan.pdf"]]["facts"]["pan_number"] == "****678F"
    assert by_id[created_ids["secret_deed.pdf"]]["preview_url"] is None
    assert by_id[created_ids["secret_deed.pdf"]]["facts"] == {}

    # 4. Expiring endpoint + Brain Briefing integration
    exp_resp = client.get("/api/v1/documents/expiring", params={"days": 90}).json()
    assert exp_resp["count"] == 3  # old_visa (-15d), papa_sonet (+18d), secret_deed (+50d)
    assert exp_resp["expired_count"] == 1
    assert exp_resp["within_30d_count"] == 1
    assert exp_resp["items"][0]["id"] == created_ids["old_visa.pdf"]
    assert exp_resp["items"][1]["id"] == created_ids["papa_sonet.pdf"]
    # vault_only issuer not leaked in expiring metadata
    deed_alert = [a for a in exp_resp["items"] if a["id"] == created_ids["secret_deed.pdf"]][0]
    assert deed_alert["issuer"] == ""

    brain_brief = client.get("/api/v1/brain/briefing").json()
    assert brain_brief["documents_expiring"]["count"] == 3
    assert brain_brief["counts"]["expiring_documents"] == 3

    # 5. Patch (merge vs replace facts, clear expiry) & Delete (removes S3 object)
    sonet_id = created_ids["papa_sonet.pdf"]
    patched = client.patch(
        f"/api/v1/documents/{sonet_id}",
        json={"facts": {"ncb": "35%"}, "pinned_wallet": True},
    )
    assert patched.status_code == 200
    assert patched.json()["facts"]["policy_number"] == "HDFC-99887766"
    assert patched.json()["facts"]["ncb"] == "35%"
    assert patched.json()["pinned_wallet"] is True

    replaced = client.patch(
        f"/api/v1/documents/{sonet_id}",
        json={"facts": {"only_key": "1"}, "replace_facts": True, "expiry_date": ""},
    )
    assert replaced.status_code == 200
    assert replaced.json()["facts"] == {"only_key": "1"}
    assert replaced.json()["expiry_date"] is None
    assert replaced.json()["lifecycle"] == "active"

    s3_key_to_check = replaced.json()["s3_key"]
    del_resp = client.delete(f"/api/v1/documents/{sonet_id}")
    assert del_resp.status_code == 200
    assert client.get(f"/api/v1/documents/{sonet_id}").status_code == 404
    # Verify S3 object was deleted
    s3 = boto3.client("s3", region_name="eu-north-1")
    objs = s3.list_objects_v2(Bucket="arca-test-docs", Prefix=s3_key_to_check)
    assert objs.get("KeyCount", 0) == 0


def test_extractor_config_browser_only_and_masked(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _setup_s3_bucket(monkeypatch)
    assert client.get("/api/v1/bootstrap").status_code == 200

    # Browser session can read & update config, secret always masked
    put_r = client.put(
        "/api/v1/documents/extractor-config",
        json={"gemini_api_key": "AIzaSyTestSecretKey987654321", "gemini_model": "gemini-2.5-flash"},
    )
    assert put_r.status_code == 200
    cfg = put_r.json()
    assert cfg["has_api_key"] is True
    assert cfg["api_key_source"] == "household"
    assert "AIzaSyTestSecretKey987654321" not in json.dumps(cfg)
    assert cfg["api_key_hint"].startswith("AIza")

    # API key route & headers must be blocked with 403
    key_r = client.post("/api/v1/api-keys", json={"name": "Test Key"})
    raw_key = key_r.json()["api_key"]

    assert (
        client.get(
            "/api/key/v1/documents/extractor-config", headers={"X-API-Key": raw_key}
        ).status_code
        == 403
    )
    assert (
        client.put(
            "/api/v1/documents/extractor-config",
            headers={"Authorization": f"Bearer {raw_key}"},
            json={"enabled": False},
        ).status_code
        == 403
    )


def test_cli_migration_script_dry_run_and_inference(tmp_path: Path) -> None:
    scripts_dir = Path(__file__).resolve().parents[2] / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    import migrate_documents  # type: ignore[import-not-found]

    papa_dir = tmp_path / "Parents" / "Papa" / "Tax" / "FY24-25"
    papa_dir.mkdir(parents=True)
    sample_pdf = papa_dir / "papa_itr_fy24_25.pdf"
    sample_pdf.write_bytes(b"%PDF-1.4 sample")

    hints = migrate_documents.infer_local_facets("Parents/Papa/Tax/FY24-25/papa_itr_fy24_25.pdf")
    assert hints["owner"] == "Ram Khandelwal"
    assert hints["category"] == "Tax & ITR"
    assert hints["tax_year"] == "FY 2024-25"
    assert "ITR 2024-25" in hints["packets"]

    rc = migrate_documents.main(["--root", str(tmp_path), "--dry-run"])
    assert rc == 0
    assert date.today().year >= 2024
